#----------------------------------------------------------------------
# 글을 음성 파일로 만들기 시험 (DA-049) — 대본 다듬기 · 만드는 프로그램 띄우기 · create_audio · 살펴보기 · 설정 · 나가면 안 되는 곳
# - 진짜 모델은 쓰지 않는다. speak.py 대신 같은 약속(표준 입력 JSON → 조각 wav + 결과 한 줄)을 지키는 가짜 프로그램을 띄운다
# - 진짜 모델로 재는 것은 tests/eval/measure_audio.py
#----------------------------------------------------------------------
import asyncio
import json
import os
import shutil
import subprocess
import sys

import httpx
import pytest
from langchain_core.messages import AIMessage

from da_agent import DocAgent
from da_agent.attachment import make_attachment
from da_app import config as config_module
from da_app.app import App
from da_app.audio_desk import AppAudioDesk
from da_app.config import DEFAULT_CONFIG_PATH, load_config
from da_app.doctor import _check_audio
from da_app.mcp_server.exposure import select_exposed
from da_app.recipes import RecipeError
from da_app.recipes.match import RecipeMatcher
from da_app.recipes.store import check_tools, list_recipes
from da_app.registry import LoadedBlock, block_infos
from da_core import BlockContext, ConfigError, DocumentText, GradeNote, HeavyJobError, RunScope
from da_core.runscope import RUN_SCOPE
from da_tool_audio import AudioToolBlock, Hearer, Piece, SpeakError, Speaker, add_name_mark, clean_text, find_problem, make_script, next_free_name, to_spoken
from fakes import call, scripted
from test_media_tool import write_config

FFMPEG = shutil.which("ffmpeg") or "/opt/homebrew/bin/ffmpeg"
pytestmark = [pytest.mark.skipif(sys.platform == "win32", reason="음성 만들기는 맥에서만 켜짐"),
              pytest.mark.skipif(not os.access(FFMPEG, os.X_OK), reason="ffmpeg 가 없음")]

SETTINGS = {"max_model_calls": 10, "max_tool_calls": 8, "time_budget_sec": 20}
REPORT = "# 안전 점검 결과\n2027-01-15(금)에 27곳을 점검했습니다. [f_ab12]\n예산은 42,000,000원입니다.\n"
DONE = AIMessage(content="저장했습니다")

# 가짜 프로그램 => 옆의 behavior.txt 에 적힌 대로 움직이고, 받은 부탁을 남김
FAKE_PROGRAM = '''
import json, os, sys, time, wave
here = os.path.dirname(os.path.abspath(__file__))
request = json.loads(sys.stdin.read())
with open(os.path.join(here, "seen.jsonl"), "a") as f:
    f.write(json.dumps({"request": request, "pid": os.getpid(), "argv": sys.argv, "offline": os.environ.get("HF_HUB_OFFLINE"), "secret": os.environ.get("MY_SECRET")}) + "\\n")
behavior = open(os.path.join(here, "behavior.txt")).read()
if behavior == "slow":
    time.sleep(60)
if behavior == "crash":
    os._exit(9)
if behavior == "refuse":
    print(json.dumps({"ok": False, "reason": "FileNotFoundError: model"}))
    sys.exit(1)
for number, text in request["pieces"].items():
    if behavior != "empty":
        with wave.open(os.path.join(request["folder"], f"piece_{int(number):04d}.wav"), "wb") as f:
            f.setparams((1, 2, 24000, 0, "NONE", "not compressed"))
            f.writeframes((b"\\x00\\x10" * 12 + b"\\x00\\xf0" * 12) * 1000)          # 1초
    print(json.dumps({"piece": int(number)}), flush=True)
print(json.dumps({"ok": True, "odd": [0] if behavior == "odd" else []}))
'''


class Studio:

    def __init__(self, folder):
        self.folder = folder
        self.program = folder / "fake_speak.py"
        self.program.write_text(FAKE_PROGRAM, encoding="utf-8")
        self.behave("ok")
        self.notices:list = []
        self.free_gb = 30.0

    def behave(self, name):
        (self.folder / "behavior.txt").write_text(name)

    def seen(self)->list:
        path = self.folder / "seen.jsonl"
        return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []

    async def read_free_gb(self):
        return self.free_gb

    def speaker(self, timeout_sec=15):
        return Speaker(python=sys.executable, model_path="/모델", min_free_gb=14, timeout_sec=timeout_sec, notify=self.notices.append,
                       program=str(self.program), read_free_gb=self.read_free_gb, lock_path=str(self.folder / "lock"))


