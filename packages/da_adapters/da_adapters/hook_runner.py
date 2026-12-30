#----------------------------------------------------------------------
# 훅 프로그램 한 번 돌리기 (DA-037) — stdin 으로 JSON 한 줄을 주고 stdout 의 JSON 에서 판정을 읽는다
# - 셸을 거치지 않는다. deepagent 의 환경변수(키 등)를 물려주지 않고 최소 값과 훅의 env 만 준다
# - 시간을 넘기면 자식 프로세스까지 끝낸다. 무슨 일이 있어도 예외를 내지 않고 'error' · 'timeout' 판정으로 돌려준다 (=> 거부)
# - 기다리는 일은 따로 도는 스레드에서 한다 => 세 운영체제가 같은 길을 쓰고, 웹 서버의 다른 요청이 멈추지 않음
#
# 호출 예시
# runner = HookRunner(folder='/…/deepagent')
# verdict = await runner.run(spec=HookSpec(name='dlp', match=['*'], command=['python3', 'config/hooks/검사.py']), payload={'v': 1})
#----------------------------------------------------------------------
import asyncio
import contextlib
import json
import os
import shutil
import signal
import subprocess
import sys
import threading
import time

from da_core import HOOK_DECISIONS, HookSpec, HookVerdict, remove_hidden_characters

