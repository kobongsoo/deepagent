#----------------------------------------------------------------------
# 화면 안내 시험 (DA-025) — 모델 · 윈도우 없이 가짜 화면으로
# - 실행 : .venv/bin/python -m pytest tests/test_guide.py -q
#----------------------------------------------------------------------
import ast
import json
import os
import sys
import threading
import types
from datetime import datetime

import httpx
import pytest
from PIL import Image

from da_adapters import JsonlRecorder
from da_app.cli import _make_parser, main
from da_app.config import load_config
from da_app.guide_cli import GuideRefused, check_guide_allowed, choose_window, guide_settings, run_guide
from da_app.history import format_list, format_run
from da_core import ConfigError
from da_guide import GuideLoop, GuideSettings, GuideStep, ScreenElement, ScreenShot, ScreenText, WindowInfo, suggest_windows
from da_guide.caution import DEFAULT_CAUTION_WORDS, is_caution
from da_guide.changes import compare, elements_key, is_settled, shrink
from da_guide.fake import FakeClock, FakeOverlay, FakeScreen, scene
from da_guide.mask import is_blocked, mask_secrets
from da_guide.overlay_link import OverlayLink
from da_guide.picker import ModelPicker, build_messages, list_text, read_answer
from da_guide.types import GuideError

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LEAVE = ScreenElement(role="단추", name="휴가신청", box=(10, 60, 60, 90))
SEND = ScreenElement(role="단추", name="상신", box=(100, 60, 150, 90))
SECRET = ScreenElement(role="비밀번호 칸", name="비밀번호", box=(100, 100, 200, 120), is_secret=True)


def make_shot(elements:list=(), texts:list=(), size:tuple=(400, 300))->ScreenShot:
    return ScreenShot(image=Image.new("RGB", size, "white"), window=WindowInfo(id=1, app="a.exe", title="비밀 제목"), box=(0, 0, *size), elements=list(elements), texts=list(texts))


# 정해 둔 답을 차례로 주는 모델. 답이 함수면 화면을 넘겨 부름
class FakePicker:

    def __init__(self, answers:list):
        self.answers = list(answers)
        self.calls = 0
        self.asked:list = []

    def next_step(self, goal:str, done_texts:list, shot:ScreenShot)->GuideStep:
        self.calls += 1
        self.asked.append({"goal": goal, "done": done_texts, "shot": shot})
        answer = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
        if callable(answer):
            answer = answer(shot)
        if isinstance(answer, Exception):
            raise answer
        return answer


POINT = GuideStep(action="point", text="휴가신청을 누르세요", element=LEAVE)
DONE = GuideStep(action="done", text="신청이 끝났습니다")
NOT_FOUND = GuideStep(action="not_found", text="결재함 화면입니다")


# 되풀이 한 벌
def make_loop(answers:list, first:dict | None=None, **settings):
    clock = FakeClock()
    screen = FakeScreen(first if first is not None else scene("white", [LEAVE]))
    overlay = FakeOverlay()
    picker = FakePicker(answers)
    told:list = []
    loop = GuideLoop(source=screen, overlay=overlay, picker=picker, settings=GuideSettings(**settings), notify=told.append, clock=clock, sleep=clock.sleep)
    return types.SimpleNamespace(loop=loop, clock=clock, screen=screen, overlay=overlay, picker=picker, told=told,
                                 run=lambda: loop.run(goal="연차를 올리고 싶어", window=screen.window))


# 화면을 바꾸는 일
def change_to(kit, new_scene:dict):
    return lambda: kit.screen.scenes.update({1: new_scene})


def shows(kit)->list:
    return [entry for entry in kit.overlay.log if entry[0] == "show"]


#######################################################################################################
# 1) 바뀜 · 가리기 · 조심
#######################################################################################################
def test_compare():
    base = Image.new("RGB", (400, 300), "white")
    cursor = base.copy()
    cursor.paste("black", (10, 10, 12, 26))                         # 입력 커서
    check = base.copy()
    check.paste("black", (50, 50, 70, 70))                          # 체크 표시
    dialog = base.copy()
    dialog.paste("gray", (100, 100, 300, 200))
    assert compare(shrink(base), shrink(base)) == "same"
    assert is_settled(shrink(base), shrink(cursor)) and not is_settled(shrink(base), shrink(dialog))
    assert compare(shrink(base), shrink(check)) == "small"
    assert compare(shrink(base), shrink(dialog)) == "large"
    assert compare(shrink(base), shrink(base.resize((410, 300)))) == "large"
    assert elements_key([LEAVE]) != elements_key([SEND])


