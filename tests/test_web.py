#----------------------------------------------------------------------
# 웹 화면 시험 (DA-010) — 가짜 모델 · 가짜 도구로, 모델 서버 · DB 없이
# - 탭 대화 · 진행 알림 · 승인 대기는 WebHub 를 바로 시험 (FR-003 · 004 · 009)
# - 토큰 · Host 검사 · SSE 는 실제 uvicorn 서버를 띄워 HTTP 로 시험 (FR-001 · 002, SC-003)
# - 화면 파일은 HTML 로 해석하는 코드 · 외부 주소가 없는지 글로 검사 (FR-007 · 008)
#----------------------------------------------------------------------
import asyncio
import json
import glob
import hashlib
import os
import re
import socket

import httpx
import pytest
import uvicorn
from langchain_core.messages import AIMessage

from da_agent import DocAgent
from da_app.registry import load_blocks
from da_app.web import (STATIC_DIR, SavedFileError, SavedFiles, WebHub, build_web_app, find_free_port, is_allowed_host, make_evidence_reader,
                        make_routed_notify, progress_kind, section_snippet, web_settings)
from da_app.web.recipes import WebRecipes                # [bong][2026-12-24] DA-013 2단계
from da_app.web.session import CURRENT_TAB
from da_agent.attachment import make_attachment        # [bong][2027-01-01] FR-039
from da_core import AgentResult, ConfigError, Evidence, FileText, PortError, SearchHit, canonical_path, file_stamp
from da_index import Indexer
from da_retrieve import Retriever
from fakes import FakeEmbedder, FakeParser, FakeReranker, FakeStore, WriteToolBlock, call, scripted
from test_recipes import write_recipe

TOOLS_CONFIG = {"enabled": ["rag", "write"], "rag": {"block": "da_tool_rag:RagToolBlock"},
                "write": {"block": "fakes:WriteToolBlock"}}
SETTINGS = {"max_model_calls": 6, "max_tool_calls": 3, "time_budget_sec": 20, "subagents": []}
TOKEN = "test-token-0123456789"


#----------------------------------------------------------------------
# 시험 준비
#----------------------------------------------------------------------
class Recorder:                                         # 실행 기록 대신 (적힌 것만 모음)
    def __init__(self):
        self.rows:list = []

    def write(self, question, result, schedule_id="", recipe=None):
        self.rows.append((question, result))
        self.recipe = recipe                                # [bong][2026-12-24] 레시피로 돌린 질문 (DA-013)


class Setup:
    def __init__(self, tmp_path):
        self.root = canonical_path(str(tmp_path))
        (tmp_path / "규정").mkdir()
        (tmp_path / "규정" / "출장비.md").write_text("# 출장비\n\n## 3. 숙박비\n\n숙박비 한도는 1박 7만원", encoding="utf-8")
        self.store = FakeStore()
        self.embedder = FakeEmbedder()
        self.indexer = Indexer(parser=FakeParser(), embedder=self.embedder, store=self.store, extensions=[".md"])
        self.retriever = Retriever(store=self.store, embedder=self.embedder, reranker=FakeReranker())
        self.recorder = Recorder()
        self.connection = ""                             # 가짜 문서중앙화 연결 값
        self.terminal:list = []                          # 탭 밖 알림
        self.notify = make_routed_notify(fallback=self.terminal.append)

    def hub(self, *script, timeout_sec:float=30):
        hub = WebHub(approval_timeout_sec=timeout_sec, recorder=self.recorder, connection_of=lambda: self.connection)
        blocks = load_blocks(tools_config=TOOLS_CONFIG, ports={"doc_search": self.retriever}, groups=["all"],
                             index_groups=["all"], notify=self.notify)
        self.model = scripted(*script)
        hub.agent = DocAgent(model=self.model, blocks=blocks, settings=SETTINGS, notify=self.notify, approver=hub.approve)
        return hub


@pytest.fixture
def setup(tmp_path):
    WriteToolBlock.written.clear()
    return Setup(tmp_path)


# 탭의 이벤트를 원하는 종류가 나올 때까지 모음 -out: events:list
async def collect(tab, until:str, timeout:float=10)->list:
    events:list = []
    while True:
        event = await asyncio.wait_for(tab.events.get(), timeout=timeout)
        events.append(event)
        if event["kind"] == until:
            return events


def kinds(events:list)->list:
    return [event["kind"] for event in events]


#----------------------------------------------------------------------
# 1. 묻고 답 받기 (US1 · FR-003)
#----------------------------------------------------------------------
async def test_ask_sends_progress_then_answer_and_keeps_conversation(setup):
    await setup.indexer.index(f'{setup.root}/규정', ["all"])
    doc_id = list(setup.store.documents)[0]
    hub = setup.hub(call("search_docs", query="숙박비 한도"), AIMessage(content=f'1박 7만원입니다 [{doc_id}]'))
    tab = hub.new_tab()

    run_id, error = hub.start_ask(tab=tab, question="숙박비 한도는?")
    assert run_id.startswith("r_") and error == ""
    events = await collect(tab, until="answer")
    assert kinds(events)[0] == "start"
    assert "tool_start" in kinds(events) and "tool_end" in kinds(events)
    assert kinds(events).index("tool_start") < kinds(events).index("tool_end") < kinds(events).index("answer")
    answer = events[-1]["data"]
    assert answer["answer"] == f'1박 7만원입니다 [{doc_id}]' and answer["citation_ok"] is True
    assert answer["content_mismatches"] == []
    assert answer["evidence"][0]["doc_id"] == doc_id and answer["run"] == run_id
    assert setup.terminal == []                          # 알림은 모두 탭으로 (터미널로 새지 않음)
    first_session = tab.agent_session_id

    # 같은 탭의 두 번째 질문 => 같은 대화 (앞 대화가 모델에 이어짐)
    setup.model.script.append(AIMessage(content="네, 앞에서 말한 그대로입니다"))
    hub.start_ask(tab=tab, question="다시 말해 줘")
    await collect(tab, until="answer")
    assert tab.agent_session_id == first_session
    assert len(setup.model.seen[-1]["messages"]) > 3
    # CLI 와 같은 실행 기록 (FR-005)
    assert [question for question, _ in setup.recorder.rows] == ["숙박비 한도는?", "다시 말해 줘"]


async def test_two_tabs_have_separate_conversations(setup):
    hub = setup.hub(AIMessage(content="첫 탭 답"), AIMessage(content="둘째 탭 답"))
    first, second = hub.new_tab(), hub.new_tab()
    hub.start_ask(tab=first, question="하나")
    await collect(first, until="answer")
    hub.start_ask(tab=second, question="둘")
    events = await collect(second, until="answer")
    assert events[-1]["data"]["answer"] == "둘째 탭 답"
    assert first.agent_session_id != second.agent_session_id
    assert first.events.empty()                          # 둘째 탭 이벤트가 첫 탭으로 가지 않음


