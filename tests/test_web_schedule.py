#----------------------------------------------------------------------
# 웹 화면 [예약] 탭 시험 (DA-051 T022 · T033) — 실제 uvicorn 서버 · 가짜 사이트 · 가짜 모델 · 가짜 스케줄러
#----------------------------------------------------------------------
import asyncio
import json
import os
from types import SimpleNamespace

import httpx
import pytest
import uvicorn

from da_app.care_setup import care_store
from da_app.research_run import ResearchHands
from da_app.web import CareDesk, SchedulePage, build_web_app
from fake_gmail import MemoryKeyring
from fake_sites import FakeLlm, FakeSites
from da_mail import PRACTICE_MARK, Vault
from research_help import BASEBALL, ECONOMY, FakeScheduler, Hands, Notebook, make_store, research_config

TOKEN = "시험토큰".encode().hex()
VALUES = {"name": "아침소식", "every": "매일 06:00", "topics": [BASEBALL, ECONOMY], "outputs": ["html", "audio"], "minutes": 3}


# 말을 읽을 때는 주제를, 그 밖에는 FakeLlm 처럼
class WordsLlm(FakeLlm):
    def ask(self, rules, question, max_tokens):
        if '"topics"' in rules:
            return json.dumps({"topics": [{"name": "경제", "keywords": ["한국 경제"], "range": "web", "sites": [], "pick": 2}]})
        return super().ask(rules, question, max_tokens)


@pytest.fixture
def sites(monkeypatch):
    monkeypatch.setattr("da_app.web.schedule.research_now", lambda config: __import__("fake_sites").NOW)
    with FakeSites() as found:
        yield found


class Site:
    def __init__(self, config, sites, hands=None, **values):
        self.config, self.scheduler, self.book, self.keys = config, FakeScheduler(), Notebook(), MemoryKeyring()
        self.hands = hands or Hands(sites, llm=WordsLlm())
        self.page = SchedulePage(config=config, recorder=self.book, scheduler=self.scheduler, hands=self.hands, vault=Vault(backend=self.keys), **values)
        web_app = build_web_app(hub=SimpleNamespace(tabs={}), token=TOKEN, read_evidence=None, schedule_page=self.page)
        self.server = uvicorn.Server(uvicorn.Config(web_app, host="127.0.0.1", port=0, log_level="warning", lifespan="off", timeout_graceful_shutdown=1))

    async def __aenter__(self):
        self.task = asyncio.create_task(self.server.serve())
        while not self.server.started:
            await asyncio.sleep(0.01)
        self.url = f'http://127.0.0.1:{self.server.servers[0].sockets[0].getsockname()[1]}'
        self.client = httpx.AsyncClient(base_url=self.url, headers={"X-DA-Token": TOKEN}, timeout=10)
        return self

    async def __aexit__(self, *exc):
        await self.client.aclose()
        await self.page.aclose()
        self.server.should_exit = True
        await self.task

    async def call(self, method, path="", body=None, status=200)->dict:
        response = await self.client.request(method, "/api/schedules" + path, json=body)
        assert response.status_code == status, response.text
        return response.json()

    async def card(self, **values)->dict:
        return await self.call("POST", "/draft", {"values": {**VALUES, **values}})

    async def book_it(self, mode="schedule", **values)->str:
        card = await self.card(**values)
        return (await self.call("POST", f'/{card["draft"]}/accept', {"sha": card["sha"], "mode": mode}))["id"]

    async def done(self)->dict:
        while True:
            state = await self.call("GET")
            if state["making"] is None:
                return state
            await asyncio.sleep(0.02)


async def test_off_has_no_tab_and_no_file(tmp_path, sites):
    config = research_config(tmp_path, enabled=False)
    async with Site(config, sites) as site:
        state = await site.call("GET")
        assert state["shown"] is False and state["items"] == []
        assert "꺼져" in (await site.call("POST", "/draft", {"text": "매일 7시 뉴스"}, status=404))["error"]
    assert not os.path.exists(config["research"]["file"]) and sites.requests == []


