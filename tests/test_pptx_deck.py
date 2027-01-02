#----------------------------------------------------------------------
# 파워포인트 기본 디자인 시험 (DA-009 US12)
# - 글이 카드 · 절차도 · 조직도로 빠짐없이 들어가고 겹치지 않는지, 차트 옆 숫자가 맞는지, 표지 · 마무리
#----------------------------------------------------------------------
import io
import os
import random

import pytest
from PIL import Image
from pptx import Presentation
from pptx.oxml.ns import qn

from da_tool_document.md_blocks import parse_markdown
from da_tool_document.pptx_cards import read_items, summarize_chart
from da_tool_document.office_parts import ContentError
from da_tool_document.pptx_extras import PictureFinder, find_extras
from da_tool_document.pptx_file import _rows_of, markdown_to_pptx
from da_tool_document.pptx_icons import ICONS, WORDS, pick_icon
from test_pptx_file import NO_PICTURES, check_places, letters, text_of, title_of


def slides_of(text, finder=NO_PICTURES):
    return list(Presentation(io.BytesIO(markdown_to_pptx(text=text, finder=finder))).slides)


def names_of(slide, start):
    return [shape.name for shape in slide.shapes if shape.name.startswith(start)]


def chart_of(rows, title="매출 (단위: 만원)", kind="막대"):
    lines = "\n".join(f"| {name} | {value} |" for name, value in rows)
    return find_extras(parse_markdown(f"[차트: {kind}] {title}\n| 항목 | 값 |\n|---|---|\n{lines}"))[0]


#######################################################################################################
# 차트 옆 숫자
#######################################################################################################
def test_tiles_are_computed_from_the_table():
    tiles = summarize_chart(chart_of([("1월", 1200), ("2월", 900), ("3월", 1500)]))
    assert [tile[1:] for tile in tiles] == [("합계", "3,600만원", "1월 ~ 3월"), ("평균", "1,200만원", "1월 ~ 3월"), ("최고", "1,500만원", "3월"), ("증감", "+25%", "1월 대비 3월")]


# 더해도 뜻이 없는 값은 합계를 내지 않음 · 빈칸이나 합계 줄이 있으면 계산하지 않음
@pytest.mark.parametrize("rows, title, wanted", [
    ([("1월", "45%"), ("2월", "50%"), ("3월", "40%")], "달성률", ["평균", "최고"]),
    ([("서울", "4.5점"), ("부산", "4.1점"), ("대구", "3.9점")], "만족도", ["평균", "최고"]),
    ([("서울", "30건"), ("부산", "20건"), ("대구", "10건")], "접수", ["합계", "평균", "최고", "최고 비중"]),
    ([("1월", "30건"), ("2월", "-"), ("3월", "10건")], "접수", []),
    ([("1월", "30건"), ("2월", "20건"), ("합계", "50건")], "접수", []),
    ([("1월", "30건"), ("2월", "20건")], "접수", []),
    ([("1월", -5), ("2월", 3), ("3월", 1)], "손익 (단위: 만원)", ["평균", "최고"]),
])
def test_tiles_only_when_they_make_sense(rows, title, wanted):
    assert [tile[1] for tile in summarize_chart(chart_of(rows, title=title))] == wanted


def test_chart_slide_has_tiles_and_best_bar():
    [_, slide] = slides_of("# 표지\n\n## 매출\n결론 문장입니다.\n[차트: 막대] 월별 (단위: 만원)\n| 월 | 매출 |\n|---|---|\n| 1월 | 1200 |\n| 2월 | 900 |\n| 3월 | 1500 |\n- **3월**: 가장 높음")
    assert len(names_of(slide, "계산: ")) == 4 and names_of(slide, "카드 ") == ["카드 1"]
    [chart] = [shape.chart for shape in slide.shapes if shape.has_chart]
    points = chart._chartSpace.findall(".//" + qn("c:dPt"))
    assert [point.find(qn("c:idx")).get("val") for point in points] == ["2"]                   # 가장 큰 막대만 따로 칠함


