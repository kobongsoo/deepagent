#----------------------------------------------------------------------
# deepagent recipe run <프로그램 레시피> "하고 싶은 말" (DA-029) — 컴퓨터 프로그램을 열어 정해진 단계를 하고 사람에게 넘김
# - 레시피 폴더에 프로그램단계.yaml 이 있으면 cli.py 가 에이전트 대신 이 길로 보낸다
# - 사람이 터미널이나 웹 화면에서 시작할 때만 돈다. 예약 · MCP · 채팅의 모델은 부를 수 없다 (FR-020)
# - [bong][2026-12-27] 웹 화면은 web/web_form.py 가 같은 run_app_recipe 를 부른다. 묻고 답하는 길만 다름
# - 캡처는 메모리에서 이 컴퓨터 · 사내 모델로만 간다. 값과 화면 글은 기록에 남기지 않는다 (FR-017 · 021)
#----------------------------------------------------------------------
import os
import sys
import uuid
from datetime import date, datetime

from da_app_recipe import (APP_STEPS_FILE_NAME, AppRecipeError, AppRecipeFileError, AppRecipeRunner, AppRun, EyesNotReady, ModelEyes, Program, ScreenNotReady,
                           app_card_lines, check_paths, is_never_program, is_only_open_program, read_app_recipe)
from da_core import ConfigError
from da_web_form import ModelNotReady, PhraseFinder, ValueMaker, WebFormError, has_steps_file

from .memory_file import find_secret_lines
from .mpower_setup import is_internal_address
from .policy import locked_mark
from .recipes.store import APP_RECIPE_TOOL, Recipe
from .schedule.runner import _try_lock, _unlock
from .worklog_setup import WorkLog                       # [bong][2027-01-02] DA-052

