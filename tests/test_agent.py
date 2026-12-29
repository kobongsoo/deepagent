#----------------------------------------------------------------------
# 에이전트 시험 — 정해진 응답을 내는 가짜 모델로 (FR-001 ~ 005, 010, 014, 017c)
#----------------------------------------------------------------------
import asyncio

import pytest
from langchain_core.messages import AIMessage, HumanMessage

from da_agent import DocAgent
from da_app.registry import load_blocks
from da_core import canonical_path
from da_index import Indexer
from da_retrieve import Retriever
from fakes import FakeEmbedder, FakeParser, FakeReranker, FakeStore, WriteToolBlock, call, scripted

TOOLS_CONFIG = {"enabled": ["rag", "index", "write"], "rag": {"block": "da_tool_rag:RagToolBlock"},
                "index": {"block": "da_tool_index:IndexToolBlock", "confirm_over_files": 2},
                "write": {"block": "fakes:WriteToolBlock"}}
SETTINGS = {"max_model_calls": 6, "max_tool_calls": 3, "time_budget_sec": 20, "subagents": ["researcher"]}


class Setup:
    def __init__(self, tmp_path):
        self.root = canonical_path(str(tmp_path))
        for name, text in [("규정", "숙박비 한도는 7만원"), ("비밀", "비밀 내용")]:
            (tmp_path / name).mkdir()
            (tmp_path / name / "문서.md").write_text(text, encoding="utf-8")
        self.store = FakeStore()
        self.embedder = FakeEmbedder()
        self.indexer = Indexer(parser=FakeParser(), embedder=self.embedder, store=self.store, extensions=[".md"])
        self.retriever = Retriever(store=self.store, embedder=self.embedder, reranker=FakeReranker())
        self.approvals:list = []
        self.notices:list = []

    def agent(self, *script, answer=None, **settings):
        ports = {"doc_search": self.retriever, "doc_indexer": self.indexer}
        blocks = load_blocks(tools_config=TOOLS_CONFIG, ports=ports, groups=["all"], index_groups=["all"],
                             notify=self.notices.append)
        approver = None
        if answer is not None:
            def approver(name, args, reason):
                self.approvals.append((name, reason))
                return answer
        self.model = scripted(*script)
        return DocAgent(model=self.model, blocks=blocks, settings={**SETTINGS, **settings},
                        notify=self.notices.append, approver=approver)


@pytest.fixture
def setup(tmp_path):
    WriteToolBlock.written.clear()
    return Setup(tmp_path)


async def test_search_answer_and_citation(setup):
    await setup.indexer.index(f'{setup.root}/규정', ["all"])
    doc_id = list(setup.store.documents)[0]
    agent = setup.agent(call("search_docs", query="숙박비 한도"), AIMessage(content=f'7만원입니다 [{doc_id}]'))
    result = await agent.ask("숙박비 한도는?")
    assert (result.status, result.citation_ok, result.evidence[0].title) == ("ok", True, "문서")
    assert result.evidence_seen == 1
    assert [item.name for item in result.tool_calls] == ["search_docs"]
    # 모델에는 우리 도구와 task 만 보임 (파일 · 셸 도구 없음)
    assert set(setup.model.seen[0]["tools"]) == {"search_docs", "get_document", "index_documents", "save_note", "task"}

    # 같은 대화의 다음 질문에서 앞에서 본 문서를 인용해도 됨, 없는 문서는 걸림
    setup.model.script.append(AIMessage(content=f'[{doc_id}] [d_0000000000000000]'))
    result = await agent.ask("다시", session_id=result.session_id)
    assert (result.citation_ok, result.bad_citations) == (False, ["d_0000000000000000"])
    assert result.evidence_seen == 0                                 # 이번 질문에서 받은 근거만 셈 (앞 질문 것은 빼고)
    assert len(setup.model.seen[-1]["messages"]) > 3                # 앞 대화가 이어짐


async def test_no_documents_tells_user_to_index(setup):
    agent = setup.agent(call("search_docs", query="x"))
    await agent.ask("x?")
    assert "인덱싱" in setup.model.seen[-1]["messages"][-1].content


