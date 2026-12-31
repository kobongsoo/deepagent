#----------------------------------------------------------------------
# 문서 템플릿 받기의 시험 (DA-044 US3) — 항목만 가져오고 본문은 남기지 않음
#----------------------------------------------------------------------
import asyncio
import os
from types import SimpleNamespace

import pytest

from da_app.app import App
from da_app.recipes import Recipe, RecipeError, check_tools, find_recipe
from da_app.recipes.maker.flow import RecipeMaker
from da_app.recipes.maker.template import (Outline, OutlineItem, find_items, keep_items_in_text, list_templates, locate_template, open_named_template,
                                           outline_from_file, outline_from_text, save_my_template)
from docx_samples import simple_form
from maker_fakes import ANSWERS, IDEA, STEPS, FakeModel, FakeRun, maker_config

NAMES = ["목적", "일정", "결과", "비용"]
MARKED = "# 부산 출장 보고\n## 목적\n설비 점검\n## 일정\n| 날짜 | 장소 |\n|---|---|\n| 3월 1일 | 부산 |\n## 결과\n홍길동 과장이 마침\n## 비용\n1,250,000원\n"
NUMBERED = "부산 출장 보고\n\n1. 목적\n\n설비를 점검한다.\n\n2. 일정\n\n3월 1일에 갔다.\n\n3. 결과\n\n잘 마쳤다.\n\n4. 비용\n\n1,250,000원\n"
PLAIN = "출 장 보 고 서\n\n목적\n\n설비를 점검하였습니다.\n\n일정\n\n3월 1일에 다녀왔습니다.\n\n결과\n\n잘 마쳤습니다.\n\n비용\n\n모두 1,250,000원입니다.\n\n홍길동 (서명)\n"
LABELED = "부산 출장 보고\n목적: 설비 점검\n일정: 3월 1일\n결과: 마침\n비용: 1,250,000원\n"


class TextParser:
    def __init__(self, text):
        self.text = text

    async def read_text(self, path, timeout_sec, max_ocr_pages):
        return SimpleNamespace(text=self.text)


@pytest.mark.parametrize("text", [MARKED, NUMBERED, PLAIN, LABELED])
def test_same_items_from_any_shape(text):
    items, _ = find_items(text)
    assert [item.name for item in items] == NAMES


def test_direct_text_and_columns():
    assert outline_from_text("1. 목적\n□ 일정 | 날짜 | 장소\n- 결과\n비용").names() == NAMES
    assert outline_from_text("목적, 일정, 결과, 비용").names() == NAMES
    assert outline_from_text("일정 | 날짜 | 장소\n목적").items[0].columns == ["날짜", "장소"]
    assert find_items(MARKED)[0][1].columns == ["날짜", "장소"]
    with pytest.raises(RecipeError):
        outline_from_text(" \n ")


def test_own_content_in_headings_is_left_out():
    items, notes = find_items("## 홍길동 과장 출장\n가\n## 목적\n나\n## 2026년 3월 1일 일정\n다\n## 결과\n라\n")
    assert [item.name for item in items] == ["목적", "결과"] and "2개는 뺐습니다" in notes[0]
    items, notes = find_items("".join(f'## 항목{number}번째\n가\n' for number in "가나다라마바사아자차카타파하거너더러머버서어저"))
    assert len(items) == 20 and "앞의 20개만" in notes[0]
    _, notes = find_items("## 목적\n가\n## 목적\n나\n")
    assert "같은 이름" in notes[0]


def test_model_items_must_be_in_document(tmp_path):
    text = "이 글에는 제목이 따로 없고 추진 배경과 기대 효과를 줄글로 적었습니다.\n"
    asked:list = []

    async def ask_items(document):
        asked.append(document)
        return ["추진 배경", "기대 효과", "예산 계획", 3]
    outline = asyncio.run(outline_from_file(parser=TextParser(text), path="/x/가.pdf", source="upload", ask_items=ask_items))
    assert outline.names() == ["추진 배경", "기대 효과"] and len(asked) == 1 and "AI 가 찾은" in outline.notes[0]
    assert keep_items_in_text(["추진배경"], text) == ["추진배경"]
    for ask in [None, ask_items]:
        body = "줄글만 있는 문서입니다. 항목이 없습니다."
        with pytest.raises(RecipeError, match="항목을 찾지 못했습니다"):
            asyncio.run(outline_from_file(parser=TextParser(body), path="/x/가.pdf", source="upload", ask_items=ask))


def test_body_never_reaches_model_or_recipe(tmp_path):
    outline = asyncio.run(outline_from_file(parser=TextParser(MARKED), path="/x/가.pdf", source="upload"))
    assert len(outline.marks) == 2 and "가져왔습니다" in outline.notes[-1]
    model = FakeModel(IDEA, STEPS, STEPS, STEPS)
    old_text = "## 목적\n가\n## 일정\n나\n## 결과\n다\n## 비용\n125만원"              # 옛 금액이 새 초안에 나옴
    maker = RecipeMaker(config=maker_config(tmp_path), model=model, run=FakeRun(lambda recipe, sample: None if sample.role == "absent" else old_text))

    async def work():
        await maker.start(text="출장 보고 초안 레시피", outline=outline)
        await maker.answer(ANSWERS)
        await maker.test()
    asyncio.run(work())
    seen = "\n".join(model.seen) + maker.draft.text() + str(outline.row())
    for secret in ["홍길동", "1,250,000", "125만", "설비 점검", "3월 1일"]:
        assert secret not in seen
    assert maker.stage == "failed" and any("옛 문서의 값" in reason for reason in maker.states[0].reasons)