@pytest.fixture
def studio(tmp_path):
    folder = tmp_path / "studio"
    folder.mkdir()
    return Studio(folder)


# 회사 문서 둘 (하나는 볼 수 없음)
class FakeSearch:

    async def get_document(self, doc_id, groups, section_id=None, page=None, offset=0, max_chars=8000):
        if doc_id != "d_0123456789abcdef" or "all" not in groups:
            return DocumentText(state="not_found", error="문서를 찾을 수 없습니다", doc_id=doc_id)
        text = "출장 규정입니다. " + "여비는 3만 원입니다. " * 20
        end = min(len(text), offset + 100)
        return DocumentText(doc_id=doc_id, title="출장 규정", text=text[offset:end], total_chars=len(text), next_offset=end if end < len(text) else None)


# 음성 도구 하나만 있는 에이전트 -out: (agent, folder, asked = 승인 화면에 나온 것들)
def make_agent(tmp_path, studio, *script, decision=True, hearer=None, timeout_sec=15, grade_checker=None, recipe=None, groups=("all",), **changes):
    folder = str(tmp_path / "음성")
    block = AudioToolBlock()
    settings = {"output_dir": folder, "python": sys.executable, "model_path": "/모델", "ffmpeg": FFMPEG, "voice_female": "sohee", "voice_male": "aiden",
                "max_chars": 12000, "min_free_gb": 14, "timeout_sec": timeout_sec, "spoken_notice": False, **changes}
    ports = {"audio_desk": AppAudioDesk(doc_search=FakeSearch()), "audio_hearer": hearer}
    tools = block.build_tools(BlockContext(settings=settings, ports=ports, groups=list(groups), notify=studio.notices.append))
    block.speaker = studio.speaker(timeout_sec=timeout_sec)
    asked:list = []

    def approver(name, args, reason, note=None):
        asked.append({"name": name, "args": args, "reason": reason, "note": note})
        return decision
    agent_settings = {**SETTINGS, "recipe": recipe} if recipe else SETTINGS
    agent = DocAgent(model=scripted(*script), blocks=[LoadedBlock(info=block.info(), block=block, tools=tools)], settings=agent_settings,
                     notify=studio.notices.append, approver=approver, grade_checker=grade_checker)
    return agent, folder, asked


def seconds_of(path)->float:
    shown = subprocess.run([os.path.join(os.path.dirname(FFMPEG), "ffprobe"), "-v", "error", "-show_entries", "format=duration:format_tags=comment", "-of", "json", path],
                           capture_output=True, text=True, check=True)
    return json.loads(shown.stdout)["format"]


#######################################################################################################
# 1. 글 → 대본
#######################################################################################################
def test_script_leaves_out_what_is_not_read():
    text = ("# 제목\n본문입니다 [d_0123456789abcdef]. 자세히는 [여기](https://a.b/c) https://x.y/z\n- 12 -\n---\n![그림](a.png)\n[차트: 막대]\n"
            "| 항목 | 금액 |\n|---|---|\n| 여비 | 30,000원 |\n| 식비 | - |\n담당 [확인 필요]\n")
    script = make_script(text)
    spoken = script.spoken()
    assert "여비, 금액 삼만 원." in spoken and "식비, 금액 없음." in spoken and "확인 필요" in spoken and "여기" in spoken
    for word in ["http", "d_", "그림", "차트", "|", "#", "십이"]:
        assert word not in spoken, word
    assert len(script.notes) == 2 and "1개" in script.notes[0] and "1곳" in script.notes[1]


def test_long_table_is_not_read():
    rows = "".join(f'| {number}월 | {number},000원 |\n' for number in range(1, 13))
    lines, notes = clean_text("| 달 | 값 |\n|---|---|\n" + rows)
    assert lines == [("12줄짜리 표가 있습니다. 표는 문서에서 보세요.", False)] and notes == ["12줄짜리 표는 읽지 않음"]