async def test_bad_questions_are_refused(setup):
    hub = setup.hub()
    tab = hub.new_tab()
    assert hub.start_ask(tab=tab, question="   ")[1] == "질문이 비어 있습니다"
    assert "명령은 터미널" in hub.start_ask(tab=tab, question="/connect mpower")[1]
    assert "너무 깁니다" in hub.start_ask(tab=tab, question="가" * 4001)[1]


#----------------------------------------------------------------------
# 가짜 에이전트 (연결 실패 · 오래 걸림)
#----------------------------------------------------------------------
class SlowAgent:
    def __init__(self):
        self.forgotten:list = []
        self.started = asyncio.Event()

    async def ask(self, question, session_id=""):
        self.started.set()
        await asyncio.sleep(60)

    def forget(self, session_id):
        self.forgotten.append(session_id)


class DownAgent(SlowAgent):
    async def ask(self, question, session_id=""):
        return AgentResult(session_id="s1", run_id="x", status="error", is_connection_error=True,
                           error="생성 모델 서버에 연결할 수 없음:http://localhost:9/v1")


async def test_model_server_down_shows_failed_event(setup):
    hub = WebHub(approval_timeout_sec=30, recorder=setup.recorder, connection_of=lambda: "")
    hub.agent = DownAgent()
    tab = hub.new_tab()
    hub.start_ask(tab=tab, question="숙박비?")
    events = await collect(tab, until="failed")
    assert events[-1]["data"]["is_connection_error"] is True
    assert "연결할 수 없음" in events[-1]["data"]["error"]


async def test_stop_cancels_only_this_question(setup):
    hub = WebHub(approval_timeout_sec=30, recorder=setup.recorder, connection_of=lambda: "")
    hub.agent = SlowAgent()
    tab = hub.new_tab()
    hub.start_ask(tab=tab, question="오래 걸리는 질문")
    await asyncio.wait_for(hub.agent.started.wait(), timeout=5)
    # 답하는 중에는 다음 질문을 받지 않음
    assert "답하는 중" in hub.start_ask(tab=tab, question="또")[1]
    assert hub.stop(tab) is True
    events = await collect(tab, until="stopped")
    assert events[-1]["data"]["text"] == "이 질문을 멈췄습니다"
    await asyncio.sleep(0)
    assert not tab.is_busy() and hub.stop(tab) is False
    # 멈춘 뒤 다음 질문은 받음 (FR-009)
    hub.agent = DownAgent()
    assert hub.start_ask(tab=tab, question="다음")[1] == ""
    await collect(tab, until="failed")
    assert setup.recorder.rows[-1][0] == "다음" and len(setup.recorder.rows) == 1     # 멈춘 질문은 기록 없음 (CLI 와 같음)


# [bong][2026-12-27] 같은 동영상을 두 번 보고 다시 찾아도 본 시간이 모두 남음 (DA-030 FR-015)
class LookedAgent(DownAgent):
    async def ask(self, question, session_id=""):
        doc_id = "d_0123456789abcdef"
        evidence = [Evidence(doc_id=doc_id, looked_ms=[4800, 1600]), Evidence(doc_id=doc_id, looked_ms=[1600, 9000]), Evidence(doc_id=doc_id, title="동물원")]
        return AgentResult(session_id="s1", run_id="x", answer=f'코끼리 [{doc_id}]', evidence=evidence)


async def test_looked_times_are_joined(setup):
    hub = WebHub(approval_timeout_sec=30, recorder=setup.recorder, connection_of=lambda: "")
    hub.agent = LookedAgent()
    tab = hub.new_tab()
    hub.start_ask(tab=tab, question="어떤 동물이 나와?")
    await collect(tab, until="answer")
    assert tab.evidence["d_0123456789abcdef"]["looked_ms"] == [1600, 4800, 9000]


# [bong][2026-12-29] 찾은 시간과 이름만 적힌 파일이 답 아래 미리보기로 감 (DA-024 FR-027)
class FoundAgent(DownAgent):
    async def ask(self, question, session_id=""):
        doc_id = "d_0123456789abcdef"
        evidence = [Evidence(doc_id=doc_id, title="동물원", found_ms=16000), Evidence(doc_id=doc_id, title="동물원")]
        return AgentResult(session_id="s1", run_id="x", answer=f'동물원 [{doc_id}] 과 현장배치도', evidence=evidence)


async def test_found_time_and_named_files(setup):
    async def named(text):
        assert "현장배치도" in text
        return [{"doc_id": "d_1111111111111111", "title": "현장배치도"}, {"doc_id": "d_0123456789abcdef", "title": "동물원"}]

    async def broken(_text):
        raise RuntimeError("색인 닫힘")
    for find_named, expected in [(named, ["d_0123456789abcdef", "d_1111111111111111"]), (broken, ["d_0123456789abcdef"]), (None, ["d_0123456789abcdef"])]:
        hub = WebHub(approval_timeout_sec=30, recorder=setup.recorder, connection_of=lambda: "")
        hub.agent = FoundAgent()
        hub.find_named = find_named
        tab = hub.new_tab()
        hub.start_ask(tab=tab, question="영상 보여줘")
        data = (await collect(tab, until="answer"))[-1]["data"]
        assert data["picture_docs"] == expected
        assert data["picture_times"] == {doc_id: 16000 if doc_id.startswith("d_0") else None for doc_id in expected}      # 시간 없는 근거가 뒤에 와도 남음
        assert tab.evidence["d_0123456789abcdef"]["title"] == "동물원"
        if find_named is named:
            assert tab.evidence["d_1111111111111111"]["title"] == "현장배치도"                                          # 그림 아래 이름을 누르면 열림


async def test_mpower_connection_change_starts_new_conversation(setup):
    hub = WebHub(approval_timeout_sec=30, recorder=setup.recorder, connection_of=lambda: setup.connection)
    hub.agent = DownAgent()
    tab = hub.new_tab()
    tab.agent_session_id = "old"
    tab.read_connection = "연결 1"                       # 앞에서 문서중앙화 글을 읽음
    tab.evidence["m_0123456789abcdef"] = {"doc_id": "m_0123456789abcdef"}
    setup.connection = "연결 2"                          # 연결이 바뀜
    hub.start_ask(tab=tab, question="계속")
    events = await collect(tab, until="failed")
    assert hub.agent.forgotten == ["old"]
    assert "대화를 새로 시작" in events[0]["data"]["text"]
    assert tab.evidence == {}


