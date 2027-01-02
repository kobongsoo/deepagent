#----------------------------------------------------------------------
# 웹 화면 [알림] 의 되풀이하는 일 (DA-052 US3 T018 · T032) — 답 적기 · 예약 확인과 등록 · 지금 하기 · 레시피로 넘기기
# - 예약은 찾기(질문)만. 만들거나 올리는 일은 사람이 허락해야 해서 예약으로 만들지 않고 까닭을 말한다
# - 등록 전에 질문 · 시각 · 결과 폴더를 보이고, 보인 것과 다르면 등록하지 않는다
# - [지금 하기] · [레시피로 만들기]는 입력창에 넣을 글만 준다. 보내는 것은 사용자가 한다
#--------------------------------------------------------------------------------
# 호출 예시
# page = RepeatPage(config=config, store=store, cards=cards, now_of=now_of, config_path='')
# routes += repeat_routes(page=page, found=found, body_of=body_of)
#--------------------------------------------------------------------------------
import asyncio
import re
from datetime import datetime

from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route

from da_core import ConfigError
from da_worklog import Rhythm, WorkStore, due_day, short_name

from ..care_flags import is_practice
from ..care_repeat import answer_repeat, rhythm_of
from ..policy import check_output_dir, policy_report
from ..recipes.store import RecipeError, open_read_only_recipe
from ..research_cli import install_schedule
from ..schedule import ScheduleStore, SchedulerError, parse_every, pick_scheduler
from ..schedule_cli import schedule_file, schedule_settings
from .schedule import _day_text, _next_due

