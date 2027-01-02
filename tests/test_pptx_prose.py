#----------------------------------------------------------------------
# 파워포인트에 문단으로 적은 보고서 다듬기 시험 (DA-009 US18)
# - 문단 찾기 · 나누기, 글에 묻힌 숫자 → 차트, 표지 날짜, 저장 전에 한 번 돌려보내기
#----------------------------------------------------------------------
import re

import pytest

from da_tool_document.create_block import WORDY_NOTE, add_written_date
from da_tool_document.pptx_cards import summarize_chart
from da_tool_document.pptx_prose import find_ranking, find_trend, split_sentences, wordy_sections
from test_pptx_deck import chart_of, names_of, slides_of
from test_pptx_file import letters, text_of, title_of

LONG = "국내 시장은 공교육보다 사교육 시장을 중심으로 발전하고 있다. 그러나 산업 안의 양극화가 심화되는 모습이다. 전통 교육 기업들과 충돌하기보다 협력 관계를 형성하며 스타트업의 90% 이상이 사업 확대 의사를 밝히고 있다."
REPORT = f"""# 시장 보고서

## 1. 시장 현황
### 가. 시장 구조
{LONG}

### 나. 기술경쟁력
한국은 미국 대비 87.7%의 기술 수준이다. 국가별 기술 수준은 한국(87.7%) > 유럽연합(78.9%) > 중국(71.8%) 순으로 평가된다. 기술격차는 1.2년으로 분석된다.

## 2. 과제
{LONG}

## 3. 결론
투자와 데이터 구축이 핵심 과제로 도출된다.
"""
CLEAN = "# 보고\n\n## 시장\n시장이 커지고 있다.\n- **국내**: 사교육 중심\n- **세계**: 해마다 성장\n\n## 결론\n투자가 필요하다."


#######################################################################################################
# 문단 나누기
#######################################################################################################
def test_sentences_keep_bold_and_numbers():
    runs = [("성장률은 19.90%이다. 그러나 ", False), ("양극화", True), ("가 있다. 끝", False)]
    assert split_sentences(runs) == [[("성장률은 19.90%이다.", False)], [("그러나 ", False), ("양극화", True), ("가 있다.", False)], [("끝", False)]]


def test_report_becomes_cards_and_loses_no_text():
    slides = slides_of(REPORT)
    assert [title_of(slide) for slide in slides] == ["시장 보고서", "시장 구조", "기술경쟁력", "2. 과제", "3. 결론", "감사합니다"]
    assert all(len(names_of(slide, "카드 ")) >= 2 for slide in slides[1:4])                     # 글 나열로 떨어진 장이 없음
    assert [shape.chart.plots[0].categories[0] for shape in slides[2].shapes if shape.has_chart] == ["한국"]
    shown = letters(" ".join(text_of(slide) for slide in slides))
    for sentence in re.split(r"(?<=\.)\s+", LONG):
        assert letters(sentence) in shown


# 글머리로 잘 적은 글은 건드리지 않음
def test_clean_deck_is_untouched():
    assert wordy_sections(CLEAN) == []
    assert [title_of(slide) for slide in slides_of(CLEAN)][:3] == ["보고", "시장", "결론"]


def test_wordy_sections():
    assert wordy_sections(REPORT) == ["1. 시장 현황", "2. 과제"]
    assert wordy_sections("# 가\n\n## 전망\n커진다.\n- **규모**: 2021년 10억 원에서 2026년 30억 원으로\n\n## 끝\n이상") == ["전망"]


#######################################################################################################
# 글에 묻힌 숫자
#######################################################################################################
@pytest.mark.parametrize("text, names, values", [
    ("2021년 1,073억 달러였던 시장은 2026년 2,658억 달러로 늘 전망", ["2021년", "2026년"], [1073, 2658]),
    ("2021년 6조 4,400억 원에서 2026년 15조 2,400억 원으로", ["2021년", "2026년"], [64400, 152400]),
    ("2023년 120명, 2024년 150명, 2025년 210명", ["2023년", "2024년", "2025년"], [120, 150, 210]),
])
def test_trend_in_text(text, names, values):
    chart = find_trend(text, title="규모")
    assert chart.categories == names and chart.series[0].values == values


# 단위가 다르거나 값이 아닌 숫자는 짐작하지 않음
@pytest.mark.parametrize("text", ["2021년 1,073억 달러, 2022년 9,000만 달러", "2021년 30%, 2022년 12건", "2020년부터 2026년까지 연평균 19.9%", "2026년 1월 10건, 2027년 2월 5건",
                                  "2026년 10건이다. 2027년 12건이다."])
def test_trend_is_not_guessed(text):
    assert find_trend(text, title="규모") is None


