#----------------------------------------------------------------------
# 워드 · 한글 · 파워포인트에 차트 · 도식 · 그림 넣기 (DA-009 US10), 있으면 쓰는 도구 (DA-045 US6)
#----------------------------------------------------------------------
import io
import re
import zipfile

import pytest
from docx import Document
from lxml import etree
from PIL import Image
from pptx import Presentation

from da_app.recipes.store import Recipe, fit_optional_tools, parse_recipe
from da_tool_document.diagram import Diagram, boxes_per_row, document_grid, find_diagrams
from da_tool_document.md_blocks import parse_markdown
from da_tool_document.office_parts import ContentError
from da_tool_document.office_writer import write_file
from da_tool_document.pptx_extras import PictureFinder, describe_extras

NOTHING = PictureFinder(pictures={}, folders=[])
FLOW = "[도식: 흐름] 정산 절차\n1. 신청서 작성: 출장 전 3일까지\n2. 팀장 승인\n3. 지급"
TREE = "[도식: 계층] 담당 조직\n- 본부\n  - 총무팀\n    - 접수\n  - 재무팀"
CHART = "[차트: 막대] 월별 매출\n| 월 | 매출 |\n|---|---|\n| 1월 | 1,200만원 |\n| 2월 | 900만원 |"
PLAIN = "# 제목\n\n글 **굵게**\n\n- 하나\n\n| 가 | 나 |\n|---|---|\n| 1 | 2 |"


def part_of(data, name):
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        return archive.read(name)


def names_of(data):
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        assert archive.testzip() is None
        return archive.namelist()


def body_text(data, extension):
    if extension == ".pptx":
        slides = [name for name in names_of(data) if re.fullmatch(r"ppt/slides/slide\d+\.xml", name)]
        return "".join("".join(etree.fromstring(part_of(data, name)).itertext()) for name in slides)
    name = {".docx": "word/document.xml", ".hwpx": "Contents/section0.xml"}[extension]
    return "".join(etree.fromstring(part_of(data, name)).itertext())


#######################################################################################################
# 도식 읽기
#######################################################################################################
def test_flow_boxes_and_notes():
    [diagram] = find_diagrams(parse_markdown(FLOW))
    assert (diagram.kind, diagram.title) == ("흐름", "정산 절차")
    assert [(box.text, box.notes) for box in diagram.boxes] == [("신청서 작성", ["출장 전 3일까지"]), ("팀장 승인", []), ("지급", [])]


def test_tree_root_and_children():
    [diagram] = find_diagrams(parse_markdown(TREE))
    assert diagram.root.text == "본부" and [(box.text, box.notes) for box in diagram.boxes] == [("총무팀", ["접수"]), ("재무팀", [])]


@pytest.mark.parametrize("text", ["[도식: 절차도] 가\n\n- 하나\n- 둘", "[도식：흐름] 가\n하나 → 둘", "- [도식: 흐름] 가\n하나 -> 둘"])
def test_other_ways_to_write_a_flow(text):
    diagrams = [block for block in find_diagrams(parse_markdown(text)) if isinstance(block, Diagram)]
    assert len(diagrams) == 1 and [box.text for box in diagrams[0].boxes] == ["하나", "둘"]


@pytest.mark.parametrize("text, word", [
    ("[도식: 별자리] 가\n- 하나\n- 둘", "도식 종류는"),
    ("[도식: 흐름] 가\n\n글만 있음", "목록이 있어야"),
    ("[도식: 흐름] 가", "목록이 있어야"),
    ("[도식: 흐름] 가\n- 하나", "2 ~ 8개"),
    ("[도식: 흐름] 가\n" + "\n".join(f"- 단계{number}" for number in range(9)), "지금 9개"),
    ("[도식: 계층] 가\n- 하나", "들여 쓴"),
    ("[도식: 흐름] 가\n- " + "가" * 61 + "\n- 둘", "너무 깁니다"),
])
@pytest.mark.parametrize("extension", [".docx", ".hwpx", ".pptx"])
def test_bad_diagram_is_refused(text, word, extension):
    with pytest.raises(ContentError, match=re.escape(word)):
        write_file("가" + extension, text, finder=NOTHING)


