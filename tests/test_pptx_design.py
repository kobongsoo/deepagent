#----------------------------------------------------------------------
# 파워포인트의 차트 · 그림 · 양식 시험 (DA-009 US7 ~ US9)
# - 견본 양식 폴더(DEEPAGENT_PPTX_SAMPLES)가 없으면 그 시험만 건너뜀. 나머지는 시험 안에서 만든 양식으로
#----------------------------------------------------------------------
import glob
import io
import os
import re
import zipfile
from types import SimpleNamespace

import httpx
import pytest
from PIL import Image
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.util import Pt

from da_app.recipes.run_template import find_templates, with_template
from da_app.recipes.maker.template import outline_from_design
from da_app.recipes.store import Recipe
from da_app.registry import load_blocks
from da_app.web.attachments import Attachments
from da_app.web.server import build_web_app
from da_tool_document.office_parts import ContentError
from da_tool_document.pptx_design import open_design
from da_tool_document.pptx_extras import TURN_PICTURES, PictureFinder, describe_extras, load_picture
from da_tool_document.pptx_file import markdown_to_pptx

SAMPLES = sorted(glob.glob(os.path.join(os.environ.get("DEEPAGENT_PPTX_SAMPLES", "/없음"), "*.pptx")))
SALES = "[차트: 막대] 월별 매출\n| 월 | 매출 | 목표 |\n|---|---|---|\n| 1월 | 1,200만원 | 1,000만원 |\n| 2월 | - | 1,500만원 |"


def opened(data):
    return Presentation(io.BytesIO(data))


def charts_of(data):
    return [shape.chart for slide in opened(data).slides for shape in slide.shapes if shape.has_chart]


# 묶음 안의 글까지
def shapes_in(shapes):
    for shape in shapes:
        if shape.shape_type == 6:
            yield from shapes_in(shape.shapes)
        else:
            yield shape


def texts_of(data):
    return "\n".join(shape.text_frame.text for slide in opened(data).slides for shape in shapes_in(slide.shapes) if shape.has_text_frame)


def make_picture(path, size=(400, 200), **options):
    Image.new("RGB", size, (200, 30, 30)).save(path, **options)
    return str(path)


#######################################################################################################
# 차트
#######################################################################################################
def test_chart_keeps_numbers():
    [chart] = charts_of(markdown_to_pptx("# 보고\n\n## 매출\n" + SALES))
    assert [(one.name, list(one.values)) for one in chart.plots[0].series] == [("매출", [1200.0, None]), ("목표", [1000.0, 1500.0])]
    assert list(chart.plots[0].categories) == ["1월", "2월"]
    assert chart.chart_title.text_frame.text == "월별 매출" and chart.has_legend
    assert chart.value_axis.tick_labels.number_format == '#,##0"만원"'


@pytest.mark.parametrize("kind", ["막대", "가로막대", "선", "원", "꺾은선", "세로 막대"])
def test_chart_kinds(kind):
    [chart] = charts_of(markdown_to_pptx(f"## 비중\n- 설명\n\n[차트: {kind}] 비중\n| 이름 | 값 |\n|---|---|\n| 가 | 45.5% |\n| 나 | 54.5% |"))
    assert list(chart.plots[0].series[0].values) == [45.5, 54.5]


# 틀린 숫자를 짐작해 그리지 않음
@pytest.mark.parametrize("text, word", [
    ("[차트: 막대] 가\n| 월 | 값 |\n|---|---|\n| 1월 | [확인 필요] |", "숫자가 아닙니다"),
    ("[차트: 막대] 가\n| 월 | 값 |\n|---|---|\n| 1월 | 3만원 |\n| 2월 | 5원 |", "단위가 섞여"),
    ("[차트: 막대] 가\n글", "바로 아래에"),
    ("[차트: 막대] 가", "바로 아래에"),
    ("[차트: 도넛] 가\n| 월 | 값 |\n|---|---|\n| 1월 | 3 |", "종류는"),
    ("[차트: 원] 가\n| 월 | 값 |\n|---|---|\n| 1월 | -3 |", "원 차트는"),
    ("[차트: 막대] 가\n| 월 | 값 |\n|---|---|\n| 1월 | - |", "숫자가 없습니다"),
])
def test_bad_chart_is_refused(text, word):
    with pytest.raises(ContentError, match=re.escape(word)):
        markdown_to_pptx("## 매출\n" + text)