# 나눠도 빠지는 글이 없고, 조각이 너무 길지 않음
def test_pieces_keep_all_text():
    text = "\n".join(f'{number}번째 문장은 이렇게 이어지고, 그다음 내용도 있습니다.' for number in range(60)) + "\n" + "가나다라마바사 " * 100
    script = make_script(text)
    assert len(script.pieces) > 5 and max(len(piece.spoken) for piece in script.pieces) <= 265
    assert script.spoken().count("문장은") == 60 and script.spoken().count("가나다라마바사") == 100


def test_names():
    assert [add_name_mark(name) for name in ["안전", "안전.m4a", "안전.MP3", "안전_AI음성", " "]] == ["안전_AI음성.m4a"] * 4 + [""]


def test_next_free_name(tmp_path):
    (tmp_path / "안전_AI음성.m4a").write_bytes(b"x")
    assert next_free_name(str(tmp_path), "안전_AI음성.m4a") == "안전_2_AI음성.m4a" and next_free_name(str(tmp_path), "새_AI음성.m4a") == "새_AI음성.m4a"


#######################################################################################################
# 2. 도구
#######################################################################################################
# 붙인 파일을 번호로 => 글 전체를 읽고, 승인 화면에 읽는 말이 보임
async def test_reads_attached_file(tmp_path, studio, monkeypatch):
    monkeypatch.setenv("MY_SECRET", "비밀")
    attachment = make_attachment(name="점검.docx", text=REPORT)
    agent, folder, asked = make_agent(tmp_path, studio, call("create_audio", file_name="안전점검", source=f'[{attachment.file_id}]'), DONE)
    result = await agent.ask("이 보고서를 음성으로 만들어줘", attachments=[attachment])
    assert result.tool_calls[0].ok and os.listdir(folder) == ["안전점검_AI음성.m4a"]
    reason = asked[0]["reason"]
    assert "이천이십칠년 일월 십오일 금요일에 스물일곱 곳을" in reason and "사천이백만 원" in reason and "읽을 자료: 점검.docx" in reason and folder in reason
    seen = studio.seen()[0]
    assert seen["request"]["voice"] == "sohee" and "사천이백만 원" in json.dumps(seen["request"]["pieces"], ensure_ascii=False)
    assert seen["offline"] == "1" and seen["secret"] is None and "사천이백만" not in str(seen["argv"])
    info = seconds_of(f'{folder}/안전점검_AI음성.m4a')
    pieces = len(seen["request"]["pieces"])
    assert abs(float(info["duration"]) - (pieces + 0.5 * (pieces - 1))) < 0.2 and info["tags"]["comment"].startswith("AI 가 만든 음성")
    assert any("음성을 만드는 중… (0/" in notice for notice in studio.notices)
    assert "점검했습니다" not in result.model_dump_json()          # 기록에 글 내용이 남지 않음 (FR-011)


# 음성 레시피로 파일을 붙이면 '회사 문서도 찾아라' 라고 시키지 않음 (검색만 열 번 하다 끝난 일이 있음). 회사 문서를 말하면 지금처럼
@pytest.mark.parametrize("text, is_told", [("이 보고서를 3분 음성으로 요약해줘", False), ("이 규정을 음성으로 만들어줘", False), ("회사 문서와 함께 요약해서 음성으로 만들어줘", True)])
async def test_attached_file_is_enough(tmp_path, studio, text, is_told):
    attachment = make_attachment(name="점검.docx", text=REPORT)
    recipe = {"name": "음성만들기", "steps": "1. 읽는다", "allowed_tools": ["create_audio"]}
    agent, _, _ = make_agent(tmp_path, studio, call("create_audio", file_name="안전", source=attachment.file_id), DONE, recipe=recipe)
    await agent.ask(text, attachments=[attachment])
    assert ("search_docs 로 찾고" in str(agent.model.seen)) == is_told


# 회사 문서는 나눠서 끝까지, 볼 수 없는 문서는 묻지도 않고 거절
async def test_reads_company_document(tmp_path, studio):
    agent, folder, asked = make_agent(tmp_path, studio, call("create_audio", file_name="출장", source="d_0123456789abcdef"), DONE)
    await agent.ask("출장 규정을 음성으로 만들어줘")
    spoken = " ".join(studio.seen()[0]["request"]["pieces"].values())
    assert spoken.count("여비는 삼만 원입니다") == 20 and "읽을 자료: 출장 규정" in asked[0]["reason"]


