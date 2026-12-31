#----------------------------------------------------------------------
# 워드 양식의 칸 채우기 시험 (DA-044 US3)
# - 칸 밖이 원본과 같은지, 쪼개진 칸 · 표 · 머리말 · 글상자, 여러 줄, 받지 않는 파일, 저장 도구 · 정책
#----------------------------------------------------------------------
import asyncio
import io
import re
import zipfile
from types import SimpleNamespace

import pytest
from docx import Document

from da_core import ConfigError
from da_core.arg_policy import ArgConstraint, check_constraint
from da_tool_document.create_block import CreateToolBlock
from da_tool_document.docx_template import DocxTemplate
from da_tool_document.office_parts import ContentError
from da_tool_document.template_store import TemplateStore
from docx_samples import edit_part, report_form, simple_form
from hwpx_samples import official_letter

BODY = "word/document.xml"


def parts(data):
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        return {name: archive.read(name) for name in archive.namelist()}


def body_lines(data):
    return [paragraph.text for paragraph in Document(io.BytesIO(data)).paragraphs]


def change_body(data, old, new):
    def change(xml):
        assert old in xml
        return xml.replace(old, new, 1)
    return edit_part(data, BODY, change)


def test_fields_from_body_then_header_and_footer():
    assert DocxTemplate(report_form()).fields == ["제목", "기간", "결과", "확인", "담당자", "문서번호"]


def test_fill_everywhere():
    values = {"제목": "부산 <출장> & 점검", "기간": "3일\t이틀", "결과": "첫째\n둘째", "확인": "완료", "문서번호": "가-1", "담당자": "김대리"}
    data = DocxTemplate(report_form()).fill(values)
    document = Document(io.BytesIO(data))
    assert body_lines(data)[0] == "부산 <출장> & 점검 보고"
    assert document.tables[0].cell(0, 1).text == "3일\t이틀" and document.tables[0].cell(1, 1).text == "바꾸지 않는 글 & <표시>"
    assert document.sections[0].header.paragraphs[0].text == "문서번호 가-1"
    assert document.sections[0].footer.paragraphs[0].text == "담당 김대리 · 대외 제공 금지"
    assert parts(data)[BODY].decode().count("확인: 완료") == 2          # 글상자는 같은 글이 두 벌
    assert not any(b"{{" in content for name, content in parts(data).items() if name.endswith(".xml"))


# 둘째 줄은 같은 모양의 새 문단 => 쪽 나누기는 첫 문단에만
def test_more_lines_keep_paragraph_and_letter_shape():
    data = DocxTemplate(report_form()).fill({"결과": "첫째\n둘째\n셋째"})
    found = [paragraph for paragraph in Document(io.BytesIO(data)).paragraphs if paragraph.text in ["첫째", "둘째", "셋째"]]
    assert [paragraph.text for paragraph in found] == ["첫째", "둘째", "셋째"]
    assert all(paragraph.style.name == "List Bullet" and paragraph.runs[0].italic for paragraph in found)
    assert [paragraph.paragraph_format.page_break_before for paragraph in found] == [True, None, None]


# 다른 글과 함께 있는 칸은 그 자리에서 줄바꿈
def test_more_lines_beside_other_text_use_line_break():
    data = DocxTemplate(simple_form(["비고: {{비고}} 이상"])).fill({"비고": "하나\n둘"})
    assert body_lines(data) == ["비고: 하나\n둘 이상"]


# 구역을 나누는 문단은 베끼지 않는다
def test_section_paragraph_is_not_copied():
    form = change_body(simple_form(["{{가}}"]), "<w:p><w:r>", "<w:p><w:pPr><w:sectPr/></w:pPr><w:r>")
    xml = parts(DocxTemplate(form).fill({"가": "하나\n둘"}))[BODY].decode()
    assert xml.count("<w:sectPr") == parts(form)[BODY].decode().count("<w:sectPr") and "<w:br/>" in xml


# 칸이 없는 파일 · 문단은 원본과 한 글자도 다르지 않다
def test_everything_outside_fields_is_unchanged():
    form = report_form()
    template = DocxTemplate(form)
    before, after = parts(form), parts(template.fill({name: "값\n둘째" for name in template.fields}))
    assert list(before) == list(after)
    touched = [name for name in before if before[name] != after[name]]
    assert all(b"{{" in before[name] for name in touched)
    position = 0
    result = after[BODY].decode()
    for piece in re.split(r"(?=<w:p[ >])", before[BODY].decode()):
        if "{{" in piece or "}}" in piece:
            continue
        found = result.find(piece, position)
        assert found >= 0, piece[:80]
        position = found + len(piece)


# 채우지 않은 칸은 빈칸 · 앞뒤 빈칸은 남음 · 값 속의 칸 표시는 다시 채우지 않음
def test_empty_space_and_marker_in_value():
    data = DocxTemplate(simple_form(["{{가}}{{나}}{{다}}"])).fill({"가": " 앞 ", "다": "{{가}}"})
    assert body_lines(data) == [" 앞 {{가}}"]


# 값은 글자로만 들어감 (필드 · 표시가 되지 않음)
def test_value_is_only_text():
    data = DocxTemplate(simple_form(["{{가}}"])).fill({"가": '</w:t><w:fldSimple w:instr="INCLUDETEXT"/> =1+1'})
    assert "<w:fldSimple" not in parts(data)[BODY].decode()
    assert body_lines(data) == ['</w:t><w:fldSimple w:instr="INCLUDETEXT"/> =1+1']
    with pytest.raises(ValueError):
        DocxTemplate(simple_form(["{{가}}"])).fill({"가": "\x01"})