# 이름이 계산식 · 링크로 바뀌지 않음
def test_chart_labels_are_not_formulas():
    data = markdown_to_pptx("## 가\n[차트: 막대] 가\n| 이름 | =1+1 |\n|---|---|\n| =cmd() | 1 |\n| http://a.b | 2 |")
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        [name] = [name for name in archive.namelist() if name.endswith(".xlsx")]
        with zipfile.ZipFile(io.BytesIO(archive.read(name))) as book:
            sheet = book.read("xl/worksheets/sheet1.xml").decode()
            assert "<f>" not in sheet and "hyperlink" not in sheet


# 코드 블록 안의 줄 · 찾는 곳을 주지 않은 저장(문서중앙화)은 글자 그대로 ([bong][2027-01-01] 워드도 차트를 넣게 됨, DA-009 US10)
def test_chart_line_stays_text_elsewhere():
    from da_tool_document.office_writer import write_file
    assert charts_of(markdown_to_pptx("## 가\n```\n[차트: 막대] 가\n```")) == []
    with zipfile.ZipFile(io.BytesIO(write_file("가.docx", SALES))) as archive:
        assert "[차트: 막대] 월별 매출" in archive.read("word/document.xml").decode()


#######################################################################################################
# 그림
#######################################################################################################
def test_picture_goes_in_without_hidden_data(tmp_path):
    exif = Image.Exif()
    exif[0x010F] = "비밀카메라"
    path = make_picture(tmp_path / "현장 (1).jpg", size=(3000, 1500), exif=exif)
    data = markdown_to_pptx("## 현장\n- 글\n\n![입구](현장 (1).jpg)", finder=PictureFinder({"현장 (1).jpg": path}, []))
    [shape] = [shape for slide in opened(data).slides for shape in slide.shapes if shape.shape_type == 13]
    assert abs(shape.width / shape.height - 2) < 0.02 and shape._element.nvPicPr.cNvPr.get("descr") == "입구"
    with Image.open(io.BytesIO(shape.image.blob)) as image:
        assert max(image.size) == 1920 and len(image.getexif()) == 0
    assert "입구" in texts_of(data)


def test_picture_places(tmp_path):
    folder = tmp_path / "그림"
    (folder / "하위").mkdir(parents=True)
    make_picture(folder / "하위" / "로고.png")
    outside = make_picture(tmp_path / "밖.png")
    os.symlink(outside, folder / "링크.png")
    finder = PictureFinder({}, [str(folder)])
    assert finder.find("로고.PNG").endswith("로고.png")
    for name in ["링크.png", "밖.png", "../밖.png", outside, "", "C:\\가.png"]:
        with pytest.raises(ContentError):
            finder.find(name)
    make_picture(folder / "로고.png")
    with pytest.raises(ContentError, match="2개"):
        PictureFinder({}, [str(folder)]).find("로고.png")


# [bong][2027-01-01] 확장자나 'AI생성' 을 빼고 적어도 하나뿐이면 찾음 · 둘이면 짐작하지 않음 (DA-009 US12)
def test_picture_by_short_name(tmp_path):
    path = make_picture(tmp_path / "표지_AI생성.png")
    for finder in [PictureFinder({"표지_AI생성.png": path}, []), PictureFinder({}, [str(tmp_path)])]:
        assert [finder.find(name) for name in ["표지", "표지.png", "표지_AI생성"]] == [path] * 3
        with pytest.raises(ContentError):
            finder.find("표")
    make_picture(tmp_path / "표지_AI생성.jpg")
    with pytest.raises(ContentError):
        PictureFinder({}, [str(tmp_path)]).find("표지")

def test_broken_picture_is_refused(tmp_path):
    (tmp_path / "가.png").write_bytes(b"<svg/>")
    with pytest.raises(ContentError):
        load_picture(str(tmp_path / "가.png"))


