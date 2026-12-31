#----------------------------------------------------------------------
# 표로 된 빈 양식 채우기 (DA-044 US9) — 칸 찾기 · 표 · 고르기 · 되돌리기
# - 양식은 여기서 지어 만든다 (실제 양식은 저장소에 담지 않음)
#----------------------------------------------------------------------
import asyncio

import pytest
from docx import Document

from da_app.recipes.maker.blank_form import read_blank_form
from da_app.recipes.maker.template import Outline, OutlineItem
from da_app.recipes.maker.write import with_fixed_lines
from da_app.web.run_template import RunTemplates
from da_tool_document.form_layout import FormLayout
from da_tool_document.form_source import FormSource
from da_tool_document.hwpx_file import markdown_to_hwpx
from da_tool_document.office_parts import ContentError
from da_tool_document.template_store import TemplateStore
from docx_samples import to_bytes
from maker_fakes import maker_config

HEAD_ROWS = [["교육명", "", "강사", ""], ["교육 일시", "20  .  .  .", "교육 구분", "☐집합    ☐온라인"], ["작성일", "2020년 1월 2일", "건명", ""]]
TODO_ROWS = [["No", "할 일", "담당"], ["1", "", ""], ["2", "", ""]]
MONEY_ROWS = [["구분", "금액"], ["공급가액", ""], ["부가세", ""]]
FIELDS = ["교육명", "강사", "교육 일시", "교육 구분", "작성일", "건명", "교육 내용", "후속 조치", "비용", "작성자"]


def add_table(document, rows):
    table = document.add_table(rows=len(rows), cols=len(rows[0]), style="Table Grid")
    for row, texts in zip(table.rows, rows):
        for cell, text in zip(row.cells, texts):
            if text != "":
                cell.text = text
    return table


# 결재 칸이 있는 교육 결과보고서
def training_docx()->bytes:
    document = Document()
    approval = add_table(document, [["교육 결과보고서", "결재", "담당", "부장"], ["", "", "", ""]])
    approval.cell(0, 0).merge(approval.cell(1, 0))
    approval.cell(0, 1).merge(approval.cell(1, 1))
    add_table(document, HEAD_ROWS)
    document.add_paragraph("▌ 교육 내용")
    add_table(document, [[""]])
    document.add_paragraph("2. 후속 조치")
    add_table(document, TODO_ROWS)
    document.add_paragraph("3. 비용")
    add_table(document, MONEY_ROWS)
    document.add_paragraph("작성자:           (인)")
    return to_bytes(document)


def training_hwpx()->bytes:
    def table(rows):
        lines = ["| " + " | ".join(row) + " |" for row in rows]
        return "\n".join([lines[0], "|" + "---|" * len(rows[0])] + lines[1:])
    return markdown_to_hwpx("\n\n".join([table(HEAD_ROWS), "▌ 교육 내용", table([["교육 내용", ""]]), "2. 후속 조치", table(TODO_ROWS), "3. 비용", table(MONEY_ROWS), "작성자:           (인)"]))


def lines_of(data, extension)->list:
    return [paragraph.text for paragraph in FormSource(data=data, extension=extension).paragraphs]


def store_of(tmp_path, form, extension)->TemplateStore:
    path = tmp_path / ("양식" + extension)
    path.write_bytes(form.data)
    store = TemplateStore({"양식": {"file": str(path), "layout": form.layout}})
    assert store.problems == []
    return store


ANSWER = """## 교육명
정보보안 교육
## 교육 구분
온라인
## 교육 내용
암호 만들기
- 길게 쓰기
## 후속 조치
| 할 일 | 담당 |
|---|---|
| 교재 보완 | 교육팀 |
## 비용
| 구분 | 금액 |
|---|---|
| 부가세 | 7,000원 |
## 작성자
홍길동"""


@pytest.mark.parametrize("extension, data", [(".docx", training_docx()), (".hwpx", training_hwpx())])
def test_blank_form_is_filled(tmp_path, extension, data):
    form = read_blank_form(data=data, extension=extension)
    assert form.fields == FIELDS
    store = store_of(tmp_path, form, extension)
    assert "후속 조치(표)" in store.lines()[0] and "교육 구분(고르기)" in store.lines()[0] and "표1" not in store.lines()[0]
    filled = store.fill(name="양식", text=ANSWER)
    assert filled.empty_fields == ["강사", "교육 일시", "작성일", "건명"]
    before, after = lines_of(data, extension), lines_of(filled.data, extension)
    text = "\n".join(after)
    for wanted in ["정보보안 교육", "☐집합    ☑온라인", "• 길게 쓰기", "교재 보완", "7,000원"]:
        assert wanted in text, wanted
    assert after[-1].startswith("작성자: 홍길동") and after[-1].endswith("(인)")
    # 비운 칸은 원래 모양, 양식을 만든 날짜는 남지 않음, 결재 칸은 그대로
    assert "20  .  .  ." in after and "2020년 1월 2일" not in text and "{{" not in text
    assert after[after.index("공급가액") + 1] == "" and after[after.index("부가세") + 1] == "7,000원"
    if extension == ".docx":
        assert after[:8] == before[:8]


