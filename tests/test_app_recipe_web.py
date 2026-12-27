#----------------------------------------------------------------------
# 웹 화면에서 프로그램 레시피 돌리기 시험 (DA-029) — 가짜 모델 · 가짜 화면
#----------------------------------------------------------------------
import functools
import json

import pytest

from da_adapters import JsonlRecorder, read_runs
from da_app import app_recipe_cli
from da_app.app_recipe_cli import app_recipe_reason
from da_app.recipes import find_recipe
from da_app.web import WebHub
from da_app.web import session as web_session
from da_app.web.recipes import WebRecipes
from da_app.web.web_form import WebFormTurn
from test_app_recipe import CHAT, CHAT_TEXTS, FORM, MEMO, FakeEyes, FakeFinder, FakeScreen, changes, make_config
from test_web import collect
from test_web_form_web import lines, wait_ended

BUNDLES = {"/가온톡.app": "test.gaontalk", "/code.app": "com.microsoft.VSCode"}


def read_bundle(path):
    return BUNDLES[path], path


class Setup:
    def __init__(self, tmp_path, monkeypatch, screen=None, timeout_sec=30, **section):
        self.config = make_config(tmp_path, **section)
        self.screen = screen or FakeScreen()
        self.made = 0

        def make_screen(settings, program, check_stop):
            self.made += 1
            return self.screen
        run = functools.partial(app_recipe_cli.run_app_recipe, make_finder=lambda config: FakeFinder(CHAT_TEXTS), make_eyes=lambda config: FakeEyes(), make_screen=make_screen,
                                check_computer=lambda needs_picture: None, read_bundle=read_bundle, lock_path=str(tmp_path / "lock"))
        monkeypatch.setattr(web_session, "WebFormTurn", functools.partial(WebFormTurn, run=run))
        monkeypatch.setattr("da_app.web.recipes.app_recipe_reason", functools.partial(app_recipe_reason, read_bundle=read_bundle))
        self.hub = WebHub(approval_timeout_sec=timeout_sec, recorder=JsonlRecorder(folder=self.config["trace"]["dir"], save_text=False), connection_of=lambda: "")
        self.hub.recipes = WebRecipes(config=self.config, make_agent=lambda recipe: pytest.fail("에이전트를 만들면 안 됨"))

    # 확인 카드가 뜬 데까지 -out: (탭, 카드)
    async def start(self):
        tab = self.hub.new_tab()
        assert self.hub.start_ask(tab=tab, question="말", recipe_name=CHAT)[1] == ""
        return tab, (await collect(tab, until="form_question"))[-1]["data"]

    def row(self):
        return read_runs(self.config["trace"]["dir"])[0][0]


async def test_card_then_types_and_hands_over(tmp_path, monkeypatch):
    setup = Setup(tmp_path, monkeypatch)
    tab, card = await setup.start()
    text = "\n".join(card["lines"])
    assert card["kind"] == "confirm" and card["yes"] == "시작" and CHAT_TEXTS["보낼 글"] in text and "[멈춤]" in text and "Ctrl+C" not in text
    assert setup.made == 0                              # 누르기 전에는 프로그램을 건드리지 않음
    setup.hub.answer_form(tab=tab, question_id=card["id"], answer="y")
    events = await collect(tab, until="form_done")
    assert "[보내기]를 직접" in lines(events) and changes(setup.screen) == [("press", "김민지"), ("fill", "글")]
    await wait_ended(setup.hub)
    assert setup.row()["source"] == "app_recipe" and setup.row()["app_recipe"]["end"] == "done" and "김민지" not in json.dumps(setup.row(), ensure_ascii=False)


@pytest.mark.parametrize("way", ["no", "stop", "leave", "timeout"])
async def test_nothing_starts_without_yes(tmp_path, monkeypatch, way):
    setup = Setup(tmp_path, monkeypatch, timeout_sec=0.3 if way == "timeout" else 30)
    tab, card = await setup.start()
    if way == "no":
        setup.hub.answer_form(tab=tab, question_id=card["id"], answer="n")
    if way == "stop":
        setup.hub.stop(tab)
    if way == "leave":
        setup.hub.on_disconnect(tab)
    await wait_ended(setup.hub)
    assert setup.made == 0 and setup.row()["app_recipe"]["approved"] is False


# 도는 중에 [멈춤] 을 누르거나 탭을 닫으면, 찾던 것이 나타나도 누르지 않음
@pytest.mark.parametrize("way", ["stop", "leave"])
async def test_stops_while_working(tmp_path, monkeypatch, way):
    class SlowScreen(FakeScreen):
        is_ready = False

        def read_items(self):
            return super().read_items() if self.is_ready else []
    setup = Setup(tmp_path, monkeypatch, screen=SlowScreen(), step_timeout_sec=20)
    tab, card = await setup.start()
    setup.hub.answer_form(tab=tab, question_id=card["id"], answer="y")
    while "누르기" not in (await collect(tab, until="form_line"))[-1]["data"]["text"]:
        pass
    if way == "stop":
        setup.hub.stop(tab)
        assert "프로그램은 그대로" in (await collect(tab, until="stopped"))[-1]["data"]["text"]
    else:
        setup.hub.on_disconnect(tab)
    setup.screen.is_ready = True
    await wait_ended(setup.hub)
    assert changes(setup.screen) == [] and setup.row()["app_recipe"]["end"] == "cancelled"


def test_list_says_why(tmp_path, monkeypatch):
    setup = Setup(tmp_path, monkeypatch)
    rows = {row["name"]: row for row in setup.hub.recipes.rows()}
    assert rows[CHAT]["is_app_recipe"] and rows[CHAT]["error"] == "" and rows[MEMO]["error"] == ""
    assert "허락하지 않은 프로그램입니다: 비품대장" in rows[FORM]["error"]
    setup.config["llm"]["base_url"] = "https://api.example.com/v1"
    assert "밖으로 나갑니다" in app_recipe_reason(config=setup.config, recipe=find_recipe(config=setup.config, name=CHAT), read_bundle=read_bundle)
    setup.config["app_recipe"]["enabled"] = False
    tab = setup.hub.new_tab()
    assert "꺼져 있습니다" in setup.hub.start_ask(tab=tab, question="말", recipe_name=CHAT)[1] and not tab.is_busy()

