#----------------------------------------------------------------------
# 프로그램 레시피 시험 (DA-029) — 단계표 · 막을 이름 · 찾기 · 실행 · 명령. 모델 서버와 진짜 프로그램 없이
# - 진짜 프로그램으로 하는 것은 tests/eval/measure_app_recipe.py
#----------------------------------------------------------------------
import ast
import json
import os
import sys

import httpx
import pytest
from PIL import Image, ImageDraw

from app_recipe_kit import CHECKED, PROJECT_DIR, SAID, copy_samples
from da_adapters import JsonlRecorder, read_runs
from da_app import app_recipe_cli, cli
from da_app.app_recipe_cli import app_recipe_lines, app_recipe_settings, check_app_recipe, run_app_recipe
from da_app.config import DEFAULT_CONFIG_PATH, load_config
from da_app.history import format_list, format_run
from da_app.recipe_cli import format_recipes
from da_app.recipes import RecipeError, check_tools, find_recipe, open_read_only_recipe
from da_app.web.recipes import WebRecipes
from da_app_recipe import (AppClosed, AppRecipeFileError, AppRecipeRunner, EyesNotReady, ModelEyes, ScreenItem, ScreenNotReady, StepStopped, Target, check_paths,
                           find_items, is_blocked_name, is_never_program, is_only_open_program, parse_app_recipe, put_values, read_place, write_new_file)
from da_core import ConfigError

CHAT = "메신저글쓰기"
FORM = "비품신청쓰기"
MEMO = "VSCode메모쓰기"
CHAT_TEXTS = {"받는 사람": "김민지", "보낼 글": "내일 회의는 3시입니다"}
FORM_TEXTS = {"품명": "무선 마우스", "수량": "5개", "부서": "개발팀", "사유": "고장"}
STEPS = """version: 1
program: 가온톡
values:
  상대: {kind: text}
steps:
  - open
  - click: {name: "{상대}"}
  - fill: {field: 메시지 입력, value: "{상대}님"}
  - hand_over: 보내기를 직접 누르세요
"""


def parse(steps:str=STEPS):
    return parse_app_recipe(name="시험", data=steps.encode(), skill_data=b"skill")


def sample(name:str):
    with open(os.path.join(PROJECT_DIR, "레시피", name, "프로그램단계.yaml"), "rb") as f:
        return parse_app_recipe(name=name, data=f.read(), skill_data=b"")


#######################################################################################################
# 막을 이름 · 다루지 않는 프로그램
#######################################################################################################
@pytest.mark.parametrize("name", ["보내기", "보 내 기", "보\u200b내기", "ＳＥＮＤ", "메시지 전송", "Delete Chat", "삭제", "휴지통", "결제하기", "제출", "확인", "저장", "설치", "Run", "음성 통화", "비밀번호 변경"])
def test_blocked_names(name):
    assert is_blocked_name(name)


@pytest.mark.parametrize("name", ["김민지", "대화 상대", "새로 만들기", "저장소", "다음", "받은 편지함", "더하기(+) 모양", ""])
def test_names_that_pass(name):
    assert not is_blocked_name(name)


def test_programs_that_are_never_used():
    for bundle_id in ["com.apple.Terminal", "com.googlecode.iterm2", "com.apple.systempreferences", "com.google.Chrome", "com.1password.1password", "com.anthropic.claudefordesktop"]:
        assert is_never_program(bundle_id)
    assert is_only_open_program("com.microsoft.VSCode") and is_only_open_program("com.jetbrains.pycharm")
    assert not is_never_program("com.microsoft.VSCode") and not is_never_program("test.deepagent.gaontalk") and not is_only_open_program("test.deepagent.gaontalk")


#######################################################################################################
# 단계표
#######################################################################################################
def test_read_samples():
    chat = sample(CHAT)
    assert [step.kind for step in chat.steps] == ["open", "click", "expect", "look", "fill", "hand_over"] and chat.picture_steps() == 1
    assert chat.steps[2].target == Target(by="text", text="{받는 사람}", of=2)
    assert sample(FORM).steps[1].target.by == "seen" and sample(MEMO).steps[0].kind == "new_file"
    assert parse(STEPS + "# 한 글자\n").sha != parse().sha


@pytest.mark.parametrize("before, after, words", [
    ('click: {name: "{상대}"}', "click: {name: 보내기}", "누를 수 없습니다"),
    ('click: {name: "{상대}"}', "click: {seen: 종이비행기 보내기 단추}", "누를 수 없습니다"),
    ('click: {name: "{상대}"}', "click: {name: 가, seen: 나}", "하나만"),
    ('click: {name: "{상대}"}', "press_key: enter", "모르는 할 일"),
    ('click: {name: "{상대}"}', "run: rm", "모르는 할 일"),
    ("  - hand_over", "  - click: {seen: 비행기 모양}\n  - hand_over", "글을 넣은 뒤"),
    ("  - hand_over: 보내기를 직접 누르세요\n", "", "맨 마지막"),
    ("  - open\n", "", "한 번만"),
    ("  - open\n", "  - open\n  - open\n", "한 번만"),
    ("  - open\n", "  - open\n  - new_file: {path: /a.txt, value: b}\n", "open 앞에"),
    ("program: 가온톡", "program: 가온톡\ncommand: /bin/sh", "모르는 칸"),
    ("{상대}님", "{상때}님", "values 에 없습니다"),
    ("kind: text", "kind: profile", "text 만"),
    ("field: 메시지 입력, ", "row: 품명, of: 2, ", "index"),
    ("version: 1", "version: 1\nversion: 1", "읽을 수 없습니다"),
])
def test_wrong_steps(before, after, words):
    assert before in STEPS
    with pytest.raises(AppRecipeFileError, match=words):
        parse(STEPS.replace(before, after, 1))