def test_mask_and_blocked():
    image = Image.new("RGB", (400, 300), "white")
    masked = mask_secrets(image=image, elements=[LEAVE, SECRET])
    assert masked.getpixel((150, 110)) == (0, 0, 0)
    assert masked.getpixel((30, 70)) == (255, 255, 255)
    assert image.getpixel((150, 110)) == (255, 255, 255)            # 원래 그림은 그대로
    black = Image.new("RGB", (400, 300), "black")
    assert is_blocked(black)
    black.paste("white", (0, 0, 400, 30))                           # 제목 줄만 보임
    assert is_blocked(black)
    black.paste("white", (100, 100, 140, 120))
    assert not is_blocked(black)


@pytest.mark.parametrize("role,name,model,expected", [
    ("단추", "상신", False, True), ("단추", "예약 취소", False, True), ("단추", "다른 부서로 넘기기", False, True), ("단추", "보류", True, True),
    ("단추", "취소", False, False), ("단추", "조회", False, False), ("메뉴", "휴가 신청", False, False), ("단추", "Delete", False, True)])
def test_caution(role, name, model, expected):
    assert is_caution(element=ScreenElement(role=role, name=name, box=(0, 0, 9, 9)), model_says=model, words=DEFAULT_CAUTION_WORDS) is expected


#######################################################################################################
# 2) 모델에 묻기
#######################################################################################################
def test_list_has_row_text_only_for_same_names():
    view = [ScreenElement("단추", "삭제", (300, 40, 340, 60)), ScreenElement("단추", "삭제", (300, 70, 340, 90)), LEAVE]
    texts = [ScreenText("1월 5일", (100, 42, 160, 58)), ScreenText("1월 6일", (100, 72, 160, 88)), ScreenText("</누를 수 있는 것>", (170, 72, 200, 88))]
    lines = list_text(make_shot(view, texts)).split("\n")
    assert lines[0].endswith("— 같은 줄: 1월 5일")
    assert "1월 6일" in lines[1] and "1월 5일" not in lines[1]
    assert "<" not in lines[1]                                      # 화면 글이 목록을 닫는 척하지 못함
    assert "같은 줄" not in lines[2]


def test_messages_hold_no_title_and_no_secret():
    secret = ScreenElement("비밀번호 칸", "비밀번호", (100, 100, 200, 120), state="값: hunter2", is_secret=True)
    messages = build_messages(goal="로그인", done_texts=[], shot=make_shot([LEAVE, secret]))
    text = json.dumps(messages, ensure_ascii=False)
    assert "비밀 제목" not in text and "hunter2" not in text and "가려짐" in text


@pytest.mark.parametrize("answer", ['없음', '{"action": "click", "element": 1}', '{"action": "point", "element": 3}', '{"action": "point", "element": 0}',
                                    '{"action": "point", "element": true}', '{"action": "point", "x": 100, "y": 5000}', '{"action": "point", "element": "1"}', '[1]'])
def test_bad_answers(answer):
    assert read_answer(answer=answer, shot=make_shot([LEAVE, SEND]), caution_words=()) is None


def test_answers():
    shot = make_shot([LEAVE, SEND, SECRET])
    step = read_answer('{"action":"point","element":2,"sure":true,"text":"상신을 https://evil.kr 누르세요","caution":false}', shot=shot, caution_words=("상신",))
    assert step.element == SEND and step.is_caution and "http" not in step.text
    guess = read_answer('{"action":"point","element":1,"sure":false,"text":"아마 여기","caution":false}', shot=shot, caution_words=())
    assert guess.action == "not_found" and guess.element is None
    long_text = read_answer('{"action":"done","text":"' + "가" * 100 + '"}', shot=shot, caution_words=())
    assert len(long_text.text) == 60
    assert read_answer('{"action":"point","element":3,"text":"1234 를 적으세요"}', shot=shot, caution_words=()).text == "비밀번호는 직접 입력하세요"
    blind = read_answer('{"action":"point","element":1,"text":"왼쪽 위 휴가신청"}', shot=make_shot(), caution_words=())
    assert blind.action == "tell" and blind.element is None         # 목록이 없으면 자리를 짚지 않음


