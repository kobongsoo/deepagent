#----------------------------------------------------------------------
# RAG 답 전용 단계 시험 (DA-001 T020h · T020i) — 가짜 모델 · 가짜 검색으로
#----------------------------------------------------------------------
import pytest
from langchain_core.messages import AIMessage, AIMessageChunk, HumanMessage
from langchain_core.outputs import ChatGenerationChunk

from da_agent.chat_model import CuttableChatOpenAI, is_draft_cut
from da_agent.rag_answer import UNGROUNDED_NOTE, _restore_citations, is_rag_only
from da_agent.revise import history_text
from da_core import BlockContext, RunScope, SearchHit, SearchResult
from da_tool_rag import RagToolBlock
from fakes import call
from test_agent import setup                                # noqa: F401  (같은 준비를 씀)
from test_fill import FakeSearch, _chunk


async def _indexed(setup):
    await setup.indexer.index(f'{setup.root}/규정', ["all"])
    return list(setup.store.documents)[0]


async def test_rag_answer_replaces_draft(setup):
    doc_id = await _indexed(setup)
    script = [call("search_docs", query="숙박비 한도"), AIMessage(content=f'초안 [{doc_id}]'), AIMessage(content="7만원입니다 [E1].")]
    agent = setup.agent(*script, rag_answer=True)
    result = await agent.ask("숙박비 한도는?", session_id="s")
    assert (result.answer, result.route, result.citation_ok) == (f'7만원입니다 [{doc_id}].', "rag", True)
    assert (result.draft_answer, result.model_calls, result.revised) == (f'초안 [{doc_id}]', 3, False)
    # 전용 호출 : 도구 없음 · 근거 뒤에 질문
    seen = setup.model.seen[-1]
    request = seen["messages"][-1].content
    assert seen["tools"] == [] and request.index("숙박비 한도는 7만원") < request.index("[질문]") and request.endswith("숙박비 한도는?")
    # 다음 질문은 새 답을 봄
    state = await agent.graph.aget_state({"configurable": {"thread_id": "s"}})
    assert state.values["messages"][-1].content == result.answer
    # 끄면(코드 기본값) 에이전트의 답 그대로
    result = await setup.agent(*script[:0], call("search_docs", query="숙박비"), AIMessage(content="초안")).ask("숙박비?")
    assert (result.answer, result.route, result.model_calls) == ("초안", "agent", 2)


@pytest.mark.parametrize("written", ["", "인용 없는 답", "7만원 [E9]", "문서에서 찾지 못했습니다."])
async def test_rag_answer_keeps_cited_draft(setup, written):
    doc_id = await _indexed(setup)
    agent = setup.agent(call("search_docs", query="숙박비"), AIMessage(content=f'초안 [{doc_id}]'), AIMessage(content=written),
                        rag_answer=True)
    result = await agent.ask("숙박비 한도는?")
    assert (result.answer, result.route) == (f'초안 [{doc_id}]', "agent")


async def test_not_found_replaces_uncited_draft(setup):
    await _indexed(setup)
    agent = setup.agent(call("search_docs", query="환율"), AIMessage(content="지어낸 환율"),
                        AIMessage(content="문서에서 찾지 못했습니다."), AIMessage(content="예"), rag_answer=True)
    result = await agent.ask("환율은?")
    assert (result.answer, result.route) == ("문서에서 찾지 못했습니다.", "rag")
    # 글을 지어 달라는 말이면 지은 글을 그대로 둠
    agent = setup.agent(call("search_docs", query="건배사"), AIMessage(content="함께 가면 멀리 갑니다!"),
                        AIMessage(content="문서에서 찾지 못했습니다."), AIMessage(content="아니요"), rag_answer=True)
    result = await agent.ask("건배사 하나 추천해 줄래?")
    assert (result.answer, result.route) == ("함께 가면 멀리 갑니다!", "agent")


async def test_cut_or_failed_writer_keeps_draft(setup):
    doc_id = await _indexed(setup)

    def broken(messages):
        raise RuntimeError("끊김")
    cut = AIMessage(content="7만원 [E1]", response_metadata={"finish_reason": "length"})
    for bad in (cut, broken):
        agent = setup.agent(call("search_docs", query="숙박비"), AIMessage(content=f'초안 [{doc_id}]'), bad, rag_answer=True)
        result = await agent.ask("숙박비 한도는?")
        assert (result.status, result.answer, result.route) == ("ok", f'초안 [{doc_id}]', "agent")


async def test_other_tools_stay_with_agent(setup):
    await _indexed(setup)
    agent = setup.agent(call("search_docs", query="숙박비"), call("save_note", text="x"), AIMessage(content="저장했습니다"),
                        answer=True, rag_answer=True, search_first=True)
    result = await agent.ask("숙박비 찾아 적어 둬")
    assert (result.answer, result.route, result.model_calls) == ("저장했습니다", "agent", 3)


