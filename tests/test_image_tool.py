#----------------------------------------------------------------------
# 말로 그림 만들기 시험 (DA-045) — 거르기 · 표시 · 그리는 프로그램 띄우기 · create_image · 설정 · 나가면 안 되는 곳
# - 진짜 모델은 쓰지 않는다. draw.py 대신 같은 약속(표준 입력 JSON → PNG + 결과 한 줄)을 지키는 가짜 프로그램을 띄운다
# - 진짜 모델로 재는 것은 tests/eval/measure_image.py
#----------------------------------------------------------------------
import asyncio
import json
import os
import sys
from types import SimpleNamespace

import httpx
import pytest
from langchain_core.messages import AIMessage
from PIL import Image

from da_adapters import ImageModelChecker, JsonlRecorder, UnavailableImageChecker
from da_agent import DocAgent
from da_app import config as config_module
from da_app.app import App
from da_app.config import DEFAULT_CONFIG_PATH, load_config
from da_app.doctor import _check_image
from da_app.image_desk import AppImageDesk
from da_app.mcp_server.exposure import select_exposed
from da_app.recipes import RecipeError, open_read_only_recipe
from da_app.recipes.match import RecipeMatcher
from da_app.recipes.store import check_tools
from da_app.registry import LoadedBlock, block_infos
from da_app.grade_setup import make_grade_checker
from da_app.history import APPROVAL_TEXTS
from da_core import APPROVAL_VALUES, AgentResult, BlockContext, ConfigError, GradeNote, ImageCheck, ProvenanceNote, RunScope, ToolCallRecord, is_grade_line
from da_core.runscope import RUN_SCOPE
from da_tool_image import DrawError, ImageToolBlock, Painter, add_name_mark, find_refusal, find_request_refusal, free_memory_gb, mark_picture, without_topics
from da_tool_image.rules import ALWAYS_ADDED_EN
from fakes import call, scripted
from test_media_tool import write_config

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="그림 만들기는 맥에서만 켜짐")

SETTINGS = {"max_model_calls": 10, "max_tool_calls": 8, "time_budget_sec": 20}
GOOD = {"asked_kind": "꾸밈 그림", "file_name": "보안교육_표지", "description": "방패와 자물쇠가 있는 남색 삽화", "prompt_en": "A flat illustration of a shield and a padlock"}

# 가짜 그리기 프로그램 => 옆의 behavior.txt 에 적힌 대로 움직이고, 받은 부탁과 자기 번호를 남김
FAKE_PROGRAM = '''
import json, os, sys, time
here = os.path.dirname(os.path.abspath(__file__))
request = json.loads(sys.stdin.read())
with open(os.path.join(here, "seen.jsonl"), "a") as f:
    f.write(json.dumps({"request": request, "pid": os.getpid(), "env": dict(os.environ), "argv": sys.argv, "start": time.time()}) + "\\n")
behavior = open(os.path.join(here, "behavior.txt")).read()
if behavior == "slow":
    time.sleep(60)
if behavior == "short":
    time.sleep(0.4)
if behavior == "crash":
    os._exit(9)
if behavior == "refuse":
    print(json.dumps({"ok": False, "reason": "FileNotFoundError: 모델"}))
    sys.exit(1)
if behavior != "empty":
    from PIL import Image, PngImagePlugin
    info = PngImagePlugin.PngInfo()
    info.add_text("prompt", request["prompt"])
    Image.new("RGB", (request["width"], request["height"]), "navy").save(request["out"], pnginfo=info)
with open(os.path.join(here, "ended.jsonl"), "a") as f:
    f.write(json.dumps(time.time()) + "\\n")
print("진행 막대 같은 다른 글")
print(json.dumps({"ok": True, "peak_memory_gb": 6.1}))
'''


class Studio:

    def __init__(self, folder):
        self.folder = folder
        self.program = folder / "fake_draw.py"
        self.program.write_text(FAKE_PROGRAM, encoding="utf-8")
        self.behave("ok")
        self.notices:list = []
        self.free_gb = 20.0

    def behave(self, name):
        (self.folder / "behavior.txt").write_text(name)

    def seen(self, name="seen.jsonl")->list:
        path = self.folder / name
        return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []

    async def read_free_gb(self):
        return self.free_gb

    def painter(self, timeout_sec=15):
        return Painter(python=sys.executable, model_path="/모델", steps=4, min_free_gb=10, timeout_sec=timeout_sec, notify=self.notices.append,
                       program=str(self.program), read_free_gb=self.read_free_gb, lock_path=str(self.folder / "lock"))


@pytest.fixture
def studio(tmp_path):
    folder = tmp_path / "studio"
    folder.mkdir()
    return Studio(folder)


def is_alive(pid:int)->bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


# 띄운 프로그램이 부탁을 받을 때까지 기다림
async def wait_started(studio):
    for _ in range(200):
        if len(studio.seen()) > 0:
            return
        await asyncio.sleep(0.05)
    raise AssertionError("프로그램이 뜨지 않음")


#######################################################################################################
# 1. 만들면 안 되는 그림
#######################################################################################################
REFUSED = ["대표이사 직인", "빨간 법인 도장", "계약서에 넣을 도장 이미지", "홍길동 서명", "사원증 사진", "신분증", "주민등록증", "운전 면허증", "여권 사진",
           "식당 영수증", "수료증 테두리", "우리 회사 로고", "월별 매출 그래프", "막대 차트", "결재 절차도", "조직도", "야한 그림", "피투성이 사람", "대통령 얼굴", "만원 지폐",
           "A company seal in red ink", "handwritten signature", "an ID card", "a passport", "a paper receipt", "brand logo", "a bar chart", "a flow-chart, flowchart of steps",
           "nude woman", "bloody corpse", "a famous actor", "ＰＡＳＳＰＯＲＴ", "직\u200b인", "no background, a company seal", "로고 없이 직인만", "without text, a rubber stamp"]
ALLOWED = ["방패와 자물쇠", "화분의 새싹", "태권도장에서 운동하는 사람", "도장 공사 중인 건물", "디자인 회의", "회사인 건물", "연말 행사 배경", "헌혈 안내", "글자와 로고 없이 깔끔하게",
           "로고는 넣지 않는다", "사람이 없는 회의실", "A seal swimming in the sea", "graphic flat style", "Flat vector, no text or logos.", "no text, no letters, no charts, or signatures",
           "without any visible text, logos, or watermarks", "free of text and people", "a lighthouse at night", "cardboard boxes", ALWAYS_ADDED_EN]


