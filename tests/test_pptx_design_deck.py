#----------------------------------------------------------------------
# 회사 양식 위에 그리는 새 디자인 · 저장 전 글 바로잡기 시험 (DA-009 US13)
# - 실행 : .venv/bin/python -m pytest tests/test_pptx_design_deck.py
#----------------------------------------------------------------------
import re
from types import SimpleNamespace

import pytest
from pptx import Presentation
from pptx.util import Pt

from da_app.registry import load_blocks
from da_core import RunScope
from da_core.runscope import RUN_SCOPE
from da_tool_document.create_block import mixed_english
from da_tool_document.pptx_design import open_design
from da_tool_document.pptx_extras import PictureFinder
from da_core.runscope import RUN_SCOPE, RunScope
from da_tool_document.create_block import add_missing_picture
from da_tool_document.pptx_file import markdown_to_pptx
from da_tool_document.pptx_palette import contrast, make_palette
from da_tool_document.source_check import fix_miscopied

from test_pptx_deck import letters, random_deck, text_of
from test_pptx_design import add_text, make_design, make_picture, opened, texts_of

SOURCE = """| 구 분 | 내 역 | 휴가 | 금액 |
|---|---|---|---|
| 경 사 | 부모고희(칠순) | 1 | 300,000 |
| 경 사 | 상반기 행사 | 2 | 100,000 |"""
DECK = """# 안내
알립니다

## 기준
기준은 아래와 같습니다.
- **대상**: 계약직을 포함한 모든 직원이 받습니다
- **기한**: 여섯 달 안에 신청합니다
- **예외**: 사업부장과 합의하면 늦게 낼 수 있습니다

## 절차
세 단계로 진행합니다.
[도식: 흐름] 신청 절차
1. 작성: 신청서를 씁니다
2. 승인: 팀장이 봅니다
3. 지급: 돈을 보냅니다

## 금액
본인 결혼이 가장 큽니다.
[차트: 막대] 금액
| 구분 | 금액 |
|---|---|
| 본인 | 500,000원 |
| 자녀 | 300,000원 |
| 형제 | 100,000원 |

## 마무리
기한 안에 신청해 주세요."""


# 4:3 · 빨간 띠 · 연보라 제목 · 테마 색은 청록인 양식
def make_red_design(folder):
    show = Presentation()
    show.slide_width, show.slide_height = Pt(720), Pt(540)
    for number in range(2):
        slide = show.slides.add_slide(show.slide_layouts[6])
        band = slide.shapes.add_shape(1, 0, 0, Pt(720), Pt(30))
        band.fill.solid()
        band.fill.fore_color.rgb = _rgb("E60000")
        add_text(slide, 30, 40 if number else 120, 600, 36, "견본 제목", 22 if number else 32, "8080FF")
    path = str(folder / "빨강.pptx")
    show.save(path)
    return path


def _rgb(text):
    from pptx.dml.color import RGBColor
    return RGBColor.from_string(text)


# 새로 그린 도형이 화면 안에 있고 서로 겹치지 않는지
def check_slides(data):
    show = opened(data)
    for slide in show.slides:
        ids = [shape.shape_id for shape in slide.shapes]
        assert len(ids) == len(set(ids))
        made = [shape for shape in slide.shapes if shape.name.startswith(("카드", "핵심 문장", "표", "차트", "도식: ", "맺는 말", "설명", "내용", "숫자"))]
        for index, one in enumerate(made):
            assert one.left >= 0 and one.left + one.width <= show.slide_width + 2 and one.top >= 0 and one.top + one.height <= show.slide_height + 2, one.name
            for other in made[index + 1:]:
                assert (one.left + one.width <= other.left + 2 or other.left + other.width <= one.left + 2
                        or one.top + one.height <= other.top + 2 or other.top + other.height <= one.top + 2), (one.name, other.name)


def _names(slide):
    return [shape.name for shape in slide.shapes]