async def test_spoken_path_is_indexed_without_approval_then_found(setup):
    path = f'{setup.root}/규정'
    agent = setup.agent(call("index_documents", path=path), AIMessage(content="1건 색인"), answer=False)
    result = await agent.ask(f'{path} 폴더 인덱싱해줘')
    assert setup.approvals == [] and len(setup.store.documents) == 1 and result.answer == "1건 색인"
    setup.model.script.extend([call("search_docs", query="숙박비"), AIMessage(content="7만원")])
    result = await agent.ask("숙박비는?", session_id=result.session_id)
    assert "7만원" in setup.model.seen[-1]["messages"][-1].content


@pytest.mark.parametrize("answer, expected_documents", [(False, 0), (None, 0), (True, 1)])
async def test_unspoken_path_needs_approval(setup, answer, expected_documents):
    agent = setup.agent(call("index_documents", path=f'{setup.root}/비밀'), answer=answer)
    await agent.ask("숙박비 알려줘")
    assert len(setup.store.documents) == expected_documents          # 거절 · 물을 수 없음이면 실행되지 않음
    if answer is not None:
        assert "직접 말하지 않은 경로" in setup.approvals[0][1]


async def test_many_files_need_approval(setup, tmp_path):
    for number in range(3):
        (tmp_path / "규정" / f'{number}.md').write_text("x", encoding="utf-8")
    path = f'{setup.root}/규정'
    agent = setup.agent(call("index_documents", path=path), answer=False)
    await agent.ask(f'{path} 색인해줘')
    assert "파일이 4개" in setup.approvals[0][1] and len(setup.store.documents) == 0


async def test_rejected_call_stays_rejected_when_condition_flips(setup, tmp_path):
    # 묻는 사이 파일이 줄어 조건이 풀려도, 거절한 색인은 실행되지 않아야 함
    for number in range(3):
        (tmp_path / "규정" / f'{number}.md').write_text("x", encoding="utf-8")
    path = f'{setup.root}/규정'
    agent = setup.agent(call("index_documents", path=path), answer=False)

    def reject_after_removing(name, args, reason):
        for number in range(3):
            (tmp_path / "규정" / f'{number}.md').unlink()
        return False
    agent.approver = reject_after_removing
    await agent.ask(f'{path} 색인해줘')
    assert len(setup.store.documents) == 0


async def test_write_tool_default_approval(setup):
    await setup.agent(call("save_note", text="a"), answer=False).ask("메모해")
    assert WriteToolBlock.written == []
    await setup.agent(call("save_note", text="b"), answer=True).ask("메모해")
    assert WriteToolBlock.written == ["b"]


async def test_missing_path_and_unknown_tool_return_to_model(setup):
    agent = setup.agent(call("index_documents", path="/없는/폴더"), call("no_such_tool"), AIMessage(content="없습니다"),
                        answer=False)
    result = await agent.ask("색인해")
    assert result.status == "ok" and result.answer == "없습니다" and setup.approvals == []


async def test_tool_and_model_limits(setup):
    await setup.indexer.index(f'{setup.root}/규정', ["all"])
    agent = setup.agent(*[call("search_docs", query=f'숙박비 {number}') for number in range(5)], AIMessage(content="답"))
    result = await agent.ask("숙박비?")
    assert result.status == "limit" and result.answer == "답" and len(result.tool_calls) == 3
    assert setup.model.seen[-1]["tools"] == []                       # 마지막 호출은 도구 없이 답하게 함
    assert len(setup.model.seen) == 6


async def test_subagent_uses_same_budget(setup):
    await setup.indexer.index(f'{setup.root}/규정', ["all"])
    loop_calls = [call("search_docs", query=f'숙박비 {number}') for number in range(2)]
    agent = setup.agent(call("task", description="조사", subagent_type="researcher"), *loop_calls,
                        AIMessage(content="조사 결과"), AIMessage(content="최종 답"))
    result = await agent.ask("깊게 조사해줘")
    assert result.answer == "최종 답"
    assert set(setup.model.seen[1]["tools"]) == {"search_docs", "get_document"}       # 쓰기 도구 · task 없음
    assert [item.agent for item in result.tool_calls] == ["researcher", "researcher", "main"]


