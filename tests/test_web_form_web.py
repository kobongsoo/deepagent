#----------------------------------------------------------------------
# 웹 화면에서 화면 레시피 돌리기 시험 (DA-026 3단계) — 가짜 모델 · 가짜 브라우저, 끝에 실제 브라우저로 한 번
#----------------------------------------------------------------------
import asyncio
import functools
import json
import time

import httpx
import pytest

from da_adapters import JsonlRecorder, read_runs
from da_app import web_form_cli
from da_app.web import WebHub
from da_app.web import session as web_session
from da_app.web.recipes import WebRecipes
from da_app.web.web_form import WebFormTurn
from test_web import TOKEN, RunningServer, collect, kinds
from test_web_form import FakeBrowser, FakeFinder, PHRASES, SAID, TODAY, make_config, site  # noqa: F401
from web_form_kit import NAME, TEST_LOGIN, browser_path, fake_site, write_web_recipe


# 사용자가 창을 닫을 때까지 기다리는 가짜 브라우저
class OpenBrowser(FakeBrowser):
    is_open = True

    def wait_closed(self):
        self._do("wait_closed")
        while self.is_open:
            self.check_stop()
            time.sleep(0.01)


class Setup:
    def __init__(self, tmp_path, monkeypatch, timeout_sec=30, browser=None, make_browser=None, **section):
        self.config = make_config(tmp_path, **section)
        self.browser = browser or OpenBrowser()
        run = functools.partial(web_form_cli.run_web_recipe, today=TODAY, make_finder=lambda config: FakeFinder(PHRASES),
                                make_browser=make_browser or (lambda settings, recipe: self.browser), lock_path=str(tmp_path / "lock"))
        monkeypatch.setattr(web_session, "WebFormTurn", functools.partial(WebFormTurn, run=run))
        self.hub = WebHub(approval_timeout_sec=timeout_sec, recorder=JsonlRecorder(folder=self.config["trace"]["dir"], save_text=False), connection_of=lambda: "")
        self.hub.recipes = WebRecipes(config=self.config, make_agent=lambda recipe: pytest.fail("에이전트를 만들면 안 됨"))

    def start(self):
        tab = self.hub.new_tab()
        assert self.hub.start_ask(tab=tab, question=SAID, recipe_name=NAME)[1] == ""
        return tab

    def row(self)->dict:
        return read_runs(self.config["trace"]["dir"])[0][0]


@pytest.fixture
def make(tmp_path, monkeypatch):
    made:list = []

    def make_setup(**options):
        write_web_recipe(tmp_path / "recipes")
        made.append(Setup(tmp_path, monkeypatch, **options))
        return made[-1]
    yield make_setup
    for setup in made:                                  # 시험이 실패해도 스레드를 남기지 않음
        setup.hub.close()


async def wait_ended(hub):
    for _ in range(500):
        if not any(form.is_alive() for form in hub.forms):
            return
        await asyncio.sleep(0.01)
    pytest.fail("스레드가 끝나지 않음")


def lines(events)->str:
    return "\n".join(event["data"]["text"] for event in events if event["kind"] == "form_line")


async def test_question_card_fill_and_hand_over(make):
    setup = make()
    hub = setup.hub
    tab = setup.start()
    question = (await collect(tab, until="form_question"))[-1]["data"]
    assert question["kind"] == "choice" and setup.browser.log == []
    other = hub.new_tab()
    assert hub.answer_form(tab=other, question_id=question["id"], answer="2") == "gone"         # 다른 탭은 답하지 못함
    assert [hub.answer_form(tab=tab, question_id=question["id"], answer=bad) for bad in [None, 2, "가" * 501, "a\nb"]] == ["bad"] * 4
    assert hub.answer_form(tab=tab, question_id=question["id"], answer="2") == "ok"
    assert hub.answer_form(tab=tab, question_id=question["id"], answer="2") == "gone"           # 두 번 답하지 못함
    card = (await collect(tab, until="form_question"))[-1]["data"]
    assert card["kind"] == "confirm" and "휴가신청서(개발_홍길동)" in "\n".join(card["lines"]) and setup.browser.log == []       # 누르기 전에는 열지 않음
    hub.answer_form(tab=tab, question_id=card["id"], answer="y")
    events = await collect(tab, until="form_done")
    assert events[-1]["data"] == {"end": "done"} and "결재요청" in lines(events) and "Ctrl+C" not in lines(events)
    await asyncio.wait_for(tab.run_task, 5)
    assert not tab.is_busy()                             # 창이 열려 있어도 다른 질문을 할 수 있음

    # 창이 열려 있는 동안 다른 화면 레시피는 시작하지 못함
    second = hub.new_tab()
    hub.start_ask(tab=second, question=SAID, recipe_name=NAME)
    assert "돌고 있습니다" in lines(await collect(second, until="form_done"))
    setup.browser.is_open = False
    assert "창이 닫혀" in (await collect(tab, until="form_line"))[-1]["data"]["text"]
    await wait_ended(hub)
    assert setup.browser.log[-1][0] == "close"
    row = setup.row()
    assert row["source"] == "web_form" and row["web_form"]["end"] == "done" and "2026.12.28" not in json.dumps(row)