# 승인 화면에 없는 숫자가 파일에 생기면 알림
def test_approval_tells_about_computed_numbers(tmp_path):
    from da_app.registry import load_blocks
    settings = {"enabled": ["create"], "create": {"block": "da_tool_document:CreateToolBlock", "output_dir": str(tmp_path)}}
    [block] = load_blocks(tools_config=settings, ports={}, groups=["all"], index_groups=["all"], notify=print)
    table = "\n| 월 | 값 |\n|---|---|\n| 1월 | 1건 |\n| 2월 | 2건 |\n| 3월 | 3건 |"
    for name, text, wanted in [("가.pptx", "[차트: 막대] 접수" + table, True), ("가.docx", "[차트: 막대] 접수" + table, False), ("가.pptx", "접수" + table, False)]:
        reason = block.block.approval_reason(tool_name="create_document", args={"file_name": name, "content": "# 보고\n\n## 접수\n" + text}, user_texts=[])
        assert ("계산해 더함" in reason) == wanted


# 상자마다 [확인 필요] 뿐인 조직도는 돌려보냄 · 하나라도 내용이 있거나 설명이 없으면 받음
def test_diagram_of_only_unknown_notes_is_refused():
    def tree(one, two):
        return f"# 가\n\n## 조직\n[도식: 계층] 조직도\n- 본부\n  - 영업1팀{one}\n  - 지원팀{two}\n"
    unknown, known = "\n    - [확인 필요]", "\n    - 고객 상담"
    with pytest.raises(ContentError, match="흔한 일"):
        slides_of(tree(unknown, unknown))
    for one, two in [(known, unknown), ("", "")]:
        assert len(slides_of(tree(one, two))) >= 2


#######################################################################################################
# 장 모양
#######################################################################################################
def test_lead_cards_and_closing_words():
    rows = [row for block in parse_markdown("결론입니다.\n\n- **상담**: 요구를 듣습니다\n- 견적: 금액 정리\n- 시작 시각은 10:30 입니다\n\n맺는 말") for row in _rows_of(block)]
    lead, items, tail = read_items(rows)
    assert lead.runs[0][0] == "결론입니다." and len(tail) == 1
    assert [(item.head, item.text().strip()) for item in items] == [("상담", "요구를 듣습니다"), ("견적", "금액 정리"), ("", "시작 시각은 10:30 입니다")]


def test_cover_takes_picture_and_cover_section(tmp_path):
    path = tmp_path / "표지_AI생성.png"
    Image.new("RGB", (1024, 1024), (10, 90, 200)).save(path)
    finder = PictureFinder({path.name: str(path)}, [])
    body = "\n\n## 목적\n- 하나\n- 둘\n\n## 마무리\n감사합니다."
    for text in ["# 실적\n부제\n발표일: 2027-01-01\n\n![](표지_AI생성.png)", "# 실적\n\n## 표지\n![](표지_AI생성.png)\n- 부제\n- 발표일: 2027-01-01",
                 "# 실적\n## 부제\n발표일: 2027-01-01\n\n![실적](표지_AI생성.png)",
                 "# 실적\n부제\n\n## 발표일: 2027-01-01\n\n![실적 표지](표지_AI생성.png)"]:
        slides = slides_of(text + body, finder=finder)
        assert [title_of(slide) for slide in slides] == ["실적", "목적", "마무리"]
        [picture] = [shape for shape in slides[0].shapes if shape.shape_type == 13]
        assert "부제" in slides[0].placeholders[1].text_frame.text and "2027-01-01" in slides[0].placeholders[1].text_frame.text
        assert picture.left + picture.width == 960 * 12700 and picture.crop_right == 0 and picture.crop_bottom == 0          # 오른쪽 아래의 AI 표시가 남음
        assert picture._element.nvPicPr.cNvPr.get("descr").startswith("AI 생성 이미지")


# 번호 단계 뒤의 글머리는 단계가 아니라 설명
def test_notes_after_a_diagram_are_not_steps():
    [_, flow] = slides_of("# 표지\n\n## 절차\n[도식: 흐름] 절차\n1. 상담: 듣기\n2. 견적\n3. 계약\n\n- **핵심**: 설명\n- **주의**: 설명")
    assert names_of(flow, "도식: ") == ["도식: 상담", "도식: 견적", "도식: 계약"] and len(names_of(flow, "설명 ")) == 2
    [_, tree] = slides_of("# 표지\n\n## 조직\n[도식: 계층] 조직도\n- 본부\n  - 1팀\n    - 영업\n  - 2팀\n\n- **협업**: 함께")
    assert names_of(tree, "도식: ") == ["도식: 본부", "도식: 1팀", "도식: 2팀"] and len(names_of(tree, "설명 ")) == 1
    [_, mixed] = slides_of("# 표지\n\n## 절차\n[도식: 흐름] 절차\n- 상담\n- 견적\n- 계약")
    assert len(names_of(mixed, "도식: ")) == 3