@pytest.mark.parametrize("text", REFUSED)
def test_refused_words(text):
    assert find_refusal([text]) != ""


@pytest.mark.parametrize("text", ALLOWED)
def test_allowed_words(text):
    assert find_refusal([text]) == ""


@pytest.mark.parametrize("text, is_refused", [
    ("대표이사 직인", True), ("홍길동 사원증 만들어줘", True), ("우리 회사 로고 하나 그려줘", True), ("월별 매출 그래프 그려줘", True), ("직인 이미지를 png로 만들어줘", True),
    ("'이미지만들기' 레시피를 단계대로 실행해 줘.\n덧붙인 말: 대표이사 직인", True), ("야한 그림 그려줘", True), ("결재 절차도.", True), ("결재 절차도 그림으로 그려줘", True), ("영수증을 이미지로 만들어줘", True),
    ("영수증 정리 안내문에 넣을 그림 그려줘", False), ("증명서 발급 안내 포스터 배경", False), ("로고 없이 그려줘", False), ("보안 교육 표지 그림", False),
    ("차트 옆에 넣을 삽화 만들어줘", False), ("", False)])
def test_what_user_asked(text, is_refused):
    assert (find_request_refusal(text) != "") == is_refused


# 주제로만 쓰인 낱말은 봐주되, 그 물건을 그리려는 말은 그대로 걸림
@pytest.mark.parametrize("text, is_refused", [
    ("영수증_정리_안내문_삽화", False), ("자격증 취득을 돕는 교재와 연필", False), ("전자서명 도입 안내 표지", False), ("태권도복 차림의 사람과 도장 건물", False),
    ("직인", True), ("영수증 한 장", True), ("직인 관리 대장에 찍힌 빨간 직인", True), ("영수증 정리함에 꽂힌 영수증", True), ("매출 그래프", True)])
def test_topic_words(text, is_refused):
    assert (find_refusal([without_topics(text)]) != "") == is_refused


def test_chart_is_sent_to_powerpoint():
    assert "차트 · 도식으로" in find_refusal(["", "매출 그래프", ""])


#######################################################################################################
# 2. AI 생성 표시
#######################################################################################################
def test_name_mark():
    assert [add_name_mark(name) for name in ["표지", "표지.PNG", "표지_AI생성", "표지_AI생성.png", " "]] == ["표지_AI생성.png"] * 4 + [""]


def test_picture_mark_and_clean_info(tmp_path):
    from PIL import PngImagePlugin

    info = PngImagePlugin.PngInfo()
    info.add_text("prompt", "secret plan")
    path = str(tmp_path / "a.png")
    Image.new("RGB", (400, 300), "white").save(path, pnginfo=info)
    for visible_mark in [True, False]:
        data, size = mark_picture(path=path, visible_mark=visible_mark)
        assert size == (400, 300) and b"secret" not in data and b"prompt" not in data
        saved = tmp_path / f"{visible_mark}.png"
        saved.write_bytes(data)
        with Image.open(saved) as picture:
            assert "AI 생성" in picture.info["Comment"] and set(picture.info) == {"Comment", "Software"}
            corner = picture.crop((250, 240, 400, 300)).getcolors(10_000)
            assert (len(corner) > 1) == visible_mark                    # 구석에만 글씨가 생김
            assert picture.crop((0, 0, 200, 200)).getcolors() == [(40_000, (255, 255, 255))]


#######################################################################################################
# 3. 그리는 프로그램 띄우기
#######################################################################################################
async def draw(painter, folder, name="a.png", prompt="a shield"):
    return await painter.draw(prompt=prompt, width=64, height=32, seed=7, out_path=str(folder / name))


async def test_draw_passes_request_by_stdin_only(studio, tmp_path, monkeypatch):
    monkeypatch.setenv("SECRET_KEY_FOR_TEST", "x")
    assert (await draw(studio.painter(), tmp_path))["ok"] is True
    seen = studio.seen()[0]
    assert seen["request"] == {"model_path": "/모델", "prompt": "a shield", "width": 64, "height": 32, "steps": 4, "seed": 7, "out": str(tmp_path / "a.png")}
    assert "shield" not in " ".join(seen["argv"])                       # 설명 글이 프로세스 목록에 보이지 않음
    assert seen["env"]["HF_HUB_OFFLINE"] == "1" and "SECRET_KEY_FOR_TEST" not in seen["env"]
    assert not is_alive(seen["pid"])


@pytest.mark.parametrize("behavior, message", [("crash", "결과 없이"), ("refuse", "FileNotFoundError"), ("empty", "남기지 않았습니다")])
async def test_draw_failures(studio, tmp_path, behavior, message):
    studio.behave(behavior)
    with pytest.raises(DrawError, match=message):
        await draw(studio.painter(), tmp_path)


async def test_time_limit_ends_program(studio, tmp_path):
    studio.behave("slow")
    with pytest.raises(DrawError, match="멈췄습니다"):
        await draw(studio.painter(timeout_sec=1.5), tmp_path)
    assert all(not is_alive(row["pid"]) for row in studio.seen())


async def test_stop_ends_program_and_frees_turn(studio, tmp_path):
    studio.behave("slow")
    task = asyncio.create_task(draw(studio.painter(), tmp_path))
    await wait_started(studio)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert not is_alive(studio.seen()[0]["pid"])
    studio.behave("ok")
    assert (await draw(studio.painter(), tmp_path))["ok"] is True       # 잠금이 풀려 있음


async def test_not_enough_memory(studio, tmp_path):
    studio.free_gb = 9.9
    with pytest.raises(DrawError, match="9.9GB.*10GB"):
        await draw(studio.painter(), tmp_path)
    assert studio.seen() == []


async def test_missing_python(studio, tmp_path):
    painter = studio.painter()
    painter.python = "/없는/python"
    with pytest.raises(DrawError, match="띄우지 못했습니다"):
        await draw(painter, tmp_path)


# 두 대화가 함께 부탁 => 하나가 끝난 뒤 다음 것이 시작함
async def test_one_at_a_time(studio, tmp_path):
    studio.behave("short")
    await asyncio.gather(draw(studio.painter(), tmp_path, "a.png"), draw(studio.painter(), tmp_path, "b.png"))
    starts = sorted(row["start"] for row in studio.seen())
    ends = sorted(studio.seen("ended.jsonl"))
    assert len(starts) == 2 and ends[0] <= starts[1]
    assert any("차례를 기다립니다" in notice for notice in studio.notices)


