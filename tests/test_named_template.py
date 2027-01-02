#----------------------------------------------------------------------
# 말로 부른 템플릿 · 템플릿 목록(index.md) · 고르는 칸 없애기 시험 (DA-044 US14 ~ US16)
# - 실행 : .venv/bin/python -m pytest -q tests/test_named_template.py
#----------------------------------------------------------------------
import asyncio
import re
from pathlib import Path

import pytest

from da_app.recipes.match import QuickEmbedder, RecipeMatcher
from da_app.recipes.named_template import TemplateFinder, is_asking_template
from da_app.recipes.template_index import read_template_index, update_template_index
from da_core import PortError

STATIC = Path(__file__).parent.parent / "packages/da_app/da_app/web/static"
FILES = ["pptx/노보엠시스템플릿.pptx", "pptx/발표서식_일러스트_01.pptx", "pptx/발표서식_일러스트_02.pptx", "pptx/발표서식_사진_02.pptx",
         "docx/거래명세서.docx", "hwpx/거래명세서.hwpx", "docx/출장보고서.docx", "docx/결과보고서.docx", "docx/공문.docx"]


def make_folder(tmp_path)->Path:
    folder = tmp_path / "양식"
    for name in FILES:
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_bytes(b"x")
    return folder


def finder_of(tmp_path, embedder=None)->TemplateFinder:
    return TemplateFinder(config={"tools": {}, "recipes": {"form_dirs": [str(make_folder(tmp_path))], "make": {"template_dir": str(tmp_path / "내것")}}}, embedder=embedder)


# 목록 한 줄의 빈 칸 채우기
def write_note(tmp_path, stem:str, names="", about="", fits=""):
    path = tmp_path / "양식" / "index.md"
    text = re.sub(rf"(\| {re.escape(stem)} \| [^|]* \|).*", rf"\1 {names} | {about} | {fits} |", path.read_text(encoding="utf-8"))
    path.write_text(text, encoding="utf-8")


#----------------------------------------------------------------------
# 이름으로 찾기 (US14)
#----------------------------------------------------------------------
@pytest.mark.parametrize("text, expected, is_sure", [
    ("문서 초안을 작성해 주는데 노브 MCC 템플릿으로 해줘", "노보엠시스템플릿.pptx", True),          # 말로 입력하면 이렇게 적힘
    ("경조사 규정 초안 작성해줘. 노보엠시스 템플릿으로", "노보엠시스템플릿.pptx", True),
    ("노보엠시스템플릿으로 경조사 규정 정리해줘", "노보엠시스템플릿.pptx", True),
    ("템플릿은 노보엠씨스로 해줘. 경조사 규정", "노보엠시스템플릿.pptx", True),
    ("일러스트 1번 템플릿으로 발표자료 만들어줘", "발표서식_일러스트_01.pptx", True),
    ("사진 2 탬플릿으로 해줘", "발표서식_사진_02.pptx", True),
    ("일러스트 템플릿으로 발표자료 만들어줘", "발표서식_일러스트_01.pptx", False),                    # 둘이라 고르게
    ("거래명세서 양식으로 써줘", "거래명세서.docx", True),
    ("거래명세서 한글 양식으로 써줘", "거래명세서.hwpx", True),
    ("출장 보고서 양식으로 부산 출장 보고서 써줘", "출장보고서.docx", True),
])
def test_named_template_is_found(tmp_path, text, expected, is_sure):
    found = asyncio.run(finder_of(tmp_path).find(text))
    assert found.rows[0]["name"] == expected and found.is_sure == is_sure and str(tmp_path) not in str(found.rows)


# 이름을 부른 것이 아니면 예전처럼. 파워포인트를 달라고 했으면 워드 양식은 쓰지 않음
@pytest.mark.parametrize("text", ["보고서 양식으로 써줘", "안내문 양식으로 써줘", "이 템플릿으로 해줘", "첨부한 템플릿으로 해줘", "체육대회 안내문 써줘",
                                  "휴가 규정으로 안내 문서를 템플릿에 맞춰 써줘", "공문 양식으로 ppt 만들어줘", ""])
def test_not_a_name(tmp_path, text):
    found = asyncio.run(finder_of(tmp_path).find(text))
    assert found.said == "" and found.rows == []


def test_missing_name_offers_others(tmp_path):
    found = asyncio.run(finder_of(tmp_path).find("삼성전자 템플릿으로 발표자료 만들어줘"))
    assert found.is_missing and not found.is_sure and found.said == "삼성전자" and len(found.rows) > 0


