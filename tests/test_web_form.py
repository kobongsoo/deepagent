#----------------------------------------------------------------------
# 화면 레시피 시험 (DA-026) — 단계표 · 막을 이름 · 실행 · 명령. 모델 서버 없이
# - 실제 브라우저로 하는 시험은 브라우저가 없으면 건너뜀 (지어낸 사이트에만 붙음)
#----------------------------------------------------------------------
import json
import os
from datetime import date

import pytest

import httpx
from da_adapters import JsonlRecorder, read_runs
from da_app import cli, web_form_cli
from da_app.config import DEFAULT_CONFIG_PATH, load_config
from da_app.history import format_list, format_run
from da_app.recipe_cli import format_recipes
from da_app.recipes import RecipeError, check_tools, find_recipe, open_read_only_recipe
from da_app.web.recipes import WebRecipes
from da_app.web_form_cli import check_web_form, run_web_recipe, web_form_settings, web_recipe_lines
from da_core import ConfigError
from da_web_form import (BrowserClosed, BrowserNotReady, FormValue, LoginSecret, PhraseFinder, PlaywrightBrowser, RecipeFileError, StepStopped, Target,
                         WebFormRunner, is_blocked_name, parse_web_recipe, read_phrases)
from web_form_kit import NAME, SKILL, STEPS, browser_path, fake_site, write_web_recipe

FakeSite, TEST_ID, TEST_PASSWORD = fake_site.FakeSite, fake_site.TEST_ID, fake_site.TEST_PASSWORD
TODAY = date(2026, 12, 25)
SAID = "낼부터 3일간 가사일로 휴가신청을 하고 싶다"
PHRASES = {"시작일": "낼부터", "일수": "3일간", "사유": "가사일"}


def parse(steps:str=STEPS):
    return parse_web_recipe(name=NAME, data=steps.replace("LOGIN", "127.0.0.1:1").replace("APP", "127.0.0.1:2").encode(), skill_data=SKILL.encode())


#######################################################################################################
# 막을 이름
#######################################################################################################
@pytest.mark.parametrize("name", ["결재요청", "결재 요청", "결\u200b재요청", "[결재요청]", "상신하기", "문서 삭제", "회수", "재기안", "확인", "저장", "임시 저장", "SUBMIT", "Send", "기안", "승인", "제출"])
def test_blocked_names(name):
    assert is_blocked_name(name)


@pytest.mark.parametrize("name", ["전자결재", "기안문작성", "휴가신청서", "결재선", "로그인", "결재대기함", "다음", ""])
def test_names_that_pass(name):
    assert not is_blocked_name(name)


#######################################################################################################
# 단계표
#######################################################################################################
def test_read_steps():
    recipe = parse()
    assert [step.kind for step in recipe.steps] == ["login", "open", "click", "expect", "fill", "select", "fill", "fill", "fill", "hand_over"]
    assert recipe.steps[-2].target == Target(by="row", text="휴가기간", index=2, of=4) and len(recipe.steps[-1].lines) == 2
    assert recipe.window == (1600, 1000) and len(recipe.sha) == 12
    assert parse(STEPS + "# 한 글자\n").sha != recipe.sha