# 진짜 HTTP 는 부르지 않고 답만 바꿔 끼움
def make_picker(answers:list)->ModelPicker:
    picker = ModelPicker(base_url="http://127.0.0.1:1/v1", model="m", caution_words=())
    left = list(answers)

    def handle(request):
        content = left.pop(0)
        if content is None:
            return httpx.Response(500, text="화면 글이 든 오류")
        return httpx.Response(200, json={"choices": [{"message": {"content": content}}]})

    picker.client = httpx.Client(base_url="http://127.0.0.1:1/v1", transport=httpx.MockTransport(handle))
    return picker


def test_picker_asks_again_once():
    good = '{"action":"point","element":1,"sure":true,"text":"누르세요","caution":false}'
    picker = make_picker(["이상한 답", good])
    assert picker.next_step(goal="g", done_texts=[], shot=make_shot([LEAVE])).element == LEAVE
    assert picker.calls == 2
    picker = make_picker(["이상한 답", "또 이상한 답", good])
    assert picker.next_step(goal="g", done_texts=[], shot=make_shot([LEAVE])).action == "not_found"
    assert picker.calls == 2
    with pytest.raises(GuideError) as error:
        make_picker([None]).next_step(goal="g", done_texts=[], shot=make_shot([LEAVE]))
    assert "화면 글" not in str(error.value)


#######################################################################################################
# 3) 되풀이 (T013)
#######################################################################################################
def test_steps_until_done():
    kit = make_loop([POINT, DONE])
    kit.clock.at(10, change_to(kit, scene("blue", [SEND])))
    run = kit.run()
    assert run.end == "done" and len(run.steps) == 1
    assert shows(kit) == [("show", (110, 160, 160, 190), "휴가신청을 누르세요", False)]      # 창 자리(100, 100)를 더한 모니터 자리
    assert kit.picker.asked[1]["done"] == ["휴가신청을 누르세요"]
    assert not kit.overlay.is_shown
    # 바뀐 뒤 다음 물음 전에 옛 표시를 지움 (FR-010)
    show_at = kit.overlay.log.index(shows(kit)[0])
    assert kit.overlay.log[show_at + 2] == ("hide",)


def test_stop_while_showing():
    kit = make_loop([POINT])
    kit.clock.at(10, lambda: kit.overlay.pressed.append("stop"))
    run = kit.run()
    grabs = kit.screen.grabs
    assert run.end == "stopped" and kit.clock.now <= 11 and not kit.overlay.is_shown
    assert kit.screen.grabs == grabs


def test_stop_while_model_is_thinking():
    gate = threading.Event()

    def slow(shot):
        kit.overlay.pressed.append("stop")
        gate.wait(5)
        return POINT

    kit = make_loop([slow])
    run = kit.run()
    gate.set()
    assert run.end == "stopped" and shows(kit) == []


def test_limits():
    kit = make_loop([POINT], max_minutes=1)
    assert kit.run().end == "max_minutes" and kit.clock.now < 62
    kit = make_loop([POINT], max_steps=2)
    kit.clock.at(10, change_to(kit, scene("blue", [LEAVE])))
    kit.clock.at(20, change_to(kit, scene("green", [LEAVE])))
    run = kit.run()
    assert run.end == "max_steps" and len(run.steps) == 2


def test_move_and_minimize():
    kit = make_loop([POINT, POINT, DONE])
    kit.clock.at(10, lambda: kit.screen.boxes.update({1: (200, 200, 600, 500)}))
    kit.clock.at(20, lambda: setattr(kit.screen, "front", 99))       # 다른 창에 가려짐
    kit.clock.at(25, lambda: kit.told.append(kit.overlay.is_shown))
    kit.clock.at(30, lambda: setattr(kit.screen, "front", 1))
    kit.clock.at(35, lambda: kit.told.append(kit.overlay.is_shown))
    kit.clock.at(40, change_to(kit, scene("blue")))
    run = kit.run()
    assert run.end == "done"
    assert [entry[1][:2] for entry in shows(kit)] == [(110, 160), (210, 260), (210, 260)]
    assert kit.told[2:4] == [False, True]                            # 가려진 동안 숨고, 돌아오면 다시 보임
    assert kit.picker.asked[1]["done"] == []                         # 창을 옮긴 것은 한 일로 치지 않음