__all__ = ["run_app_recipe", "app_recipe_settings", "open_app_recipe", "app_recipe_lines", "check_app_recipe", "app_recipe_reason"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
EXIT_OK = 0                             # 다 하고 넘김
EXIT_NOT_DONE = 1                       # 승인하지 않음 · 도중에 멈춤 · 꺼짐 · 넣은 값이 다름
EXIT_WRONG = 2                          # 레시피나 설정이 틀림 · 모델 서버나 권한이 없음
LOCK_PATH = "~/.deepagent/app_recipe.lock"
ONLY_OPEN_STEPS = ("new_file", "open", "window", "expect", "look", "hand_over")          # 코드 편집기에서 되는 단계
PROGRAM_KEYS = {"name": str, "path": str, "terms_checked": str, "command": str, "args": list, "new_instance": bool}
NEEDED_PROGRAM_KEYS = ("name", "path", "terms_checked")


# 시작할 수 없음 (글은 그대로 보임)
class AppRecipeRefused(Exception):
    pass


#######################################################################################################
# 설정
#######################################################################################################
#----------------------------------------------------------------------
# [app_recipe] 읽고 검사 (틀리면 ConfigError)
# -out: dict = {'enabled', 'programs': [Program], 'folders', 'step_timeout_sec', 'risky_words'}
#----------------------------------------------------------------------
def app_recipe_settings(config:dict)->dict:
    settings = {"enabled": False, "programs": [], "folders": [], "step_timeout_sec": 15, "risky_words": [], **config.get("app_recipe", {})}
    if not isinstance(settings["enabled"], bool):
        raise ConfigError("[app_recipe].enabled 는 true 나 false")
    timeout = settings["step_timeout_sec"]
    if not isinstance(timeout, (int, float)) or isinstance(timeout, bool) or not 1 <= timeout <= 120:
        raise ConfigError("[app_recipe].step_timeout_sec 는 1 ~ 120")
    folders = settings["folders"]
    if not isinstance(folders, list) or any(not isinstance(folder, str) or not os.path.isabs(os.path.expanduser(folder)) for folder in folders):
        raise ConfigError('[app_recipe].folders 는 폴더 전체 경로의 목록 (예: ["~/Documents/메모"])')
    # [bong][2026-12-30] 누르지 않을 낱말 더하기 (DA-038 FR-006 · 011) => 내장 목록은 뺄 수 없음
    words = settings["risky_words"]
    if not isinstance(words, list) or any(not isinstance(word, str) or word.strip() == "" for word in words):
        raise ConfigError('[app_recipe].risky_words 는 낱말의 목록 (예: ["기표"]). 빈 글은 안 됨')
    settings["risky_words"] = [word.strip() for word in words]
    if not isinstance(settings["programs"], list):
        raise ConfigError("[[app_recipe.programs]] 는 프로그램의 목록")
    settings["programs"] = [_read_program(item) for item in settings["programs"]]
    names = [program.name for program in settings["programs"]]
    if len(set(names)) != len(names):
        raise ConfigError("[[app_recipe.programs]] 에 같은 name 이 두 번 있습니다")
    return settings


# 프로그램 하나 => 모르는 칸은 오타일 수 있어 받지 않음
def _read_program(item)->Program:
    where = "[[app_recipe.programs]]"
    if not isinstance(item, dict) or any(key not in PROGRAM_KEYS for key in item):
        raise ConfigError(f'{where} 에는 {" · ".join(PROGRAM_KEYS)} 만 적습니다')
    for key, kind in PROGRAM_KEYS.items():
        if key in item and not isinstance(item[key], kind):
            raise ConfigError(f'{where}.{key} 의 값 종류가 다릅니다')
        if key in NEEDED_PROGRAM_KEYS and str(item.get(key, "")).strip() == "":
            hint = " (자동 조작을 허락하는지 이용약관과 회사 규정을 확인한 날짜와 사람)" if key == "terms_checked" else ""
            raise ConfigError(f'{where} 에 {key} 가 없습니다{hint}')
    if any(not isinstance(text, str) for text in item.get("args", [])):
        raise ConfigError(f'{where}.args 는 글의 목록')
    program = Program(**item)
    program.path = os.path.expanduser(program.path)
    program.command = os.path.expanduser(program.command)
    for path in [program.path] + ([program.command] if program.command != "" else []):
        if not os.path.isabs(path):
            raise ConfigError(f'{where} 의 path · command 는 전체 경로여야 합니다: {path}')
    return program


# 켜져 있는지 (안 되면 AppRecipeRefused)
def _check_enabled(config:dict, settings:dict):
    if settings["enabled"]:
        return
    mark = locked_mark(config=config, full_key="app_recipe.enabled")
    if mark != "":                                      # 정책으로 잠겼으면 켜라고 안내하지 않음
        raise AppRecipeRefused(f'프로그램 레시피가 꺼져 있습니다{mark}')
    raise AppRecipeRefused("프로그램 레시피가 꺼져 있습니다. 쓰려면 config/config.local.toml 에 [app_recipe] enabled = true 를 적으세요")


#----------------------------------------------------------------------
# 레시피의 프로그램을 설정에서 찾기 => 고유 이름으로 다루지 않는 프로그램인지도 봄
# -in : read_bundle = 경로 → (고유 이름, 실행 파일)
#----------------------------------------------------------------------
def _pick_program(config:dict, settings:dict, app_recipe, read_bundle)->Program:
    matched = [program for program in settings["programs"] if program.name == app_recipe.program]
    if len(matched) == 0:
        raise AppRecipeRefused(f'허락하지 않은 프로그램입니다: {app_recipe.program} — 설정 [[app_recipe.programs]]'
                               f'{locked_mark(config=config, full_key="app_recipe.programs")}')
    program = matched[0]
    bundle_id = read_bundle(program.path)[0]
    if is_never_program(bundle_id):
        raise AppRecipeRefused(f'{program.name} 은(는) 프로그램 레시피로 다루지 않습니다 (터미널 · 시스템 설정 · 비밀번호 관리 · 브라우저 등)')
    program.only_open = is_only_open_program(bundle_id)
    if program.only_open:
        others = sorted({step.kind for step in app_recipe.steps if step.kind not in ONLY_OPEN_STEPS})
        if len(others) > 0:
            raise AppRecipeFileError(f'{program.name} 은(는) 코드를 실행할 수 있는 프로그램이라 열기와 확인만 됩니다. 쓸 수 없는 단계: {", ".join(others)}')
    return program


# 캡처를 보일 모델이 안쪽에 있는지 => 화면에는 고객 정보가 있을 수 있어, 밖으로 보내는 것을 푸는 설정은 두지 않음
def _check_model(config:dict, app_recipe):
    if app_recipe.picture_steps() == 0:
        return
    if not is_internal_address(url=config["llm"]["base_url"], internal_hosts=config.get("mpower", {}).get("internal_hosts", [])):
        raise AppRecipeRefused("생성 모델이 이 컴퓨터나 사내에 있지 않아 시작하지 않습니다 (화면 캡처가 밖으로 나갑니다)")


#----------------------------------------------------------------------
# [bong][2026-12-27] 웹 화면의 목록에 보일, 지금 쓸 수 없는 까닭 => 프로그램을 열거나 화면을 보지 않음. 맥 권한 · 화면 잠김은 시작할 때 봄
# -option : read_bundle = 시험에서 바꿔 넣음 (그때는 운영체제를 보지 않음)
# -out: '' 이면 쓸 수 있음
#----------------------------------------------------------------------
def app_recipe_reason(config:dict, recipe:Recipe, read_bundle=None)->str:
    try:
        settings = app_recipe_settings(config)
        _check_enabled(config=config, settings=settings)
        app_recipe = open_app_recipe(recipe, extra_words=tuple(settings["risky_words"]))
        _check_model(config=config, app_recipe=app_recipe)
        if read_bundle is None:
            if sys.platform != "darwin":
                raise ScreenNotReady("프로그램 레시피는 지금 맥에서만 됩니다 (윈도우는 다음 단계)")
            read_bundle = _read_bundle
        _pick_program(config=config, settings=settings, app_recipe=app_recipe, read_bundle=read_bundle)
    except (AppRecipeRefused, AppRecipeFileError, ScreenNotReady, ConfigError, OSError) as e:
        return str(e)
    return ""


#######################################################################################################
# 레시피 열기
#######################################################################################################
# 읽기 (틀리면 AppRecipeFileError) => 프로그램 · 모델을 쓰지 않으므로 recipe show 도 부름
# [bong][2026-12-30] -option : extra_words = 설정 risky_words (DA-038)
def open_app_recipe(recipe:Recipe, extra_words:tuple=()):
    folder = os.path.dirname(recipe.path)
    if recipe.allowed_tools != [APP_RECIPE_TOOL]:
        raise AppRecipeFileError(f'프로그램 레시피의 allowed-tools 는 {APP_RECIPE_TOOL} 하나여야 합니다')
    if has_steps_file(folder):
        raise AppRecipeFileError(f'화면단계.yaml 과 {APP_STEPS_FILE_NAME} 을 한 폴더에 같이 둘 수 없습니다')
    with open(recipe.path, "rb") as f:
        skill_data = f.read()
    app_recipe = read_app_recipe(folder=folder, name=recipe.name, skill_data=skill_data, extra_words=extra_words)
    with open(os.path.join(folder, APP_STEPS_FILE_NAME), encoding="utf-8-sig") as f:
        steps_lines = f.read().split("\n")
    if len(find_secret_lines(skill_data.decode("utf-8-sig", errors="replace").split("\n") + steps_lines)) > 0:
        raise AppRecipeFileError("레시피에 비밀번호처럼 보이는 글이 있습니다. 지우고 다시 하세요 (비밀번호 칸은 다루지 않습니다)")
    return app_recipe


# recipe show 에 더 보일 줄들
def app_recipe_lines(recipe:Recipe)->list[str]:
    app_recipe = open_app_recipe(recipe)
    lines = [f'── {APP_STEPS_FILE_NAME} ──', f'프로그램: {app_recipe.program}']
    for number, step in enumerate(app_recipe.steps, start=1):
        details = [text for text in [step.path, step.value, " · ".join(step.paths)] if text != ""]
        lines.append(f'{number:>2}. {step.shown()}' + (f' ← {" ← ".join(details)}' if len(details) > 0 else ""))
        lines += [f'      - {line}' for line in step.lines]
    return lines


#######################################################################################################
# 실행
#######################################################################################################
def _make_finder(config:dict)->PhraseFinder:
    llm = config["llm"]
    return PhraseFinder(base_url=llm["base_url"], model=llm["model"], api_key=llm.get("api_key", ""), timeout_sec=llm.get("timeout_sec", 60))


def _make_eyes(config:dict)->ModelEyes:
    llm = config["llm"]
    return ModelEyes(base_url=llm["base_url"], model=llm["model"], api_key=llm.get("api_key", ""), timeout_sec=llm.get("timeout_sec", 60),
                     extra_words=tuple(app_recipe_settings(config)["risky_words"]))


# 맥에서만 부름 (다른 운영체제에서는 맥 기능을 불러오지도 않게 안에서 import)
def _make_screen(settings:dict, program:Program, check_stop=lambda: None):
    from da_app_recipe.mac.screen import MacScreen
    return MacScreen(program=program, step_timeout_sec=settings["step_timeout_sec"], check_stop=check_stop)


def _read_bundle(path:str)->tuple[str, str]:
    from da_app_recipe.mac.screen import read_bundle
    return read_bundle(path)


def _check_computer(needs_picture:bool):
    if sys.platform != "darwin":
        raise ScreenNotReady("프로그램 레시피는 지금 맥에서만 됩니다 (윈도우는 다음 단계)")
    from da_app_recipe.mac.screen import check_mac
    check_mac(needs_picture=needs_picture)


def _print_error(text:str):
    print(text, file=sys.stderr)


#----------------------------------------------------------------------
# 프로그램 레시피 돌리기
# -in : config = 설정, recipe = find_recipe 결과, text = 하고 싶은 말, recorder = JsonlRecorder, notify = 진행 알림
# -option : read_line · show · show_error = 묻고 보이는 길, can_ask = 사람에게 물을 수 있는지 (None 이면 터미널인지 봄)
# [bong][2026-12-27] -option : confirm = 확인 카드의 줄들 → 시작할지 (None 이면 줄을 보이고 y/N 으로 물음), check_stop = 멈춤을 눌렀으면 KeyboardInterrupt, how_to_stop = 카드에 적을 멈추는 방법
# [bong][2027-01-02] -option : note_work = 장부에 적는 함수 (DA-052)
# -option : make_finder · make_eyes · make_screen · check_computer · read_bundle · lock_path = 시험에서 바꿔 넣음
# -out: 종료 코드
#----------------------------------------------------------------------
def run_app_recipe(config:dict, recipe:Recipe, text:str, recorder, notify, read_line=input, show=print, show_error=_print_error, can_ask:bool | None=None,
                   make_finder=_make_finder, make_eyes=_make_eyes, make_screen=_make_screen, check_computer=_check_computer, read_bundle=_read_bundle,
                   lock_path:str=LOCK_PATH, confirm=None, check_stop=lambda: None, how_to_stop:str="이 터미널에서 Ctrl+C", note_work=None)->int:
    settings = app_recipe_settings(config)
    if can_ask is None:
        can_ask = sys.stdin.isatty()
    lock = None
    try:
        # 1) 시작해도 되는지 (모델 · 프로그램을 쓰기 전에)
        _check_enabled(config=config, settings=settings)
        if not can_ask:
            raise AppRecipeRefused("프로그램 레시피는 사람이 터미널이나 웹 화면에서 직접 시작할 때만 됩니다")
        app_recipe = open_app_recipe(recipe, extra_words=tuple(settings["risky_words"]))
        _check_model(config=config, app_recipe=app_recipe)
        check_computer(needs_picture=app_recipe.picture_steps() > 0)
        program = _pick_program(config=config, settings=settings, app_recipe=app_recipe, read_bundle=read_bundle)
        lock = _try_lock(os.path.expanduser(lock_path))
        if lock is None:
            raise AppRecipeRefused("다른 프로그램 레시피가 돌고 있습니다. 끝난 뒤 다시 하세요")
        return _run_allowed(config=config, settings=settings, recipe=recipe, app_recipe=app_recipe, program=program, text=text, recorder=recorder,
                            read_line=read_line, show=show, show_error=show_error, make_finder=make_finder, make_eyes=make_eyes, make_screen=make_screen,
                            confirm=confirm, check_stop=check_stop, how_to_stop=how_to_stop, note_work=note_work)
    except AppRecipeRefused as e:
        show_error(f'[error]{e}')
        return EXIT_NOT_DONE
    except (AppRecipeFileError, ScreenNotReady, OSError) as e:
        show_error(f'[error]레시피 {recipe.name}: {e}')
        return EXIT_WRONG
    finally:
        if lock is not None:
            _unlock(lock)


# 값 정하기 → 승인 → 단계 하기 → 넘기기 → 기록
def _run_allowed(config:dict, settings:dict, recipe:Recipe, app_recipe, program:Program, text:str, recorder, read_line, show, show_error,
                 make_finder, make_eyes, make_screen, confirm, check_stop, how_to_stop:str, note_work=None)->int:
    started = datetime.now().astimezone()
    run = AppRun(steps_total=len(app_recipe.steps) - 1)
    texts:dict = {}
    finder = None
    eyes = None
    exit_code = EXIT_NOT_DONE
    log_message = ""                                    # 기록에 남길 까닭 (경로 같은 값이 든 글은 남기지 않음)

    def ask_yes(prompt:str)->bool:
        return read_line(prompt).strip().lower() in ["y", "yes", "예", "네"]

    # [bong][2026-12-27] 웹 화면은 카드 하나에 줄을 모두 담아 물음
    def ask_start(lines:list[str])->bool:
        if confirm is not None:
            return confirm(lines)
        for line in lines:
            show(line)
        return ask_yes("시작할까요? [y/N] ")

    show(f'레시피 {recipe.name} — 프로그램 {program.name}')
    try:
        # 1) 말에서 조각 찾기 → 모자라면 묻기 (웹 화면 레시피와 같은 길)
        finder = make_finder(config)
        phrases = finder.find(text=text, rules=app_recipe.values)
        maker = ValueMaker(recipe=app_recipe, profile={}, holidays_dir="", today=date.today(), read_line=read_line, show=show)
        values = maker.make(text=text, phrases=phrases)
        texts = {name: value.text for name, value in values.items()}
        said = {name: value.said for name, value in values.items() if value.said != ""}

        # 2) 경로를 먼저 보고 확인 카드 (실행할 때마다)
        check_paths(recipe=app_recipe, texts=texts, folders=settings["folders"])
        model_place = "이 컴퓨터" if any(host in config["llm"]["base_url"] for host in ("127.0.0.1", "localhost")) else "사내"
        lines = app_card_lines(recipe=app_recipe, program=program, texts=texts, said=said, model_place=model_place, how_to_stop=how_to_stop)
        if not ask_start(lines):
            run.end = "refused"
            run.message = log_message = "시작하지 않았습니다"
        else:
            # 3) 하기
            eyes = make_eyes(config) if app_recipe.picture_steps() > 0 else None
            runner = AppRecipeRunner(screen=make_screen(settings, program, check_stop), eyes=eyes, notify=show, confirm=ask_yes,
                                     step_timeout_sec=settings["step_timeout_sec"], check_stop=check_stop, extra_words=tuple(settings["risky_words"]))
            run = runner.run(recipe=app_recipe, texts=texts, run=run)
            log_message = run.message
            exit_code = EXIT_OK if run.end == "done" else EXIT_NOT_DONE
            _hand_over(run=run, app_recipe=app_recipe, program=program, show=show)
    except (KeyboardInterrupt, EOFError):               # 시작 전에 그만둠
        run.end = "cancelled"
        run.message = log_message = "멈췄습니다"
    except (ModelNotReady, EyesNotReady) as e:
        run.end = "error"
        run.message = log_message = str(e)
        exit_code = EXIT_WRONG
    except (WebFormError, AppRecipeError) as e:         # 값이나 경로를 정하지 못함
        run.message = str(e)
        log_message = "값이나 경로를 정하지 못함"
    finally:
        if finder is not None:
            run.model_calls += finder.calls
            finder.close()
        if eyes is not None:
            run.model_calls += eyes.calls
            eyes.close()

    # 4) 결과와 기록
    if run.end == "error" or not run.approved:          # 나머지는 _hand_over 가 이미 알림
        show_error(run.message)
    if run.approved:                                    # [bong][2027-01-02] 작업 장부 (DA-052) => 넣은 글은 넘기지 않음
        note_screen = note_work if note_work is not None else WorkLog(config).note_screen
        note_screen(request="", end=run.end, kind="메신저", recipe_name=recipe.name)          # 메신저에 보낼 말이 들어 있을 수 있어 부탁한 말도 적지 않음
    recorder.write_app_recipe(run_id=uuid.uuid4().hex, question=text, recipe={"name": recipe.name, "sha": app_recipe.sha}, program=program.name, run=run,
                              message=log_message, started=started, values=texts)
    return exit_code


# 끝난 모습을 알림 => 프로그램은 닫지 않고 그대로 둠
def _hand_over(run:AppRun, app_recipe, program:Program, show):
    if run.end not in ["done", "different"]:
        show(run.message)
        if run.end != "closed":
            show(f'{program.name} 은(는) 그대로 두었습니다. 직접 이어서 하세요. 다시 실행하면 처음부터 합니다')
        return
    if run.end == "different":
        show(f'[주의] {run.message}')
    else:
        show(f'다 했습니다 ({run.run_sec}초). 남은 일은 직접 해 주세요.')
    for number, line in enumerate(app_recipe.steps[-1].lines, start=1):
        show(f'  {number}. {line}')


#######################################################################################################
# 점검 (deepagent doctor)
#######################################################################################################
# -out: 점검 줄에 보일 글 (쓸 수 없으면 예외)
def check_app_recipe(config:dict)->str:
    settings = app_recipe_settings(config)
    if not settings["enabled"]:
        return "꺼짐 ([app_recipe].enabled)"
    if len(settings["programs"]) == 0:
        raise RuntimeError("[[app_recipe.programs]] 가 비어 있음")
    _check_computer(needs_picture=True)
    for program in settings["programs"]:
        if is_never_program(_read_bundle(program.path)[0]):
            raise RuntimeError(f'{program.name} 은(는) 다루지 않는 프로그램')
    return f'권한 있음 · 허락한 프로그램 {len(settings["programs"])}개 · 허락한 폴더 {len(settings["folders"])}개'