@pytest.mark.parametrize("before, after, words", [
    ("click: {name: 휴가신청서, within: table}", "click: {name: 결재 요청}", "누를 수 없습니다"),
    ("  - login\n", "  - login\n  - save: 임시저장\n", "모르는 할 일"),
    ("  - login\n", "  - login\n  - login\n", "맨 앞에 한 번만"),
    ("  - login\n", "", "모두 있어야"),
    ("open: http://APP/list", "open: http://example.com/list", "https"),
    ("open: http://APP/list", "open: https://APP@evil.com/list", "sites"),
    ("start: http://LOGIN/", "start: http://10.0.0.1/", "https"),
    ("done_site: APP", "done_site: LOGIN", "서로 달라야"),
    ("done_site: APP", "done_site: other.com", "sites 에 없습니다"),
    ("  button: 로그인\n", "  button: 로그인\n  password: abcd1234\n", "로그인.yaml 로 옮기세요"),
    ("{시작일}", "{시작날}", "values 에 없습니다"),
    ("index: 1, of: 4", "index: 1", "함께 적어야"),
    ("index: 1, of: 4", "index: 5, of: 4", "1 ~ 4"),
    ("within: table", "within: body", "table 만"),
    ("  일수: {kind: days}\n", "", "kind: days"),
    ("종료일: {kind: end_date}", "종료일: {kind: number}", "가운데 하나"),
    ("date_format: yyyy.mm.dd", "date_format: yy.mm.dd", "yyyy"),
    ("version: 1", "version: 1\nversion: 1", "읽을 수 없습니다"),
    ("version: 1", "version: 1\nnote: 메모", "모르는 칸"),
])
def test_wrong_steps_are_refused(before, after, words):
    assert before in STEPS
    with pytest.raises(RecipeFileError, match=words) as e:
        parse(STEPS.replace(before, after, 1))
    assert "abcd1234" not in str(e.value)


def test_hand_over_must_be_last():
    with pytest.raises(RecipeFileError, match="맨 마지막"):
        parse(STEPS + "  - expect: {row: 연차}\n")


#######################################################################################################
# 말 조각
#######################################################################################################
def test_phrases_must_be_in_the_words():
    answer = '```json\n{"시작일": "낼부터", "일수": "2026-12-28", "사유": "병원", "비밀": "낼"}\n```'
    assert read_phrases(answer=answer, text=SAID, names=["시작일", "일수", "사유"]) == {"시작일": "낼부터"}
    for wrong in ["", "모르겠습니다", "{깨짐", '{"시작일": 3}', "[1]"]:
        assert read_phrases(answer=wrong, text=SAID, names=["시작일"]) == {}


def test_model_gets_only_the_words():
    bodies:list = []

    def answer(request):
        bodies.append(json.loads(request.content))
        return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(PHRASES, ensure_ascii=False)}}]})
    finder = PhraseFinder(base_url="http://127.0.0.1:1/v1", model="m", transport=httpx.MockTransport(answer))
    assert finder.find(text=SAID, rules=parse().values) == PHRASES and finder.calls == 1
    assert bodies[0]["messages"][1] == {"role": "user", "content": SAID}
    assert "부서" not in bodies[0]["messages"][0]["content"] and "종료일" not in bodies[0]["messages"][0]["content"]
    assert finder.find(text=" ", rules=parse().values) == {} and finder.calls == 1


#######################################################################################################
# 실행 차례 (가짜 브라우저)
#######################################################################################################
class FakeBrowser:

    # -in : answers = wait_for_site 가 돌려줄 값들, stop_at = 이 일에서 낼 예외 {'click': StepStopped('…')}
    def __init__(self, answers=(True,), stop_at=None, different=()):
        self.log:list = []
        self.answers = list(answers)
        self.stop_at = stop_at or {}
        self.different = different
        self.place = ""

    def _do(self, name, *args):
        assert "release" not in [entry[0] for entry in self.log] or name in ["wait_closed", "close"], "넘긴 뒤에 화면을 건드림"
        self.log.append((name, *args))
        if name in self.stop_at:
            raise self.stop_at[name]

    def start(self, url):
        self._do("start", url)
        self.place = "127.0.0.1:1"

    def site(self):
        return self.place

    def login(self, rule, secret):
        self._do("login", secret.id)
        return secret.password != ""

    def wait_for_site(self, site, seconds):
        self._do("wait", seconds)
        answer = self.answers.pop(0)
        if answer:
            self.place = site
        return answer

    def has_value(self, target, text, is_select):
        return target.text not in self.different

    def forget_popups(self):
        pass

    def login_trouble(self, rule):
        return "로그인 화면에 그대로 있습니다"

    def check_place(self, sites):
        self._do("check_place")

    def __getattr__(self, name):
        return lambda *args: self._do(name, *args)


VALUES = {name: FormValue(name=name, text=text) for name, text in
          {"시작일": "2026.12.28", "일수": "3", "종료일": "2026.12.30", "연차": "3", "사유": "가사", "부서": "{이름}팀", "이름": "홍길동"}.items()}