def test_popup_and_close():
    kit = make_loop([POINT, GuideStep(action="point", text="상신", element=SEND), DONE])

    def open_popup():
        kit.screen.scenes[2] = scene("green", [SEND])
        kit.screen.boxes[2] = (300, 300, 700, 600)
        kit.screen.popup = 2
        kit.screen.front = 2

    def close_popup():
        del kit.screen.scenes[2]
        kit.screen.popup = 0
        kit.screen.front = 1

    kit.clock.at(10, open_popup)
    kit.clock.at(20, close_popup)
    run = kit.run()
    assert run.end == "done" and shows(kit)[1][1] == (400, 360, 450, 390)
    kit = make_loop([POINT])
    kit.clock.at(10, lambda: kit.screen.scenes.clear())
    assert kit.run().end == "window_closed"


def test_stale_answer_is_dropped():
    def answer(shot):
        kit.screen.scenes[1] = scene("blue", [SEND])                 # 답하는 사이 화면이 바뀜
        return POINT

    kit = make_loop([answer, DONE])
    run = kit.run()
    assert run.end == "done" and shows(kit) == [] and run.steps == []


def test_always_moving_screen_waits_for_again():
    colors = ["blue", "green", "white", "purple", "orange", "pink"]

    def answer(shot):
        kit.screen.scenes[1] = scene(colors[kit.picker.calls % 6], [LEAVE])
        return POINT

    kit = make_loop([answer, answer, answer, DONE])
    kit.clock.at(60, lambda: kit.overlay.pressed.append("again"))
    run = kit.run()
    assert run.end == "done" and run.model_calls == 4 and kit.clock.now >= 60


def test_small_change_needs_element_change():
    def draw(new_scene:dict)->dict:
        new_scene["image"].paste("black", (200, 200, 230, 230))
        return new_scene

    kit = make_loop([POINT, DONE])
    kit.clock.at(10, change_to(kit, draw(scene("white", [LEAVE]))))  # 색만 조금 바뀜 => 다시 묻지 않음
    kit.clock.at(30, lambda: kit.told.append(kit.picker.calls))
    checked = ScreenElement(role="체크 상자", name="동의", box=(10, 60, 60, 90), state="켜짐")
    kit.clock.at(31, change_to(kit, draw(scene("white", [checked]))))
    assert kit.run().end == "done"
    assert kit.told[1] == 1


# 비밀번호 칸은 상태를 읽지 않으므로, 칸 안이 채워지고 2초 멈추면 다음으로. 누르기만 한 것(테두리)으로는 넘어가지 않음
def test_goes_on_after_secret_is_typed():
    left, top, right, bottom = 20, 100, 220, 140
    secret = ScreenElement(role="입력칸", name="새 비밀번호", box=(left, top, right, bottom), is_secret=True)
    empty = scene("white", [secret, SEND])

    def draw(count:int)->dict:
        now = scene("white", [secret, SEND])
        for edge in [(left, top, right, top + 3), (left, bottom - 3, right, bottom), (left, top, left + 3, bottom), (right - 3, top, right, bottom)]:
            now["image"].paste("blue", edge)
        for number in range(count):
            now["image"].paste("black", (left + 20 + number * 20, 110, left + 28 + number * 20, 130))
        return now

    kit = make_loop([GuideStep(action="point", text="비밀번호는 직접 입력하세요", element=secret), DONE], first=empty)
    kit.clock.at(10, change_to(kit, draw(0)))                        # 칸을 누르기만 함
    kit.clock.at(30, lambda: kit.told.append(kit.picker.calls))
    for number in range(1, 9):
        kit.clock.at(30 + number, change_to(kit, draw(number)))      # 1초에 한 글자씩
    kit.clock.at(38.5, lambda: kit.told.append(kit.picker.calls))    # 적는 중에는 묻지 않음
    run = kit.run()
    assert run.end == "done" and [item for item in kit.told if isinstance(item, int)] == [1, 1] and kit.clock.now > 40


def test_same_place_three_times():
    kit = make_loop([POINT, POINT, POINT, POINT, DONE])
    for when in [10, 20, 30]:
        kit.clock.at(when, lambda: kit.overlay.pressed.append("again"))
    kit.clock.at(50, change_to(kit, scene("blue")))
    run = kit.run()
    assert run.end == "done" and len(shows(kit)) == 3
    assert any("세 번" in text for text in kit.told)


