#----------------------------------------------------------------------
# 자료원별 비교 시험 (DA-043) — 가짜 모델 · 가짜 커넥터(HTTP) · 메모리 색인으로
#----------------------------------------------------------------------
import asyncio
import json
from datetime import date

import pytest
from langchain_core.messages import AIMessage

from da_adapters import ConnectorHome, JsonlRecorder, MpowerUseLog
from da_agent import DocAgent
from da_agent.branches import (BRANCH_RULE, COMPARE_TOOL, SOURCE_TOOLS, Branch, Finding, adopt, adoption_check, branch_settings, read_findings)
from da_agent.volume import VolumeGuard
from da_app.config import load_config
from da_app.history import format_run
from da_app.mpower_answer import IndexedReader
from da_app.mpower_reader import ConnectorReader
from da_app.recipes.store import _tool_effects
from da_app.registry import load_blocks
from da_core import ConfigError, RunScope, canonical_path
from da_index import Indexer
from da_retrieve import MpowerRetriever, Retriever
from fake_connector import FakeConnector, Person, doc_id_of, file
from fakes import FakeEmbedder, FakeParser, FakeReranker, FakeStore, call, scripted
from test_mpower_index import server, work     # noqa: F401 — 고정 장치

TOOLS = {"enabled": ["rag", "mpower"], "rag": {"block": "da_tool_rag:RagToolBlock"}, "mpower": {"block": "da_tool_mpower:MpowerToolBlock"}}
SETTINGS = {"max_model_calls": 12, "max_tool_calls": 10, "time_budget_sec": 20, "subagents": ["researcher"], "branches": {"enabled": True}}
NEW_ID = doc_id_of("N3")
ASK = "용역계약서 최신본 어디 있어?"


# 부르는 쪽(지시문)마다 대본이 다른 모델 => 가지가 함께 돌아도 차례가 섞이지 않음
class RoleModel(type(scripted())):
    roles:dict = {}

    async def _agenerate(self, messages, stop=None, run_manager=None, **kwargs):
        prompt = str(messages[0].content)
        role = "local" if "[내 PC 색인] 하나만" in prompt else "mpower" if "[문서중앙화] 하나만" in prompt else "main"
        self.seen.append({"role": role, "tools": [item["function"]["name"] for item in kwargs.get("tools") or []], "messages": messages})
        step = self.roles[role].pop(0) if len(self.roles.get(role, [])) > 0 else AIMessage(content="끝")
        if callable(step):
            step = step(messages)
        if asyncio.iscoroutine(step):
            step = await step
        self.script = [step]
        self_seen = list(self.seen)
        result = await super()._agenerate(messages, stop=stop, run_manager=run_manager, **kwargs)
        self.seen[:] = self_seen
        return result


class Setup:
    def __init__(self, tmp_path, connector):
        self.root, self.connector, self.notices = canonical_path(str(tmp_path)), connector, []
        connector.add(file("N3", "용역계약서_v3.txt", "P1A", "용역계약서 제3판\n\n계약금액은 1억 2,000만원으로 한다.", updated="2026-06-02"))
        (tmp_path / "용역계약서_v2.md").write_text("용역계약서 제2판\n\n작성일 2026년 3월 14일\n\n계약금액은 9,000만원으로 한다.", encoding="utf-8")
        store, embedder = FakeStore(), FakeEmbedder()
        self.store = store
        self.indexer = Indexer(parser=FakeParser(), embedder=embedder, store=store, extensions=[".md"])
        self.retriever = Retriever(store=store, embedder=embedder, reranker=FakeReranker())
        self.reader = ConnectorReader(max_reads_per_question=5, notify=self.notices.append, home=ConnectorHome(connector.home_folder))
        self.approvals:list = []

    async def start(self, connects=True):
        await self.indexer.index(self.root, ["all"])
        self.old_id = list(self.store.documents)[0]
        if connects:
            person = Person()
            person.connector = self.connector
            self.reader.link.open_browser = person.open_browser
            await self.reader.connect()

    def agent(self, main=None, local=None, mpower=None, volume=None, answer=None, enabled=("rag", "mpower"), **settings):
        blocks = load_blocks(tools_config={**TOOLS, "enabled": list(enabled)}, ports={"doc_search": self.retriever, "mpower": self.reader}, groups=["all"],
                             index_groups=["all"], notify=self.notices.append)
        roles = {"main": main if main is not None else [call(COMPARE_TOOL, question=ASK), AIMessage(content=f'최신본은 문서중앙화의 v3 입니다 [{NEW_ID}]. 내 PC 의 v2 는 옛 판입니다.')],
                 "local": local if local is not None else [call("search_docs", query="용역계약서"), AIMessage(content=f'문서 | 용역계약서_v2 | v2 | 2026년 3월 14일 | 9,000만원 | [{self.old_id}]')],
                 "mpower": mpower if mpower is not None else [call("mpower_search", query="용역계약서"), AIMessage(content=f'문서 | 용역계약서_v3.txt | v3 | 2026-06-02 | - | [{NEW_ID}]')]}
        self.model = RoleModel(base_url="http://fake/v1", model="fake-model", api_key="x", use_responses_api=False, script=[], seen=[], roles=roles)

        def approver(name, args, reason):
            self.approvals.append(name)
            return answer
        self.made = DocAgent(model=self.model, blocks=blocks, settings={**SETTINGS, **settings}, notify=self.notices.append, volume=volume,
                             approver=approver if answer is not None else None)
        return self.made

    # 주 에이전트가 받은 표
    def table(self)->str:
        return str([item for item in self.model.seen if item["role"] == "main"][-1]["messages"][-1].content)


