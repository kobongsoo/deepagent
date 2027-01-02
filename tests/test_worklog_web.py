#----------------------------------------------------------------------
# 웹 화면 [한 일] 시험 (DA-052 T011 · T012 · T014 · T027 · T029 · T031) — 실제 uvicorn 서버 · 가짜 에이전트
#----------------------------------------------------------------------
import asyncio
import os
from datetime import datetime, timedelta

import pytest

from da_app.worklog_setup import WorkLog, work_store
from da_app.web import WebHub, WorkPage, build_web_app
from da_core import AgentResult, ToolCallRecord
from da_worklog import WorkDraft
from test_care_web import Notes, Site, care_config

pytestmark = pytest.mark.asyncio


class FakeAgent:
    def __init__(self):
        self.asked:list = []
        self.wait = None

    async def ask(self, question, session_id="", **options):
        self.asked.append(question)
        if self.wait is not None:
            await self.wait.wait()
        call = ToolCallRecord(name="create_document", args={}, ok=False, approval="rejected_user")
        return AgentResult(run_id="r", session_id="g", status="ok", answer="답", tool_calls=[call] if "만들어줘" in question else [])

    def forget(self, session_id):
        pass


class Recorder(Notes):
    def write(self, **values):
        pass


class FakeAttachments:
    async def receive(self, chunks, name, size_hint):
        data = b"".join([chunk async for chunk in chunks])
        assert len(data) == size_hint
        return {"key": "t_1", "name": name, "chars": len(data)}


class WorkSite(Site):
    def __init__(self, config, **values):
        super().__init__(config, **values)
        self.hub = WebHub(approval_timeout_sec=5, recorder=Recorder(), connection_of=lambda: "")
        self.hub.agent = self.agent = FakeAgent()
        self.hub.worklog = WorkLog(config)
        self.opened:list = []
        self.desk.work = WorkPage(config=config, hub=self.hub, attachments=FakeAttachments(), cards=self.desk.store, opener=self.opened.append)
        import uvicorn
        web_app = build_web_app(hub=self.hub, token="시험토큰".encode().hex(), read_evidence=None, care_desk=self.desk)
        self.server = uvicorn.Server(uvicorn.Config(web_app, host="127.0.0.1", port=0, log_level="warning", lifespan="off", timeout_graceful_shutdown=1))

    async def work(self, method="GET", path="", body=None, **query):
        response = await self.client.request(method, "/api/work" + path, json=body, params=query)
        return response.status_code, response.json()

    async def chat(self, tab, text):
        self.hub.start_ask(tab=tab, question=text)
        await tab.run_task


# week_at = "" => 시험하는 날이 금 · 토 · 일이어도 한 주 모음 카드가 끼어들지 않게
def work_config(tmp_path, **values)->dict:
    return {**care_config(tmp_path), "worklog": {"enabled": True, "file": str(tmp_path / "장부" / "w.sqlite"), "week_at": "", **values}}


async def test_consent_first(tmp_path):
    config = work_config(tmp_path)
    async with WorkSite(config) as site:
        status, data = await site.work()
        assert status == 200 and data["is_on"] is False and len(data["consent"]) == 3
        tab = site.hub.new_tab()
        await site.chat(tab, "출장 계획서 만들어줘")
        assert not os.path.exists(config["worklog"]["file"])                            # 허락하기 전에는 파일도 없음
        assert (await site.work("POST", "/on"))[1]["is_on"] is True
        await site.chat(tab, "출장 계획서 만들어줘")
        status, data = await site.work()
        assert [(work["title"], work["is_open"], work["can_resume"]) for work in data["works"]] == [("출장 계획서 만들어줘", True, True)]
        assert (await site.work("POST", "/off"))[1]["total"] == 1                        # 꺼도 있던 것은 남음


async def test_off_has_no_path(tmp_path):
    config = care_config(tmp_path)
    async with Site(config) as site:
        assert (await site.client.get("/api/work")).status_code == 404
        assert (await site.state())["has_work"] is False