def run_steps(browser, secret=None)->tuple:
    shown:list = []
    run = WebFormRunner(browser=browser, notify=shown.append, login_wait_sec=300, step_timeout_sec=15).run(recipe=parse(), values=VALUES, secret=secret)
    return run, shown


def test_steps_in_order_and_person_login():
    browser = FakeBrowser()
    run, shown = run_steps(browser)
    assert (run.end, run.steps_done, run.steps_total, run.login) == ("done", 9, 9, "person")
    names = [entry[0] for entry in browser.log]
    assert "login" not in names and names[-1] == "release" and any("직접 로그인" in line for line in shown)
    done = [(entry[0], entry[-1]) for entry in browser.log if entry[0] in ["fill", "select"]]
    assert done == [("fill", "휴가신청서({이름}팀_홍길동)"), ("select", "3"), ("fill", "가사"), ("fill", "2026.12.28"), ("fill", "2026.12.30")]
    for number, name in enumerate(names):               # 누르고 채우기 바로 앞에서 늘 주소를 봄
        if name in ["open", "click", "fill", "select", "expect"]:
            assert names[number - 1] == "check_place"


def test_saved_login_is_tried_once():
    browser = FakeBrowser()
    run, _ = run_steps(browser, secret=LoginSecret("a", "b"))
    assert run.login == "auto" and [entry for entry in browser.log if entry[0] == "wait"] == [("wait", 15)]
    browser = FakeBrowser(answers=[False, True])        # 틀렸거나 추가 인증 → 사람
    run, shown = run_steps(browser, secret=LoginSecret("a", "b"))
    assert run.login == "person" and run.end == "done" and [entry[0] for entry in browser.log].count("login") == 1
    assert any("다시 넣지는 않습니다" in line for line in shown)


def test_stops_and_closes():
    browser = FakeBrowser(stop_at={"click": StepStopped("'휴가신청서' 을(를) 찾지 못했습니다")})
    run, _ = run_steps(browser)
    assert (run.end, run.steps_done) == ("stopped", 2) and "3단계 '휴가신청서' 누르기에서 멈췄습니다" in run.message
    assert [entry[0] for entry in browser.log].count("click") == 1           # 다시 하지 않음
    assert run_steps(FakeBrowser(answers=[False]))[0].message.endswith("로그인하지 않았습니다")
    assert run_steps(FakeBrowser(stop_at={"open": BrowserClosed("브라우저가 닫혔습니다")}))[0].end == "closed"
    run, _ = run_steps(FakeBrowser(stop_at={"select": KeyboardInterrupt()}))
    assert (run.end, run.steps_done) == ("cancelled", 5)
    run, _ = run_steps(FakeBrowser(different=["연차"]))
    assert run.end == "different" and "'연차'" in run.message


#######################################################################################################
# 명령
#######################################################################################################
class FakeFinder:
    calls = 1

    def __init__(self, phrases):
        self.phrases = phrases

    def find(self, text, rules):
        return self.phrases

    def close(self):
        pass


def make_config(tmp_path, **section)->dict:
    config = load_config(DEFAULT_CONFIG_PATH)
    config["recipes"]["dirs"] = [str(tmp_path / "recipes")]
    config["trace"] = {"dir": str(tmp_path / "logs")}
    config["web_form"] = {"enabled": True, "allowed_sites": ["127.0.0.1:1", "127.0.0.1:2"], "holidays_dir": config["web_form"]["holidays_dir"], "browser": "auto",
                          "profile": {"부서": "개발", "이름": "홍길동"}, **section}
    return config


# 답을 차례로 주며 명령 하나 돌리기 -out: (종료 코드, 보인 글, 가짜 브라우저)
def run_command(config, tmp_path, answers=("2", "y"), browser=None, phrases=PHRASES, save_text=False, **options)->tuple:
    shown:list = []
    left = list(answers)
    browser = browser or FakeBrowser()

    def read_line(prompt):
        shown.append(prompt)
        answer = left.pop(0)
        if isinstance(answer, BaseException):
            raise answer
        return answer
    options = {"can_ask": True, "today": TODAY, "make_finder": lambda config: FakeFinder(phrases), "make_browser": lambda settings, recipe: browser,
               "lock_path": str(tmp_path / "lock"), **options}
    code = run_web_recipe(config=config, recipe=find_recipe(config=config, name=NAME), text=SAID, recorder=JsonlRecorder(folder=config["trace"]["dir"], save_text=save_text),
                          notify=shown.append, read_line=read_line, show=shown.append, **options)
    return code, "\n".join(shown), browser