# 표의 줄마다 칸 너비의 합이 같아야 파일이 깨지지 않음
@pytest.mark.parametrize("kind", ["흐름", "계층"])
@pytest.mark.parametrize("count", range(2, 9))
def test_grid_rows_have_same_width(kind, count):
    items = "\n".join(f"- 상자{number}" for number in range(count))
    [diagram] = find_diagrams(parse_markdown(f"[도식: {kind}] 제목\n{items}"))
    rows, widths = document_grid(diagram)
    assert all(sum(cell.span for cell in row) == len(widths) for row in rows)
    assert [cell.text for row in rows for cell in row if cell.style == "box"] == [f"상자{number}" for number in range(count)]


def test_boxes_per_row():
    assert [boxes_per_row(count, most=4) for count in (1, 4, 5, 6, 8)] == [1, 4, 3, 3, 4]


#######################################################################################################
# 파일 만들기
#######################################################################################################
# 차트 · 도식 · 그림이 없는 글은 예전과 똑같은 글이 나와야 함
def test_plain_text_makes_the_same_file():
    assert write_file("가.hwpx", PLAIN, finder=NOTHING) == write_file("가.hwpx", PLAIN)
    assert part_of(write_file("가.docx", PLAIN, finder=NOTHING), "word/document.xml") == part_of(write_file("가.docx", PLAIN), "word/document.xml")


# finder 를 주지 않는 문서중앙화 저장은 예전처럼 글로 남음
@pytest.mark.parametrize("extension", [".docx", ".hwpx"])
def test_without_finder_lines_stay_as_text(extension):
    assert "[차트: 막대] 월별 매출" in body_text(write_file("가" + extension, CHART), extension)


@pytest.mark.parametrize("extension", [".docx", ".hwpx", ".pptx"])
@pytest.mark.parametrize("text", [FLOW, TREE])
def test_diagram_text_is_in_every_format(extension, text):
    shown = body_text(write_file("가" + extension, "## 안내\n" + text, finder=NOTHING), extension)
    words = ["신청서 작성", "출장 전 3일까지", "팀장 승인", "지급"] if text == FLOW else ["본부", "총무팀", "접수", "재무팀"]
    assert all(word in shown for word in words) and "[도식" not in shown


def test_code_block_keeps_the_line():
    assert "[도식: 흐름] 가" in body_text(write_file("가.docx", "```\n[도식: 흐름] 가\n- 하나\n- 둘\n```", finder=NOTHING), ".docx")


# 워드에서 [데이터 편집] 을 누르면 열릴 엑셀이 차트에 이어져 있음
def test_docx_chart_has_numbers_and_workbook():
    data = write_file("가.docx", CHART + "\n\n" + CHART.replace("막대", "선"), finder=NOTHING)
    names = names_of(data)
    assert {"word/charts/chart1.xml", "word/charts/chart2.xml", "word/embeddings/Microsoft_Excel_Sheet1.xlsx"} <= set(names)
    values = [element.text for element in etree.fromstring(part_of(data, "word/charts/chart1.xml")).iter("{*}v")]
    assert {"1월", "2월"} <= set(values) and {float(value) for value in values if re.fullmatch(r"[\d.]+", value)} >= {1200.0, 900.0}
    assert "Microsoft_Excel_Sheet1.xlsx" in part_of(data, "word/charts/_rels/chart1.xml.rels").decode()
    assert len(Document(io.BytesIO(data)).element.body.findall(".//{*}inline")) == 2


# 한글은 차트 아래에 숫자 표도 있음 => 차트를 못 그리는 프로그램에서도 숫자가 보임
def test_hwpx_chart_and_table():
    data = write_file("가.hwpx", CHART, finder=NOTHING)
    section = etree.fromstring(part_of(data, "Contents/section0.xml"))
    [chart] = section.iter("{*}chart")
    assert chart.get("chartIDRef") in names_of(data) and "1,200만원" in "".join(section.itertext())
    assert b"externalData" not in part_of(data, "Chart/chart1.xml")


# 본문이 가리키는 모양 번호가 모두 header 에 있음 (없으면 한글이 파일을 못 엶)
def test_hwpx_style_numbers_exist():
    data = write_file("가.hwpx", "\n\n".join(["## 가", FLOW, TREE, CHART]), finder=NOTHING)
    header, section = etree.fromstring(part_of(data, "Contents/header.xml")), etree.fromstring(part_of(data, "Contents/section0.xml"))
    for group, name in [("borderFills", "borderFillIDRef"), ("charProperties", "charPrIDRef"), ("paraProperties", "paraPrIDRef")]:
        [items] = header.iter("{*}" + group)
        known = {item.get("id") for item in items}
        assert int(items.get("itemCnt")) == len(items) == len(known)
        assert {element.get(name) for element in section.iter() if element.get(name) is not None} <= known