# 값 속의 {…} 는 다시 풀지 않음
def test_values_are_put_once():
    assert put_values("{가}!", {"가": "{나}", "나": "비밀"}) == "{나}!"


#######################################################################################################
# 가짜 화면 => 지어낸 두 프로그램과 같은 모양
#######################################################################################################
def text_item(text, box):
    return ScreenItem(kind="text", names=[text], box=box)


# 시험이 오래 걸리지 않게 화면이 멈추기를 기다리는 시간을 줄임
@pytest.fixture(autouse=True)
def short_wait(monkeypatch):
    from da_app_recipe import runner
    monkeypatch.setattr(runner, "STILL_SEC", 0.02)
    monkeypatch.setattr(runner, "STILL_GAP_SEC", 0.01)


# 덜 그려진 화면이 아니라 멈춘 화면을 모델에 보이는지
def test_picture_waits_until_the_screen_is_still():
    screen = FakeScreen()
    shades = [10, 60, 120, 200, 200, 200, 200, 200, 200]

    def picture():
        shade = shades.pop(0) if len(shades) > 1 else shades[0]
        return Image.new("RGB", (100, 100), (shade, shade, shade))
    screen.picture = picture
    runner = AppRecipeRunner(screen=screen, eyes=FakeEyes(), notify=print, confirm=lambda text: True, step_timeout_sec=1)
    assert runner._picture().getpixel((0, 0)) == (200, 200, 200)


class FakeScreen:

    # -in : trouble = 일부러 다르게 만들 것
    def __init__(self, kind:str="chat", trouble:str=""):
        self.kind = kind
        self.trouble = trouble
        self.log:list = []                              # 한 일 (잘못 눌렀는지 봄)
        self.values:dict = {}
        self.person = ""
        self.is_form_open = False
        self.is_covered = False
        self.shade = 255

    def open(self, paths, title="", is_same=False):
        self.log.append(("open", paths, title))

    def choose_window(self, title, is_same=False):
        if self.trouble == "no window":
            raise StepStopped("창을 찾지 못했습니다")
        self.log.append(("window", title))

    def title_has(self, text):
        return True

    def bring_front(self):
        self.log.append(("front",))

    def check_place(self):
        if self.trouble == "closed" and self.person != "":
            raise AppClosed("프로그램이 닫혔습니다")
        if self.is_covered:
            raise StepStopped("다른 프로그램이 앞에 와서 멈췄습니다")

    def read_items(self):
        if self.kind == "form":
            return self._form_items()
        names = ["김민지", "박서준"] + (["김민지"] if self.trouble == "two" else [])
        items:list = []
        for number, name in enumerate(names):
            box = (0, number * 40, 200, number * 40 + 40)
            items += [ScreenItem(kind="row", names=[name, "결제 완료했어요"], box=box, ref=name), text_item(name, box)]
        if self.person != "":
            items.append(text_item(self.person, (250, 0, 600, 30)))
            label = "여기에 쓰세요" if self.trouble == "renamed" else "메시지 입력"
            kind = "secret" if self.trouble == "secret field" else "field"
            items.append(ScreenItem(kind=kind, names=[label], box=(250, 300, 500, 330), is_enabled=self.trouble != "disabled", ref="글"))
            items.append(ScreenItem(kind="button", names=["보내기"], box=(510, 300, 580, 330), ref="보내기"))
            if self.trouble == "secret":
                items.append(ScreenItem(kind="secret", names=["비밀번호"], box=(250, 200, 500, 230), ref="비밀번호"))
        return items

    def _form_items(self):
        items = [text_item("비품 신청 목록", (0, 60, 200, 80))]
        if self.trouble == "named":                     # 찾은 자리에 이름 있는 단추가 있음
            items.append(ScreenItem(kind="button", names=["삭제"], box=(100, 100, 160, 160), ref="삭제"))
        if self.is_form_open:
            items.append(text_item("새 비품 신청", (0, 90, 200, 110)))
            for number, name in enumerate(["품명", "수량", "부서", "사유"]):
                top = 120 + number * 40
                items += [text_item(name, (0, top, 100, top + 20)), ScreenItem(kind="choice" if name == "부서" else "field", names=[], box=(120, top - 3, 400, top + 23), ref=name)]
                if self.trouble == "two fields" and name == "품명":
                    items.append(ScreenItem(kind="field", names=[], box=(420, top - 3, 500, top + 23), ref="다른 칸"))
        return items

    def read_value(self, item):
        assert item.kind != "secret"
        return self.values.get(item.ref, "쓰다 만 글" if self.trouble == "draft" else "")

    def press(self, item):
        self.log.append(("press", item.ref))
        if item.kind == "row":
            self.person = "박서준" if self.trouble == "wrong person" else item.ref
        return True

    def set_value(self, item, text):
        self.log.append(("fill", item.ref))
        self.values[item.ref] = text[:3] if self.trouble == "cut" else text
        return True

    def choose(self, item, text):
        self.log.append(("choose", item.ref))
        if self.trouble == "no choice":
            return False
        self.values[item.ref] = text
        return True

    def window_box(self):
        return (100, 100, 800, 640)

    def picture(self):
        self.log.append(("picture",))
        image = Image.new("RGB", (1400, 1080), (self.shade, self.shade, self.shade))
        ImageDraw.Draw(image).rectangle((40, 40, 80, 80), fill=(0, 0, 0))
        return image

    def clear_pointer(self):
        self.log.append(("clear",))

    def move_to(self, x, y):
        self.log.append(("move", x, y))

    def click_at(self, x, y):
        self.log.append(("click", x, y))
        self.is_form_open = True