__all__ = ["RepeatPage", "repeat_routes"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
CLOCK = re.compile(r"(?:[01]\d|2[0-3]):[0-5]\d")
WEEKDAYS = "월화수목금토일"
ANSWER_TEXTS = {"": "아직 고르지 않음", "remind": "알려만 주기", "schedule": "예약함", "no": "권하지 않음"}
TOOL_WORDS = {"search_docs": "사내 문서 찾기", "survey_documents": "문서 전체 훑기", "create_document": "문서 저장", "create_image": "그림 만들기", "create_audio": "음성 만들기", "create_chart": "차트 만들기"}


# 주기 → 예약의 글 -in : clock = '09:20' -out: '매주 월 09:20' (29 ~ 31일은 달마다 없어 28일로)
def every_text(rhythm:Rhythm, clock:str)->str:
    day = {"day": "매일", "week": f'매주 {WEEKDAYS[rhythm.weekday]}', "month": f'매월 {min(rhythm.day, 28)}일'}[rhythm.kind]
    return f'{day} {clock}'


class RepeatPage:

    # -in : now_of = 지금 시각을 주는 함수, config_path = --config 로 준 파일 (스케줄러에 등록할 때) -option : scheduler = 시험에서 바꿔 넣음
    def __init__(self, config:dict, store:WorkStore, cards, now_of, config_path:str="", scheduler=None):
        self.config, self.store, self.cards, self.now_of, self.config_path, self.scheduler = config, store, cards, now_of, config_path, scheduler

    # [한 일]에 보일 줄들
    def rows(self)->list[dict]:
        now = self.now_of()
        shown:list = []
        for row in self.store.repeats():
            rhythm = rhythm_of(row)
            due = due_day(rhythm, now.date())
            shown.append({"id": row["id"], "name": short_name(row), "when": rhythm.text(), "days": " · ".join(f'{day.month}/{day.day}' for day in rhythm.dates[-3:]),
                          "next": f'{due.month}/{due.day}({WEEKDAYS[due.weekday()]})', "answer": row["answer"], "answer_text": ANSWER_TEXTS[row["answer"]], "can_schedule": row["kind"] == "찾기"})
        return shown

    def row(self, repeat_id:int)->dict:
        row = self.store.repeat(repeat_id)
        if row is None:
            raise LookupError("없는 기록입니다. 이미 지웠을 수 있습니다")
        return row

    def answer(self, repeat_id:int, answer):
        if answer not in ["remind", "no", ""]:
            raise ValueError("answer 는 remind · no 여야 합니다")
        self.row(repeat_id)
        answer_repeat(store=self.store, cards=self.cards, repeat_id=repeat_id, answer=answer, now=self.now_of())

    # 입력창에 넣을 글 => 지난번에 부탁한 말 그대로
    def start(self, repeat_id:int)->dict:
        row = self.row(repeat_id)
        return {"text": row["request"], "files": [], "note": "" if row["request"] != "" else f'{row["recipe"]} 레시피로 하던 일입니다'}

    # [레시피] 탭에 넣을 글 => 이름과 늘 하던 차례
    def recipe_text(self, repeat_id:int)->dict:
        row = self.row(repeat_id)
        if row["tools"] == []:
            raise ValueError("세 번 모두 같은 차례로 한 일이 아니어서 레시피로 권하지 않습니다")
        steps = " → ".join(TOOL_WORDS.get(name, name) for name in row["tools"])
        return {"text": f'{short_name(row)} 레시피 만들어줘. 늘 하던 차례: {steps}. 늘 부탁하던 말: "{row["request"]}"'}

    #==================================================================
    # 예약으로 만들기
    #==================================================================
    #------------------------------------------------------------------
    # 확인할 내용 -in : clock = '09:20' ('' 이면 늘 하던 때) -out: {'question', 'recipe', 'every', 'next', 'folder', 'clock', 'notes'}
    #------------------------------------------------------------------
    def plan(self, repeat_id:int, clock:str="")->dict:
        row = self.row(repeat_id)
        if row["kind"] != "찾기":
            raise ValueError("만들거나 올리는 일은 사람이 허락해야 해서 예약으로는 못 합니다. [알려만 주기]를 골라 주세요")
        clock = clock or row["clock"]
        if CLOCK.fullmatch(clock) is None:
            raise ValueError("시각은 09:20 처럼 적어 주세요")
        if row["recipe"] != "":
            try:
                open_read_only_recipe(config=self.config, name=row["recipe"])
            except RecipeError as e:
                raise ValueError(str(e)) from None
        rhythm, now = rhythm_of(row), self.now_of()
        every = every_text(rhythm, clock)
        notes = ["읽기만 합니다. 결과는 실행마다 새 파일로 저장합니다", "PC 가 꺼져 있던 시각의 실행은 건너뜁니다"]
        if rhythm.kind == "day":
            notes.append("주말에도 돕니다")
        if rhythm.kind == "month" and rhythm.day > 28:
            notes.append("달마다 있는 날까지만 되어 28일에 돕니다")
        settings = schedule_settings(self.config)
        check_output_dir(report=policy_report(self.config), output_dir=settings["output_dir"], label="[schedule].output_dir")
        return {"question": row["request"], "recipe": row["recipe"], "every": every, "next": _day_text(_next_due(parse_every(every), now), now), "folder": settings["output_dir"], "clock": clock, "notes": notes}

    # 등록 -in : shown = 화면이 보인 것 {'question', 'every', 'folder'} => 지금과 다르면 등록하지 않음
    def schedule(self, repeat_id:int, clock:str, shown:dict)->dict:
        plan = self.plan(repeat_id, clock=clock)
        if any(shown.get(name) != plan[name] for name in ["question", "every", "folder"]):
            raise ValueError("화면에 보인 내용과 다릅니다. 다시 확인해 주세요")
        recipe = None
        if plan["recipe"] != "":
            opened = open_read_only_recipe(config=self.config, name=plan["recipe"])
            recipe = {"name": opened.name, "sha": opened.sha}
        store = ScheduleStore(schedule_file(self.config))
        scheduler = self.scheduler if self.scheduler is not None else pick_scheduler()
        item = store.add(question=plan["question"], every=plan["every"], output_dir=plan["folder"], os_name="practice" if is_practice(self.config) else scheduler.name, recipe=recipe)
        try:
            install_schedule(self.config, item=item, config_path=self.config_path, scheduler=scheduler)
        except SchedulerError as e:
            store.remove(item["id"])
            raise ValueError(f'운영체제에 등록하지 못했습니다: {e}') from None
        answer_repeat(store=self.store, cards=self.cards, repeat_id=repeat_id, answer="schedule", now=self.now_of())
        return {"id": item["id"], "text": f'{plan["every"]} 에 예약했습니다. [예약] 탭에서 지울 수 있습니다'}


#######################################################################################################
# 길 -in : found = 없는 기록이면 404 로 바꾸는 감싸개 (web/worklog.py)
#######################################################################################################
def repeat_routes(page:RepeatPage, found, body_of)->list[Route]:
    def number(request:Request)->int:
        return request.path_params["repeat"]

    async def answer(request:Request):
        page.answer(number(request), (await body_of(request)).get("answer"))
        return JSONResponse({"repeats": page.rows()})

    async def start(request:Request):
        return JSONResponse(page.start(number(request)))

    async def recipe(request:Request):
        return JSONResponse(page.recipe_text(number(request)))

    async def plan(request:Request):
        clock = (await body_of(request)).get("clock", "")
        try:
            return JSONResponse(page.plan(number(request), clock=clock if isinstance(clock, str) else "?"))
        except ConfigError as e:
            raise ValueError(str(e)) from None

    async def schedule(request:Request):
        body = await body_of(request)
        try:
            return JSONResponse(await asyncio.to_thread(page.schedule, number(request), str(body.get("clock", "")), body))
        except ConfigError as e:
            raise ValueError(str(e)) from None

    base = "/api/work/repeats/{repeat:int}"
    return [Route(f'{base}/{name}', found(handler), methods=["POST"]) for name, handler in [("answer", answer), ("start", start), ("recipe", recipe), ("plan", plan), ("schedule", schedule)]]