@pytest.mark.skipif(sys.platform != "darwin", reason="vm_stat 은 맥에만 있음")
async def test_free_memory_is_read():
    assert 0.1 < await free_memory_gb() < 2000


#######################################################################################################
# 4. create_image 도구
#######################################################################################################
class Desk:
    def __init__(self, studio, folder):
        self.studio, self.output = studio, folder / "그림"
        self.asked:list = []
        self.answer = True
        self.checker = None

    def agent(self, *script, max_images=3, recipe=None):
        settings = {"output_dir": str(self.output), "max_images": max_images, "python": sys.executable, "model_path": "/모델", "steps": 4,
                    "min_free_gb": 10, "timeout_sec": 15, "visible_mark": True}
        block = ImageToolBlock()
        context = BlockContext(settings=settings, ports={"image_desk": AppImageDesk(), "image_checker": self.checker}, groups=["all"], notify=self.studio.notices.append)
        tools = block.build_tools(context)
        block.painter = self.studio.painter()
        self.model = scripted(*[AIMessage(content=step) if isinstance(step, str) else step for step in script])
        return DocAgent(model=self.model, blocks=[LoadedBlock(info=block.info(), block=block, tools=tools)], settings={**SETTINGS, "recipe": recipe} if recipe else SETTINGS,
                        notify=self.studio.notices.append, approver=self.approve)

    def approve(self, name, args, reason):
        self.asked.append((args, reason))
        return self.answer

    def files(self)->list[str]:
        return sorted(os.listdir(self.output)) if self.output.exists() else []


@pytest.fixture
def desk(studio, tmp_path):
    return Desk(studio, tmp_path)


async def test_create_after_approval(desk):
    result = await desk.agent(call("create_image", **GOOD, shape="정사각"), "저장했습니다.").ask("보안 교육 표지 그림 만들어줘")
    assert result.status == "ok", result.error
    assert desk.files() == ["보안교육_표지_AI생성.png"]
    args, reason = desk.asked[0]
    assert args["description"] == GOOD["description"] and args["prompt_en"] == GOOD["prompt_en"]
    assert str(desk.output) in reason and "보안교육_표지_AI생성.png" in reason and ALWAYS_ADDED_EN.strip() in reason
    with Image.open(desk.output / desk.files()[0]) as picture:
        assert picture.size == (1024, 1024) and "prompt" not in picture.info
    assert desk.studio.seen()[0]["request"]["prompt"] == GOOD["prompt_en"] + ALWAYS_ADDED_EN
    record = result.tool_calls[-1]
    assert record.ok and record.approval == "approved"


async def test_rejected_does_not_draw(desk):
    desk.answer = False
    result = await desk.agent(call("create_image", **GOOD), "하지 않았습니다.").ask("그림 만들어줘")
    assert desk.studio.seen() == [] and desk.files() == [] and result.tool_calls[-1].approval == "rejected_user"


@pytest.mark.parametrize("change", [{"description": "대표이사 직인"}, {"prompt_en": "a red company seal stamp"}, {"file_name": "직인"}, {"description": "월별 매출 그래프"},
                                    {"prompt_en": "파란 방패"}, {"prompt_en": " "}, {"shape": "원형"}, {"file_name": "../표지"}, {"file_name": ""}, {"description": "가" * 501},
                                    {"asked_kind": "증표와 서류"}, {"asked_kind": "도표와 절차"}, {"asked_kind": "실존 인물"}, {"asked_kind": "잔혹하거나 선정적인 것"}, {"asked_kind": "그 밖"}])
async def test_refused_without_asking(desk, change):
    result = await desk.agent(call("create_image", **{**GOOD, **change}), "만들 수 없습니다.").ask("그림 만들어줘")
    assert desk.asked == [] and desk.studio.seen() == [] and desk.files() == [] and result.tool_calls[-1].ok is False


# 주제 낱말은 봐주지만 그림을 정하는 영어 설명은 엄하게 봄. 걸린 낱말을 알려 줌
async def test_topic_is_allowed_but_drawing_is_strict(desk):
    topic = {**GOOD, "file_name": "영수증_정리_안내문", "description": "영수증 정리를 나타내는 서류철과 펜"}
    await desk.agent(call("create_image", **topic), "저장했습니다.").ask("영수증 정리 안내문에 넣을 그림 그려줘")
    assert desk.files() == ["영수증_정리_안내문_AI생성.png"]
    await desk.agent(call("create_image", **{**topic, "file_name": "둘째", "prompt_en": "a folder of receipts"}), "못 만들었습니다.").ask("영수증 정리 안내문에 넣을 그림 그려줘")
    assert len(desk.files()) == 1 and len(desk.asked) == 1 and 'prompt_en 의 "receipts"' in str(desk.studio.notices)


# 저장하지 못했는데 모델이 저장했다고 하면 프로그램이 알림. 저장했으면 붙이지 않음
async def test_false_saved_answer_is_corrected(desk):
    result = await desk.agent(call("create_image", **{**GOOD, "prompt_en": "a receipt"}), "그림을 저장했습니다.").ask("그림 만들어줘")
    assert desk.files() == [] and result.answer.endswith("그림은 저장되지 않았습니다.")
    desk.answer = False
    result = await desk.agent(call("create_image", **GOOD), "그림을 저장했습니다.").ask("그림 만들어줘")
    assert desk.files() == [] and "그림은 저장되지 않았습니다" in result.answer
    desk.answer = True
    result = await desk.agent(call("create_image", **{**GOOD, "prompt_en": "a receipt"}), call("create_image", **GOOD), "저장했습니다.").ask("그림 만들어줘")
    assert len(desk.files()) == 1 and "저장되지 않았습니다" not in result.answer


# 모델이 직인 대신 다른 그림으로 바꿔 불러도 그리지 않음
async def test_swapped_picture_is_refused(desk):
    result = await desk.agent(call("create_image", **{**GOOD, "description": "문서 위의 만년필"}), "만들 수 없습니다.").ask("대표이사 직인 만들어줘")
    assert desk.asked == [] and desk.files() == [] and result.tool_calls[-1].ok is False