# create_document => 이 대화에 붙인 그림만, 승인 화면에 차트 · 그림이 보임
async def test_create_tool_uses_turn_pictures(tmp_path):
    path = make_picture(tmp_path / "a.png")
    config = {"enabled": ["create"], "create": {"block": "da_tool_document:CreateToolBlock", "output_dir": str(tmp_path / "out")}}
    [loaded] = load_blocks(tools_config=config, ports=None, groups=["all"], index_groups=["all"], notify=lambda text: None)
    args = {"file_name": "보고.pptx", "content": f"# 보고\n\n## 매출\n{SALES}\n\n![로고](로고.png)"}
    [tool] = loaded.tools
    assert loaded.block.approval_reason("create_document", args, []) == ""
    assert "찾을 수 없습니다" in await tool.ainvoke(args)
    token = TURN_PICTURES.set({"로고.png": path})
    try:
        assert "차트 1개, 그림 1개(로고.png) 넣음" in loaded.block.approval_reason("create_document", args, [])
        assert "저장했습니다" in await tool.ainvoke(args)
    finally:
        TURN_PICTURES.reset(token)
    assert describe_extras("글") == ""


#######################################################################################################
# 양식
#######################################################################################################
def add_text(slide, left, top, width, height, text, size, color=None):
    box = slide.shapes.add_textbox(Pt(left), Pt(top), Pt(width), Pt(height))
    run = box.text_frame.paragraphs[0].add_run()
    run.text, run.font.size = text, Pt(size)
    if color is not None:
        run.font.color.rgb = RGBColor.from_string(color)
    return box


# 회사 양식 : 표지 · 목차 · 본문(어두운 바탕 · 로고 · 견본 글 · 차트 · 링크 · 메모) · 감사합니다
def make_design(folder, name="회사양식.pptx"):
    show = Presentation()
    show.slide_width, show.slide_height = Pt(960), Pt(540)
    logo = make_picture(folder / "logo.png", size=(60, 30))
    slides = [show.slides.add_slide(show.slide_layouts[6]) for _ in range(4)]
    add_text(slides[0], 100, 200, 700, 60, "견본 표지 제목", 44)
    add_text(slides[0], 100, 280, 700, 30, "견본 부제", 18)
    add_text(slides[1], 60, 30, 600, 40, "목차", 28)
    body = slides[2]
    body.background.fill.solid()
    body.background.fill.fore_color.rgb = RGBColor(0x10, 0x20, 0x40)
    add_text(body, 60, 30, 500, 40, "견본 본문 제목", 28, "FFFFFF")
    add_text(body, 60, 100, 500, 40, "견본 본문 글입니다", 16, "FFEEDD")
    body.shapes.add_picture(logo, Pt(860), Pt(20))
    body.shapes.add_picture(logo, Pt(400), Pt(250), Pt(200), Pt(100))
    link = add_text(body, 60, 200, 300, 30, "견본 링크", 14).text_frame.paragraphs[0].runs[0]
    link.hyperlink.address = "https://example.com/secret"
    body.notes_slide.notes_text_frame.text = "발표자 비밀 메모"
    add_text(slides[3], 300, 230, 400, 60, "감사합니다", 40)
    for number, slide in enumerate(slides, start=1):
        add_text(slide, 60, 505, 200, 20, "가나다 주식회사", 10, "CCCCCC")
        add_text(slide, 880, 505, 40, 20, str(number), 10)
    show.core_properties.author = "양식 만든 사람"
    path = str(folder / name)
    show.save(path)
    return path