#----------------------------------------------------------------------
# 2. 버튼 승인 (US2 · FR-004)
#----------------------------------------------------------------------
@pytest.mark.parametrize("decision, written, approval", [("approve", ["a"], "approved"), ("reject", [], "rejected_user")])
async def test_approval_button_decides(setup, decision, written, approval):
    hub = setup.hub(call("save_note", text="a"), AIMessage(content="끝"))
    tab = hub.new_tab()
    hub.start_ask(tab=tab, question="메모해")
    events = await collect(tab, until="approval")
    card = events[-1]["data"]
    assert (card["tool"], card["args"], card["reason"]) == ("save_note", {"text": "a"}, "데이터를 바꾸는 작업입니다")
    assert WriteToolBlock.written == []                  # 누르기 전에는 돌지 않음

    assert hub.decide(approval_id=card["id"], decision=decision) == "ok"
    events = await collect(tab, until="answer")
    assert events[0]["kind"] == "approval_closed" and events[0]["data"]["decision"] == decision
    assert WriteToolBlock.written == written
    result = setup.recorder.rows[-1][1]
    assert [(item.name, item.approval) for item in result.tool_calls] == [("save_note", approval)]
    # 끝난 요청은 다시 못 누름
    assert hub.decide(approval_id=card["id"], decision="approve") == "gone"


async def test_approval_timeout_rejects(setup):
    hub = setup.hub(call("save_note", text="a"), AIMessage(content="끝"), timeout_sec=0.3)
    tab = hub.new_tab()
    hub.start_ask(tab=tab, question="메모해")
    events = await collect(tab, until="answer")
    closed = [event for event in events if event["kind"] == "approval_closed"]
    assert closed[0]["data"]["decision"] == "timeout"
    assert WriteToolBlock.written == []


async def test_disconnect_rejects_waiting_approval(setup):
    hub = setup.hub(call("save_note", text="a"), AIMessage(content="끝"))
    tab = hub.new_tab()
    hub.start_ask(tab=tab, question="메모해")
    await collect(tab, until="approval")
    hub.on_disconnect(tab)                               # 탭을 닫음
    events = await collect(tab, until="answer")
    assert events[0]["data"]["text"] == "화면 연결이 끊겨 거절했습니다"
    assert WriteToolBlock.written == []


async def test_stop_while_waiting_approval_closes_card(setup):
    hub = setup.hub(call("save_note", text="a"), AIMessage(content="끝"))
    tab = hub.new_tab()
    hub.start_ask(tab=tab, question="메모해")
    card = (await collect(tab, until="approval"))[-1]["data"]
    hub.stop(tab)
    events = await collect(tab, until="stopped")
    assert events[0]["kind"] == "approval_closed" and "멈춰" in events[0]["data"]["text"]
    assert hub.decide(approval_id=card["id"], decision="approve") == "gone"
    assert WriteToolBlock.written == []


async def test_decide_checks(setup):
    hub = setup.hub()
    assert hub.decide(approval_id="a_없음", decision="approve") == "gone"
    assert hub.decide(approval_id="a_없음", decision="yes") == "bad"


async def test_approve_outside_a_tab_is_rejected(setup):
    hub = setup.hub()
    assert await hub.approve("save_note", {"text": "a"}, "이유") is False     # 어느 화면에 물을지 모름


#----------------------------------------------------------------------
# 3. 근거 보기 (US3 · FR-006)
#----------------------------------------------------------------------
async def test_evidence_kinds(setup):
    await setup.indexer.index(f'{setup.root}/규정', ["all"])
    doc_id = list(setup.store.documents)[0]
    read_evidence = make_evidence_reader(doc_search=setup.retriever, groups=["all"])

    shown = await read_evidence(Evidence(doc_id=doc_id, title="출장비", section_path="출장비 > 3. 숙박비").model_dump())
    assert shown["kind"] == "d" and "1박 7만원" in shown["text"]

    shown = await read_evidence({"doc_id": "f_0123456789abcdef", "title": "메모", "section_path": "파일에서 바로 읽음: /x/메모.md"})
    assert (shown["kind"], shown["text"]) == ("f", "") and shown["section_path"].endswith("메모.md")

    shown = await read_evidence({"doc_id": "m_0123456789abcdef", "title": "기획안", "section_path": "내 문서함"})
    assert (shown["kind"], shown["text"]) == ("m", "") and "원문을 보여 주지 않습니다" in shown["note"]

    # [bong][2026-12-29] 동영상에서 찾은 시간 · 없으면 모델이 본 첫 장면 (DA-024 FR-027)
    for more, expected in [({"found_ms": 0}, 0), ({"found_ms": 5000, "looked_ms": [1600]}, 5000), ({"looked_ms": [1600, 4800]}, 1600), ({}, None)]:
        assert (await read_evidence({"doc_id": doc_id, "title": "출장비", **more})).get("found_ms") == expected

    # 권한이 없는 문서 => 글 없음
    other_groups = make_evidence_reader(doc_search=setup.retriever, groups=["인사팀"])
    shown = await other_groups(Evidence(doc_id=doc_id, title="출장비").model_dump())
    assert shown["text"] == "" and "열 수 없습니다" in shown["note"]


# [bong][2027-01-01] 같은 문서의 여러 조각 중 답이 본 것을, 누른 답마다 (FR-024)
async def test_evidence_shows_pieces_the_answer_used(setup):
    await setup.indexer.index(f'{setup.root}/규정', ["all"])
    doc_id = list(setup.store.documents)[0]
    read_evidence = make_evidence_reader(doc_search=setup.retriever, groups=["all"])
    known = {"doc_id": doc_id, "title": "규정", "section_path": "부 칙"}
    piece = {"doc_id": doc_id, "section_path": "2. 지원기준", "page": None, "text": "| 조부모 사망 | 3 |"}
    shown = await read_evidence({**known, "pieces": [piece]})
    assert shown["pieces"] == [{"section_path": "2. 지원기준", "page": None, "text": "| 조부모 사망 | 3 |"}] and shown["section_path"] == ""
    # 권한이 없어졌으면 들고 있던 조각도 안 보임
    other_groups = make_evidence_reader(doc_search=setup.retriever, groups=["인사팀"])
    shown = await other_groups({**known, "pieces": [piece]})
    assert "pieces" not in shown and shown["text"] == ""

    hub = setup.hub()
    answers = [AgentResult(session_id="s1", run_id="x", answer=f'답 [{doc_id}]', evidence=[Evidence(doc_id=doc_id)], cited_pieces=[{**piece, "text": text}])
               for text in ("첫 조각", "둘째 조각")]

    async def ask(**options):
        return answers.pop(0)
    hub.agent.ask = ask
    async with RunningServer(hub, read_evidence=read_evidence) as running, httpx.AsyncClient(base_url=running.base, headers={"X-DA-Token": TOKEN}) as client:
        tab = hub.new_tab()
        runs = []
        for _ in range(2):
            runs.append(hub.start_ask(tab=tab, question="질문")[0])
            data = (await collect(tab, until="answer"))[-1]["data"]
            assert "cited_pieces" not in data
        for run, text in zip(runs, ("첫 조각", "둘째 조각")):
            shown = (await client.get(f'/api/sessions/{tab.tab_id}/evidence/{doc_id}?run={run}')).json()
            assert [one["text"] for one in shown["pieces"]] == [text]
        assert "pieces" not in (await client.get(f'/api/sessions/{tab.tab_id}/evidence/{doc_id}?run=없음')).json()