#----------------------------------------------------------------------
# 목록 파일 (US16)
#----------------------------------------------------------------------
def test_index_keeps_what_people_wrote(tmp_path):
    folder = str(make_folder(tmp_path))
    path = tmp_path / "양식" / "index.md"
    assert update_template_index(folder, FILES) == str(path) and update_template_index(folder, FILES) == ""
    assert "| 거래명세서 | docx, hwpx |  |  |  |" in path.read_text(encoding="utf-8")
    write_note(tmp_path, "노보엠시스템플릿", "회사 템플릿, NOVOMSYS", "빨강 \\\\| 회색 띠", "제안서, 회사 소개")
    path.write_text(path.read_text(encoding="utf-8") + "\n내가 적은 메모\n", encoding="utf-8")
    # 새 파일 · 지운 파일 => 사람이 적은 것은 그대로
    assert update_template_index(folder, [name for name in FILES if "공문" not in name] + ["새 양식.docx"]) == str(path)
    text = path.read_text(encoding="utf-8")
    assert "| 공문 | 파일 없음 |" in text and "| 새 양식 | docx |" in text and text.rstrip().endswith("내가 적은 메모")
    note = read_template_index(folder)["노보엠시스템플릿"]
    assert (note.names, note.about, note.fits) == (["회사 템플릿", "NOVOMSYS"], "빨강 | 회색 띠", ["제안서", "회사 소개"])
    assert list((tmp_path / "양식").glob(".index-*")) == []


# [bong][2027-01-01] 템플릿은 pptx · hwpx · docx 만 (DA-010 FR-036) => 이름으로도 추천으로도 나오지 않고, 목록에 새 줄도 안 생김
# 전에 적힌 줄은 사람이 쓴 글까지 그대로
def test_other_formats_are_not_templates(tmp_path):
    finder = finder_of(tmp_path)
    folder = tmp_path / "양식"
    others = ["점검표.pdf", "점검표2.xlsx", "옛서식.hwp", "공문.pdf"]
    for name in others:
        (folder / name).write_bytes(b"x")
    update_template_index(str(folder), FILES + ["옛서식.hwp"])
    write_note(tmp_path, "옛서식", "옛날 것", "내가 적음", "점검")
    for text in ["점검표 템플릿으로 보고서 써줘", "옛서식 템플릿으로 써줘", "옛날 것 템플릿으로 써줘"]:
        found = asyncio.run(finder.find(text))
        assert not found.is_sure and all(row["name"] not in others for row in found.rows), text
    assert all(row["name"] not in others for row in asyncio.run(finder.recommend("점검표 템플릿 추천해줘")))
    assert asyncio.run(finder.find("공문 양식으로 써줘")).rows[0]["name"] == "공문.docx"
    text = (folder / "index.md").read_text(encoding="utf-8")
    assert "| 옛서식 | hwp | 옛날 것 | 내가 적음 | 점검 |" in text and "점검표" not in text and "| 공문 | docx |" in text
    for name in others:
        assert (folder / name).read_bytes() == b"x"


def test_index_of_others_is_untouched(tmp_path):
    folder = make_folder(tmp_path)
    path = folder / "index.md"
    path.write_text("# 내 글\n| 템플릿 | 설명 |\n|---|---|\n", encoding="utf-8")
    assert update_template_index(str(folder), FILES) == "" and read_template_index(str(folder)) == {}
    path.unlink()
    outside = tmp_path / "밖.md"
    outside.write_text("밖", encoding="utf-8")
    path.symlink_to(outside)
    assert update_template_index(str(folder), FILES) == "" and outside.read_text(encoding="utf-8") == "밖"
    empty = tmp_path / "빈곳"
    empty.mkdir()
    assert update_template_index(str(empty), []) == "" and list(empty.iterdir()) == []


def test_index_words_find_and_recommend(tmp_path):
    finder = finder_of(tmp_path)
    asyncio.run(finder.find("아무 템플릿으로 만들어줘"))                     # 목록이 만들어짐
    write_note(tmp_path, "노보엠시스템플릿", "회사 템플릿, NOVOMSYS", "빨강 띠", "사내 규정")
    write_note(tmp_path, "발표서식_일러스트_02", "컴퓨터 그림", "청록색", "AI, 시장 조사")
    for text, name in [("회사 템플릿으로 경조사 안내 만들어줘", "노보엠시스템플릿.pptx"), ("novomsys 템플릿으로 해줘", "노보엠시스템플릿.pptx"),
                       ("컴퓨터 그림 템플릿으로 해줘", "발표서식_일러스트_02.pptx"), ("AI 현황 발표자료 만들어줘. 템플릿은 알아서 골라줘", "발표서식_일러스트_02.pptx")]:
        found = asyncio.run(finder.find(text))
        assert found.is_sure and found.rows[0]["name"] == name, text
    rows = asyncio.run(finder.recommend("AI 시장 조사 발표자료 템플릿 추천해줘"))
    assert rows[0]["name"] == "발표서식_일러스트_02.pptx" and rows[0]["about"] == "청록색" and all(row["name"].endswith(".pptx") for row in rows)


