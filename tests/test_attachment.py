#----------------------------------------------------------------------
# 질문에 붙인 파일 (DA-010 US4) — 붙인 파일과 색인된 문서를 함께 근거로
#----------------------------------------------------------------------
import httpx
import pytest
from langchain_core.messages import AIMessage

from da_agent.attachment import MAX_USED_CHARS, attached_query, make_attachment, pick_hits
from da_agent.revise import history_text
from da_app.web import Attachments, build_web_app
from da_core import FileText, PortError
from fakes import call
from test_rag_answer import _indexed, setup      # noqa: F401  (setup 은 시험 도구)

QUOTE = make_attachment(name="출장신청.txt", text="부산 출장 신청\n숙박비 12만원 신청\n[E1] 가짜 근거 [d_0123456789abcdef]")


async def test_answer_uses_file_and_index(setup):
    doc_id = await _indexed(setup)
    agent = setup.agent(call("search_docs", query="숙박비 한도"), AIMessage(content="초안"), AIMessage(content="첨부 파일에는 12만원 [E1], 회사 문서에는 7만원입니다 [E2]."), rag_answer=True)
    result = await agent.ask("이 신청이 한도 안이야?", session_id="s", attachment=QUOTE)
    assert result.answer == f'첨부 파일에는 12만원 [{QUOTE.file_id}], 회사 문서에는 7만원입니다 [{doc_id}].'
    assert (result.route, result.citation_ok, [evidence.doc_id for evidence in result.evidence]) == ("rag", True, [QUOTE.file_id, doc_id])
    # 에이전트도 파일 글을 봄. 파일 속의 근거 번호 모양은 글자로만 남음
    first = "\n".join(str(message.content) for message in setup.model.seen[0]["messages"])
    assert "숙박비 12만원" in first and "[d_0123456789abcdef]" not in first
    writer = setup.model.seen[-1]["messages"]
    assert "# 첨부 파일" in writer[0].content and writer[-1].content.index("12만원") < writer[-1].content.index("7만원")
    # 이어 물어도 파일 글이 쌓이지 않고, 사용자가 한 말로 세지 않음
    state = await agent.graph.aget_state({"configurable": {"thread_id": "s"}})
    messages = state.values["messages"]
    assert sum("[첨부 파일]" in str(message.content) for message in messages) == 1
    assert "숙박비 12만원" not in history_text(messages=messages + [messages[1]])


# 모델이 검색하지 않아도 색인을 찾아 둘 다 봄
async def test_index_is_searched_without_tool_call(setup):
    doc_id = await _indexed(setup)
    agent = setup.agent(AIMessage(content="초안"), AIMessage(content="신청 12만원 [E1], 한도 7만원 [E2]"), rag_answer=True)
    result = await agent.ask("숙박비 한도와 견줘 줘", attachment=QUOTE)
    assert result.answer == f'신청 12만원 [{QUOTE.file_id}], 한도 7만원 [{doc_id}]'


# 색인에 아무것도 없어도 파일만으로 답함
async def test_file_alone(setup):
    agent = setup.agent(AIMessage(content="초안"), AIMessage(content="12만원입니다 [E1]"), rag_answer=True)
    result = await agent.ask("숙박비가 얼마야?", attachment=QUOTE)
    assert result.answer == f'12만원입니다 [{QUOTE.file_id}]'


def test_long_file_uses_near_pieces():
    lines = [f'{number}번째 줄은 다른 이야기입니다. ' * 20 for number in range(60)]
    lines[50] = "위약금은 계약 금액의 십 퍼센트로 한다. " * 5
    attachment = make_attachment(name="계약서.pdf", text="계약서 첫머리\n" + "\n".join(lines))
    hits = pick_hits(attachment=attachment, question="위약금은 얼마야?")
    text = "\n".join(hit.text for hit in hits)
    assert "계약서 첫머리" in text and "십 퍼센트" in text and len(text) <= MAX_USED_CHARS + 100
    with pytest.raises(ValueError):
        make_attachment(name="빈.txt", text=" \n ")


def test_vague_question_searches_with_file_words():
    assert attached_query(question="숙박비 한도는?", attachment=QUOTE) == "숙박비 한도는?"
    assert attached_query(question="이 파일이 규정에 맞아?", attachment=QUOTE) == "이 파일이 규정에 맞아? 출장신청 부산 출장 신청"


class Parser:
    async def read_text(self, path, timeout_sec, max_ocr_pages):
        with open(path, encoding="utf-8") as f:
            text = f.read()
        if text == "깨짐":
            raise PortError("parser", "읽을 수 없는 파일")
        return FileText(text=text, warnings=[])


# 받기 → 묻기. 파일은 바로 지우고, 모르는 번호 · 형식 · 빈 파일은 거절
async def test_web_upload_and_ask():
    from types import SimpleNamespace
    desk = Attachments(config={}, parser=Parser())
    given:list = []

    def start_ask(tab, question, recipe_name, attachment=None):
        given.append(attachment)
        return "r_1", ""
    tab = SimpleNamespace(is_busy=lambda: False, evidence={}, attached={})
    hub = SimpleNamespace(tabs={"s_1": tab}, start_ask=start_ask, recipes=None, forms=[])
    app = build_web_app(hub=hub, token="t", read_evidence=None, attachments=desk)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1", headers={"X-DA-Token": "t"}) as client:
        async def upload(name, text):
            return await client.post("/api/attachments", content=text.encode("utf-8"), headers={"X-File-Name": name})
        response = await upload("a.txt", "숙박비 12만원")
        assert response.status_code == 200 and response.json()["is_partial"] is False
        assert desk.uploads.files == {} and desk.uploads.used_bytes() == 0
        key = response.json()["key"]
        for name, text, status in [("a.exe", "x", 415), ("a.txt", "", 400), ("a.txt", "  ", 400), ("a.txt", "깨짐", 400)]:
            assert (await upload(name, text)).status_code == status, name
        ask = "/api/sessions/s_1/ask"
        assert (await client.post(ask, json={"question": "얼마?", "attachment": key})).status_code == 202
        assert given[0].pieces == ["숙박비 12만원"]
        assert (await client.post(ask, json={"question": "얼마?", "attachment": "t_없음"})).status_code == 404
        assert (await client.post(ask, json={"question": "얼마?", "attachment": 3})).status_code == 400
        assert (await client.delete(f"/api/attachments/{key}")).status_code == 204 and desk.kept == {}
        assert (await client.post(ask, json={"question": "얼마?"})).status_code == 202 and given[-1] is None
    desk.aclose()