@pytest.fixture
async def setup(tmp_path):
    (tmp_path / "docs").mkdir()
    connector = FakeConnector(str(tmp_path / "connector"))
    made = Setup(tmp_path / "docs", connector)
    await made.start()
    yield made
    await made.reader.disconnect()
    connector.close()
    assert connector.broken == []


#######################################################################################################
# 따로 조사하고 고르기 (US1)
#######################################################################################################
async def test_newer_version_is_adopted(setup):
    result = await setup.agent().ask(ASK)
    assert result.status == "ok" and result.citation_ok is True
    rows = {row["name"]: row for row in result.branches}
    assert (rows["mpower"]["adopted"], rows["mpower"]["evidence_ids"], rows["mpower"]["calls"]) == (True, [NEW_ID], 1)
    assert (rows["local"]["adopted"], rows["local"]["evidence_ids"], rows["local"]["reason"], rows["local"]["basis"]) == (False, [setup.old_id], "옛 판", "version")
    table = setup.table()
    assert "용역계약서_v3.txt | v3 | 2026-06-02" in table and "| v2 | 2026-03-14 | 9,000만원 |" in table and "채택 안 함 (옛 판)" in table
    # 가지에는 자기 자료원의 읽기 도구만, 가지의 글은 대화 기록에 남지 않음
    tools = {item["role"]: item["tools"] for item in setup.model.seen if item["role"] != "main"}
    assert tools == SOURCE_TOOLS
    state = await setup.made.graph.aget_state({"configurable": {"thread_id": result.session_id}})
    assert [message.type for message in state.values["messages"]] == ["human", "ai", "tool", "ai"]
    assert set(setup.made.memory.storage[result.session_id]) == {""}           # 가지가 본 글이 대화 저장소에 따로 남지도 않음
    assert sorted(record.agent for record in result.tool_calls) == ["branch:local", "branch:mpower", "main"] and result.model_calls == 6


async def test_citing_rejected_source_warns(setup):
    agent = setup.agent(main=[call(COMPARE_TOOL, question=ASK), AIMessage(content=f'v3 입니다 [{NEW_ID}]. 전에는 v2 [{setup.old_id}]')])
    await agent.ask(ASK)
    assert any(line.startswith("[주의] 고르지 않은 자료원의 근거") and setup.old_id in line for line in setup.notices)


async def test_branch_without_its_own_evidence_is_excluded(setup):
    # 근거 없이 결론만 · 받지 않은 번호 · 다른 가지의 번호 => 모두 뺌
    for text in ["v2 가 최신입니다", "문서 | 용역계약서 v9 | v9 | - | - | [d_0000000000000000]", f'문서 | 용역계약서_v3 | v3 | - | - | [{NEW_ID}]']:
        result = await setup.agent(local=[call("search_docs", query="용역계약서"), AIMessage(content=text)]).ask(ASK)
        local = next(row for row in result.branches if row["name"] == "local")
        assert (local["status"], local["adopted"]) == ("no_evidence", False), text
        assert next(row for row in result.branches if row["name"] == "mpower")["reason"] == "이 자료원에서만 찾음"


