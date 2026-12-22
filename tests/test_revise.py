#----------------------------------------------------------------------
# 답 고쳐 쓰기 시험 (DA-001 T020b) — 이미 찾은 근거로 초안 답을 한 번 더 고침
#----------------------------------------------------------------------
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from da_agent.revise import collect_evidence_text, should_revise
from fakes import call
from test_agent import Setup, setup  # noqa: F401  (같은 준비물을 씀)


async def _indexed(setup):
    await setup.indexer.index(f'{setup.root}/규정', ["all"])
    return list(setup.store.documents)[0]


#----------------------------------------------------------------------
# 켜면: 초안 → 고친 답, 대화 기록도 고친 답, 모델 호출 1번 더
#----------------------------------------------------------------------
async def test_revise_replaces_draft(setup):
    doc_id = await _indexed(setup)
    agent = setup.agent(call("search_docs", query="숙박비"), AIMessage(content=f'7만원입니다 [{doc_id}]'),
                        AIMessage(content=f'1박 7만원 한도입니다 [{doc_id}]'), revise_answer=True)
    result = await agent.ask("숙박비 한도는?", session_id="r1")
    assert (result.answer, result.draft_answer, result.revised) == (f'1박 7만원 한도입니다 [{doc_id}]', f'7만원입니다 [{doc_id}]', True)
    assert result.citation_ok is True
    revise_request = setup.model.seen[-1]["messages"]
    assert "[근거]" in revise_request[1].content and "숙박비 한도는 7만원" in revise_request[1].content   # 검색 결과 글이 근거로 감
    assert "[초안 답]" in revise_request[1].content and setup.model.seen[-1]["tools"] == []          # 도구 없이 부름
    assert result.model_calls == 3
    state = await agent.graph.aget_state({"configurable": {"thread_id": "r1"}})
    assert state.values["messages"][-1].content == result.answer          # 다음 질문은 고친 답을 봄


#----------------------------------------------------------------------
# 고친 답을 버리는 경우: 깨진 인용 · 인용 사라짐 · 빈 답
#----------------------------------------------------------------------
async def test_revise_keeps_draft_when_worse(setup):
    doc_id = await _indexed(setup)
    for bad in ["7만원 [d_0000000000000000]", "7만원입니다", ""]:
        agent = setup.agent(call("search_docs", query="숙박비"), AIMessage(content=f'7만원입니다 [{doc_id}]'),
                            AIMessage(content=bad), revise_answer=True)
        result = await agent.ask("숙박비 한도는?")
        assert (result.answer, result.revised, result.citation_ok) == (f'7만원입니다 [{doc_id}]', False, True), bad
    # 지어낸 초안을 '찾지 못함' 으로 고치면 인용이 없어도 받음
    agent = setup.agent(call("search_docs", query="환율"), AIMessage(content=f'기준환율은 매매기준율입니다 [{doc_id}]'),
                        AIMessage(content="문서에서 찾지 못했습니다."), revise_answer=True)
    result = await agent.ask("환율 기준은?")
    assert (result.answer, result.revised, result.citation_ok) == ("문서에서 찾지 못했습니다.", True, None)
    # 인용 없는 초안에 빈 답이 오면 => 빈 답 검사만으로 막아야 함
    agent = setup.agent(call("search_docs", query="숙박비"), AIMessage(content="7만원입니다"),
                        AIMessage(content=""), revise_answer=True)
    result = await agent.ask("숙박비 한도는?")
    assert (result.answer, result.revised) == ("7만원입니다", False)


#----------------------------------------------------------------------
# 고치지 않는 경우: 기본 끔 · '찾지 못함' 초안 · 검색 안 함
#----------------------------------------------------------------------
async def test_revise_skipped(setup):
    doc_id = await _indexed(setup)
    agent = setup.agent(call("search_docs", query="숙박비"), AIMessage(content=f'7만원입니다 [{doc_id}]'))
    result = await agent.ask("숙박비 한도는?")
    assert (result.revised, result.model_calls) == (False, 2)                   # 기본은 끔

    agent = setup.agent(call("search_docs", query="와이파이"), AIMessage(content="문서에서 찾지 못했습니다."),
                        AIMessage(content="지어낸 답"), revise_answer=True)
    result = await agent.ask("와이파이 비밀번호는?")
    assert (result.answer, result.revised) == ("문서에서 찾지 못했습니다.", False)

    agent = setup.agent(AIMessage(content="안녕하세요"), AIMessage(content="지어낸 답"), revise_answer=True)
    result = await agent.ask("안녕")
    assert (result.answer, result.revised) == ("안녕하세요", False)


def test_should_revise_and_collect():
    messages = [HumanMessage("앞"), ToolMessage("앞 결과", name="search_docs", tool_call_id="0"), AIMessage("앞 답"),
                HumanMessage("지금"), ToolMessage("폴더", name="bash", tool_call_id="1"),
                ToolMessage("규정 글", name="search_docs", tool_call_id="2"), ToolMessage("본문", name="get_document", tool_call_id="3")]
    text = collect_evidence_text(messages)
    assert text == "규정 글\n\n---\n\n본문"                              # 지금 질문 뒤의 근거 도구 결과만, 순서대로
    assert should_revise(draft="답", evidence_text=text, tool_names=["search_docs"])
    assert not should_revise(draft="답", evidence_text=text, tool_names=["search_docs", "create_document"])   # 저장한 질문
    assert not should_revise(draft="답", evidence_text=text, tool_names=["mpower_save"])
    assert not should_revise(draft="찾을 수 없습니다", evidence_text=text, tool_names=[])
    assert not should_revise(draft="답", evidence_text="", tool_names=[])