async def test_forget_this_chat(tmp_path):
    async with WorkSite(work_config(tmp_path)) as site:
        await site.work("POST", "/on")
        first, second = site.hub.new_tab(), site.hub.new_tab()
        await site.chat(first, "하나 만들어줘")
        await site.chat(second, "둘 만들어줘")
        response = await site.client.post(f'/api/sessions/{first.tab_id}/forget-this', json={})
        assert response.json() == {"is_forgotten": True}
        await site.chat(first, "셋 만들어줘")
        assert [work["title"] for work in (await site.work())[1]["works"]] == ["둘 만들어줘"]
        await site.chat(second, "이번 대화는 기억하지 마")                                 # 말로 해도 같음
        await site.chat(second, "넷 만들어줘")
        assert (await site.work())[1]["total"] == 0
        # 답을 만드는 사이에 눌러도 남지 않음
        third = site.hub.new_tab()
        site.agent.wait = asyncio.Event()
        site.hub.start_ask(tab=third, question="다섯 만들어줘")
        await asyncio.sleep(0.01)
        await site.client.post(f'/api/sessions/{third.tab_id}/forget-this', json={})
        site.agent.wait.set()
        await third.run_task
        assert (await site.work())[1]["total"] == 0


async def test_stopped_is_not_open(tmp_path):
    async with WorkSite(work_config(tmp_path)) as site:
        await site.work("POST", "/on")
        tab = site.hub.new_tab()
        site.agent.wait = asyncio.Event()
        site.hub.start_ask(tab=tab, question="출장 계획서 만들어줘")
        await asyncio.sleep(0.01)
        site.hub.stop(tab)
        await asyncio.gather(tab.run_task, return_exceptions=True)
        work = (await site.work())[1]["works"][0]
        assert work["state"] == "직접 멈춤" and not work["is_open"]


async def test_find_done_drop_clear(tmp_path):
    config = work_config(tmp_path)
    async with WorkSite(config) as site:
        await site.work("POST", "/on")
        store, now = work_store(config), datetime.now().astimezone()
        ids = [store.add(WorkDraft(kind=kind, state="rejected", request=words), now=now - timedelta(days=days)) for kind, words, days in [("문서", "부산 출장", 0), ("그림", "포스터", 3), ("문서", "대전 출장", 20)]]
        assert (await site.work())[1]["total"] == 2
        assert (await site.work(days=0, kind="문서"))[1]["total"] == 2
        assert (await site.work(days=0, words="대전"))[1]["works"][0]["id"] == ids[2]
        assert (await site.work(days=3000))[0] == 400
        assert (await site.work("POST", f'/{ids[0]}/done'))[0] == 200
        assert (await site.work(days=0, state="open"))[1]["total"] == 1                  # 그림 거절은 안 끝난 일로 안 봄
        assert (await site.work("DELETE", f'/{ids[0]}'))[0] == 200
        assert (await site.work("DELETE", f'/{ids[0]}'))[0] == 404
        assert (await site.work("DELETE"))[1]["total"] == 0


async def test_open_only_listed_files(tmp_path):
    config = work_config(tmp_path)
    path = tmp_path / "계획서.md"
    path.write_text("# 계획서\n[확인 필요]")
    async with WorkSite(config) as site:
        await site.work("POST", "/on")
        work_id = work_store(config).add(WorkDraft(kind="문서", state="done", request="출장 계획서 만들어줘", files=[str(path), "문서중앙화문서.docx"], open_marks=1), now=datetime.now().astimezone())
        row = (await site.work())[1]["works"][0]
        assert [(file["name"], file["is_here"]) for file in row["files"]] == [("계획서.md", True), ("문서중앙화문서.docx", False)]
        assert str(tmp_path) not in str(row)                                            # 위치는 화면에 주지 않음
        assert (await site.work("POST", f'/{work_id}/open', {"index": 0}))[0] == 200 and site.opened == [str(path)]
        for index in [1, 2, -1, "0", True, str(path)]:
            assert (await site.work("POST", f'/{work_id}/open', {"index": index}))[0] in [400, 404]
        status, data = await site.work("POST", f'/{work_id}/resume', {})
        assert data["files"] == [{"key": "t_1", "name": "계획서.md", "chars": path.stat().st_size}] and "[확인 필요]" in data["text"]
        assert site.agent.asked == []                                                   # 저절로 보내지 않음 (FR-016)


