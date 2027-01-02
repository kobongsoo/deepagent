#----------------------------------------------------------------------
# 터미널에서 조사 보고 (DA-051) — schedule add --recipe 조사보고 · schedule run · 놓친 것 대신 부르기
# - 문서 DB · 에이전트를 만들지 않는다. 사내 문서를 읽을 길이 아예 없음 (FR-008)
#--------------------------------------------------------------------------------
# 호출 예시
# deepagent schedule add --recipe 조사보고 --every "매일 06:00" "프로야구 소식과 경제 뉴스"
# deepagent schedule run sch_03
#--------------------------------------------------------------------------------
import asyncio
import sys
from datetime import datetime

from da_core import ConfigError

from .care_flags import is_practice, is_research_ready
from .config import PROJECT_ROOT
from .recipes import RecipeError, find_recipe
from .research_order import make_order, order_lines, order_sha
from .research_run import missed_reports, run_research
from .research_setup import make_parts, research_now, search_state
from .research_words import read_words
from .schedule import SchedulerError, parse_every, pick_scheduler

__all__ = ["add_research", "install_schedule", "is_research_item", "is_research_recipe", "put_schedule", "run_missed", "run_research_item"]


def is_research_recipe(config:dict, name:str)->bool:
    try:
        return find_recipe(config=config, name=name).is_research
    except RecipeError:
        return False                                    # 까닭은 지금까지의 길이 알림


def is_research_item(config:dict, schedule_id:str)->bool:
    from .schedule_cli import make_store

    item = make_store(config).get(schedule_id)
    return item is not None and "order" in item


#----------------------------------------------------------------------
# 운영체제에 등록 => 연습 화면에서는 하지 않음 (FR-027)
#----------------------------------------------------------------------
def install_schedule(config:dict, item:dict, config_path:str, scheduler=None):
    from .schedule_cli import _log_path, schedule_argv

    if is_practice(config):
        return
    scheduler = scheduler if scheduler is not None else pick_scheduler()
    scheduler.install(schedule_id=item["id"], every=parse_every(item["every"]), argv=schedule_argv(schedule_id=item["id"], config_path=config_path), workdir=PROJECT_ROOT,
                      log_path=_log_path(config, item["id"]))


#----------------------------------------------------------------------
# 허락한 내용을 예약에 적음 (부르는 쪽이 사람의 허락을 받은 뒤에만)
# -in : order = make_order 결과 (every 가 '' 면 한 번만) -option : old = 고치는 예약 (번호를 그대로 씀)
# -out: item (OS 에 등록하지 못하면 되돌리고 SchedulerError)
#----------------------------------------------------------------------
def put_schedule(config:dict, store, order:dict, config_path:str="", old:dict | None=None, scheduler=None)->dict:
    now = datetime.now().astimezone().isoformat(timespec="seconds")
    names = " · ".join(topic["name"] for topic in order["topics"])
    values = {"question": f'{order["name"]} ({names})', "every": order["every"], "output_dir": order["output_dir"], "recipe": order["recipe"], "order": order,
              "consent": {"sha": order_sha(order), "time": now}, "is_on": True, "needs_consent": False, "paused": "", "fails": 0}
    if old is not None:
        item = store.change(old["id"], values)
        if item is None:
            raise ConfigError("고치던 예약이 없어졌습니다")
    else:
        os_name = "practice" if is_practice(config) else (scheduler if scheduler is not None else pick_scheduler()).name
        item = store.add(question=values["question"], every=order["every"], output_dir=order["output_dir"], os_name=os_name, recipe=order["recipe"],
                         extra={key: values[key] for key in ["order", "consent", "is_on", "needs_consent", "paused", "fails"]})
    if order["every"] == "":
        return item
    try:
        install_schedule(config, item=item, config_path=config_path, scheduler=scheduler)
    except SchedulerError:
        if old is not None:
            store.change(old["id"], {key: old.get(key) for key in values})
        else:
            store.remove(item["id"])
        raise
    return item


#----------------------------------------------------------------------
# schedule add --recipe 조사보고 => 확인 글을 보이고 y 를 받은 뒤에만 등록
#----------------------------------------------------------------------
def add_research(config:dict, args, every:str, words:str, read_yes, scheduler=None)->int:
    from .schedule_cli import make_store

    if not is_research_ready(config):
        print("[error]조사 보고가 꺼져 있습니다. 설정의 [research].enabled 를 true 로 바꿔 주세요", file=sys.stderr)
        return 1
    recipe = find_recipe(config=config, name=args.recipe)
    if words == "" and len(recipe.research["topics"]) == 0:
        print('[error]무엇을 찾을지 적어 주세요 (예: "프로야구 소식과 경제 뉴스")', file=sys.stderr)
        return 1
    found = read_words(text=words, llm=make_parts(config).llm, topics=recipe.research["topics"], every=every)
    if len(found.questions) > 0:
        print(f'[error]{found.questions[0]}', file=sys.stderr)
        return 1
    order = make_order(config, {**found.values, "recipe": recipe.name})
    print("\n[조사 보고 예약] 아래 내용으로 만듭니다", file=sys.stderr)
    for line in order_lines(order):
        print("  " + line, file=sys.stderr)
    reason = search_state(config)["reason"]
    if reason != "" and any(topic["range"] != "sites" for topic in order["topics"]):
        print(f'  [주의] {reason}', file=sys.stderr)
    print("  한 번 허락하면 정한 시각마다 묻지 않고 이 폴더에 저장합니다. 내용이 바뀌면 다시 묻습니다", file=sys.stderr)
    if not read_yes("  허락할까요? [y/N] "):
        print("등록하지 않았습니다")
        return 0
    try:
        item = put_schedule(config, store=make_store(config), order=order, config_path=args.config or "", scheduler=scheduler)
    except SchedulerError as e:
        print(f'[error]{e}', file=sys.stderr)
        return 1
    print(f'등록함: {item["id"]} · {order["every"]} · {order["name"]}')
    return 0


def run_research_item(config:dict, schedule_id:str, recorder, is_scheduled:bool, notify)->int:
    from .schedule_cli import make_store

    store = make_store(config)
    last = []

    # '읽기 3/8' 처럼 바뀔 때만 한 줄
    def tell(progress):
        text = progress.text()
        if last != [text]:
            last[:] = [text]
            notify(f'[조사] {text}')
    outcome = asyncio.run(run_research(config=config, item=store.get(schedule_id), store=store, recorder=recorder, now=research_now(config), scheduled=is_scheduled,
                                       notify=notify, on_progress=tell))
    for kind, path in outcome.files.items():
        print(f'{ {"html": "보고서", "audio": "음성"}[kind]}: {path}')
    if outcome.message != "":
        print(outcome.message)
    return 0 if outcome.status in ["ok", "stopped"] or outcome.status.startswith("skipped") else 1


#----------------------------------------------------------------------
# OS 가 놓친 조사 보고를 대신 부름 (챙김 살피기가 부름) => 이미 만들었거나 도는 중이면 run_research 가 건너뜀
#----------------------------------------------------------------------
def run_missed(config:dict, recorder, run=run_research):
    from .schedule_cli import make_store

    if not is_research_ready(config):
        return
    store = make_store(config)
    now = research_now(config)
    for schedule_id in missed_reports(store.items(), now=now):
        asyncio.run(run(config=config, item=store.get(schedule_id), store=store, recorder=recorder, now=now, scheduled=True, notify=lambda text: None))
