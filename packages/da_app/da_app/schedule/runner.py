#----------------------------------------------------------------------
# 예약 하나 실행 (DA-011) — OS 스케줄러가 'deepagent schedule run <ID> --scheduled' 로 부른다
# - 읽기 도구만 켠 에이전트(쓰기 · 외부 저장 도구 없음, 문서중앙화 뺌)를 승인 없이(approver=None) 만들어 묻는다
# - 결과(질문 · 답 · 근거 · 상태 · run_id)는 에이전트 도구가 아니라 이 코드가 새 md 파일로 저장한다 (덮어쓰기 없음)
# - 같은 예약이 아직 도는 중이면 겹쳐 돌리지 않고 건너뛴다 (잠금 파일)
# - OS 가 부른 실행이 예정 시각보다 많이 늦으면(잠자기에서 깨어남 등) 건너뛴다 => launchd 는 깨어나면 놓친 실행을 한 번 돌림
#
# 호출 예시
# outcome = await run_schedule(make_agent=app.make_agent, item=store.get('sch_01'), store=store, recorder=recorder,
#                              now=datetime.now().astimezone(), scheduled=True, skip_if_late_min=15)
#----------------------------------------------------------------------
import contextlib
import os
import sys
import uuid
from dataclasses import dataclass
from datetime import datetime

from da_core import AgentResult

from ..recipes import RecipeError, recipe_question
from .store import ScheduleStore
from .timing import latest_due, parse_every

__all__ = ["run_schedule", "RunOutcome", "format_result_md", "schedule_lock", "MPOWER_BLOCKS", "READ_ONLY_NOTE"]

MPOWER_BLOCKS = ["mpower", "mpower_save"]    # 브라우저 허용이 필요한 연결이라 예약 실행에서는 뺌 (FR-003, 1단계)
READ_ONLY_NOTE = "예약 실행은 읽기만 합니다 (파일 저장 · 문서중앙화 저장 도구 없음)"


@dataclass
class RunOutcome:
    status:str                                # 'ok' · 'degraded' · 'limit' · 'error' · 'skipped_running' · 'skipped_late'
    result:AgentResult | None = None
    file_path:str = ""
    message:str = ""


#----------------------------------------------------------------------
# 겹침 막기 잠금 => 잡으면 파일 객체, 이미 잡혀 있으면 None
#----------------------------------------------------------------------
def _try_lock(lock_path:str):
    os.makedirs(os.path.dirname(lock_path), mode=0o700, exist_ok=True)
    handle = open(lock_path, "a+")
    try:
        if sys.platform.startswith("win"):
            import msvcrt
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        handle.close()
        return None
    return handle


def _unlock(handle):
    with contextlib.suppress(OSError):
        if sys.platform.startswith("win"):
            import msvcrt
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
    handle.close()


# [bong][2027-01-02] 예약 하나의 잠금 (DA-051 도 함께 씀) => with schedule_lock(store, 'sch_01') as is_mine: (다른 곳에서 도는 중이면 False)
@contextlib.contextmanager
def schedule_lock(store:ScheduleStore, schedule_id:str):
    handle = _try_lock(os.path.join(os.path.dirname(store.path), "locks", f'{schedule_id}.lock'))
    try:
        yield handle is not None
    finally:
        if handle is not None:
            _unlock(handle)


#----------------------------------------------------------------------
# 결과 md 글
# -in : item = 예약, result = AgentResult, started = 시작 시각
# [bong][2026-12-24] -option : recipe = 이번에 돌린 Recipe (못 읽었거나 레시피 예약이 아니면 None, DA-013)
#----------------------------------------------------------------------
def format_result_md(item:dict, result:AgentResult, started:datetime, recipe=None)->str:
    lines:list = []
    lines.append(f'# 예약 {item["id"]} 결과 — {started:%Y-%m-%d %H:%M}')
    lines.append("")
    if item.get("recipe") is None:
        lines.append(f'- 질문: {item["question"]}')
    else:
        saved = item["recipe"]
        sha = saved["sha"] if recipe is None else recipe.sha
        changed = "" if sha == saved["sha"] else f' — 등록한 뒤 레시피 파일이 바뀜 (등록할 때 {saved["sha"]})'
        lines.append(f'- 레시피: {saved["name"]} (지문 {sha}){changed}')
        lines.append(f'- 덧붙인 말: {item["question"] or "(없음)"}')
    lines.append(f'- 주기: {item.get("every", "")}')
    lines.append(f'- 상태: {result.status} · {result.elapsed_sec:.1f}초 · run_id {result.run_id}')
    if result.error:
        lines.append(f'- 오류: {result.error}')
    if result.citation_ok is False:
        lines.append(f'- 주의: 도구 결과에 없는 근거를 인용함 ({", ".join(result.bad_citations)})')
    lines.append(f'- {READ_ONLY_NOTE}')
    lines.append("")
    lines.append("## 답")
    lines.append("")
    if result.answer.strip():
        lines.append(result.answer.strip())
    else:
        lines.append("(답 없음)")
    lines.append("")
    lines.append("## 근거")
    lines.append("")
    if len(result.evidence) == 0:
        lines.append("(인용한 문서 없음)")
    for evidence in result.evidence:
        place = evidence.section_path
        if evidence.page is not None:
            place = f'{place} · {evidence.page}쪽'.strip(" ·")
        line = f'- [{evidence.doc_id}] {evidence.title}'
        if place:
            line += f' > {place}'
        if line not in lines:                           # [bong][2026-12-29] 같은 동영상을 두 시간에서 찾으면 근거가 둘 => 한 번만 적음
            lines.append(line)
    return "\n".join(lines) + "\n"