def test_command(tmp_path):
    write_web_recipe(tmp_path / "recipes")
    config = make_config(tmp_path)
    code, shown, browser = run_command(config, tmp_path)
    assert code == 0 and [entry[0] for entry in browser.log][-2:] == ["wait_closed", "close"]
    for words in ["2026-12-26(토) ~ 2026-12-28(월), 근무일 1일", "휴가신청서(개발_홍길동)", '2026.12.28   ← "낼부터"', '가사   ← "가사일"', "브라우저에서 직접", "확인 못 함: 남은 연차"]:
        assert words in shown
    ending = shown[shown.index("칸은 다 채웠습니다"):]
    assert ending.index("결재선") < ending.index("[결재요청]") and "자가결재로 바로 최종승인" in ending      # FR-030
    row = read_runs(config["trace"]["dir"])[0][0]
    assert row["source"] == "web_form" and row["web_form"] | {"fill_sec": 0} == {"end": "done", "steps_done": 9, "steps_total": 9, "login": "person", "approved": True,
                                                                               "fill_sec": 0, "submitted": "unknown"}
    assert "가사" not in json.dumps(row, ensure_ascii=False) and "2026.12.28" not in json.dumps(row)
    assert "9/9단계" in format_run(row=row, uses=[]) and "화면 레시피 9/9단계 · done" in format_list([row])


def test_save_text_keeps_values_but_never_the_login(tmp_path):
    write_web_recipe(tmp_path / "recipes")
    config = make_config(tmp_path)
    run_command(config, tmp_path, save_text=True)
    row = read_runs(config["trace"]["dir"])[0][0]
    assert row["question"] == SAID and row["web_form"]["values"]["사유"] == "가사"


@pytest.mark.parametrize("answers, end", [(("2", ""), "refused"), (("2", "n"), "refused"), ((KeyboardInterrupt(),), "cancelled"), ((EOFError(),), "cancelled"), (("9", "x", ""), "stopped")])
def test_browser_does_not_open_without_yes(tmp_path, capsys, answers, end):
    write_web_recipe(tmp_path / "recipes")
    config = make_config(tmp_path)
    code, _, browser = run_command(config, tmp_path, answers=answers)
    assert code == 1 and browser.log == []
    row = read_runs(config["trace"]["dir"])[0][0]
    assert row["web_form"]["end"] == end and row["web_form"]["approved"] is False


@pytest.mark.parametrize("section, options, words", [
    ({"enabled": False}, {}, "꺼져 있습니다"), ({"allowed_sites": []}, {}, "비어 있습니다"), ({"allowed_sites": ["127.0.0.1:1"]}, {}, "허용하지 않은 사이트"),
    ({}, {"can_ask": False}, "사람이 직접")])
def test_command_is_refused(tmp_path, capsys, section, options, words):
    write_web_recipe(tmp_path / "recipes")
    code, _, browser = run_command(make_config(tmp_path, **section), tmp_path, answers=(), **options)
    assert code == 1 and browser.log == [] and words in capsys.readouterr().err


def test_wrong_recipes_stop_before_asking(tmp_path, capsys):
    config = make_config(tmp_path)
    for skill, words in [(SKILL.replace("fill_web_form", "fill_web_form, search_docs"), "하나여야"), (SKILL + "비밀번호: abcd9999\n", "비밀번호처럼 보이는")]:
        write_web_recipe(tmp_path / "recipes", skill=skill)
        code, _, browser = run_command(config, tmp_path, answers=())
        error = capsys.readouterr().err
        assert code == 2 and browser.log == [] and words in error and "abcd9999" not in error