async def test_search_first(setup):
    doc_id = await _indexed(setup)
    # 찾아볼 질문이면 찾은 뒤 답 전용 단계로
    agent = setup.agent(AIMessage(content="추측한 답"), AIMessage(content="예"), AIMessage(content="7만원 [E1]"),
                        rag_answer=True, search_first=True)
    result = await agent.ask("숙박비 한도는?")
    assert (result.answer, result.route, result.citation_ok) == (f'7만원 [{doc_id}]', "rag_after_check", True)
    # 인사면 검색하지 않음, 찾아도 답이 없으면 원래 답, 끄면 묻지도 않음
    agent = setup.agent(AIMessage(content="안녕하세요"), AIMessage(content="아니요"), rag_answer=True, search_first=True)
    result = await agent.ask("안녕")
    assert (result.answer, result.model_calls) == ("안녕하세요", 2)
    agent = setup.agent(AIMessage(content="원래 답"), AIMessage(content="예"), AIMessage(content="문서에서 찾지 못했습니다."),
                        rag_answer=True, search_first=True)
    result = await agent.ask("숙박비는?")
    assert (result.answer, result.route) == (f'원래 답\n\n{UNGROUNDED_NOTE}', "agent")
    result = await setup.agent(AIMessage(content="추측한 답"), rag_answer=True).ask("숙박비는?")
    assert (result.answer, result.model_calls) == ("추측한 답", 1)


def test_route_rule():
    hits = [SearchHit(chunk_id="a", doc_id="d_a")]
    assert is_rag_only("동호회 새로 만들려면?", ["search_docs", "get_document"], hits)
    assert not is_rag_only("찾아서 안내문 만들어 줘", ["search_docs"], hits)
    assert is_rag_only("개인정보 파일은 어디에 저장해야 해?", ["search_docs"], hits)
    assert is_rag_only("공유 폴더에 저장한 문서는 얼마나 보관돼?", ["search_docs"], hits)
    for request in ("내용을 저장해줘", "찾아서 메모로 저장하고 알려줘", "보고서.md 로 저장", "표로 만들어 주세요", "숙박비 찾아 적어 둬"):
        assert not is_rag_only(request, ["search_docs"], hits), request
    assert not is_rag_only("한도는?", ["search_docs", "run_bash"], hits)
    assert not is_rag_only("한도는?", [], hits) and not is_rag_only("한도는?", ["search_docs"], [])


def test_citations_and_history():
    docs = {"E1": "d_a", "E2": "d_a", "E3": "d_b"}
    assert _restore_citations("가 [E1][E2]. 나 [E1, E3]. 다 [E9]", docs) == "가 [d_a]. 나 [d_a][d_b]. 다 "
    assert _restore_citations("가 (E3). 나 (E1, E2). 오류 (E99)", docs) == "가 [d_b]. 나 [d_a]. 오류 (E99)"
    messages = [HumanMessage(content="첫"), AIMessage(content="문서에서 찾지 못했습니다."), HumanMessage(content="둘")]
    assert "찾지 못" in history_text(messages) and history_text(messages, skip_not_found=True) == "사용자: 첫"


async def test_answer_hits_fill():
    block = RagToolBlock()
    search = FakeSearch({"질문": SearchResult(hits=[_chunk(5, doc="d_b")])})

    async def run(hits, **settings):
        block.build_tools(BlockContext(settings=settings, ports={"doc_search": search}, groups=["all"]))
        scope = RunScope()
        scope.add_hits(hits)
        return await block.answer_hits(scope=scope, query="질문"), scope
    # 기본 : 찾은 조각 그대로, 다시 찾지 않음 / 조각이 없으면 질문으로 찾음
    hits, _ = await run([_chunk(1), _chunk(1)])
    assert len(hits) == 1 and search.queries == []
    hits, scope = await run([])
    assert [hit.doc_id for hit in hits] == ["d_b"] and scope.evidence[0].doc_id == "d_b"
    # 채우기 : 질문 검색을 합치고 넓힘
    hits, _ = await run([_chunk(1)], answer_question_search=True, answer_expand_max_tokens=1200)
    assert [hit.doc_id for hit in hits] == ["d_a", "d_b"] and search.expand_args[0] == 1200 and "넓힘" in hits[0].text


#----------------------------------------------------------------------
# 버려질 첫 답 끊기 (T020j)
#----------------------------------------------------------------------
LONG = "초안입니다. " * 30


async def test_draft_is_cut_and_replaced(setup):
    doc_id = await _indexed(setup)
    agent = setup.agent(call("search_docs", query="숙박비"), AIMessage(content=LONG), AIMessage(content="7만원 [E1]"),
                        rag_answer=True, cut_draft=True)
    result = await agent.ask("숙박비 한도는?", session_id="c")
    assert (result.answer, result.route, result.draft_answer, result.model_calls) == (f'7만원 [{doc_id}]', "rag", "", 3)
    state = await agent.graph.aget_state({"configurable": {"thread_id": "c"}})
    assert state.values["messages"][-1].content == result.answer             # 끊긴 글이 대화에 남지 않음