def test_design_gets_cards_in_its_own_colors(tmp_path):
    picture = make_picture(tmp_path / "표지_AI생성.png", size=(300, 300))
    design = open_design(make_red_design(tmp_path))
    data = markdown_to_pptx(DECK.replace("알립니다\n", "알립니다\n\n![표지](표지_AI생성.png)\n"), finder=PictureFinder({"표지_AI생성.png": picture}, []), design=design)
    slides = list(opened(data).slides)
    assert (opened(data).slide_width, len(slides)) == (Pt(720), 6)           # [bong][2027-01-01] 끝에 인사 장 (US14)
    assert any(name.startswith("카드") for name in _names(slides[1])) and any(shape.shape_type == 13 for shape in slides[0].shapes)       # [bong][2027-01-01] 표지 그림은 표지에 (US14)
    assert any(shape.has_chart for shape in slides[3].shapes if shape.shape_type == 3)
    for slide in slides[1:5]:
        body = slide.shapes._spTree.xml
        made = "".join(shape._element.xml for shape in slide.shapes if shape.name.startswith(("카드", "핵심 문장", "도식", "숫자", "꾸밈")))
        assert 'schemeClr val="accent' not in made                              # 테마의 청록이 아니라 보이는 빨강으로
        assert "8080FF" not in body                                            # 흰 바탕의 연보라 제목은 짙게
        assert all(shape.left >= -Pt(1) and shape.left + shape.width <= Pt(721) and shape.top + shape.height <= Pt(541) for shape in slide.shapes)
    assert "E60000" not in texts_of(data) and re.search(r'srgbClr val="(D|E)[0-9A-F]0', slides[1].shapes._spTree.xml) is not None
    closing = [shape.text_frame.text for shape in slides[4].shapes if shape.has_text_frame]
    assert any("세 단계로 진행합니다" in text for text in closing)               # 마무리 장에 장마다의 핵심 문장


# 어두운 바탕 => 카드 밖의 글은 하얗게
def test_dark_design_keeps_text_readable(tmp_path):
    slides = list(opened(markdown_to_pptx(DECK, design=open_design(make_design(tmp_path)))).slides)
    [lead] = [shape for shape in slides[1].shapes if shape.name == "핵심 문장"]
    assert "FFFFFF" in lead._element.xml


# 아무 글이나 여러 모양의 양식에 => 화면을 넘지 않고, 카드끼리 겹치지 않음
@pytest.mark.parametrize("seed", range(12))
def test_random_decks_on_designs(tmp_path, seed):
    design = open_design(make_red_design(tmp_path) if seed % 2 else make_design(tmp_path))
    text = random_deck(seed)
    data = markdown_to_pptx(text, finder=PictureFinder({}, []), design=design)
    check_slides(data)
    shown = letters("\n".join(text_of(slide) for slide in opened(data).slides))
    for word in ["정리합니다", "팀장과", "ABC"]:                # 글이 빠지지 않음
        assert shown.count(word) >= sum(line.count(word) for line in text.split("\n") if not line.startswith("[도식"))


@pytest.mark.parametrize("weights", [{}, {"FFFFFF": 0.9}, {"FFFF00": 0.5}, {"E60000": 0.2, "9E9282": 0.1}, {"101010": 1.0}])
def test_palette_is_readable(weights):
    colors = make_palette(weights)
    assert all(contrast(colors[name], "FFFFFF") >= 3 for name in ["accent1", "accent2", "accent3", "accent4", "tx1", "tx2"])


def test_chapter_mark_is_removed_only_when_numbering():
    shown = texts_of(markdown_to_pptx("# 가\n\n## 제1장: 개요\n- 나\n\n## 제2장 총칙\n- 다", finder=PictureFinder({}, [])))
    assert "제1장" not in shown and "제2장 총칙" in shown


def test_miscopied_letters_are_fixed():
    text = "부모 고흐 때도 줍니다.\n\n| 경사 | 부모 고흐(칠순) | 1 | 300,000 |\n| 경사 | 하반기 행사 | 3 | 200,000 |"
    fixed, fixes = fix_miscopied(text=text, source=SOURCE)
    assert fixes == [("고흐", "고희")] and "고흐" not in fixed and "하반기 행사" in fixed
    assert fix_miscopied(text="- 고힌(칠순, 300,000원) 때 줍니다", source=SOURCE)[0] == "- 고희(칠순, 300,000원) 때 줍니다"
    assert fix_miscopied(text="- 환갑(칠순) 은 다른 말입니다", source=SOURCE)[1] == []
    assert fix_miscopied(text=text, source="") == (text, [])