async def test_cards_and_three_no(tmp_path):
    config = work_config(tmp_path)
    store = work_store(config)
    now = datetime.now().astimezone()
    async with WorkSite(config) as site:
        await site.work("POST", "/on")
        for words in ["체육대회 안내", "노트북 품의", "사무실 이전 공지"]:
            store.add(WorkDraft(kind="문서", state="rejected", request=words), now=now - timedelta(days=1))
        cards = [card for card in (await site.look())["cards"] if card["work_id"]]
        assert len(cards) == 3 and all(card["actions"] == ["resume"] and not card["can_always"] for card in cards)
        assert (await site.post(f'/cards/{cards[0]["id"]}/not')).status_code == 200
        assert (await site.post(f'/cards/{cards[1]["id"]}/done')).status_code == 200      # 한 번 누르면 다시 셈
        for words in ["초대장 송년회", "편지 거래처", "점검표 안전"]:
            store.add(WorkDraft(kind="문서", state="rejected", request=words), now=now - timedelta(days=2))
        assert (await site.state())["mutes"] == []
        config["worklog"]["max_unfinished"] = 20
        for _ in range(3):
            card = next(card for card in (await site.look())["cards"] if card["work_id"])
            state = (await site.post(f'/cards/{card["id"]}/not')).json()
        assert [mute["label"] for mute in state["mutes"]] == ["저장하지 않은 초안 알림"]
        assert [card["title"] for card in state["cards"]] == ["'저장하지 않은 초안' 알림을 멈췄습니다"]
        assert (await site.work(days=0, state="open"))[1]["total"] >= 1                   # 목록에는 남음


async def test_practice_works(tmp_path):
    config = work_config(tmp_path)
    async with WorkSite(config) as site:
        assert (await site.post("/practice/work")).status_code == 200
        assert (await site.work(days=0))[1]["total"] > 20
        cards = [card for card in (await site.look())["cards"] if card["work_id"]]
        assert len(cards) == 3
        assert (await site.post("/practice/reset")).status_code == 200
        assert (await site.work(days=0))[1]["total"] == 0 and (await site.state())["cards"] == []


#######################################################################################################
# 되풀이하는 일 (US3 T018 · T032)
#######################################################################################################
class FakeScheduler:
    name = "가짜"

    def __init__(self):
        self.installed:list = []
        self.is_broken = False

    def install(self, schedule_id, every, argv, workdir, log_path):
        from da_app.schedule import SchedulerError
        if self.is_broken:
            raise SchedulerError("막힘")
        self.installed.append((schedule_id, every.text(), argv))


QUESTION = {"kind": "찾기", "state": "done", "request": "이번 주 연차 쓰는 사람 누구야", "tools": ["search_docs"]}
REPORT = {"kind": "문서", "state": "done", "request": "주간보고 만들어줘", "recipe": "문서초안작성", "tools": ["search_docs", "create_document"]}


# 어제까지 주마다 네 번
def add_weekly(store, **values):
    now = datetime.now().astimezone()
    for week in range(4):
        store.add(WorkDraft(**values), now=(now - timedelta(days=1 + 7 * week)).replace(hour=9, minute=20))


async def repeat_site(tmp_path, **values):
    config = work_config(tmp_path)
    config["schedule"] = {"file": str(tmp_path / "schedules.json"), "output_dir": str(tmp_path / "결과")}
    site = WorkSite(config)
    site.desk.work.repeats.scheduler = FakeScheduler()
    site.desk.work.store.turn_on(datetime.now().astimezone())
    add_weekly(site.desk.work.store, **values)
    return site, config


