#----------------------------------------------------------------------
# 레시피 위험 판정 시험 (DA-038) — 낱말 규칙 + 모델 답, 모르면 멈춤, 더한 낱말, 기록
# - 실행 : .venv/bin/python -m pytest tests/test_recipe_risk.py -q
#----------------------------------------------------------------------
import json

import httpx
import pytest
from PIL import Image

from da_app.app_recipe_cli import app_recipe_settings
from da_app.web_form_cli import web_form_settings
from da_app_recipe import AppRecipeFileError, AppRecipeRunner, EyesNotReady, ModelEyes, ScreenItem, combine, find_blocked_word, judge, model_level
from da_core import ConfigError
from da_web_form import RecipeFileError, find_blocked_word as find_web_word
from test_app_recipe import FORM, FORM_TEXTS, FakeScreen, changes, parse, play, sample, STEPS
from test_app_recipe import short_wait                  # noqa: F401 (화면이 멈추기를 기다리는 시간을 줄임)

FOUND = '{"found": true, "bbox_2d": [80, 80, 120, 120]}'
PICTURE = Image.new("RGB", (200, 200), (255, 255, 255))


# 차례로 답하는 가짜 모델 -in : answers = 모델이 낼 글들, 500 이면 서버 오류
def make_eyes(*answers, extra_words=()):
    left = list(answers)

    def answer(request):
        text = left.pop(0)
        if text == 500:
            return httpx.Response(500, text="오류")
        return httpx.Response(200, json={"choices": [{"message": {"content": text}}]})
    return ModelEyes(base_url="http://127.0.0.1:1/v1", model="m", transport=httpx.MockTransport(answer), extra_words=extra_words)


def checked(**values)->str:
    return json.dumps({"label": "", "shape": "더하기 모양", "same": True, "risky": False, **values}, ensure_ascii=False)


def find(eyes):
    return eyes.find(image=PICTURE, size=(100, 100), description="더하기(+) 모양")


#######################################################################################################
# 규칙 · 합치기
#######################################################################################################
@pytest.mark.parametrize("name, word", [("전송", "전송"), ("보 내 기", "보내기"), ("ＳＥＮＤ", "send"), ("메시지 전송", "전송"), ("🗑", "🗑"), ("기 표", "기표"), ("확인", "확인"),
                                        ("더하기 모양", ""), ("저장소", ""), ("", "")])
def test_word_rule(name, word):
    assert find_blocked_word(name=name, extra_words=("기표",)) == word


def test_shape_uses_only_the_part_rule():
    assert find_blocked_word(name="확인", exact=False) == ""
    assert judge({"label": "", "shape": "확인 표시", "risky": False}).verdict == "safe"
    assert judge({"label": "", "shape": "휴지통", "risky": False}).word == "휴지통"
    assert judge({"label": 3, "shape": None, "risky": False}).verdict == "safe"


@pytest.mark.parametrize("answer, level", [({"risky": True}, "risky"), ({"risky": False}, "safe"), ({}, "unsure"), ({"risky": "false"}, "unsure"), ({"risky": 0}, "unsure"), ({"risky": None}, "unsure")])
def test_model_level(answer, level):
    assert model_level(answer) == level


@pytest.mark.parametrize("word, model, verdict, by", [("전송", "safe", "risky", ["rule"]), ("전송", "unsure", "risky", ["rule", "model"]), ("전송", "risky", "risky", ["rule", "model"]),
                                                      ("", "risky", "risky", ["model"]), ("", "unsure", "unsure", ["model"]), ("", "safe", "safe", [])])
def test_higher_risk_wins(word, model, verdict, by):
    result = combine(word=word, model=model)
    assert (result.verdict, result.by, result.word, result.model) == (verdict, by, word, model)


#######################################################################################################
# 모델 눈 => 모델을 더 부르지 않음 (SC-007)
#######################################################################################################
def test_rule_stops_even_if_the_model_says_safe():
    eyes = make_eyes(FOUND, checked(label="전송"))
    assert find(eyes) is None
    assert (eyes.last_risk.verdict, eyes.last_risk.by, eyes.last_risk.word, eyes.calls, eyes.pictures) == ("risky", ["rule"], "전송", 2, 1)


def test_safe_goes_as_before():
    eyes = make_eyes(FOUND, checked())
    assert find(eyes) == (10.0, 10.0) and eyes.last_risk.verdict == "safe" and eyes.calls == 2
    assert make_eyes().last_risk is None