def test_section_snippet_finds_section():
    text = "머리말\n" + "가" * 300 + "\n## 3. 숙박비\n숙박비는 7만원\n" + "나" * 3000
    snippet = section_snippet(text=text, section_path="출장비 > 3. 숙박비")
    assert snippet.startswith("…") and "숙박비는 7만원" in snippet and snippet.endswith("…")
    assert section_snippet(text="짧은 글", section_path="없는 절") == "짧은 글"


#----------------------------------------------------------------------
# 알림 나누기
#----------------------------------------------------------------------
def test_progress_kind():
    assert progress_kind("[도구] search_docs(query=숙박비)") == "tool_start"
    assert progress_kind("       → search_docs 완료 · 0.8초") == "tool_end"
    assert progress_kind("       → save_note 실패 · 0.0초") == "tool_end"
    assert progress_kind("폴더 목록과 권한을 확인하는 중…") == "progress"


async def test_routed_notify_goes_to_current_tab_only():
    outside:list = []
    notify = make_routed_notify(fallback=outside.append)
    hub = WebHub(approval_timeout_sec=30, recorder=Recorder(), connection_of=lambda: "")
    tab = hub.new_tab()
    notify("서버 시작")                                  # 탭 밖
    token = CURRENT_TAB.set(tab)
    notify("[도구] search_docs(query=x)")
    CURRENT_TAB.reset(token)
    assert outside == ["서버 시작"]
    assert (await tab.events.get())["kind"] == "tool_start"


#----------------------------------------------------------------------
# 설정
#----------------------------------------------------------------------
def test_web_settings():
    assert web_settings({}) == {"host": "127.0.0.1", "port": 8770, "approval_timeout_sec": 300.0, "open_browser": True}
    for bad in [{"host": "0.0.0.0"}, {"host": "192.0.2.1"}, {"port": 80}, {"port": "8770"}, {"approval_timeout_sec": 1},
                {"open_browser": "yes"}]:
        with pytest.raises(ConfigError):
            web_settings({"web": bad})


def test_find_free_port_skips_used_port():
    used = socket.socket()
    used.bind(("127.0.0.1", 0))
    used.listen()
    port = used.getsockname()[1]
    try:
        assert find_free_port(host="127.0.0.1", start=port) != port
    finally:
        used.close()


def test_allowed_host():
    assert is_allowed_host("127.0.0.1:8770") and is_allowed_host("localhost:8770") and is_allowed_host("LOCALHOST")
    assert not is_allowed_host("evil.example:8770") and not is_allowed_host("127.0.0.1.evil.example")
    assert not is_allowed_host("") and not is_allowed_host("192.168.0.2:8770")


#----------------------------------------------------------------------
# HTTP — 실제 uvicorn 서버를 띄움
#----------------------------------------------------------------------
class RunningServer:
    def __init__(self, hub, read_evidence=None):
        async def no_evidence(evidence):
            return {"doc_id": evidence["doc_id"], "kind": "x", "text": ""}
        web_app = build_web_app(hub=hub, token=TOKEN, read_evidence=read_evidence or no_evidence)
        self.server = uvicorn.Server(uvicorn.Config(web_app, host="127.0.0.1", port=0, log_level="warning",
                                                    lifespan="off", timeout_graceful_shutdown=1))
        self.task = None
        self.base = ""

    async def __aenter__(self):
        self.task = asyncio.create_task(self.server.serve())
        while not self.server.started:
            await asyncio.sleep(0.02)
        port = self.server.servers[0].sockets[0].getsockname()[1]
        self.base = f'http://127.0.0.1:{port}'
        return self

    async def __aexit__(self, *exc):
        self.server.should_exit = True
        await self.task


async def test_http_guard_token_and_host(setup):
    hub = setup.hub()
    async with RunningServer(hub) as running, httpx.AsyncClient(base_url=running.base) as client:
        good = {"X-DA-Token": TOKEN}
        # 토큰 없음 · 틀림 · 다른 Host => 403 (SC-003)
        assert (await client.post("/api/sessions")).status_code == 403
        assert (await client.post("/api/sessions", headers={"X-DA-Token": "wrong"})).status_code == 403
        assert (await client.post("/api/sessions", headers={**good, "Host": "evil.example"})).status_code == 403
        assert (await client.get("/")).status_code == 403
        # 맞으면 됨 (화면은 ?t= 로)
        response = await client.post("/api/sessions", headers=good)
        assert response.status_code == 200 and response.json()["session"].startswith("s_")
        page = await client.get(f'/?t={TOKEN}')
        assert page.status_code == 200 and "<title>deepagent</title>" in page.text
        # 보안 머리 (외부 주소 금지 · 토큰이 Referer 로 새지 않게)
        assert "default-src 'self'" in page.headers["content-security-policy"]
        assert page.headers["referrer-policy"] == "no-referrer"
        # 화면 파일은 토큰 없이, 그래도 Host 는 검사
        assert (await client.get("/static/app.js")).status_code == 200
        assert (await client.get("/static/app.js", headers={"Host": "evil.example"})).status_code == 403


