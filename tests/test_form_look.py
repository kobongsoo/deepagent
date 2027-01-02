#----------------------------------------------------------------------
# 양식 미리보기 (DA-044 US13) — 파워포인트 · 워드 · 한글의 생김새를 그릴 거리로
# - 양식은 여기서 지어 만든다 (실제 양식은 저장소에 담지 않음)
#----------------------------------------------------------------------
import asyncio
import io
import re
import zipfile
from pathlib import Path

import pytest
from docx import Document
from docx.shared import Pt, RGBColor
from PIL import Image
from pptx import Presentation
from pptx.dml.color import RGBColor as SlideColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.util import Pt as SlidePt

import da_app.web as web
from da_app.recipes import RecipeError
from da_app.recipes.run_template import find_form
from da_app.web.run_template import RunTemplates
from da_tool_document.form_look import draw_form
from da_tool_document.hwpx_file import markdown_to_hwpx
from da_tool_document.office_parts import ContentError
from da_tool_document.pptx_extras import PictureFinder
from da_tool_document.pptx_file import markdown_to_pptx
from maker_fakes import maker_config

STATIC = Path(web.__file__).parent / "static"


# 마디와 그 안의 것들을 모두
def every(nodes:list)->list:
    return [one for node in nodes for one in [node, *every(node.get("nodes", []))]]


def nodes_of(look:dict, tag:str="")->list:
    return [one for page in look["pages"] for one in every(page["nodes"]) if tag in ("", one["tag"])]


def words_of(look:dict)->str:
    return "".join(one.get("text", "") for one in nodes_of(look))


def save(path, document)->str:
    document.save(str(path))
    return str(path)


def red_png()->io.BytesIO:
    buffer = io.BytesIO()
    Image.new("RGB", (40, 20), "#E60000").save(buffer, "PNG")
    buffer.seek(0)
    return buffer


def quote_docx(path)->str:
    document = Document()
    run = document.add_paragraph().add_run("견적서")
    run.bold, run.font.size, run.font.color.rgb = True, Pt(20), RGBColor(0x1F, 0x4E, 0x79)
    table = document.add_table(rows=3, cols=3, style="Table Grid")
    table.cell(0, 0).merge(table.cell(0, 1)).text = "받는 분"
    table.cell(1, 2).merge(table.cell(2, 2)).text = "비고"
    document.add_picture(red_png(), width=Pt(80))
    document.add_page_break()
    document.add_paragraph("둘째 쪽")
    return save(path, document)


def deck_pptx(path)->str:
    show = Presentation()
    cover = show.slides.add_slide(show.slide_layouts[0])
    cover.shapes.title.text = "회사 소개"
    body = show.slides.add_slide(show.slide_layouts[1])
    body.shapes.title.text = "본문 제목"
    body.placeholders[1].text = "첫째 내용"
    box = body.shapes.add_shape(MSO_SHAPE.OVAL, SlidePt(10), SlidePt(300), SlidePt(50), SlidePt(50))
    box.fill.solid()
    box.fill.fore_color.rgb = SlideColor(0xE6, 0, 0)
    body.shapes.add_picture(red_png(), SlidePt(100), SlidePt(400), SlidePt(40), SlidePt(20))
    return save(path, show)


def test_docx_look(tmp_path):
    look = draw_form(quote_docx(tmp_path / "견적서.docx"))
    assert [page["label"] for page in look["pages"]] == ["1쪽", "2쪽"] and not look["is_cut"]
    title = next(one for one in nodes_of(look, "span") if one.get("text") == "견적서")
    assert title["style"]["fontSize"] == "20px" and title["style"]["fontWeight"] == "700" and title["style"]["color"] == "#1F4E79"
    cells = nodes_of(look, "td")
    assert len(cells) == 7 and cells[0]["colSpan"] == 2 and [one.get("rowSpan") for one in cells].count(2) == 1
    assert all("solid" in cells[0]["style"][side] for side in ["borderTop", "borderLeft"])            # 표 스타일(Table Grid)의 선
    picture, = nodes_of(look, "img")
    assert picture["src"].startswith("data:image/jpeg;base64,") and picture["style"]["width"] == "80px"
    assert "둘째 쪽" in "".join(one.get("text", "") for one in every(look["pages"][1]["nodes"]))