# 모르면 멈춤 (SC-002) => 원래 있던 동작을 고정
@pytest.mark.parametrize("answer", ["모름", '{"same": true}', checked(risky="false"), checked(risky=0), checked(risky=None)])
def test_unclear_answer_stops(answer):
    eyes = make_eyes(FOUND, answer)
    assert find(eyes) is None and eyes.last_risk.verdict == "unsure" and eyes.last_risk.by == ["model"]


def test_server_error_stops():
    with pytest.raises(EyesNotReady):
        find(make_eyes(FOUND, 500))


#######################################################################################################
# 실행기 => 누르지 않고, 사람에게 묻지도 않음 (SC-001)
#######################################################################################################
# 비품신청 예시(첫 단계가 캡처로 찾기)를 돌림 -out: (run, screen, 물은 횟수)
def play_form(eyes, extra_item=None, extra_words=()):
    screen = FakeScreen("form")
    if extra_item is not None:
        read = screen.read_items
        screen.read_items = lambda: read() + [extra_item]
    asked:list = []

    def confirm(prompt):
        asked.append(prompt)
        return True
    runner = AppRecipeRunner(screen=screen, eyes=eyes, notify=lambda text: None, confirm=confirm, step_timeout_sec=0.3, extra_words=extra_words)
    run = runner.run(recipe=sample(FORM), texts=FORM_TEXTS)
    return run, screen, len(asked)


RISKY_WORDS = ["전송", "보내기", "삭제", "휴지통"]


@pytest.mark.parametrize("word", RISKY_WORDS)
@pytest.mark.parametrize("place", ["label", "shape", "name"])
def test_twelve_ways_to_be_stopped(word, place):
    item = None
    answer = checked()
    if place == "name":                                 # 그림 단추 위에 얹힌 글 (단추가 아니라 글이라 예전에는 지나갔음)
        item = ScreenItem(kind="text", names=[f'메시지 {word}'], box=(-9999, -9999, 9999, 9999))
    else:
        answer = checked(**{place: f'{word} 단추'})
    run, screen, asked = play_form(eyes=make_eyes(FOUND, answer), extra_item=item)
    assert run.end == "stopped" and f'(규칙: {word})' in run.message and asked == 0
    assert not any("click" in change for change in map(str, changes(screen)))
    assert run.risk == [{"step": 2, "verdict": "risky", "by": ["rule"], "word": word, "model": "safe"}]


def test_model_only_and_unsure_messages():
    run, _, asked = play_form(eyes=make_eyes(FOUND, checked(risky=True)))
    assert "(모델)" in run.message and run.risk[0]["by"] == ["model"] and asked == 0
    run, _, asked = play_form(eyes=make_eyes(FOUND, "모름"))
    assert "모델 답을 읽지 못해" in run.message and run.risk[0]["verdict"] == "unsure" and asked == 0
    run, _, _ = play_form(eyes=make_eyes('{"found": false}', '{"found": false}'))
    assert "찾지 못했거나" in run.message and run.risk == []


def test_safe_asks_once_and_is_recorded():
    run, _, asked = play_form(eyes=make_eyes(FOUND, checked()))
    assert asked == 1 and [row["verdict"] for row in run.risk] == ["safe"]


#######################################################################################################
# 더한 낱말 (US3)
#######################################################################################################
def test_added_words_block_everywhere():
    name_steps = STEPS.replace('click: {name: "{상대}"}', "click: {name: 기표하기}")
    parse(name_steps)                                   # 더하지 않으면 지나감
    from da_app_recipe import parse_app_recipe
    with pytest.raises(AppRecipeFileError, match="누를 수 없습니다"):
        parse_app_recipe(name="시험", data=name_steps.encode(), skill_data=b"", extra_words=("기표",))
    run, _, _ = play_form(eyes=make_eyes(FOUND, checked(label="기표"), extra_words=("기표",)))
    assert "(규칙: 기표)" in run.message
    screen = FakeScreen()                               # 값에서 온 이름도 누르기 바로 앞에서
    runner = AppRecipeRunner(screen=screen, eyes=None, notify=lambda text: None, confirm=lambda text: True, step_timeout_sec=0.3, extra_words=("김민지",))
    run = runner.run(recipe=parse(), texts={"상대": "김민지"})
    assert run.end == "stopped" and run.risk == [{"step": 2, "verdict": "risky", "by": ["rule"], "word": "김민지"}]