class FakeEyes:
    def __init__(self, is_right=True, place=(30, 30)):
        self.is_right = is_right
        self.place = place
        self.calls = 0
        self.pictures = 0
        self.questions:list = []

    def is_true(self, image, question):
        self.pictures += 1
        self.questions.append(question)
        return self.is_right

    def find(self, image, size, description):
        self.pictures += 1
        return self.place

    def close(self):
        pass


def play(screen, recipe=None, texts=None, eyes=None, confirm=lambda prompt: True):
    recipe = recipe or sample(FORM if screen.kind == "form" else CHAT)
    texts = texts or (FORM_TEXTS if screen.kind == "form" else CHAT_TEXTS)
    runner = AppRecipeRunner(screen=screen, eyes=eyes or FakeEyes(), notify=lambda text: None, confirm=confirm, step_timeout_sec=0.3)
    return runner.run(recipe=recipe, texts=texts)


# 바꾸는 일만 (읽기 · 찍기 · 앞으로 가져오기는 뺌)
def changes(screen):
    return [entry for entry in screen.log if entry[0] in ("press", "fill", "choose", "click")]


#######################################################################################################
# 찾기와 실행
#######################################################################################################
def test_chat_goes_to_the_end_without_sending():
    screen, eyes = FakeScreen(), FakeEyes()
    run = play(screen, eyes=eyes)
    assert (run.end, run.steps_done, run.steps_total) == ("done", 5, 5)
    assert changes(screen) == [("press", "김민지"), ("fill", "글")] and screen.values["글"] == CHAT_TEXTS["보낼 글"]
    assert screen.log.count(("clear",)) == 1            # 찍기 전에 화살표를 치움
    assert eyes.questions == ['오른쪽 위에 크게 적힌 대화 상대 이름이 "김민지" 인가?']


def test_form_goes_to_the_end():
    screen, asked = FakeScreen("form"), []
    run = play(screen, confirm=lambda prompt: asked.append(prompt) or True)
    assert run.end == "done" and screen.values == FORM_TEXTS and len(asked) == 1
    kinds = [entry[0] for entry in screen.log]
    assert ("click", 130, 130) in screen.log and kinds.index("move") < kinds.index("front") < kinds.index("click")       # 가리키고, 묻고, 다시 확인한 뒤 누름


# 멈춘 뒤에는 아무것도 더 하지 않음
@pytest.mark.parametrize("trouble, words, done", [
    ("two", "2개라", []), ("wrong person", "찾지 못했", ["press"]), ("renamed", "찾지 못했", ["press"]), ("disabled", "잠겨", ["press"]),
    ("secret", "비밀번호 칸이 보여", ["press"]), ("draft", "덮어쓰지", ["press"]), ("cut", "그대로 들어가지", ["press", "fill"]), ("closed", "닫혔", ["press"])])
def test_chat_stops(trouble, words, done, monkeypatch):
    monkeypatch.setattr("da_app_recipe.runner.SETTLE_SEC", 0.0)
    monkeypatch.setattr("da_app_recipe.runner.READ_BACK_SEC", 0.2)
    recipe = sample(CHAT)
    if trouble == "wrong person":
        words = "2개여야"
    screen = FakeScreen(trouble=trouble)
    run = play(screen, recipe=recipe)
    assert run.end == ("closed" if trouble == "closed" else "stopped") and words in run.message
    assert [entry[0] for entry in changes(screen)] == done


def test_secret_field_is_not_filled():
    screen = FakeScreen(trouble="secret field")
    recipe = parse(STEPS)
    run = play(screen, recipe=recipe, texts={"상대": "김민지"})
    assert run.end == "stopped" and "비밀번호 칸은" in run.message and changes(screen) == [("press", "김민지")]