__all__ = ["HookRunner", "find_missing_file"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
MAX_OUTPUT_BYTES = 65536                                # 훅의 출력 상한 (넘으면 실패)
READ_SIZE = 65536
POLL_SEC = 0.02                                         # 끝났는지 보는 간격
DRAIN_SEC = 1.0                                         # 끝난 뒤 남은 출력을 기다리는 시간
MAX_REASON_CHARS = 200
SAFE_PATH = "/usr/bin:/bin:/usr/sbin:/sbin:/usr/local/bin:/opt/homebrew/bin"
SCRIPT_SUFFIXES = (".py", ".sh", ".ps1", ".bat", ".cmd", ".js", ".rb", ".pl")


# 훅에 줄 환경변수 (deepagent 의 것은 물려주지 않음)
def _clean_env(extra:dict[str, str])->dict[str, str]:
    if sys.platform == "win32":
        env = {name: os.environ[name] for name in ["PATH", "SYSTEMROOT", "PATHEXT", "COMSPEC", "TEMP", "TMP"] if name in os.environ}
    else:
        env = {"PATH": SAFE_PATH, "LANG": "C.UTF-8"}
        if "TZ" in os.environ:
            env["TZ"] = os.environ["TZ"]
    env["PYTHONUTF8"] = "1"                             # 파이썬 훅이 한글 JSON 을 그대로 읽고 쓰게 (윈도우의 기본은 cp949)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    return {**env, **extra}


#----------------------------------------------------------------------
# 실행할 파일의 실제 경로 -in : name = 'python3' | 'tools/dlp', folder = 상대경로의 기준  -out: 경로 (없으면 '')
#----------------------------------------------------------------------
def _find_program(name:str, folder:str)->str:
    has_folder = "/" in name or "\\" in name
    if has_folder:
        path = os.path.join(folder, os.path.expanduser(name))
        return path if os.path.isfile(path) and os.access(path, os.X_OK) else ""
    return shutil.which(name, path=_clean_env({}).get("PATH")) or ""


#----------------------------------------------------------------------
# 명령에 적힌 파일 가운데 없는 것 (doctor 가 보임) -out: '없는 파일' | '' (모두 있음)
#----------------------------------------------------------------------
def find_missing_file(command:list[str], folder:str)->str:
    if _find_program(name=command[0], folder=folder) == "":
        return command[0]
    for item in command[1:]:
        if item.lower().endswith(SCRIPT_SUFFIXES) and not os.path.isfile(os.path.join(folder, item)):
            return item
    return ""


# 훅이 준 까닭 → 화면에 보일 한 줄 => 줄바꿈으로 승인 카드를 꾸며 내지 못하게
def _clean_reason(value)->str:
    if not isinstance(value, str):
        return ""
    text = " ".join(remove_hidden_characters(value.replace("\u2028", " ").replace("\u2029", " ")).split())
    return text if len(text) <= MAX_REASON_CHARS else text[:MAX_REASON_CHARS - 1] + "…"


class HookRunner:

    # -in : folder = deepagent 폴더 (훅의 작업 폴더이자 상대경로의 기준)
    def __init__(self, folder:str):
        self.folder = folder

    #------------------------------------------------------------------
    # 훅 한 번 -in : spec = HookSpec, payload = 훅에 줄 JSON  -out: HookVerdict (예외 없음)
    #------------------------------------------------------------------
    async def run(self, spec:HookSpec, payload:dict)->HookVerdict:
        stop = threading.Event()
        start_time = time.monotonic()
        try:
            verdict = await asyncio.to_thread(self._run, spec, payload, stop)
        except asyncio.CancelledError:                  # Ctrl+C · 시간 상한 => 스레드가 훅을 끝내고 나감
            stop.set()
            raise
        except Exception as e:
            verdict = HookVerdict(name=spec.name, decision="error", reason=f'실행할 수 없음: {type(e).__name__}')
        verdict.elapsed_ms = round((time.monotonic() - start_time) * 1000)
        return verdict

    # 따로 도는 스레드에서 부름
    def _run(self, spec:HookSpec, payload:dict, stop:threading.Event)->HookVerdict:
        def failed(reason:str, decision:str="error", exit_code:int | None=None)->HookVerdict:
            return HookVerdict(name=spec.name, decision=decision, reason=reason, exit_code=exit_code)

        # 1) 시작
        program = _find_program(name=spec.command[0], folder=self.folder)
        if program == "":
            return failed("명령 없음")
        line = json.dumps(payload, ensure_ascii=False, default=str) + "\n"
        data = line.encode("utf-8", errors="replace")
        options:dict = {"start_new_session": True}      # 자식까지 한 무리로 묶어 한꺼번에 끝낼 수 있게
        if sys.platform == "win32":
            options = {"creationflags": subprocess.CREATE_NO_WINDOW}
        try:
            process = subprocess.Popen([program] + spec.command[1:], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                       cwd=self.folder, env=_clean_env(spec.env), **options)
        except (OSError, ValueError) as e:
            return failed(f'실행할 수 없음: {type(e).__name__}')

        # 2) 입력 넣기 · 출력 읽기는 따로 => 훅이 입력을 읽지 않거나 출력이 길어도 서로 막히지 않게
        output = bytearray()

        def write_input():
            with contextlib.suppress(OSError, ValueError):      # 훅이 입력을 다 읽지 않고 끝나도 됨
                process.stdin.write(data)
            with contextlib.suppress(OSError, ValueError):
                process.stdin.close()

        def read_output():
            with contextlib.suppress(OSError, ValueError):
                while len(output) <= MAX_OUTPUT_BYTES:
                    piece = os.read(process.stdout.fileno(), READ_SIZE)
                    if piece == b"":
                        return
                    output.extend(piece)
        writer = threading.Thread(target=write_input, daemon=True)
        reader = threading.Thread(target=read_output, daemon=True)
        writer.start()
        reader.start()

        # 3) 끝나거나, 시간이 다 되거나, 출력이 상한을 넘을 때까지
        is_timeout = False
        try:
            deadline = time.monotonic() + spec.timeout_sec
            while process.poll() is None and len(output) <= MAX_OUTPUT_BYTES and not stop.is_set():
                if time.monotonic() >= deadline:
                    is_timeout = True
                    break
                time.sleep(POLL_SEC)
            exit_code = process.poll()
            if exit_code is not None:
                reader.join(timeout=DRAIN_SEC)          # 뒤에 남긴 자식이 출력을 잡고 있으면 오래 기다리지 않음
        finally:
            self._kill(process)
        reader.join(timeout=DRAIN_SEC)
        writer.join(timeout=DRAIN_SEC)
        if not reader.is_alive():
            process.stdout.close()

        # 4) 판정 읽기
        if is_timeout:
            return failed(f'시간 초과 {spec.timeout_sec:g}초', decision="timeout")
        if len(output) > MAX_OUTPUT_BYTES:
            return failed("출력이 64KB 를 넘음", exit_code=exit_code)
        if exit_code != 0:
            return failed(f'종료 코드 {exit_code}', exit_code=exit_code)
        return self._read_verdict(name=spec.name, output=bytes(output))

    # 훅과 그 자식까지 끝내기
    def _kill(self, process:subprocess.Popen):
        if sys.platform == "win32":
            if process.poll() is None:
                subprocess.run(["taskkill", "/T", "/F", "/PID", str(process.pid)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                               creationflags=subprocess.CREATE_NO_WINDOW, check=False)
        else:
            with contextlib.suppress(ProcessLookupError, PermissionError):      # 정상으로 끝났어도 뒤에 남긴 자식이 있을 수 있음
                os.killpg(process.pid, signal.SIGKILL)
        if process.poll() is None:
            process.kill()
        process.wait()

    #------------------------------------------------------------------
    # stdout → 판정 (마지막 줄의 JSON. 여러 줄로 쓴 JSON 하나도 됨)
    #------------------------------------------------------------------
    def _read_verdict(self, name:str, output:bytes)->HookVerdict:
        text = output.decode("utf-8", errors="replace").strip()
        answer = None
        for candidate in [text.splitlines()[-1] if text != "" else "", text]:
            with contextlib.suppress(ValueError, RecursionError):
                answer = json.loads(candidate)
                break
        if not isinstance(answer, dict):
            return HookVerdict(name=name, decision="error", reason="판정이 JSON 이 아님", exit_code=0)
        decision = answer.get("decision")
        if decision not in HOOK_DECISIONS:
            return HookVerdict(name=name, decision="error", reason="모르는 판정 값", exit_code=0)
        return HookVerdict(name=name, decision=decision, reason=_clean_reason(answer.get("reason")), exit_code=0)