async def test_http_ask_and_events_end_to_end(setup):
    hub = setup.hub(call("save_note", text="<script>alert(1)</script>\n둘째 줄"), AIMessage(content="<b>끝</b>"))
    async with RunningServer(hub) as running, httpx.AsyncClient(base_url=running.base, headers={"X-DA-Token": TOKEN},
                                                                timeout=10) as client:
        session = (await client.post("/api/sessions")).json()["session"]
        assert (await client.post(f'/api/sessions/{session}/ask', json={"question": "메모해"})).status_code == 202
        assert (await client.post(f'/api/sessions/{session}/ask', json={"question": "또"})).status_code == 409
        assert (await client.post(f'/api/sessions/s_없음/ask', json={"question": "x"})).status_code == 404
        assert (await client.post(f'/api/sessions/{session}/ask', content=b"not json")).status_code == 400

        seen:list = []
        async with client.stream("GET", f'/api/sessions/{session}/events') as stream:
            assert stream.headers["content-type"].startswith("text/event-stream")
            kind = ""
            async for line in stream.aiter_lines():
                if line.startswith("event: "):
                    kind = line[len("event: "):]
                if line.startswith("data: "):
                    data = json.loads(line[len("data: "):])
                    seen.append((kind, data))
                    if kind == "approval":
                        # 인자는 글자 그대로 (서버가 바꾸지 않음, 화면이 textContent 로 넣음)
                        assert data["args"]["text"] == "<script>alert(1)</script>\n둘째 줄"
                        bad = await client.post(f'/api/approvals/{data["id"]}', json={"decision": "maybe"})
                        assert bad.status_code == 400
                        decided = await client.post(f'/api/approvals/{data["id"]}', json={"decision": "approve"})
                        assert decided.status_code == 204
                        again = await client.post(f'/api/approvals/{data["id"]}', json={"decision": "approve"})
                        assert again.status_code == 410
                    if kind == "answer":
                        break
        assert [kind for kind, _ in seen][-1] == "answer" and seen[-1][1]["answer"] == "<b>끝</b>"
        assert WriteToolBlock.written == ["<script>alert(1)</script>\n둘째 줄"]
        assert (await client.post(f'/api/sessions/{session}/stop')).status_code == 204


async def test_http_events_disconnect_rejects_approval(setup):
    hub = setup.hub(call("save_note", text="a"), AIMessage(content="끝"))
    async with RunningServer(hub) as running, httpx.AsyncClient(base_url=running.base, headers={"X-DA-Token": TOKEN},
                                                                timeout=10) as client:
        session = (await client.post("/api/sessions")).json()["session"]
        await client.post(f'/api/sessions/{session}/ask', json={"question": "메모해"})
        async with client.stream("GET", f'/api/sessions/{session}/events') as stream:
            async for line in stream.aiter_lines():
                if line == "event: approval":
                    break                                # 승인 카드를 받자마자 탭을 닫음
        tab = hub.tabs[session]
        for _ in range(100):                             # 서버가 끊김을 알아채기까지
            if not tab.is_busy():
                break
            await asyncio.sleep(0.05)
        assert not tab.is_busy() and WriteToolBlock.written == []
        rejected = setup.recorder.rows[-1][1].tool_calls[0].approval
        assert rejected == "rejected_user"


# [bong][2027-01-01] 승인을 기다리는 동안, 저장할 글의 근거 번호를 누르면 그 문장과 가까운 조각 (FR-039)
async def test_draft_evidence_while_waiting_for_approval(setup):
    await setup.indexer.index(f'{setup.root}/규정', ["all"])
    doc_id = list(setup.store.documents)[0]
    filler = "AI 기반 교육서비스는 교육 기술을 활용한다.\n" * 30
    attachment = make_attachment(name="품목.pdf", text=f'개요 {filler}\n국가별 기술 수준은 한국 87.7%, 유럽연합 78.9% 이다.\n{filler}세계 시장은 2021년 1,073억 달러이다.\n{filler}')
    file_id = attachment.file_id
    made_up = "f_ffffffffffffffff"
    content = f'# 보고\n시장은 1,073억 달러 [{file_id}]. 한국은 87.7% 수준 [{file_id}]. 한도는 7만원 [{doc_id}]. 지어냄 [{made_up}]'
    hub = setup.hub(call("search_docs", query="숙박비 한도"), call("save_note", text=content), AIMessage(content=f'저장함 [{file_id}]'))
    read_evidence = make_evidence_reader(doc_search=setup.retriever, groups=["all"])
    async with RunningServer(hub, read_evidence=read_evidence) as running, httpx.AsyncClient(base_url=running.base, headers={"X-DA-Token": TOKEN}) as client:
        tab, other = hub.new_tab(), hub.new_tab()
        run, _ = hub.start_ask(tab=tab, question="보고서 만들어 줘", files=[attachment])
        approval = (await collect(tab, until="approval"))[-1]["data"]["id"]

        async def look(doc_id, near, tab_id=tab.tab_id):
            return await client.post(f'/api/sessions/{tab_id}/drafts/{approval}/evidence', json={"doc_id": doc_id, "near": near})
        # 1) 같은 번호라도 문장마다 다른 조각
        for near, wanted, other_text in [("세계 시장은 1,073억 달러", "1,073억", "87.7%"), ("한국은 87.7% 수준", "87.7%", "1,073억")]:
            shown = (await look(file_id, near)).json()
            assert wanted in shown["pieces"][0]["text"] and other_text not in shown["pieces"][0]["text"]
            assert shown["note"] == "이 대화에 붙인 파일입니다."
        # 2) 원문에 없는 말 => 가까운 조각은 보이되 알림
        assert "꼭 맞는 조각을 찾지 못해" in (await look(file_id, "인간과 협업하여 교육 부담을 줄이고 우주로 진출한다")).json()["note"]
        assert "앞부분만" in (await look(file_id, "!!")).json()["note"]
        # 3) 색인한 문서, 지어낸 번호, 다른 탭, 틀린 요청
        assert "7만원" in (await look(doc_id, "한도는 7만원")).json()["pieces"][0]["text"]
        assert (await look(made_up, "지어냄")).status_code == 404
        assert (await look(file_id, "시장", tab_id=other.tab_id)).status_code == 404
        assert (await look(file_id, 3)).status_code == 400
        # 4) 끝난 뒤에도 열리고, 답의 번호도 앞부분이 아니라 본 조각
        assert hub.decide(approval_id=approval, decision="reject") == "ok"
        await collect(tab, until="answer")
        assert (await look(file_id, "한국은 87.7% 수준")).status_code == 200
        tab.pieces[(run, file_id)] = [{"doc_id": file_id, "section_path": "", "page": None, "text": "본 조각"}]
        shown = (await client.get(f'/api/sessions/{tab.tab_id}/evidence/{file_id}?run={run}')).json()
        assert [piece["text"] for piece in shown["pieces"]] == ["본 조각"]