def test_form_recipe_keeps_copy_of_form(tmp_path):
    form_path = tmp_path / "보고.docx"
    form_path.write_bytes(simple_form(["{{제목}}", "결과", "{{결과}}"]))
    outline = asyncio.run(outline_from_file(parser=TextParser(""), path=str(form_path), source="upload"))
    assert (outline.kind, outline.names(), outline.extension()) == ("form", ["제목", "결과"], ".docx")
    outline.items[0].required = True
    config = maker_config(tmp_path)
    seen:list = []

    def behave(recipe, sample):
        seen.append((recipe.form_path, recipe.form_required))
        return None if sample.role == "absent" else "가"
    maker = RecipeMaker(config=config, model=FakeModel(IDEA, STEPS, "의견"), run=FakeRun(behave))

    async def make():
        await maker.start(text="출장 보고 레시피", outline=outline)
        await maker.answer(ANSWERS)
        await maker.test()
    asyncio.run(make())
    assert maker.stage == "passed", (maker.error, maker.states)
    assert seen[0] == (str(form_path), ["제목"]) and "'양식'" in maker.draft.steps
    maker.save(name="보고", sha=maker.draft.sha())
    saved = find_recipe(config=config, name="보고")
    assert os.path.basename(saved.form_path) == "양식.docx" and saved.form_required == ["제목"]
    with open(saved.form_path, "rb") as f:
        assert f.read() == form_path.read_bytes()


def test_form_only_in_its_own_format(tmp_path):
    outline = Outline(source="upload", kind="form", items=[OutlineItem("제목")], form_path="/x/가.docx")
    maker = RecipeMaker(config=maker_config(tmp_path), model=FakeModel(IDEA), run=None)
    asyncio.run(maker.start(text="한글 파일로 만드는 레시피", outline=outline))
    with pytest.raises(RecipeError, match=".docx 로만 나옵니다"):
        asyncio.run(maker.answer(ANSWERS))


# 저장된 레시피 폴더의 양식을 설정을 고치지 않고 쓰고, 설정에 등록된 다른 양식은 보이지 않음
def test_saved_form_is_used_by_app(tmp_path):
    config = maker_config(tmp_path)
    folder = tmp_path / "레시피" / "보고"
    folder.mkdir(parents=True)
    (folder / "SKILL.md").write_text("---\nname: 보고\ndescription: 보고\nallowed-tools: create_document\n---\n1. 한다\n", encoding="utf-8")
    (folder / "양식.docx").write_bytes(simple_form(["{{제목}}", "{{결과}}"]))
    (folder / "시험기준.yaml").write_text("criteria:\n- {kind: template, template: 양식, names: [제목]}\nsamples: []\n", encoding="utf-8")
    recipe = find_recipe(config=config, name="보고")
    assert recipe.form_path == str(folder / "양식.docx") and recipe.form_required == ["제목"]
    app = App.__new__(App)                                                    # 설정 사본 만들기만 봄
    app.config = config
    assert app._with_recipe_form(recipe)["create"]["templates"] == {"양식": {"file": recipe.form_path, "required": ["제목"]}}
    assert "templates" not in config["tools"]["create"] and app._with_recipe_form(None) is config["tools"]
    # 만들기로 생긴 레시피는 고르지 않은 등록 양식을 보지 않고, 손으로 쓴 레시피는 지금처럼 봄
    registered = {"공문": {"file": "/x/공문.hwpx"}}
    config["tools"]["create"]["templates"] = registered
    made, hand_written = Recipe(name="가", path="", is_made=True), Recipe(name="나", path="")
    assert app._with_recipe_form(made)["create"]["templates"] == {} and app._with_recipe_form(hand_written) is config["tools"]
    # 양식 파일이 없어지면 시작하지 않음
    os.remove(folder / "양식.docx")
    with pytest.raises(RecipeError, match="양식 파일"):
        check_tools(config=config, recipe=find_recipe(config=config, name="보고"))


def test_location_only_inside_allowed(tmp_path):
    config = maker_config(tmp_path)
    root, outside = tmp_path / "문서", tmp_path / "밖"
    outside.mkdir()
    for folder in [root, outside]:
        (folder / "보고.txt").write_text(PLAIN, encoding="utf-8")
    (root / "그림.png").write_bytes(b"x")
    (root / "속").mkdir()
    os.symlink(outside / "보고.txt", root / "링크.txt")
    assert locate_template(config=config, path_text=str(root)) == (os.path.realpath(root), ["보고.txt"])
    path, names = locate_template(config=config, path_text=str(root / "보고.txt"))
    assert os.path.basename(path) == "보고.txt" and names == []
    for wrong in [str(outside), str(outside / "보고.txt"), str(root / ".." / "밖" / "보고.txt"), str(root / "링크.txt"), "/etc/hosts"]:
        with pytest.raises(RecipeError):
            locate_template(config=config, path_text=wrong)


def test_my_template_is_new_only(tmp_path):
    config = maker_config(tmp_path)
    outline = outline_from_text("목적\n일정 | 날짜 | 장소")
    save_my_template(config=config, name="출장", outline=outline)
    assert list_templates(config) == [{"id": "mine:출장", "name": "출장", "kind": "outline"}]
    opened = asyncio.run(open_named_template(config=config, parser=None, template_id="mine:출장"))
    assert opened.row()["items"] == outline.row()["items"] and opened.source == "mine"
    with pytest.raises(RecipeError, match="같은 이름"):
        save_my_template(config=config, name="출장", outline=outline)
    for wrong in ["../밖", "a/b", ""]:
        with pytest.raises(RecipeError):
            save_my_template(config=config, name=wrong, outline=outline)
    with pytest.raises(RecipeError, match="템플릿이 없습니다"):
        asyncio.run(open_named_template(config=config, parser=None, template_id="mine:../레시피"))
