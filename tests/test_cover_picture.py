#----------------------------------------------------------------------
# 파워포인트에 표지 그림이 없으면 저장 전에 만들게 하기 (DA-009 US16) 시험 => 그림 도구는 흉내
# - 실행 : .venv/bin/python -m pytest tests/test_cover_picture.py -q
#----------------------------------------------------------------------
import os

import pytest
from langchain_core.messages import AIMessage
from langchain_core.tools import tool

from da_app.recipes.store import parse_recipe
from da_core import BlockInfo, ToolBlock, ToolSpec, current_scope
from fakes import call
from test_recipes import Setup

RECIPE = {"name": "초안", "steps": "1. 저장한다", "allowed_tools": ["search_docs", "create_image", "create_document"], "cover_picture": True}
TEXT = "# AI 시장 보고서\n\n부제\n\n## 개요\n\n- **현황**: 시장이 커지고 있다\n"
DONE = AIMessage(content="저장했습니다")


# 그림 도구 흉내 => 1x1 그림을 저장했다고 적음
class FakePictures(ToolBlock):
    def info(self):
        return BlockInfo(name="image", description="그림", tools=[ToolSpec(name="create_image", side_effect="write")])

    def build_tools(self, context):
        folder = context.settings["output_dir"]

        @tool
        async def create_image(description:str)->str:
            """그림을 만든다"""
            from PIL import Image
            if "그래프" in description:
                return "오류: 그래프는 그리지 않습니다"
            os.makedirs(folder, exist_ok=True)
            Image.new("RGB", (64, 64), "navy").save(f'{folder}/표지_AI생성.png')
            current_scope().add_saved_file(path=f'{folder}/표지_AI생성.png', text="", picture={"description": description})
            return "저장함: 표지_AI생성.png"
        return [create_image]


@pytest.fixture
def setup(tmp_path, monkeypatch):
    import test_recipes
    real = test_recipes.load_blocks

    def load(tools_config, **options):
        image = {"block": "test_cover_picture:FakePictures", "output_dir": f'{tmp_path}/저장'}
        create = {**tools_config["create"], "strip_citations": True}            # 레시피로 돌 때의 저장 도구 설정
        return real(tools_config={**tools_config, "enabled": tools_config["enabled"] + ["image"], "image": image, "create": create}, **options)
    monkeypatch.setattr(test_recipes, "load_blocks", load)
    return Setup(tmp_path)


def save(name="보고서.pptx", text=TEXT):
    return call("create_document", file_name=name, content=text)


def cover_pictures(path)->int:
    from pptx import Presentation
    return len([shape for shape in Presentation(path).slides[0].shapes if shape.shape_type == 13])


def names(result)->list:
    return [record.name for record in result.tool_calls]


# 그림 없이 저장하려 하면 그림을 먼저 만들고, 쓴 문서는 다시 쓰지 않고 표지에 그림을 넣어 저장
async def test_makes_cover_first(setup):
    result = await setup.agent(save(), call("create_image", description="책"), DONE, recipe=RECIPE).ask("AI 시장 보고서를 파워포인트로 만들어줘")
    assert names(result) == ["create_image", "create_document"] and result.answer == "저장했습니다"
    assert cover_pictures(f'{setup.output_dir}/보고서.pptx') == 1 and setup.model.seen[1]["tools"] == ["create_image"] and len(setup.model.seen) == 3


# 모델이 먼저 부른 그림의 설명이 막혀 그냥 저장하려 하면 다시 부탁함. 그래도 막히면 한 번만 더
async def test_asks_again_after_blocked_words(setup):
    blocked, drawn = call("create_image", description="그래프"), call("create_image", description="책")
    result = await setup.agent(blocked, save(), call("create_image", description="그래프 둘"), drawn, DONE, recipe=RECIPE).ask("보고서 만들어줘")
    assert names(result) == ["create_image"] * 3 + ["create_document"] and cover_pictures(f'{setup.output_dir}/보고서.pptx') == 1


# 계속 막히면 그림 없이 저장
async def test_gives_up_after_two_asks(setup):
    blocked = [call("create_image", description=f'그래프 {number}') for number in range(2)]
    result = await setup.agent(save(), *blocked, DONE, recipe=RECIPE).ask("보고서 만들어줘")
    assert names(result) == ["create_image"] * 2 + ["create_document"] and os.path.exists(f'{setup.output_dir}/보고서.pptx')


# 모델이 그림을 부르지 않으면 그림 없이 저장
async def test_saves_when_model_skips(setup):
    result = await setup.agent(save(), AIMessage(content="필요 없습니다"), DONE, recipe=RECIPE).ask("보고서 만들어줘")
    assert names(result) == ["create_document"] and os.path.exists(f'{setup.output_dir}/보고서.pptx')


# 그림을 거절해도 문서 저장은 이어서 묻고, 그림을 다시 부르게 하지 않음
async def test_goes_on_after_refusal(setup):
    agent = setup.agent(save(), call("create_image", description="책"), DONE, recipe=RECIPE, answer=False)
    result = await agent.ask("보고서 만들어줘")
    assert setup.approvals == ["create_image", "create_document"] and names(result) == ["create_image", "create_document"]


# 챙기지 않는 경우 : 그림을 빼라는 말, 워드, 이미 그림 줄이 있음, 표시가 없는 레시피
@pytest.mark.parametrize("question, saving, recipe", [
    ("보고서 만들어줘. 그림은 넣지 마", save(), RECIPE), ("이미지 없이 보고서 만들어줘", save(), RECIPE), ("보고서 만들어줘", save(name="보고서.docx"), RECIPE),
    ("보고서 만들어줘", save(text=TEXT + "\n![](없는그림.png)\n"), RECIPE), ("보고서 만들어줘", save(), {**RECIPE, "cover_picture": False})])
async def test_leaves_others_alone(setup, question, saving, recipe):
    result = await setup.agent(saving, DONE, recipe=recipe).ask(question)
    assert names(result) == ["create_document"]


@pytest.mark.parametrize("name", ["문서초안작성", "그림발표자료"])
def test_recipes_want_cover(name):
    path = os.path.join(os.path.dirname(__file__), "..", "레시피", name, "SKILL.md")
    with open(path, "rb") as f:
        recipe = parse_recipe(name=name, data=f.read(), path=path)
    assert recipe.cover_picture and recipe.error == ""