async def test_cut_draft_is_finished_when_writer_fails(setup):
    doc_id = await _indexed(setup)
    full = LONG + f'[{doc_id}]'

    def broken(messages):
        raise RuntimeError("끊김")
    # 답 전용 단계가 인용 없이 · 찾지 못함 · 오류 => 끊은 답을 마저 써서 냄
    for bad in (AIMessage(content="인용 없음"), AIMessage(content="문서에서 찾지 못했습니다."), broken):
        agent = setup.agent(call("search_docs", query="숙박비"), AIMessage(content=LONG), bad, AIMessage(content=full),
                            rag_answer=True, cut_draft=True)
        result = await agent.ask("숙박비 한도는?", session_id="f")
        assert (result.status, result.answer, result.route, result.draft_answer) == ("ok", full, "agent", "")
        state = await agent.graph.aget_state({"configurable": {"thread_id": "f"}})
        assert state.values["messages"][-1].content == full
    # 마저 쓰다가 도구를 부르려 하면 도구를 빼고 한 번 더
    agent = setup.agent(call("search_docs", query="숙박비"), AIMessage(content=LONG), AIMessage(content="인용 없음"),
                        call("search_docs", query="다시"), AIMessage(content=full), rag_answer=True, cut_draft=True)
    assert (await agent.ask("숙박비 한도는?")).answer == full and setup.model.seen[-1]["tools"] == []
    # 마저 쓰기까지 실패하면 끊긴 글을 답으로 내지 않고 오류로 알림
    agent = setup.agent(call("search_docs", query="숙박비"), AIMessage(content=LONG), broken, broken,
                        rag_answer=True, cut_draft=True)
    result = await agent.ask("숙박비 한도는?")
    assert (result.status, result.answer) == ("error", "")
    state = await agent.graph.aget_state({"configurable": {"thread_id": result.session_id}})
    assert "초안입니다" not in str(state.values["messages"])
    # 도구 상한에 걸린 질문은 답 전용 단계로 가지 않으므로 끊지도 않음
    calls = [call("search_docs", query=f'숙박비 {no}') for no in range(4)]
    agent = setup.agent(*calls, AIMessage(content=LONG), rag_answer=True, cut_draft=True)
    result = await agent.ask("숙박비 한도는?")
    assert (result.status, result.answer) == ("limit", LONG.strip())


async def test_draft_is_not_cut_elsewhere(setup):
    await _indexed(setup)
    # 저장을 시킨 말 · 도구를 안 쓴 답 · 다른 도구도 쓴 답 · 답 전용 단계를 끈 때 => 끊지 않음
    cases = [("숙박비 찾아서 저장해줘", [call("search_docs", query="숙박비")], True), ("안녕", [], True),
             ("숙박비 적어 둬", [call("search_docs", query="숙박비"), call("save_note", text="x")], True),
             ("숙박비 한도는?", [call("search_docs", query="숙박비")], False)]
    for question, calls, rag_answer in cases:
        agent = setup.agent(*calls, AIMessage(content=LONG), answer=True, rag_answer=rag_answer, cut_draft=True)
        assert (await agent.ask(question)).answer == LONG.strip(), question


#----------------------------------------------------------------------
# 진짜 모델 클래스의 끊기 : 가짜 조각으로
#----------------------------------------------------------------------
async def test_cuttable_model_stops_only_on_long_text(monkeypatch):
    sent, closed = [], []

    def stream_of(pieces):
        async def stream(self, messages, stop=None, stream_usage=None, **kwargs):
            sent.clear()
            try:
                for piece in pieces:
                    sent.append(piece)
                    yield ChatGenerationChunk(message=piece)
            finally:
                closed.append(True)
        return stream

    async def ask(pieces):
        monkeypatch.setattr(CuttableChatOpenAI, "_astream", stream_of(pieces))
        model = CuttableChatOpenAI(base_url="http://fake/v1", model="m", api_key="x")
        return await model.ainvoke([HumanMessage(content="질문")], cut_text_chars=10)
    text = [AIMessageChunk(content="가나다라") for _ in range(9)]
    message = await ask(text)
    assert is_draft_cut(message) and len(sent) == 3 and closed                 # 10자를 넘은 셋째 조각에서 멈춤
    # 짧은 한마디 뒤 도구 호출, 도구 호출 뒤 긴 글, 짧은 답 => 끊지 않음
    tool = AIMessageChunk(content="", tool_call_chunks=[{"name": "search_docs", "args": '{"query": "여비"}', "id": "c1", "index": 0}])
    message = await ask([text[0], tool] + text)
    assert not is_draft_cut(message) and message.tool_calls[0]["args"] == {"query": "여비"} and len(sent) == 11
    message = await ask(text[:2])
    assert not is_draft_cut(message) and message.content == "가나다라가나다라"