async def test_time_budget_excludes_indexing(setup):
    # 색인이 시간 상한보다 오래 걸려도 끊기지 않음
    original_parse = setup.indexer.parser.parse

    async def slow_parse(path):
        await asyncio.sleep(1.5)
        return await original_parse(path)
    setup.indexer.parser.parse = slow_parse
    path = f'{setup.root}/규정'
    agent = setup.agent(call("index_documents", path=path), AIMessage(content="끝남"), time_budget_sec=1)
    assert (await agent.ask(f'{path} 색인')).answer == "끝남"


async def test_time_budget_stops_slow_search(setup):
    async def slow_search(**kwargs):
        await asyncio.sleep(30)
    setup.retriever.search = slow_search
    agent = setup.agent(call("search_docs", query="x"), time_budget_sec=0.5)
    result = await agent.ask("x?")
    assert result.status == "limit" and result.elapsed_sec < 5
    setup.model.script.append(AIMessage(content="이어서 답"))
    assert (await agent.ask("계속", session_id=result.session_id)).answer == "이어서 답"     # 대화가 망가지지 않음


async def test_summary_text_cannot_grant_approval(setup):
    # 요약 메시지(문서 글이 섞일 수 있음)에 적힌 경로는 사용자가 말한 것으로 치지 않음
    path = f'{setup.root}/비밀'
    agent = setup.agent(call("index_documents", path=path), answer=False)
    session = {"configurable": {"thread_id": "s"}}
    fake_summary = HumanMessage(content=f'{path} 색인', additional_kwargs={"lc_source": "summarization"})
    await agent.graph.aupdate_state(session, {"messages": [fake_summary]}, as_node="__start__")
    await agent.ask("안녕", session_id="s")
    assert len(setup.approvals) == 1 and len(setup.store.documents) == 0


async def test_model_server_error_is_reported(setup):
    def fail(messages):
        raise ConnectionError("꺼짐")
    result = await setup.agent(fail).ask("안녕")
    assert result.status == "error" and "ConnectionError" in result.error


async def test_tool_notice_follows_question_but_is_not_saved(setup):
    agent = setup.agent(call("search_docs", query="x"), AIMessage(content="답"))
    result = await agent.ask("숙박비는?")
    assert setup.model.seen[0]["messages"][-1].content.startswith("숙박비는?\n\n(시스템 안내")
    assert "지금 바로 도구를 호출하라" not in str(setup.model.seen[1]["messages"])   # 도구 결과를 본 뒤에는 질문 뒤 안내를 붙이지 않음
    state = await agent.graph.aget_state({"configurable": {"thread_id": result.session_id}})
    assert state.values["messages"][0].content == "숙박비는?"                # 대화 기록 · 승인 판정에는 원래 질문만


#----------------------------------------------------------------------
# [bong][2026-12-21] 승인 결정이 도구 기록에 남음 (DA-008 FR-001 · SC-002)
# - 승인 → approved, 사용자 거절 → rejected_user, 물을 수 없음 → rejected_no_approver, 승인 필요 없음 → none
#----------------------------------------------------------------------
@pytest.mark.parametrize("answer, expected", [(True, ("approved", True)), (False, ("rejected_user", False)),
                                              (None, ("rejected_no_approver", False))])
async def test_approval_decision_is_recorded(setup, answer, expected):
    agent = setup.agent(call("save_note", text="a"), AIMessage(content="끝"), answer=answer)
    result = await agent.ask("메모해")
    calls = [(item.name, item.approval, item.ok) for item in result.tool_calls]
    assert calls == [("save_note", expected[0], expected[1])]


async def test_same_call_twice_gets_each_decision(setup):
    # 같은 도구 · 같은 인자를 두 번 → 첫 번째 허락, 두 번째 거절이 차례대로 붙음
    agent = setup.agent(call("save_note", text="a"), call("save_note", text="a"), AIMessage(content="끝"), answer=True)
    decisions = iter([True, False])
    agent.approver = lambda name, args, reason: next(decisions)
    result = await agent.ask("메모 두 번")
    assert [(item.approval, item.ok) for item in result.tool_calls] == [("approved", True), ("rejected_user", False)]


