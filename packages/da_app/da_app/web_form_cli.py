#----------------------------------------------------------------------
# deepagent recipe run <화면 레시피> "하고 싶은 말" (DA-026) — 웹 양식의 칸을 채우고 사람에게 넘김
# - 레시피 폴더에 화면단계.yaml 이 있으면 cli.py 가 에이전트 대신 이 길로 보낸다
# - 사람이 터미널이나 웹 화면(web/web_form.py)에서 시작할 때만 돈다. 예약 · MCP · 채팅의 모델은 부를 수 없다 (FR-026)
# - 비밀번호는 레시피 폴더의 로그인.yaml 에서만 읽고, 모델 · 출력 · 기록에 넣지 않는다 (FR-008)
#----------------------------------------------------------------------
import os
import sys
import uuid
from datetime import date, datetime

from da_core import ConfigError
from da_web_form import (LOGIN_FILE_NAME, STEPS_FILE_NAME, BrowserNotReady, ModelNotReady, PhraseFinder, PlaywrightBrowser, RecipeFileError, ValueMaker,
                         WebFormError, WebFormRun, WebFormRunner, can_leak_to_log, card_lines, forbidden_reason, read_holidays, read_login, read_web_recipe)

from .config import PROJECT_ROOT
from .memory_file import find_secret_lines
from .policy import locked_mark
from .recipes.store import WEB_FORM_TOOL, Recipe
from .schedule.runner import _try_lock, _unlock
from .worklog_setup import WorkLog                       # [bong][2027-01-02] DA-052
from .shop_choice import ShopChooser, shop_model_reason      # [bong][2026-12-25] 쇼핑 레시피 (DA-028)