# 뜻 점수로 추천. 고치지 않은 줄은 다시 셈하지 않고, 서버가 꺼져 있거나 멈춰 있으면 낱말로
def test_recommend_by_meaning(tmp_path, monkeypatch):
    class Embedder:
        def __init__(self, mode):
            self.mode, self.sent = mode, []

        async def embed(self, texts):
            self.sent.append(len(texts))
            if self.mode == "꺼짐":
                raise PortError("embed", "붙지 못함")
            if self.mode == "멈춤":
                await asyncio.sleep(30)
            return [[1.0, 0.0] if "사진" in text or "바다" in text else [0.0, 1.0] for text in texts]
    embedder = Embedder("켜짐")
    finder = finder_of(tmp_path, embedder)
    for _ in range(2):
        rows = asyncio.run(finder.recommend("바다 이야기 발표자료"))
        assert rows[0]["name"] == "발표서식_사진_02.pptx"
    assert embedder.sent[0] > 1 and embedder.sent[1] == 1
    monkeypatch.setattr("da_app.recipes.match.EMBED_WAIT_SEC", 0.05)
    for mode in ["꺼짐", "멈춤"]:
        embedder = Embedder(mode)
        finder = TemplateFinder(config=finder.config, embedder=QuickEmbedder(embedder))
        for _ in range(3):
            assert asyncio.run(finder.recommend("출장보고서"))[0]["name"] == "출장보고서.docx"
        assert len(embedder.sent) == 1                       # 한 번 못 붙으면 잠시 묻지 않음


@pytest.mark.parametrize("text, expected", [
    ("발표자료 템플릿 추천해줘", True), ("어떤 템플릿이 있어?", True), ("템플릿 목록 보여줘", True), ("회사 소개에 쓸 템플릿 추천", True),
    ("템플릿 추천해서 만들어줘", False), ("노보엠시스 템플릿으로 해줘", False), ("양식은 어디서 받아?", False), ("템플릿이 뭐야?", False),
])
def test_asking_template(text, expected):
    assert is_asking_template(text) == expected


#----------------------------------------------------------------------
# 레시피도 말로 (US15)
#----------------------------------------------------------------------
@pytest.mark.parametrize("text, expected", [
    ("경조사 규정을 노보엠시스 템플릿으로", ["문서초안작성"]), ("노보엠시스 템플릿으로 해줘", ["문서초안작성"]), ("교육 자료 만들어줘. 템플릿은 알아서 찾아서 해줘", ["문서초안작성"]),
    ("숙박비확인 레시피로 해줘", ["숙박비확인"]), ("없는것 레시피로 해줘", []), ("출장보고 레시피 만들어줘", []), ("휴가신청서 양식 어디 있어?", []),
])
def test_recipe_by_words(tmp_path, text, expected):
    from test_recipe_quick import match_config
    config = match_config(tmp_path)
    path = tmp_path / "레시피" / "문서초안작성" / "SKILL.md"                # 실제 레시피처럼 '템플릿' 도 부르는 말로
    path.write_text(path.read_text(encoding="utf-8").replace("양식\n", "양식, 템플릿\n"), encoding="utf-8")
    assert [recipe.name for recipe in asyncio.run(RecipeMatcher(config=config).find(text))] == expected


# 고르는 칸은 없고, 이름표는 평소에 숨어 있음. 화면 글이 없는 칸을 찾지 않음
# '일러스트 템플릿' 은 그려 달라는 말이 아님
def test_picture_template_is_not_drawing(tmp_path):
    from test_recipe_quick import add_recipe, match_config
    config = match_config(tmp_path)
    config["tools"]["enabled"] = ["create", "image"]
    add_recipe(tmp_path, "그림만들기", "description: 그림\nexamples: 일러스트, 그림\nallowed-tools: create_image")
    matcher = RecipeMatcher(config=config)
    for text in ["일러스트 1번 템플릿으로 보고서 만들어줘", "AI 시장 발표자료 만들어줘. 그림은 넣지 마", "그림 없이 발표자료 만들어줘", "이미지는 빼고 보고서 만들어줘"]:
        assert "그림만들기" not in [recipe.name for recipe in asyncio.run(matcher.find(text))], text
    assert [recipe.name for recipe in asyncio.run(matcher.find("일러스트 그려줘"))] == ["그림만들기"]


def test_screen_has_no_choosers():
    page = (STATIC / "index.html").read_text(encoding="utf-8")
    form = page[page.index('<form id="ask-form"'):page.index("</form>", page.index('<form id="ask-form"'))]
    assert 'id="recipe"' not in page and 'id="run-template"' not in page
    for row in ["recipe-row", "run-template-row"]:
        assert re.search(rf'id="{row}" class="recipe-row" hidden', form)
    for name in ["app.js", "run_template.js", "attach.js"]:
        for found in re.findall(r'getElementById\("([^"]+)"\)', (STATIC / name).read_text(encoding="utf-8")):
            assert f'id="{found}"' in page, (name, found)