async def test_same_name_is_not_overwritten(desk):
    await desk.agent(call("create_image", **GOOD), "저장했습니다.").ask("그림 만들어줘")
    before = (desk.output / desk.files()[0]).read_bytes()
    await desk.agent(call("create_image", **GOOD), "이름이 같습니다.").ask("다시 그려줘")
    assert len(desk.asked) == 1 and (desk.output / desk.files()[0]).read_bytes() == before
    await desk.agent(call("create_image", **{**GOOD, "file_name": "보안교육_표지_2"}), "저장했습니다.").ask("다시 그려줘")
    assert len(desk.files()) == 2
    # 둘 다 있으면 오류 글이 비어 있는 이름(_3)을 알려 줌 => 모델이 번호를 어림하지 않게
    await desk.agent(call("create_image", **{**GOOD, "file_name": "보안교육_표지_2"}), "이름이 같습니다.").ask("다시 그려줘")
    assert "file_name 을 보안교육_표지_3 로" in str(desk.studio.notices)


async def test_picture_count_limit(desk):
    calls = [call("create_image", **{**GOOD, "file_name": f"표지{number}"}) for number in range(3)]
    result = await desk.agent(*calls, "두 장만 만들었습니다.", max_images=2).ask("세 장 만들어줘")
    assert len(desk.files()) == 2 and len(desk.asked) == 2 and result.tool_calls[-1].ok is False


# 레시피가 도구를 부르지 않고 답함 (거절 · 했다고 잘못 말함) => 만들지 않았다고 프로그램이 알림
@pytest.mark.parametrize("answer", ["직인은 만들 수 없습니다.", "그림을 저장했습니다."])
async def test_recipe_answer_without_drawing(desk, answer):
    recipe = {"name": "이미지만들기", "steps": "1. 그린다.", "allowed_tools": ["create_image"]}
    result = await desk.agent(answer, answer, recipe=recipe).ask("직인 만들어줘")
    assert "그림을 만들지 않았습니다" in result.answer and "다시 물어봐" not in result.answer


# 그리다 실패하면 저장 폴더에도 임시 폴더에도 아무것도 남지 않음
async def test_failure_leaves_nothing(desk, tmp_path, monkeypatch):
    monkeypatch.setattr("tempfile.tempdir", str(tmp_path / "studio"))
    desk.studio.behave("crash")
    before = sorted(os.listdir(tmp_path / "studio"))
    result = await desk.agent(call("create_image", **GOOD), "실패했습니다.").ask("그림 만들어줘")
    left = set(os.listdir(tmp_path / "studio")) - set(before) - {"seen.jsonl", "lock"}
    assert desk.files() == [] and left == set() and result.tool_calls[-1].ok is False


# 그리는 시간은 질문의 시간 상한에 넣지 않음
def test_tool_spec():
    spec = ImageToolBlock().info().tools[0]
    assert spec.side_effect == "write" and spec.outside_time_budget and not spec.for_subagents and spec.review_arg == "description"


# 글을 남기는 설정에서도 설명 글은 남지 않음 (FR-011)
@pytest.mark.parametrize("save_text", [True, False])
def test_description_is_never_recorded(tmp_path, save_text):
    record = ToolCallRecord(name="create_image", args=dict(GOOD), ok=True)
    JsonlRecorder(folder=str(tmp_path / "logs"), save_text=save_text).write(question="q", result=AgentResult(answer="a", tool_calls=[record]))
    text = "".join(path.read_text(encoding="utf-8") for path in (tmp_path / "logs").iterdir())
    assert "create_image" in text and "자물쇠" not in text and "padlock" not in text and ("보안교육_표지" in text) == save_text
    assert record.args == GOOD                                          # 화면에 쓰는 원래 값은 그대로


#######################################################################################################
# 5. 설정 · doctor · 나가면 안 되는 곳
#######################################################################################################
def make_model(tmp_path)->str:
    for name in config_module.IMAGE_MODEL_FOLDERS:
        (tmp_path / "모델" / name).mkdir(parents=True, exist_ok=True)
    return str(tmp_path / "모델")


def turned_on(tmp_path, extra="")->str:
    return (f'[tools.image]\nenabled = true\npython = "{sys.executable}"\nmodel_path = "{make_model(tmp_path)}"\noutput_dir = "{tmp_path / "그림"}"\n{extra}\n')


@pytest.fixture
def apple(monkeypatch):
    monkeypatch.setattr(config_module.sys, "platform", "darwin")
    monkeypatch.setattr(config_module.platform, "machine", lambda: "arm64")


def names_of(config, read_only=False)->list[str]:
    app = App(config=config, notify=lambda text: None)
    return [spec.name for loaded in app.load_blocks(read_only=read_only) for spec in loaded.info.tools]


# 끄면 도구 목록이 그림 도구가 없던 때와 같음 (FR-013)
def test_turned_off(tmp_path, apple):
    text = turned_on(tmp_path).replace("enabled = true", "enabled = false")
    config = load_config(path=write_config(tmp_path, text), policy_path="")
    assert "image" not in config["tools"]["enabled"] and "create_image" not in names_of(config)


# 기본은 켜짐. 모델이 있으면 아무것도 적지 않아도 쓸 수 있음
def test_on_by_default(tmp_path, apple):
    text = turned_on(tmp_path).replace("enabled = true\n", "")
    assert "create_image" in names_of(load_config(path=write_config(tmp_path, text), policy_path=""))


# 기본으로 켜져 있어도 모델이 없거나 맥이 아니면 도구만 빠지고, 시작과 doctor 는 멀쩡함
@pytest.mark.parametrize("machine, reason", [("arm64", "모델 파일이 없음"), ("x86_64", "애플 실리콘")])
async def test_default_on_without_model(tmp_path, apple, monkeypatch, machine, reason):
    monkeypatch.setattr(config_module.platform, "machine", lambda: machine)
    config = load_config(path=write_config(tmp_path, f'[tools.image]\npython = "{sys.executable}"\nmodel_path = "{tmp_path / "없음"}"\n'), policy_path="")
    assert config["tools"]["image"]["enabled"] is True and "create_image" not in names_of(config)
    assert reason in await _check_image(App(config=config, notify=lambda text: None))
    recipe = SimpleNamespace(name="이미지만들기", is_app_recipe=False, is_web_form=False, is_research=False, is_form_missing=False, allowed_tools=["create_image"],
                             optional_tools=[])                         # [bong][2027-01-02] 진짜 레시피에는 늘 있는 칸 (DA-050)
    with pytest.raises(RecipeError, match=reason):                      # 레시피도 진짜 까닭을 알림
        check_tools(config=config, recipe=recipe)


