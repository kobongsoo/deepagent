#----------------------------------------------------------------------
# deepagent care on · off · status · tick (DA-050) — 챙김 켜기 · 끄기 · 상태 · 살피기 한 번
# - 켜면 운영체제 스케줄러에 'care' 하나만 등록한다 (질문 예약과 따로). 늘 떠 있는 프로그램은 없음
#--------------------------------------------------------------------------------
# 호출 예시
# turn_on(config=config, config_path='');  turn_off(config)
#--------------------------------------------------------------------------------
import os
import sys
from datetime import timedelta

from da_core import ConfigError

from .care_setup import care_now, care_settings, care_store, effective_settings, is_practice, make_judge
from .care_tick import due_text, run_tick, start_watching
from .config import PROJECT_ROOT
from .schedule import SchedulerError, every_minutes, pick_scheduler
from .schedule_cli import program_argv

__all__ = ["CARE_ID", "run_care", "turn_off", "turn_on"]

EXIT_OK = 0
EXIT_ERROR = 1
CARE_ID = "care"                                # 운영체제에 등록하는 이름
RATE_DAYS = 14                                  # 알린 것 가운데 누른 비율을 볼 기간


#----------------------------------------------------------------------
# 켜기 => 간격을 바꿨을 때도 다시 부르면 새 간격으로 등록됨
# -in : config_path = --config 로 준 파일 ('' = 기본) -option : scheduler = 시험에서 바꿔 넣음, is_restart = 지금부터 온 메일만 볼지
#----------------------------------------------------------------------
def turn_on(config:dict, config_path:str="", scheduler=None, is_restart:bool=True):
    settings = care_settings(config)
    if not settings["care"]["enabled"]:
        raise ConfigError("[care].enabled 가 꺼져 있습니다. 설정 파일에서 먼저 켜 주세요")
    make_judge(config)                                  # 밖에 있는 모델이면 켜지 않음
    store = care_store(config)
    if not is_practice(config):                         # 연습에서는 등록하지 않음 (FR-027)
        scheduler = scheduler if scheduler is not None else pick_scheduler()
        every = every_minutes(effective_settings(config=config, store=store)["care"]["every_min"])
        log_path = os.path.join(os.path.abspath(config.get("trace", {}).get("dir", "logs")), "care.log")
        os.makedirs(os.path.dirname(log_path), exist_ok=True)
        scheduler.install(schedule_id=CARE_ID, every=every, argv=program_argv(["care", "tick", "--scheduled", "--quiet"], config_path=config_path),
                          workdir=PROJECT_ROOT, log_path=log_path)
    if is_restart and not is_practice(config):
        start_watching(store=store, now=care_now(config, store))
    store.set_memo("on", True)


def turn_off(config:dict, scheduler=None):
    store = care_store(config)
    store.set_memo("on", False)                         # 등록을 못 지워도 더는 살피지 않게 먼저
    if not is_practice(config):
        (scheduler if scheduler is not None else pick_scheduler()).remove(CARE_ID)


#----------------------------------------------------------------------
# 명령 처리 -in : args.care_command = 'on' | 'off' | 'status' | 'tick'
#----------------------------------------------------------------------
def run_care(config:dict, args, recorder, scheduler=None)->int:
    try:
        #-------------------------------------------------------------------
        if args.care_command == "on":
            turn_on(config=config, config_path=args.config or "", scheduler=scheduler)
            every_min = effective_settings(config=config, store=care_store(config))["care"]["every_min"]
            print(f'알림 살피기를 켰습니다. {every_min}분마다 새 메일을 읽기만 합니다. 끄기: deepagent care off')      # [bong][2027-01-02] 탭 이름을 [알림] 으로
            return EXIT_OK
        #-------------------------------------------------------------------
        if args.care_command == "off":
            turn_off(config=config, scheduler=scheduler)
            print("알림 살피기를 껐습니다. 카드와 설정은 남아 있습니다")      # [bong][2027-01-02] 탭 이름을 [알림] 으로
            return EXIT_OK
        #-------------------------------------------------------------------
        if args.care_command == "status":
            return _status(config=config, scheduler=scheduler)
    except SchedulerError as e:
        print(f'[error]{e}', file=sys.stderr)
        return EXIT_ERROR
    #-------------------------------------------------------------------
    if args.dry_run:
        report, cards = run_tick(config=config, is_dry=True)
        print(f'[미리 보기 — 알리거나 남기지 않음] {report.text()}')
        today = care_now(config, care_store(config)).date()
        for card in cards:
            kind = "답할 일" if card["level"] == "reply" else "참고" if card["level"] == "info" else "알림"
            print(f'- [{kind}] {card["title"]} · {card["sender"]} {due_text(due=card["due"], today=today)}\n    {card["summary"]}')
        return EXIT_OK
    report = run_tick(config=config, is_scheduled=args.scheduled, recorder=recorder)
    if args.scheduled:                                  # [bong][2027-01-02] OS 가 놓친 조사 보고를 대신 부름 (DA-051 T004)
        from .research_cli import run_missed
        run_missed(config=config, recorder=recorder)
    if not args.quiet or report.status not in ["ok", "off", "running"]:
        print(report.text())
    return EXIT_OK


def _status(config:dict, scheduler=None)->int:
    settings = care_settings(config)
    if not settings["care"]["enabled"]:
        print("알림 살피기: 꺼짐 — 설정 [care].enabled = true 로 켤 수 있습니다")      # [bong][2027-01-02] 탭 이름을 [알림] 으로
        return EXIT_OK
    store = care_store(config)
    settings = effective_settings(config=config, store=store)
    is_on = store.memo("on", False)
    last = store.memo("last_tick") or {}
    print(f'살피기: {"켜짐 · " + str(settings["care"]["every_min"]) + "분마다" if is_on else "꺼짐 (deepagent care on)"}')
    if is_on and not is_practice(config):
        is_installed = (scheduler if scheduler is not None else pick_scheduler()).is_installed(CARE_ID)
        print(f'운영체제 등록: {"있음" if is_installed else "없음 — deepagent care on 을 다시 하세요"}')
    print(f'마지막으로 살핀 때: {str(last.get("at", "아직 없음"))[:16].replace("T", " ")}')
    alerted, pressed = store.press_rate(since=care_now(config, store) - timedelta(days=RATE_DAYS))
    rate = f'{pressed * 100 // alerted}%' if alerted > 0 else "-"
    print(f'카드: {len(store.cards())}장 열려 있음 · 지난 {RATE_DAYS}일 알린 {alerted}장 가운데 누른 것 {pressed}장 ({rate})')
    return EXIT_OK