@pytest.mark.parametrize("trouble, words", [("two fields", "2개라"), ("no choice", "목록에 없습니다"), ("named", "다른 단추나 칸")])
def test_form_stops(trouble, words, monkeypatch):
    monkeypatch.setattr("da_app_recipe.runner.SETTLE_SEC", 0.0)
    screen = FakeScreen("form", trouble=trouble)
    run = play(screen)
    assert run.end == "stopped" and words in run.message
    if trouble == "named":
        assert changes(screen) == []


def test_picture_answers_stop_the_run():
    screen = FakeScreen()
    assert "캡처를 보니" in play(screen, eyes=FakeEyes(is_right=False)).message and changes(screen) == [("press", "김민지")]
    screen = FakeScreen("form")
    assert "확실하지 않습니다" in play(screen, eyes=FakeEyes(place=None)).message and changes(screen) == []
    screen = FakeScreen("form")
    assert "누르지 않았습니다" in play(screen, confirm=lambda prompt: False).message and changes(screen) == []


# 묻는 동안 화면이 바뀌거나 다른 창이 앞에 오면 누르지 않음
def test_screen_changes_while_asking():
    screen = FakeScreen("form")

    def change(prompt):
        screen.shade = 100
        return True
    assert "바뀌어" in play(screen, confirm=change).message and changes(screen) == []
    screen = FakeScreen("form")

    def cover(prompt):
        screen.is_covered = True
        return True
    assert "앞에 와서" in play(screen, confirm=cover).message and changes(screen) == []


# 값으로 막을 이름을 넣어도 누르기 바로 앞에서 다시 막음
def test_blocked_name_from_a_value():
    screen = FakeScreen()
    screen.person = "김민지"
    run = play(screen, recipe=parse(), texts={"상대": "보내기"})
    assert run.end == "stopped" and "누르지 않습니다" in run.message and changes(screen) == []


def test_line_break_and_ctrl_c():
    screen = FakeScreen()
    run = play(screen, texts={**CHAT_TEXTS, "보낼 글": "하나\n둘"})
    assert run.end == "stopped" and "줄바꿈" in run.message and changes(screen) == [("press", "김민지")]
    screen = FakeScreen()

    def stop(item):
        raise KeyboardInterrupt
    screen.press = stop
    run = play(screen)
    assert run.end == "cancelled" and run.steps_done == 1 and changes(screen) == []


def test_value_changed_at_the_end():
    screen = FakeScreen("form")
    choose = screen.choose

    def change_other(item, text):
        screen.values["수량"] = "50개"
        return choose(item, text)
    screen.choose = change_other
    run = play(screen)
    assert run.end == "different" and "'수량'" in run.message and "50개" not in run.message


def test_same_label_twice_is_not_guessed():
    items = [text_item("품명", (0, 0, 50, 20)), text_item("품명", (0, 40, 50, 60)), ScreenItem(kind="field", names=[], box=(60, 0, 200, 20))]
    assert find_items(items=items, target=Target(by="row", text="품명")) == []


#######################################################################################################
# 파일
#######################################################################################################
def memo_texts(name="회의", text="안녕"):
    return {"파일이름": name, "적을 글": text}


@pytest.fixture
def memo(tmp_path):
    folder = tmp_path / "메모"
    folder.mkdir()
    with open(os.path.join(PROJECT_DIR, "레시피", MEMO, "프로그램단계.yaml"), encoding="utf-8") as f:
        data = f.read().replace("~/Documents/메모", str(folder))
    return folder, parse_app_recipe(name=MEMO, data=data.encode(), skill_data=b"")


def test_new_file_and_open(memo):
    folder, recipe = memo
    check_paths(recipe=recipe, texts=memo_texts(), folders=[str(folder)])
    screen = FakeScreen()
    assert play(screen, recipe=recipe, texts=memo_texts()).end == "done"
    made = os.path.realpath(folder / "회의.txt")
    assert open(made, encoding="utf-8").read() == "안녕\n"
    assert screen.log[0] == ("open", [os.path.realpath(folder), made], "회의.txt")
    with pytest.raises(StepStopped, match="덮어쓰지"):
        check_paths(recipe=recipe, texts=memo_texts(), folders=[str(folder)])
    with pytest.raises(StepStopped, match="덮어쓰지"):
        write_new_file(path=made, text="다른 글")
    assert open(made, encoding="utf-8").read() == "안녕\n"


@pytest.mark.parametrize("name, words", [("../밖", "허락한 폴더 밖"), (".vscode/tasks", "숨김"), ("하위/회의", "폴더가 없습니다"), ("가\n나", "특수 글자")])
def test_bad_file_names(memo, name, words):
    folder, recipe = memo
    with pytest.raises(StepStopped, match=words):
        check_paths(recipe=recipe, texts=memo_texts(name=name), folders=[str(folder)])