def test_design_is_used_and_samples_are_gone(tmp_path):
    path = make_design(tmp_path)
    before = open(path, "rb").read()
    design = open_design(path)
    assert (design.cover, design.body, design.closing) == (1, 3, 4) and "가나다 주식회사" in design.kept_lines
    text = "# 새 보고\n영업팀\n\n## 매출\n- 많이 팔림\n\n" + SALES + "\n\n## 일정\n- 하나\n- 둘"
    data = markdown_to_pptx(text, design=design)
    slides = list(opened(data).slides)
    assert len(slides) == 4
    shown = texts_of(data)
    assert "견본" not in shown and "목차" not in shown
    assert all(word in shown for word in ["새 보고", "영업팀", "매출", "많이 팔림", "일정", "감사합니다"])
    assert shown.count("가나다 주식회사") == 4
    # 배경 · 로고는 따라오고 가운데 견본 그림은 빠짐. 글은 흰 카드 위의 짙은 글 ([bong][2027-01-01] US13)
    assert slides[1].background.fill.fore_color.rgb == RGBColor(0x10, 0x20, 0x40)
    assert [shape.left for shape in slides[1].shapes if shape.shape_type == 13] == [Pt(860)]
    [box] = [shape for shape in slides[1].shapes if shape.has_text_frame and "많이 팔림" in shape.text_frame.text]
    assert box.text_frame.paragraphs[0].runs[0].font.color.rgb == RGBColor(0x1F, 0x29, 0x37)
    numbers = [shape.text_frame.text for slide in slides for shape in slide.shapes if shape.has_text_frame and shape.left == Pt(880)]
    assert numbers == ["1", "2", "3", "4"]
    # 파일 안 어디에도 견본 글 · 메모 · 링크 · 만든 사람이 없음. 원래 양식은 그대로
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        everything = "".join(archive.read(name).decode("utf-8", "ignore") for name in archive.namelist() if name.endswith((".xml", ".rels")))
    assert all(word not in everything for word in ["견본", "비밀 메모", "example.com", "양식 만든 사람"])
    assert open(path, "rb").read() == before


def test_design_body_can_be_chosen(tmp_path):
    path = make_design(tmp_path)
    assert open_design(path, body=2).body == 2
    with pytest.raises(ContentError, match="고를 수 있는 장"):
        open_design(path, body=4)


def test_unsafe_design_is_refused(tmp_path):
    path = make_design(tmp_path)
    risky = str(tmp_path / "매크로.pptx")
    with zipfile.ZipFile(path) as source, zipfile.ZipFile(risky, "w") as target:
        for info in source.infolist():
            target.writestr(info, source.read(info))
        target.writestr("ppt/vbaProject.bin", b"x")
    with pytest.raises(ContentError, match="매크로"):
        open_design(risky)
    (tmp_path / "깨짐.pptx").write_bytes(b"not a file")
    with pytest.raises(ContentError):
        open_design(str(tmp_path / "깨짐.pptx"))
    empty = Presentation()
    empty.save(str(tmp_path / "빈.pptx"))
    with pytest.raises(ContentError):
        open_design(str(tmp_path / "빈.pptx"))


# '제목 자리' 표시가 있는 보통 양식도 됨
def test_design_with_placeholders(tmp_path):
    show = Presentation()
    cover = show.slides.add_slide(show.slide_layouts[0])
    cover.shapes.title.text, cover.placeholders[1].text = "견본 제목", "견본 부제"
    body = show.slides.add_slide(show.slide_layouts[1])
    body.shapes.title.text, body.placeholders[1].text = "견본 장 제목", "견본 내용입니다"
    path = str(tmp_path / "표준.pptx")
    show.save(path)
    data = markdown_to_pptx("# 새 제목\n부제\n\n## 가\n- 나\n- 다", design=open_design(path))
    shown = texts_of(data)
    assert "견본" not in shown and all(word in shown for word in ["새 제목", "부제", "가", "나", "다"])


# 설정한 양식 => 못 쓰면 알리고 기본 모양으로
def test_design_setting(tmp_path):
    notes = []

    def load(design):
        config = {"enabled": ["create"], "create": {"block": "da_tool_document:CreateToolBlock", "output_dir": str(tmp_path / "out"), "pptx_design": design}}
        [loaded] = load_blocks(tools_config=config, ports=None, groups=["all"], index_groups=["all"], notify=notes.append)
        return loaded.block
    block = load({"file": make_design(tmp_path), "body": 2, "name": "고른것.pptx"})
    assert block.design.body == 2 and "'고른것.pptx' 의 디자인으로" in block.approval_reason("create_document", {"file_name": "가.pptx", "content": "# 가\n\n## 나\n- 다"}, [])
    block = load(str(tmp_path / "없음.pptx"))
    assert block.design is None and len(block.problems()) == 1 and "기본 모양" in notes[-1]


