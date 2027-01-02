#----------------------------------------------------------------------
# 메모리를 많이 쓰는 프로그램 하나씩 돌리기 (DA-045 그림 · DA-049 음성)
# - 그림과 음성이 같은 잠금을 쓴다 => 이 컴퓨터에서 한 번에 하나만 (다른 창의 deepagent 와도)
# - 한 번 부를 때마다 프로그램을 새로 띄우고 끝낸다 => 끝나면 운영체제가 메모리를 모두 돌려받음
#
# 호출 예시
# async with take_turn(lock_path=LOCK_PATH, wait_sec=180, on_wait=lambda: print('기다림')) as lock_file:
#     output, code = await run_program(python='…/python', program='draw.py', request={…}, timeout_sec=180, lock_file=lock_file)
#----------------------------------------------------------------------
import asyncio
import contextlib
import json
import os
import re
import tempfile
import time
from typing import Callable

__all__ = ["HEAVY_LOCK_PATH", "HeavyJobError", "free_memory_gb", "read_result_line", "run_program", "take_turn"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
HEAVY_LOCK_PATH = os.path.join(tempfile.gettempdir(), f'deepagent_heavy_{getattr(os, "getuid", lambda: 0)()}.lock')
LOCK_CHECK_SEC = 0.5                    # 차례가 왔는지 보는 간격
BYTES_PER_GB = 1000 ** 3
PASSED_VARIABLES = ["HOME", "PATH", "TMPDIR", "LANG", "USER"]       # 띄우는 프로그램에 넘길 환경변수 => 비밀 키 같은 다른 값은 넘기지 않음
MAX_LINE_BYTES = 1024 * 1024


# 돌리지 못한 까닭. kind = 'memory' | 'busy' | 'start' | 'timeout' | 'crash' => 부른 쪽이 자기 말로 바꿔 알림
class HeavyJobError(Exception):

    def __init__(self, kind:str, detail:str=""):
        super().__init__(f'{kind} {detail}'.strip())
        self.kind = kind
        self.detail = detail


#----------------------------------------------------------------------
# 지금 쓸 수 있는 메모리 (맥의 vm_stat)
# => 비어 있는 것 + 파일을 읽어 둔 것(언제든 버릴 수 있음) + 버려도 된다고 표시된 것
# => 'inactive' 는 넣지 않음 : 다른 프로그램이 쓰던 것이 섞여 있어, 쓰려면 디스크로 내보내야(스왑) 함
# -out: free_gb:float (알 수 없으면 HeavyJobError => 모르는 채로 모델을 올리지 않음)
#----------------------------------------------------------------------
async def free_memory_gb()->float:
    try:
        process = await asyncio.create_subprocess_exec("/usr/bin/vm_stat", stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
        output, _ = await process.communicate()
        text = output.decode("utf-8", errors="replace")
        page_bytes = int(re.search(r"page size of (\d+) bytes", text).group(1))
        pages:int = 0
        for name in ["Pages free", "File-backed pages", "Pages purgeable"]:
            pages += int(re.search(rf"{name}:\s+(\d+)", text).group(1))
    except (OSError, AttributeError, ValueError):
        raise HeavyJobError("memory") from None
    return pages * page_bytes / BYTES_PER_GB


#------------------------------------------------------------------
# 차례 잡기 => 다른 대화나 다른 창이 만드는 중이면 기다림
# => 잠금은 파일을 연 프로그램이 끝나면 운영체제가 풀어 줌. 띄운 프로그램에도 물려줘, deepagent 만 갑자기 꺼져도 둘이 함께 돌지 않게
# -in : wait_sec = 기다리는 상한, on_wait = 기다리게 되면 한 번 부를 함수
#------------------------------------------------------------------
@contextlib.asynccontextmanager                     # async with 문으로 쓰게 해 주는 장식
async def take_turn(lock_path:str, wait_sec:float, on_wait:Callable[[], None]):
    import fcntl                                    # 맥 · 리눅스에만 있음 (이 도구들은 맥에서만 켜짐)

    lock_file = os.open(lock_path, os.O_RDWR | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0), 0o600)
    try:
        is_told = False
        deadline = time.monotonic() + wait_sec
        while True:
            try:
                fcntl.flock(lock_file, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() > deadline:
                    raise HeavyJobError("busy") from None
            if not is_told:
                on_wait()
                is_told = True
            await asyncio.sleep(LOCK_CHECK_SEC)
        yield lock_file
    finally:
        os.close(lock_file)


#------------------------------------------------------------------
# 프로그램 하나 돌리기 => 부탁은 표준 입력으로 (명령 인자로 주면 글이 프로세스 목록에 보임)
# -in : request = JSON 으로 넘길 값, lock_file = take_turn 이 준 것
# -option : on_line = 표준 출력의 줄마다 부를 함수 (진행 알림, default=None)
# -out: (output:bytes = 표준 출력 전체, returncode:int). 시간 초과 · 멈춤 · 오류면 프로그램을 끝내고 예외
#------------------------------------------------------------------
async def run_program(python:str, program:str, request:dict, timeout_sec:float, lock_file:int, on_line:Callable[[bytes], None] | None=None)->tuple[bytes, int]:
    environment = {name: os.environ[name] for name in PASSED_VARIABLES if name in os.environ}
    environment["HF_HUB_OFFLINE"] = "1"             # 모델 파일이 모자라도 인터넷에 가지 않음
    try:
        process = await asyncio.create_subprocess_exec(
            python, "-I", program,                  # -I = 폴더 안의 다른 파일이나 환경변수의 영향을 받지 않게
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
            env=environment, pass_fds=(lock_file,), limit=MAX_LINE_BYTES)
    except OSError as e:
        raise HeavyJobError("start", str(e.strerror)) from None
    try:
        payload = json.dumps(request, ensure_ascii=False).encode("utf-8")
        output = await asyncio.wait_for(_talk(process=process, payload=payload, on_line=on_line), timeout=timeout_sec)
    except TimeoutError:
        raise HeavyJobError("timeout") from None
    finally:
        # 시간 초과 · 사용자가 멈춤 · 오류 모두 => 프로그램이 남아 메모리를 쥐고 있지 않게 끝냄
        if process.returncode is None:
            with contextlib.suppress(ProcessLookupError):
                process.kill()
            await asyncio.shield(process.wait())
    return output, process.returncode


# 부탁을 보내고 끝날 때까지 줄마다 읽음
async def _talk(process, payload:bytes, on_line)->bytes:
    with contextlib.suppress(BrokenPipeError, ConnectionResetError):      # 읽지도 않고 죽은 프로그램 => 아래에서 끝난 값으로 앎
        process.stdin.write(payload)
        await process.stdin.drain()
    process.stdin.close()
    lines:list = []
    async for line in process.stdout:
        lines.append(line)
        if on_line is not None:
            on_line(line)
    await process.wait()
    return b"".join(lines)


# 표준 출력의 마지막 줄(JSON) 읽기 -out: {'ok': True, …} (없거나 깨졌으면 HeavyJobError('crash'))
def read_result_line(output:bytes, returncode:int)->dict:
    lines = output.decode("utf-8", errors="replace").strip().splitlines()
    try:
        result = json.loads(lines[-1])
        result["ok"] = result["ok"] is True
    except (IndexError, ValueError, KeyError, TypeError):       # 메모리 부족 등으로 말없이 죽음
        raise HeavyJobError("crash", str(returncode)) from None
    return result