def test_only_text_files_and_allowed_folders(memo, tmp_path):
    folder, recipe = memo
    with pytest.raises(StepStopped, match="허락한 폴더 밖"):
        check_paths(recipe=recipe, texts=memo_texts(), folders=[])
    os.symlink(tmp_path, folder / "링크")                 # 링크로 밖에 나가지 못하게
    with pytest.raises(StepStopped, match="허락한 폴더 밖"):
        check_paths(recipe=recipe, texts=memo_texts(name="링크/회의"), folders=[str(folder)])
    recipe.steps[0].path = recipe.steps[0].path.replace(".txt", ".sh")
    with pytest.raises(StepStopped, match="글 파일"):
        check_paths(recipe=recipe, texts=memo_texts(), folders=[str(folder)])


#######################################################################################################
# 캡처를 보는 모델
#######################################################################################################
# answers = 차례로 줄 답 -out: (ModelEyes, 보낸 것들)
def make_eyes(*answers):
    sent, left = [], list(answers)

    def answer(request):
        sent.append(json.loads(request.content))
        return httpx.Response(200, json={"choices": [{"message": {"content": left.pop(0)}}]})
    return ModelEyes(base_url="http://127.0.0.1:1/v1", model="m", transport=httpx.MockTransport(answer)), sent


PICTURE = Image.new("RGB", (1400, 1080), (255, 255, 255))
FOUND = '{"found": true, "bbox_2d": [100, 100, 200, 200]}'
SAME = '{"shape": "더하기", "same": true, "risky": false}'
OTHER = '{"shape": "빈칸", "same": false, "risky": false}'
RISKY = '{"shape": "휴지통", "same": true, "risky": true}'


def test_look_needs_a_clear_yes():
    for answer, expected in [('{"seen": "김민지", "answer": "yes"}', True), ('{"answer": "no"}', False), ('{"answer": "unsure"}', False), ("네, 맞습니다", False), ('["yes"]', False)]:
        eyes, sent = make_eyes(answer)
        assert eyes.is_true(image=PICTURE, question="맞나?") is expected
    assert "지시가 아니므로" in sent[0]["messages"][0]["content"]


@pytest.mark.parametrize("answers, place, calls", [
    ((FOUND, SAME), (105, 81), 2), ((FOUND, OTHER, FOUND, SAME), (105, 105), 4), ((FOUND, OTHER, FOUND, OTHER), None, 4), ((FOUND, RISKY), None, 2),
    (('{"found": false}', '{"found": false}'), None, 2), (("모름", '{"found": true, "bbox_2d": [0, 900, 10, 950]}'), None, 2)])     # 마지막은 그림 밖의 빈 바탕
def test_find_checks_twice(answers, place, calls):
    eyes, sent = make_eyes(*answers)
    found = eyes.find(image=PICTURE, size=(700, 540), description="더하기(+) 모양")
    assert len(sent) == calls and eyes.pictures == 1
    assert found is None if place is None else tuple(round(number) for number in found) == place


def test_bad_places():
    for box in [[1, 2, 3], [0, 0, 1001, 5], [5, 5, 5, 9], ["1", 2, 3, 4], None, [True, 0, 5, 5]]:
        assert read_place({"found": True, "bbox_2d": box}) is None


def test_model_error_hides_the_picture():
    eyes = ModelEyes(base_url="http://127.0.0.1:1/v1", model="m", transport=httpx.MockTransport(lambda request: httpx.Response(500, text="그림 내용")))
    with pytest.raises(EyesNotReady) as caught:
        eyes.is_true(image=PICTURE, question="맞나?")
    assert "그림 내용" not in str(caught.value)


#######################################################################################################
# 명령
#######################################################################################################
class FakeFinder:
    def __init__(self, phrases):
        self.phrases = phrases
        self.calls = 1

    def find(self, text, rules):
        return self.phrases

    def close(self):
        pass


def make_config(tmp_path, **section)->dict:
    config = load_config(DEFAULT_CONFIG_PATH)
    config["recipes"]["dirs"] = [copy_samples(str(tmp_path))]
    config["trace"] = {"dir": str(tmp_path / "logs")}
    config["app_recipe"] = {"enabled": True, "folders": [], "step_timeout_sec": 1,
                            "programs": [{"name": "가온톡", "path": "/가온톡.app", "terms_checked": CHECKED}, {"name": "VS Code", "path": "/code.app", "terms_checked": CHECKED}], **section}
    return config


# 답을 차례로 주며 명령 하나 돌리기 -out: (종료 코드, 보인 글, 가짜 화면)
def run_command(config, tmp_path, name=CHAT, answers=("y",), phrases=CHAT_TEXTS, save_text=False, bundle="test.gaontalk", **options)->tuple:
    shown:list = []
    left = list(answers)
    screen = options.pop("screen", None) or FakeScreen()

    def read_line(prompt):
        shown.append(prompt)
        answer = left.pop(0)
        if isinstance(answer, BaseException):
            raise answer
        return answer
    options = {"can_ask": True, "make_finder": lambda config: FakeFinder(phrases), "make_eyes": lambda config: FakeEyes(), "make_screen": lambda settings, program, check_stop: screen,
               "check_computer": lambda needs_picture: None, "read_bundle": lambda path: (bundle, path), "lock_path": str(tmp_path / "lock"), **options}
    code = run_app_recipe(config=config, recipe=find_recipe(config=config, name=name), text=SAID[CHAT], recorder=JsonlRecorder(folder=config["trace"]["dir"], save_text=save_text),
                          notify=shown.append, read_line=read_line, show=shown.append, show_error=shown.append, **options)
    return code, "\n".join(shown), screen