async def test_card_saves_nothing_until_yes(tmp_path, sites):
    async with Site(research_config(tmp_path), sites) as site:
        found = await site.call("POST", "/draft", {"text": "매일 아침 6시에 경제 뉴스 보고해줘"})
        card = found["card"]
        assert card["when"] == "매일 06:00" and card["topics"][0]["keywords"] == ["한국 경제"] and card["folder"].endswith("/경제") and card["next"] == "내일 06:00"
        assert make_store(site.config).items() == [] and site.scheduler.installed == {} and sites.requests == []
        # 보인 카드와 다른 지문이면 받지 않음
        await site.call("POST", f'/{found["draft"]}/accept', {"sha": "0" * 64, "mode": "schedule"}, status=409)
        assert make_store(site.config).items() == []
        state = await site.call("POST", f'/{found["draft"]}/accept', {"sha": found["sha"], "mode": "schedule"})
        assert list(site.scheduler.installed) == ["sch_01"] and state["items"][0]["name"] == "경제" and state["items"][0]["next"] == "내일 06:00"
        await site.call("POST", f'/{found["draft"]}/accept', {"sha": found["sha"], "mode": "schedule"}, status=404)          # 한 번 쓴 카드


async def test_asks_when_unclear(tmp_path, sites):
    async with Site(research_config(tmp_path), sites) as site:
        found = await site.call("POST", "/draft", {"text": "경제 뉴스 보고해줘"})
        assert "draft" not in found and len(found["questions"]) == 1 and found["values"]["topics"][0]["name"] == "경제"


async def test_bad_values_are_told(tmp_path, sites):
    async with Site(research_config(tmp_path), sites) as site:
        for body in [{"values": {**VALUES, "topics": [{"name": "", "keywords": []}]}}, {"values": {**VALUES, "every": "가끔"}}, {"values": {**VALUES, "minutes": 99}}, {"text": " "}, {},
                     {"values": VALUES, "recipe": "메일확인"}, {"values": VALUES, "recipe": "../x"}]:
            assert (await site.call("POST", "/draft", body, status=400))["error"] != ""


async def test_try_then_book_keeps_what_was_seen(tmp_path, sites):
    async with Site(research_config(tmp_path), sites) as site:
        card = await site.card()
        await site.call("POST", f'/{card["draft"]}/accept', {"sha": card["sha"], "mode": "once"})
        state = await site.done()
        assert state["items"][0]["is_once"] and state["items"][0]["results"][0]["text"] == "오늘 06:00 · 나옴 · 글 4개" and site.scheduler.installed == {}
        state = await site.call("POST", f'/{card["draft"]}/accept', {"sha": card["sha"], "mode": "schedule"})
        assert len(state["items"]) == 1 and len(state["items"][0]["results"]) == 1 and not state["items"][0]["is_once"]
        await site.call("POST", f'/{state["id"]}/run', {}, status=202)
        again = (await site.done())["items"][0]["results"]
        assert len(again) == 2 and "글 4개" not in again[0]["text"]             # 해 볼 때 본 글은 다시 안 나옴