__all__ = ["run_web_recipe", "web_form_settings", "open_web_recipe", "check_web_recipe", "web_recipe_lines", "check_web_form"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
EXIT_OK = 0                             # 다 채우고 넘김
EXIT_NOT_DONE = 1                       # 승인하지 않음 · 도중에 멈춤 · 꺼짐 · 채운 값이 다름
EXIT_WRONG = 2                          # 레시피나 설정이 틀림 · 모델 서버나 브라우저를 쓸 수 없음
LOCK_PATH = "~/.deepagent/web_form.lock"
MIN_SECRET_CHARS = 4                    # 이보다 짧은 비밀번호는 다른 글에 우연히 들어 있을 수 있어 찾지 않음


# 시작할 수 없음 (글은 그대로 보임)
class WebFormRefused(Exception):
    pass


#######################################################################################################
# 설정
#######################################################################################################
#----------------------------------------------------------------------
# [web_form] 읽고 검사 (틀리면 ConfigError)
# -out: dict = {'enabled', 'allowed_sites', 'risk_accepted_sites', 'allow_saved_login', 'browser', 'step_timeout_sec', 'login_wait_minutes', 'holidays_dir', 'profile'}
#----------------------------------------------------------------------
def web_form_settings(config:dict)->dict:
    settings = {"enabled": False, "allowed_sites": [], "risk_accepted_sites": [], "allow_saved_login": True, "browser": "auto", "step_timeout_sec": 15, "login_wait_minutes": 5,
                "holidays_dir": os.path.join(PROJECT_ROOT, "config", "holidays"), "profile": {}, "risky_words": [], **config.get("web_form", {})}
    for key in ["enabled", "allow_saved_login"]:
        if not isinstance(settings[key], bool):
            raise ConfigError(f'[web_form].{key} 는 true 나 false')
    sites = settings["allowed_sites"]
    is_site_list = isinstance(sites, list) and all(isinstance(site, str) and site.strip() != "" for site in sites)
    if not is_site_list or any(letter in site for site in sites for letter in "*/ @"):
        raise ConfigError('[web_form].allowed_sites 는 사이트 이름의 목록 (예: ["ezsso.bizmeka.com"]). * 로 묶거나 https:// 를 붙이지 않음')
    settings["allowed_sites"] = [site.lower() for site in sites]

    # [bong][2026-12-27] 자동 접속을 금지한 곳인 줄 알고도 사용자가 책임지고 여는 사이트 (DA-028 FR-002)
    risky_sites = settings["risk_accepted_sites"]
    if not isinstance(risky_sites, list) or any(not isinstance(site, str) for site in risky_sites):
        raise ConfigError('[web_form].risk_accepted_sites 는 사이트 이름의 목록 (예: ["www.shop.example"])')
    settings["risk_accepted_sites"] = [site.lower() for site in risky_sites]
    for key, highest in [("step_timeout_sec", 120), ("login_wait_minutes", 60)]:
        value = settings[key]
        if not isinstance(value, (int, float)) or isinstance(value, bool) or not 1 <= value <= highest:
            raise ConfigError(f'[web_form].{key} 는 1 ~ {highest}')
    # [bong][2026-12-30] 누르지 않을 낱말 더하기 (DA-038 FR-006 · 011) => 내장 목록은 뺄 수 없음
    words = settings["risky_words"]
    if not isinstance(words, list) or any(not isinstance(word, str) or word.strip() == "" for word in words):
        raise ConfigError('[web_form].risky_words 는 낱말의 목록 (예: ["기표"]). 빈 글은 안 됨')
    settings["risky_words"] = [word.strip() for word in words]
    browser = settings["browser"]
    if not isinstance(browser, str) or (browser != "auto" and not os.path.isfile(os.path.expanduser(browser))):
        raise ConfigError(f'[web_form].browser 는 "auto" 나 실제로 있는 실행 파일의 전체 경로 (지금 값: {browser!r})')
    settings["browser"] = os.path.expanduser(browser)
    profile = settings["profile"]
    if not isinstance(profile, dict) or any(not isinstance(text, str) for text in profile.values()):
        raise ConfigError('[web_form.profile] 은 이름 = "글" 모양')
    return settings


# 모델이 읽을 수 있는 폴더들 => 이 안에 있는 로그인.yaml 은 쓰지 않음
def _model_folders(config:dict)->list[str]:
    folders:list = []
    for section in config.get("tools", {}).values():
        if isinstance(section, dict) and isinstance(section.get("read_roots"), list):
            folders += section["read_roots"]
    folders += config.get("web", {}).get("search", {}).get("index_roots", [])
    return folders


#######################################################################################################
# 레시피 열기
#######################################################################################################
#----------------------------------------------------------------------
# 화면 레시피 읽기 (틀리면 RecipeFileError) => 서버 · 브라우저를 쓰지 않으므로 recipe show 도 부름
#----------------------------------------------------------------------
# [bong][2026-12-30] -option : extra_words = 설정 risky_words (DA-038)
def open_web_recipe(recipe:Recipe, extra_words:tuple=()):
    if recipe.allowed_tools != [WEB_FORM_TOOL]:
        raise RecipeFileError(f'화면 레시피의 allowed-tools 는 {WEB_FORM_TOOL} 하나여야 합니다')
    with open(recipe.path, "rb") as f:
        skill_data = f.read()
    if len(find_secret_lines(skill_data.decode("utf-8-sig", errors="replace").split("\n"))) > 0:
        raise RecipeFileError(f'SKILL.md 에 비밀번호처럼 보이는 글이 있습니다. {LOGIN_FILE_NAME} 로 옮기세요')
    return read_web_recipe(folder=os.path.dirname(recipe.path), name=recipe.name, skill_data=skill_data, extra_words=extra_words)


#----------------------------------------------------------------------
# 지금 시작할 수 있는 레시피인지 (웹 화면의 목록 · 시작할 때, DA-026 3단계)
# -out: 못 하는 까닭 ('' 이면 됨)
#----------------------------------------------------------------------
def check_web_recipe(config:dict, recipe:Recipe)->str:
    try:
        settings = web_form_settings(config)
        _check_allowed(config=config, settings=settings)
        web_recipe = open_web_recipe(recipe, extra_words=tuple(settings["risky_words"]))
        _check_sites(config=config, settings=settings, sites=web_recipe.sites)
        _check_shop_model(config=config, web_recipe=web_recipe)
    except (WebFormRefused, RecipeFileError, ConfigError, OSError) as e:
        return str(e)
    return ""


# recipe show 에 더 보일 줄들 (비밀번호 파일은 읽지 않고 있는지만)
def web_recipe_lines(recipe:Recipe)->list[str]:
    web_recipe = open_web_recipe(recipe)
    lines = [f'── {STEPS_FILE_NAME} ──', f'사이트: {", ".join(web_recipe.sites)}']
    for number, step in enumerate(web_recipe.steps, start=1):
        detail = f' ← {step.value}' if step.value != "" else ""
        lines.append(f'{number:>2}. {step.shown()}{detail}')
        lines += [f'      - {line}' for line in step.lines]
    lines.append("로그인: " + ("저장된 계정 있음" if recipe.has_login else "직접"))
    return lines


# 켜져 있는지 · 사이트가 허용됐는지 (안 되면 WebFormRefused)
def _check_allowed(config:dict, settings:dict):
    if not settings["enabled"]:
        mark = locked_mark(config=config, full_key="web_form.enabled")
        if mark != "":
            raise WebFormRefused(f'화면 레시피가 꺼져 있습니다{mark}')
        raise WebFormRefused("화면 레시피가 꺼져 있습니다. 쓰려면 config/config.local.toml 에 [web_form] enabled = true 를 적으세요")
    if len(settings["allowed_sites"]) == 0:
        raise WebFormRefused(f'설정 [web_form].allowed_sites 가 비어 있습니다{locked_mark(config=config, full_key="web_form.allowed_sites")}')


def _check_sites(config:dict, settings:dict, sites:list[str]):
    for site in sites:                                  # [bong][2026-12-25] 자동 접속을 금지한 곳은 허용 목록에 적어도 안 됨 (DA-028 FR-002)
        reason = forbidden_reason(site)
        is_accepted = site in settings["risk_accepted_sites"]       # [bong][2026-12-27] 사용자가 위험을 알고 따로 적은 곳만 지나감 (이름이 똑같아야 함)
        if reason != "" and not is_accepted:
            raise WebFormRefused(reason)
    outside = [site for site in sites if site not in settings["allowed_sites"]]
    if len(outside) > 0:
        raise WebFormRefused(f'허용하지 않은 사이트가 레시피에 있습니다: {", ".join(outside)} — 설정 [web_form].allowed_sites'
                             f'{locked_mark(config=config, full_key="web_form.allowed_sites")}')


# [bong][2026-12-27] 금지한 곳을 열 때 확인 카드에 늘 보일 경고 -out: 줄들 (금지한 곳이 없으면 빈 목록)
def _risk_lines(sites:list[str])->list[str]:
    risky_sites = [site for site in sites if forbidden_reason(site) != ""]
    if len(risky_sites) == 0:
        return []
    return [f'  [주의] {", ".join(risky_sites)} 은(는) 승인 없는 자동 접속을 금지한다고 알려진 곳입니다. 계정 이용이 제한될 수 있습니다']


# [bong][2026-12-25] 쇼핑 레시피는 화면 그림을 모델에 보내므로, 밖의 모델이면 시작하지 않음 (DA-028 FR-004)
def _is_shop(web_recipe)->bool:
    return any(step.kind == "choose" for step in web_recipe.steps)


# 화면에서 안내 글을 다르게 보이려고 봄 => 못 읽는 레시피는 아닌 것으로 (까닭은 check_web_recipe 가 알림)
def is_shop_recipe(recipe:Recipe)->bool:
    try:
        return _is_shop(open_web_recipe(recipe))
    except (RecipeFileError, OSError):
        return False


def _check_shop_model(config:dict, web_recipe):
    reason = shop_model_reason(config) if _is_shop(web_recipe) else ""
    if reason != "":
        raise WebFormRefused(reason)


#----------------------------------------------------------------------
# 저장된 로그인 고르기
# -out: (secret | None, text:str) => text 는 확인 카드에 보일 글 ('' 이면 로그인 단계가 없음)
#----------------------------------------------------------------------
def _pick_login(config:dict, settings:dict, recipe:Recipe, web_recipe, notify)->tuple:
    if web_recipe.login is None:
        return None, ""
    if not recipe.has_login:
        return None, "브라우저에서 직접"
    if not settings["allow_saved_login"]:
        notify(f'[알림] 저장된 로그인을 쓰지 않습니다 ([web_form].allow_saved_login = false{locked_mark(config=config, full_key="web_form.allow_saved_login")})')
        return None, "브라우저에서 직접"
    folder = os.path.dirname(recipe.path)
    secret, reason = read_login(folder=folder, read_roots=_model_folders(config), shared_folder=PROJECT_ROOT)
    if reason != "":
        notify(f'[주의] {LOGIN_FILE_NAME} 을 쓰지 않습니다: {reason}')
    if secret is None:
        return None, "브라우저에서 직접"
    if can_leak_to_log():
        notify("[주의] 환경변수 DEBUG 가 켜져 있으면 비밀번호가 기록에 찍힐 수 있어 자동 로그인을 하지 않습니다")
        return None, "브라우저에서 직접"

    # 비밀번호를 다른 두 파일에도 적었으면 시작하지 않음 (나눠 주거나 모델에 들어가는 파일이라)
    if len(secret.password) >= MIN_SECRET_CHARS:
        for name in [os.path.basename(recipe.path), STEPS_FILE_NAME]:
            with open(os.path.join(folder, name), encoding="utf-8-sig") as f:
                if secret.password in f.read():
                    raise RecipeFileError(f'{name} 에 비밀번호가 적혀 있습니다. 그 파일에서 지우고 {LOGIN_FILE_NAME} 에만 두세요')
    if secret.password == "":
        return secret, "아이디만 자동, 비밀번호는 브라우저에서 직접"
    return secret, "자동 (저장된 계정)"


#######################################################################################################
# 실행
#######################################################################################################
def _make_finder(config:dict)->PhraseFinder:
    llm = config["llm"]
    return PhraseFinder(base_url=llm["base_url"], model=llm["model"], api_key=llm.get("api_key", ""), timeout_sec=llm.get("timeout_sec", 60))


def _make_browser(settings:dict, web_recipe)->PlaywrightBrowser:
    return PlaywrightBrowser(browser_path=settings["browser"], window=web_recipe.window, step_timeout_sec=settings["step_timeout_sec"])


#----------------------------------------------------------------------
# 화면 레시피 돌리기
# -in : config = 설정, recipe = find_recipe 결과, text = 하고 싶은 말, recorder = JsonlRecorder, notify = 진행 알림
# -option : read_line · show · show_error = 묻고 보이는 길 (웹 화면은 자기 것을 넣음), can_ask = 사람에게 물을 수 있는지 (None 이면 터미널인지 봄)
# -option : confirm = 확인 카드의 줄들 → bool, on_handed = 사람에게 넘긴 바로 뒤에 부름, check_stop = 멈춰야 하면 KeyboardInterrupt 를 냄 (웹 화면)
# -option : today · make_finder · make_browser · lock_path · make_chooser = 시험에서 바꿔 넣음
# [bong][2027-01-02] -option : note_work = 장부에 적는 함수 (웹은 대화마다 모아 두려고 자기 것을 넣음, DA-052)
# -out: 종료 코드
#----------------------------------------------------------------------
def run_web_recipe(config:dict, recipe:Recipe, text:str, recorder, notify, read_line=input, show=print, can_ask:bool | None=None, today:date | None=None,
                   show_error=None, confirm=None, on_handed=None, check_stop=None, make_finder=_make_finder, make_browser=_make_browser, lock_path:str=LOCK_PATH, make_chooser=ShopChooser, note_work=None)->int:
    settings = web_form_settings(config)
    if can_ask is None:
        can_ask = sys.stdin.isatty()
    if show_error is None:
        show_error = _print_error
    lock = None
    try:
        # 1) 시작해도 되는지 (브라우저 · 모델을 쓰기 전에)
        _check_allowed(config=config, settings=settings)
        if not can_ask:
            raise WebFormRefused("화면 레시피는 사람이 직접 시작할 때만 됩니다")
        web_recipe = open_web_recipe(recipe, extra_words=tuple(settings["risky_words"]))
        _check_sites(config=config, settings=settings, sites=web_recipe.sites)
        _check_shop_model(config=config, web_recipe=web_recipe)
        lock = _try_lock(os.path.expanduser(lock_path))
        if lock is None:
            raise WebFormRefused("다른 화면 레시피가 돌고 있습니다. 그 브라우저 창을 닫은 뒤 다시 하세요")
        return _run_allowed(config=config, settings=settings, recipe=recipe, web_recipe=web_recipe, text=text, recorder=recorder, notify=notify,
                            read_line=read_line, show=show, today=today or date.today(), make_finder=make_finder, make_browser=make_browser,
                            show_error=show_error, confirm=confirm, on_handed=on_handed, check_stop=check_stop, make_chooser=make_chooser, note_work=note_work)
    except WebFormRefused as e:
        show_error(f'[error]{e}')
        return EXIT_NOT_DONE
    except (RecipeFileError, OSError) as e:
        show_error(f'[error]레시피 {recipe.name}: {e}')
        return EXIT_WRONG
    finally:
        if lock is not None:
            _unlock(lock)


def _print_error(text:str):
    print(text, file=sys.stderr)


# 값 정하기 → 승인 → 채우기 → 넘기기 → 기록
def _run_allowed(config:dict, settings:dict, recipe:Recipe, web_recipe, text:str, recorder, notify, read_line, show, today:date, make_finder, make_browser,
                 show_error, confirm, on_handed, check_stop, make_chooser, note_work=None)->int:
    started = datetime.now().astimezone()
    run = WebFormRun(steps_total=len(web_recipe.steps) - 1)
    values:dict = {}
    finder = None
    browser = None
    exit_code = EXIT_NOT_DONE
    is_shop = _is_shop(web_recipe)                      # [bong][2026-12-25] DA-028
    has_cart = any(step.kind == "cart" for step in web_recipe.steps)                       # [bong][2026-12-27] 없으면 고른 상품의 화면까지만 (FR-012)
    by_price = any(step.kind == "choose" and step.value == "price" for step in web_recipe.steps)
    chooser = None
    work_text = "웹 화면 채우기 (올리지는 않음)"
    if is_shop:
        chooser = make_chooser(config=config, read_line=read_line, show=show, check_stop=check_stop, by_price=by_price, has_cart=has_cart)
        work_text = "상품을 찾아 견주고 고른 것을 장바구니에 담기 (결제는 하지 않음)" if has_cart else "상품을 찾아 견주고 고른 것의 화면 열기 (담거나 결제하지 않음)"
    show(f'레시피 {recipe.name} — {work_text}')
    try:
        secret, login_text = _pick_login(config=config, settings=settings, recipe=recipe, web_recipe=web_recipe, notify=notify)

        # 1) 말에서 조각 찾기 → 값 정하기
        finder = make_finder(config)
        phrases = finder.find(text=text, rules=web_recipe.values)
        maker = ValueMaker(recipe=web_recipe, profile=settings["profile"], holidays_dir=settings["holidays_dir"], today=today, read_line=read_line, show=show)
        values = maker.make(text=text, phrases=phrases)
        if chooser is not None:                         # [bong][2026-12-27] 이름을 견줄 찾는 말
            chooser.query = " ".join(value.text for value in values.values())

        # 2) 승인 (실행할 때마다, FR-014)
        card = card_lines(recipe=web_recipe, values=values, period=maker.period, login_text=login_text)
        card[1:1] = _risk_lines(web_recipe.sites)       # [bong][2026-12-27] 첫 줄 바로 아래
        if confirm is None:
            for line in card:
                show(line)
            is_approved = read_line("찾아볼까요? [y/N] " if is_shop else "채울까요? [y/N] ").strip().lower() in ["y", "yes", "예", "네"]
        else:                                           # 웹 화면은 카드 하나와 버튼으로
            is_approved = confirm(card)
        if not is_approved:
            run.end = "refused"
            run.message = "시작하지 않았습니다" if is_shop else "채우지 않았습니다"
        else:
            # 3) 채우기
            browser = make_browser(settings, web_recipe)
            browser.extra_words = tuple(settings["risky_words"])          # [bong][2026-12-30] DA-038
            if check_stop is not None:
                browser.check_stop = check_stop
            runner = WebFormRunner(browser=browser, notify=show, login_wait_sec=settings["login_wait_minutes"] * 60, step_timeout_sec=settings["step_timeout_sec"],
                                   choose_item=chooser)
            run = runner.run(recipe=web_recipe, values=values, secret=secret, run=run)
            exit_code = EXIT_OK if run.end == "done" else EXIT_NOT_DONE
            secret = None
            _hand_over(run=run, web_recipe=web_recipe, browser=browser, show=show, on_handed=on_handed)
    except KeyboardInterrupt:
        if not run.approved:                            # 넘긴 뒤의 Ctrl+C 는 창을 닫는 것일 뿐
            run.end = "cancelled"
            run.message = "멈췄습니다"
    except EOFError:                                    # 입력을 닫음 (Ctrl+D)
        run.end = "cancelled"
        run.message = "그만뒀습니다"
    except (ModelNotReady, BrowserNotReady, RecipeFileError) as e:
        run.end = "error"
        run.message = str(e)
        exit_code = EXIT_WRONG
    except WebFormError as e:                           # 값을 정하지 못함
        run.message = str(e)
    finally:
        if browser is not None:
            browser.close()
        if finder is not None:
            run.model_calls = finder.calls + (chooser.calls if chooser is not None else 0)
            finder.close()

    # 4) 결과와 기록
    if run.end == "error" or not run.approved:          # 나머지는 _hand_over 가 이미 알림
        show_error(run.message)
    if run.approved:                                    # [bong][2027-01-02] 작업 장부 (DA-052) => 화면에 넣은 값은 넘기지 않음
        note_screen = note_work if note_work is not None else WorkLog(config).note_screen
        note_screen(request=text, end=run.end, kind="쇼핑" if _is_shop(web_recipe) else "화면 채우기", recipe_name=recipe.name)
    recorder.write_web_form(run_id=uuid.uuid4().hex, question=text, recipe={"name": recipe.name, "sha": web_recipe.sha}, run=run, started=started,
                            values={name: value.text for name, value in values.items()})
    return exit_code


# 끝난 모습을 알리고 창이 닫힐 때까지 기다림
def _hand_over(run:WebFormRun, web_recipe, browser, show, on_handed=None):
    if run.end in ["closed", "cancelled"]:
        show(run.message)
        return
    if run.end == "stopped":
        show(run.message)
        show("브라우저는 열어 두었습니다. 직접 이어서 하거나 창을 닫으세요. 다시 실행하면 처음부터 합니다")
    else:
        if run.end == "different":
            show(f'[주의] {run.message}')
        elif run.cart == "added":                       # [bong][2026-12-25] DA-028
            show("장바구니에 담았습니다. 남은 일은 직접 해 주세요.")
        elif _is_shop(web_recipe):                      # [bong][2026-12-27] 담는 단계가 없는 레시피
            show("고른 상품의 화면을 열었습니다. 남은 일은 직접 해 주세요.")
        else:
            show(f'칸은 다 채웠습니다 ({run.fill_sec}초). 남은 일은 직접 해 주세요.')
    if run.end in ["done", "different"]:
        for number, line in enumerate(web_recipe.steps[-1].lines, start=1):
            show(f'  {number}. {line}')
    if on_handed is None:
        show("브라우저 창을 모두 닫으면 끝납니다 (여기서 Ctrl+C 를 누르면 창도 닫힙니다)")
    else:
        show("다 하면 그 브라우저 창을 닫으세요. deepagent 를 먼저 끄면 창도 닫힙니다")
        on_handed(run)
    browser.wait_closed()


#######################################################################################################
# 점검 (deepagent doctor, FR-029)
#######################################################################################################
# -out: 점검 줄에 보일 글 (브라우저를 띄우지 못하면 예외)
def check_web_form(config:dict)->str:
    settings = web_form_settings(config)
    if not settings["enabled"]:
        return "꺼짐 ([web_form].enabled)"
    if len(settings["allowed_sites"]) == 0:
        raise RuntimeError("[web_form].allowed_sites 가 비어 있음")
    browser = PlaywrightBrowser(browser_path=settings["browser"], headless=True)
    try:
        browser.launch()
    finally:
        browser.close()
    detail = f'브라우저 띄움 · 허용 사이트 {len(settings["allowed_sites"])}개 · 저장된 로그인 {"허용" if settings["allow_saved_login"] else "안 씀"}'
    this_year = date.today().year
    missing = read_holidays(settings["holidays_dir"], years=[this_year, this_year + 1]).missing_years
    if len(missing) > 0:
        detail += f'\n      주의: 휴일 표가 없는 해 {", ".join(str(year) for year in missing)} ({settings["holidays_dir"]})'
    return detail