@pytest.mark.parametrize("args, groups", [
    ({"source": "d_0123456789abcdef"}, ["sales"]), ({"source": "d_ffffffffffffffff"}, ["all"]), ({"source": "f_0000000000000000"}, ["all"]), ({"source": "/etc/passwd"}, ["all"]),
    ({}, ["all"]), ({"source": "d_0123456789abcdef", "script": "글"}, ["all"]), ({"script": "This is an English report only."}, ["all"]), ({"script": "12 34"}, ["all"]),
    ({"script": "가" * 12001}, ["all"]), ({"script": "안녕하세요", "voice": "손흥민"}, ["all"]), ({"script": "안녕하세요", "speed": "세 배"}, ["all"]),
    ({"script": "안녕하세요", "file_name": "../밖"}, ["all"])])
async def test_refused_without_asking(tmp_path, studio, args, groups):
    agent, folder, asked = make_agent(tmp_path, studio, call("create_audio", **{"file_name": "이름", **args}), DONE, groups=groups)
    result = await agent.ask("음성으로 만들어줘")
    assert asked == [] and studio.seen() == [] and not os.path.exists(folder) and not result.tool_calls[0].ok


async def test_rejected_makes_nothing(tmp_path, studio):
    agent, folder, asked = make_agent(tmp_path, studio, call("create_audio", file_name="이름", script="안녕하세요. 점검 결과입니다."), DONE, decision=False)
    await agent.ask("음성으로 만들어줘")
    assert len(asked) == 1 and studio.seen() == [] and not os.path.exists(folder)


async def test_voice_speed_name_and_one_per_question(tmp_path, studio):
    os.makedirs(tmp_path / "음성")
    (tmp_path / "음성" / "이름_AI음성.m4a").write_bytes(b"old")
    agent, folder, asked = make_agent(tmp_path, studio, call("create_audio", file_name="이름", script="안녕하세요. 점검 결과입니다.", voice="남자", speed="느리게"),
                                      call("create_audio", file_name="둘째", script="또 만듭니다."), DONE, spoken_notice=True)
    result = await agent.ask("남자 목소리로 천천히")
    assert sorted(os.listdir(folder)) == ["이름_2_AI음성.m4a", "이름_AI음성.m4a"] and (tmp_path / "음성" / "이름_AI음성.m4a").read_bytes() == b"old"
    request = studio.seen()[0]["request"]
    assert request["voice"] == "aiden" and request["pieces"]["0"].startswith("에이아이 음성입니다.")
    assert float(seconds_of(f'{folder}/이름_2_AI음성.m4a')["duration"]) > 1.08           # 1초짜리가 느려짐
    assert len(asked) == 1 and [record.ok for record in result.tool_calls] == [True, False]


@pytest.mark.parametrize("behavior, words", [("crash", "결과 없이 끝났습니다"), ("refuse", "model"), ("empty", "소리를 남기지"), ("slow", "안에 다 만들지 못해")])
async def test_failures_leave_nothing(tmp_path, studio, behavior, words):
    studio.behave(behavior)
    agent, folder, _ = make_agent(tmp_path, studio, call("create_audio", file_name="이름", script="안녕하세요."), DONE, timeout_sec=1.5)
    result = await agent.ask("음성으로 만들어줘")
    tool_text = str([message for messages in agent.model.seen for message in messages["messages"]][-1])
    assert words in tool_text and "저장했다고 말하지 마세요" in tool_text and not result.tool_calls[0].ok and not os.path.exists(folder)
    with pytest.raises(ProcessLookupError):
        os.kill(studio.seen()[0]["pid"], 0)


async def test_low_memory_does_not_start(studio, tmp_path):
    studio.free_gb = 5
    with pytest.raises(SpeakError, match="메모리가 모자라"):
        await studio.speaker().speak(pieces={0: "안녕"}, voice="sohee", seconds=1, folder=str(tmp_path))
    assert studio.seen() == []


# 사용자가 멈추면 프로그램도 끝남
async def test_stop_ends_program(studio, tmp_path):
    studio.behave("slow")
    task = asyncio.create_task(studio.speaker().speak(pieces={0: "안녕"}, voice="sohee", seconds=1, folder=str(tmp_path)))
    while len(studio.seen()) == 0:
        await asyncio.sleep(0.05)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    with pytest.raises(ProcessLookupError):
        os.kill(studio.seen()[0]["pid"], 0)


