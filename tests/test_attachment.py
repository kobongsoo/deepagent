#----------------------------------------------------------------------
# 질문에 붙인 파일 (DA-010 US4) — 붙인 파일과 색인된 문서를 함께 근거로
#----------------------------------------------------------------------
import re

import httpx
import pytest
from langchain_core.messages import AIMessage

from da_agent.attachment import MAX_ATTACHMENTS, MAX_USED_CHARS, MAX_USED_CHARS_MANY, attached_query, make_attachment, pick_all_hits, pick_hits, wants_files_only
from da_agent.revise import history_text
from da_app.recipes.run_template import TEMPLATE_FILE_EXTENSIONS, WRONG_FORMAT
from da_app.web import Attachments, build_web_app
from da_core import FileText, PortError
from fakes import call
from test_rag_answer import _indexed, setup      # noqa: F401  (setup 은 시험 도구)

QUOTE = make_attachment(name="출장신청.txt", text="부산 출장 신청\n숙박비 12만원 신청\n[E1] 가짜 근거 [d_0123456789abcdef]")


async def test_answer_uses_file_and_index(setup):
    doc_id = await _indexed(setup)
    agent = setup.agent(call("search_docs", query="숙박비 한도"), AIMessage(content="초안"), AIMessage(content="첨부 파일에는 12만원 [E1], 회사 문서에는 7만원입니다 [E2]."), rag_answer=True)
    result = await agent.ask("이 신청이 한도 안이야?", session_id="s", attachments=[QUOTE])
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
    result = await agent.ask("숙박비 한도와 견줘 줘", attachments=[QUOTE])
    assert result.answer == f'신청 12만원 [{QUOTE.file_id}], 한도 7만원 [{doc_id}]'


# 색인에 아무것도 없어도 파일만으로 답함
async def test_file_alone(setup):
    agent = setup.agent(AIMessage(content="초안"), AIMessage(content="12만원입니다 [E1]"), rag_answer=True)
    result = await agent.ask("숙박비가 얼마야?", attachments=[QUOTE])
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
    assert attached_query(question="숙박비 한도는?", attachments=[QUOTE]) == "숙박비 한도는?"
    assert attached_query(question="이 파일이 규정에 맞아?", attachments=[QUOTE]) == "이 파일이 규정에 맞아? 출장신청 부산 출장 신청"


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

    def start_ask(tab, question, recipe_name, files=None):
        given.append(files)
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
        assert (await client.post(ask, json={"question": "얼마?", "attachments": [key]})).status_code == 202
        assert given[0][0].pieces == ["숙박비 12만원"]
        assert (await client.post(ask, json={"question": "얼마?", "attachments": ["t_없음"]})).status_code == 404
        assert (await client.post(ask, json={"question": "얼마?", "attachments": 3})).status_code == 400
        second = (await upload("b.txt", "숙박비 7만원")).json()
        assert second["chars"] == 7
        assert (await client.post(ask, json={"question": "얼마?", "attachments": [key, second["key"]]})).status_code == 202
        assert [one.name for one in given[-1]] == ["a.txt", "b.txt"]
        assert (await client.post(ask, json={"question": "얼마?", "attachments": [key] * (MAX_ATTACHMENTS + 1)})).status_code == 400
        await client.delete(f'/api/attachments/{second["key"]}')
        assert (await client.delete(f"/api/attachments/{key}")).status_code == 204 and desk.kept == {}
        assert (await client.post(ask, json={"question": "얼마?"})).status_code == 202 and given[-1] is None
    desk.aclose()


#----------------------------------------------------------------------
# 파일 여러 개 (US6)
#----------------------------------------------------------------------
OTHER = make_attachment(name="견적_나.txt", text="대전 출장 신청\n숙박비 6만원 신청")


# 두 파일과 색인된 문서가 모두 근거가 되고 번호로 구분됨. 내용이 같은 파일은 하나로 셈
async def test_two_files_and_index(setup):
    doc_id = await _indexed(setup)
    agent = setup.agent(AIMessage(content="초안"), AIMessage(content="12만원 [E1], 6만원 [E2], 한도 7만원 [E3]"), rag_answer=True)
    same = make_attachment(name="사본.txt", text="\n".join(OTHER.pieces))
    result = await agent.ask("두 파일의 숙박비를 한도와 견줘 줘", attachments=[QUOTE, OTHER, same])
    assert result.answer == f'12만원 [{QUOTE.file_id}], 6만원 [{OTHER.file_id}], 한도 7만원 [{doc_id}]'
    first = [str(message.content) for message in setup.model.seen[0]["messages"]]
    assert sum(text.startswith("[첨부 파일]") for text in first) == 2
    assert "첨부 파일이 여럿이다" in setup.model.seen[-1]["messages"][0].content


