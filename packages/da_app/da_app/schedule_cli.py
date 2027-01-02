#----------------------------------------------------------------------
# deepagent schedule add · list · rm (DA-011) — 예약 등록 · 목록 · 지우기
# - 실행(schedule run)은 서버 · DB 가 필요해 cli.Commands.schedule 이 맡는다
# - 등록은 터미널에서 사용자가 결과 폴더까지 보고 'y' 해야 한다 (FR-001)
#
# 호출 예시
# schedule_add(config=config, args=args, read_yes=_read_yes)
#----------------------------------------------------------------------
import json
import os
import sys

from da_core import ConfigError

from .config import PROJECT_ROOT
from .policy import check_output_dir, policy_report
from .recipe_cli import recipe_line                        # [bong][2026-12-24] 레시피 예약 (DA-013 2단계)
from .recipes import RecipeError, open_read_only_recipe
from .schedule import (MPOWER_BLOCKS, ScheduleStore, SchedulerError, parse_every, pick_scheduler)

__all__ = ["schedule_add", "schedule_list", "schedule_rm", "make_store", "schedule_settings", "schedule_argv", "program_argv",
           "protected_paths", "schedule_file", "DEFAULT_STORE_PATH", "DEFAULT_RESULT_DIR", "MAC_PROTECTED_DIRS"]

EXIT_OK = 0
EXIT_ERROR = 1
DEFAULT_STORE_PATH = "~/.deepagent/schedules.json"
DEFAULT_RESULT_DIR = "~/deepagent/예약결과"   # [schedule].output_dir 가 비면 여기
# 맥에서 백그라운드 실행(launchd)이 열면 사용자 허락을 기다리며 멈추는 폴더 (개인정보 보호 · TCC, 2026-12-21 확인)
# => [tools.create].output_dir 기본값(~/Documents/deepagent) 아래에 두려던 계획을 바꿈
MAC_PROTECTED_DIRS = ["~/Documents", "~/Desktop", "~/Downloads", "~/Library/Mobile Documents"]
DEFAULT_SKIP_IF_LATE_MIN = 15
QUESTION_PREVIEW_CHARS = 30                  # 목록에 보일 질문 앞부분


#----------------------------------------------------------------------
# 맥에서 예약 실행이 열면 멈추는 폴더 찾기 (글자로만 비교 — 열어 보면 그 자리에서 멈추므로)
# -in : config = 설정, output_dir = 결과 폴더
# -option : platform = sys.platform (default=지금 OS), home = 홈 폴더 (시험용)
# -out: paths:list[str] = 걸린 경로 ('[schedule].output_dir: ~/Documents/…' 꼴), 없으면 []
#----------------------------------------------------------------------
def protected_paths(config:dict, output_dir:str, platform:str="", home:str="")->list[str]:
    if platform == "":
        platform = sys.platform
    if platform != "darwin":
        return []
    if home == "":
        home = os.path.expanduser("~")
    protected:list = []
    for folder in MAC_PROTECTED_DIRS:
        protected.append(os.path.normpath(folder.replace("~", home, 1)))

    # 결과 폴더 + 켠 블록의 읽을 폴더 (예약 실행에서 쓰이는 것)
    named_paths:list = [("[schedule].output_dir", output_dir)]
    tools = config.get("tools", {})
    for name in tools.get("enabled", []):
        section = tools.get(name)
        if not isinstance(section, dict):
            continue
        for root in section.get("read_roots", []) or []:
            named_paths.append((f'[tools.{name}].read_roots', str(root)))

    found:list = []
    for label, raw_path in named_paths:
        path = raw_path
        if raw_path.startswith("~"):
            path = home + raw_path[1:]                      # '~/Documents/x' → '/Users/me/Documents/x'
        path = os.path.normpath(path)
        for folder in protected:
            if path == folder or path.startswith(folder + os.sep):
                found.append(f'{label}: {raw_path}')
                break
    return found


#----------------------------------------------------------------------
# [schedule] 절 읽기 (없으면 기본값)
# -out: {'file': …, 'output_dir': 절대경로, 'skip_if_late_min': 15}
# => 맥에서 결과 폴더 · 읽을 폴더가 보호 폴더 안이면 ConfigError (열기 전에 글자로 검사)
# [bong][2027-01-02] -option : reads_folders = False 면 결과 폴더만 봄 (조사 보고는 이 컴퓨터의 문서를 읽지 않음, DA-051)
#----------------------------------------------------------------------
def schedule_settings(config:dict, reads_folders:bool=True)->dict:
    from da_tool_document.write_file import resolve_output_dir     # 결과 폴더 검사는 문서 저장과 같은 규칙 (홈 전체 · 최상위 금지)

    section = config.get("schedule", {})
    output_dir = str(section.get("output_dir", "") or "").strip()
    if output_dir == "":
        output_dir = DEFAULT_RESULT_DIR
    checked_config = config if reads_folders else {"tools": {}}
    found = protected_paths(config=checked_config, output_dir=output_dir)
    if len(found) > 0:
        raise ConfigError('맥의 예약 실행(백그라운드)은 문서 · 데스크탑 · 다운로드 · iCloud 폴더를 열면 허락을 기다리며 멈춥니다. '
                          f'다른 폴더로 바꿔 주세요: {" / ".join(found)}')
    skip_if_late_min = section.get("skip_if_late_min", DEFAULT_SKIP_IF_LATE_MIN)
    if not isinstance(skip_if_late_min, int) or skip_if_late_min < 1:
        raise ConfigError(f'[schedule].skip_if_late_min 은 1 이상의 정수:{skip_if_late_min!r}')
    return {"file": schedule_file(config),
            "output_dir": resolve_output_dir(output_dir), "skip_if_late_min": skip_if_late_min}