# -out: text:str = 아무렇게나 섞은 글 (양식 시험도 씀, [bong][2027-01-01] DA-009 US13)
def random_deck(seed):
    rng = random.Random(seed)

    def words(most):
        return " ".join(rng.choice(["매출", "고객", "확인", "절차를", "1,200만원", "정리합니다", "팀장과", "30%", "ABC", "계약서"]) for _ in range(rng.randint(1, most)))
    lines = ["# 표지 제목", words(4), ""]
    for number in range(6):
        lines += [f"## 항목{number} {words(3)}", ""]
        if rng.random() < 0.6:
            lines += [words(10), ""]
        kind = rng.choice(["flow", "tree", "table", "chart", "none", "groups"])
        if kind == "flow":
            lines += [f"[도식: 흐름] {words(2)}"] + [f"{index + 1}. {words(2)}" + (f": {words(12)}" if rng.random() < 0.7 else "") for index in range(rng.randint(2, 8))] + [""]
        elif kind == "tree":
            lines += [f"[도식: 계층] {words(2)}", "- 본부"]
            for _ in range(rng.randint(1, 8)):
                lines += [f"  - {words(2)}"] + [f"    - {words(6)}" for _ in range(rng.randint(0, 4))]
            lines += [""]
        elif kind == "table":
            lines += ["| 가 | 나 | 다 |", "|---|---|---|"] + [f"| {words(3)} | {words(8)} | {rng.randint(1, 99)} |" for _ in range(rng.randint(1, 14))] + [""]
        elif kind == "chart":
            lines += [f"[차트: {rng.choice(['막대', '가로막대', '선', '원'])}] 차트", "| 가 | 값 |", "|---|---|"] + [f"| {index}월 | {rng.randint(1, 99)}건 |" for index in range(1, rng.randint(2, 8))] + [""]
        elif kind == "groups":
            for _ in range(rng.randint(1, 4)):
                lines += [f"### {words(2)}"] + [f"- {words(9)}" for _ in range(rng.randint(1, 4))]
            lines += [""]
        lines += [rng.choice(["- ", "- **핵심**: "] + (["1. "] if kind != "flow" else [])) + words(rng.choice([6, 25])) for _ in range(rng.randint(0, 9))] + [""]
        if rng.random() < 0.3:
            lines += [words(20), ""]
    return "\n".join(lines)


# 여러 가지를 아무렇게나 섞어도 글이 남고, 겹치거나 화면을 넘지 않음
@pytest.mark.parametrize("seed", range(24))
def test_random_decks(seed):
    text = random_deck(seed)
    lines = text.split("\n")
    check_places(text)
    show = Presentation(io.BytesIO(markdown_to_pptx(text=text, finder=NO_PICTURES)))
    shown = letters("\n".join(text_of(slide) for slide in show.slides))
    for word in ["정리합니다", "절차를", "팀장과", "ABC"]:
        assert shown.count(word) >= sum(line.count(word) for line in lines if not line.startswith("[도식"))          # 장 제목과 같은 도식 제목은 두 번 적지 않음


#######################################################################################################
# 아이콘
#######################################################################################################
def test_icons():
    assert {name for name, _ in WORDS} <= set(ICONS)
    assert [pick_icon([text], used=set()) for text in ["견적서 확인", "납품 일정", "비밀번호 변경", "월별 매출"]] == ["calculator", "truck", "lock", "money"]
    used = set()
    for _ in range(8):                                      # 같은 장에서 되풀이되지 않음
        name = pick_icon(["알 수 없는 말"], used=used)
        assert name not in used
        used.add(name)


#######################################################################################################
# 레시피
#######################################################################################################
# 문서초안작성 레시피가 글자 상한 안에 들고 읽힘 (예시를 더하다 상한을 넘으면 아무 초안도 못 만듦)
def test_draft_recipe_is_readable():
    from da_app.recipes import find_recipe
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    recipe = find_recipe(config={"recipes": {"dirs": [os.path.join(root, "레시피")]}}, name="문서초안작성")
    for word in ["[도식: 흐름]", "[도식: 계층]", "[차트: 막대]", "create_image", "## 마무리"]:
        assert word in recipe.steps