def test_pptx_diagram_shapes_do_not_overlap():
    items = "\n".join(f"{number}. 단계{number}" for number in range(1, 9))
    show = Presentation(io.BytesIO(write_file("가.pptx", f"## 절차\n[도식: 흐름] 절차\n{items}", finder=NOTHING)))
    boxes = [shape for slide in show.slides for shape in slide.shapes if shape.name.startswith("도식: ")]
    assert [shape.text_frame.text for shape in boxes] == [f"단계{number}" for number in range(1, 9)]
    for index, one in enumerate(boxes):
        assert one.left >= 0 and one.left + one.width <= show.slide_width and one.top + one.height <= show.slide_height
        for other in boxes[index + 1:]:
            assert (one.left + one.width <= other.left or other.left + other.width <= one.left
                    or one.top + one.height <= other.top or other.top + other.height <= one.top)


#######################################################################################################
# 그림
#######################################################################################################
@pytest.mark.parametrize("extension, folder, tag, name", [(".docx", "word/media/", "docPr", "descr"), (".hwpx", "BinData/", "shapeComment", None)])
def test_picture_and_ai_mark(tmp_path, extension, folder, tag, name):
    from da_tool_document.pptx_extras import AI_MADE_TEXT
    path = tmp_path / "꽃_AI생성.png"                         # 그림 도구가 붙이는 이름
    Image.new("RGB", (400, 200), (200, 30, 30)).save(path)
    data = write_file("가" + extension, "![봄꽃](꽃_AI생성.png)", finder=PictureFinder({path.name: str(path)}, []))
    assert any(item.startswith(folder) for item in names_of(data))
    root = etree.fromstring(part_of(data, {".docx": "word/document.xml", ".hwpx": "Contents/section0.xml"}[extension]))
    [mark] = root.iter("{*}" + tag)
    assert (mark.get(name) if name else mark.text) == f"{AI_MADE_TEXT} — 봄꽃"
    assert "봄꽃" in body_text(data, extension)


@pytest.mark.parametrize("extension", [".docx", ".hwpx"])
def test_missing_picture_is_refused(extension):
    with pytest.raises(ContentError):
        write_file("가" + extension, "![](없는그림.png)", finder=NOTHING)


def test_approval_text_counts():
    assert describe_extras("\n\n".join([FLOW, TREE, CHART])) == "차트 1개, 도식 2개"


#######################################################################################################
# 있으면 쓰는 도구
#######################################################################################################
RECIPE = ("---\nname: 시험\ndescription: 시험\nallowed-tools: search_docs\noptional-tools: create_image\n---\n"
          "1. 찾는다.\n- 꾸밈이 필요하면 create_image 를 부른다.\n- 저장한다.")


@pytest.fixture
def known(monkeypatch):
    tools = {"search_docs": "read", "create_image": "write"}
    monkeypatch.setattr("da_app.recipes.store._tool_effects", lambda config: tools)
    return tools


def test_optional_tool_is_added_when_on(known):
    fitted = fit_optional_tools({}, parse_recipe(name="시험", data=RECIPE.encode(), path=""))
    assert fitted.allowed_tools == ["search_docs", "create_image"] and "create_image 를 부른다" in fitted.steps


def test_optional_tool_and_its_line_go_away_when_off(known):
    del known["create_image"]
    fitted = fit_optional_tools({}, parse_recipe(name="시험", data=RECIPE.encode(), path=""))
    assert fitted.allowed_tools == ["search_docs"] and fitted.steps == "1. 찾는다.\n- 저장한다."


def test_read_only_run_never_gets_it(known):
    assert fit_optional_tools({}, parse_recipe(name="시험", data=RECIPE.encode(), path=""), is_usable=False).allowed_tools == ["search_docs"]


def test_recipe_without_optional_tools_is_untouched(known):
    recipe = Recipe(name="가", description="나", allowed_tools=["search_docs"], steps="create_image", path="")
    assert fit_optional_tools({}, recipe) is recipe