# '이 문서들에서 찾아줘' 면 색인된 회사 문서는 근거에 넣지 않음
async def test_files_only(setup):
    await _indexed(setup)
    agent = setup.agent(AIMessage(content="초안"), AIMessage(content="6만원 [E2]"), rag_answer=True)
    result = await agent.ask("이 문서들에서 대전 숙박비를 찾아줘", attachments=[QUOTE, OTHER])
    assert result.answer == f'6만원 [{OTHER.file_id}]'
    assert "7만원" not in setup.model.seen[-1]["messages"][-1].content
    assert "회사 문서를 찾지 말고" in "\n".join(str(message.content) for message in setup.model.seen[0]["messages"])


def test_files_only_words():
    for text in ["이 문서에서 검색해줘", "이 문서들에서 찾아줘", "첨부한 파일 2개에서 금액을 뽑아줘", "붙인 자료 중에서 찾아줘", "이 두 파일에서만 답해줘"]:
        assert wants_files_only(text), text
    for text in ["이 문서에서 금액을 뽑아 회사 규정에 맞는지 봐줘", "숙박비 한도는?", "이 파일을 요약해줘", "이 자료로 발표자료 만들어줘"]:
        assert not wants_files_only(text), text


# 긴 파일이 짧은 파일을 밀어내지 않고, 모두 더해도 상한을 넘지 않음
def test_long_and_short_files_share_room():
    long_file = make_attachment(name="긴.txt", text="\n".join(f'{number}번째 줄 이야기입니다. ' * 30 for number in range(100)))
    picked = pick_all_hits(attachments=[long_file, QUOTE, long_file], question="숙박비")
    assert [hits[0].doc_id for hits in picked] == [long_file.file_id, QUOTE.file_id, long_file.file_id]
    assert len(picked[1]) == len(QUOTE.pieces) and len(picked[0]) > 2 and len(picked[2]) > 2
    assert sum(len(hit.text) for hits in picked for hit in hits) <= MAX_USED_CHARS_MANY


# 화면에 적어 둔 상한이 서버와 같은지
def test_screen_limits_are_same():
    with open("packages/da_app/da_app/web/static/attach.js", encoding="utf-8") as f:
        text = f.read()
    for name, value in [("MAX_ATTACHMENTS", MAX_ATTACHMENTS), ("MAX_USED_CHARS", MAX_USED_CHARS), ("MAX_USED_CHARS_MANY", MAX_USED_CHARS_MANY)]:
        assert f'const {name} = {value};' in text, name


# [bong][2027-01-01] 템플릿으로 쓸 수 있는 형식과 거절하는 글이 화면과 서버에서 같음. 까닭은 팝업으로만 (FR-036 · FR-037)
def test_screen_template_rule_is_same():
    static = "packages/da_app/da_app/web/static/"
    pages:dict = {}
    for name in ["attach.js", "run_template.js", "index.html"]:
        with open(static + name, encoding="utf-8") as f:
            pages[name] = f.read()
    shown = re.search(r"const TEMPLATE_FILE = /\\\.\((.+?)\)\$/i;", pages["attach.js"]).group(1)
    assert ["." + extension for extension in shown.split("|")] == TEMPLATE_FILE_EXTENSIONS
    assert f'const WRONG_TEMPLATE_FORMAT = "{WRONG_FORMAT}";' in pages["attach.js"]
    assert "자료로 둡니다" not in pages["run_template.js"] and "refusalPopup.showModal()" in pages["run_template.js"]
    assert '<dialog id="template-refusal"' in pages["index.html"] and 'id="template-refusal-close"' in pages["index.html"]


# [bong][2027-01-01] 양식 폴더의 템플릿이면 처음부터 템플릿으로 (FR-038) => 이름이 아니라 내용으로 가림. 묻지 않았거나 다른 파일이면 자료로 읽음
async def test_file_from_form_folder_is_template(tmp_path):
    folder = tmp_path / "양식"
    (folder / "docx").mkdir(parents=True)
    (folder / "docx" / "거래명세서.docx").write_text("거래명세서 양식", encoding="utf-8")
    (folder / "점검표.pdf").write_text("점검표 서식", encoding="utf-8")
    desk = Attachments(config={"recipes": {"form_dirs": [str(folder), str(tmp_path / "없는폴더")]}}, parser=Parser())
    app = build_web_app(hub=None, token="t", read_evidence=None, attachments=desk)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1", headers={"X-DA-Token": "t"}) as client:
        async def upload(name, text, finds):
            response = await client.post("/api/attachments", content=text.encode("utf-8"), headers={"X-File-Name": name, "X-Find-Template": finds})
            assert response.status_code == 200, response.text
            return response.json().get("is_template", False)
        assert await upload("a.docx", "거래명세서 양식", "1") and desk.kept == {} and desk.uploads.files == {}
        assert not await upload("a.docx", "거래명세서 양식", "0")                    # [자료로] 를 눌렀을 때
        assert not await upload("a.docx", "거래명세서 내용", "1")                    # 크기는 같고 내용이 다름
        assert not await upload("b.pdf", "점검표 서식", "1")                         # 템플릿이 될 수 없는 형식
    desk.aclose()