# 부탁한 길이와 다른 대본은 묻지 않고 두 번까지 돌려보냄. 그 뒤에는 그대로 물음
async def test_length_is_checked_before_asking(tmp_path, studio):
    long_text, fit_text = "안전 점검 결과를 알려 드립니다. " * 40, "안전 점검 결과를 알려 드립니다. " * 20
    agent, folder, asked = make_agent(tmp_path, studio, call("create_audio", file_name="요약", script=long_text, length_sec=60),
                                      call("create_audio", file_name="요약", script=fit_text, length_sec=60), DONE)
    result = await agent.ask("1분으로 요약해줘")
    assert [record.ok for record in result.tool_calls] == [False, True] and len(asked) == 1 and len(os.listdir(folder)) == 1
    told = str([message for messages in agent.model.seen for message in messages["messages"]])
    assert "부탁한 60초와 다릅니다. 덜 중요한 내용을 빼고" in told


async def test_length_is_not_refused_forever(tmp_path, studio):
    texts = ["안전 점검 결과입니다. " * count for count in [2, 3, 4]]
    agent, _, asked = make_agent(tmp_path, studio, *[call("create_audio", file_name="요약", script=text, length_sec=60) for text in texts], DONE)
    result = await agent.ask("1분으로 요약해줘")
    assert [record.ok for record in result.tool_calls] == [False, False, True] and len(asked) == 1


# 그림과 음성은 같은 잠금을 씀
def test_shares_lock_with_pictures():
    from da_core import HEAVY_LOCK_PATH
    from da_tool_image.painter import LOCK_PATH
    speaker = Speaker(python="", model_path="", min_free_gb=14, timeout_sec=1, notify=print)
    assert speaker.lock_path == LOCK_PATH == HEAVY_LOCK_PATH and issubclass(HeavyJobError, Exception)


# 등급 검사는 자료 번호일 때도 글 전체를 봄 (FR-010). 읽는 말이 아니라 적힌 글 => 전화번호 같은 것을 찾을 수 있게
async def test_grade_sees_whole_text(tmp_path, studio):
    seen:list = []

    class Checker:
        async def check(self, text, client_ref=""):
            seen.append(text)
            return GradeNote(grade="C")
    attachment = make_attachment(name="점검.docx", text=REPORT)
    agent, _, asked = make_agent(tmp_path, studio, call("create_audio", file_name="안전", source=attachment.file_id), DONE, grade_checker=Checker())
    await agent.ask("음성으로", attachments=[attachment])
    assert seen == [REPORT] and asked[0]["note"].grade == "C"


#######################################################################################################
# 3. 살펴보기 (US3)
#######################################################################################################
def piece_of(text):
    spoken, numbers = to_spoken(text)
    return Piece(text=text, spoken=spoken, numbers=numbers)


@pytest.mark.parametrize("written, heard, is_problem", [
    ("예산은 42,000,000원입니다.", "예산은 4200만원입니다.", False),
    ("예산은 42,000,000원입니다.", "예산은 4,300만 원입니다.", True),
    ("안전화 48켤레를 샀습니다.", "안전화 마흔여덟 켤레를 샀습니다", False),
    ("안전화 48켤레를 샀습니다.", "안전화 마흔일곱 켤레를 샀습니다", True),
    ("안전보건위원회가 결정했습니다.", "안전보건의원회가 결정했습니다.", False),
    ("점검을 마쳤습니다. 다음 회의에서 결과를 다시 봅니다.", "점검을 마쳤습니다.", True),
    ("2027-01-15(금) 14:30에 만납니다.", "2027년 1월 15일 금요일 오후 2시 30분에 만납니다.", False),
    ("02-345-6789로 전화하세요.", "02-345-6789로 전화하세요", False),
    ("02-345-6789로 전화하세요.", "공이 3456789로 전화하세요", False),
    ("02-345-6789로 전화하세요.", "공이 3456780으로 전화하세요", True),
    ("02-345-6789로 전화하세요.", "02-345-6780으로 전화하세요", True)])
