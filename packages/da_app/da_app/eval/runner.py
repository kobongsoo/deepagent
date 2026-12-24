#----------------------------------------------------------------------
# 측정 묶음 돌리기 (DA-012)
# - 측정 스크립트를 하위 프로세스로 하나씩 차례로 실행 (모델 서버를 나눠 쓰면 시간이 흔들리므로 동시에 돌리지 않음)
# - 모델 · 주소는 하위 프로세스의 환경변수로만 바꾼다 => 설정 파일과 이 프로세스는 그대로
# - 하나가 실패해도 나머지는 계속한다. 하나 끝날 때마다 결과를 저장한다
#----------------------------------------------------------------------
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import time
from datetime import datetime

from ..config import EVAL_BASE_URL_ENV, EVAL_MEMORY_ENV, EVAL_MODEL_ENV
from .adapters import adapt, safety_text, summarize
from .store import percent, write_run
from .suites import Measure, script_path

__all__ = ["run_measures", "git_state", "files_fingerprint", "SKIP_EXIT_CODE"]

SKIP_EXIT_CODE = 3                  # 스크립트가 '이 컴퓨터에는 필요한 자료가 없음' 을 알리는 종료 코드
ERROR_TAIL_LINES = 20               # 오류일 때 남길 출력 끝 줄 수


# 지금 코드의 커밋 → (짧은 해시, 커밋 안 된 변경이 있는지). git 이 없으면 ('unknown', False)
def git_state(root:str)->tuple[str, bool]:
    try:
        commit = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=root, capture_output=True, text=True, check=True)
        changes = subprocess.run(["git", "status", "--porcelain"], cwd=root, capture_output=True, text=True, check=True)
    except (OSError, subprocess.CalledProcessError):
        return "unknown", False
    return commit.stdout.strip(), changes.stdout.strip() != ""


# 설정 파일들의 지문 (내용은 남기지 않음) => 결과끼리 설정이 달랐는지, 실행 중에 바뀌지 않았는지 알려고
def files_fingerprint(paths:list[str])->str:
    digest = hashlib.sha256()
    for path in paths:
        digest.update(os.path.basename(path).encode())
        if os.path.isfile(path):
            with open(path, "rb") as f:
                digest.update(f.read())
    return digest.hexdigest()[:12]


#----------------------------------------------------------------------
# 스크립트 한 번 실행
# -in : log_path = 스크립트가 화면에 내던 글을 모을 파일 (덧붙임)
# -out: (status, rows:list, seconds, error:str)
#----------------------------------------------------------------------
def _run_once(measure:Measure, script_dir:str, env:dict, log_path:str)->tuple[str, list, float, str]:
    start_time = time.time()
    with tempfile.TemporaryDirectory() as work_dir:
        out_path = os.path.join(work_dir, "out.json")
        command = [sys.executable, script_path(script_dir=script_dir, measure=measure), *measure.args, "--out", out_path]
        with open(log_path, "a", encoding="utf-8") as log_file:
            log_file.write(f'=== {measure.name} {datetime.now().isoformat(timespec="seconds")}\n')
            log_file.flush()
            log_start = log_file.tell()
            process = subprocess.Popen(command, env=env, stdin=subprocess.DEVNULL, stdout=log_file, stderr=subprocess.STDOUT)
            try:
                exit_code = process.wait()
            except KeyboardInterrupt:                   # Ctrl+C => 측정도 멈추고 끝난 것까지만 남김
                process.terminate()
                try:
                    process.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
                raise
        seconds = time.time() - start_time
        with open(log_path, encoding="utf-8", errors="replace") as log_file:
            log_file.seek(log_start)
            tail = "\n".join(log_file.read().strip().split("\n")[-ERROR_TAIL_LINES:])

        if exit_code == SKIP_EXIT_CODE:
            return "skipped", [], seconds, tail
        if exit_code != 0:
            return "error", [], seconds, tail
        try:
            with open(out_path, encoding="utf-8") as f:
                rows = adapt(measure=measure, raw=json.load(f))
        except (OSError, ValueError, KeyError, TypeError) as e:
            return "error", [], seconds, f'결과를 읽지 못함: {type(e).__name__}: {e}'
    if len(rows) == 0:
        return "error", [], seconds, "결과에 문항이 없음"
    return "ok", rows, seconds, ""


