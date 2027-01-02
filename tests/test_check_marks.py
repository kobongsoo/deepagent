#----------------------------------------------------------------------
# 문서의 [확인 필요] 를 눈에 띄게 (DA-046)
#----------------------------------------------------------------------
import io
import re
import zipfile

import pytest
from docx import Document
from lxml import etree
from pptx import Presentation

from da_tool_document.check_marks import GROUND, INK, has_check, marked_word_properties, split_checks
from da_tool_document.docx_template import DocxTemplate
from da_tool_document.hwpx_template import HwpxTemplate
from da_tool_document.office_writer import write_file
from da_tool_document.pptx_extras import PictureFinder
from docx_samples import simple_form
from hwpx_samples import make_template
from da_tool_document.pptx_design import open_design
from test_pptx_design import make_design

NOTHING = PictureFinder(pictures={}, folders=[])
TEXT = ("# 보고 [확인 필요]\n\n담당은 [확인 필요] 입니다. [확인] 단추를 누릅니다.\n\n- **예산**: [금액 확인 필요] 원\n\n"
        "| 항목 | 값 |\n|---|---|\n| 기간 | 〔확인 필요〕 |\n| 금액 | 1,200 |\n\n[도식: 흐름] 절차\n1. 접수: [확인 필요]\n2. 지급: 말일")
MARKED = ["[확인 필요]", "[확인 필요]", "[금액 확인 필요]", "〔확인 필요〕", "[확인 필요]"]


def part_of(data, name):
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        return archive.read(name).decode("utf-8")


# 한글: 눈에 띄는 글자 모양으로 쓴 글들, 본문 글 전체, (크기 목록)
def hwpx_marks(data):
    header, section = etree.fromstring(part_of(data, "Contents/header.xml").encode()), etree.fromstring(part_of(data, "Contents/section0.xml").encode())
    chars = {one.get("id"): one for one in header.iter("{*}charPr")}
    assert int(header.find(".//{*}charProperties").get("itemCnt")) == len(chars)
    marks, sizes = [], []
    for run in section.iter("{*}run"):
        one = chars[run.get("charPrIDRef")]
        if one.get("shadeColor") == f"#{GROUND}":
            assert one.get("textColor") == f"#{INK}" and len(one.findall("{*}bold")) == 1
            marks.append("".join(run.itertext()))
            sizes.append(one.get("height"))
    return marks, "".join(section.itertext()), sizes


def docx_marks(data):
    Document(io.BytesIO(data))                                # python-docx 로도 열리는지
    body = etree.fromstring(part_of(data, "word/document.xml").encode())
    marks = []
    for run in body.iter("{*}r"):
        if run.find("{*}rPr/{*}highlight") is not None:
            assert [child.tag.split("}")[1] for child in run.find("{*}rPr") if child.tag.split("}")[1] in ["b", "color", "highlight"]] == ["b", "color", "highlight"]
            marks.append("".join(run.itertext()))
    return marks, "".join(body.itertext())


#######################################################################################################
# 무엇을 표시로 보는지
#######################################################################################################
@pytest.mark.parametrize("text, is_mark", [("[확인 필요]", True), ("[확인필요]", True), ("［담당자 확인 필요］", True), ("(확인 필요)", True), ("[확인 필요: 금액]", True),
                                           ("[확인] 단추", False), ("담당자 확인 필요", False), ("(내일까지 확인 필요)", False), ("[가] 확인 필요 [나]", False)])
def test_what_is_a_mark(text, is_mark):
    assert has_check(text) is is_mark
    assert "".join(piece for piece, _ in split_checks(text)) == text


#######################################################################################################
# 새로 만드는 문서
#######################################################################################################
def test_hwpx():
    marks, text, sizes = hwpx_marks(write_file("가.hwpx", TEXT, finder=NOTHING))
    assert marks == MARKED and "[확인] 단추를 누릅니다." in text
    assert sizes[:2] == ["1600", "1000"]                     # 글자 크기는 그 자리의 것


def test_hwpx_without_extras_is_marked_too():
    marks, _, _ = hwpx_marks(write_file("가.hwpx", TEXT.split("[도식")[0], finder=NOTHING))
    assert marks == MARKED[:4]


def test_docx():
    marks, text = docx_marks(write_file("가.docx", TEXT, finder=NOTHING))
    assert marks == MARKED and "담당은 [확인 필요] 입니다. [확인] 단추를 누릅니다." in text