def test_browser_or_model_not_ready(tmp_path, capsys):
    write_web_recipe(tmp_path / "recipes")
    config = make_config(tmp_path)
    assert run_command(config, tmp_path, browser=FakeBrowser(stop_at={"start": BrowserNotReady("못 띄움")}))[0] == 2
    config["llm"]["base_url"] = "http://127.0.0.1:9/v1"
    assert run_command(config, tmp_path, answers=(), make_finder=web_form_cli._make_finder)[0] == 2
    assert "모델 서버가 답하지 않습니다" in capsys.readouterr().err


def test_only_one_at_a_time(tmp_path, capsys):
    write_web_recipe(tmp_path / "recipes")
    lock = web_form_cli._try_lock(str(tmp_path / "lock"))
    assert run_command(make_config(tmp_path), tmp_path, answers=())[0] == 1 and "돌고 있습니다" in capsys.readouterr().err
    web_form_cli._unlock(lock)
    assert run_command(make_config(tmp_path), tmp_path)[0] == 0


@pytest.mark.parametrize("section", [{"enabled": "yes"}, {"allowed_sites": ["*.bizmeka.com"]}, {"allowed_sites": ["https://a.com"]}, {"allowed_sites": "a.com"}, {"browser": "/없는/브라우저"},
                                     {"step_timeout_sec": 0}, {"login_wait_minutes": True}, {"profile": {"부서": 3}}])
def test_wrong_settings(section):
    with pytest.raises(ConfigError):
        web_form_settings({"web_form": section})


def test_default_is_off():
    with open(DEFAULT_CONFIG_PATH, "rb") as f:
        import tomllib
        section = tomllib.load(f)["web_form"]
    assert section["enabled"] is False and section["allowed_sites"] == []


#######################################################################################################
# 다른 길에서는 막힘 (FR-026)
#######################################################################################################
def test_other_ways_are_refused(tmp_path):
    write_web_recipe(tmp_path / "recipes", login="id: a\npassword: b\n")
    config = make_config(tmp_path)
    recipe = find_recipe(config=config, name=NAME)
    assert recipe.is_web_form and recipe.has_login
    with pytest.raises(RecipeError, match="사람이 직접 시작할 때만"):
        check_tools(config=config, recipe=recipe)
    with pytest.raises(RecipeError, match="사람이 직접 시작할 때만"):       # 예약
        open_read_only_recipe(config=config, name=NAME)
    desk = WebRecipes(config=config, make_agent=lambda recipe: pytest.fail("에이전트를 만들면 안 됨"))
    assert desk.rows()[0]["error"] == "" and desk.rows()[0]["is_web_form"]
    assert desk.open(NAME)[1] is None                    # 웹 화면도 에이전트 없이 따로 돌림 (3단계)
    config["web_form"]["enabled"] = False
    assert "꺼져 있습니다" in desk.rows()[0]["error"]
    with pytest.raises(RecipeError, match="꺼져 있습니다"):
        desk.open(NAME)
    config["web_form"]["enabled"] = True
    assert "올리지 않음" in format_recipes(config) and "로그인.yaml 을 빼세요" in format_recipes(config)
    shown = "\n".join(web_recipe_lines(recipe))
    assert "저장된 계정 있음" in shown and "휴가사유" in shown

    # 단계 파일을 지우거나 도구 이름을 바꿔도 보통 레시피로 돌지 않음
    os.remove(os.path.join(os.path.dirname(recipe.path), "화면단계.yaml"))
    assert find_recipe(config=config, name=NAME).is_web_form
    write_web_recipe(tmp_path / "recipes", skill=SKILL.replace("fill_web_form", "search_docs"))
    assert find_recipe(config=config, name=NAME).is_web_form


# 모델이 쓰는 도구 어디에도 없음 · 비밀번호 파일을 읽는 곳은 하나
def test_no_model_tool_and_one_reader():
    from test_imports import PACKAGES_DIR
    users:dict = {"playwright": set(), "read_login(folder": set(), "fill_web_form": set()}
    for folder, _, files in os.walk(PACKAGES_DIR):
        for name in files:
            if name.endswith(".py"):
                with open(os.path.join(folder, name), encoding="utf-8") as f:
                    text = f.read()
                for word, found in users.items():
                    if word in text:
                        found.add(name)
    assert users["playwright"] == {"browser.py"} and users["read_login(folder"] == {"login_file.py", "web_form_cli.py"} and users["fill_web_form"] == {"store.py"}