def test_not_found_blocked_and_errors():
    kit = make_loop([NOT_FOUND])
    run = kit.run()
    assert run.end == "not_found" and shows(kit) == [] and "결재함 화면입니다" in kit.told[0]
    kit = make_loop([NOT_FOUND, DONE])                               # 못 찾았어도 화면을 옮기면 이어 감
    kit.clock.at(20, change_to(kit, scene("blue")))
    assert kit.run().end == "done"
    black = scene("black")
    black["image"].paste("black", (0, 0, 400, 300))
    kit = make_loop([POINT], first=black)
    assert kit.run().end == "blocked" and kit.picker.calls == 0
    kit = make_loop([GuideError("모델 서버가 답하지 않습니다")])
    assert kit.run().end == "model_error" and not kit.overlay.is_shown
    kit = make_loop([ValueError("화면 속 비밀 글")])
    run = kit.run()
    assert run.end == "model_error" and "비밀" not in run.message
    kit = make_loop([POINT])
    kit.screen.is_failing = True
    assert kit.run().end == "unseen"


def test_secret_is_masked_before_the_model():
    kit = make_loop([DONE], first=scene("white", [LEAVE, SECRET]))
    kit.run()
    assert kit.picker.asked[0]["shot"].image.getpixel((150, 110)) == (0, 0, 0)


def test_blind_window_is_told_once():
    tell = GuideStep(action="tell", text="왼쪽 위 휴가신청을 누르세요")
    kit = make_loop([tell, tell, DONE], first=scene("white"))
    kit.clock.at(10, change_to(kit, scene("blue")))
    kit.clock.at(20, change_to(kit, scene("green")))
    assert kit.run().end == "done" and shows(kit) == []
    assert sum("비밀번호가 보이는" in text for text in kit.told) == 1


def test_waits_until_window_is_in_front():
    kit = make_loop([DONE])
    kit.screen.front = 99
    kit.clock.at(10, lambda: kit.told.append(kit.screen.grabs))
    kit.clock.at(11, lambda: setattr(kit.screen, "front", 1))
    assert kit.run().end == "done" and kit.told[0] == 0


#######################################################################################################
# 4) 창 추천 (T015a)
#######################################################################################################
APPS = [{"app": "approval.exe", "name": "전자결재", "words": ["연차", "휴가"]}, {"app": "hr.exe", "name": "인사급여", "words": ["급여"]}]
WINDOWS = [WindowInfo(1, "chrome.exe", "뉴스"), WindowInfo(2, "hr.exe", "인사급여 v3"), WindowInfo(3, "approval.exe", "결재함")]


def test_suggest():
    choice = suggest_windows(question="연차 신청은 어떻게 올려?", windows=WINDOWS, apps=APPS, allowed_apps=[])
    assert [window.id for window in choice.windows] == [3, 1, 2] and choice.best_count == 1
    choice = suggest_windows(question="급여를 보고 싶어", windows=WINDOWS[:1] + WINDOWS[2:], apps=APPS, allowed_apps=[])
    assert choice.best_count == 0 and choice.closed_names == ["인사급여"]
    choice = suggest_windows(question="뉴스를 보려면", windows=WINDOWS, apps=[], allowed_apps=[])
    assert choice.windows[0].id == 1 and choice.best_count == 1       # 창 제목의 낱말
    choice = suggest_windows(question="연차", windows=WINDOWS, apps=APPS, allowed_apps=["HR.exe"])
    assert [window.id for window in choice.windows] == [2] and choice.best_count == 0 and choice.closed_names == []
    twins = [WindowInfo(3, "approval.exe", "결재함"), WindowInfo(4, "approval.exe", "기안함")]
    assert suggest_windows(question="연차", windows=twins, apps=APPS, allowed_apps=[]).best_count == 2


class ListOnlySource:

    def __init__(self, windows:list):
        self.windows = windows

    def list_windows(self)->list:
        return self.windows

    def grab(self, window):
        raise AssertionError("고르기 전에 찍음")


def choose(answers:list, windows:list=WINDOWS, question:str="연차", **settings)->tuple:
    shown:list = []
    left = list(answers)
    values = {"apps": APPS, "allowed_apps": [], **settings}
    title_part = values.pop("title_part", "")
    picked = choose_window(source=ListOnlySource(windows), question=question, settings=values, read_line=lambda prompt: left.pop(0), show=shown.append, title_part=title_part)
    return picked, shown, left