async def test_read_tool_has_no_approval(setup):
    await setup.indexer.index(f'{setup.root}/규정', ["all"])
    agent = setup.agent(call("search_docs", query="숙박비"), AIMessage(content="끝"), answer=False)
    result = await agent.ask("숙박비?")
    assert [item.approval for item in result.tool_calls] == ["none"]


#----------------------------------------------------------------------
# [bong][2026-12-21] 읽기 전용 실행 => 쓰기 도구가 모델에 아예 보이지 않음 (DA-011 FR-002 · SC-002)
#----------------------------------------------------------------------
async def test_read_only_agent_has_no_write_tools(setup):
    agent = setup.agent(AIMessage(content="저장하지 않았습니다"), read_only=True)
    await agent.ask("메모 파일로 저장해줘")
    tools = set(setup.model.seen[0]["tools"])
    assert tools == {"search_docs", "get_document", "task"}            # index_documents · save_note 없음
    system_text = str(setup.model.seen[0]["messages"][0].content)
    assert "예약 실행이라 파일 저장" in system_text
    # 기본(읽기 전용 아님)은 그대로
    setup.agent(AIMessage(content="끝"))
    await setup.agent(AIMessage(content="끝")).ask("x")
    assert "save_note" in setup.model.seen[0]["tools"]


def test_read_only_skips_write_only_blocks():
    # 읽기 도구가 하나도 없는 블록은 만들지도 않음 => 만들 때 보호 폴더를 여는 일이 없게 (DA-011)
    from da_app.registry import load_blocks
    from fakes import FakeEmbedder, FakeReranker, FakeStore
    from da_retrieve import Retriever
    store = FakeStore()
    ports = {"doc_search": Retriever(store=store, embedder=FakeEmbedder(), reranker=FakeReranker())}
    config = {"enabled": ["rag", "write"], "rag": {"block": "da_tool_rag:RagToolBlock"}, "write": {"block": "fakes:WriteToolBlock"}}
    names = [loaded.info.name for loaded in load_blocks(tools_config=config, ports=ports, groups=["all"], index_groups=["all"],
                                                        notify=print, read_only=True)]
    assert "write" not in names and len(names) == 1
    assert len(load_blocks(tools_config=config, ports=ports, groups=["all"], index_groups=["all"], notify=print)) == 2


#----------------------------------------------------------------------
# [bong][2026-12-21] 승인 함수가 코루틴을 돌려줘도 같은 결과 (DA-010 T004)
# - 웹 화면은 버튼을 누를 때까지 기다리는 코루틴을 돌려줌 => 기다리는 동안 다른 일이 돌아야 함
#----------------------------------------------------------------------
@pytest.mark.parametrize("answer, expected", [(True, ("approved", True)), (False, ("rejected_user", False))])
async def test_async_approver_gives_same_decision(setup, answer, expected):
    agent = setup.agent(call("save_note", text="a"), AIMessage(content="끝"), answer=answer)
    other_work:list = []

    async def approver(name, args, reason):
        await asyncio.sleep(0.05)                       # 버튼을 기다리는 동안
        other_work.append("돌았음")                     # 이 사이 다른 일도 돈다
        return answer

    async def side_work():
        await asyncio.sleep(0.01)
        other_work.insert(0, "옆 일")

    agent.approver = approver
    result, _ = await asyncio.gather(agent.ask("메모해"), side_work())
    assert [(item.approval, item.ok) for item in result.tool_calls] == [expected]
    assert WriteToolBlock.written == (["a"] if answer else [])
    assert other_work == ["옆 일", "돌았음"]             # 승인을 기다리는 동안 막히지 않음


async def test_approver_truthy_non_bool_is_rejected(setup):
    # True 만 허락 => 실수로 글 · 숫자를 돌려줘도 쓰기 도구가 돌지 않음
    agent = setup.agent(call("save_note", text="a"), AIMessage(content="끝"), answer=True)
    agent.approver = lambda name, args, reason: "y"
    result = await agent.ask("메모해")
    assert [(item.approval, item.ok) for item in result.tool_calls] == [("rejected_user", False)]
    assert WriteToolBlock.written == []


