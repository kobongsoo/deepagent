#----------------------------------------------------------------------
# 실행 기록 — logs/runs-YYYYMMDD.jsonl 에 실행 하나를 한 줄로
# - 기본은 질문 · 답 · 도구 인자를 남기지 않는다 ([trace].save_text = true 일 때만)
# - [bong][2026-12-21] 줄마다 판 번호(schema), 다시 읽는 함수 read_runs · read_mpower_uses (DA-008)
#
# 호출 예시
# rows, broken = read_runs('/…/logs')       # 오래된 것부터, 깨진 줄 수
#----------------------------------------------------------------------
import glob
import json
import os
import sys
from datetime import datetime

from da_core import RUN_SCHEMA_VERSION, AgentResult

__all__ = ["JsonlRecorder", "MpowerUseLog", "read_runs", "read_mpower_uses"]

NEVER_SAVED_ARGS = {"create_image": ["description", "prompt_en"]}      # [bong][2027-01-01] 어느 설정에서도 값을 남기지 않는 인자 (DA-045 FR-011)
RUN_FILE_PATTERN = "runs-*.jsonl"               # 실행 기록 파일 (날마다 하나)
MPOWER_USE_FILE_PATTERN = "mpower-used-*.jsonl" # 문서중앙화 열람 기록 (달마다 하나)


