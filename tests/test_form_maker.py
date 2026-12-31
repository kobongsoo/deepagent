#----------------------------------------------------------------------
# 비슷한 문서를 양식으로 바꾸기 시험 (DA-044 US4 · SC-011)
# - 실행 : pytest tests/test_form_maker.py
#----------------------------------------------------------------------
import io
import re
import sys
import zipfile
from pathlib import Path

import pytest
from docx import Document
from lxml import etree

sys.path.insert(0, str(Path(__file__).parent))

from docx_samples import edit_part, simple_form, to_bytes
from hwpx_samples import make_template
from old_docs import old_docs

from da_app.recipes import RecipeError
from da_app.recipes.maker.form_maker import make_form, plan_form
from da_tool_document.docx_template import DocxTemplate
from da_tool_document.hwpx_template import HwpxTemplate

DOCS = old_docs()


# 압축 안의 글을 모두 이은 것 => 본문 · 속성 · 미리보기 어디에 옛 글이 남아도 찾게 (조각은 붙이고, 문단은 줄로)
def all_text(data):
    parts:list = []
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        for name in archive.namelist():
            if name.endswith((".xml", ".rels", ".hpf", ".txt")):
                text = archive.read(name).decode("utf-8")
                parts.append(re.sub(r"<[^>]+>", "", re.sub(r"</(?:\w+:)?p>", "\n", text)))
    return "\n".join(parts)


# 문단들의 XML -out: [(글, XML), …] — 만든 코드와 다른 읽개(lxml)로 봄
def paragraph_xmls(data, extension):
    name = "word/document.xml" if extension == ".docx" else "Contents/section0.xml"
    root = etree.fromstring(zipfile.ZipFile(io.BytesIO(data)).read(name))
    found:list = []
    for element in root.iter("{*}p"):
        if element.find(".//{*}tbl") is None:
            found.append(("".join(element.itertext()), etree.tostring(element, with_tail=False)))
    return found


def fill(data, extension, values):
    return (DocxTemplate if extension == ".docx" else HwpxTemplate)(data).fill(values)


@pytest.mark.parametrize("doc", DOCS, ids=lambda doc: doc.name + doc.extension)
def test_twenty_documents(doc):
    plan = plan_form(data=doc.data, extension=doc.extension, names=doc.names)
    data, fields = make_form(plan=plan, picks={})
    assert sorted(fields) == sorted(doc.fields)
    # 1) 옛 글은 어디에도 없음, 남을 글은 있음
    filled = fill(data, doc.extension, {name: f'새{number}값\n둘째줄' for number, name in enumerate(fields)})
    for text in [all_text(data), all_text(filled)]:
        assert [old for old in doc.old_texts if old in text] == [] and [kept for kept in doc.kept_texts if kept not in text] == []
    assert all(f'새{number}값' in all_text(filled) for number in range(len(fields)))
    # 2) 바꾸지 않은 문단의 XML 은 원본과 같음, 바뀐 문단은 글자 모양 · 문단 모양 표시를 그대로 가짐
    before = [xml for _, xml in paragraph_xmls(doc.data, doc.extension)]
    for text, xml in paragraph_xmls(data, doc.extension):
        assert "{{" in text or xml in before
    # 3) 글꼴 · 꾸밈 · 그림 파일은 그대로
    old_files, new_files = (zipfile.ZipFile(io.BytesIO(one)) for one in [doc.data, data])
    for name in old_files.namelist():
        if not name.startswith(("docProps/", "Preview/", "_rels/")) and name not in ["word/document.xml", "Contents/section0.xml", "Contents/content.hpf"]:
            assert old_files.read(name) == new_files.read(name), name
    if doc.extension == ".docx":
        Document(io.BytesIO(filled))                                # 다른 읽개로도 열림