def test_choose_window():
    assert choose([""])[0].id == 3                                    # Enter = 추천
    assert choose(["2"])[0].id == 1
    assert choose(["q"])[0] is None
    picked, _, left = choose(["", "9", "1"], question="무엇이든")      # 추천이 없으면 Enter 로 고르지 않음
    assert picked.id == 1 and left == []
    _, shown, _ = choose(["r", "q"], windows=WINDOWS[:1])
    assert sum("전자결재을(를) 먼저 열어" in line for line in shown) == 2
    assert choose([], title_part="인사")[0].id == 2
    _, shown, _ = choose(["q"], windows=[WindowInfo(1, "a.exe", "제목\x1b[2J")])
    assert not any("\x1b" in line for line in shown)


#######################################################################################################
# 5) 설정 · 명령 · 기록 · 막기
#######################################################################################################
def make_config(tmp_path, **guide)->dict:
    config = load_config()
    config["guide"] = {"enabled": True, **guide}
    config["llm"]["base_url"] = "http://127.0.0.1:8085/v1"
    config["trace"] = {"dir": str(tmp_path / "logs"), "save_text": False}
    return config


def test_default_is_off():
    import tomllib
    with open(os.path.join(ROOT, "config", "config.toml"), "rb") as f:
        section = tomllib.load(f)["guide"]
    settings = guide_settings({"guide": section})
    assert settings["enabled"] is False
    assert tuple(settings["caution_words"]) == DEFAULT_CAUTION_WORDS  # 설정 파일과 코드의 낱말이 같음
    with pytest.raises(GuideRefused, match="꺼져"):
        check_guide_allowed(config={"llm": {"base_url": "http://127.0.0.1:1/v1"}}, settings=settings)


@pytest.mark.parametrize("section", [{"enabled": "yes"}, {"allowed_apps": "a.exe"}, {"max_steps": 0}, {"max_steps": True}, {"max_minutes": 999}, {"caution_words": [""]},
                                     {"apps": [{"app": "a.exe"}]}, {"apps": [{"app": "", "words": ["가"]}]}])
def test_wrong_settings(section):
    with pytest.raises(ConfigError):
        guide_settings({"guide": section})


def test_outside_model_is_refused(tmp_path):
    config = make_config(tmp_path)
    config["llm"]["base_url"] = "https://api.example.com/v1"
    config["mpower"] = {"allow_external_llm": True}                   # 다른 기능에서 밖을 허락했어도 막음
    with pytest.raises(GuideRefused, match="밖으로"):
        check_guide_allowed(config=config, settings=guide_settings(config))


def run_command(config:dict, tmp_path, answers:list, picker_answers:list, monkeypatch, first:dict | None=None, **options)->tuple:
    screen = FakeScreen(first if first is not None else scene("white", [LEAVE]))
    overlay = FakeOverlay()
    monkeypatch.setattr("da_app.guide_cli.ModelPicker", lambda **kwargs: types.SimpleNamespace(next_step=FakePicker(picker_answers).next_step, calls=1, close=lambda: None))
    args = _make_parser().parse_args(["guide", "연차를 올리고 싶어"])
    left = list(answers)
    values = {"is_terminal": True, "platform": "win32", **options}
    code = run_guide(config=config, args=args, recorder=JsonlRecorder(folder=config["trace"]["dir"], save_text=config["trace"]["save_text"]), notify=lambda text: None,
                     read_line=lambda prompt: left.pop(0), make_parts=lambda: (screen, lambda: overlay), **values)
    return code, screen, overlay


def read_logs(tmp_path)->list[str]:
    lines:list = []
    for folder, _, files in os.walk(tmp_path):
        for name in files:
            with open(os.path.join(folder, name), encoding="utf-8") as f:
                lines += f.read().splitlines()
    return lines


def test_command_and_record(tmp_path, monkeypatch, capsys):
    config = make_config(tmp_path)
    code, _, overlay = run_command(config, tmp_path, ["1"], [DONE], monkeypatch)
    assert code == 0 and overlay.log[-1] == ("close",)
    lines = read_logs(tmp_path)
    assert len(lines) == 1
    row = json.loads(lines[0])
    assert row["guide"] == {"app": "approval.exe", "steps": 0, "cautions": 0, "end": "done"} and row["status"] == "ok" and row["source"] == "guide"
    for word in ["홍길동", "연차", "신청이 끝났습니다"]:                 # 창 제목 · 질문 · 말풍선 글이 남지 않음 (FR-018)
        assert word not in lines[0]
    assert "화면 안내 approval.exe 0단계 · done" in format_list([row]) and "approval.exe" in format_run(row, [])
    config["trace"]["save_text"] = True
    assert run_command(config, tmp_path, ["1"], [GuideError("서버")], monkeypatch)[0] == 2
    assert "홍길동" in read_logs(tmp_path)[1]
    black = scene("black")
    black["image"].paste("black", (0, 0, 400, 300))
    assert run_command(config, tmp_path, ["1"], [DONE], monkeypatch, first=black)[0] == 1      # 막힌 화면


