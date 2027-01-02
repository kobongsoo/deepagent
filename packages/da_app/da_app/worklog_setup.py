#----------------------------------------------------------------------
# 작업 장부 설정 · 적는 자리 (DA-052) — [worklog]
# - 설정에서 켜고([worklog].enabled) 사용자가 허락한(웹 [기억하기 시작] · deepagent work on) 뒤부터만 적는다
# - 장부를 못 적어도 하던 일은 그대로 된다 (FR-007) => note_* 는 예외를 내지 않음
#--------------------------------------------------------------------------------
# 호출 예시
# worklog = WorkLog(config)
# worklog.note_result(request='출장 계획서 만들어줘', result=result, recipe=recipe, source='web')     # 장부의 번호 (적지 않았으면 None)
#--------------------------------------------------------------------------------
import os
import sqlite3
from datetime import datetime

from da_core import AgentResult, ConfigError
from da_tool_document.check_marks import count_checks
from da_worklog import SameJudge, SameWork, WorkDraft, WorkStore, clean_request, work_of_result, work_of_screen

from .care_flags import is_practice
from .memory_file import find_secret_lines
from .mpower_setup import is_internal_address

__all__ = ["WORK_SOURCE", "WorkDesk", "WorkLog", "clear_work", "close_work", "drop_work", "make_same_work", "work_key", "work_now", "work_store", "worklog_settings"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
DEFAULTS = {"enabled": False, "file": "~/.deepagent/worklog.sqlite", "keep_days": 90, "save_request": True, "check_at": "08:20", "max_unfinished": 3, "max_repeats": 1, "remind_at": "16:00", "week_at": "16:30"}
RANGES = {"keep_days": (1, 365), "max_unfinished": (1, 20), "max_repeats": (0, 5)}
WORK_ERRORS = (OSError, sqlite3.Error, ValueError, AssertionError, KeyError, TypeError)       # 장부 때문에 일이 멈추지 않게 삼킬 것


#----------------------------------------------------------------------
# 설정 읽고 검사 => 틀리면 ConfigError -out: {'enabled', 'file', …} (빠진 값은 기본값)
#----------------------------------------------------------------------
def worklog_settings(config:dict)->dict:
    from da_care import parse_clock

    given = config.get("worklog", {})
    if not isinstance(given, dict):
        raise ConfigError("[worklog] 는 절이어야 함")
    settings = {**DEFAULTS, **{key: value for key, value in given.items() if key in DEFAULTS}}
    for key, default in DEFAULTS.items():
        value = settings[key]
        if type(value) is not type(default):
            raise ConfigError(f'[worklog].{key}: {({bool: "true · false", int: "정수", str: "글"})[type(default)]} 이어야 합니다')
        low, high = RANGES.get(key, (value, value))
        if not low <= value <= high:
            raise ConfigError(f'[worklog].{key}: {low} ~ {high} 이어야 합니다')
    for key in ["check_at", "remind_at", "week_at"]:
        if key == "week_at" and settings[key] == "":         # 한 주 모음을 쓰지 않음
            continue
        try:
            parse_clock(settings[key])
        except ValueError as e:
            raise ConfigError(f'[worklog].{key}: {e}') from None
    settings["file"] = os.path.abspath(os.path.expanduser(settings["file"]))
    return settings


def work_store(config:dict)->WorkStore:
    return WorkStore(worklog_settings(config)["file"])


# 지금 시각 => 연습 화면에서는 챙김의 시계를 따름
def work_now(config:dict)->datetime:
    if is_practice(config):
        from .care_setup import care_now, care_store
        return care_now(config, care_store(config))
    return datetime.now().astimezone()


#----------------------------------------------------------------------
# 같은 일인지 보는 것 => 모델이 이 컴퓨터 · 사내에 있을 때만 물음. 아니면 규칙만 (FR-011)
#----------------------------------------------------------------------
def make_same_work(config:dict, store:WorkStore)->SameWork:
    llm = config.get("llm", {})
    url, model = llm.get("base_url", ""), llm.get("model", "")
    judge = None
    if url and model and is_internal_address(url=url, internal_hosts=config.get("mpower", {}).get("internal_hosts", [])):
        judge = SameJudge(base_url=url, model=model, api_key=str(llm.get("api_key", "") or ""))
    return SameWork(store=store, judge=judge)


def _is_secret(text:str)->bool:
    return len(find_secret_lines(text.split("\n"))) > 0


#######################################################################################################
# 일이 끝날 때 적기
#######################################################################################################
class WorkLog:

    def __init__(self, config:dict):
        self.config = config
        self.settings = worklog_settings(config)
        self.store = WorkStore(self.settings["file"]) if self.settings["enabled"] else None

    # 지금 적는지 (설정에서 켰고 허락도 받음)
    def is_on(self)->bool:
        try:
            return self.store is not None and self.store.is_on()
        except WORK_ERRORS:
            return False

    def _options(self, source:str)->dict:
        return {"source": source, "saves_request": self.settings["save_request"], "is_secret": _is_secret}

    def _add(self, draft:WorkDraft)->int | None:
        return self.store.add(draft, now=work_now(self.config))

    #------------------------------------------------------------------
    # 질문 · 레시피 하나가 끝남 -in : request = 사용자가 적은 말, result = AgentResult -option : recipe = Recipe
    # -out: 장부의 번호 (꺼져 있거나 적지 못했으면 None)
    #------------------------------------------------------------------
    def note_result(self, request:str, result:AgentResult, recipe=None, source:str="web")->int | None:
        if not self.is_on():
            return None
        try:
            from .recipes.store import is_mail_recipe, is_work_recipe
            if recipe is not None and is_work_recipe(recipe):                # 장부를 물은 것은 한 일로 적지 않음
                return None
            is_mail = recipe is not None and is_mail_recipe(recipe)
            draft = work_of_result(request=request, result=result, recipe_name="" if recipe is None else recipe.name, recipe_tools=[] if recipe is None else recipe.allowed_tools,
                                   is_mail=is_mail, count_marks=count_checks, **self._options(source))
            return self._add(draft)
        except WORK_ERRORS:
            return None

    # [멈춤]을 누른 질문 => 일부러 그만둔 것 (알리지 않음)
    def note_stopped(self, request:str, recipe=None, source:str="web")->int | None:
        if not self.is_on():
            return None
        try:
            from .recipes.store import is_mail_recipe, is_work_recipe
            if recipe is not None and is_work_recipe(recipe):
                return None
            is_mail = recipe is not None and is_mail_recipe(recipe)
            text = "" if is_mail or not self.settings["save_request"] else clean_request(text=request, is_secret=_is_secret)
            return self._add(WorkDraft(kind="메일" if is_mail else "찾기", state="stopped", request=text, source=source, recipe="" if recipe is None else recipe.name))
        except WORK_ERRORS:
            return None

    # 화면 · 프로그램 레시피가 끝남 -in : end = 끝난 까닭, kind = '화면 채우기' | '쇼핑' | '메신저' (화면에 넣은 값은 받지 않음)
    def note_screen(self, request:str, end:str, kind:str, recipe_name:str, source:str="cli")->int | None:
        if not self.is_on():
            return None
        try:
            return self._add(work_of_screen(request=request, end=end, kind=kind, recipe_name=recipe_name, **self._options(source)))
        except WORK_ERRORS:
            return None

    # 색인 하나 => 종류와 상태만
    def note_index(self, is_done:bool, source:str="web")->int | None:
        if not self.is_on():
            return None
        try:
            return self._add(WorkDraft(kind="색인", state="done" if is_done else "failed", source=source))
        except WORK_ERRORS:
            return None

    # 이 대화에서 적은 것 지우기 ('이번 대화는 기억하지 마')
    def forget(self, work_ids:list[int]):
        try:
            for work_id in work_ids:
                self.store.drop(work_id)
        except WORK_ERRORS:
            pass


#######################################################################################################
# 레시피 도구(find_my_work)에 주는 것 => 읽기만
#######################################################################################################
class WorkDesk:

    def __init__(self, config:dict):
        self.config = config
        self.store = work_store(config)

    def find(self, days:int, is_open:bool, words:str)->tuple[list[dict], datetime]:
        now = work_now(self.config)
        return self.store.find(now=now, days=days, state="open" if is_open else "", words=words), now


#######################################################################################################
# 끝났어요 · 지우기 => 장부와 챙김 카드를 함께 (웹 · 터미널이 같이 씀)
#######################################################################################################
WORK_SOURCE = "worklog"                         # 챙김 카드의 자료 이름
WATCH_MEMO = "worklog."                         # 챙김 파일에 적어 두는 값들의 앞글자


def work_key(work_id:int)->str:
    return f'work:{work_id}'


# 챙김 파일 => 챙김이 꺼져 있으면 None (파일도 만들지 않음)
def _cards(config:dict):
    from .care_setup import care_settings, care_store
    return care_store(config) if care_settings(config)["care"]["enabled"] else None


def close_work(config:dict, work_id:int, now:datetime)->bool:
    store = work_store(config)
    if not store.exists() or store.get(work_id) is None:
        return False
    store.close(work_id, by="user", now=now)
    cards = _cards(config)
    if cards is not None:
        cards.close_by_key(source=WORK_SOURCE, key=work_key(work_id))
    return True


def drop_work(config:dict, work_id:int)->bool:
    store = work_store(config)
    if not store.exists() or not store.drop(work_id):
        return False
    cards = _cards(config)
    if cards is not None:
        cards.drop_by_key(source=WORK_SOURCE, key=work_key(work_id))
        kept = {str(row["id"]) for row in store.repeats()}                   # 함께 지워진 되풀이의 카드도
        for card in cards.cards(states=["new", "seen", "later", "done", "muted"]):
            if card["source"] == WORK_SOURCE and card["key"].startswith(("repeat:", "remind:")) and card["ref"] not in kept:
                cards.drop_by_key(source=WORK_SOURCE, key=card["key"])
    return True


# 모두 지우기 => 장부의 글이 옮겨 적힌 카드까지 (SC-005)
def clear_work(config:dict):
    work_store(config).clear()
    cards = _cards(config)
    if cards is not None:
        cards.drop_by_key(source=WORK_SOURCE)
        cards.forget_source(WORK_SOURCE)