def test_dropped_amount_is_filled():
    source = "| 조사 | 자녀 사망 | 5 | 1,000,000 500,000 | 조화 지급 |\n| 조사 | 부모 사망 | 5 | 1,000,000 | 조화 지급 |"
    fixed, fixes = fix_miscopied(text="| 조사 | 부모 사망 | 5 | 1,000,000 | 조화 지급 |\n| 조사 | 자녀 사망 | 5 | 1,000,000 | 조화 지급 |", source=source)
    assert fixes == [("1,000,000", "1,000,000 / 500,000")] and fixed.split("\n") == ["| 조사 | 부모 사망 | 5 | 1,000,000 | 조화 지급 |", "| 조사 | 자녀 사망 | 5 | 1,000,000 / 500,000 | 조화 지급 |"]


def test_mixed_english():
    assert mixed_english("기쁜 event 가 생기면 Work-Life 균형을 돕는 제도입니다 그리고 더 씁니다") == ["event", "Work-Life"]
    assert mixed_english("Teams 와 API 를 쓰고 https://example.com/some/path 를 봅니다 `code` 는 그대로 둡니다 한글은 더 많습니다") == []
    assert mixed_english("결혼퇴직special case 도 드립니다 신청은 팀장에게") == ["special", "case"]
    assert mixed_english("This is an english document with 한글") == []


# 영어가 섞이면 한 번 돌려보내고, 같은 말로 다시 오면 저장. 틀린 글자는 승인 화면에 알리고 고쳐 저장
async def test_create_checks_before_saving(tmp_path):
    config = {"enabled": ["create"], "create": {"block": "da_tool_document:CreateToolBlock", "output_dir": str(tmp_path / "out"), "strip_citations": True}}
    [loaded] = load_blocks(tools_config=config, ports=None, groups=["all"], index_groups=["all"], notify=lambda text: None)
    [tool] = loaded.tools
    content = "# 안내\n\n## 기준\n기쁜 event 때 돈을 드립니다 모두 신청해 주세요\n\n| 경사 | 부모 고흐(칠순) | 1 | 300,000 |\n|---|---|---|---|\n| 경사 | 부모 고흐(칠순) | 1 | 300,000 |"
    args = {"file_name": "안내.md", "content": content}
    scope = RunScope()
    scope.attachments = [SimpleNamespace(pieces=[SOURCE])]
    token = RUN_SCOPE.set(scope)
    try:
        assert loaded.block.approval_reason("create_document", args, []) == ""
        assert "event" in await tool.ainvoke(args)
        assert "고흐 → 고희" in loaded.block.approval_reason("create_document", args, [])
        assert "저장했습니다" in await tool.ainvoke(args)
    finally:
        RUN_SCOPE.reset(token)
    assert "고흐" not in (tmp_path / "out" / "안내.md").read_text()


#######################################################################################################
# 표지 그림 · 마무리 장 (US14)
#######################################################################################################
# 표지 제목이 본문만큼 작고, 본문 장에는 줄과 쪽 번호만, 마지막 장에는 꾸밈만 있는 공개 양식
def make_bare_design(folder, title_top=150):
    show = Presentation()
    show.slide_width, show.slide_height = Pt(842), Pt(595)
    slides = [show.slides.add_slide(show.slide_layouts[6]) for _ in range(4)]
    add_text(slides[0], 100, title_top, 209, 29, "견본 안내를 만나다", 16)
    add_text(slides[1], 100, 60, 209, 29, "견본 안내를 만나다", 16)
    add_text(slides[1], 456, 292, 80, 36, "목차", 24)
    slides[2].shapes.add_connector(1, Pt(40), Pt(90), Pt(716), Pt(90))
    add_text(slides[2], 387, 569, 68, 22, "- 1 -", 10)
    mark = slides[3].shapes.add_shape(9, Pt(351), Pt(194), Pt(141), Pt(110))
    mark.fill.solid()
    mark.fill.fore_color.rgb = _rgb("2FAD9D")
    path = str(folder / "공개양식.pptx")
    show.save(path)
    return path


def _make_bare_deck(tmp_path, **options):
    picture = make_picture(tmp_path / "표지_AI생성.png", size=(300, 300))
    design = open_design(make_bare_design(tmp_path, **options))
    text = DECK.replace("알립니다\n", "알립니다\n\n![](표지_AI생성.png)\n")
    return design, list(opened(markdown_to_pptx(text, finder=PictureFinder({"표지_AI생성.png": picture}, []), design=design)).slides)