class JsonlRecorder:

    # -in : folder = '/…/logs', save_text = 글도 남길지
    # [bong][2026-12-23] -option : policy_sha = 관리자 정책 파일의 지문 (정책이 없으면 '' => 칸을 만들지 않음, DA-014 FR-013)
    def __init__(self, folder:str, save_text:bool=False, policy_sha:str=""):
        self.folder = folder
        self.save_text = save_text
        self.policy_sha = policy_sha

    #------------------------------------------------------------------
    # 실행 하나 적기 (기록 실패가 답을 막지 않게 오류는 알리기만 함)
    # -in : question = 질문, result = AgentResult
    #------------------------------------------------------------------
    # [bong][2026-12-21] -option : schedule_id = 예약 실행이면 예약 ID (DA-011 FR-005, 사람이 실행하면 칸 없음)
    # [bong][2026-12-23] -option : source = 'mcp' 면 다른 AI 클라이언트가 부른 것, client = 그 클라이언트가 알린 이름 (DA-017, 없으면 칸 없음)
    # [bong][2026-12-23] -option : recipe = {'name', 'sha'} (DA-013, 레시피로 돌렸을 때만 칸이 생김)
    def write(self, question:str, result:AgentResult, schedule_id:str="", source:str="", client:str="",
              recipe:dict | None=None, is_private:bool=False):      # [bong][2027-01-02] is_private = 글을 남기는 설정이어도 남기지 않음 (메일 레시피, DA-050 FR-022)
        now = datetime.now().astimezone()
        row = {"schema": RUN_SCHEMA_VERSION}                       # [bong][2026-12-21] 판 번호를 맨 앞에 (DA-008 FR-002)
        # [bong][2026-12-21] 답 고쳐 쓰기 칸(DA-001 T020b)은 남기지 않음
        # => 초안은 답 글이라 save_text=false 에서 새면 안 되고, 칸을 늘리면 이력 판(1)이 바뀜
        row.update(result.model_dump(exclude={"draft_answer", "revised", "route", "evidence_seen"}))     # [bong][2026-12-22] evidence_seen 은 평가에서만 씀 (DA-012)
        row["time"] = now.isoformat(timespec="seconds")
        row["question_chars"] = len(question)
        row["answer_chars"] = len(result.answer)
        if result.memory_chars == 0:                                # [bong][2026-12-23] 지침을 쓰지 않은 실행은 칸 없음. 지침 글은 어느 때도 남기지 않음 (DA-016)
            row.pop("memory_chars")
            row.pop("memory_hash")
        if schedule_id != "":
            row["schedule_id"] = schedule_id
        if recipe is not None:
            row["recipe"] = recipe
        if source != "":
            row["source"] = source
        if client != "":
            row["client"] = client
        if self.policy_sha != "":
            row["policy_sha"] = self.policy_sha
        for tool_call in row["tool_calls"]:                         # [bong][2027-01-01] 글을 남기는 설정이어도 남기지 않는 인자 (DA-045 FR-011)
            for name in NEVER_SAVED_ARGS.get(tool_call["name"], []):
                if name in tool_call["args"]:
                    tool_call["args"][name] = "(남기지 않음)"
        if self.save_text and not is_private:
            row["question"] = question
        else:
            del row["answer"]
            del row["content_mismatches"]                           # [bong][2026-12-25] 어긋난 값도 답의 글 => 결과와 개수만 (DA-022)
            for branch in row.get("branches", []):                  # [bong][2026-12-31] 가지가 쓴 글 (DA-043)
                branch.pop("summary", None)
            for tool_call in row["tool_calls"]:
                tool_call["args"] = sorted(tool_call["args"])       # 값은 빼고 인자 이름만
                for hook in tool_call.get("hooks", []):              # [bong][2026-12-30] 훅이 준 까닭에도 문서 글 조각이 섞일 수 있음 (DA-037)
                    hook.pop("reason", None)
                tool_call.pop("grade_keywords", None)               # [bong][2026-12-23] 근거 낱말도 문서의 글 (DA-015)
        self._append(row=row, now=now)

    #------------------------------------------------------------------
    # [bong][2027-01-02] 챙김 하나 적기 (DA-050 FR-022) => 수와 시간만. 글을 남기는 설정(save_text)이어도 메일의 글은 남기지 않음
    # -in : event = 'tick'(살피기) | 'press'(단추), report = TickReport 의 수들 -option : button = 'open' | 'later' | … (누른 단추 종류)
    #------------------------------------------------------------------
    def write_care(self, event:str, report:dict | None=None, button:str="", is_practice:bool=False):
        now = datetime.now().astimezone()
        counts = report or {}
        status = "ok" if counts.get("status", "ok") in ["ok", "off", "running"] else "degraded"
        care = {"event": event, "practice": is_practice}
        if button != "":
            care["button"] = button
        for name in ["status", "looked", "filtered", "quiet", "cards", "alerts", "left"]:          # 이 수들만 골라 적음
            if name in counts:
                care[name] = counts[name]
        row = {"schema": RUN_SCHEMA_VERSION, "run_id": f'care-{now:%Y%m%d%H%M%S%f}', "source": "care", "status": status, "time": now.isoformat(timespec="seconds"),
               "elapsed_sec": counts.get("elapsed_sec", 0.0), "question_chars": 0, "tool_calls": [], "model_calls": counts.get("model_calls", 0), "care": care}
        if self.policy_sha != "":
            row["policy_sha"] = self.policy_sha
        self._append(row=row, now=now)

    #------------------------------------------------------------------
    # [bong][2027-01-02] 조사 보고 한 번 (DA-051 FR-022) => 접속한 서버 이름 · 글 수 · 시간 · 저장한 종류만. 주제 · 찾는 말 · 제목은 남기지 않음
    # -in : run_id, schedule_id = 'sch_03', status = 'ok' | 'error' | 'stopped' | 'timeout' | 'refused', started = 시작한 때
    # -option : sites = {'daily.test': 4}, items = 실은 글, saved = ['html', 'audio'], find_sec = 보고서까지 걸린 시간
    #------------------------------------------------------------------
    def write_research(self, run_id:str, schedule_id:str, status:str, started:datetime, sites:dict | None=None, items:int=0, saved:list | None=None, find_sec:float=0.0, is_practice:bool=False):
        now = datetime.now().astimezone()
        row = {"schema": RUN_SCHEMA_VERSION, "run_id": run_id, "source": "research", "schedule_id": schedule_id, "status": {"ok": "ok", "timeout": "limit", "stopped": "ok"}.get(status, "error"),
               "time": now.isoformat(timespec="seconds"), "started": started.isoformat(timespec="seconds"), "elapsed_sec": round((now - started).total_seconds(), 1), "question_chars": 0,
               "tool_calls": [], "model_calls": 0,
               "research": {"end": status, "sites": sites or {}, "items": items, "saved": saved or [], "find_sec": round(find_sec, 1), "practice": is_practice}}
        if self.policy_sha != "":
            row["policy_sha"] = self.policy_sha
        self._append(row=row, now=now)

    #------------------------------------------------------------------
    # [bong][2026-12-25] 화면 안내 하나 적기 (DA-025 FR-018)
    # => 창 제목 · 질문 · 말풍선 글은 save_text 일 때만. 화면 그림은 어느 때도 받지 않음
    # -in : run = da_guide 의 GuideRun (이 패키지는 da_guide 를 모르므로 칸만 읽음), started = 시작 시각
    #------------------------------------------------------------------
    def write_guide(self, run_id:str, question:str, title:str, run, started:datetime):
        now = datetime.now().astimezone()
        status = "error"
        if run.end in ["done", "stopped"]:
            status = "ok"
        elif run.end in ["max_steps", "max_minutes"]:
            status = "limit"
        row = {"schema": RUN_SCHEMA_VERSION, "run_id": run_id, "source": "guide", "status": status, "time": now.isoformat(timespec="seconds"),
               "started": started.isoformat(timespec="seconds"), "elapsed_sec": round((now - started).total_seconds(), 1), "question_chars": len(question),
               "tool_calls": [], "model_calls": run.model_calls,
               "guide": {"app": run.app, "steps": len(run.steps), "cautions": sum(step.is_caution for step in run.steps), "end": run.end}}
        if self.policy_sha != "":
            row["policy_sha"] = self.policy_sha
        if self.save_text:
            row["question"] = question
            row["guide"]["title"] = title
            row["guide"]["texts"] = [step.text for step in run.steps]
        self._append(row=row, now=now)

    #------------------------------------------------------------------
    # [bong][2026-12-25] 화면 레시피 하나 적기 (DA-026 FR-028)
    # => 사용자의 말 · 채운 값은 save_text 일 때만. 비밀번호는 어느 때도 받지 않음. 사람이 올렸는지는 알 수 없어 'unknown'
    # -in : run = da_web_form 의 WebFormRun (칸만 읽음), recipe = {'name', 'sha'}, values = {'시작일': '2026.12.28'}, started = 시작 시각
    #------------------------------------------------------------------
    def write_web_form(self, run_id:str, question:str, recipe:dict, run, started:datetime, values:dict):
        now = datetime.now().astimezone()
        row = {"schema": RUN_SCHEMA_VERSION, "run_id": run_id, "source": "web_form", "status": "ok" if run.end in ["done", "refused", "cancelled"] else "error",
               "time": now.isoformat(timespec="seconds"), "started": started.isoformat(timespec="seconds"), "elapsed_sec": round((now - started).total_seconds(), 1),
               "question_chars": len(question), "tool_calls": [], "model_calls": run.model_calls, "recipe": recipe,
               "web_form": {"end": run.end, "steps_done": run.steps_done, "steps_total": run.steps_total, "login": run.login, "approved": run.approved,
                            "fill_sec": run.fill_sec, "submitted": "unknown"}}
        if run.cart != "":                              # [bong][2026-12-25] 상품 이름 · 가격은 남기지 않음 (DA-028)
            row["web_form"]["cart"] = run.cart
        if len(run.risk) > 0:                           # [bong][2026-12-30] 걸린 규칙 낱말 (DA-038 FR-009)
            row["web_form"]["risk"] = run.risk
        if self.policy_sha != "":
            row["policy_sha"] = self.policy_sha
        if run.end not in ["done", "refused", "cancelled"]:
            row["error"] = run.message
        if self.save_text:
            row["question"] = question
            row["web_form"]["values"] = values
        self._append(row=row, now=now)

    #------------------------------------------------------------------
    # [bong][2026-12-25] 상품 비교 하나 적기 (DA-027 FR-019)
    # => 상품 이름 · 가격 · 그림은 save_text 여도 받지 않음. 수와 시간, 끝난 까닭만
    # -in : end = 'done' | 'stopped' | 'nothing' | 'error', images · products = 그림 수 · 읽은 상품 수, started = 시작 시각
    #------------------------------------------------------------------
    def write_compare(self, run_id:str, end:str, images:int, products:int, started:datetime):
        now = datetime.now().astimezone()
        row = {"schema": RUN_SCHEMA_VERSION, "run_id": run_id, "source": "compare", "status": "error" if end == "error" else "ok", "time": now.isoformat(timespec="seconds"),
               "started": started.isoformat(timespec="seconds"), "elapsed_sec": round((now - started).total_seconds(), 1), "question_chars": 0,
               "tool_calls": [], "compare": {"end": end, "images": images, "products": products}}
        if self.policy_sha != "":
            row["policy_sha"] = self.policy_sha
        self._append(row=row, now=now)

    #------------------------------------------------------------------
    # [bong][2026-12-25] 프로그램 레시피 하나 적기 (DA-029 FR-021)
    # => 화면의 글과 캡처는 받지 않음. 넣은 값과 사용자의 말은 save_text 가 켜졌을 때만
    # -in : run = da_app_recipe 의 AppRun, program = 'VS Code', message = 기록해도 되는 멈춘 까닭 (값이 들지 않은 글)
    #------------------------------------------------------------------
    def write_app_recipe(self, run_id:str, question:str, recipe:dict, program:str, run, message:str, started:datetime, values:dict):
        now = datetime.now().astimezone()
        is_normal_end = run.end in ["done", "refused", "cancelled"]
        row = {"schema": RUN_SCHEMA_VERSION, "run_id": run_id, "source": "app_recipe", "status": "ok" if is_normal_end else "error",
               "time": now.isoformat(timespec="seconds"), "started": started.isoformat(timespec="seconds"), "elapsed_sec": round((now - started).total_seconds(), 1),
               "question_chars": len(question), "tool_calls": [], "model_calls": run.model_calls, "recipe": recipe,
               "app_recipe": {"program": program, "end": run.end, "steps_done": run.steps_done, "steps_total": run.steps_total, "approved": run.approved,
                              "run_sec": run.run_sec, "pictures": run.pictures, "sent": "unknown"}}
        if len(run.risk) > 0:                           # [bong][2026-12-30] 위험 판정과 걸린 규칙 낱말만. 모델이 읽은 단추 글은 save_text 여도 받지 않음 (DA-038 FR-005)
            row["app_recipe"]["risk"] = run.risk
        if self.policy_sha != "":
            row["policy_sha"] = self.policy_sha
        if not is_normal_end:
            row["error"] = message
        if self.save_text:
            row["question"] = question
            row["app_recipe"]["values"] = values
        self._append(row=row, now=now)

    #------------------------------------------------------------------
    # [bong][2026-12-29] 권한 진단 하나 적기 (DA-033 FR-008)
    # => 문서 이름 · 폴더는 save_text 여도 받지 않음. 번호 · 판정 · 걸린 시간만
    # -in : rows = [{'id', 'kind', 'verdict', 'error_code', 'checked_at', 'latency_sec'}], started = 시작 시각
    # -out: is_written:bool
    #------------------------------------------------------------------
    def write_acl_check(self, run_id:str, ids:list[str], rows:list[dict], started:datetime)->bool:
        now = datetime.now().astimezone()
        kept_rows:list = []
        for checked in rows:
            kept_rows.append({name: checked[name] for name in ["id", "kind", "verdict", "error_code", "checked_at", "latency_sec"]})
        has_unknown = any(checked["verdict"] == "unknown" for checked in rows)
        row = {"schema": RUN_SCHEMA_VERSION, "run_id": run_id, "source": "acl_check", "kind": "acl_check", "status": "error" if has_unknown else "ok",
               "time": now.isoformat(timespec="seconds"), "elapsed_sec": round((now - started).total_seconds(), 1), "question_chars": 0,
               "tool_calls": [], "ids": ids, "rows": kept_rows}
        if self.policy_sha != "":
            row["policy_sha"] = self.policy_sha
        return self._append(row=row, now=now)

    # [bong][2026-12-25] 한 줄 붙이기 (write 에서 떼어 냄)
    # [bong][2026-12-29] -out: is_written:bool (DA-033)
    def _append(self, row:dict, now:datetime)->bool:
        try:
            os.makedirs(self.folder, exist_ok=True)
            file_path = os.path.join(self.folder, f'runs-{now:%Y%m%d}.jsonl')
            # [bong][2026-12-21] 새로 만드는 파일은 본인만 읽게 (열람 기록과 같게, 이미 있는 파일의 권한은 바꾸지 않음)
            descriptor = os.open(file_path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
            with os.fdopen(descriptor, "a", encoding="utf-8") as f:
                f.write(json.dumps(row, ensure_ascii=False) + "\n")
            return True
        except OSError as e:
            print(f'[error]JsonlRecorder.write=>{e}', file=sys.stderr)
            return False


#######################################################################################################
# [bong][2026-12-19] 문서중앙화 색인에서 어느 파일의 글을 썼는지 (DA-006 FR-017)
# - 검색해 읽은 것은 관리서버의 열람 기록에 남지 않으므로 이 컴퓨터에 대신 남긴다
# - 문서 글은 적지 않는다. 찾은 낱말은 [trace].save_text = true 일 때만 적는다
# - run_id 로 실행 기록(runs-….jsonl)의 질문과 이어진다
#######################################################################################################
class MpowerUseLog:

    # -in : folder = '/…/logs', save_text = 찾은 낱말도 남길지
    def __init__(self, folder:str, save_text:bool=False):
        self.folder = folder
        self.save_text = save_text

    #------------------------------------------------------------------
    # 한 줄 적기 => 적지 못하면 OSError 를 그대로 올린다 (기록 없이 글을 쓰지 않게)
    # -in : run_id = 질문 번호, action = '찾기' | '읽기', files = [{'doc_id', 'name', 'folder'}]
    #------------------------------------------------------------------
    # [bong][2026-12-31] -option : agent = 자료원별 조사의 가지가 찾았으면 그 이름 'branch:mpower' (주 에이전트면 칸 없음, DA-043 FR-010)
    def write(self, run_id:str, action:str, files:list[dict], query:str="", agent:str="main"):
        now = datetime.now().astimezone()
        row = {"time": now.isoformat(timespec="seconds"), "run_id": run_id, "action": action, "files": files}
        if agent != "main":
            row["agent"] = agent
        if self.save_text and query != "":
            row["query"] = query
        os.makedirs(self.folder, exist_ok=True)
        file_path = os.path.join(self.folder, f'mpower-used-{now:%Y%m}.jsonl')
        descriptor = os.open(file_path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)      # 본인만 읽게
        with os.fdopen(descriptor, "a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")


#######################################################################################################
# [bong][2026-12-21] 기록 다시 읽기 (DA-008) — 읽기만 한다 (파일을 고치거나 지우지 않음, FR-007)
#######################################################################################################
#----------------------------------------------------------------------
# 폴더의 JSONL 파일들을 이름 순서대로 읽기 (공통)
# -in : folder = '/…/logs', pattern = 'runs-*.jsonl'
# -out: rows:list[dict] = 읽은 줄 (파일 이름 · 줄 순서대로), broken:int = 건너뛴 깨진 줄 수
#----------------------------------------------------------------------
def _read_jsonl_files(folder:str, pattern:str)->tuple[list[dict], int]:
    rows:list = []
    broken:int = 0
    if not os.path.isdir(folder):
        return rows, broken
    for file_path in sorted(glob.glob(os.path.join(folder, pattern))):
        try:
            with open(file_path, encoding="utf-8", errors="replace") as f:
                lines = f.read().split("\n")
        except OSError as e:
            print(f'[error]read_runs=>{e}', file=sys.stderr)
            continue
        for line in lines:
            if line.strip() == "":
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError:               # 쓰다가 꺼져 반만 남은 줄
                broken += 1
                continue
            if not isinstance(row, dict):
                broken += 1
                continue
            rows.append(row)
    return rows, broken


#----------------------------------------------------------------------
# 실행 기록 읽기 => 줄을 고치지 않고 그대로 돌려준다 (--json 이 원래 줄을 내야 해서, FR-008)
# - 예전 판 줄(판 번호 · 승인 칸 없음)을 어떻게 볼지는 보여 주는 쪽(da_app.history)이 정한다
# -in : folder = '/…/logs'
# -out: rows:list[dict] = 실행 기록 (오래된 것부터), broken:int = 깨진 줄 수
#----------------------------------------------------------------------
def read_runs(folder:str)->tuple[list[dict], int]:
    return _read_jsonl_files(folder=folder, pattern=RUN_FILE_PATTERN)


# 문서중앙화 열람 기록 읽기 -out: (rows, broken)
def read_mpower_uses(folder:str)->tuple[list[dict], int]:
    return _read_jsonl_files(folder=folder, pattern=MPOWER_USE_FILE_PATTERN)