def test_finds_wrong_sound(written, heard, is_problem):
    assert (find_problem(piece=piece_of(written), heard=heard) != "") == is_problem


# 처음에 틀리게 들린 문단만 다시 만들고, 그래도 다르면 어디인지 알림
@pytest.mark.parametrize("answers, remade, is_told", [(["예산은 4300만 원", "예산은 4200만 원입니다"], True, False), (["예산은 4300만 원", "예산은 4300만 원"], True, True)])
async def test_remakes_wrong_piece(tmp_path, studio, answers, remade, is_told):
    replies = list(answers)
    transport = httpx.MockTransport(lambda request: httpx.Response(200, json={"text": replies.pop(0)}))
    hearer = Hearer(url="http://127.0.0.1:8092/v1/audio/transcriptions", model="w", ffmpeg=FFMPEG, transport=transport)
    agent, folder, _ = make_agent(tmp_path, studio, call("create_audio", file_name="예산", script="예산은 42,000,000원입니다."), DONE, hearer=hearer)
    await agent.ask("음성으로 만들어줘")
    assert len(studio.seen()) == 2 and studio.seen()[1]["request"]["seed"] == 1 and len(os.listdir(folder)) == 1
    assert any("들어 볼 곳: 0:00 쯤" in notice for notice in studio.notices) == is_told


async def test_saved_even_if_not_checked(tmp_path, studio):
    def refuse(request):
        raise httpx.ConnectError("꺼짐")
    hearer = Hearer(url="http://127.0.0.1:1/", model="w", ffmpeg=FFMPEG, transport=httpx.MockTransport(refuse))
    agent, folder, _ = make_agent(tmp_path, studio, call("create_audio", file_name="예산", script="안녕하세요."), DONE, hearer=hearer)
    await agent.ask("음성으로 만들어줘")
    assert len(os.listdir(folder)) == 1 and any("살펴보지 못함" in notice for notice in studio.notices)


#######################################################################################################
# 4. 설정 · 켜고 끄기
#######################################################################################################
@pytest.fixture
def apple(monkeypatch):
    monkeypatch.setattr(config_module.sys, "platform", "darwin")
    monkeypatch.setattr(config_module.platform, "machine", lambda: "arm64")


def turned_on(tmp_path, extra="")->str:
    model = tmp_path / "model"
    model.mkdir(exist_ok=True)
    (model / "config.json").write_text("{}")
    return f'[tools.audio]\nenabled = true\npython = "{sys.executable}"\nmodel_path = "{model}"\nffmpeg = "{FFMPEG}"\noutput_dir = "{tmp_path / "음성"}"\n{extra}\n'


def names_of(config, read_only=False)->list[str]:
    app = App(config=config, notify=lambda text: None)
    return [spec.name for loaded in app.load_blocks(read_only=read_only) for spec in loaded.info.tools]


# [bong][2027-01-02] 기본이 켜짐으로 바뀌어, 끄는 것은 적어 주어야 함
def test_turned_off_and_on(tmp_path, apple):
    (tmp_path / "끔").mkdir()
    config = load_config(path=write_config(tmp_path / "끔", "[tools.audio]\nenabled = false\n"), policy_path="")
    assert "audio" not in config["tools"]["enabled"] and "create_audio" not in names_of(config)
    config = load_config(path=write_config(tmp_path, turned_on(tmp_path)), policy_path="")
    assert "create_audio" in names_of(config) and "create_audio" not in names_of(config, read_only=True)      # 예약 실행에는 주지 않음


async def test_missing_model_tells_why(tmp_path, apple):
    text = turned_on(tmp_path).replace(f'{tmp_path / "model"}', f'{tmp_path / "없음"}')
    config = load_config(path=write_config(tmp_path, text), policy_path="")
    assert "audio" not in config["tools"]["enabled"]
    assert "음성 모델 폴더가 없음" in await _check_audio(App(config=config, notify=lambda text: None))
    recipe = [recipe for recipe in list_recipes({"recipes": {"dirs": [os.path.join(os.path.dirname(DEFAULT_CONFIG_PATH), "..", "레시피")]}}) if recipe.name == "음성만들기"][0]
    with pytest.raises(RecipeError, match="음성 모델 폴더가 없음"):
        check_tools(config=config, recipe=recipe)