def test_user_picks_change_rows():
    plan = plan_form(data=simple_form(["부산 지사 점검 보고", "작성자: 김가람", "목적", "옛 목적", "결과", "옛 결과"]), extension=".docx", names=["목적", "결과"])
    rows = plan.rows()
    assert [row["state"] for row in rows] == ["keep", "blank", "heading", "blank", "heading", "blank"]
    assert [rows[1][key] for key in ["before", "text", "after"]] == ["작성자: ", "김가람", ""]
    # 남을 줄을 칸으로, 칸이 될 줄을 그대로
    data, fields = make_form(plan=plan, picks={1: "제목", 2: ""})
    assert fields == ["제목", "목적", "결과"] and "부산" not in all_text(data) and "작성자: 김가람" in all_text(data)
    for picks in [{3: "가"}, {1: "가{{나"}, {1: "가" * 100}, {2: "", 4: "", 6: ""}]:
        with pytest.raises(RecipeError):
            make_form(plan=plan, picks=picks)


# 옛 글이 있을 만한 남는 줄은 알림
def test_kept_lines_are_flagged():
    plan = plan_form(data=simple_form(["2025년 부산 보고", "담당 김가람 과장", "점검 보고", "목적", "가", "결과", "나"]), extension=".docx", names=["목적", "결과"])
    assert [row["warning"] != "" for row in plan.rows()[:3]] == [True, True, False]


def grid(rows):
    document = Document()
    document.add_paragraph("보고")
    for name in ["목적", "비용"]:
        document.add_paragraph(name)
        document.add_paragraph("옛 글")
    table = document.add_table(rows=len(rows), cols=len(rows[0]))
    for row, cells in enumerate(rows):
        for column, text in enumerate(cells):
            table.cell(row, column).text = text
    return document


# 확실하지 않으면 바꾸지 않음
def test_refuses_when_unsure():
    link = ('<w:p><w:hyperlink><w:r><w:t>옛 링크</w:t></w:r></w:hyperlink></w:p>')
    body = simple_form(["보고", "목적", "가", "비용", "나"])
    cases = [(to_bytes(grid([["항목", "금액"], ["교통비", "50,000"]])), "줄 수"),                 # 줄 수가 달라지는 표
             (simple_form(["보고", "목적", "가", "비용", "나", "목적", "다"]), "2번"),              # 겹친 제목
             (edit_part(body, "word/document.xml", lambda xml: re.sub(r"(?=<w:sectPr)", link, xml, count=1)), "링크"),
             (edit_part(body, "word/document.xml", lambda xml: xml.replace("<w:t>나</w:t>", "<w:drawing/><w:t>나</w:t>")), "그림"),
             (edit_part(body, "word/document.xml", lambda xml: xml.replace("<w:r><w:t>나</w:t></w:r>", '<w:ins w:id="1"><w:r><w:t>나</w:t></w:r></w:ins>')), "추적"),
             (edit_part(body, "word/comments.xml", lambda _: '<w:comments xmlns:w="x"><w:comment w:id="0"/></w:comments>'), "메모"),
             (simple_form(["보고", "목적", "{{목적}}", "비용", "나"]), "이미"), (b"PK", "열 수")]
    for data, word in cases:
        with pytest.raises(RecipeError, match=word):
            plan_form(data=data, extension=".docx", names=["목적", "비용"])
    # 표가 본문을 둘로 가르면
    document = grid([["담당", "김가람"]])
    document.add_paragraph("표 뒤의 글")
    with pytest.raises(RecipeError, match="앞뒤"):
        plan_form(data=to_bytes(document), extension=".docx", names=["목적", "비용"])


# 값이 다른데 이름이 같은 칸은 번호로 나눔
def test_same_label_with_other_value():
    data = make_template("# 보고\n\n담당: 가나\n\n담당: 다라\n\n## 목적\n\n옛 글\n\n## 결과\n\n옛 결과")
    _, fields = make_form(plan=plan_form(data=data, extension=".hwpx", names=["목적", "결과"]), picks={})
    assert fields == ["담당", "담당 2", "목적", "결과"]