#----------------------------------------------------------------------
# 결과 파일 저장 => sch_01_20261228-0900.md, 같은 분에 또 돌면 -2 · -3 을 붙임 (덮어쓰지 않음, FR-004)
#----------------------------------------------------------------------
def _save_result(output_dir:str, schedule_id:str, started:datetime, text:str)->str:
    from da_tool_document.write_file import save_new_file      # 앱이 쓰는 저장 함수 (덮어쓰기 없음 · 링크 바뀜 검사)

    data = text.encode("utf-8")
    base_name = f'{schedule_id}_{started:%Y%m%d-%H%M}'
    for number in range(1, 100):
        suffix = "" if number == 1 else f'-{number}'
        try:
            return save_new_file(output_dir, f'{base_name}{suffix}.md', data)
        except FileExistsError:
            continue
    raise OSError(0, f'결과 파일 이름을 정할 수 없음: {base_name}')


#----------------------------------------------------------------------
# [bong][2026-12-24] 예약의 질문이나 레시피로 묻기 (DA-013 2단계)
# => 레시피가 없어졌거나 저장 도구가 더해졌으면 묻지 않고, 까닭을 결과로 돌려줌 (사용자가 결과 파일에서 보게)
# -out: (recipe | None, result:AgentResult)
#----------------------------------------------------------------------
async def _ask(make_agent, item:dict, open_recipe)->tuple:
    options:dict = {"approver": None, "read_only": True, "without": MPOWER_BLOCKS}
    if item.get("recipe") is None:
        return None, await make_agent(**options).ask(question=item["question"])
    try:
        recipe = open_recipe(item["recipe"]["name"])
    except RecipeError as e:
        return None, AgentResult(run_id=uuid.uuid4().hex, status="error", error=str(e))
    agent = make_agent(recipe=recipe, **options)
    return recipe, await agent.ask(question=recipe_question(recipe=recipe, extra=item["question"]), topic=item["question"])


#----------------------------------------------------------------------
# 예약 하나 실행
# -in : make_agent = App.make_agent, item = 예약, store = ScheduleStore, recorder = JsonlRecorder, now = 시작 시각
# -option : scheduled = OS 가 불렀는지 (True 면 늦은 실행 건너뜀), skip_if_late_min = 건너뛸 늦음(분), notify = 알림
# [bong][2026-12-24] -option : open_recipe = 이름 → Recipe (예약에 쓸 수 없으면 RecipeError). 레시피 예약일 때만 부름 (DA-013)
# -out: RunOutcome
#----------------------------------------------------------------------
async def run_schedule(make_agent, item:dict, store:ScheduleStore, recorder, now:datetime, scheduled:bool=False,
                       skip_if_late_min:int=15, notify=print, open_recipe=None)->RunOutcome:
    assert item, f'item is empty'
    assert "order" not in item, f'item is wrong'         # [bong][2027-01-02] 조사 보고는 research_run 이 돌림 (DA-051)
    schedule_id = item["id"]

    # 1) 늦게 깨어난 OS 실행은 건너뜀 (사람이 바로 돌린 것은 언제든 실행)
    if scheduled:
        due = latest_due(parse_every(item["every"]), now)
        late_min = (now - due).total_seconds() / 60
        if late_min > skip_if_late_min:
            message = f'예정 {due:%m-%d %H:%M} 보다 {late_min:.0f}분 늦어 건너뜀 (PC 꺼짐 · 잠자기)'
            store.set_last(schedule_id, {"time": now.isoformat(timespec="seconds"), "status": "skipped_late",
                                         "run_id": "", "file": "", "message": message})
            notify(f'[예약] {schedule_id} {message}')
            return RunOutcome(status="skipped_late", message=message)

    # 2) 겹침 막기
    lock_path = os.path.join(os.path.dirname(store.path), "locks", f'{schedule_id}.lock')
    lock = _try_lock(lock_path)
    if lock is None:
        message = "앞 실행이 아직 도는 중이라 건너뜀"
        notify(f'[예약] {schedule_id} {message}')
        return RunOutcome(status="skipped_running", message=message)

    try:
        # 3) 읽기 전용 에이전트로 묻기 (승인할 사람이 없으므로 approver=None — 이중 안전)
        notify(f'[예약] {schedule_id} 실행: {item["every"]}')
        recipe, result = await _ask(make_agent=make_agent, item=item, open_recipe=open_recipe)

        # 4) 실행 기록 (기록 실패는 답을 막지 않음)
        used_recipe = {} if recipe is None else {"recipe": {"name": recipe.name, "sha": recipe.sha}}
        recorder.write(question=item["question"], result=result, schedule_id=schedule_id, **used_recipe)

        # 5) 결과 md (등록 때 승인받은 폴더)
        text = format_result_md(item=item, result=result, started=now, recipe=recipe)
        file_path = _save_result(output_dir=item["output_dir"], schedule_id=schedule_id, started=now, text=text)
        notify(f'[저장] {file_path}')

        store.set_last(schedule_id, {"time": now.isoformat(timespec="seconds"), "status": result.status,
                                     "run_id": result.run_id, "file": file_path})
        return RunOutcome(status=result.status, result=result, file_path=file_path)
    finally:
        _unlock(lock)