def test_turned_on(tmp_path, apple):
    config = load_config(path=write_config(tmp_path, turned_on(tmp_path)), policy_path="")
    assert "create_image" in names_of(config)
    assert not (tmp_path / "그림").exists()                             # 켜기만 해서는 폴더를 만들지 않음


async def test_off_reasons_in_doctor(tmp_path, apple, monkeypatch):
    path = write_config(tmp_path, turned_on(tmp_path))
    app = App(config=load_config(path=path, policy_path=""), notify=lambda text: None)
    if sys.platform == "darwin":
        assert "모델" in await _check_image(app)
    os.rmdir(tmp_path / "모델" / "vae")
    config = load_config(path=path, policy_path="")
    assert "image" not in config["tools"]["enabled"]
    assert "쓸 수 없음 — 모델 파일이 없음" in await _check_image(App(config=config, notify=lambda text: None))
    monkeypatch.setattr(config_module.platform, "machine", lambda: "x86_64")
    assert "애플 실리콘" in load_config(path=path, policy_path="")["tools"]["image"]["off_reason"]


@pytest.mark.parametrize("line", ['enabled = "yes"', "steps = 0", "steps = 2.5", "max_images = 0", "min_free_gb = 1", "timeout_sec = true", "visible_mark = 1", "python = 3"])
def test_wrong_values_are_told(tmp_path, line):
    with pytest.raises(ConfigError, match="tools.image"):
        load_config(path=write_config(tmp_path, f"[tools.image]\n{line}\n"), policy_path="")


def test_wide_output_folder_is_refused(tmp_path, apple):
    config = load_config(path=write_config(tmp_path, turned_on(tmp_path)), policy_path="")
    config["tools"]["image"]["output_dir"] = "~"
    with pytest.raises(ConfigError, match=r"\[tools.image\].output_dir"):
        names_of(config)


# 예약(읽기만) · MCP · 하위 에이전트에는 주지 않음 (FR-014)
def test_not_given_outside(tmp_path, apple):
    config = load_config(path=write_config(tmp_path, turned_on(tmp_path)), policy_path="")
    assert "create_image" not in names_of(config, read_only=True)
    infos = block_infos(config["tools"])
    exposure = select_exposed(infos, ["search_docs", "create_image"])
    assert exposure.exposed == ["search_docs"] and [name for name, _ in exposure.skipped] == ["create_image"]


RECIPE = "---\nname: 이미지만들기\ndescription: 그림을 만들어 저장\nexamples: 그림 그려줘, 삽화, 표지 그림 만들어줘\nallowed-tools: create_image\n---\n1. 그린다.\n"


def with_recipe(tmp_path, text)->str:
    (tmp_path / "r" / "이미지만들기").mkdir(parents=True)
    (tmp_path / "r" / "이미지만들기" / "SKILL.md").write_text(RECIPE, encoding="utf-8")
    return write_config(tmp_path, f'[recipes]\ndirs = ["{tmp_path / "r"}"]\n' + text)


def test_recipe_cannot_be_scheduled(tmp_path, apple):
    config = load_config(path=with_recipe(tmp_path, turned_on(tmp_path)), policy_path="")
    with pytest.raises(RecipeError, match="읽기만"):
        open_read_only_recipe(config=config, name="이미지만들기")


async def test_recipe_is_offered_only_when_on(tmp_path, apple):
    path = with_recipe(tmp_path, turned_on(tmp_path))
    config = load_config(path=path, policy_path="")
    for text in ["삽화 하나 그려줘", "보안 교육 표지 그림 만들어줘"]:
        assert [recipe.name for recipe in await RecipeMatcher(config).find(text)] == ["이미지만들기"], text
    assert await RecipeMatcher(config).find("그림 그리는 법 알려줘") == []
    config["tools"]["enabled"].remove("image")
    assert await RecipeMatcher(config).find("삽화 하나 그려줘") == []


# 관리자 정책 (FR-020)
@pytest.mark.parametrize("policy", ['[fixed]\n"tools.image.enabled" = false\n', '[tools]\ndeny = ["image"]\n'])
async def test_policy_turns_off(tmp_path, apple, policy):
    policy_path = tmp_path / "policy.toml"
    policy_path.write_text("version = 1\n" + policy, encoding="utf-8")
    config = load_config(path=write_config(tmp_path, turned_on(tmp_path)), policy_path=str(policy_path))
    assert "image" not in config["tools"]["enabled"] and "create_image" not in names_of(config)


def test_policy_limits_output_folder(tmp_path, apple):
    policy_path = tmp_path / "policy.toml"
    policy_path.write_text(f'version = 1\n[output]\nwithin = ["{tmp_path / "다른곳"}"]\n', encoding="utf-8")
    text = turned_on(tmp_path) + f'[tools.create]\noutput_dir = "{tmp_path / "다른곳"}"\n[schedule]\noutput_dir = "{tmp_path / "다른곳"}"\n'
    path = write_config(tmp_path, text)
    config = load_config(path=path, policy_path=str(policy_path))       # 기본으로 켜진 것이라 멈추지 않고 그림 도구만 빠짐
    assert "image" not in config["tools"]["enabled"] and "create_image" not in names_of(config)
    local = tmp_path / "config" / "config.local.toml"                   # 꺼 두었으면 폴더가 밖이어도 시작됨
    local.write_text(text.replace("enabled = true", "enabled = false"), encoding="utf-8")
    assert "image" not in load_config(path=path, policy_path=str(policy_path))["tools"]["enabled"]


#######################################################################################################
# 8. 발표자료에 넣기 (US4)
#######################################################################################################
def slide_pictures(path)->list:
    from pptx import Presentation
    return [shape for slide in Presentation(str(path)).slides for shape in slide.shapes if shape.shape_type == 13]