def test_huggingface_folder_is_opened(tmp_path, apple):
    folder = tmp_path / "models--x--y"
    (folder / "refs").mkdir(parents=True)
    (folder / "refs" / "main").write_text("abc123\n")
    (folder / "snapshots" / "abc123").mkdir(parents=True)
    (folder / "snapshots" / "abc123" / "config.json").write_text("{}")
    text = turned_on(tmp_path).replace(f'{tmp_path / "model"}', str(folder))
    config = load_config(path=write_config(tmp_path, text), policy_path="")
    assert config["tools"]["audio"]["model_path"].endswith("snapshots/abc123") and "audio" in config["tools"]["enabled"]


@pytest.mark.parametrize("line", ['max_chars = 10', 'min_free_gb = 3', 'spoken_notice = "네"', 'readings = "/없는/파일"', 'voice_female = 3'])
def test_wrong_values(tmp_path, apple, line):
    with pytest.raises(ConfigError, match="tools.audio"):
        load_config(path=write_config(tmp_path, turned_on(tmp_path, extra=line)), policy_path="")


# 살펴보기의 소리는 이 컴퓨터나 사내로만
def test_check_address_must_be_inside(tmp_path, apple):
    for number, (url, is_good) in enumerate([("http://127.0.0.1:8092/v1/audio/transcriptions", True), ("https://stt.example.com/v1", False)]):
        (tmp_path / str(number)).mkdir()
        path = write_config(tmp_path / str(number), turned_on(tmp_path, extra="check = true") + f'[web.recording]\nurl = "{url}"\n')
        if is_good:
            assert App(config=load_config(path=path, policy_path=""), notify=print).make_audio_hearer() is not None
        else:
            with pytest.raises(ConfigError, match="사내 주소"):
                load_config(path=path, policy_path="")


def test_readings_file(tmp_path, apple):
    (tmp_path / "읽는법.txt").write_text("MPower = 엠파워\n", encoding="utf-8")
    config = load_config(path=write_config(tmp_path, turned_on(tmp_path, extra=f'readings = "{tmp_path / "읽는법.txt"}"')), policy_path="")
    assert config["tools"]["audio"]["reading_words"] == {"MPower": "엠파워"}


def test_policy_limits_output_folder(tmp_path, apple):
    policy_path = tmp_path / "policy.toml"
    policy_path.write_text(f'version = 1\n[output]\nwithin = ["{tmp_path / "다른곳"}"]\n', encoding="utf-8")
    text = turned_on(tmp_path) + f'[tools.create]\noutput_dir = "{tmp_path / "다른곳"}"\n[schedule]\noutput_dir = "{tmp_path / "다른곳"}"\n'
    config = load_config(path=write_config(tmp_path, text), policy_path=str(policy_path))
    assert "audio" not in config["tools"]["enabled"]


# 채팅에서 말로 부르기 => 음성으로 문서를 만드는 말(DA-047)과 헷갈리지 않음
async def test_recipe_is_found_by_words():
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    config = {"recipes": {"dirs": [os.path.join(root, "레시피")]}, "tools": {"enabled": ["rag", "create", "audio"]}}
    for text in ["이 보고서를 음성으로 만들어줘", "이 보고서를 음성 파일로 만들어줘", "이 문서를 3분 음성으로 요약해줘", "출장 규정을 소리로 읽어줘", "이 파일 읽어줘",
                 "회의록을 음성으로 바꿔줘", "보고서를 요약해서 음성으로 만들어줘", "이 보고서 음성으로 저장해줘", "안내문을 남자 목소리로 읽어줘"]:
        found = [recipe.name for recipe in await RecipeMatcher(config).find(text)]
        assert found[:1] == ["음성만들기"], (text, found)
    for text in ["이 음성으로 회의록 만들어줘", "음성 파일로 회의록 만들어줘", "이 녹음을 요약해서 보고서로 만들어줘", "음성 파일 내용 정리해줘", "음성 변환 규정 알려줘", "휴가 규정 알려줘"]:
        assert "음성만들기" not in [recipe.name for recipe in await RecipeMatcher(config).find(text)], text
    config["tools"]["enabled"].remove("audio")
    assert "음성만들기" not in [recipe.name for recipe in await RecipeMatcher(config).find("이 보고서를 음성으로 만들어줘")]