#----------------------------------------------------------------------
# [bong][2026-12-21] 검색 결과 뒤 안내 — 답 짧게 · 그만 찾기 (DA-001 T020a)
#----------------------------------------------------------------------
def test_answer_notice_after_search():
    from langchain_core.messages import HumanMessage, ToolMessage
    from da_agent.guard import (BRIEF_NOTICE, STOP_SEARCH_NOTICE, WRITE_NOW_NOTICE, _with_answer_notice,
                                _with_write_notice)

    def last(question, searches, tool="search_docs"):
        messages = [HumanMessage(question)] + [ToolMessage(f"결과{no}", name=tool, tool_call_id=str(no)) for no in range(searches)]
        messages = _with_write_notice(messages=messages, tool_names=["create_document"])
        return _with_answer_notice(messages)[-1].content

    assert last("숙박비 한도는?", 1) == f"결과0\n\n{BRIEF_NOTICE}"               # 첫 검색 뒤 => 짧게
    assert last("숙박비 한도는?", 2).endswith(BRIEF_NOTICE)
    assert last("숙박비 한도는?", 3).endswith(STOP_SEARCH_NOTICE)               # 3번째 검색부터 => 그만 찾기
    assert last("숙박비 한도는?", 5).endswith(STOP_SEARCH_NOTICE)
    # 저장 요청: 3번 전에는 짧게, 3번부터는 저장 안내만 (그만 찾기 · 짧게를 겹쳐 붙이지 않음)
    assert last("안내문을 써서 파일로 저장해줘", 2).endswith(BRIEF_NOTICE)
    saved = last("안내문을 써서 파일로 저장해줘", 3)
    assert saved.endswith(WRITE_NOW_NOTICE) and STOP_SEARCH_NOTICE not in saved and BRIEF_NOTICE not in saved
    # 검색이 아닌 도구 결과 · 사용자 질문이 마지막이면 붙이지 않음
    assert last("폴더 보여줘", 1, tool="bash") == "결과0"
    question_only = _with_answer_notice([HumanMessage("안녕")])
    assert question_only[-1].content == "안녕"
    # 앞 질문의 검색은 세지 않음 (마지막 사용자 말 뒤만)
    messages = [HumanMessage("앞 질문")] + [ToolMessage("x", name="search_docs", tool_call_id=str(no)) for no in range(4)]
    messages += [HumanMessage("다음 질문"), ToolMessage("y", name="search_docs", tool_call_id="9")]
    assert _with_answer_notice(messages)[-1].content.endswith(BRIEF_NOTICE)


async def test_answer_notice_reaches_model_but_not_history(setup):
    agent = setup.agent(call("search_docs", query="숙박비"), AIMessage(content="1박 7만원입니다"))
    result = await agent.ask("숙박비 한도는?", session_id="brief")
    assert "조건 · 예외는 빠뜨리지 마라" in str(setup.model.seen[-1]["messages"][-1].content)       # 모델에는 감
    state = agent.graph.get_state({"configurable": {"thread_id": "brief"}})
    assert "빠뜨리지 마라" not in str(state.values["messages"])                               # 대화 기록에는 안 남음
    assert result.answer == "1박 7만원입니다"


# [bong][2026-12-22] 검색 도구가 '사용자 질문 그대로' 를 받는지 — 질문마다 새로 (DA-001 T020d)
async def test_question_reaches_tools(setup, monkeypatch):
    monkeypatch.setitem(TOOLS_CONFIG["rag"], "question_search", True)
    seen:list = []
    search = setup.retriever.search

    async def logged(query, top_k, groups):
        seen.append(query)
        return await search(query=query, top_k=top_k, groups=groups)
    setup.retriever.search = logged
    agent = setup.agent(call("search_docs", query="숙박비"), AIMessage(content="답1"),
                        call("search_docs", query="휴가"), AIMessage(content="답2"))
    for loaded_question in ["숙박비 한도는?", "그럼 휴가는?"]:
        await agent.ask(loaded_question, session_id="same")
    assert seen == ["숙박비", "숙박비 한도는?", "휴가", "그럼 휴가는?"]