@pytest.mark.parametrize("way", ["no", "stop", "leave", "timeout", "drop"])
async def test_ends_without_opening(make, way):
    setup = make(timeout_sec=0.3 if way == "timeout" else 30)
    tab = setup.start()
    question = (await collect(tab, until="form_question"))[-1]["data"]
    if way == "no":
        setup.hub.answer_form(tab=tab, question_id=question["id"], answer="2")
        card = (await collect(tab, until="form_question"))[-1]["data"]
        setup.hub.answer_form(tab=tab, question_id=card["id"], answer="n")
    if way == "stop":
        setup.hub.stop(tab)
    if way == "leave":                                  # 탭을 닫음
        setup.hub.on_disconnect(tab)
    if way == "drop":
        await setup.hub.drop_tab(tab)
    await wait_ended(setup.hub)
    assert setup.row()["web_form"]["approved"] is False and setup.browser.log == []


# 넘긴 뒤 서버를 끄면 크롬도 닫음 · 넘긴 뒤 탭을 닫으면 크롬은 그대로
async def test_server_close_closes_the_browser(make):
    setup = make()
    tab = setup.start()
    for answer in ["2", "y"]:
        question = (await collect(tab, until="form_question"))[-1]["data"]
        setup.hub.answer_form(tab=tab, question_id=question["id"], answer=answer)
    await collect(tab, until="form_done")
    setup.hub.on_disconnect(tab)
    await asyncio.sleep(0.1)
    assert setup.hub.forms[0].is_alive() and setup.browser.log[-1][0] == "wait_closed"
    setup.hub.close()
    await wait_ended(setup.hub)
    assert setup.browser.log[-1][0] == "close" and setup.row()["web_form"]["end"] == "done"


async def test_refused_when_off(make):
    setup = make(enabled=False)
    tab = setup.hub.new_tab()
    run_id, error = setup.hub.start_ask(tab=tab, question=SAID, recipe_name=NAME)
    assert run_id == "" and "꺼져 있습니다" in error and setup.hub.forms == []


async def test_http_needs_the_token(make):
    setup = make()
    async with RunningServer(setup.hub) as server, httpx.AsyncClient(headers={"X-DA-Token": TOKEN}) as client:
        tab = setup.start()
        question = (await collect(tab, until="form_question"))[-1]["data"]
        path = f'{server.base}/api/sessions/{tab.tab_id}/form/'
        assert (await client.post(path + question["id"], json={"answer": "2"}, headers={"X-DA-Token": "x"})).status_code == 403
        assert (await client.post(path + question["id"], json={"answer": 2})).status_code == 400
        assert (await client.post(path + "q_none", json={"answer": "2"})).status_code == 410
        assert (await client.post(path + question["id"], json={"answer": "2"})).status_code == 204
        assert "form_question" in kinds(await collect(tab, until="form_question"))


# 실제 브라우저 · 지어낸 사이트 · 저장된 로그인 => 비밀번호가 이벤트 어디에도 없음
async def test_real_from_web(site, tmp_path, monkeypatch):  # noqa: F811
    site.variant, site.login_mode = "", "ok"
    site.login_tries = site.submits = site.saves = 0
    kept:list = []

    def make_browser(settings, recipe):
        kept.append(web_form_cli.PlaywrightBrowser(browser_path=browser_path(), headless=True, step_timeout_sec=3))
        return kept[0]
    monkeypatch.setattr(web_form_cli, "read_login", functools.partial(web_form_cli.read_login, home=str(tmp_path)))     # 임시 폴더를 내 사용자 폴더로 침
    write_web_recipe(tmp_path / "recipes", login_site=site.login_site, app_site=site.app_site, login=TEST_LOGIN)
    setup = Setup(tmp_path, monkeypatch, make_browser=make_browser, allowed_sites=[site.login_site, site.app_site])
    tab = setup.start()
    seen:list = []
    try:
        for answer in ["2", "y"]:
            seen += await collect(tab, until="form_question", timeout=30)
            setup.hub.answer_form(tab=tab, question_id=seen[-1]["data"]["id"], answer=answer)
        seen += await collect(tab, until="form_done", timeout=60)
    finally:
        setup.hub.close()
        await wait_ended(setup.hub)
    assert seen[-1]["data"] == {"end": "done"}, lines(seen)
    assert (site.login_tries, site.submits, site.saves) == (1, 0, 0) and kept[0].browser is None
    assert fake_site.TEST_PASSWORD not in json.dumps(seen, ensure_ascii=False)