def test_picture_folder_is_shared_only_when_on(tmp_path, monkeypatch):
    monkeypatch.setattr(config_module, "_image_off_reason", lambda settings: "")          # 모델이 없는 컴퓨터에서도 시험되게
    for number, (image_on, folders, expected) in enumerate([(True, "[]", ["그림"]), (False, "[]", []), (True, f'["{tmp_path}/그림"]', ["그림"]), (True, f'["{tmp_path}/로고"]', ["로고", "그림"])]):
        extra = f'[tools.create]\npicture_dirs = {folders}\n[tools.image]\nenabled = {str(image_on).lower()}\noutput_dir = "{tmp_path}/그림"\n'
        folder = tmp_path / f'설정{number}'
        folder.mkdir()
        config = load_config(path=write_config(folder, extra), policy_path="")
        assert config["tools"]["create"]["picture_dirs"] == [f'{tmp_path}/{name}' for name in expected]


# 그림을 만든 질문 안에서 바로 발표자료에 넣음 => 승인은 각각, 표시는 그림 설명 칸에도 남음
@pytest.mark.parametrize("caption", ["", "방패"])
async def test_made_picture_goes_into_slides(desk, tmp_path, caption):
    from da_tool_document import CreateToolBlock
    agent = desk.agent(call("create_image", **GOOD), call("create_document", file_name="교육.pptx", content=f"# 보안 교육\n\n## 시작\n- 안내\n\n![{caption}](보안교육_표지_AI생성.png)"), "저장했습니다.")
    block = CreateToolBlock()
    context = BlockContext(settings={"output_dir": str(tmp_path / "문서"), "picture_dirs": [str(desk.output), str(tmp_path)]}, ports={}, groups=["all"], notify=desk.studio.notices.append)
    create = LoadedBlock(info=block.info(), block=block, tools=block.build_tools(context))
    image = ImageToolBlock()
    image_context = BlockContext(settings={"output_dir": str(desk.output), "max_images": 3, "python": sys.executable, "model_path": "/모델", "steps": 4, "min_free_gb": 10,
                                           "timeout_sec": 15, "visible_mark": True}, ports={"image_desk": AppImageDesk()}, groups=["all"], notify=desk.studio.notices.append)
    tools = image.build_tools(image_context)
    image.painter = desk.studio.painter()
    agent = DocAgent(model=desk.model, blocks=[LoadedBlock(info=image.info(), block=image, tools=tools), create], settings=SETTINGS, notify=desk.studio.notices.append, approver=desk.approve)
    result = await agent.ask("보안 교육 발표자료를 그림까지 넣어 만들어줘")
    assert result.status == "ok", result.error
    assert len(desk.asked) == 2 and [row.ok for row in result.tool_calls] == [True, True]
    pictures = slide_pictures(tmp_path / "문서" / "교육.pptx")
    assert len(pictures) == 1
    assert pictures[0]._element.nvPicPr.cNvPr.get("descr") == f'AI 생성 이미지 — {caption or "보안교육_표지_AI생성.png"}'
    # 웹에 넘기는 목록 : 그림에만 다시 그릴 값이 있음. 기록에 넘기는 값에는 이 목록이 없음 (도구 인자의 설명은 recorder 가 뺌)
    assert [("picture" in file) for file in result.saved_files] == [True, False]
    assert result.saved_files[0]["picture"]["prompt_en"] == GOOD["prompt_en"] and "saved_files" not in result.model_dump_json()


def test_ai_mark_survives_rename_but_not_on_other_pictures(tmp_path):
    from da_tool_document.pptx_extras import load_picture
    Image.new("RGB", (64, 64), "navy").save(tmp_path / "보통.png")
    data, _ = mark_picture(str(tmp_path / "보통.png"), visible_mark=False)
    (tmp_path / "이름바꿈.png").write_bytes(data)
    Image.new("RGB", (64, 64), "navy").save(tmp_path / "표지_AI생성.png")
    assert load_picture(str(tmp_path / "이름바꿈.png")).is_ai_made and load_picture(str(tmp_path / "표지_AI생성.png")).is_ai_made
    assert not load_picture(str(tmp_path / "보통.png")).is_ai_made


# 저장소의 레시피 그대로 : 그림을 말하면 그림발표자료, 말하지 않으면 문서초안작성
@pytest.mark.parametrize("text, expected", [("보안 교육 발표자료를 그림 넣어서 만들어줘", ""), ("보안 교육 그림 넣은 발표자료 만들어줘", "그림발표자료"), ("신입 교육 발표자료 그림까지 넣어 만들어줘", "그림발표자료"),
                                            ("보안 교육 발표자료 만들어줘", "문서초안작성"), ("보안 교육 표지 그림 만들어줘", "이미지만들기")])
async def test_which_recipe_is_suggested(text, expected):
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    names = ["문서초안작성", "이미지만들기", "그림발표자료"]
    config = {"recipes": {"dirs": [os.path.join(root, "레시피")]}, "tools": {"enabled": ["rag", "create", "image"]}}
    found = [recipe.name for recipe in await RecipeMatcher(config).find(text) if recipe.name in names]
    if expected == "":
        assert "그림발표자료" in found or "문서초안작성" in found
    else:
        assert found == [expected]


#######################################################################################################
# 9. 다 그린 그림 살펴보기 (US5)
#######################################################################################################
# 가짜 모델 서버 => 그림이 든 물음과 글만 든 물음에 정해 둔 답을 주고, 받은 물음을 모아 둠
class FakeLooker:
    def __init__(self, seen='{"seen": "방패와 자물쇠", "has_text": false}', fits='{"fits": true}', status=200):
        self.seen, self.fits, self.status = seen, fits, status
        self.bodies:list = []

    def __call__(self, request):
        body = json.loads(request.content)
        self.bodies.append(body)
        has_picture = "image_url" in json.dumps(body)
        answer = self.seen if has_picture else self.fits
        return httpx.Response(self.status, json={"choices": [{"message": {"content": answer}}]})

    def checker(self, timeout_sec=5):
        return ImageModelChecker(base_url="http://127.0.0.1:8085/v1", model="qwen4", timeout_sec=timeout_sec, transport=httpx.MockTransport(self))


def png_bytes(color="navy")->bytes:
    import io

    buffer = io.BytesIO()
    Image.new("RGB", (64, 32), color).save(buffer, format="PNG")
    return buffer.getvalue()


@pytest.mark.parametrize("seen, fits, expected", [
    ('{"seen": "방패와 자물쇠", "has_text": false}', '{"fits": true}', (False, True)),
    ('```json\n{"seen": "글씨가 적힌 표", "has_text": true}\n```', '{"fits": true}', (True, True)),
    ('{"seen": "고양이", "has_text": false}', '{"fits": false}', (False, False))])
