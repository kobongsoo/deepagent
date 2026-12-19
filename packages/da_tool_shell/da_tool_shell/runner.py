#----------------------------------------------------------------------
# 격리된 bash 명령 실행 — 시간 · 출력 상한, 환경 비우기, 남은 자식 정리
#----------------------------------------------------------------------
import asyncio
import contextlib
import os
import signal
import sys
import unicodedata
from dataclasses import dataclass

from .isolation_windows import run_windows_process

__all__ = ["CommandResult", "ReadOnlyShell"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
READ_SIZE = 65536
DRAIN_SEC = 1.0             # 명령이 끝난 뒤 남은 출력을 기다리는 시간

# deepagent 의 환경변수(키 등)를 물려주지 않고 이것만 준다
CLEAN_ENV = {"PATH": "/usr/bin:/bin:/usr/sbin", "HOME": "/var/empty"}


# 이 컴퓨터의 시간대 ('Asia/Seoul') => 격리 안에서는 알 수 없어 UTC 로 나오므로 알려 준다
def _local_timezone()->str:
    real_path = os.path.realpath("/etc/localtime")          # '/var/db/timezone/zoneinfo/Asia/Seoul'
    if "zoneinfo/" not in real_path:
        return "UTC"
    return real_path.split("zoneinfo/", 1)[1]


# 명령 하나의 결과
@dataclass
class CommandResult:
    output:str = ""                 # stdout + stderr
    exit_code:int | None = None     # 중간에 멈췄으면 None
    is_timeout:bool = False
    is_truncated:bool = False       # 출력이 상한을 넘어 끊었는지


class ReadOnlyShell:

    #------------------------------------------------------------------
    # 클래스 초기화
    # -in : isolator = 격리 객체 (wrap · prelude · locale · is_name_form_free 를 가짐) => 없으면 만들 수 없음
    # -in : read_roots = 읽어도 되는 폴더의 실제 경로 목록
    # -option : timeout_sec = 명령 하나의 시간 상한, max_output_chars = 출력 상한
    #------------------------------------------------------------------
    def __init__(self, isolator, read_roots:list[str], timeout_sec:float=20, max_output_chars:int=6000):
        assert isolator is not None, f'isolator is empty'
        assert len(read_roots) > 0, f'read_roots is empty'
        self.isolator = isolator
        self.read_roots = read_roots
        self.timeout_sec = timeout_sec
        self.max_output_chars = max_output_chars

    #------------------------------------------------------------------
    # 명령 실행
    # -in : command = 'find /문서 -name "*.docx" | wc -l'
    # -out: CommandResult
    #------------------------------------------------------------------
    async def run(self, command:str)->CommandResult:
        argv = self.isolator.wrap(script=self.isolator.prelude + command, read_roots=self.read_roots)
        max_bytes = self.max_output_chars * 4               # UTF-8 은 한 글자가 최대 4바이트
        if sys.platform == "win32":                         # 아래의 통로 · killpg 가 윈도우에는 없음
            output, exit_code, is_timeout = await run_windows_process(argv=argv, timeout_sec=self.timeout_sec, max_bytes=max_bytes)
            return self._to_result(output=output, exit_code=exit_code, is_timeout=is_timeout, max_bytes=max_bytes)
        # 출력 통로를 직접 만든다 => asyncio 의 PIPE 를 쓰면 process.wait() 가 통로가 닫힐 때까지 끝나지 않아,
        #    출력을 중간에 끊거나 뒤에 남은 자식이 통로를 잡고 있으면 영원히 기다린다
        read_end, write_end = os.pipe()
        try:
            # start_new_session : 자식까지 한 무리로 묶어 한꺼번에 끝낼 수 있게
            process = await asyncio.create_subprocess_exec(
                *argv, stdin=asyncio.subprocess.DEVNULL, stdout=write_end, stderr=asyncio.subprocess.STDOUT,
                env={**CLEAN_ENV, "TZ": _local_timezone(), "LC_ALL": self.isolator.locale}, cwd=self.read_roots[0], start_new_session=True)
        except BaseException:
            os.close(read_end)
            raise
        finally:
            os.close(write_end)                             # 쓰는 쪽은 자식만 가짐 => 자식이 끝나면 읽기도 끝남
        stream = asyncio.StreamReader()
        pipe_transport, _ = await asyncio.get_running_loop().connect_read_pipe(
            lambda: asyncio.StreamReaderProtocol(stream), os.fdopen(read_end, "rb"))

        result = CommandResult()
        output = bytearray()
        reader = asyncio.create_task(self._read(stream=stream, output=output, max_bytes=max_bytes))
        waiter = asyncio.create_task(process.wait())
        try:
            # 1) 명령이 끝나거나, 출력이 상한을 넘거나, 시간이 다 될 때까지
            deadline = asyncio.get_running_loop().time() + self.timeout_sec
            await asyncio.wait({reader, waiter}, timeout=self.timeout_sec, return_when=asyncio.FIRST_COMPLETED)
            is_output_full = reader.done() and len(output) >= max_bytes
            if not is_output_full and not waiter.done():
                # 출력만 먼저 닫힌 경우 => 남은 시간만큼 더 기다림
                remaining_sec = max(deadline - asyncio.get_running_loop().time(), 0)
                await asyncio.wait({waiter}, timeout=remaining_sec)
                result.is_timeout = not waiter.done()
            if waiter.done():
                result.exit_code = waiter.result()
                await asyncio.wait({reader}, timeout=DRAIN_SEC)     # 뒤에 남긴 자식이 출력을 잡고 있으면 오래 기다리지 않음
        finally:
            # 2) 남은 프로세스 정리 (Ctrl+C · 시간 상한으로 끊겨도 실행됨)
            with contextlib.suppress(ProcessLookupError, PermissionError):
                os.killpg(process.pid, signal.SIGKILL)
            reader.cancel()
            pipe_transport.close()
            await asyncio.gather(reader, waiter, return_exceptions=True)

        return self._to_result(output=output, exit_code=result.exit_code, is_timeout=result.is_timeout, max_bytes=max_bytes)

    # 3) 글로 바꾸고 길이 맞추기
    def _to_result(self, output:bytes, exit_code:int | None, is_timeout:bool, max_bytes:int)->CommandResult:
        result = CommandResult(exit_code=exit_code, is_timeout=is_timeout)
        text = bytes(output).decode("utf-8", errors="replace")
        if self.isolator.is_name_form_free:                 # 리눅스는 NFC 로 바꾸면 그 경로를 다시 열 수 없음
            text = unicodedata.normalize("NFC", text)
        result.is_truncated = len(text) > self.max_output_chars or len(output) >= max_bytes
        result.output = text[:self.max_output_chars].rstrip()
        return result

    # 상한까지만 읽기 => 끝없는 출력이 메모리를 채우지 않게
    async def _read(self, stream, output:bytearray, max_bytes:int):
        while len(output) < max_bytes:
            piece = await stream.read(READ_SIZE)
            if piece == b"":
                return
            output.extend(piece[:max_bytes - len(output)])