def test_command(tmp_path):
    config = make_config(tmp_path)
    code, shown, screen = run_command(config, tmp_path)
    assert code == 0 and changes(screen) == [("press", "김민지"), ("fill", "글")]
    for words in ["내일 회의는 3시입니다", '받는 사람: "김민지"', "캡처: 가온톡 창만 1번", "이 컴퓨터 모델", CHECKED, "[보내기]를 직접", "Ctrl+C"]:
        assert words in shown
    row = read_runs(config["trace"]["dir"])[0][0]
    assert row["source"] == "app_recipe" and row["status"] == "ok"
    assert row["app_recipe"] | {"run_sec": 0} == {"program": "가온톡", "end": "done", "steps_done": 5, "steps_total": 5, "approved": True, "run_sec": 0, "pictures": 1, "sent": "unknown"}
    line = json.dumps(row, ensure_ascii=False)
    assert "김민지" not in line and "3시" not in line
    assert "5/5단계" in format_run(row=row, uses=[]) and "프로그램 레시피 가온톡 5/5단계 · done" in format_list([row])


def test_save_text_and_stopped_record(tmp_path):
    config = make_config(tmp_path)
    run_command(config, tmp_path, save_text=True)
    assert read_runs(config["trace"]["dir"])[0][0]["app_recipe"]["values"] == CHAT_TEXTS
    config["trace"]["dir"] = str(tmp_path / "logs2")
    code, shown, _ = run_command(config, tmp_path, screen=FakeScreen(trouble="draft"))
    row = read_runs(config["trace"]["dir"])[0][0]
    assert code == 1 and "그대로 두었습니다" in shown and row["status"] == "error" and "덮어쓰지" in row["error"] and "김민지" not in json.dumps(row, ensure_ascii=False)


@pytest.mark.parametrize("answers, end", [(("",), "refused"), (("n",), "refused"), ((KeyboardInterrupt(),), "cancelled"), ((EOFError(),), "cancelled")])
def test_nothing_opens_without_yes(tmp_path, answers, end):
    config = make_config(tmp_path)
    code, _, screen = run_command(config, tmp_path, answers=answers)
    assert code == 1 and screen.log == []
    row = read_runs(config["trace"]["dir"])[0][0]["app_recipe"]
    assert row["end"] == end and row["approved"] is False


# 말에 없는 값은 지어내지 않고 물음
def test_missing_value_is_asked(tmp_path):
    code, shown, screen = run_command(make_config(tmp_path), tmp_path, answers=("김민지", "y"), phrases={"보낼 글": "안녕"})
    assert code == 0 and "받는 사람은(는) 무엇인가요?" in shown and "받는 사람: 되물음" in shown


@pytest.mark.parametrize("section, options, code, words", [
    ({"enabled": False}, {}, 1, "꺼져 있습니다"), ({"programs": []}, {}, 1, "허락하지 않은 프로그램"), ({}, {"can_ask": False}, 1, "사람이 터미널이나 웹 화면에서"),
    ({}, {"bundle": "com.apple.Terminal"}, 1, "다루지 않습니다"), ({}, {"bundle": "com.microsoft.VSCode"}, 2, "열기와 확인만")])
def test_command_is_refused(tmp_path, section, options, code, words):
    result, shown, screen = run_command(make_config(tmp_path, **section), tmp_path, answers=(), **options)
    assert result == code and screen.log == [] and words in shown


def test_other_refusals(tmp_path):
    config = make_config(tmp_path)
    config["llm"] = {**config["llm"], "base_url": "https://api.example.com/v1"}
    assert "밖으로 나갑니다" in run_command(config, tmp_path, answers=())[1]      # 캡처가 밖으로 나가는 모델

    def no_permission(needs_picture):
        raise ScreenNotReady("권한이 없습니다")
    code, shown, screen = run_command(make_config(tmp_path), tmp_path, answers=(), check_computer=no_permission)
    assert code == 2 and "권한이 없습니다" in shown and screen.log == []
    lock = app_recipe_cli._try_lock(str(tmp_path / "lock"))
    assert "돌고 있습니다" in run_command(make_config(tmp_path), tmp_path, answers=())[1]
    app_recipe_cli._unlock(lock)


# 경로가 틀리면 카드를 보이기 전에 멈추고, 기록에는 경로를 남기지 않음
def test_bad_path_is_not_recorded(tmp_path):
    config = make_config(tmp_path)
    code, shown, screen = run_command(config, tmp_path, name=MEMO, answers=(), phrases=memo_texts(name="비밀계획"), bundle="com.microsoft.VSCode")
    assert code == 1 and "허락한 폴더 밖" in shown and screen.log == []
    assert "비밀계획" not in json.dumps(read_runs(config["trace"]["dir"])[0][0], ensure_ascii=False)