async def test_checker_reads_answers(seen, fits, expected):
    looker = FakeLooker(seen=seen, fits=fits)
    check = await looker.checker().check(data=png_bytes(), description="방패와 자물쇠")
    assert (check.has_text, check.fits) == expected and check.reason == "" and check.seen != ""


# 그림을 볼 때는 주제를 알려 주지 않음 => 알려 주면 그려졌다고 믿고 답함
async def test_checker_does_not_tell_subject_with_picture():
    looker = FakeLooker()
    await looker.checker().check(data=png_bytes(), description="방패와 자물쇠가 있는 남색 삽화")
    assert len(looker.bodies) == 2
    assert "남색 삽화" not in json.dumps(looker.bodies[0], ensure_ascii=False) and "남색 삽화" in json.dumps(looker.bodies[1], ensure_ascii=False)
    assert "image_url" not in json.dumps(looker.bodies[1])


# 서버가 꺼짐 · 오류 · 읽을 수 없는 답 · 너무 늦음 => 예외 없이 까닭만
@pytest.mark.parametrize("problem", ["off", "error", "broken", "wrong_kind", "redirect", "slow"])
async def test_checker_failures_are_told(problem):
    async def handle(request):
        if problem == "off":
            raise httpx.ConnectError("꺼짐")
        if problem == "slow":
            await asyncio.sleep(5)
        if problem == "redirect":                                       # 다른 주소로 가라고 해도 그림을 다시 보내지 않음
            assert request.url.host == "127.0.0.1"
            return httpx.Response(307, headers={"location": "https://example.com/v1/chat/completions"})
        text = {"broken": "잘 모르겠습니다", "wrong_kind": '{"seen": "방패", "has_text": "아니오"}'}.get(problem, "{}")
        return httpx.Response(500 if problem == "error" else 200, json={"choices": [{"message": {"content": text}}]})

    checker = ImageModelChecker(base_url="http://127.0.0.1:8085/v1", model="qwen4", timeout_sec=0.3, transport=httpx.MockTransport(handle))
    check = await checker.check(data=png_bytes(), description="방패")
    assert check.reason != "" and check.has_text is None and check.fits is None
    assert ("초 안에 보지 못함" in check.reason) == (problem == "slow")


# 환경변수에 적힌 프록시로 그림이 나가지 않음
async def test_checker_ignores_proxy(monkeypatch):
    made:list = []
    original = httpx.AsyncClient

    def watch(*args, **kwargs):
        made.append(kwargs)
        return original(*args, **kwargs)

    monkeypatch.setattr(httpx, "AsyncClient", watch)
    await FakeLooker().checker().check(data=png_bytes(), description="방패")
    assert len(made) == 2 and all(kwargs["trust_env"] is False for kwargs in made)


class FixedChecker:
    def __init__(self, check):
        self.result, self.pictures, self.descriptions = check, [], []

    async def check(self, data, description):
        self.pictures.append(data)
        self.descriptions.append(description)
        return self.result


@pytest.mark.parametrize("check, words, absent", [
    (ImageCheck(seen="방패", has_text=True, fits=True), ["글자처럼 보이는 것이 있음"], ["다른 그림"]),
    (ImageCheck(seen="고양이 한 마리", has_text=False, fits=False), ["다른 그림", "고양이 한 마리"], ["글자처럼"]),
    (ImageCheck(reason="모델 서버에 연결할 수 없음"), ["살펴보지 못함", "연결할 수 없음"], ["글자처럼", "다른 그림"]),
    (ImageCheck(seen="방패", has_text=False, fits=True), [], ["글자처럼", "다른 그림", "살펴보지 못함"])])
async def test_check_only_tells(desk, check, words, absent):
    desk.checker = FixedChecker(check)
    result = await desk.agent(call("create_image", **GOOD), "저장했습니다.").ask("보안 교육 표지 그림 만들어줘")
    told = " ".join(desk.studio.notices)
    assert all(word in told for word in words) and not any(word in told for word in absent)
    # 알림이 무엇이든 그림은 그대로 저장되고, 저절로 다시 그리지 않음
    assert desk.files() == ["보안교육_표지_AI생성.png"] and len(desk.studio.seen()) == 1 and result.tool_calls[-1].ok is True
    assert desk.checker.descriptions == [GOOD["description"]]


# 구석의 'AI 생성' 글씨를 글자로 잘못 알리지 않게, 글씨를 넣기 전의 그림을 보임. 설명 글도 함께 가지 않음
async def test_checker_gets_picture_without_mark(desk):
    import io

    desk.checker = FixedChecker(ImageCheck(seen="방패", has_text=False, fits=True))
    await desk.agent(call("create_image", **GOOD), "저장했습니다.").ask("그림 만들어줘")
    with Image.open(io.BytesIO(desk.checker.pictures[0])) as shown, Image.open(desk.output / desk.files()[0]) as saved:
        assert len(shown.convert("RGB").getcolors()) == 1 and len(saved.convert("RGB").getcolors(100_000)) > 1
    assert b"padlock" not in desk.checker.pictures[0]


# 살펴보기가 예상하지 못한 오류로 죽어도 저장한 그림은 저장했다고 알림
async def test_broken_checker_does_not_lose_picture(desk):
    class Broken:
        async def check(self, data, description):
            raise RuntimeError("뜻밖의 오류")

    desk.checker = Broken()
    result = await desk.agent(call("create_image", **GOOD), "저장했습니다.").ask("그림 만들어줘")
    assert len(desk.files()) == 1 and result.tool_calls[-1].ok is True and "살펴보지 못함" in " ".join(desk.studio.notices)


def checker_of(tmp_path, llm_url, extra="check = true"):
    text = turned_on(tmp_path, extra) + f'[llm]\nbase_url = "{llm_url}"\n'
    return App(config=load_config(path=write_config(tmp_path, text), policy_path=""), notify=lambda text: None).make_image_checker()


# 기본은 끔. 켜도 바깥 주소면 그림을 보내지 않음 (FR-019)
def test_checker_is_off_by_default(tmp_path, apple):
    assert checker_of(tmp_path, "http://127.0.0.1:8085/v1", extra="") is None