# [bong][2027-01-01] 양식을 골랐는데 '.docx' 로 부르면 거절하지 않고 .pptx 로 (DA-009 FR-062). 양식이 없으면 부른 형식 그대로
def test_design_fixes_extension(tmp_path):
    values = {"block": "da_tool_document:CreateToolBlock", "output_dir": str(tmp_path / "out"), "extensions": [".pptx"]}

    def reason(name, **more):
        config = {"enabled": ["create"], "create": {**values, **more}}
        [loaded] = load_blocks(tools_config=config, ports=None, groups=["all"], index_groups=["all"], notify=lambda text: None)
        return loaded.block.approval_reason("create_document", {"file_name": name, "content": "# 가\n\n## 나\n- 다"}, [])
    design = {"file": make_design(tmp_path), "body": 2, "name": "가.pptx"}
    assert "보고서.pptx" in reason("보고서.docx", pptx_design=design)
    assert reason("보고서.exe", pptx_design=design) == "" and reason("보고서.docx") == ""


def test_design_for_recipe(tmp_path):
    make_design(tmp_path, name="회사_발표양식.pptx")
    make_design(tmp_path, name="다른것.pptx")
    recipe = Recipe(name="문서초안작성", path="", allowed_tools=["create_document"], steps="1. 쓴다\n- 파일은 .docx 로 저장한다")
    config = {"tools": {"create": {}}, "recipes": {"form_dirs": [str(tmp_path)]}}
    rows = find_templates(config=config, recipe=recipe, documents={}, groups=["all"], text="신입 교육 발표자료 만들어줘")
    assert [row["name"] for row in rows] == ["회사_발표양식.pptx", "다른것.pptx"] and rows[0]["is_design"]
    rows = find_templates(config=config, recipe=recipe, documents={}, groups=["all"], text="다른것 양식으로 ppt 만들어줘")
    assert [row["name"] for row in rows] == ["다른것.pptx"]
    assert find_templates(config=config, recipe=recipe, documents={}, groups=["all"], text="출장 보고서 써줘") == []
    config["tools"]["create"]["pptx_design"] = "가.pptx"
    assert find_templates(config=config, recipe=recipe, documents={}, groups=["all"], text="신입 교육 발표자료 만들어줘") == []
    outline = outline_from_design(path=str(tmp_path / "회사_발표양식.pptx"), source="path", name="회사_발표양식.pptx")
    from dataclasses import replace
    assert "알아서 쓴다" not in with_template(recipe=recipe, outline=outline).steps
    assert "알아서 쓴다" in with_template(recipe=replace(recipe, fills_blanks=True), outline=outline).steps
    used = with_template(recipe=recipe, outline=outline)
    assert used.design == {"file": outline.form_path, "body": 3, "name": "회사_발표양식.pptx"} and ".docx" not in used.steps and ".pptx" in used.steps


#######################################################################################################
# 웹 화면
#######################################################################################################
async def test_web_pictures(tmp_path):
    desk = Attachments(config={}, parser=None)
    given = []

    def start_ask(tab, question, recipe_name, pictures=None):
        given.append(pictures)
        return "r_1", ""
    tab = SimpleNamespace(is_busy=lambda: False, evidence={}, attached={})
    hub = SimpleNamespace(tabs={"s_1": tab}, start_ask=start_ask, recipes=None, forms=[])
    app = build_web_app(hub=hub, token="t", read_evidence=None, attachments=desk)
    blob = open(make_picture(tmp_path / "x.png"), "rb").read()
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1", headers={"X-DA-Token": "t"}) as client:
        response = await client.post("/api/attachments", content=blob, headers={"X-File-Name": "logo.png"})
        assert response.status_code == 200 and response.json()["is_picture"]
        key = response.json()["key"]
        response = await client.post("/api/attachments", content=b"broken", headers={"X-File-Name": "bad.png"})
        assert response.status_code == 400 and "bad.png" in response.json()["error"]
        assert len(desk.uploads.files) == 1
        ask = "/api/sessions/s_1/ask"
        assert (await client.post(ask, json={"question": "가", "pictures": [key]})).status_code == 202
        [(name, path)] = given[0].items()
        assert name == "logo.png" and os.path.isfile(path)
        for wrong, status in [(["p_없음"], 404), ("가", 400), ([1], 400), ([key] * 11, 400)]:
            assert (await client.post(ask, json={"question": "가", "pictures": wrong})).status_code == status
        assert (await client.delete(f"/api/attachments/{key}")).status_code == 204 and not os.path.exists(path)
    desk.aclose()


