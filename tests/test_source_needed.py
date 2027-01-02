#----------------------------------------------------------------------
# 쓸 자료가 없으면 그림도 문서도 만들지 않기 (DA-009 US15) · 첨부와 템플릿 함께 쓰기 (DA-010 FR-029) 시험
# - 실행 : .venv/bin/python -m pytest tests/test_source_needed.py -q
#----------------------------------------------------------------------
import os
import re

import pytest
from langchain_core.messages import AIMessage

from da_agent.attachment import make_attachment
from da_agent.guard import NO_SOURCE_ANSWER
from da_app.recipes.store import parse_recipe
from fakes import call
from test_recipes import Setup

RECIPE = {"name": "초안", "steps": "1. 찾는다\n2. 저장한다", "allowed_tools": ["search_docs", "create_document"], "needs_source": True}
NO, YES = AIMessage(content="0"), AIMessage(content="4")


@pytest.fixture
def setup(tmp_path):
    return Setup(tmp_path)


def save(name="a.md"):
    return call("create_document", file_name=name, content="# 글\n\n내용")


# 맞는 문서가 없으면 승인을 묻지도 않고 정해진 글로 끝남
async def test_stops_before_approval(setup):
    result = await setup.agent(call("search_docs", query="AI 시장"), save(), NO, recipe=RECIPE).ask("AI 시장 조사")
    assert result.answer == NO_SOURCE_ANSWER and setup.approvals == [] and not os.path.exists(f'{setup.output_dir}/a.md')
    assert [record.name for record in result.tool_calls] == ["search_docs"]


# 모델이 도구를 부르지 않고 끝내려 해도 같은 글
async def test_same_answer_when_model_gives_up(setup):
    result = await setup.agent(call("search_docs", query="AI"), AIMessage(content="초안을 저장했습니다"), NO, recipe=RECIPE).ask("AI 시장 조사")
    assert result.answer == NO_SOURCE_ANSWER


# 자료가 있으면 그대로 저장하고 한 번만 물음
async def test_goes_on_with_source(setup):
    result = await setup.agent(call("search_docs", query="숙박비"), save(), YES, save("b.md"), AIMessage(content="저장했습니다"), recipe=RECIPE).ask("숙박비 안내문")
    assert result.answer == "저장했습니다" and os.path.exists(f'{setup.output_dir}/a.md') and os.path.exists(f'{setup.output_dir}/b.md')


# 붙인 파일이 있으면 묻지 않음
async def test_attachment_is_source(setup):
    attachment = make_attachment(name="AI시장.txt", text="AI 시장 규모 자료")
    result = await setup.agent(call("search_docs", query="AI"), save(), AIMessage(content="저장했습니다"), recipe=RECIPE).ask("AI 시장 조사", attachments=[attachment])
    assert result.answer == "저장했습니다" and os.path.exists(f'{setup.output_dir}/a.md')


# 찾지도 않고 만들려 하면 먼저 찾게 되돌림
async def test_searches_first(setup):
    result = await setup.agent(save(), NO, call("search_docs", query="숙박비"), save(), YES, AIMessage(content="저장했습니다"), recipe=RECIPE).ask("숙박비 안내문")
    assert result.answer == "저장했습니다" and [record.name for record in result.tool_calls] == ["search_docs", "create_document"]


# 표시가 없는 레시피는 예전 그대로
async def test_other_recipes_are_untouched(setup):
    recipe = {**RECIPE, "needs_source": False}
    result = await setup.agent(call("search_docs", query="AI"), save(), AIMessage(content="저장했습니다"), recipe=recipe).ask("AI 시장 조사")
    assert result.answer == "저장했습니다"


@pytest.mark.parametrize("name", ["문서초안작성", "그림발표자료"])
def test_recipes_ask_for_source(name):
    path = os.path.join(os.path.dirname(__file__), "..", "레시피", name, "SKILL.md")
    with open(path, "rb") as f:
        assert parse_recipe(name=name, data=f.read(), path=path).needs_source


# 화면 글(js)은 모두 한 곳에 읽혀, 이름이 같은 함수가 둘이면 뒤의 것이 앞의 것을 말없이 덮음
def test_script_names_do_not_collide():
    folder = os.path.join(os.path.dirname(__file__), "..", "packages", "da_app", "da_app", "web", "static")
    owners:dict = {}
    for file_name in sorted(os.listdir(folder)):
        if not file_name.endswith(".js"):
            continue
        with open(os.path.join(folder, file_name), encoding="utf-8") as f:
            for name in re.findall(r"^(?:async )?(?:function|const|let|var) (\w+)", f.read(), re.MULTILINE):
                owners.setdefault(name, []).append(file_name)
    assert {name: files for name, files in owners.items() if len(files) > 1} == {}