def test_ranking():
    chart = find_ranking("특허를 보면, 국가별 기술 수준은 한국(87.7%) > 유럽연합(78.9%) > 일본(68.7%) 순")
    assert (chart.title, chart.categories, chart.series[0].values) == ("국가별 기술 수준", ["한국", "유럽연합", "일본"], [87.7, 78.9, 68.7])
    for text in ["한국(87.7%) > 일본(68.7%)", "한국(87.7%) > 일본(68점) > 중국(3%)", "한국(87.7%), 일본(68.7%), 중국(70%)"]:
        assert find_ranking(text) is None


def test_year_tiles():
    tiles = summarize_chart(chart_of([("2021", 107300), ("2026", 265800)], title="규모 (단위: 백만 달러)"))
    assert [tile[1:3] for tile in tiles] == [("증감", "+147.7%"), ("배수", "2.5배"), ("연평균 성장", "+19.9%")]
    tiles = summarize_chart(chart_of([("2020년", 54200), ("2021년", 64400), ("2026년", 152420)], title="규모 (단위: 억 원)"))
    assert [tile[1:3] for tile in tiles] == [("최고", "152,420억 원"), ("증감", "+181.2%"), ("연평균 성장", "+18.8%")]


# 차례가 아닌 도식은 화살표 없이, 차례가 있으면 그대로
@pytest.mark.parametrize("name, has_arrows", [("기술의 네 가지 방향", False), ("핵심 기술 구성", False), ("신청 절차", True), ("추진 전략 단계", True)])
def test_parallel_diagram(name, has_arrows):
    slide = slides_of(f"# 가\n\n## 내용\n[도식: 흐름] {name}\n1. 실감: 체험형 교육\n2. 연결: 교육망\n3. 지능: 맞춤형 교육")[1]
    assert (len(names_of(slide, "도식: ")) == 3) == has_arrows and (len(names_of(slide, "카드 ")) == 3) != has_arrows


#######################################################################################################
# 표지 날짜 · 저장 도구
#######################################################################################################
def test_written_date():
    line = re.compile(r"^작성일: \d{4}-\d{2}-\d{2} \d{2}:\d{2}$", re.MULTILINE)
    for text in ["# 보고\n\n## 가\n글", "# 보고\n부제\n\n![](그림.png)\n\n## 가\n글"]:
        made = add_written_date(name="가.pptx", text=text)
        assert line.search(made.split("## 가")[0]) is not None and "작성일" in text_of(slides_of(made.replace("![](그림.png)", ""))[0])
    for name, text in [("가.pptx", "# 보고\n발표일: 2027-01-01\n\n## 가\n글"), ("가.docx", "# 보고\n\n## 가\n글"), ("가.pptx", "## 가\n글")]:
        assert add_written_date(name=name, text=text) == text


# 문단뿐인 발표자료는 한 번만 돌려보내고, 다시 와도 문단이면 프로그램이 나눠 저장. 레시피가 아니면 묻지 않고 저장
async def test_wordy_deck_is_returned_once(tmp_path):
    from da_app.registry import load_blocks
    from da_core.runscope import RUN_SCOPE, RunScope
    for strips, wanted in [(True, [True, False]), (False, [False])]:
        settings = {"enabled": ["create"], "create": {"block": "da_tool_document:CreateToolBlock", "output_dir": str(tmp_path / str(strips)), "strip_citations": strips}}
        [block] = load_blocks(tools_config=settings, ports={}, groups=["all"], index_groups=["all"], notify=lambda text: None)
        token = RUN_SCOPE.set(RunScope())
        try:
            for is_returned in wanted:
                answer = await block.tools[0].ainvoke({"file_name": "보고.pptx", "content": REPORT})
                assert (WORDY_NOTE in answer) == is_returned and ("저장했습니다" in answer) != is_returned
        finally:
            RUN_SCOPE.reset(token)


# 숫자가 아닌 칸이 든 차트 => 질문이 오류로 끝나지 않고 까닭을 돌려받아 고쳐 옴
async def test_bad_chart_is_returned_not_raised(tmp_path):
    from da_app.registry import load_blocks
    from da_core.runscope import RUN_SCOPE, RunScope
    settings = {"enabled": ["create"], "create": {"block": "da_tool_document:CreateToolBlock", "output_dir": str(tmp_path), "strip_citations": True}}
    [loaded] = load_blocks(tools_config=settings, ports={}, groups=["all"], index_groups=["all"], notify=lambda text: None)
    args = {"file_name": "보고.pptx", "content": "# 보고\n\n## 비교\n[차트: 막대] 개념\n| 구분 | 뜻 |\n|---|---|\n| 이러닝 | 학습 |\n\n## 끝\n이상"}
    token = RUN_SCOPE.set(RunScope())
    try:
        assert loaded.block.approval_reason("create_document", args, []) == ""
        assert "숫자가 아닙니다" in await loaded.tools[0].ainvoke(args)
    finally:
        RUN_SCOPE.reset(token)