def test_hwpx_look(tmp_path):
    path = tmp_path / "보고서.hwpx"
    path.write_bytes(markdown_to_hwpx("# 결과보고서\n\n본문 **굵게**\n\n| 구분 | 금액 |\n|---|---|\n| 공급가액 | 100 |\n"))
    look = draw_form(str(path))
    assert words_of(look).replace("\u200b", "").startswith("결과보고서") and "공급가액" in words_of(look)
    assert len(nodes_of(look, "td")) == 4 and all("borderTop" in one["style"] for one in nodes_of(look, "td"))
    assert any(one["style"].get("fontWeight") == "700" for one in nodes_of(look, "span") if one.get("text") == "굵게")
    assert look["pages"][0]["height"] > look["pages"][0]["width"] > 500


def test_pptx_look(tmp_path):
    look = draw_form(deck_pptx(tmp_path / "회사양식.pptx"))
    assert [page["label"] for page in look["pages"]] == ["1장 · 표지로 씀", "2장 · 본문으로 씀"]
    assert all(page["is_fixed"] for page in look["pages"]) and "첫째 내용" in words_of(look)
    title = next(one for one in nodes_of(look, "span") if one.get("text") == "본문 제목")
    assert title["style"]["fontSize"] == "44px"                                                       # 마스터에서 물려받은 크기
    oval = next(one for one in nodes_of(look, "div") if one.get("style", {}).get("borderRadius") == "50%")
    assert oval["style"]["backgroundColor"] == "#E60000" and oval["style"]["left"] == "10px"
    assert len(nodes_of(look, "img")) == 1


# 서버가 적는 태그 · 스타일은 화면이 허락한 것 안에 있어야 함 (빠지면 조용히 안 그려짐)
def test_screen_allows_what_server_sends(tmp_path):
    script = (STATIC / "form_look.js").read_text(encoding="utf-8")
    tags = set(re.findall(r'"(\w+)"', re.search(r"LOOK_TAGS = new Set\(\[(.*?)\]", script, re.DOTALL).group(1)))
    styles = set(re.findall(r'"(\w+)"', re.search(r"LOOK_STYLES = new Set\(\[(.*?)\]", script, re.DOTALL).group(1)))
    written = set()
    folder = Path(draw_form.__code__.co_filename).parent
    for name in ["look_docx.py", "look_hwpx.py", "look_pptx.py"]:
        source = (folder / name).read_text(encoding="utf-8")
        written |= set(re.findall(r'"((?:border|background|margin|padding|font|text|min|max|flex|justify|align|line|letter|vertical|white|writing|clip|box)[A-Z]\w+)"', source))
    assert written - styles - {"lineShape", "lineSpacing", "textWrap", "textMargin", "borderFill", "fontRef", "lineRule", "lineBreak", "borderFillIDRef", "textColor", "fontScale"} == set()
    for path in [quote_docx(tmp_path / "가.docx"), deck_pptx(tmp_path / "나.pptx")]:
        for one in nodes_of(draw_form(path)):
            assert one["tag"] in tags and set(one.get("style", {})) <= styles
    assert "innerHTML" not in script


# 양식에 든 글은 글로만, 바깥 주소는 싣지 않음
def test_text_stays_text(tmp_path):
    document = Document()
    document.add_paragraph("<img src=x onerror=alert(1)>")
    look = draw_form(save(tmp_path / "글.docx", document))
    assert "<img src=x onerror=alert(1)>" in words_of(look) and nodes_of(look, "img") == []


