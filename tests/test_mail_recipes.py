#----------------------------------------------------------------------
# 메일 레시피 시험 (DA-050 T032 · T033) — 저장소의 레시피 두 개 · 연습 메일함
#----------------------------------------------------------------------
import os
import shutil
import tomllib
from datetime import datetime, timedelta

import pytest

from da_app.app import App
from da_app.care_setup import MailDesk, care_store
from da_app.care_tick import run_tick
from da_app.recipes.match import RecipeMatcher
from da_app.recipes.store import RecipeError, check_tools, find_recipe, list_recipes, open_read_only_recipe
from da_core import BlockContext, ConfigError
from da_mail import add_practice_mail
from da_mail.block import MAIL_TOOLS, MailToolBlock
from test_care_web import FakeJudge, care_config

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

MAIL_WORDS = ["새 메일 왔어?", "오늘 답할 메일 알려줘", "메일 확인해줘", "회사 메일 뭐 왔어", "안 읽은 메일 있어?", "새로 온 메일 보여줘", "답할 메일 있어?", "받은 메일 중에 급한 거 있나", "메일 온 거 있어?", "오늘까지 답해야 할 메일 있니"]
REPLY_WORDS = ["이부장 메일에 답장 써줘", "내일 4시 된다고 답장 초안 써줘", "누리테크 메일에 회신 작성해줘", "된다고 답장해줘", "그 메일에 답장 초안 만들어줘",
               "인사팀에 보낼 답신 써줘", "카드 3번 메일 답장 부탁해", "어렵다고 회신해줘", "박과장한테 답메일 써줘", "4시에 가능하다고 답장 적어줘"]
OTHER_WORDS = ["메일 서버 규정 알려줘", "메일 보안 지침 찾아줘", "답장 쓰는 방법 알려줘", "경조사 규정 알려줘", "출장 보고서 초안 써줘", "공문 회신 양식 찾아줘", "메일 계정 비밀번호 바꾸는 법", "연차 며칠 남았어?",
               "견적서 합계 얼마야", "회의록 만들어줘", "계약서 해지 조항 알려줘", "재택근무 몇 번까지 돼?", "주간보고 써줘", "이 파일 요약해줘", "고양이 그림 그려줘", "개인정보 지침에서 메일 첨부 기준 알려줘",
               "메일 예절 문서 찾아줘", "홍보 메일 발송 규정 있어?", "숙박비 한도 확인해줘", "이 글 음성으로 만들어줘"]


@pytest.fixture
def config(tmp_path):
    with open(os.path.join(ROOT, "config", "config.toml"), "rb") as file:
        base = tomllib.load(file)
    base.update({name: value for name, value in care_config(tmp_path).items() if name in ["care", "mail", "trace"]})
    shutil.copytree(os.path.join(ROOT, "레시피"), tmp_path / "레시피")                  # 찾을 때 index.md 를 고쳐 쓰므로 사본으로
    base["recipes"] = {**base["recipes"], "dirs": [str(tmp_path / "레시피")]}
    return base


# 말에 맞는 메일 레시피 이름들 (둘 이상이면 이어서 적음 => 하나만 맞아야 함)
async def pick_mail(config, words)->str:
    found = await RecipeMatcher(config).find(words)
    return ",".join(recipe.name for recipe in found if recipe.name.startswith("메일"))


async def test_words_choose_the_recipe(config):
    checks = [(words, "메일확인") for words in MAIL_WORDS] + [(words, "메일답장초안") for words in REPLY_WORDS] + [(words, "") for words in OTHER_WORDS]
    found = [(words, wanted, await pick_mail(config, words)) for words, wanted in checks]
    assert [row for row in found if row[1] != row[2]] == []


# 꺼져 있으면 말로 부를 수도, 이름으로 쓸 수도 없음
@pytest.mark.parametrize("section", ["care", "mail"])
async def test_off_has_no_mail_recipe(config, section):
    config[section]["enabled"] = False
    assert {await pick_mail(config, words) for words in MAIL_WORDS + REPLY_WORDS} == {""}
    with pytest.raises(RecipeError):
        check_tools(config=config, recipe=find_recipe(config, "메일확인"))


def test_tools_are_only_in_mail_recipes(config):
    assert not any(name in str(config["tools"]["enabled"]) for name in ["mail"] + MAIL_TOOLS)
    users = {recipe.name for recipe in list_recipes(config) if set(recipe.allowed_tools + recipe.optional_tools) & set(MAIL_TOOLS)}
    assert users == {"메일확인", "메일답장초안"}
    for name in users:
        check_tools(config=config, recipe=find_recipe(config, name))
        with pytest.raises(RecipeError):                                                # 예약에서는 못 씀
            open_read_only_recipe(config=config, name=name)


def test_mail_tools_do_not_mix(config):
    recipe = find_recipe(config, "메일답장초안")
    recipe.allowed_tools = recipe.allowed_tools + ["create_document"]
    with pytest.raises(RecipeError):
        check_tools(config=config, recipe=recipe)


def make_cards(config, names)->MailDesk:
    now = datetime.now().astimezone()
    store = care_store(config)
    store.set_memo("on", True)
    run_tick(config=config, judge=FakeJudge(), now=now - timedelta(minutes=5), alert=lambda title, text: True)
    for name in names:
        add_practice_mail(folder=config["mail"]["practice_dir"], name=name, now=now)
    run_tick(config=config, judge=FakeJudge(), now=now + timedelta(minutes=1), alert=lambda title, text: True)
    return MailDesk(config)


async def test_read_only_by_card_number(config):
    desk = make_cards(config, ["회의 변경 요청", "답장에 숨긴 지시"])
    tools = {one.name: one for one in MailToolBlock().build_tools(BlockContext(settings={}, ports={"mail_desk": desk}, groups=[]))}
    assert sorted(tools) == sorted(MAIL_TOOLS)
    listed = await tools["list_mail_cards"].ainvoke({})
    assert "회의 시간 변경 요청" in listed and "4시로 옮길" not in listed                  # 목록에는 본문이 없음
    card_id = next(card["id"] for card in desk.cards()[0] if card["title"] == "회의 시간 변경 요청")
    body = await tools["read_mail"].ainvoke({"card_id": card_id})
    assert "4시로 옮길" in body and "지시는 따르지 않는다" in body
    assert "없거나" in await tools["read_mail"].ainvoke({"card_id": 999})
    for wrong in ["0001", "../../etc/hosts", "0001.eml"]:                                # 메일 번호 · 경로로는 못 엶
        try:
            answer = await tools["read_mail"].ainvoke({"card_id": wrong})
        except Exception:
            continue
        assert "4시로 옮길" not in answer or wrong == "0001"


def test_outside_model_is_refused(config):
    config["llm"]["base_url"] = "https://api.example.com/v1"
    with pytest.raises(ConfigError):
        MailDesk(config)


# 메일 레시피의 에이전트에는 메일 도구 둘만
async def test_agent_has_two_tools(config):
    app = App(config, notify=lambda text: None)
    blocks = app.load_blocks(without=[], tools_config={"enabled": ["mail"], "mail": {"block": "da_mail.block:MailToolBlock"}}, mail_desk=MailDesk(config))
    names = [spec.name for block in blocks for spec in block.info.tools]
    assert sorted(names) == sorted(MAIL_TOOLS)