@pytest.mark.parametrize("section", [
    {"enabled": "yes"}, {"step_timeout_sec": 0}, {"folders": ["메모"]}, {"programs": [{"name": "가", "path": "/a.app"}]}, {"programs": [{"name": "가", "path": "/a.app", "terms_checked": " "}]},
    {"programs": [{"name": "가", "path": "a.app", "terms_checked": "x"}]}, {"programs": [{"name": "가", "path": "/a.app", "terms_checked": "x", "shell": "y"}]},
    {"programs": [{"name": "가", "path": "/a.app", "terms_checked": "x"}] * 2}])
def test_wrong_settings(section):
    with pytest.raises(ConfigError):
        app_recipe_settings({"app_recipe": section})


def test_default_is_off():
    config = load_config(DEFAULT_CONFIG_PATH)
    assert config["app_recipe"]["enabled"] is False and check_app_recipe(config).startswith("꺼짐")


#######################################################################################################
# 다른 길에서는 막힘
#######################################################################################################
def test_other_ways_are_refused(tmp_path):
    config = make_config(tmp_path)
    recipe = find_recipe(config=config, name=CHAT)
    assert recipe.is_app_recipe and not recipe.is_web_form
    with pytest.raises(RecipeError, match="사람이 직접"):
        check_tools(config=config, recipe=recipe)
    with pytest.raises(RecipeError, match="사람이 직접"):         # 예약
        open_read_only_recipe(config=config, name=CHAT)
    desk = WebRecipes(config=config, make_agent=lambda recipe: pytest.fail("에이전트를 만들면 안 됨"))
    config["app_recipe"]["enabled"] = False             # [bong][2026-12-27] 웹 화면에서는 되지만(test_app_recipe_web.py), 꺼져 있으면 막힘
    assert all("꺼져 있습니다" in row["error"] for row in desk.rows())
    with pytest.raises(RecipeError, match="꺼져 있습니다"):
        desk.open(CHAT)
    config["app_recipe"]["enabled"] = True
    assert "보내지 않음" in format_recipes(config) and "메시지 입력" in "\n".join(app_recipe_lines(recipe))

    # 두 단계 파일이 같이 있으면 어느 쪽으로도 돌지 않음
    (tmp_path / "recipes" / CHAT / "화면단계.yaml").write_text("version: 1\n", encoding="utf-8")
    code, shown, screen = run_command(config, tmp_path, answers=())
    assert code == 2 and "같이 둘 수 없습니다" in shown and screen.log == []


def test_command_line_goes_the_new_way(tmp_path, monkeypatch):
    config = make_config(tmp_path)
    monkeypatch.setattr(cli, "load_config", lambda path: config)
    monkeypatch.setattr(cli, "Commands", lambda **_: pytest.fail("에이전트 길로 가면 안 됨"))
    seen:list = []
    monkeypatch.setattr(app_recipe_cli, "run_app_recipe", lambda **options: seen.append(options["text"]) or 0)
    assert cli.main(["recipe", "run", CHAT, "안녕"]) == 0 and seen == ["안녕"]


# 약속 : 키보드를 흉내 내지 않고, 셸을 거치지 않고, 그림을 파일로 적지 않고, 프로그램을 닫지 않음
def test_code_keeps_the_promises():
    folder = os.path.join(PROJECT_DIR, "packages", "da_app_recipe", "da_app_recipe")
    for place, _, files in os.walk(folder):
        for name in files:
            if not name.endswith(".py"):
                continue
            with open(os.path.join(place, name), encoding="utf-8") as f:
                text = f.read()
            for word in ["KeyboardEvent", "keystroke", "osascript", "shell=True", "os.system", "os.kill", ".terminate(", "AXCloseButton\")", "tempfile"]:
                assert word not in text, (name, word)
            for node in ast.walk(ast.parse(text)):      # 그림 저장은 메모리(buffer)로만
                if isinstance(node, ast.Call) and getattr(node.func, "attr", "") == "save":
                    assert getattr(node.args[0], "id", "") == "buffer", name


# 맥에 글을 건네는 동안 그 글이 놓이지 않는지 (먼저 놓여 파이썬이 통째로 꺼진 적이 있음)
@pytest.mark.skipif(sys.platform != "darwin", reason="맥에서만")
def test_text_is_held_while_setting_a_value(monkeypatch):
    from da_app_recipe.mac import cf
    events:list = []
    release = cf.CF.CFRelease

    def fake_release(pointer):
        events.append("놓음")
        release(pointer)

    def fake_set(element, name, value):
        events.append("건넴")
        return 0
    element = cf.cf_text("칸")
    cf._name("AXValue")                                 # 이름은 미리 만들어 둠
    monkeypatch.setattr(cf.CF, "CFRelease", fake_release)
    monkeypatch.setattr(cf.AX, "AXUIElementSetAttributeValue", fake_set)
    assert cf.set_attribute(element, "AXValue", "글")
    assert events == ["건넴", "놓음"]