# 볼 수 없게 된 색인 문서 · 문서중앙화 문서는 저장할 글에서 눌러도 글이 안 보임 (FR-006)
async def test_draft_evidence_keeps_permissions(setup):
    await setup.indexer.index(f'{setup.root}/규정', ["all"])
    doc_id = list(setup.store.documents)[0]
    hub = setup.hub()
    async with RunningServer(hub, read_evidence=make_evidence_reader(doc_search=setup.retriever, groups=["인사팀"])) as running, \
            httpx.AsyncClient(base_url=running.base, headers={"X-DA-Token": TOKEN}) as client:
        tab = hub.new_tab()
        for one in [doc_id, "m_0123456789abcdef"]:
            tab.drafts["a_1"] = {"known": {one: {"doc_id": one, "title": "출장비"}}, "hits": [SearchHit(chunk_id="1", doc_id=one, title="출장비", text="한도는 7만원")]}
            shown = (await client.post(f'/api/sessions/{tab.tab_id}/drafts/a_1/evidence', json={"doc_id": one, "near": "한도는 7만원"})).json()
            assert "pieces" not in shown and shown["text"] == "" and "7만원" not in str(shown)


async def test_http_evidence_only_from_this_tab(setup):
    hub = setup.hub()
    async def read_evidence(evidence):
        return {"doc_id": evidence["doc_id"], "kind": "d", "title": evidence["title"], "text": "원문"}
    async with RunningServer(hub, read_evidence=read_evidence) as running, \
            httpx.AsyncClient(base_url=running.base, headers={"X-DA-Token": TOKEN}) as client:
        first = (await client.post("/api/sessions")).json()["session"]
        second = (await client.post("/api/sessions")).json()["session"]
        hub.tabs[first].evidence["d_0123456789abcdef"] = {"doc_id": "d_0123456789abcdef", "title": "출장비"}
        response = await client.get(f'/api/sessions/{first}/evidence/d_0123456789abcdef')
        assert response.status_code == 200 and response.json()["text"] == "원문"
        # 다른 탭 · 답에 안 나온 번호는 안 됨
        assert (await client.get(f'/api/sessions/{second}/evidence/d_0123456789abcdef')).status_code == 404
        assert (await client.get(f'/api/sessions/{first}/evidence/d_ffffffffffffffff')).status_code == 404


#----------------------------------------------------------------------
# [bong][2027-01-01] 저장한 문서 열기 · 미리보기 (FR-026)
#----------------------------------------------------------------------
# 실제 저장 도구로 저장 → 승인 → 답에 파일 번호 → 미리보기 · 열기
async def test_saved_file_open_and_preview(setup, tmp_path):
    folder = f'{setup.root}/저장'
    config = {"enabled": ["create"], "create": {"block": "da_tool_document:CreateToolBlock", "output_dir": folder}}
    hub = setup.hub()
    blocks = load_blocks(tools_config=config, ports={}, groups=["all"], index_groups=["all"], notify=setup.notify)
    model = scripted(call("create_document", file_name="안내.docx", content="# 안내\n\n| 가 | 나 |\n|---|---|\n| 1 | 2 |"), AIMessage(content="저장했습니다"))
    hub.agent = DocAgent(model=model, blocks=blocks, settings=SETTINGS, notify=setup.notify, approver=hub.approve)
    opened:list = []

    class Parser:
        async def read_text(self, path, timeout_sec, max_ocr_pages):
            return FileText(text="# 고친 글", warnings=[])
    hub.saved_files = SavedFiles(parser=Parser(), opener=opened.append)
    async with RunningServer(hub) as running, httpx.AsyncClient(base_url=running.base, headers={"X-DA-Token": TOKEN}) as client:
        tab, other = hub.new_tab(), hub.new_tab()
        hub.start_ask(tab=tab, question="안내.docx 로 저장해줘")
        approval = (await collect(tab, until="approval"))[-1]["data"]["id"]
        assert (await client.post(f'/api/approvals/{approval}', json={"decision": "approve"})).status_code == 204
        data = (await collect(tab, until="answer"))[-1]["data"]
        assert data["saved_files"] == [{"number": 1, "name": "안내.docx", "folder": folder}]

        base = f'/api/sessions/{tab.tab_id}/files'
        shown = (await client.get(f'{base}/1')).json()
        assert shown["name"] == "안내.docx" and shown["text"] == "" and shown["is_cut"] is False
        assert '"text": "1"' in json.dumps(shown["pages"]) and shown["pages"][0]["label"] == "1쪽"      # [bong][2027-01-01] 실제 파일의 생김새 (DA-010 FR-028)
        assert (await client.post(f'{base}/1/open')).status_code == 204 and opened == [f'{folder}/안내.docx']
        # 이 대화에서 저장하지 않은 번호 · 다른 대화 · 토큰 없음 => 열리지 않음
        for path in [f'{base}/0', f'{base}/2', f'/api/sessions/{other.tab_id}/files/1']:
            assert (await client.get(path)).status_code == 404 and (await client.post(f'{path}/open')).status_code == 404
        assert (await client.post(f'{base}/1/open', headers={"X-DA-Token": "틀림".encode().hex()})).status_code == 403
        # 저장한 뒤 고친 파일 => 지금 파일을 읽음
        path = f'{folder}/안내.docx'
        with open(path, "wb") as f:                          # 그릴 수 없게 망가진 파일 => 글만
            f.write(b"x")
        changed = (await client.get(f'{base}/1')).json()
        assert changed["text"] == "# 고친 글" and changed["pages"] == []
        # 지운 파일 · 바로가기로 바뀐 파일 => 까닭을 알림
        os.remove(path)
        response = await client.post(f'{base}/1/open')
        assert response.status_code == 409 and "파일이 없습니다" in response.json()["error"]
        os.symlink(f'{setup.root}/규정/출장비.md', path)
        assert (await client.get(f'{base}/1')).status_code == 409 and (await client.post(f'{base}/1/open')).status_code == 409
        assert len(opened) == 1


async def test_saved_file_with_template_is_read_from_file(tmp_path):
    path = tmp_path / "공문.docx"
    path.write_bytes(b"x")

    class Parser:
        async def read_text(self, path, timeout_sec, max_ocr_pages):
            raise PortError("parser", "못 읽음")
    file = {"path": str(path), "text": "", "stamp": file_stamp(str(path))}
    with pytest.raises(SavedFileError, match="읽지 못했습니다"):
        await SavedFiles(parser=Parser()).preview(file)

    def fail(path):
        raise OSError("없음")
    with pytest.raises(SavedFileError, match="프로그램을 찾지 못했습니다"):
        await SavedFiles(opener=fail).open(file)


#----------------------------------------------------------------------
# 화면 파일 (FR-007 · 008)
#----------------------------------------------------------------------
def _static_texts()->dict:
    texts:dict = {}
    for name in os.listdir(STATIC_DIR):
        with open(os.path.join(STATIC_DIR, name), encoding="utf-8") as f:
            texts[name] = f.read()
    return texts


