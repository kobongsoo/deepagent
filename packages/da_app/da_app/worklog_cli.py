#----------------------------------------------------------------------
# 터미널 명령 : deepagent work on · off · list · week · done · drop · clear (DA-052 T013)
# - 켤 때 무엇을 적고 무엇을 안 적는지 먼저 보이고 물음. 물어볼 수 없는 곳(파이프 · 예약)에서는 켜지 않음
#----------------------------------------------------------------------
import sys
from datetime import datetime

from da_core import ConfigError
from da_worklog import state_text, week_lines, week_sheet, work_title

from .worklog_setup import close_work, drop_work, clear_work, work_now, work_store, worklog_settings

__all__ = ["CONSENT_LINES", "run_work"]

# 켤 때 보이는 글 => 웹의 허락 화면도 같은 것을 씀
CONSENT_LINES = [
    "적는 것: 시각, 일의 종류, 부탁한 말(개인정보를 가린 뒤 200자까지), 끝났는지, 만든 파일의 위치, 남은 [확인 필요] 수, 레시피와 도구 이름",
    "적지 않는 것: 답, 문서 내용, 메일 내용, 비밀번호, 화면에 채운 값, 다른 프로그램에서 한 일",
    "이 컴퓨터의 본인만 읽는 파일에 두고 밖으로 보내지 않습니다. {days}일이 지나면 지웁니다. 언제든 하나씩, 또는 모두 지울 수 있습니다",
]


def run_work(config:dict, args, read_yes)->int:
    settings = worklog_settings(config)
    if not settings["enabled"]:
        raise ConfigError("작업 장부가 꺼져 있습니다 — config 의 [worklog].enabled 를 켜 주세요")
    store = work_store(config)
    now = work_now(config)
    command = args.work_command
    if command == "on":
        print("\n".join(CONSENT_LINES).format(days=settings["keep_days"]))
        if not sys.stdin.isatty() or not read_yes("지금부터 한 일을 적을까요? [y/N] "):
            print("켜지 않았습니다")
            return 1
        store.turn_on(now)
        print("지금부터 한 일을 적습니다 (보기: deepagent work list · 끄기: deepagent work off)")
        if not config.get("care", {}).get("enabled"):
            print("[알림] 안 끝난 일을 아침에 알리려면 알림 살피기([care])도 켜야 합니다")      # [bong][2027-01-02] 탭 이름을 [알림] 으로
        return 0
    if command == "off":
        store.turn_off()
        print("더 적지 않습니다. 적은 것은 남아 있습니다 (지우기: deepagent work clear)")
        return 0
    if command == "list":
        works = store.find(now=now, days=max(0, args.days), state="open" if args.open else "", words=args.find)
        print(f'작업 장부: {"켜짐" if store.is_on() else "꺼짐 (deepagent work on)"} · {len(works)}건')
        for work in works:
            is_open = " · 안 끝남" if work["is_open"] else ""
            print(f'{work["id"]:>5}  {datetime.fromisoformat(work["time"]):%m-%d %H:%M}  [{work["kind"]}] {work_title(work)} — {state_text(work)}{is_open}')
        return 0
    if command == "week":                               # 한 주 모음 (US5)
        print("\n".join(week_lines(week_sheet(store=store, day=now.date(), now=now))))
        return 0
    if command in ["done", "drop"]:
        is_found = close_work(config, args.work_id, now) if command == "done" else drop_work(config, args.work_id)
        print({"done": "끝난 일로 표시했습니다", "drop": "지웠습니다"}[command] if is_found else f'없는 번호입니다: {args.work_id}')
        return 0 if is_found else 1
    # clear
    if not sys.stdin.isatty() or not read_yes("적은 것을 모두 지울까요? 되돌릴 수 없습니다 [y/N] "):
        print("지우지 않았습니다")
        return 1
    clear_work(config)
    print("모두 지웠습니다")
    return 0