@pytest.mark.parametrize("make, text", [
    (lambda: b"\xd0\xcf\x11\xe0" + b"0" * 100, ".docx 로 다시 저장"),
    (lambda: b"abc", "깨졌습니다"),
    (lambda: simple_form(["칸 없음"]), "칸 표시가 없습니다"),
    (lambda: edit_part(simple_form(["{{가}}"]), "word/vbaProject.bin", lambda text: "x"), "매크로"),
    (lambda: edit_part(simple_form(["{{가}}"]), "[Content_Types].xml", lambda text: text.replace("document.main+xml", "template.main+xml")), ".dotx"),
    (lambda: change_body(simple_form(["{{가}}"]), "<w:r><w:t>{{가}}</w:t></w:r>", '<w:ins w:id="1"><w:r><w:t>{{가}}</w:t></w:r></w:ins>'), "변경 내용 추적"),
    (lambda: change_body(simple_form(["{{가}}"]), "{{가}}</w:t></w:r>",
                         '{{</w:t></w:r><w:del w:id="1"><w:r><w:delText>옛글</w:delText></w:r></w:del><w:r><w:t>가}}</w:t></w:r>'), "변경 내용 추적"),
    (lambda: change_body(simple_form(["{{가}}"]), "</w:body>", ""), "맞지 않습니다"),
])
def test_refused_files(make, text):
    with pytest.raises(ContentError, match=re.escape(text)):
        DocxTemplate(make())


def test_notices():
    form = edit_part(simple_form(["{{가}}"]), "word/comments.xml", lambda text: "<x/>")
    assert any("메모" in notice for notice in DocxTemplate(form).notices)


#----------------------------------------------------------------------
# 저장 도구와 정책
#----------------------------------------------------------------------
@pytest.fixture
def forms(tmp_path):
    (tmp_path / "보고.docx").write_bytes(report_form())
    (tmp_path / "공문.hwpx").write_bytes(official_letter())
    return {"보고": {"file": str(tmp_path / "보고.docx"), "required": ["제목"]}, "공문": {"file": str(tmp_path / "공문.hwpx")}}


def make_block(tmp_path, templates, extensions=(".md", ".docx", ".hwpx")):
    block = CreateToolBlock()
    settings = {"output_dir": str(tmp_path / "저장"), "extensions": list(extensions), "templates": templates}
    tools = block.build_tools(SimpleNamespace(settings=settings, notify=lambda text: None))
    return block, tools[0]


def test_saved_in_the_format_of_the_form(tmp_path, forms):
    block, tool = make_block(tmp_path, forms)
    text = asyncio.run(tool.ainvoke({"file_name": "점검", "content": "## 제목\n점검", "template": "보고"}))
    assert "점검.docx" in text and body_lines((tmp_path / "저장" / "점검.docx").read_bytes())[0] == "점검 보고"
    assert "점검.hwpx" in asyncio.run(tool.ainvoke({"file_name": "점검", "content": "## 제목\n점검", "template": "공문"}))
    assert "오류" in asyncio.run(tool.ainvoke({"file_name": "다른.hwpx", "content": "## 제목\n점검", "template": "보고"}))
    assert "양식이 없습니다" in asyncio.run(tool.ainvoke({"file_name": "다른", "content": "## 제목\n점검", "template": "없는것"}))
    assert "제목 칸이 비어" in asyncio.run(tool.ainvoke({"file_name": "빈것", "content": "## 기간\n3일", "template": "보고"}))
    assert "양식과 같은 형식(.hwpx · .docx)" in tool.description and "보고 (워드 .docx)" in tool.description


# 한글 양식만 있으면 도구 설명이 예전과 같음
def test_description_is_same_with_only_hwpx(tmp_path, forms):
    _, tool = make_block(tmp_path, {"공문": forms["공문"]})
    assert "양식을 쓰면 파일은 .hwpx 이고, content 는" in tool.description and "워드 .docx" not in tool.description


def test_extension_must_be_allowed(tmp_path, forms):
    with pytest.raises(ConfigError, match="docx"):
        make_block(tmp_path, forms, extensions=[".hwpx"])


# .docx 를 막은 정책을 워드 양식이 지나가지 못함
def test_policy_sees_real_format_of_the_form():
    constraint = ArgConstraint(tool="create_document", extensions=[".hwpx"], default_extension=".md",
                               template_extensions={"보고": ".docx", "공문": ".hwpx"})
    def allowed(template):
        return check_constraint(constraint=constraint, args={"file_name": "점검", "content": "글", "template": template}).is_allowed
    assert [allowed("공문"), allowed("보고"), allowed("모르는 것")] == [True, False, False]


def test_policy_reads_formats_from_config(tmp_path, monkeypatch):
    from da_app import policy
    constraint = ArgConstraint(tool="create_document", extensions=[".hwpx"])
    monkeypatch.setattr(policy, "policy_report", lambda config: SimpleNamespace(arg_constraints={"create_document": constraint}))
    config = {"tools": {"enabled": ["create"], "create": {"block": "da_tool_document:CreateToolBlock", "templates": {"보고": {"file": "a/보고.DOCX"}}}}}
    assert policy.arg_constraints(config)["create_document"].template_extensions == {"보고": ".docx"}