@pytest.mark.parametrize("has_design", [False, True])
def test_pptx(tmp_path, has_design):
    design = open_design(make_design(tmp_path)) if has_design else None
    text = TEXT.replace("# 보고 [확인 필요]", "# 보고\n\n담당: [확인 필요]\n\n## 내용 [확인 필요]")
    show = Presentation(io.BytesIO(write_file("가.pptx", text, finder=NOTHING, design=design)))
    marks, others = [], []
    for slide in show.slides:
        for run in slide._element.iter("{*}r"):
            words = run.findtext("{*}t")
            settings = run.find("{*}rPr")
            if settings is not None and settings.find("{*}highlight") is not None:
                names = [child.tag.split("}")[1] for child in settings]
                assert names.index("solidFill") < names.index("highlight") and settings.get("b") == "1"
                marks.append(words)
            else:
                others.append(words)
    assert set(marks) == set(MARKED) and len(marks) >= len(MARKED) + 1          # 넘친 장의 제목은 되풀이됨
    assert not any(has_check(words) for words in others)


def test_xlsx():
    data = write_file("가.xlsx", TEXT.split("[도식")[0], finder=NOTHING)
    styles, sheet, shared = [etree.fromstring(part_of(data, f"xl/{name}.xml").encode()) for name in ["styles", "worksheets/sheet1", "sharedStrings"]]
    fills, fonts, looks = styles.find("{*}fills"), styles.find("{*}fonts"), styles.find("{*}cellXfs")
    assert all(int(one.get("count")) == len(one) for one in [fills, fonts, looks])
    words = ["".join(one.itertext()) for one in shared]
    marks = []
    for cell in sheet.iter("{*}c"):
        look = looks[int(cell.get("s"))]
        color = fills[int(look.get("fillId"))].find(".//{*}fgColor")
        if color is not None:
            assert color.get("rgb") == f"FF{GROUND}" and fonts[int(look.get("fontId"))].find("{*}color").get("rgb") == f"FF{INK}"
            marks.append(words[int(cell.findtext("{*}v"))])
    assert len(marks) == 4 and all(has_check(value) for value in marks)
    [money] = [cell for cell in sheet.iter("{*}c") if cell.findtext("{*}v") == "1200"]
    assert styles.find(".//{*}numFmt").get("formatCode") == "#,##0" and looks[int(money.get("s"))].get("fontId") == "0"


#######################################################################################################
# 커넥터로 가는 길 => 색을 넣으면 낮은 판 커넥터가 거절함
#######################################################################################################
@pytest.mark.parametrize("extension", [".hwpx", ".xlsx", ".pptx"])
def test_plain_file_has_no_color(extension):
    data = write_file("가" + extension, TEXT.split("[도식")[0])
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        everything = b"".join(archive.read(name) for name in archive.namelist()).decode("utf-8", "replace")
    assert INK not in everything and GROUND not in everything and "highlight" not in everything
    if extension == ".hwpx":
        assert '<hp:run charPrIDRef="1"><hp:t>〔확인 필요〕</hp:t>' in everything


#######################################################################################################
# 템플릿의 칸
#######################################################################################################
def test_hwpx_template():
    template = HwpxTemplate(make_template("담당: {{담당자}} 님\n\n{{본문}}"))
    marks, text, _ = hwpx_marks(template.fill({"담당자": "[확인 필요]", "본문": "첫째\n둘째 [확인 필요] & 끝"}))
    assert marks == ["[확인 필요]", "[확인 필요]"] and "담당: [확인 필요] 님" in text and "둘째 [확인 필요] & 끝" in text


def test_hwpx_template_without_mark_keeps_header():
    data = make_template("{{본문}}")
    assert part_of(HwpxTemplate(data).fill({"본문": "글"}), "Contents/header.xml") == part_of(data, "Contents/header.xml")


def test_docx_template():
    template = DocxTemplate(simple_form(["담당: {{담당자}} 님", "{{본문}}"]))
    marks, text = docx_marks(template.fill({"담당자": "[확인 필요]", "본문": "첫째\n둘째 [확인 필요] & 끝"}))
    assert marks == ["[확인 필요]", "[확인 필요]"] and "담당: [확인 필요] 님" in text and "둘째 [확인 필요] & 끝" in text


def test_word_properties_keep_the_rest_in_order():
    before = '<w:rPr><w:rFonts w:ascii="가"/><w:b w:val="0"/><w:color w:val="FF0000"/><w:sz w:val="20"/><w:lang w:val="ko-KR"/></w:rPr>'
    after = marked_word_properties(before)
    assert re.findall(r"<w:(\w+)", after) == ["rPr", "rFonts", "b", "color", "sz", "highlight", "lang"] and "FF0000" not in after


#######################################################################################################
# 화면 미리보기
#######################################################################################################
def test_preview_has_the_same_rule():
    from pathlib import Path
    from da_tool_document.check_marks import CHECK_TEXT
    script = (Path(__file__).parent.parent / "packages/da_app/da_app/web/static/doc_preview.js").read_text(encoding="utf-8")
    [rule] = re.findall(r"^const DOC_CHECK = /(.+)/;$", script, re.MULTILINE)
    normal = CHECK_TEXT.pattern.replace(r"[\[", "[[").replace(r"[^\[", "[^[")
    assert rule.replace(r"[\[", "[[").replace(r"[^\[", "[^[") == normal