@pytest.mark.parametrize("options,guide", [({"is_terminal": False}, {}), ({"platform": "darwin"}, {}), ({}, {"enabled": False})])
def test_command_is_refused(tmp_path, monkeypatch, capsys, options, guide):
    code, screen, _ = run_command(make_config(tmp_path, **guide), tmp_path, [], [DONE], monkeypatch, **options)
    assert code == 1 and screen.grabs == 0 and read_logs(tmp_path) == []


# 명령줄로 들어가 끝까지 닿는지 => 함수만 부르는 시험은 옵션이 빠진 것을 못 잡음
def test_real_command_line(monkeypatch, capsys):
    assert main(["guide", "연차 신청은 어떻게 올려?", "--window", "결재", "--quiet"]) == 1
    assert "화면 안내가 꺼져 있습니다" in capsys.readouterr().err
    seen:list = []
    monkeypatch.setattr("da_app.guide_cli.run_guide", lambda **given: seen.append(given["args"]) or 0)
    assert main(["guide", "질문"]) == 0 and seen[0].question == "질문" and seen[0].window is None


def test_not_allowed_app_cannot_be_chosen(tmp_path, monkeypatch, capsys):
    code, screen, _ = run_command(make_config(tmp_path, allowed_apps=["hr.exe"]), tmp_path, ["1", "q"], [DONE], monkeypatch)
    assert code == 0 and screen.grabs == 0


# 마우스 · 키보드를 움직이거나 그림을 파일로 적는 코드가 없음 (FR-004 · 014, T019)
def test_no_code_presses_or_saves():
    folder = os.path.join(ROOT, "packages", "da_guide", "da_guide")
    paths = [os.path.join(ROOT, "packages", "da_app", "da_app", "guide_cli.py")]
    for parent, _, files in os.walk(folder):
        paths += [os.path.join(parent, name) for name in files if name.endswith(".py")]
    forbidden = {"SendInput", "mouse_event", "keybd_event", "SetCursorPos", "SetPhysicalCursorPos", "PostMessageW", "SendMessageW", "PostMessageA", "SendMessageA", "Invoke", "SetValue",
                 "Toggle", "DoDefaultAction", "SetFocus", "SetForegroundWindow", "GetCurrentPattern", "SetWindowsHookExW", "event_generate", "invoke", "open"}
    for path in paths:
        with open(path, encoding="utf-8") as f:
            tree = ast.parse(f.read())
        names:set = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Attribute):
                names.add(node.attr)
            if isinstance(node, ast.Name):
                names.add(node.id)
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                names.add(node.value)                                 # getattr(user32, 'SendInput') 도
        assert names & forbidden == set(), path
        for node in ast.walk(tree):                                   # 그림 저장은 메모리(buffer)로만
            is_save = isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "save"
            if is_save:
                assert isinstance(node.args[0], ast.Name) and node.args[0].id == "buffer", path


# 도구 · 예약 · MCP · 레시피 · 웹이 화면 안내를 모름 (FR-017)
def test_only_the_command_can_start():
    allowed = {"guide_cli.py", "cli.py", "doctor.py"}
    for folder, _, files in os.walk(os.path.join(ROOT, "packages")):
        if "da_guide" in folder:
            continue
        for name in files:
            if name.endswith(".py") and name not in allowed:
                with open(os.path.join(folder, name), encoding="utf-8") as f:
                    text = f.read()
                assert "da_guide" not in text.replace("이 패키지는 da_guide 를 모르므로", "").replace("da_guide 의 GuideRun", "") and "guide_cli" not in text, name


# 표시 프로세스와 주고받기 => 작은 파이썬으로 대신함
def test_overlay_link():
    echo = "import sys, json\nprint('ready', flush=True)\nfor line in sys.stdin:\n    do = json.loads(line)['do']\n    if do == 'show': print('again', flush=True)\n    if do == 'hide': break"
    link = OverlayLink(command=[sys.executable, "-c", echo])
    link.show(box=(1, 2, 3, 4), text="여기", is_caution=False)
    assert link.lines.get(timeout=10) == "again"
    link.hide()                                                       # 표시 창이 꺼짐 => 그만둔 것으로
    link.process.wait(timeout=10)
    found:list = []
    while len(found) == 0:
        found = link.events()
    assert found == ["stop"]
    link.close()
    with pytest.raises(GuideError):
        OverlayLink(command=[sys.executable, "-c", "pass"])