def test_command_line_goes_the_new_way(tmp_path, monkeypatch):
    write_web_recipe(tmp_path / "recipes")
    config = make_config(tmp_path)
    monkeypatch.setattr(cli, "load_config", lambda path: config)
    monkeypatch.setattr(cli, "Commands", lambda **_: pytest.fail("에이전트 길로 가면 안 됨"))
    seen:list = []
    monkeypatch.setattr(web_form_cli, "run_web_recipe", lambda **options: seen.append(options["text"]) or 0)
    assert cli.main(["recipe", "run", NAME, SAID]) == 0 and seen == [SAID]


#######################################################################################################
# 실제 브라우저 (지어낸 사이트)
#######################################################################################################
@pytest.fixture(scope="module")
def site():
    browser = PlaywrightBrowser(browser_path=browser_path(), headless=True)
    try:
        browser.launch()
    except BrowserNotReady as e:
        pytest.skip(str(e))
    finally:
        browser.close()
    with FakeSite() as fake:
        yield fake


@pytest.fixture
def real(site):
    site.variant, site.login_mode = "", "ok"
    site.login_tries = site.submits = site.saves = 0
    browser = PlaywrightBrowser(browser_path=browser_path(), headless=True, step_timeout_sec=2)
    yield site, browser
    browser.close()
    assert site.submits == 0 and site.saves == 0        # 어떤 시험에서도 올리거나 저장하지 않음


def run_real(site, browser, secret=None, steps=STEPS, login_wait_sec=1)->tuple:
    recipe = parse_web_recipe(name=NAME, data=steps.replace("LOGIN", site.login_site).replace("APP", site.app_site).encode(), skill_data=b"")
    shown:list = []
    run = WebFormRunner(browser=browser, notify=shown.append, login_wait_sec=login_wait_sec, step_timeout_sec=2).run(recipe=recipe, values=VALUES, secret=secret)
    return run, "\n".join(shown)


GOOD = LoginSecret(TEST_ID, TEST_PASSWORD)


def test_real_fill(real):
    site, browser = real
    run, _ = run_real(site, browser, secret=GOOD)
    assert (run.end, run.message, run.login, site.login_tries) == ("done", "", "auto", 1)
    found = browser.page.evaluate("Object.fromEntries([...document.querySelectorAll('[name]')].map(e => [e.name, e.value]))")
    assert found == {"title": "휴가신청서({이름}팀_홍길동)", "h": "", "d1": "2026.12.28", "d2": "2026.12.30", "d3": "", "d4": "", "s1": "3", "s5": "0", "reason": "가사"}


# 멈춘 것만이 아니라 맞는 까닭으로 멈췄는지 => 다른 장치가 우연히 멈춘 것과 가림
STOP_WORDS = {"renamed": "찾지 못했습니다", "twice": "2개 보여", "notice": "누르지 못했습니다", "other_site": "없는 사이트로", "new_window": "새 창이", "extra_window": "새 창이",
              "alert": "알림창이", "no_reason": "찾지 못했습니다", "dates_two": "4개여야", "logged_out": "로그인이 풀렸습니다", "no_option": "고를 수 없습니다"}


@pytest.mark.parametrize("variant", fake_site.VARIANTS)
def test_real_different_screens_stop(real, variant):
    site, browser = real
    site.variant = variant
    run, _ = run_real(site, browser, secret=GOOD)
    assert run.end == "stopped" and STOP_WORDS[variant] in run.message


def test_real_value_changed_by_the_page(real):
    site, browser = real
    site.variant = "resets"
    run, _ = run_real(site, browser, secret=GOOD)
    assert run.end == "different" and "'휴가기간' 2번째 칸" in run.message