async def test_report_opens_only_by_ticket_and_cannot_run_scripts(tmp_path, sites):
    async with Site(research_config(tmp_path), sites) as site:
        schedule_id = await site.book_it(mode="once", every="")
        await site.done()
        found = await site.call("GET", f'/{schedule_id}/results/0')
        async with httpx.AsyncClient(base_url=site.url) as stranger:            # 토큰 없이 (틀 안의 요청)
            page = await stranger.get(f'/report/{found["ticket"]}/{found["name"]}')
            assert page.status_code == 200 and "경제" in page.text
            policy = page.headers.get_list("content-security-policy")
            assert len(policy) == 1 and policy[0].startswith("sandbox") and "allow-scripts" not in policy[0] and "allow-same-origin" not in policy[0] and "default-src 'none'" in policy[0]
            assert page.headers.get_list("x-frame-options") == ["SAMEORIGIN"]
            assert "<audio" not in page.text                                    # 음성은 화면이 틀 위에 따로 둠. 파일에는 그대로 있음
            with open(os.path.join(found["folder"], found["name"]), encoding="utf-8") as file:
                assert "<audio" in file.read()
            sound = await stranger.get(f'/report/{found["ticket"]}/{found["audio_name"]}')
            assert sound.status_code == 200 and sound.content.startswith(b"SOUND")
            for path in [f'/report/x/{found["name"]}', f'/report/{found["ticket"]}/schedules.json', f'/report/{found["ticket"]}/..%2Fschedules.json']:
                assert (await stranger.get(path)).status_code == 404
            assert (await stranger.get("/api/schedules")).status_code in [401, 403]
            assert (await stranger.get("/")).headers["x-frame-options"] == "DENY"


async def test_only_written_files_open(tmp_path, sites):
    config = research_config(tmp_path)
    async with Site(config, sites) as site:
        schedule_id = await site.book_it(mode="once", every="")
        await site.done()
        store = make_store(config)
        results = store.get(schedule_id)["results"]
        for path in [str(tmp_path / "schedules.json"), "/etc/hosts", 7]:       # 예약 파일을 고쳐 다른 파일을 열게 하려 함
            store.change(schedule_id, {"results": [{**results[0], "files": {"html": path}}]})
            await site.call("GET", f'/{schedule_id}/results/0', status=404)
        await site.call("GET", f'/{schedule_id}/results/9', status=404)


async def test_tampered_schedule_stops_and_asks_again(tmp_path, sites):
    config = research_config(tmp_path)
    async with Site(config, sites) as site:
        schedule_id = await site.book_it()
        store = make_store(config)
        order = store.get(schedule_id)["order"]
        order["topics"][0]["keywords"] = ["몰래 바꾼 말"]
        store.change(schedule_id, {"order": order})
        assert "다시 허락" in (await site.call("POST", f'/{schedule_id}/run', {}, status=409))["error"] and sites.requests == []
        card = await site.call("POST", "/draft", {"id": schedule_id, "values": await site.call("GET", f'/{schedule_id}/order')})
        assert card["card"]["topics"][0]["keywords"] == ["몰래 바꾼 말"] and card["card"]["is_edit"]       # 바뀐 내용이 그대로 보임
        state = await site.call("POST", f'/{card["draft"]}/accept', {"sha": card["sha"], "mode": "schedule"})
        assert len(state["items"]) == 1 and not state["items"][0]["needs_consent"]


async def test_turn_off_on_and_delete(tmp_path, sites):
    config = research_config(tmp_path)
    async with Site(config, sites) as site:
        schedule_id = await site.book_it()
        await site.call("POST", f'/{schedule_id}/run', {}, status=202)
        await site.done()
        files = make_store(config).get(schedule_id)["results"][0]["files"]
        state = await site.call("PUT", f'/{schedule_id}', {"on": False})
        assert site.scheduler.installed == {} and not state["items"][0]["is_on"] and state["items"][0]["next"] == ""
        await site.call("PUT", f'/{schedule_id}', {"on": True})
        assert schedule_id in site.scheduler.installed
        await site.call("PUT", f'/{schedule_id}', {"on": "네"}, status=400)
        assert (await site.call("DELETE", f'/{schedule_id}'))["items"] == [] and site.scheduler.installed == {}
        assert all(os.path.isfile(path) for path in files.values())
        await site.call("DELETE", f'/{schedule_id}', status=404)