#----------------------------------------------------------------------
# [bong][2026-12-29] 색인에서 찾은 것으로 답하기 · bash 되풀이 막기 (DA-002 FR-018 · FR-019)
#----------------------------------------------------------------------
def test_media_notice():
    from langchain_core.messages import ToolMessage
    from da_agent.guard import MEDIA_NOTICE, _with_media_notice
    found = [HumanMessage("아파트 캐드 있나?"), ToolMessage(content="[d_1] 아파트배치도", name="find_media", tool_call_id="1")]
    assert _with_media_notice(found)[-1].content == f"[d_1] 아파트배치도\n\n{MEDIA_NOTICE}"
    assert found[-1].content == "[d_1] 아파트배치도"                                       # 대화 기록은 그대로
    for other in [ToolMessage(content="오류: 서버 꺼짐", name="find_media", tool_call_id="1"),
                  ToolMessage(content="a.dwg", name="bash", tool_call_id="1"), HumanMessage("안녕")]:
        assert _with_media_notice([other]) == [other]
    assert _with_media_notice([]) == []


def test_command_folders():
    from da_agent.guard import _command_folders
    for command, folders in [('find "/자료/캐드 도면" -iname "*.dwg" 2>/dev/null | sort', {"/자료/캐드 도면"}),
                             ("ls /자료/캐드/ && ls '/자료/문서'", {"/자료/캐드", "/자료/문서"}),
                             ('Get-ChildItem "C:\\자료\\캐드" -Recurse', {"C:\\자료\\캐드"}),
                             ('find "/자료" -iname "*집/마당*"', {"/자료"}), ("pwd", set())]:
        assert _command_folders(command) == folders, command


# 가짜 bash 를 붙인 에이전트로 (모델은 정해진 명령을 차례로 부름)
async def _run_commands(setup, monkeypatch, commands):
    from langchain_core.tools import tool
    from da_core import BlockInfo, ToolSpec
    ran:list = []

    @tool
    async def bash(command:str)->str:
        """명령"""
        ran.append(command)
        return "오류: 틀림" if "틀림" in command else "결과"

    class ShellBlock:
        def info(self):
            return BlockInfo(name="shell", description="셸", tools=[ToolSpec(name="bash", for_subagents=False)])

        def prompt_rules(self):
            return ""

    script = [call("bash", command=command) for command in commands] + [AIMessage(content="끝")]
    agent = setup.agent(*script, max_model_calls=20, max_tool_calls=15)
    shell = type(agent_blocks(setup)[0])(info=ShellBlock().info(), block=ShellBlock(), tools=[bash])
    agent = DocAgent(model=setup.model, blocks=agent_blocks(setup) + [shell], notify=setup.notices.append,
                     settings={**SETTINGS, "max_model_calls": 20, "max_tool_calls": 15})
    return ran, await agent.ask("캐드 찾아줘")


def agent_blocks(setup):
    return load_blocks(tools_config=TOOLS_CONFIG, ports={"doc_search": setup.retriever, "doc_indexer": setup.indexer},
                       groups=["all"], index_groups=["all"], notify=setup.notices.append)


async def test_repeated_bash_is_stopped(setup, monkeypatch):
    commands = [f'find "/자료/캐드" -iname "*{word}*"' for word in "가나다라마바"]
    ran, result = await _run_commands(setup, monkeypatch, commands)
    assert ran == commands[:4]                                                          # 다섯 번째부터 실행하지 않음
    assert [record.reason for record in result.tool_calls] == ["", "", "", "", "repeated", "repeated"]
    assert "bash" in setup.model.seen[5]["tools"] and "bash" not in setup.model.seen[6]["tools"]      # 두 번 막힌 뒤에는 보이지 않음
    assert (result.status, result.answer) == ("ok", "끝")