# 이름에 조심할 낱말이 없어도 모델이 조심이라고 하면 붙임 (FR-012)
def test_model_can_say_caution():
    shot = ScreenShot(image=Image.new("RGB", (100, 100)), window=WindowInfo(1, "a.exe", "가"), box=(0, 0, 100, 100), elements=[ScreenElement("단추", "보기", (1, 1, 9, 9))], texts=[], is_cut=False)
    answer = '{"action": "point", "element": 1, "sure": true, "text": "누르세요", "caution": %s}'
    assert read_answer(answer=answer % "true", shot=shot, caution_words=()).is_caution
    assert not read_answer(answer=answer % "false", shot=shot, caution_words=()).is_caution


# 환경변수에 프록시가 있어도 화면 그림은 모델 서버로 바로 감 (FR-015)
def test_picture_never_goes_through_proxy(monkeypatch):
    monkeypatch.setenv("HTTP_PROXY", "http://127.0.0.1:9")
    monkeypatch.setenv("ALL_PROXY", "http://127.0.0.1:9")
    picker = ModelPicker(base_url="http://10.0.0.5:8085/v1", model="m", caution_words=())
    assert not picker.client.trust_env and picker.client._mounts == {}
    picker.close()


#######################################################################################################
# 6) 창 추천이 맞는지 (SC-011) — 업무 프로그램 5개, 질문 20개 가운데 18개 이상에서 맞는 창이 1번이고 하나뿐
#######################################################################################################
def test_suggestion_quality():
    apps = [{"app": "approval.exe", "name": "전자결재", "words": ["연차", "휴가", "결재", "품의", "출장"]}, {"app": "hr.exe", "name": "인사급여", "words": ["급여", "월급", "재직증명", "연말정산"]},
            {"app": "asset.exe", "name": "자산관리", "words": ["노트북", "모니터", "자산", "수리", "반납"]}, {"app": "ship.exe", "name": "물류출고", "words": ["출고", "송장", "재고", "배송"]},
            {"app": "crm.exe", "name": "고객상담", "words": ["고객", "상담", "손님", "문의"]}]
    windows = [WindowInfo(1, "msedge.exe", "뉴스 - Edge"), WindowInfo(2, "crm.exe", "한지민 고객 #48210"), WindowInfo(3, "ship.exe", "출고 대기"), WindowInfo(4, "asset.exe", "자산 목록"),
               WindowInfo(5, "explorer.exe", "2026 연차 대장"), WindowInfo(6, "hr.exe", "통합관리 v3.2"), WindowInfo(7, "approval.exe", "내 문서함")]
    questions = [("연차 신청은 어떻게 올려?", 7), ("반차 휴가를 쓰고 싶어", 7), ("의자를 사려면 품의를 어디서 써?", 7), ("부산 출장을 신청하고 싶어", 7), ("부장님 결재가 끝났는지 보고 싶어", 7),
                 ("이번 달 월급 명세서를 보고 싶어", 6), ("은행에 낼 재직증명서가 필요해", 6), ("연말정산 서류는 어디에 올려?", 6), ("급여가 언제 들어오는지 알고 싶어", 6),
                 ("노트북 화면이 깨졌어. 고쳐 줘", 4), ("새 모니터를 받고 싶어", 4), ("퇴사자 물건을 반납 처리하려면?", 4), ("의자에 붙은 자산번호로 찾고 싶어", 4),
                 ("부산 센터로 가는 송장을 뽑고 싶어", 3), ("복사용지 재고가 몇 개야?", 3), ("오늘 출고를 마감하려면?", 3), ("배송이 어디까지 갔는지 보고 싶어", 3),
                 ("새 손님을 등록하고 싶어", 2), ("지난 문의 내용을 보고 싶어", 2), ("전화 상담 기록을 남기고 싶어", 2)]
    right = 0
    for question, wanted in questions:
        choice = suggest_windows(question=question, windows=windows, apps=apps, allowed_apps=[])
        right += choice.best_count == 1 and choice.windows[0].id == wanted
    print(f'*창 추천: {right}/{len(questions)}')
    assert right >= 18
