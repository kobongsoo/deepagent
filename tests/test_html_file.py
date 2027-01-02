#----------------------------------------------------------------------
# 웹 문서(.html) 저장 시험 (DA-009 US19)
# - 실행 : pytest tests/test_html_file.py
#----------------------------------------------------------------------
import re
from html.parser import HTMLParser

import pytest
from PIL import Image

from da_agent import DocAgent
from da_app.registry import LoadedBlock
from da_app.web import SavedFiles
from da_core import BlockContext
from da_tool_document import CreateToolBlock
from da_tool_document.office_parts import ContentError
from da_tool_document.office_writer import write_file
from da_tool_document.pptx_extras import PictureFinder
from fakes import call, scripted
from langchain_core.messages import AIMessage
from test_web import _static_texts, collect, setup        # noqa: F401 (setup 은 시험 도구)

TABLE = "\n| 월 | 접수 | 완료 |\n|---|---|---|\n| 1월 | 120 | -30 |\n| 2월 | - | 140 |\n"
VOID_TAGS = ["meta", "br", "col", "img", "line", "rect", "circle", "path"]


# 여는 태그와 닫는 태그가 맞는지 보고, 보이는 글과 태그를 모음
class Reader(HTMLParser):
    def __init__(self, page):
        super().__init__()
        self.opened, self.tags, self.words = [], [], ""
        self.feed(page)
        assert self.opened == []

    def handle_starttag(self, tag, attrs):
        self.tags.append(tag)
        if tag not in VOID_TAGS:
            self.opened.append(tag)

    def handle_endtag(self, tag):
        if tag not in VOID_TAGS:
            assert self.opened.pop() == tag

    def handle_data(self, data):
        self.words += data


def page_of(text, **pictures)->str:
    return write_file(name="안내.html", text=text, finder=PictureFinder(pictures=pictures.get("pictures", {}), folders=[])).decode("utf-8")


def test_words_and_shapes():
    page = page_of("# 안내\n\n마감은 **금요일** [확인 필요]\n둘째 줄\n\n- 가\n  - 나\n- 다\n1. 라\n\n```\na < b\n```\n" + TABLE)
    assert "<title>안내</title>" in page and "마감은 <strong>금요일</strong> <mark>[확인 필요]</mark><br>둘째 줄" in page
    assert '<ul><li>가<ul><li>나</li></ul></li><li>다</li></ul><ol><li value="1">라</li></ol>' in page and "<pre>a &lt; b</pre>" in page
    assert "<th>접수</th>" in page and "<td>140</td>" in page
    Reader(page)


# 문서 속의 태그는 글자로만 => 스크립트 · 바깥 주소가 들어가지 않음
def test_nothing_runs():
    bad = '<script>alert(1)</script> <img src=x onerror=alert(1)> "따옴표"'
    page = page_of(f'# {bad}\n\n{bad}\n\n- {bad}\n\n| {bad} | 나 |\n|---|---|\n| {bad} | 1 |\n\n[차트: 막대] {bad}\n\n| {bad} | {bad} |\n|---|---|\n| {bad} | 1 |\n\n[도식: 흐름] {bad}\n1. 가\n2. 나')
    shown = Reader(page)
    assert "script" not in shown.tags and "img" not in shown.tags and shown.words.count("<script>alert(1)</script>") >= 7
    assert "default-src 'none'" in page and re.search(r'(?:src|href)="(?!data:)', page) is None


@pytest.mark.parametrize("kind", ["막대", "가로막대", "선"])
def test_charts(kind):
    page = page_of(f'[차트: {kind}] 접수{TABLE}')
    shown = Reader(page)
    assert shown.tags.count("circle" if kind == "선" else "rect") == 3 and "1월 완료 -30" in shown.words and "<td>-30</td>" in page
    numbers = [float(value) for value in re.findall(r'(?:width|height|x1|y1|cx|cy)="(-?[\d.]+)"', page)]
    assert min(numbers) >= 0 and max(numbers) <= 720


def test_pie_and_odd_numbers():
    assert Reader(page_of("[차트: 원] 몫\n\n| 이름 | 몫 |\n|---|---|\n| 가 | 60% |\n| 나 | 40% |")).tags.count("path") == 2
    assert Reader(page_of("[차트: 원] 몫\n\n| 이름 | 몫 |\n|---|---|\n| 가 | 5 |")).tags.count("circle") == 1
    for value in ["0", "0.003", "123456789", "-5"]:
        Reader(page_of(f'[차트: 막대] 값\n\n| 이름 | 값 |\n|---|---|\n| 가 | {value} |'))


def test_picture_and_diagram(tmp_path):
    Image.new("RGB", (40, 20), "red").save(tmp_path / "로고.png")
    page = page_of("![회사 로고](로고.png)\n\n[도식: 계층] 조직\n- 대표\n  - 영업\n  - 개발", pictures={"로고.png": str(tmp_path / "로고.png")})
    assert '<img src="data:image/png;base64,' in page and "<figcaption>회사 로고</figcaption>" in page and '<td class="head"' in page
    with pytest.raises(ContentError):
        page_of("![없음](없음.png)")


# 모델이 태그로 통째로 쓰면 다시 쓰게 함 (그대로 바꾸면 태그가 글자로 보임)
@pytest.mark.parametrize("text", ["<!DOCTYPE html><html><body>가</body></html>", "```html\n<html>\n```", "  <body>가</body>"])
def test_raw_html_is_returned(text):
    with pytest.raises(ContentError, match="Markdown"):
        page_of(text)


#----------------------------------------------------------------------
# 웹 : 저장 → 답 아래 [열기], 없는 형식이면 팝업
#----------------------------------------------------------------------
def hub_of(setup, tmp_path, file_name):
    hub = setup.hub()
    block = CreateToolBlock()
    tools = block.build_tools(BlockContext(settings={"output_dir": str(tmp_path / "저장")}, ports={}, groups=["all"]))
    hub.agent = DocAgent(model=scripted(call("create_document", file_name=file_name, content="# 안내\n글"), AIMessage(content="저장했습니다")),
                         blocks=[LoadedBlock(info=block.info(), block=block, tools=tools)], settings={"max_model_calls": 8, "max_tool_calls": 6, "time_budget_sec": 30},
                         notify=setup.notify, approver=hub.approve)
    return hub


@pytest.mark.parametrize("file_name, saved, popup", [
    ("안내.html", "안내.html", None), ("안내.json", "안내.md", "저장형식(.json)을 지원하지 않아서 .md로 저장합니다.")])
async def test_web_popup_and_open(setup, tmp_path, file_name, saved, popup):
    hub = hub_of(setup, tmp_path, file_name)
    opened:list = []
    hub.saved_files = SavedFiles(opener=opened.append)
    tab = hub.new_tab()
    hub.start_ask(tab=tab, question="문서로 만들어줘")
    card = (await collect(tab, until="approval"))[-1]["data"]
    assert card.get("popup", {}).get("text") == popup
    hub.decide(approval_id=card["id"], decision="approve")
    answer = (await collect(tab, until="answer"))[-1]["data"]
    assert answer["saved_files"][0]["name"] == saved
    await hub.saved_files.open(tab.saved[0])
    assert opened == [str(tmp_path / "저장" / saved)]


def test_popup_is_connected():
    texts = _static_texts()
    assert 'id="notice-popup"' in texts["index.html"] and "showNotice(data.popup.title, data.popup.text)" in texts["app.js"]