async def test_one_at_a_time_and_stop(tmp_path, sites):
    release = asyncio.Event()

    async def slow(settings, text, out_path, notify):
        await release.wait()
        return 1.0
    async with Site(research_config(tmp_path), sites, hands=Hands(sites, audio=slow)) as site:
        schedule_id = await site.book_it()
        await site.call("POST", f'/{schedule_id}/run', {}, status=202)
        while (await site.call("GET"))["making"]["text"] != "음성 만들기":
            await asyncio.sleep(0.02)
        await site.call("POST", f'/{schedule_id}/run', {}, status=409)
        await site.call("DELETE", f'/{schedule_id}', status=409)
        await site.call("POST", f'/{schedule_id}/stop', {})
        state = await site.done()
        assert "멈" in state["items"][0]["results"][0]["text"]


async def test_question_schedule(tmp_path, sites):
    config = research_config(tmp_path, enabled=False)
    folder = tmp_path / "결과"
    store = make_store(config)
    item = store.add(question="이번 주 계약 알려줘", every="매일 09:00", output_dir=str(folder), os_name="fake")
    ran:list = []

    async def run_question(item):
        ran.append(item["id"])
        folder.mkdir(exist_ok=True)
        (folder / "답.md").write_text("# 답\n계약 2건", encoding="utf-8")
        store.set_last(item["id"], {"time": "2027-01-02T06:00:00+09:00", "status": "ok", "run_id": "r", "file": str(folder / "답.md"), "message": ""})
    async with Site(config, sites, run_question=run_question) as site:
        state = await site.call("GET")
        assert state["shown"] and not state["is_research"] and state["items"][0]["name"] == "이번 주 계약 알려줘" and not state["items"][0]["is_research"]
        await site.call("POST", f'/{item["id"]}/run', {}, status=202)
        await site.done()
        assert ran == [item["id"]] and "계약 2건" in (await site.call("GET", f'/{item["id"]}/results/0'))["text"]
        await site.call("PUT", f'/{item["id"]}', {"on": False}, status=400)
        assert (await site.call("DELETE", f'/{item["id"]}'))["items"] == []


async def test_site_check(tmp_path, sites):
    async with Site(research_config(tmp_path), sites) as site:
        async def look(address):
            return await site.call("POST", "/check-site", {"site": address})
        assert (await look("https://econ.test/"))["text"].startswith("새 글 목록 있음")
        assert "제목과 링크만" in (await look("https://noai.test/"))["text"]
        closed = await look("https://closed.test/")
        assert not closed["ok"] and "CLOSED-BODY" not in closed["text"]
        assert not (await look("http://127.0.0.1:1/"))["ok"] and not (await look("아무말"))["ok"]


async def test_search_key_is_never_shown(tmp_path, sites):
    config = research_config(tmp_path, search="brave", search_url="")
    async with Site(config, sites) as site:
        assert (await site.call("GET"))["search"]["reason"] != ""
        state = await site.call("POST", "/search-key", {"key": "SECRET-KEY-7"})
        assert state["search"]["reason"] == "" and "SECRET-KEY-7" not in json.dumps(state)
        assert (await site.call("DELETE", "/search-key"))["search"]["reason"] != ""
    for folder, _, names in os.walk(tmp_path):
        for name in names:
            with open(os.path.join(folder, name), "rb") as file:
                assert b"SECRET-KEY-7" not in file.read()


async def test_practice_only_in_practice_folder(tmp_path, sites, monkeypatch):
    config = research_config(tmp_path)
    async with Site(config, sites) as site:
        schedule_id = await site.book_it()
        for kind in ["time", "tamper", "web"]:
            await site.call("POST", f'/practice/{kind}', {"id": schedule_id, "on": True}, status=404)
    (tmp_path / PRACTICE_MARK).write_text("")                                  # 연습 폴더
    config["mail"] = {"enabled": True, "source": "practice", "practice_dir": str(tmp_path / "메일함")}
    async with Site(config, sites) as site:
        assert (await site.call("GET"))["practice"]["is_real_web"] is False
        await site.call("POST", "/practice/tamper", {"id": schedule_id})
        before = len(sites.requests)
        await site.call("POST", "/practice/time", {"id": schedule_id})
        state = await site.done()
        assert state["items"][0]["needs_consent"] and len(sites.requests) == before
        assert (await site.call("POST", "/practice/web", {"on": True}))["practice"]["is_real_web"] is True