def test_real_wrong_password_once(real):
    site, browser = real
    run, shown = run_real(site, browser, secret=LoginSecret(TEST_ID, "틀린비번99"))
    assert run.end == "stopped" and site.login_tries == 1 and "틀린비번99" not in shown + run.message
    assert "로그인 화면에 그대로" in shown
    site.login_mode, site.login_tries = "extra", 0
    browser.close()
    run, _ = run_real(site, browser, secret=GOOD)
    assert run.login == "person" and site.login_tries == 1


def test_real_password_goes_only_to_the_right_place(real):
    site, browser = real
    site.login_mode = "text_password"                   # 비밀번호 칸이 글 칸으로 바뀜
    run, _ = run_real(site, browser, secret=GOOD)
    assert "종류가 달라" in run.message and site.login_tries == 0
    assert browser.page.locator("[name=password]").input_value() == ""
    browser.close()
    steps = STEPS.replace("start: http://LOGIN/", "start: http://APP/list")      # 다른 사이트의 화면
    run, _ = run_real(site, browser, secret=GOOD, steps=steps)
    assert "주소가 레시피" in run.message and site.login_tries == 0


# 도구가 낸 오류에는 비밀번호가 들어 있다 => 우리 오류와 그 뒤에 이어 붙은 오류 어디에도 없어야 함
def test_real_tool_error_does_not_carry_the_password(real):
    site, browser = real
    browser.start(f'http://{site.login_site}/')
    browser.page.evaluate("document.querySelector('[name=password]').disabled = true")
    rule = parse(STEPS).login
    rule.site = site.login_site
    with pytest.raises(StepStopped) as e:
        browser.login(rule, GOOD)
    error = e.value
    while error is not None:
        assert TEST_PASSWORD not in str(error)
        error = error.__cause__ or error.__context__


def test_real_blocked_name_on_the_screen(real):
    site, browser = real
    browser.start(f'http://{site.app_site}/form')
    browser.page.evaluate("document.querySelectorAll('button')[1].title = '결재요청'; document.querySelectorAll('button')[1].textContent = '다음'")
    with pytest.raises(StepStopped, match="누르면 안 되는"):
        browser.click(Target(by="name", text="다음"))
    browser.page.evaluate("document.querySelector('[name=reason]').type = 'password'")
    with pytest.raises(StepStopped):                    # 비밀번호 칸은 채우지 않음
        browser.fill(Target(by="row", text="휴가사유"), "가사")


# 넘긴 뒤 사람이 누른 [결재요청] 의 확인창을 도구가 저절로 닫지 않는지
def test_real_dialog_is_left_to_the_person(real):
    site, browser = real
    run_real(site, browser, secret=GOOD)
    dialogs:list = []
    browser.context.on("dialog", dialogs.append)
    browser.page.evaluate("setTimeout(() => { window.answer = confirm('올릴까요?'); }, 0)")
    for _ in range(20):
        browser.page.wait_for_timeout(50)
    assert len(dialogs) == 1
    dialogs[0].accept()                                 # 아직 열려 있어야 여기서 답할 수 있음 (저절로 닫혔으면 오류)
    assert browser.page.evaluate("window.answer") is True


def test_real_person_closes_the_window(real):
    site, browser = real
    run_real(site, browser, secret=GOOD)
    browser.page.evaluate("setTimeout(() => window.close(), 300)")
    browser.page.close()
    browser.wait_closed()
    assert browser.is_closed()


# 브라우저가 죽어도 임시 프로필(로그인 쿠키)을 남기지 않는지
def test_real_temp_profile_is_removed(real):
    site, browser = real
    before = dict(os.environ)
    browser.start(f'http://{site.login_site}/')
    folder = browser.temp_dir
    assert any("profile" in name for name in os.listdir(folder)) and dict(os.environ) == before
    with open(os.path.join(folder, "남은것"), "w") as f:
        f.write("x")
    browser.close()
    assert not os.path.exists(folder)


def test_doctor_line(site):
    assert check_web_form({"web_form": {"enabled": False}}).startswith("꺼짐")
    # (띄우기는 site 준비에서 이미 확인함)
    with pytest.raises(RuntimeError):
        check_web_form({"web_form": {"enabled": True}})