# [bong][2027-01-02] 예약 목록 파일의 자리만 => 폴더 검사를 하지 않음
# => 목록을 보는 것만으로 검사에 걸리면, 읽을 폴더가 기본값(~/Documents/…)인 맥에서 웹 화면이 통째로 안 뜸
def schedule_file(config:dict)->str:
    return str(config.get("schedule", {}).get("file", DEFAULT_STORE_PATH) or DEFAULT_STORE_PATH)


def make_store(config:dict)->ScheduleStore:
    return ScheduleStore(schedule_file(config))


#----------------------------------------------------------------------
# OS 스케줄러에 넣을 명령 => 실행 파일 절대 경로 + 예약 ID 만 (질문 글 · 비밀값 없음, FR-007)
# -in : schedule_id = 'sch_01', config_path = --config 로 준 설정 파일 (없으면 '')
#----------------------------------------------------------------------
def schedule_argv(schedule_id:str, config_path:str="")->list[str]:
    return program_argv(["schedule", "run", schedule_id, "--scheduled", "--quiet"], config_path=config_path)


# [bong][2027-01-02] 이 프로그램을 백그라운드에서 부를 명령 (DA-050 의 care tick 도 씀) -in : arguments = ['care', 'tick', '--quiet']
def program_argv(arguments:list[str], config_path:str="")->list[str]:
    program = os.path.abspath(sys.argv[0])
    # [bong][2026-12-23] 윈도우는 창이 뜨지 않는 파이썬으로 (없으면 아래처럼)
    windowless = os.path.join(os.path.dirname(os.path.abspath(sys.executable)), "pythonw.exe")
    is_entry_script = os.path.basename(program).startswith("deepagent") and os.path.isfile(program)
    if sys.platform == "win32" and os.path.isfile(windowless):
        argv = [windowless, "-m", "da_app"]
    elif is_entry_script:
        argv = [program]                                  # .venv/bin/deepagent
    else:
        argv = [os.path.abspath(sys.executable), "-m", "da_app"]           # python -m da_app 으로 실행했을 때
    argv += arguments
    if config_path:
        argv += ["--config", os.path.abspath(config_path)]
    return argv


def _log_path(config:dict, schedule_id:str)->str:
    folder = config.get("trace", {}).get("dir", "logs")
    return os.path.join(os.path.abspath(folder), f'schedule-{schedule_id}.log')