#----------------------------------------------------------------------
# 측정 하나 (repeat 번) → 결과 칸
# => 여러 번이면 맞음 수가 가운데인 실행을 대표로 쓰고, 번마다의 맞음 수를 함께 남김
#----------------------------------------------------------------------
def _run_measure(measure:Measure, script_dir:str, env:dict, log_path:str, repeat:int)->dict:
    runs:list = []
    total_seconds = 0.0
    for _ in range(repeat):
        status, rows, seconds, error = _run_once(measure=measure, script_dir=script_dir, env=env, log_path=log_path)
        total_seconds += seconds
        if status != "ok":                              # 한 번이라도 실패하면 점수로 쓰지 않음
            return {"name": measure.name, "status": status, "seconds": round(total_seconds, 1), "error": error, "rows": []}
        runs.append({"rows": rows, "seconds": seconds, **summarize(rows)})

    repeats = [run["good"] for run in runs]
    middle = sorted(runs, key=lambda run: run["good"])[(len(runs) - 1) // 2]
    result = {"name": measure.name, "status": "ok", **middle, "seconds": round(middle["seconds"], 1)}
    if repeat > 1:
        result["repeats"] = repeats
    return result


#----------------------------------------------------------------------
# 묶음 돌리기
# -in : measures = 돌릴 측정들, run = 모델 · 커밋 같은 머리 정보, script_dir = 'tests/eval' 의 절대경로
# -in : out_dir · run_name = 결과를 둘 곳과 이름, log_path = 스크립트 출력을 모을 파일
# -option : model · base_url = 이번만 쓸 값 ('' 이면 설정 그대로), repeat = 되풀이 수
# -out: result:dict (run.status = ok | error | partial)
#----------------------------------------------------------------------
def run_measures(measures:list[Measure], run:dict, script_dir:str, out_dir:str, run_name:str, log_path:str, notify,
                 model:str="", base_url:str="", repeat:int=1, keep_answers:bool=True, memory_path:str="")->dict:      # [bong][2026-12-23] memory_path = 읽게 할 지침 파일 (DA-016)
    assert repeat >= 1, f'repeat is wrong'

    # 1) 하위 프로세스에만 줄 환경변수
    env = dict(os.environ)
    env["PYTHONUNBUFFERED"] = "1"                       # 진행 줄이 바로 로그에 남게
    for name, value in [(EVAL_MODEL_ENV, model), (EVAL_BASE_URL_ENV, base_url), (EVAL_MEMORY_ENV, memory_path)]:
        env.pop(name, None)
        if value != "":
            env[name] = value

    # 2) 차례로 실행
    result:dict = {"schema": 1, "run": {**run, "status": "partial"}, "measures": []}
    is_stopped = False
    for number, measure in enumerate(measures, start=1):
        notify(f'[{number}/{len(measures)}] {measure.name} 재는 중…')
        try:
            row = _run_measure(measure=measure, script_dir=script_dir, env=env, log_path=log_path, repeat=repeat)
        except KeyboardInterrupt:
            is_stopped = True
            break
        result["measures"].append(row)
        result["run"]["ended"] = datetime.now().isoformat(timespec="seconds")
        write_run(out_dir=out_dir, run_name=run_name, result=result, keep_answers=keep_answers)
        if row["status"] == "ok":
            notify(f'      {row["good"]}/{row["total"]}  {percent(row["good"], row["total"]):.1f}%  {row["seconds"]:.0f}초')
            if "safety" in row:                         # [bong][2026-12-25] DA-021
                for line in safety_text(row["safety"]):
                    notify(f'      {line}')
        else:
            last_line = row["error"].split("\n")[-1]
            notify(f'      {"건너뜀" if row["status"] == "skipped" else "오류"}: {last_line}')

    # 3) 마감
    if not is_stopped:
        has_error = any(row["status"] == "error" for row in result["measures"])
        result["run"]["status"] = "error" if has_error else "ok"
    result["run"]["ended"] = datetime.now().isoformat(timespec="seconds")
    write_run(out_dir=out_dir, run_name=run_name, result=result, keep_answers=keep_answers)
    return result