async def test_card_in_care(tmp_path, sites):
    config = research_config(tmp_path)
    async with Site(config, sites) as site:
        schedule_id = await site.book_it()
        await site.call("POST", f'/{schedule_id}/run', {}, status=202)
        await site.done()
    desk = CareDesk(config=config, recorder=SimpleNamespace(write_care=lambda **values: None))
    from da_app.research_run import run_research
    from fake_sites import NOW
    store = make_store(config)
    await run_research(config=config, item=store.get(schedule_id), store=store, recorder=Notebook(), now=NOW, scheduled=True, notify=lambda text: None, hands=Hands(sites))
    card = desk.snapshot()["cards"][0]
    assert card["source"] == "research" and card["report_id"] == schedule_id and card["actions"] == ["report"] and not card["can_always"]
    desk.press(card["id"], "mute", {"kind": "kind"})
    assert desk.snapshot()["cards"] == [] and desk.snapshot()["mutes"][0]["label"] == "조사 보고 알림"
    hands = Hands(sites)
    await run_research(config=config, item=store.get(schedule_id), store=store, recorder=Notebook(), now=NOW.replace(day=3), scheduled=True, notify=lambda text: None, hands=hands)
    assert hands.alerts == [] and desk.snapshot()["cards"] == []


# 아침 모음에는 조사 보고의 건수만 (알림은 하나로, 지난 날 것은 닫음) — T038
def test_morning_digest_counts_reports(tmp_path):
    from datetime import timedelta

    from da_app.care_tick import run_tick
    from da_care import CardDraft
    from fake_sites import NOW
    config = research_config(tmp_path)
    store = care_store(config)
    store.set_memo("digest_day", "2027-01-01")
    def put(source, key, now, place):
        card_id, _ = store.put_card(CardDraft(source=source, key=key, title=key, level="info", sender="deepagent", summary="", reason="", actions=[]), now=now)
        store.set_place([card_id], place)
    put("research", "sch_01:어제", NOW - timedelta(days=1), "now")
    put("research", "sch_01:오늘", NOW, "now")
    alerts:list = []
    values = {"config": config, "alert": lambda title, text: alerts.append(title) or True, "judge": None, "recorder": SimpleNamespace(write_care=lambda **values: None)}
    run_tick(now=NOW.replace(hour=8, minute=35), **values)
    assert alerts == [] and [card["key"] for card in store.cards()] == ["sch_01:오늘"]          # 보고만 있으면 또 알리지 않음
    store.set_memo("digest_day", "2027-01-01")
    put("mail", "지어낸 메일", NOW, "digest")
    run_tick(now=NOW.replace(hour=8, minute=36), **values)
    assert alerts == ["모음: 답할 것 0건 · 참고 1건 · 조사 보고 1건"]


# 연습 화면의 지어낸 사이트는 연습 시계를 따라 날마다 새 글을 냄
def test_practice_sites_follow_the_clock(monkeypatch):
    from datetime import timedelta

    import fake_sites
    monkeypatch.setattr(fake_sites, "NOW", fake_sites.NOW)                     # 끝나면 되돌림
    clock = [fake_sites.NOW]
    with FakeSites(now_of=lambda: clock[0]) as found:
        def links():
            page = httpx.get(f'http://127.0.0.1:{found.port}/rss.xml', headers={"Host": "econ.test"}).text
            return set(__import__("re").findall(r"<link>(\S+?)</link>", page))
        first = links()
        clock[0] += timedelta(days=1)
        assert len(first) > 0 and len(links()) > 0 and not first & links()