async def test_repeat_question_to_schedule(tmp_path, monkeypatch):
    from da_app import research_cli
    from da_app.schedule import ScheduleStore
    from da_app.web import repeats
    for module in [research_cli, repeats]:                                  # 연습 폴더에서는 운영체제에 등록하지 않으므로
        monkeypatch.setattr(module, "is_practice", lambda config: False)
    site, config = await repeat_site(tmp_path, **QUESTION)
    scheduler = site.desk.work.repeats.scheduler
    async with site:
        card = next(card for card in (await site.look())["cards"] if card["repeat_id"])
        assert card["actions"] == ["schedule", "remind"] and not card["is_remind"]
        path = f'/repeats/{card["repeat_id"]}'
        status, plan = await site.work("POST", path + "/plan", {"clock": ""})
        assert status == 200 and plan["every"].startswith("매주") and plan["every"].endswith("09:20") and plan["question"] == QUESTION["request"] and plan["folder"].endswith("결과")
        assert (await site.work("POST", path + "/plan", {"clock": "25:00"}))[0] == 400
        shown = {name: plan[name] for name in ["question", "every", "folder"]}
        assert (await site.work("POST", path + "/schedule", {"clock": "08:00", **shown}))[0] == 400          # 보인 것과 다른 시각
        scheduler.is_broken = True
        assert (await site.work("POST", path + "/schedule", {"clock": "09:20", **shown}))[0] == 400
        assert ScheduleStore(config["schedule"]["file"]).items() == []                                      # 등록하지 못하면 남기지 않음
        scheduler.is_broken = False
        assert (await site.work("POST", path + "/schedule", {"clock": "09:20", **shown}))[0] == 200
        assert len(scheduler.installed) == 1 and QUESTION["request"] not in str(scheduler.installed)          # 질문 글은 스케줄러에 안 넣음
        assert ScheduleStore(config["schedule"]["file"]).items()[0]["question"] == QUESTION["request"]
        assert (await site.state())["cards"] == [] and (await site.work())[1]["repeats"][0]["answer"] == "schedule"


async def test_repeat_document_remind_and_recipe(tmp_path):
    site, _ = await repeat_site(tmp_path, **REPORT)
    async with site:
        card = next(card for card in (await site.look())["cards"] if card["repeat_id"])
        path = f'/repeats/{card["repeat_id"]}'
        status, data = await site.work("POST", path + "/plan", {"clock": ""})
        assert status == 400 and "알려만 주기" in data["error"]                                               # 저장이 필요하면 예약 못 함
        status, data = await site.work("POST", path + "/recipe", {})
        assert status == 200 and "사내 문서 찾기 → 문서 저장" in data["text"] and "주간보고" in data["text"]
        assert (await site.work("POST", path + "/start", {}))[1]["text"] == REPORT["request"]
        assert (await site.work("POST", path + "/answer", {"answer": "schedule"}))[0] == 400                  # 확인 없이 예약함으로 못 바꿈
        status, data = await site.work("POST", path + "/answer", {"answer": "remind"})
        assert status == 200 and data["repeats"][0]["answer_text"] == "알려만 주기"
        assert (await site.state())["cards"] == []
        assert (await site.work("POST", "/repeats/99/answer", {"answer": "no"}))[0] == 404
        await site.work("DELETE")
        assert (await site.work(days=0))[1]["repeats"] == []


async def test_repeat_kind_can_be_muted(tmp_path):
    site, _ = await repeat_site(tmp_path, **REPORT)
    async with site:
        card = next(card for card in (await site.look())["cards"] if card["repeat_id"])
        state = (await site.post(f'/cards/{card["id"]}/mute', {"kind": "kind"})).json()
        assert [mute["label"] for mute in state["mutes"]] == ["되풀이하는 일 권하기 알림"] and state["cards"] == []