def test_outside_entity_is_not_read(tmp_path):
    secret = tmp_path / "비밀.txt"
    secret.write_text("읽히면 안 됨", encoding="utf-8")
    path = tmp_path / "나쁜.docx"
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("word/document.xml", f'<!DOCTYPE a [<!ENTITY x SYSTEM "{secret.as_uri()}">]><w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                         '<w:body><w:p><w:r><w:t>앞&x;뒤</w:t></w:r></w:p></w:body></w:document>')
    assert "읽히면" not in words_of(draw_form(str(path)))


@pytest.mark.parametrize("name", ["가.docx", "나.hwpx", "다.pptx"])
def test_broken_file_tells_why(tmp_path, name):
    (tmp_path / name).write_bytes(b"PK broken")
    with pytest.raises(ContentError, match="열 수 없습니다|읽을 수 없습니다"):
        draw_form(str(tmp_path / name))


def test_long_form_is_cut(tmp_path, monkeypatch):
    import da_tool_document.look_docx as look_docx
    monkeypatch.setattr(look_docx, "MAX_NODES", 50)
    document = Document()
    for index in range(100):
        document.add_paragraph(f"{index}째 줄")
    look = draw_form(save(tmp_path / "긴.docx", document))
    assert look["is_cut"] and "0째 줄" in words_of(look) and "99째 줄" not in words_of(look)


# 프로그램이 붙인 칸 표시는 감추고, 사람이 적어 둔 것은 그대로
def test_marks_are_hidden(tmp_path):
    document = Document()
    document.add_paragraph("{{작성일}}")
    document.add_paragraph("{{표1-2-3}}")
    path = save(tmp_path / "칸.docx", document)
    assert "{{작성일}}" in words_of(draw_form(path)) and "표1" not in words_of(draw_form(path))
    assert "{{" not in words_of(draw_form(path, is_made=True))


#----------------------------------------------------------------------
# 웹의 길 (RunTemplates.look)
#----------------------------------------------------------------------
def test_look_by_folder_name_and_key(tmp_path):
    forms = tmp_path / "양식"
    forms.mkdir()
    quote_docx(forms / "견적서.docx")
    config = maker_config(tmp_path)
    config["recipes"]["form_dirs"] = [str(forms)]
    config["tools"].setdefault("create", {})["templates"] = {"견적": {"file": str(forms / "견적서.docx")}, "옛공문": {"file": str(forms / "옛공문.hwp")}}

    async def work():
        desk = RunTemplates(config=config, parser=None, store=None, groups=["all"])
        import hashlib
        form_id = "file:" + hashlib.sha256(str(forms / "견적서.docx").encode("utf-8")).hexdigest()[:16]
        assert find_form(config=config, template_id=form_id) != ""
        # 1) 양식 폴더 · 등록된 양식 => 고른 것은 바뀌지 않음
        for template_id in [form_id, "registered:견적"]:
            look = await desk.look(template_id=template_id)
            assert len(look["pages"]) == 2 and look["note"] == "" and desk.snapshot()["template"] is None
        # 2) 그릴 수 없는 형식 · 없는 것
        assert ".hwp 형식은" in (await desk.look(template_id="registered:옛공문"))["note"]
        for wrong in ["registered:없음", "mine:../비밀", "file:0000", str(forms / "견적서.docx"), ""]:
            with pytest.raises(RecipeError):
                await desk.look(template_id=wrong)

        # 3) 올린 파일 => 번호표로만
        async def chunks():
            yield Path(deck_pptx(tmp_path / "올림.pptx")).read_bytes()
        await desk.upload(chunks=chunks(), name="올림.pptx", size_hint=0)
        look = await desk.look(key=desk.key)
        assert look["name"] == "올림.pptx" and "본문으로 씀" in look["pages"][1]["label"]
        with pytest.raises(RecipeError, match="다시 골라"):
            await desk.look(key="t_옛번호")
        await desk.aclose()
    asyncio.run(work())


def test_page_has_look_script_before_users():
    page = (STATIC / "index.html").read_text(encoding="utf-8")
    assert page.index("form_look.js") < page.index("run_template.js") < page.index("static/app.js") and 'id="look-wide"' in page


# 아이콘(선으로 그린 자유 곡선)은 네모가 아니라 그 선으로 => 화면이 받는 글자만 씀
def test_icon_is_drawn_by_its_lines(tmp_path):
    path = tmp_path / "가.pptx"
    text = "# 안내\n\n## 목표\n- **시장 기회**: 커진다\n- **기술 과제**: 많다\n- **일정**: 짧다"
    path.write_bytes(markdown_to_pptx(text, finder=PictureFinder({}, [])))
    found = [row for row in nodes_of(draw_form(str(path), is_form=False)) if row["tag"] == "path"]
    assert len(found) >= 3
    assert all(re.fullmatch(r"[MLCAZ0-9 \-]+", row["d"]) and re.match(r"#|rgba\(", row["stroke"]) for row in found)