#----------------------------------------------------------------------
# schedule add
# -in : args.every = '월 09:00', args.question = 질문, read_yes = 예 · 아니요 묻는 함수
# [bong][2026-12-24] -option : args.recipe = '규정근거확인' 이면 그 레시피로 돌리고, question 은 덧붙일 말 (없어도 됨, DA-013)
#----------------------------------------------------------------------
def schedule_add(config:dict, args, read_yes, scheduler=None, is_terminal=None)->int:
    # 1) 입력 검사
    question = args.question.strip()
    if question == "" and args.recipe == "":
        print("[error]질문이 비어 있음", file=sys.stderr)
        return EXIT_ERROR
    try:
        every = parse_every(args.every)
    except ValueError as e:
        print(f'[error]{e}', file=sys.stderr)
        return EXIT_ERROR
    if is_terminal is None:
        is_terminal = sys.stdin.isatty()
    if not is_terminal:
        print("[error]예약 등록은 터미널에서만 합니다 (결과 폴더를 보고 직접 승인해야 함)", file=sys.stderr)
        return EXIT_ERROR

    recipe = None
    if args.recipe != "":
        from .research_cli import add_research, is_research_recipe      # [bong][2027-01-02] 조사 보고 (DA-051)
        if is_research_recipe(config=config, name=args.recipe):
            return add_research(config=config, args=args, every=every.text(), words=question, read_yes=read_yes, scheduler=scheduler)
        try:
            recipe = open_read_only_recipe(config=config, name=args.recipe)
        except RecipeError as e:
            print(f'[error]{e}', file=sys.stderr)
            return EXIT_ERROR

    # 2) 등록 승인 (결과 폴더 함께)
    settings = schedule_settings(config)
    check_output_dir(report=policy_report(config), output_dir=settings["output_dir"], label="[schedule].output_dir")     # [bong][2026-12-23] DA-014
    if scheduler is None:
        scheduler = pick_scheduler()
    store = ScheduleStore(settings["file"])
    if recipe is None:
        print(f'\n[예약 등록] {every.text()} · 질문: {question}', file=sys.stderr)
    else:
        print(f'\n[예약 등록] {every.text()} · 레시피 {recipe.name} · 덧붙인 말: {question or "(없음)"}', file=sys.stderr)
        print("  " + recipe_line(recipe), file=sys.stderr)
        for notice in recipe.notices:
            print(f'  [주의] {notice}', file=sys.stderr)
    print(f'  결과 파일: {settings["output_dir"]}{os.sep} 에 실행마다 새 md 파일을 만듭니다', file=sys.stderr)
    print(f'  실행 방식: {scheduler.name} 에 등록 · 읽기 도구만 씀 (파일 저장 · {"/".join(MPOWER_BLOCKS)} 도구 없음)', file=sys.stderr)
    print("  PC 가 켜져 있을 때만 돕니다. 꺼져 있던 시각의 실행은 건너뜁니다.", file=sys.stderr)
    if not read_yes("  등록할까요? [y/N] "):
        print("등록하지 않았습니다")
        return EXIT_OK

    # 3) 예약 파일에 적고 OS 에 등록 => 등록이 실패하면 예약 파일에서도 지움
    item = store.add(question=question, every=every.text(), output_dir=settings["output_dir"], os_name=scheduler.name,
                     recipe=None if recipe is None else {"name": recipe.name, "sha": recipe.sha})
    argv = schedule_argv(schedule_id=item["id"], config_path=args.config or "")
    try:
        scheduler.install(schedule_id=item["id"], every=every, argv=argv, workdir=PROJECT_ROOT,
                          log_path=_log_path(config, item["id"]))
    except SchedulerError as e:
        store.remove(item["id"])
        print(f'[error]{e}', file=sys.stderr)
        return EXIT_ERROR
    print(f'등록함: {item["id"]} · {every.text()} · {scheduler.name}')
    return EXIT_OK


#----------------------------------------------------------------------
# schedule list => OS 에 등록이 남아 있는지도 확인
#----------------------------------------------------------------------
def schedule_list(config:dict, args, scheduler=None)->int:
    store = make_store(config)
    items = store.items()
    if scheduler is None:
        scheduler = pick_scheduler()
    rows:list = []
    for item in items:
        try:
            installed = scheduler.is_installed(item["id"])
        except SchedulerError:
            installed = None                                # 확인할 수 없음
        rows.append({**item, "os_installed": installed})

    if args.json:
        print(json.dumps(rows, ensure_ascii=False, indent=2))
        return EXIT_OK
    if len(rows) == 0:
        print(f'예약이 없습니다 ({store.path})')
        return EXIT_OK
    for row in rows:
        if "order" in row and row["every"] == "":       # [bong][2027-01-02] '지금 한 번' 으로 만든 것은 예약이 아님 (DA-051)
            row["os_installed"] = True
        question = row["question"].replace("\n", " ")
        if row.get("recipe") is not None:                   # [bong][2026-12-24] DA-013
            question = f'[레시피 {row["recipe"]["name"]}] {question}'.rstrip()
        if len(question) > QUESTION_PREVIEW_CHARS:
            question = question[:QUESTION_PREVIEW_CHARS] + "…"
        last = row.get("last")
        if last:
            last_text = f'마지막 {str(last.get("time", ""))[5:16].replace("T", " ")} {last.get("status", "")}'
        else:
            last_text = "지난 실행 없음"
        os_text = ""
        if row["os_installed"] is False:
            os_text = " · OS 등록 없음"
        elif row["os_installed"] is None:
            os_text = " · OS 등록 확인 불가"
        if row.get("is_on") is False:                   # [bong][2027-01-02] DA-051
            os_text = f' · 꺼짐 {row.get("paused", "")}'.rstrip()
        print(f'{row["id"]}  {row["every"] or "한 번":<14} {question}  ({last_text}{os_text})')
    return EXIT_OK


#----------------------------------------------------------------------
# schedule rm => OS 등록과 예약을 지움 (결과 파일은 남김)
#----------------------------------------------------------------------
def schedule_rm(config:dict, args, scheduler=None)->int:
    store = make_store(config)
    item = store.get(args.schedule_id)
    if item is None:
        print(f'[error]예약이 없습니다: {args.schedule_id}', file=sys.stderr)
        return EXIT_ERROR
    if scheduler is None:
        scheduler = pick_scheduler()
    scheduler.remove(item["id"])
    if scheduler.is_installed(item["id"]):
        print(f'[error]OS 등록을 지우지 못했습니다: {item["id"]} — 예약은 그대로 둡니다', file=sys.stderr)
        return EXIT_ERROR
    store.remove(item["id"])
    if "order" in item:                                 # [bong][2027-01-02] 보고한 글의 기록도 (DA-051)
        from .research_setup import research_store
        research_store(config).forget_job(item["id"])
    print(f'지움: {item["id"]} (결과 파일은 남김: {item["output_dir"]})')
    return EXIT_OK