async def test_forgotten_number_is_asked_once_more(setup):
    found = [call("mpower_search", query="용역계약서"), AIMessage(content="최신본은 v3 입니다")]
    # 한 번 더 물어 번호를 받음 => 채택
    good = AIMessage(content=f'문서 | 용역계약서_v3 | v3 | - | - | [{NEW_ID}]')
    result = await setup.agent(mpower=found + [good]).ask(ASK)
    assert next(row for row in result.branches if row["name"] == "mpower")["adopted"]
    # 또 안 적으면 채택하지 않되 '없다' 고 하지 못하게
    result = await setup.agent(mpower=found + [AIMessage(content="v3 라니까요")]).ask(ASK)
    row = next(row for row in result.branches if row["name"] == "mpower")
    assert (row["status"], row["adopted"], row["reason"]) == ("no_evidence", False, "본 문서는 있으나 근거 번호를 적지 않음")
    assert "문서중앙화 은(는) 확인하지 못했으니 없다고 말하지 말고" in setup.table()
    # '없음' 은 다시 묻지 않음
    result = await setup.agent(mpower=[found[0], AIMessage(content="없음")]).ask(ASK)
    assert next(row for row in result.branches if row["name"] == "mpower")["reason"] == "찾지 못함" and "없다고 말하지 말고" not in setup.table()


async def test_not_connected_is_unsure_not_missing(setup):
    await setup.reader.disconnect()
    result = await setup.agent().ask(ASK)
    row = next(row for row in result.branches if row["name"] == "mpower")
    assert (row["status"], row["reason"]) == ("error", "확인 불가")
    assert "문서중앙화 | 확인 불가" in setup.table() and "없다고 말하지 말고" in setup.table()


async def test_slow_or_broken_branch_does_not_stop_the_other(setup):
    async def wait():
        await asyncio.sleep(30)

    def fail(messages):
        raise RuntimeError("서버 오류")
    for step, status in [(lambda messages: wait(), "limit"), (fail, "error")]:
        result = await setup.agent(local=[step], time_budget_sec=3).ask(ASK)
        rows = {row["name"]: row for row in result.branches}
        assert (rows["local"]["status"], rows["mpower"]["adopted"], result.status) == (status, True, "ok")


async def test_branch_call_limit_and_question_limit(setup):
    many = [call("search_docs", query=f'용역계약서 {number}') for number in range(9)]
    result = await setup.agent(local=list(many), branches={"enabled": True, "branch_tool_calls": 2}).ask(ASK)
    local = [record for record in result.tool_calls if record.agent == "branch:local"]
    assert len(local) == 2 and next(row for row in result.branches if row["name"] == "local")["status"] == "limit"
    # 질문 하나의 상한에도 함께 들어감 (비교 1 + 가지들)
    result = await setup.agent(local=list(many), mpower=[call("mpower_search", query=f'계약 {number}') for number in range(9)], max_tool_calls=4,
                               branches={"enabled": True, "branch_tool_calls": 9}).ask(ASK)
    assert len(result.tool_calls) == 4
    # 모델 호출도 : 가지가 다 써도 주 에이전트가 답할 몫은 남음
    result = await setup.agent(local=list(many), mpower=[], max_model_calls=6, max_tool_calls=50, branches={"enabled": True, "branch_tool_calls": 9}).ask(ASK)
    assert result.model_calls <= 6 and result.answer.startswith("최신본은")
    # 가지가 모델 호출을 다 쓴 것은 그 가지만의 일 => 답은 '상한' 이 아님
    endless = [call("search_docs", query=f'용역계약서 {number}') for number in range(20)]
    result = await setup.agent(local=endless, max_model_calls=8, max_tool_calls=50, branches={"enabled": True, "branch_tool_calls": 30}).ask(ASK)
    assert (result.status, next(row for row in result.branches if row["name"] == "local")["status"]) == ("ok", "limit")


async def test_compare_only_once(setup):
    agent = setup.agent(main=[call(COMPARE_TOOL, question=ASK), call(COMPARE_TOOL, question=ASK), AIMessage(content="끝")])
    await agent.ask(ASK)
    assert "이미 비교했습니다" in setup.table() and sum(item["role"] == "local" for item in setup.model.seen) == 2


#######################################################################################################
# 필요할 때만 (US2)
#######################################################################################################
async def test_off_is_identical(setup):
    async def shown(**settings):
        agent = setup.agent(main=[AIMessage(content="네")], **settings)
        await agent.ask("안녕")
        seen = setup.model.seen[0]
        return sorted(seen["tools"]), str(seen["messages"][0].content)
    base = await shown(branches={})
    for settings in [{"branches": {"enabled": False}}, {"branches": {"enabled": True, "allow_mpower": False}}]:
        assert await shown(**settings) == base
    assert COMPARE_TOOL not in base[0] and BRANCH_RULE not in base[1]
    tools, prompt = await shown(branches={"enabled": True})
    assert COMPARE_TOOL in tools and BRANCH_RULE in prompt
    assert COMPARE_TOOL not in (await shown(enabled=("rag",)))[0] and COMPARE_TOOL not in (await shown(enabled=("mpower",)))[0]        # 자료원이 하나