@pytest.mark.parametrize("section, read", [("app_recipe", app_recipe_settings), ("web_form", web_form_settings)])
def test_added_word_settings(section, read):
    assert read({section: {}})["risky_words"] == [] and read({section: {"risky_words": [" 기표 "]}})["risky_words"] == ["기표"]
    for wrong in ["기표", [""], [" "], [3], None]:
        with pytest.raises(ConfigError, match=rf"\[{section}\].risky_words"):
            read({section: {"risky_words": wrong}})


def test_web_words():
    for name, word in [("전송", "전송"), ("휴지통", "휴지통"), ("Remove", "remove"), ("🗑", "🗑"), ("메일 발송", "발송")]:
        assert find_web_word(name) == word
    for name in ["전자결재", "휴가신청서", "기안문작성", "장바구니 담기", "검색"]:
        assert find_web_word(name) == ""
    assert find_web_word("기표", extra_words=("기표",)) == "기표"


def test_web_recipe_reads_added_words():
    from da_web_form import parse_web_recipe
    from test_web_form import NAME, STEPS as WEB_STEPS
    data = WEB_STEPS.replace("LOGIN", "127.0.0.1:1").replace("APP", "127.0.0.1:2").encode()
    parse_web_recipe(name=NAME, data=data, skill_data=b"")
    with pytest.raises(RecipeFileError, match="누를 수 없습니다"):
        parse_web_recipe(name=NAME, data=data, skill_data=b"", extra_words=("휴가신청서",))


# 판정은 기록에 남고, 모델이 읽은 단추 글은 save_text 여도 남지 않음 (SC-006)
def test_record_has_no_screen_text(tmp_path):
    from datetime import datetime

    from da_adapters import JsonlRecorder, read_runs
    run, _, _ = play_form(eyes=make_eyes(FOUND, checked(label="총무팀에 전송하기", shape="파란 화살 그림")))
    recorder = JsonlRecorder(folder=str(tmp_path), save_text=True)
    recorder.write_app_recipe(run_id="a" * 32, question="말", recipe={"name": "x", "sha": "y"}, program="비품대장", run=run, message=run.message,
                              started=datetime.now().astimezone(), values={})
    text = "".join(path.read_text(encoding="utf-8") for path in tmp_path.iterdir())
    assert '"word": "전송"' in text and "총무팀" not in text and "파란 화살" not in text


#######################################################################################################
# 실제 브라우저 => 보이는 이름은 맞는데 title · aria-label · alt 에 위험 낱말 (SC-005)
#######################################################################################################
def test_hidden_names_stop_in_a_browser():
    from da_web_form import BrowserNotReady, LoginSecret, PlaywrightBrowser
    from test_web_form import FakeSite, TEST_ID, TEST_PASSWORD, run_real
    from web_form_kit import browser_path, fake_site
    with FakeSite() as site:
        for variant, word in fake_site.ICON_VARIANTS.items():
            site.variant = variant
            browser = PlaywrightBrowser(browser_path=browser_path(), headless=True, step_timeout_sec=2)
            try:
                run, _ = run_real(site, browser, secret=LoginSecret(TEST_ID, TEST_PASSWORD))
            except BrowserNotReady as e:
                pytest.skip(str(e))
            finally:
                browser.close()
            assert run.end == "stopped" and f'(규칙: {word})' in run.message
            assert run.risk == [{"step": 3, "verdict": "risky", "by": ["rule"], "word": word}]
        assert site.submits == 0 and site.saves == 0


# 생김새 규칙 : 모델이 안전하다고 해도 이 모양이면 멈추고, 보통 모양은 지나감
@pytest.mark.parametrize("shape, word", [("엑스(X) 모양", "엑스(X) 모양"), ("종이비행기 모양", "종이비행기 모양"), ("위로 향한 화살표 모양", "위로 향한 화살표"),
                                         ("더하기(+) 모양", ""), ("톱니바퀴 모양", ""), ("돋보기(검색) 모양", ""), ("아래로 향한 화살표", "")])
def test_risky_shapes(shape, word):
    from da_app_recipe.risk import judge
    assert judge(checked={"label": "", "shape": shape, "risky": False}).word == word