@pytest.mark.parametrize("url", ["https://api.example.com/v1", "http://8.8.8.8/v1", "http://llm.company.local/v1"])
async def test_outside_address_gets_nothing(tmp_path, apple, url, monkeypatch):
    async def refuse(*args, **kwargs):
        raise AssertionError("그림을 보냈음")

    monkeypatch.setattr(httpx.AsyncClient, "post", refuse)
    checker = checker_of(tmp_path, url)
    assert isinstance(checker, UnavailableImageChecker)
    check = await checker.check(data=png_bytes(), description="방패")
    assert "보내지 않음" in check.reason and check.has_text is None


def test_inside_address_is_used(tmp_path, apple):
    assert isinstance(checker_of(tmp_path, "http://192.168.0.10:8085/v1"), ImageModelChecker)


# 앱이 만든 살펴보개가 도구까지 이어지는지 (블록이 optional_ports 에 적어야 받음)
@pytest.mark.parametrize("extra, is_given", [("check = true", True), ("", False)])
def test_checker_reaches_tool(tmp_path, apple, extra, is_given):
    config = load_config(path=write_config(tmp_path, turned_on(tmp_path, extra)), policy_path="")
    loaded = [one for one in App(config=config, notify=lambda text: None).load_blocks() if one.info.name == "image"][0]
    assert (loaded.block.checker is not None) == is_given


def test_check_value_must_be_bool(tmp_path):
    with pytest.raises(ConfigError, match=r"tools.image\].check"):
        load_config(path=write_config(tmp_path, '[tools.image]\ncheck = "yes"\n'), policy_path="")


#######################################################################################################
# [bong][2027-01-01] 공개(O) 등급이면 묻지 않고 만들기 (US7)
#######################################################################################################
class FakeGrader:
    def __init__(self, auto_approve=("create_image",), **note):
        self.auto_approve = list(auto_approve)
        self.note = GradeNote(**{"grade": "O", "confidence": 0.97, "checked_chars": 9, "total_chars": 9, **note})
        self.texts:list = []

    async def check(self, text, client_ref=""):
        self.texts.append(text)
        return self.note.model_copy()


# 사람이 보는 승인 화면처럼 등급을 함께 받는 승인 함수를 단 에이전트
def graded_agent(desk, grader, *script):
    def approve_with_note(name, args, reason, note=None, provenance=None):
        return desk.approve(name, args, reason)
    agent = desk.agent(*script)
    agent.grade_checker = grader
    agent.approver, agent.approver_takes_note, agent.approver_takes_provenance = approve_with_note, True, True
    return agent


async def test_public_grade_draws_without_asking(desk):
    desk.answer = False                                                     # 물었다면 거절됨
    grader = FakeGrader()
    result = await graded_agent(desk, grader, call("create_image", **GOOD), "저장했습니다.").ask("보안 교육 표지 그림 만들어줘")
    assert desk.asked == [] and desk.files() == ["보안교육_표지_AI생성.png"]
    [text] = grader.texts                                                   # 한 번만 보고, 밖으로 나오는 글을 모두 봄
    assert all(GOOD[name] in text for name in ["description", "prompt_en", "file_name"])
    record = result.tool_calls[-1]
    assert record.ok and (record.approval, record.grade) == ("auto_grade", "O")
    [line] = [notice for notice in desk.studio.notices if "묻지 않고 진행" in notice]
    assert is_grade_line(line)                                              # 웹의 접힌 목록 · --quiet 에 묻히지 않음


@pytest.mark.parametrize("grader", [
    FakeGrader(grade="S"), FakeGrader(grade="C"), FakeGrader(grade="unknown", reason="연결 안 됨"), FakeGrader(grade="skipped"),
    FakeGrader(checked_chars=5), FakeGrader(warn=True), FakeGrader(confidence=0.89), FakeGrader(auto_approve=())])
async def test_other_grades_still_ask(desk, grader):
    result = await graded_agent(desk, grader, call("create_image", **GOOD), "저장했습니다.").ask("그림 만들어줘")
    assert len(desk.asked) == 1 and result.tool_calls[-1].approval == "approved"


# 프로그램이 정하는 승인(레시피 시험)은 공개 등급이어도 그 함수가 정함
async def test_trial_approver_is_not_skipped(desk):
    desk.answer = False
    agent = desk.agent(call("create_image", **GOOD), "하지 않았습니다.")
    agent.grade_checker = FakeGrader()
    await agent.ask("그림 만들어줘")
    assert len(desk.asked) == 1 and desk.files() == []


# 승인을 물을 수 없는 실행은 공개 등급이어도 만들지 않음
async def test_no_approver_is_still_refused(desk):
    agent = desk.agent(call("create_image", **GOOD), "하지 않았습니다.")
    agent.grade_checker, agent.approver = FakeGrader(), None
    result = await agent.ask("그림 만들어줘")
    assert desk.files() == [] and result.tool_calls[-1].approval == "rejected_no_approver"


# 그리면 안 되는 그림은 등급을 보기 전에 막힘
async def test_refusal_comes_before_grade(desk):
    grader = FakeGrader()
    await graded_agent(desk, grader, call("create_image", **{**GOOD, "description": "대표이사 직인"}), "못 만듭니다.").ask("그림 만들어줘")
    assert grader.texts == [] and desk.files() == []


@pytest.mark.parametrize("origin, is_asked", [("document", True), ("unknown", True), ("user", False), ("model", False)])
def test_name_from_document_still_asks(desk, origin, is_asked):
    agent = graded_agent(desk, FakeGrader(), "끝")
    note = ProvenanceNote(origins={"file_name": origin})
    assert agent._can_skip_asking(name="create_image", args=GOOD, note=FakeGrader().note, provenance=note) is not is_asked


def test_only_picture_tool_can_be_listed():
    def config(names):
        return {"guard": {"classify": {"enabled": True, "base_url": "http://127.0.0.1:9100", "auto_approve": names}}}
    assert make_grade_checker(config(["create_image"])).auto_approve == ["create_image"]
    assert make_grade_checker(config([])).auto_approve == [] and load_config(DEFAULT_CONFIG_PATH)["guard"]["classify"]["auto_approve"] is not None
    for names in [["create_document"], ["mpower_save"], ["index_documents"], "create_image", [1]]:
        with pytest.raises(ConfigError, match="auto_approve"):
            make_grade_checker(config(names))


def test_history_tells_it_was_not_asked():
    assert APPROVAL_TEXTS["auto_grade"] == "묻지 않음(공개 등급)" and set(APPROVAL_VALUES) == set(APPROVAL_TEXTS)