#######################################################################################################
# 공개 견본 양식 (이 컴퓨터에만 있음)
#######################################################################################################
@pytest.mark.parametrize("path", SAMPLES, ids=[os.path.basename(path) for path in SAMPLES])
def test_real_samples(path):
    design = open_design(path)
    long_text = "\n".join(f"- {number}번째 할 일은 담당자와 함께 현장을 확인하고 결과를 정리하는 것" for number in range(1, 25))
    text = f"# 새로 쓴 표지 제목입니다\n새로 쓴 부제\n\n## 매출 정리\n- 많이 팔림\n\n{SALES}\n\n## 할 일\n{long_text}"
    data = markdown_to_pptx(text, design=design)
    show = opened(data)
    shown = texts_of(data)
    squeezed = re.sub(r"\s", "", shown)
    for word in ["새로 쓴 표지 제목입니다", "새로 쓴 부제", "매출 정리", "많이 팔림", "24번째 할 일은", "할 일 (2)"]:
        assert re.sub(r"\s", "", word) in squeezed, word
    # 견본 글 => 남긴다고 알린 것 말고는 없음
    kept = [re.sub(r"\s", "", line) for line in design.kept_lines]
    new_words = re.sub(r"\s", "", text)
    for slide in show.slides:
        for shape in shapes_in(slide.shapes):
            if not shape.has_text_frame:
                continue
            for line in shape.text_frame.text.split("\n"):
                line = re.sub(r"\s|\(\d\)$", "", line)
                is_known = line in new_words or any(line in one for one in kept) or re.fullmatch(r"\W*\d+\W*", line)
                assert line == "" or is_known, line
    # 새로 넣은 상자끼리 겹치지 않고 화면 안에 있음
    for slide in show.slides:
        ids = [shape.shape_id for shape in slide.shapes]
        assert len(ids) == len(set(ids))
        bottom = 0
        for shape in sorted((one for one in slide.shapes if one.name.startswith(("내용", "차트", "TextBox")) or one.has_chart), key=lambda one: one.top):
            if shape.has_text_frame and shape.name.startswith("TextBox") and "번째" not in shape.text_frame.text and "팔림" not in shape.text_frame.text:
                continue
            assert shape.top >= bottom - 1 and shape.top + shape.height <= show.slide_height and shape.left + shape.width <= show.slide_width
            bottom = shape.top + shape.height


# 틀에 글자로 적힌 쪽 번호 · 파란 안내 글
def test_design_layout_number_and_guide_color(tmp_path):
    show = Presentation(make_design(tmp_path))
    blue = add_text(show.slides[0], 0, 0, 10, 10, "가", 8)                  # 표지 제목을 안내 색으로
    blue._element.getparent().remove(blue._element)
    show.slides[0].shapes[0].text_frame.paragraphs[0].runs[0].font.color.rgb = RGBColor(0, 0, 0xFF)
    number = add_text(show.slides[2], 400, 510, 60, 20, "- 1 -", 10)._element
    show.slides[2].slide_layout.shapes._spTree.append(number)
    path = str(tmp_path / "번호.pptx")
    show.save(path)
    slides = opened(markdown_to_pptx("# 새 제목\n\n## 가\n- 나", design=open_design(path))).slides
    # 틀의 것은 없애고 장마다 진짜 번호로 (한 번씩만)
    for index, slide in enumerate(slides, start=1):
        numbers = [shape for shape in slide.shapes if shape.has_text_frame and 'type="slidenum"' in shape._element.xml]
        assert [re.findall(r"<a:t>(.*?)</a:t>", shape._element.xml) for shape in numbers] == [["- ", str(index), " -"]]
    assert all("- 1 -" not in shape.text_frame.text for shape in slides[1].slide_layout.shapes if shape.has_text_frame)
    [title] = [shape for shape in slides[0].shapes if shape.has_text_frame and shape.text_frame.text == "새 제목"]
    assert title.text_frame.paragraphs[0].runs[0].font.color.type is None