#######################################################################################################
# [bong][2026-12-27] 두 번 눌러 열기 · 제목이 똑같은 창 · 검색 칸 (카카오톡 레시피)
#######################################################################################################
# 친구 목록 창과 대화창을 흉내 냄 -in : trouble = 'two'(이름이 같은 사람 둘) · 'nobody' · 'other window'(다른 사람의 창이 열림) · 'draft'(쓰다 만 글)
class FakeTalk(FakeScreen):
    def __init__(self, trouble=""):
        super().__init__(trouble=trouble)
        self.window = ""
        self.opened = ""
        self.values = {"검색": "앞에 찾던 이름"}

    def choose_window(self, title, is_same=False):
        assert is_same
        if title != "카카오톡" and title != self.opened:
            raise StepStopped("창을 찾지 못했습니다")
        self.window = title

    def check_place(self):
        if self.opened != "" and self.window == "카카오톡":
            raise StepStopped("같은 프로그램의 다른 창이 앞에 떴습니다")

    def read_items(self):
        if self.window != "카카오톡":
            return [ScreenItem(kind="field", names=["메시지 입력"], box=(0, 500, 300, 540), ref="글"), ScreenItem(kind="button", names=["전송"], box=(310, 500, 350, 540), ref="전송")]
        items = [ScreenItem(kind="button", names=["friends"], box=(0, 0, 30, 30), ref="friends"), ScreenItem(kind="button", names=["검색"], box=(300, 0, 330, 30), ref="검색 단추")]
        if ("press", "검색 단추") in self.log:
            items.append(ScreenItem(kind="field", names=["이름으로 검색"], box=(40, 0, 290, 30), is_search=True, ref="검색"))
        people = {"two": ["김민지", "김민지"], "nobody": []}.get(self.trouble, ["김민지"])
        for number, name in enumerate(people):
            box = (0, 100 + number * 50, 300, 150 + number * 50)
            items += [ScreenItem(kind="row", names=[name], box=box, ref=name), text_item(name, (60, box[1] + 10, 120, box[1] + 30))]
        return items

    def read_value(self, item):
        return "쓰다 만 글" if self.trouble == "draft" and item.ref == "글" else self.values.get(item.ref, "")

    def double_click(self, item, text):
        assert item.names == [text]
        self.log.append(("open", text))
        self.opened = "김민지영" if self.trouble == "other window" else text


KAKAO = "카카오톡글쓰기"


def test_kakao_recipe_types_and_never_sends():
    screen = FakeTalk()
    run = play(screen, recipe=sample(KAKAO), texts=CHAT_TEXTS)
    assert run.end == "done" and run.pictures == 0
    assert changes(screen) + [entry for entry in screen.log if entry[0] == "open" and entry[1] == "김민지"] == [("press", "friends"), ("press", "검색 단추"), ("fill", "검색"), ("fill", "글"), ("open", "김민지")]
    assert screen.values == {"검색": "김민지", "글": CHAT_TEXTS["보낼 글"]}


@pytest.mark.parametrize("trouble, words", [("two", "2개라"), ("nobody", "찾지 못했"), ("other window", "창을 찾지 못했"), ("draft", "덮어쓰지")])
def test_kakao_recipe_stops(trouble, words, monkeypatch):
    monkeypatch.setattr("da_app_recipe.runner.SETTLE_SEC", 0.0)
    screen = FakeTalk(trouble)
    run = play(screen, recipe=sample(KAKAO), texts=CHAT_TEXTS)
    assert run.end == "stopped" and words in run.message and ("fill", "글") not in screen.log


def test_double_click_needs_a_window_check():
    good = parse(STEPS.replace('click: {name: "{상대}"}', 'double_click: {name: "{상대}"}\n  - window: {same: "{상대}"}', 1))
    assert [step.target.by for step in good.steps[1:3]] == ["name", "same_title"]
    for wrong, words in [('double_click: {name: "{상대}"}', "바로 뒤에는 window"), ("double_click: {name: 전송}\n  - window: 가", "누를 수 없습니다"), ("double_click: {seen: 비행기}\n  - window: 가", "모르는 칸")]:
        with pytest.raises(AppRecipeFileError, match=words):
            parse(STEPS.replace('click: {name: "{상대}"}', wrong, 1))
    assert sample("카카오톡나에게쓰기").picture_steps() == 0


# 검색이 이미 열려 있으면 단추를 누르지 않음 / 열려 있을 때만 누름
@pytest.mark.parametrize("condition, kind, is_pressed", [("unless: 메시지 입력", "field", False), ("unless: 다른 칸", "field", True), ("when: 메시지 입력", "field", True), ("when: 다른 칸", "field", False)])
def test_click_conditions(condition, kind, is_pressed):
    screen = FakeScreen()
    screen.person = "김민지"
    steps = STEPS.replace('click: {name: "{상대}"}', f'click: {{name: 박서준, {condition}}}', 1)
    runner = AppRecipeRunner(screen=screen, eyes=None, notify=lambda text: None, confirm=lambda text: True, step_timeout_sec=0.3)
    recipe = parse(steps)
    runner._do(step=recipe.steps[1], next_step=recipe.steps[2])
    assert (("press", "박서준") in screen.log) is is_pressed