def test_static_never_parses_html():
    script = _static_texts()["app.js"] + _static_texts()["doc_preview.js"]
    for dangerous in ["innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval(", "new Function",
                      "setTimeout(\"", "DOMParser", "createContextualFragment"]:
        assert dangerous not in script, dangerous


# [bong][2026-12-28] 답의 표는 표 요소로 (DA-031). 화면 모양은 브라우저로 확인했고, 여기서는 코드가 있는지만 봄
def test_answer_table_is_drawn():
    script = _static_texts()["app.js"]
    assert 'make("table", "answer-table")' in script and "TABLE_RULE_PATTERN.test" in script


# [bong][2027-01-01] 저장할 글은 문서 모양으로 (FR-025). 문서 글을 받는 도구가 늘면 화면 목록도 늘려야 함. 그 밖의 도구 글은 원문 그대로
def test_document_preview_covers_document_tools():
    texts = _static_texts()
    names = re.search(r"DOCUMENT_TOOLS = \[(.*?)\]", texts["doc_preview.js"]).group(1)
    in_screen = set(re.findall(r'"(\w+)"', names))
    in_code:set = set()
    packages = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "packages")
    for path in glob.glob(f'{packages}/da_tool_*/da_tool_*/*.py'):
        with open(path, encoding="utf-8") as f:
            in_code.update(re.findall(r'ToolSpec\(name="(\w+)"(?:(?!ToolSpec\()[\s\S])*?review_arg="content"', f.read()))
    assert in_screen == in_code == {"create_document", "mpower_save"}
    # 줄 나누는 규칙이 바뀌면 여기서 멈춤 => doc_preview.js 의 parseDocument 도 맞춘 뒤 이 값을 고칠 것 (승인할 때 본 모양 = 저장된 파일)
    with open(f'{packages}/da_tool_document/da_tool_document/md_blocks.py', "rb") as f:
        assert hashlib.md5(f.read().replace(b"\r\n", b"\n")).hexdigest() == "7e28272d65884869c3dc22a0599e43bc"
    assert texts["index.html"].index("doc_preview.js") < texts["index.html"].index("/app.js")


def test_static_calls_no_external_address():
    for name, text in _static_texts().items():
        assert re.search(r"https?://", text) is None, name                # 외부 주소 없음
        assert re.search(r"""(src|href)=["']//""", text) is None, name    # '//cdn…' 도 없음


# [bong][2027-01-02] 브라우저의 물음 창은 막는 화면이 있음 (누르면 저절로 '취소') => 화면 안에서 묻는 askFirst 를 씀
def test_static_asks_inside_the_page():
    for name, text in _static_texts().items():
        assert re.search(r"(?<![\w.])(?:window\.)?(?:confirm|alert|prompt)\(", text) is None, name


async def test_http_events_close_when_server_closes(setup):
    # 서버를 끄면(hub.close) 열린 화면 연결이 바로 끝남 => Ctrl+C 때 기다리지 않음
    hub = setup.hub()
    async with RunningServer(hub) as running, httpx.AsyncClient(base_url=running.base, headers={"X-DA-Token": TOKEN},
                                                                timeout=10) as client:
        session = (await client.post("/api/sessions")).json()["session"]

        async def read_all():
            async with client.stream("GET", f'/api/sessions/{session}/events') as stream:
                async for _ in stream.aiter_lines():
                    pass

        reader = asyncio.create_task(read_all())
        await asyncio.sleep(0.3)
        hub.close()
        await asyncio.wait_for(reader, timeout=3)        # 0.5초 안팎에 끝남


#######################################################################################################
# [bong][2026-12-24] 레시피 고르기 (DA-013 2단계)
#######################################################################################################
def recipe_hub(setup, tmp_path, *script, tools="search_docs"):
    config = {"tools": TOOLS_CONFIG, "agent": {}, "recipes": {"dirs": [str(tmp_path / "레시피")]}}
    if not (tmp_path / "레시피").exists():
        write_recipe(tmp_path / "레시피", tools=tools)
        write_recipe(tmp_path / "레시피", name="깨짐", text="x")
        write_recipe(tmp_path / "레시피", name="꺼진도구", tools="mpower_save")
    hub = setup.hub(*script)
    blocks = load_blocks(tools_config=TOOLS_CONFIG, ports={"doc_search": setup.retriever}, groups=["all"], index_groups=["all"], notify=setup.notify)
    setup.recipe_agents = []

    def make_agent(recipe):
        settings = {**SETTINGS, "recipe": {"name": recipe.name, "steps": recipe.steps, "allowed_tools": recipe.allowed_tools}}
        agent = DocAgent(model=setup.model, blocks=blocks, settings=settings, notify=setup.notify, approver=hub.approve,
                         checkpointer=hub.agent.memory, model_slots=hub.agent.model_slots)
        agent.share_evidence(hub.agent)
        setup.recipe_agents.append(agent)
        return agent
    hub.recipes = WebRecipes(config=config, make_agent=make_agent)
    return hub


async def test_recipe_runs_once_then_normal(setup, tmp_path):
    await setup.indexer.index(f'{setup.root}/규정', ["all"])
    doc_id = list(setup.store.documents)[0]
    hub = recipe_hub(setup, tmp_path, call("search_docs", query="숙박비"), AIMessage(content=f'7만원 [{doc_id}]'), AIMessage(content="네"))
    tab = hub.new_tab()
    assert hub.start_ask(tab=tab, question="숙박비", recipe_name="확인")[1] == ""
    events = await collect(tab, until="answer")
    assert events[0]["data"]["recipe"] == "확인" and any("쓸 수 있는 도구: search_docs" in event["data"].get("text", "") for event in events)
    assert "레시피를 단계대로" in setup.model.seen[0]["messages"][-1].content and "숙박비" in setup.model.seen[0]["messages"][-1].content
    assert "save_note" not in setup.model.seen[0]["tools"]
    assert setup.recorder.rows[0][0] == "숙박비" and setup.recorder.recipe["name"] == "확인" and len(setup.recorder.recipe["sha"]) == 12

    # 다음 질문은 모든 도구로, 같은 대화 · 앞에서 본 근거 그대로 이어짐
    hub.start_ask(tab=tab, question="고마워")
    await collect(tab, until="answer")
    assert "save_note" in setup.model.seen[-1]["tools"] and len(setup.model.seen[-1]["messages"]) > 3
    assert setup.recorder.recipe is None
    recipe_agent = setup.recipe_agents[0]
    assert recipe_agent.evidence_by_session is hub.agent.evidence_by_session and recipe_agent.model_slots is hub.agent.model_slots