def test_wrong_table_and_choice_are_told(tmp_path):
    store = store_of(tmp_path, read_blank_form(data=training_docx(), extension=".docx"), ".docx")
    head = "## 후속 조치\n| 할 일 | 담당 |\n|---|---|\n"
    for text, reason in [("## 교육 구분\n야외", "집합, 온라인"), ("## 후속 조치\n교재 보완", "표 하나로"), ("## 후속 조치\n| 기한 |\n|---|\n| 내일 |", "없는 열"),
                         (head + "| 가 | 나 |\n" * 3, "2줄까지"), ("## 비용\n| 구분 | 금액 |\n|---|---|\n| 할인 | 1원 |", "공급가액, 부가세")]:
        with pytest.raises(ContentError, match=reason):
            store.fill(name="양식", text=text)


def test_choice_spellings():
    layout = FormLayout.load({"fields": ["구분"], "choices": {"구분": {"집합": "가1", "온라인": "가2", "1등급(전체, 중단)": "가3"}}}, markers=["가1", "가2", "가3"])
    for text, marks in [("☑ 집합", ["가1"]), ("- 집합\n- 온라인", ["가1", "가2"]), ("☑집합 ☐온라인", ["가1"]), ("1등급(전체, 중단)", ["가3"]), ("", [])]:
        assert list(layout.split(name="구분", text=text)) == marks, text
    with pytest.raises(ContentError):
        FormLayout.load({"fields": ["없는칸"]}, markers=["가1"])


# 내용이 찬 문서 · 이름이나 금액이 그대로 남을 문서는 빈 양식이 아님 => 옛 내용을 지우는 길로
def test_written_document_is_not_blank():
    document = Document()
    add_table(document, [["교육명", "보안 교육"], ["강사", "김철수"], ["장소", "본사 3층"], ["비고", ""]])
    assert read_blank_form(data=to_bytes(document), extension=".docx") is None
    document = Document()
    add_table(document, [["교육명", ""], ["강사", ""], ["장소", ""]])
    document.add_paragraph("지난 교육은 2024년 3월 5일에 김철수 부장이 진행했고 3,500,000원을 썼습니다.")
    assert read_blank_form(data=to_bytes(document), extension=".docx") is None
    assert read_blank_form(data=b"zip", extension=".docx") is None


def test_steps_tell_table_and_choice():
    form = read_blank_form(data=training_docx(), extension=".docx")
    outline = Outline(source="upload", kind="form", items=[OutlineItem(name=name) for name in form.fields], form_path="양식.docx", layout=form.layout)
    steps = with_fixed_lines(steps="", outline=outline, extension=".docx")
    assert "'후속 조치' 칸은 표로 쓴다. 머리줄: 할일 | 담당 (2줄까지)" in steps
    assert "첫 칸은 공급가액, 부가세 가운데서만" in steps and "'교육 구분' 칸은 집합, 온라인 가운데" in steps


# 채팅에서 붙일 때 => 항목을 찾는 길을 거치지 않고, 올린 파일은 지우고 사본만 둠
def test_attached_blank_form(tmp_path):
    async def work():
        desk = RunTemplates(config=maker_config(tmp_path), parser=None, store=None, groups=["all"])

        async def chunks():
            yield training_docx()
        await desk.upload(chunks=chunks(), name="교육결과보고서.docx", size_hint=0)
        shown = desk.snapshot()["template"]
        assert shown["keeps_form"] and shown["items"] == FIELDS and shown["kept_lines"] == []
        outline, folder = desk.take(shown["key"])
        assert outline.layout["choices"]["교육 구분"].keys() == {"집합", "온라인"}
        assert desk.picker.uploads.files == {}
        made_path = desk.picker.made_path
        desk.drop()
        import os
        import shutil
        assert not os.path.exists(made_path) and os.path.exists(outline.form_path)
        shutil.rmtree(folder)
        await desk.aclose()
    asyncio.run(work())