async def test_researcher_gets_neither_mpower_nor_compare(setup):
    agent = setup.agent(main=[call("task", description="조사", subagent_type="researcher"), AIMessage(content="끝")])
    await agent.ask("조사해줘")
    researcher = [item for item in setup.model.seen if "조사 담당" in str(item["messages"][0].content) and item["role"] == "main"]
    assert len(researcher) == 1 and set(researcher[0]["tools"]) == {"search_docs", "get_document"}


async def test_recipe_needs_the_name(setup):
    for allowed, has_tool in [(["search_docs", "mpower_search"], False), (["search_docs", "mpower_search", COMPARE_TOOL], True), (["search_docs", COMPARE_TOOL], False)]:
        agent = setup.agent(main=[AIMessage(content="네"), AIMessage(content="네")], recipe={"name": "r", "steps": "1. 찾는다", "allowed_tools": allowed})
        await agent.ask("해줘")
        assert (COMPARE_TOOL in setup.model.seen[0]["tools"]) is has_tool
    config = load_config()
    config["agent"]["branches"] = {"enabled": True}
    assert _tool_effects(config)[COMPARE_TOOL] == "read"


@pytest.mark.parametrize("raw", [{"enabled": "yes"}, {"allow_mpower": 1}, {"max_branches": 1}, {"branch_tool_calls": 0}, {"branch_tool_calls": True}])
def test_bad_settings(raw):
    with pytest.raises(ConfigError):
        branch_settings(raw)


def test_default_settings_match():
    assert load_config()["agent"]["branches"] == branch_settings({}) and branch_settings({})["enabled"] is False


#######################################################################################################
# 문서중앙화 가지의 안전 (T025 · T026)
#######################################################################################################
class Counter:
    def __init__(self):
        self.added:list = []

    def look(self, day, doc_hash):
        return False, len(self.added)

    def add(self, day, doc_hash, at, run_id):
        self.added.append(doc_hash)


async def test_volume_check_goes_back_to_main(setup):
    # 가지는 물을 수 없음 => 열지 않고 멈춤. 주 에이전트가 직접 열면 사용자에게 물음
    main = [call(COMPARE_TOOL, question=ASK), call("mpower_read", file=NEW_ID), AIMessage(content=f'v3 입니다 [{NEW_ID}]')]
    mpower = [call("mpower_search", query="용역계약서"), call("mpower_read", file=NEW_ID), AIMessage(content=f'문서 | 용역계약서_v3.txt | v3 | - | - | [{NEW_ID}]')]
    store = Counter()
    store.added = ["앞에서 연 것"]
    agent = setup.agent(main=main, mpower=mpower, volume=VolumeGuard(store=store, daily_reads=1, count_tools=["mpower_read", "get_document"]), answer=True)
    result = await agent.ask(ASK)
    reads = [(record.agent, record.ok, record.approval) for record in result.tool_calls if record.name == "mpower_read"]
    assert reads == [("branch:mpower", False, "none"), ("main", True, "approved")] and setup.approvals == ["mpower_read"]


async def test_volume_counts_branch_reads(setup):
    store = Counter()
    mpower = [call("mpower_search", query="용역계약서"), call("mpower_read", file=NEW_ID), AIMessage(content=f'문서 | 용역계약서_v3.txt | v3 | - | 1억 2,000만원 | [{NEW_ID}]')]
    await setup.agent(mpower=mpower, volume=VolumeGuard(store=store, daily_reads=10, count_tools=["mpower_read"])).ask(ASK)
    assert len(store.added) == 1 and "1억 2,000만원" in setup.table()


async def test_index_use_log_has_branch_name(server, work, tmp_path):                    # noqa: F811
    await work.run()
    folder = str(tmp_path / "logs")
    notices:list = []
    person = Person(picks_index=True)
    person.connector = server
    reader = ConnectorReader(max_reads_per_question=5, notify=notices.append, home=ConnectorHome(server.home_folder))
    reader.link.open_browser = person.open_browser
    await reader.connect(asks_index=True)

    async def open_retriever(scope):
        return MpowerRetriever(gate=reader, store=work.store, embedder=work.embedder, reranker=FakeReranker())
    indexed = IndexedReader(reader=reader, open_retriever=open_retriever, use_log=MpowerUseLog(folder=folder), settings={})
    (tmp_path / "docs").mkdir()
    setup = Setup(tmp_path / "docs", server)
    await setup.start(connects=False)
    setup.reader = indexed
    agent = setup.agent(main=[call(COMPARE_TOOL, question="원가"), call("mpower_search", query="원가", in_content=True), AIMessage(content="끝")],
                        mpower=[call("mpower_search", query="원가", in_content=True), AIMessage(content="없음")])
    await agent.ask("원가 최신본?")
    await reader.disconnect()
    rows = [json.loads(line) for path in (tmp_path / "logs").glob("mpower-used-*.jsonl") for line in path.read_text(encoding="utf-8").splitlines()]
    assert [row.get("agent") for row in rows] == ["branch:mpower", None]                # 가지가 찾은 것 → 이름, 주 에이전트 → 칸 없음