def _text_box(slide, words):
    return next(shape for shape in slide.shapes if shape.has_text_frame and words in shape.text_frame.text)


def test_bare_design_gets_cover_picture_title_and_closing(tmp_path):
    design, slides = _make_bare_deck(tmp_path)
    assert (design.cover, design.body, design.closing) == (1, 3, 4)              # 목차가 아니라 줄만 있는 장이 본문
    title = _text_box(slides[0], "안내")
    [picture] = [shape for shape in slides[0].shapes if shape.shape_type == 13]
    assert title.text_frame.paragraphs[0].runs[0].font.size >= Pt(24)            # 견본(16pt)보다 크게
    assert picture.left >= title.left + title.width and picture.top + picture.height <= Pt(595)
    assert _text_box(slides[1], "기준").top < Pt(90)                              # 제목은 줄 위에
    assert "감사합니다" in _text_box(slides[-1], "감사합니다").text_frame.text and len(slides) == 6


# 표지의 글이 맨 아래 기관 이름뿐이면 가운데에 제목, 그림은 본문으로
def test_cover_with_only_foot_text(tmp_path):
    design, slides = _make_bare_deck(tmp_path, title_top=545)
    title = _text_box(slides[0], "안내")
    assert design.cover == 1 and Pt(150) < title.top < Pt(400)
    assert [sum(shape.shape_type == 13 for shape in slide.shapes) for slide in slides[:3]] .count(1) == 1


# 양식이 없어도 인사 장. 이미 인사로 끝나거나 짧은 글이면 붙이지 않음
@pytest.mark.parametrize("last, count", [("## 비용\n- **가**: 나", 5), ("## 감사합니다\n- **가**: 나\n- 다\n- 라\n- 마\n- 바", 4)])
def test_deck_ends_with_thanks(last, count):
    slides = list(opened(markdown_to_pptx("# 안내\n\n## 하나\n- 가\n\n## 둘\n- 나\n\n" + last, finder=PictureFinder({}, []))).slides)
    assert len(slides) == count and _text_box(slides[-1], "감사합니다") is not None


@pytest.mark.parametrize("name, place", [("가.pptx", "# 제목\n부제\n\n![](표지_AI생성.png)\n\n## 하나"), ("가.docx", "글\n\n![](표지_AI생성.png)\n\n## 둘"), ("가.md", None)])
def test_forgotten_picture_is_added(name, place):
    text = "# 제목\n부제\n## 하나\n글\n## 둘\n글"
    token = RUN_SCOPE.set(RunScope(saved_files=[{"path": "/그림/표지_AI생성.png", "picture": {}}]))
    try:
        added, picture = add_missing_picture(name=name, text=text)
        assert (place in added and picture == "표지_AI생성.png") if place is not None else (added, picture) == (text, "")
        assert add_missing_picture(name=name, text="![](다른.png)") == ("![](다른.png)", "")          # 이미 그림이 있으면 그대로
    finally:
        RUN_SCOPE.reset(token)
    assert add_missing_picture(name="가.pptx", text=text) == (text, "")          # 만든 그림이 없으면 그대로


# AI 그림은 첫 항목 안에 적었어도 표지로 (설명이 있어도). 사람이 붙인 사진은 그 자리에
@pytest.mark.parametrize("line, place", [("![](표지_AI생성.png)", 0), ("![현장 모습](표지_AI생성.png)", 0), ("![](현장.png)", 1)])
def test_picture_in_first_section_goes_to_cover(tmp_path, line, place):
    picture = make_picture(tmp_path / "표지_AI생성.png", size=(300, 300))
    photo = make_picture(tmp_path / "현장.png", size=(300, 300))
    text = f"# 안내\n발표일: 2027-01-01\n\n## 개요\n{line}\n안내하는 글입니다\n\n## 내용\n- 가\n- 나"
    slides = list(opened(markdown_to_pptx(text, finder=PictureFinder({"표지_AI생성.png": picture, "현장.png": photo}, []))).slides)
    assert [index for index, slide in enumerate(slides) if any(shape.shape_type == 13 for shape in slide.shapes)] == [place]