async def test_recipe_write_needs_button(setup, tmp_path):
    hub = recipe_hub(setup, tmp_path, call("save_note", text="메모"), AIMessage(content="끝"), tools="save_note")
    tab = hub.new_tab()
    hub.start_ask(tab=tab, question="", recipe_name="확인")                # 덧붙일 말 없이도 됨
    approval = (await collect(tab, until="approval"))[-1]["data"]
    assert WriteToolBlock.written == []
    hub.decide(approval["id"], "reject")
    await collect(tab, until="answer")
    assert WriteToolBlock.written == []


async def test_recipe_refused(setup, tmp_path):
    hub = recipe_hub(setup, tmp_path)
    tab = hub.new_tab()
    for name, reason in [("없음", "레시피가 없습니다"), ("깨짐", "읽지 못했습니다"), ("꺼진도구", "꺼져 있음"), ("../밖", "레시피 이름은")]:
        run_id, error = hub.start_ask(tab=tab, question="x", recipe_name=name)
        assert run_id == "" and reason in error
    assert "너무 깁니다" in hub.start_ask(tab=tab, question="가" * 4001, recipe_name="확인")[1]
    assert not tab.is_busy() and setup.recipe_agents == []
    hub.recipes = None
    assert "레시피를 쓸 수 없습니다" in hub.start_ask(tab=tab, question="x", recipe_name="확인")[1]


async def test_http_recipes(setup, tmp_path):
    hub = recipe_hub(setup, tmp_path, AIMessage(content="답"), AIMessage(content="답"))
    async with RunningServer(hub) as server, httpx.AsyncClient(headers={"X-DA-Token": TOKEN}) as client:
        assert (await client.get(f'{server.base}/api/recipes', headers={"X-DA-Token": "틀림".encode()})).status_code == 403
        rows = (await client.get(f'{server.base}/api/recipes')).json()["recipes"]
        by_name = {row["name"]: row for row in rows}
        assert by_name["확인"] == {"name": "확인", "description": "시험 레시피", "tools": ["search_docs"], "writes": [], "error": "", "is_research": False,
                                  "is_web_form": False, "is_shop": False, "has_login": False, "is_app_recipe": False,
                                  "can_template": False, "has_form": False}       # [bong][2026-12-31] DA-044 US8
        assert "머리말" in by_name["깨짐"]["error"] and "꺼져 있음" in by_name["꺼진도구"]["error"]
        session = (await client.post(f'{server.base}/api/sessions')).json()["session"]
        for body, code in [({"question": "x", "recipe": 3}, 400), ({"question": "x", "recipe": "없음"}, 400), ({"question": "", "recipe": ""}, 400),
                           ({"question": "", "recipe": "확인"}, 202)]:
            assert (await client.post(f'{server.base}/api/sessions/{session}/ask', json=body)).status_code == code, body


# [bong][2026-12-31] 붙인 템플릿의 임시 폴더는 실행이 끝나면 (멈춰도) 지움 (DA-044 US8)
async def test_run_template_folder_is_removed(setup, tmp_path, monkeypatch):
    from da_app.recipes.maker.template import outline_from_text
    monkeypatch.setitem(TOOLS_CONFIG, "enabled", TOOLS_CONFIG["enabled"] + ["create"])
    monkeypatch.setitem(TOOLS_CONFIG, "create", {"block": "da_tool_document:CreateToolBlock", "output_dir": str(tmp_path / "저장"), "extensions": [".md"]})
    hub = recipe_hub(setup, tmp_path, AIMessage(content="답"), AIMessage(content="답"), tools="search_docs, create_document")
    write_recipe(tmp_path / "레시피", name="묻기", tools="search_docs")
    template = outline_from_text("목적, 결과")
    for is_stopped in [False, True]:
        folder = tmp_path / f"양식_{is_stopped}"
        folder.mkdir()
        tab = hub.new_tab()
        run_id, error = hub.start_ask(tab=tab, question="점검", recipe_name="확인", template=(template, str(folder)))
        assert error == "" and run_id != ""
        if is_stopped:
            hub.stop(tab)
        await asyncio.wait([tab.run_task])
        await asyncio.sleep(0)
        assert not folder.exists(), is_stopped
    # 문서를 저장하지 않는 레시피에는 붙일 수 없음
    run_id, error = hub.start_ask(tab=hub.new_tab(), question="점검", recipe_name="묻기", template=(template, str(tmp_path)))
    assert run_id == "" and "붙일 수 없습니다" in error


# [bong][2026-12-25] 인용한 근거에 없는 값은 답 글과 따로 보냄 (DA-022)
def test_answer_data_has_content_mismatches():
    from da_app.web.session import answer_data
    data = answer_data(AgentResult(answer="1박 12만원 [d_1]", citation_content=False, content_mismatches=["12만원"]))
    assert data["answer"] == "1박 12만원 [d_1]" and data["content_mismatches"] == ["12만원"]


# [bong][2026-12-25] 검색 서버를 못 쓰면 답이 다 되기 전에 바로 알림 · 이름 대신 글로
async def test_degraded_is_told_before_the_answer(setup, monkeypatch):
    from da_core import PortError
    await setup.indexer.index(f'{setup.root}/규정', ["all"])

    async def broken(texts):
        raise PortError("embed", "연결 안 됨")
    monkeypatch.setattr(setup.embedder, "embed", broken)
    hub = setup.hub(call("search_docs", query="숙박비"), AIMessage(content="1박 7만원"))
    tab = hub.new_tab()
    hub.start_ask(tab=tab, question="숙박비 한도는?")
    events = await collect(tab, until="answer")
    notices = [event["data"]["text"] for event in events if event["kind"] == "notice"]
    assert len(notices) == 1 and "임베딩" in notices[0] and "사내망" in notices[0]
    assert any("사내망" in text for text in events[-1]["data"]["degraded"])
    assert notices[0].strip() == "[주의] " + events[-1]["data"]["degraded"][0]


# 답이 없는 주소(설명서용 192.0.2.1)에서 오래 기다리지 않음
async def test_unreachable_servers_give_up_soon():
    import time

    from da_adapters import VllmEmbedder, VllmReranker
    from da_core import PortError
    start_time = time.monotonic()
    with pytest.raises(PortError):
        await VllmReranker(url="http://192.0.2.1:9/rerank", model="x").rerank("질문", ["글"])
    assert time.monotonic() - start_time < 6
    with pytest.raises(PortError):
        await VllmEmbedder(url="http://192.0.2.1:9/embed", model="x", dim=3, retries=1).embed(["글"])
    assert time.monotonic() - start_time < 12