#######################################################################################################
# 읽기 · 고르기 규칙
#######################################################################################################
def test_read_findings_checks_everything():
    texts = ["[d_1] 계약서 최종\n수정일 2026-03-14, 금액 9,000만원\n\n[d_2] 계약서_v3\n2026년 6월 2일, 1억원"]
    titles = {"d_1": "계약서 최종", "d_2": "계약서_v3"}
    found = read_findings(answer="| 문서 | 계약서 | v7 | 2026-06-02 | 1억원 | [d_1] |\n문서 | 계약서 | - | 2026. 6. 2. | 1억원 | [d_2]", titles=titles, texts=texts)
    assert (found[0].version, found[0].day, found[0].value) == ((), None, "")            # 다른 문서의 판 · 날짜 · 값은 옮기지 않음
    assert (found[1].version, found[1].day, found[1].value) == ((3,), date(2026, 6, 2), "1억원")


def made(name, title, version=(), day=None, value="", status="ok"):
    findings = [Finding(doc_id=f'd_{name}', title=title, version=version, day=day, value=value)] if status == "ok" else []
    return Branch(name=name, status=status, findings=findings, evidence_ids=[f'd_{name}'])


@pytest.mark.parametrize("one, two, chosen, basis", [
    (made("a", "계약서_v2", (2,)), made("b", "계약서_v3.hwpx", (3,)), ["b"], "version"),
    (made("a", "계약서 v2.10", (2, 10)), made("b", "계약서 v2.9", (2, 9)), ["a"], "version"),
    (made("a", "계약서_v3", (3,)), made("b", "계약서_v3", (3,)), ["a", "b"], "version"),
    (made("a", "계약서_20260314", (), date(2026, 3, 14)), made("b", "계약서", (), date(2026, 6, 2)), ["b"], "modified"),
    (made("a", "계약서", value="1억원"), made("b", "계약서", value="1억 원"), ["a", "b"], "value"),
    (made("a", "계약서", value="1억원"), made("b", "계약서", value="2억원"), [], "value"),
    (made("a", "계약서_v2", (2,)), made("b", "견적서_v3", (3,)), [], "value"),                # 다른 문서의 판은 견주지 않음
    (made("a", "계약서"), made("b", "", status="error"), ["a"], "only"),
    (made("a", "", status="no_evidence"), made("b", "", status="limit"), [], "none")])
def test_adopt(one, two, chosen, basis):
    adoption = adopt([one, two])
    assert (adoption.chosen, adoption.basis) == (chosen, basis)


def test_undecided_follows_the_answer():
    branches = [made("a", "계약서", value="1억원"), made("b", "계약서", value="2억원")]
    scope = RunScope(branches=branches, adoption=adopt(branches))
    rows, wrong = adoption_check(scope=scope, cited_ids=["d_b"])
    assert [row["adopted"] for row in rows] == [False, True] and wrong == []


#######################################################################################################
# 기록 (US3)
#######################################################################################################
async def test_record_and_history(setup, tmp_path):
    result = await setup.agent().ask(ASK)
    for save_text in [False, True]:
        folder = tmp_path / f'logs{save_text}'
        JsonlRecorder(folder=str(folder), save_text=save_text).write(question=ASK, result=result)
        row = json.loads(next(folder.glob("runs-*.jsonl")).read_text(encoding="utf-8"))
        assert all(("summary" in branch) is save_text for branch in row["branches"])
        assert ("9,000만원" in json.dumps(row, ensure_ascii=False)) is save_text
        text = format_run(row=row, uses=[])
        assert f'가지 내 PC 색인 · 근거 {setup.old_id} · 호출 1 · 채택 안 함(옛 판)' in text and f'가지 문서중앙화 · 근거 {NEW_ID} · 호출 1 · 채택(가장 새 것)' in text


async def test_no_compare_no_column(setup):
    result = await setup.agent(main=[AIMessage(content="네")]).ask("안녕")
    assert "branches" not in result.model_dump()
