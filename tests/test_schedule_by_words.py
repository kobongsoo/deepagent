#----------------------------------------------------------------------
# 말로 조사 보고 예약 시험 (DA-051 T020 · T021) — 시각 · 형식은 프로그램이, 주제만 모델이 (가짜 모델)
# - 실제 모델로 재는 20문장은 tests/eval/measure_research.py
#----------------------------------------------------------------------
import json

import pytest

from da_app.recipes import RecipeError, check_tools, find_recipe
from da_app.recipes.match import RecipeMatcher
from da_app.research_cli import add_research
from da_app.research_words import read_words
from da_app.when import read_when
from da_core import PortError
from research_help import FakeScheduler, make_store, research_config


class TopicLlm:
    def __init__(self, *topics, error=False):
        self.topics, self.error, self.asked = list(topics), error, []

    def ask(self, rules, question, max_tokens):
        self.asked.append(question)
        if self.error:
            raise PortError("llm", "모델 서버에 연결할 수 없음")
        return "```json\n" + json.dumps({"topics": self.topics}, ensure_ascii=False) + "\n```"


@pytest.mark.parametrize("text, every, is_now", [
    ("매일 아침 6시에 프로야구랑 경제 뉴스 보고해줘", "매일 06:00", False), ("매주 월요일 오전 9시 반에 논문 보고해줘", "매주 월 09:30", False),
    ("월요일마다 저녁 여섯 시에 축구 소식", "매주 월 18:00", False), ("매월 1일 8시에 물가 소식", "매월 1일 08:00", False), ("매일 18:30 환율 소식", "매일 18:30", False),
    ("매일 밤 12시에 증시 정리", "매일 00:00", False), ("매일 정오에 날씨 소식", "매일 12:00", False), ("날마다 오후 2시에 논문", "매일 14:00", False),
    ("지금 프로야구 소식 찾아서 보고서 만들어줘", None, True), ("경제 뉴스 지금 바로 보고해줘", None, True),
    ("아침 6시마다 야구 소식", "매일 06:00", False), ("아침마다 뉴스 보고해줘", None, False), ("저녁 7시에 경제 소식 보고해줘", None, False), ("평일 아침 7시에 사회 뉴스", None, False), ("매월 31일 9시에 뉴스", None, False),
    ("프로야구 소식 보고해줘", None, False), ("매주 월요일, 수요일 9시에 경제 뉴스", None, False),
])
def test_when(text, every, is_now):
    when = read_when(text)
    assert (when.every.text() if when.every is not None else None) == every and when.is_now == is_now
    assert (when.question == "") == (every is not None or is_now)          # 모르면 지어내지 않고 물음


def test_words_to_values():
    llm = TopicLlm({"name": "프로야구", "keywords": ["프로야구 경기 결과"], "range": "web", "sites": [], "pick": 3},
                   {"name": "경제", "keywords": ["한국 경제"], "range": "web", "sites": ["매일경제", "몰래넣은곳.com"], "pick": 99})
    found = read_words("매일 아침 6시에 프로야구랑 경제 뉴스 보고해줘. 매일경제는 꼭 봐 줘. 5분 음성으로, 늦어도 11시까지", llm=llm)
    assert found.questions == [] and found.values["every"] == "매일 06:00" and found.values["late_until"] == "11:00"
    assert found.values["outputs"] == ["html", "audio"] and found.values["minutes"] == 5
    economy = found.values["topics"][1]
    assert economy["range"] == "web+sites" and economy["sites"] == ["매일경제"] and economy["pick"] == 3          # 말에 없는 사이트 · 이상한 수는 버림
    assert "6시" not in llm.asked[0]                                       # 시각은 모델에 묻지 않음


@pytest.mark.parametrize("text, topics, words", [("매일 7시에 뉴스 보고해줘", [{"name": "뉴스", "keywords": ["뉴스"]}], "무엇을 찾을까요"), ("매일 7시에 보고해줘", [], "무엇을 찾을까요"),
                                                 ("경제 뉴스 보고해줘", [{"name": "경제", "keywords": ["경제"]}], "지금 한 번만")])
def test_asks_what_is_missing(text, topics, words):
    assert any(words in question for question in read_words(text, llm=TopicLlm(*topics)).questions)


def test_model_trouble_is_told():
    found = read_words("매일 7시에 경제 뉴스", llm=TopicLlm(error=True))
    assert "칸에 직접" in found.questions[0] and found.values["every"] == "매일 07:00"


@pytest.mark.parametrize("text, outputs", [("매일 7시에 경제 뉴스 html로만", ["html"]), ("매일 7시에 경제 뉴스, 음성은 빼고", ["html"]), ("매일 7시에 경제 뉴스 읽어줘", ["html", "audio"])])
def test_outputs(text, outputs):
    assert read_words(text, llm=TopicLlm({"name": "경제", "keywords": ["경제"]})).values["outputs"] == outputs


#######################################################################################################
# 레시피
#######################################################################################################
@pytest.mark.parametrize("text, name", [
    ("매일 아침 6시에 프로야구랑 경제 뉴스 보고해줘", "조사보고"), ("지금 프로야구 소식 찾아서 보고서 만들어줘", "조사보고"), ("매일 에이전트 논문 보고해줘", "기술논문보고"),
    ("아침마다 반도체 뉴스 정리해줘", "조사보고"), ("우리 회사 소식지 정리해줘", ""), ("이 기사 요약해줘", ""), ("출장 규정 보고서로 정리해줘", ""), ("새로 온 메일 정리해줘", ""), ("사내 뉴스 정리해줘", ""),
])
async def test_which_recipe(tmp_path, text, name):
    config = research_config(tmp_path)
    assert [recipe.name for recipe in await RecipeMatcher(config).find(text) if recipe.is_research] == ([name] if name else [])
    config["research"]["enabled"] = False                                  # 꺼져 있으면 권하지 않음
    assert all(not recipe.is_research for recipe in await RecipeMatcher(config).find(text))


def test_recipe_never_reaches_the_agent(tmp_path):
    config = research_config(tmp_path)
    recipe = find_recipe(config, "조사보고")
    assert recipe.is_research and recipe.allowed_tools == []
    with pytest.raises(RecipeError, match="예약"):
        check_tools(config, recipe)
    folder = tmp_path / "r" / "나쁜것"
    folder.mkdir(parents=True)
    (folder / "SKILL.md").write_text("---\nname: 나쁜것\ndescription: 시험\nkind: research\nallowed-tools: bash\n---\n아무 일\n", encoding="utf-8")
    config["recipes"]["dirs"].append(str(tmp_path / "r"))
    with pytest.raises(RecipeError, match="allowed-tools"):
        find_recipe(config, "나쁜것")


#######################################################################################################
# 터미널
#######################################################################################################
def test_terminal_shows_card_and_waits_for_yes(tmp_path, capsys):
    class Args:
        recipe, config = "기술논문보고", ""
    config = research_config(tmp_path)
    scheduler = FakeScheduler()
    options = {"config": config, "args": Args, "every": "매일 06:00", "words": "", "scheduler": scheduler}
    assert add_research(**options, read_yes=lambda text: False) == 0
    shown = capsys.readouterr().err
    assert all(words in shown for words in ["매일 06:00 · 늦어도 12:00", "arXiv cs.AI", "고른 사이트만", "저장"]) and scheduler.installed == {} and make_store(config).items() == []
    assert add_research(**options, read_yes=lambda text: True) == 0 and "sch_01" in scheduler.installed