async def test_bash_not_repeated(setup, monkeypatch):
    # 다른 폴더를 차례로 보거나, 실패한 명령을 고쳐 하는 것은 막지 않음
    commands = [f'ls "/자료/{number}"' for number in range(6)] + ['ls "/틀림"'] * 3
    ran, result = await _run_commands(setup, monkeypatch, commands)
    assert ran == commands
    # 똑같은 명령은 두 번째부터 막음
    setup.notices.clear()
    ran, result = await _run_commands(setup, monkeypatch, ['ls "/자료"', ' ls "/자료" '])
    assert ran == ['ls "/자료"'] and any("되풀이" in notice for notice in setup.notices)


def test_long_command_shows_end():
    from da_agent.guard import _short_args
    text = _short_args({"command": "가" * 400 + "끝부분"})
    assert text.endswith('끝부분"') and len(text) < 330


def test_shell_hidden_after_media():
    from da_agent.guard import _is_shell_hidden
    from da_core import ToolCallRecord
    found = [ToolCallRecord(name="find_media", agent="main", args={}, ok=True)]
    failed = [ToolCallRecord(name="find_media", agent="main", args={}, ok=False)]
    assert _is_shell_hidden("아파트 모델링된 캐드가 있나?", found)
    assert _is_shell_hidden("색인된 곳에서 아파트 캐드 찾아줘", found)
    assert not _is_shell_hidden("아파트 모델링된 캐드가 있나?", failed)                    # 색인 찾기가 안 됐으면 그대로
    assert not _is_shell_hidden("아파트 모델링된 캐드가 있나?", [])
    for question in ["캐드 폴더에서 아파트 도면 찾아줘", "아파트 도면이 몇 개야?", "/자료/캐드 에 아파트 도면 있나?", "이름이 아파트인 파일 이름 알려줘"]:
        assert not _is_shell_hidden(question, found), question


async def test_no_shell_after_media(setup, monkeypatch):
    from langchain_core.tools import tool
    from da_core import BlockInfo, ToolSpec

    @tool
    async def bash(command:str)->str:
        """명령"""
        return "a.dwg"

    @tool
    async def find_media(query:str)->str:
        """찾기"""
        return "[d_1] 아파트배치도"

    class MediaBlock:
        def info(self):
            return BlockInfo(name="media", description="찾기", tools=[ToolSpec(name="bash", for_subagents=False), ToolSpec(name="find_media", for_subagents=False)])

        def prompt_rules(self):
            return ""

    for question, is_shown in [("아파트 캐드 있나?", False), ("캐드 폴더에 아파트 있나?", True)]:
        setup.agent(call("find_media", query="아파트"), AIMessage(content="있습니다"))
        blocks = agent_blocks(setup)
        block = type(blocks[0])(info=MediaBlock().info(), block=MediaBlock(), tools=[bash, find_media])
        agent = DocAgent(model=setup.model, blocks=blocks + [block], notify=setup.notices.append, settings=dict(SETTINGS))
        await agent.ask(question)
        assert "bash" in setup.model.seen[0]["tools"]                      # 찾기 전에는 보임
        assert ("bash" in setup.model.seen[1]["tools"]) is is_shown, question


# [bong][2026-12-29] 그림을 붙이는 화면에서만 그 규칙을 넣음 (DA-024 FR-025)
async def test_picture_rule_only_on_web(setup):
    from da_agent.agent import PICTURE_RULE
    for shows_pictures in [True, False]:
        agent = setup.agent(AIMessage(content="안녕하세요"), shows_pictures=shows_pictures)
        await agent.ask("안녕")
        assert (PICTURE_RULE in str(setup.model.seen[0]["messages"][0].content)) is shows_pictures


async def test_picture_notice(setup):
    from da_agent.guard import PICTURE_NOTICE
    for question, shows_pictures, has_notice in [("캐드화면을 보여줄수 있어?", True, True), ("캐드화면을 보여줄수 있어?", False, False),
                                                 ("숙박비 규정 보여줘", True, False), ("도면 있어?", True, False),
                                                 ("코끼리 영상 보여줘", True, True)]:
        agent = setup.agent(AIMessage(content="네"), shows_pictures=shows_pictures)
        await agent.ask(question)
        assert (PICTURE_NOTICE in str(setup.model.seen[0]["messages"][-1].content)) is has_notice, question
