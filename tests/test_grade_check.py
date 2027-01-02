#----------------------------------------------------------------------
# 저장 전 등급 검사 시험 (DA-015) — 가짜 등급 서버(httpx.MockTransport)와 가짜 모델로
#----------------------------------------------------------------------
import asyncio
import json
import time

import httpx
import pytest
from langchain_core.messages import AIMessage
from langchain_core.tools import tool

from da_adapters import JsonlRecorder, MoaiGradeChecker, UnavailableGradeChecker, read_runs, split_text
from da_agent import DocAgent
from da_agent.guard import review_grade
from da_app import cli
from da_app.config import DEFAULT_CONFIG_PATH, load_config
from da_app.grade_setup import check_grade_server, make_grade_checker
from da_app.history import format_run
from da_app.registry import load_blocks
from da_app.web.session import WebHub, progress_kind
from da_core import (AgentResult, BlockInfo, ConfigError, GradeNote, RunScope, ToolBlock, ToolCallRecord, ToolSpec, grade_lines, is_grade_line)
from fakes import call, scripted


#######################################################################################################
# 1. 어댑터
#######################################################################################################
def reply(code="S", confidence=0.8, **changes)->httpx.Response:
    row = {"code": code, "confidence": confidence, "keywords": ["단가"], "truncated": False, "judged_chars": 1}
    row.update(changes)
    return httpx.Response(200, json={"status": "success", "result": row, "error": None})


def fail(status:int, code:str="")->httpx.Response:
    return httpx.Response(status, json={"status": "error", "result": None, "error": {"code": code, "message": "비밀 글이 섞인 서버 글"}})


# -in : replies = 차례로 돌려줄 응답 (예외면 냄) -out: (검사기, 받은 요청들)
def make_checker(*replies, **settings):
    left = list(replies)
    seen:list = []

    def answer(request):
        seen.append(request)
        item = left.pop(0)
        if isinstance(item, Exception):
            raise item
        return item
    return MoaiGradeChecker(base_url="http://127.0.0.1:1/", transport=httpx.MockTransport(answer), **settings), seen


@pytest.mark.parametrize("text", ["가" * 25, "문단 하나\n\n문단 둘\n\n셋", "줄\n" * 30, "가" * 7 + "\n\n" + "나" * 40, ""])
def test_split_keeps_every_character(text):
    chunks = split_text(text=text, chunk_chars=10, max_chunks=2)
    assert "".join(chunks) == text and all(0 < len(chunk) <= 10 for chunk in chunks)


def test_split_prefers_paragraph_then_line():
    assert split_text(text="가가가가\n나\n\n다다다다다", chunk_chars=10, max_chunks=4) == ["가가가가\n나\n\n", "다다다다다"]
    assert split_text(text="가가가가가가\n나나나나나", chunk_chars=10, max_chunks=4) == ["가가가가가가\n", "나나나나나"]
    assert split_text(text="가\n\n" + "나" * 12, chunk_chars=10, max_chunks=4)[0] == "가\n\n" + "나" * 7         # 너무 앞에서는 자르지 않음


# 다 볼 수 있는 길이면 문단에서 자르느라 끝을 빠뜨리지 않음
@pytest.mark.parametrize("size", range(1, 41))
def test_split_fits_when_possible(size):
    text = ("가나다라마바\n\n" * 9)[:size]
    chunks = split_text(text=text, chunk_chars=10, max_chunks=4)
    assert len(chunks) <= 4 and "".join(chunks) == text


async def test_highest_grade_wins_and_request_shape():
    checker, seen = make_checker(reply("O", 0.99), reply("C", 0.6, keywords=["작전"]), reply("S", 0.9), chunk_chars=10, api_key="k")
    note = await checker.check(text="가" * 25, client_ref="deepagent:1")
    assert (note.grade, note.confidence, note.keywords, note.warn) == ("C", 0.6, ["작전"], True)
    assert (note.checked_chars, note.total_chars, note.chunks_sent, note.is_partial()) == (25, 25, 3, False)
    assert str(seen[0].url) == "http://127.0.0.1:1/classify/text" and seen[0].headers["X-API-Key"] == "k"
    assert json.loads(seen[0].content)["client_ref"] == "deepagent:1"
    assert "".join(json.loads(request.content)["text"] for request in seen) == "가" * 25


async def test_long_text_is_marked_partial():
    checker, seen = make_checker(reply("O"), reply("O"), chunk_chars=10, max_chunks=2)
    note = await checker.check(text="가" * 100)
    assert (len(seen), note.checked_chars, note.total_chars) == (2, 20, 100)
    assert "100자 중 20자만 검사" in grade_lines(note)[0] and "확인 안 됨" in grade_lines(note)[0]
    # 서버가 조각보다 덜 본 것도 다 본 것처럼 말하지 않음
    checker, _ = make_checker(reply("O", truncated=True, judged_chars=4), chunk_chars=10)
    assert (await checker.check(text="가" * 9)).is_partial()


async def test_empty_text_is_not_sent():
    checker, seen = make_checker()
    note = await checker.check(text=" \n ")
    assert (note.grade, note.reason, seen) == ("skipped", "검사할 글 없음", [])


@pytest.mark.parametrize("item, reason", [
    (httpx.ConnectError("x"), "연결할 수 없음"), (httpx.ReadTimeout("x"), "답이 없음"), (fail(401), "키"), (fail(503, "BUSY"), "바쁨"), (fail(504, "MODEL_TIMEOUT"), "늦음"),
    (httpx.Response(404, text="<html>"), "404"), (httpx.Response(200, text="글"), "읽지 못함"), (httpx.Response(200, json={"result": None}), "읽지 못함"),
    (reply("X"), "읽지 못함"), (httpx.Response(200, content=b'{"result": {"code": "O", "confidence": NaN}}'), "읽지 못함"),
    (httpx.Response(302, headers={"Location": "https://api.example.com/"}), "302")])
async def test_failure_is_unknown_not_exception(item, reason):
    checker, seen = make_checker(item, item, chunk_chars=10)
    note = await checker.check(text="가" * 25)
    assert note.grade == "unknown" and reason in note.reason and not note.warn
    is_slow = "바쁨" in reason or "늦음" in reason
    assert len(seen) == (2 if is_slow else 1) and "비밀" not in note.reason  # 늦음 · 바쁨만 한 번 더, 서버 글을 옮기지 않음


# [bong][2027-01-01] 쉬던 모델은 첫 답만 늦음 => 늦음 · 바쁨이면 한 번만 더 물음
@pytest.mark.parametrize("code, status", [("MODEL_TIMEOUT", 504), ("BUSY", 503)])
async def test_slow_first_answer_is_asked_again(code, status):
    checker, seen = make_checker(fail(status, code), reply("O"))
    assert (await checker.check(text="글")).grade == "O" and len(seen) == 2
    checker, seen = make_checker(fail(status, code), fail(status, code), reply("O"))
    assert (await checker.check(text="글")).grade == "unknown" and len(seen) == 2


async def test_partial_result_is_kept_when_later_chunk_fails():
    checker, _ = make_checker(reply("C"), fail(503, "BUSY"), fail(503, "BUSY"), chunk_chars=10)
    note = await checker.check(text="가" * 25)
    assert (note.grade, note.checked_chars, note.is_partial(), note.warn) == ("C", 10, True, True) and "바쁨" in grade_lines(note)[0]


async def test_total_timeout():
    async def slow(request):
        await asyncio.sleep(5)
    checker = MoaiGradeChecker(base_url="http://127.0.0.1:1", total_timeout_sec=0.2, transport=httpx.MockTransport(slow))
    start_time = time.monotonic()
    note = await checker.check(text="글")
    assert note.grade == "unknown" and time.monotonic() - start_time < 0.7


def test_proxy_environment_is_ignored(monkeypatch):
    monkeypatch.setenv("HTTP_PROXY", "http://proxy.example.com:1")
    assert MoaiGradeChecker(base_url="http://127.0.0.1:1").client._mounts == {}        # 글이 프록시를 거쳐 나가지 않게


async def test_keywords_cannot_break_screen():
    checker, _ = make_checker(reply(keywords=["\x1b[2J단\n가", "나" * 99] + ["다"] * 9))
    note = await checker.check(text="글")
    assert note.keywords == ["[2J단 가", "나" * 30, "다", "다", "다"]


#######################################################################################################
# 2. 설정
#######################################################################################################
def grade_config(**section)->dict:
    return {"guard": {"classify": {"enabled": True, "base_url": "http://127.0.0.1:9100", **section}}, "mpower": {"internal_hosts": ["grade.corp"]}}


def test_default_is_off():
    config = load_config(DEFAULT_CONFIG_PATH)
    assert config["guard"]["classify"]["api_key"] == ""
    assert make_grade_checker({}) is None and make_grade_checker(grade_config(enabled=False)) is None


# 회사 밖이면 어디에도 보내지 않고, 조용히 꺼지지도 않음
@pytest.mark.parametrize("url, is_used", [("http://127.0.0.1:9100", True), ("http://10.0.0.5:9100", True), ("http://grade.corp:9100", True),
                                          ("https://api.example.com", False), ("http://8.8.8.8", False), ("", False)])
async def test_only_internal_address(url, is_used):
    checker = make_grade_checker(grade_config(base_url=url))
    assert isinstance(checker, MoaiGradeChecker) == is_used
    if not is_used:
        note = await checker.check(text="비밀")
        assert isinstance(checker, UnavailableGradeChecker) and note.grade == "unknown"
        assert ("비어 있음" if url == "" else "사내가 아니라") in note.reason


@pytest.mark.parametrize("section", [{"enabled": "true"}, {"chunk_chars": 0}, {"chunk_chars": 20001}, {"max_chunks": True}, {"total_timeout_sec": 0},
                                     {"total_timeout_sec": float("nan")}, {"warn_grades": "C"}, {"warn_grades": ["비밀"]}])
def test_wrong_settings(section):
    with pytest.raises(ConfigError, match="guard.classify"):
        make_grade_checker(grade_config(**section))


# 키는 환경변수로만. 오류 글에 키가 나오지 않음
def test_api_key_only_from_environment(tmp_path, monkeypatch):
    path = tmp_path / "config.toml"
    base = open(DEFAULT_CONFIG_PATH, encoding="utf-8").read()
    path.write_text(base.replace('api_key = ""                  # 서버', 'api_key = "PLAIN-KEY"  # 서버'), encoding="utf-8")
    with pytest.raises(ConfigError) as error:
        load_config(str(path))
    assert "env:" in str(error.value) and "PLAIN-KEY" not in str(error.value)
    monkeypatch.setenv("GRADE_TEST_KEY", "k1")
    path.write_text(base.replace('api_key = ""                  # 서버', 'api_key = "env:GRADE_TEST_KEY"  # 서버'), encoding="utf-8")
    assert load_config(str(path))["guard"]["classify"]["api_key"] == "k1"


async def test_doctor_line():
    assert "꺼짐" in await check_grade_server(config={}, checker=None)
    checker, seen = make_checker(reply("O"))
    detail = await check_grade_server(config=grade_config(on_higher="deny"), checker=checker)
    assert "켜짐" in detail and "6,000자" in detail and "경고만" in detail and len(seen) == 1
    checker, _ = make_checker(fail(401))
    with pytest.raises(ConfigError, match="키"):
        await check_grade_server(config=grade_config(), checker=checker)


#######################################################################################################
# 3. 에이전트 : 승인 화면 · 기록
#######################################################################################################
SECRET = "표식-협력사단가"


# 저장 도구 둘 : 승인을 묻는 것(write) · 도구가 직접 다른 화면에서 묻는 것(external)
class SaveBlock(ToolBlock):
    saved:list = []
    ask_reason = "새 파일"

    def info(self):
        return BlockInfo(name="save", tools=[ToolSpec(name="save_file", side_effect="write", review_arg="content"),
                                             ToolSpec(name="save_outside", side_effect="external", review_arg="content"),
                                             ToolSpec(name="save_other", side_effect="write")])

    def approval_reason(self, tool_name, args, user_texts):
        return "" if tool_name == "save_outside" else self.ask_reason

    def build_tools(self, context):
        saved = self.saved

        @tool
        async def save_file(content:str)->str:
            """저장"""
            saved.append(content)
            return "저장함"

        @tool
        async def save_outside(content:str)->str:
            """밖에 저장"""
            saved.append(content)
            return "저장함"

        @tool
        async def save_other(content:str)->str:
            """검사하지 않는 저장"""
            saved.append(content)
            return "저장함"
        return [save_file, save_outside, save_other]


class FakeChecker:
    def __init__(self, note=None):
        self.note = note
        self.texts:list = []

    async def check(self, text, client_ref=""):
        self.texts.append(text)
        if self.note is None:
            raise RuntimeError("고장")
        return self.note.model_copy()


NOTE_C = GradeNote(grade="C", confidence=0.91, keywords=[SECRET], checked_chars=5, total_chars=5, elapsed_ms=800, warn=True)


@pytest.fixture
def run():
    SaveBlock.saved.clear()
    notices:list = []

    async def go(tool_name, checker, approver):
        config = {"enabled": ["save"], "save": {"block": "test_grade_check:SaveBlock"}}
        blocks = load_blocks(tools_config=config, ports={}, groups=[], index_groups=[], notify=notices.append)
        agent = DocAgent(model=scripted(call(tool_name, content=SECRET), AIMessage(content="끝")), blocks=blocks,
                         settings={"max_model_calls": 6, "max_tool_calls": 3, "time_budget_sec": 20}, notify=notices.append,
                         approver=approver, grade_checker=checker)
        return await agent.ask("저장해줘")
    go.notices = notices
    return go


@pytest.mark.parametrize("answer", [True, False])
async def test_note_reaches_approver_and_record(run, answer):
    notes:list = []

    def approver(name, args, reason, note=None):
        assert SaveBlock.saved == []                                    # 묻기 전에는 저장하지 않음
        notes.append(note)
        return answer
    checker = FakeChecker(NOTE_C)
    result = await run("save_file", checker, approver)
    assert checker.texts == [SECRET] and notes[0].grade == "C"          # 한 번만 검사
    assert SaveBlock.saved == ([SECRET] if answer else [])              # C 여도 허락하면 저장됨 (막지 않음)
    [item] = result.tool_calls
    assert (item.grade, item.grade_confidence, item.approval) == ("C", 0.91, "approved" if answer else "rejected_user")


# 검사기가 없거나, 검사 대상이 아닌 도구면 지금과 같음
async def test_no_check_when_off_or_not_marked(run):
    notes:list = []
    def approver(name, args, reason, note="안 줌"):
        notes.append(note)
        return True
    result = await run("save_file", None, approver)
    checker = FakeChecker(NOTE_C)
    other = await run("save_other", checker, approver)
    assert notes == ["안 줌", "안 줌"] and checker.texts == [] and not any("등급" in text for text in run.notices)
    assert "grade" not in result.model_dump()["tool_calls"][0] and "grade" not in other.model_dump()["tool_calls"][0]


async def test_old_approver_and_broken_checker(run):
    result = await run("save_file", FakeChecker(None), lambda name, args, reason: True)
    assert result.status == "ok" and SaveBlock.saved == [SECRET] and result.tool_calls[0].grade == "unknown"


# 문서중앙화 저장처럼 승인을 여기서 묻지 않는 도구 => 실행 전에 알림
async def test_external_tool_is_announced_before_running(run):
    result = await run("save_outside", FakeChecker(NOTE_C), None)
    shown = [index for index, text in enumerate(run.notices) if "예상 등급: C" in text]
    done = [index for index, text in enumerate(run.notices) if "save_outside 완료" in text]
    assert len(shown) == 1 and shown[0] < done[0] and any("맞는지 확인" in text for text in run.notices)
    assert result.tool_calls[0].grade == "C" and SaveBlock.saved == [SECRET]


async def test_no_approver_does_not_send_text(run):
    checker = FakeChecker(NOTE_C)
    result = await run("save_file", checker, None)
    assert checker.texts == [] and result.tool_calls[0].approval == "rejected_no_approver"


# 검사를 기다린 시간은 질문의 시간 상한에서 뺌
async def test_check_time_is_not_counted():
    class SlowChecker:
        async def check(self, text, client_ref=""):
            assert scope.long_running == 1
            await asyncio.sleep(0.05)
    scope = RunScope()
    await review_grade(checker=SlowChecker(), spec=ToolSpec(name="a", review_arg="content"), args={}, scope=scope, notify=lambda text: None)
    assert scope.excluded_sec >= 0.03 and scope.long_running == 0


def test_scope_keeps_grade_per_call():
    scope = RunScope()
    scope.note_approved(name="a", args={"x": 1}, grade=NOTE_C)
    assert scope.take_grade(name="a", args={"x": 2}) is None
    assert scope.take_grade(name="a", args={"x": 1}).grade == "C" and scope.take_grade(name="a", args={"x": 1}) is None


def test_real_save_tools_are_marked():
    from da_tool_document.create_block import CreateToolBlock
    from da_tool_mpower.save_block import MpowerSaveBlock
    for block, side_effect in [(CreateToolBlock(), "write"), (MpowerSaveBlock(), "external")]:
        [spec] = block.info().tools
        assert (spec.review_arg, spec.side_effect) == ("content", side_effect)


#######################################################################################################
# 4. 화면 · 기록 파일
#######################################################################################################
def test_terminal_card(monkeypatch, capsys):
    monkeypatch.setattr(cli, "_read_yes", lambda prompt: False)
    cli._ask_approval("create_document", {"content": "글\n둘"}, "새 파일", note=NOTE_C)
    lines = capsys.readouterr().err.rstrip("\n").split("\n")
    assert "예상 등급: C (확률 0.91) — 근거: 표식-협력사단가" in lines[-2] and "맞는지 확인" in lines[-1]       # 묻는 줄 바로 위
    cli._ask_approval("create_document", {}, "새 파일", note=GradeNote(grade="unknown", reason="등급 서버에 연결할 수 없음"))
    assert "확인 못 함 (등급 서버에 연결할 수 없음)" in capsys.readouterr().err
    cli._ask_approval("create_document", {}, "새 파일")
    assert "등급" not in capsys.readouterr().err


# 승인 카드가 없는 저장의 등급 줄은 웹의 접힌 목록에도, --quiet 에도 묻히지 않음
def test_grade_lines_are_not_hidden():
    for note in [NOTE_C, GradeNote(grade="unknown", reason="x"), GradeNote(grade="skipped", reason="x")]:
        for line in grade_lines(note):
            assert is_grade_line("       " + line) and progress_kind("       " + line) == "grade"
    for text in ["주의: 다른 알림", "[도구] a(예상 등급: C)", "       → a 완료 · 0.1초"]:
        assert not is_grade_line(text)


def test_quiet_still_shows_grade(monkeypatch, capsys):
    class NoticeApp:
        def __init__(self, config, notify):
            notify("다른 알림")
            notify("       예상 등급: C")
            raise ConfigError("여기까지")
    monkeypatch.setattr(cli, "App", NoticeApp)
    cli.main(["tools", "--quiet", "--config", DEFAULT_CONFIG_PATH])
    shown = capsys.readouterr().err
    assert "예상 등급: C" in shown and "다른 알림" not in shown


def test_no_warning_for_s():
    assert len(grade_lines(GradeNote(grade="S", confidence=0.8, checked_chars=1, total_chars=1))) == 1


async def test_web_card_has_grade(run):
    hub = WebHub(approval_timeout_sec=30, recorder=None, connection_of=lambda: "")
    pushed:list = []
    tab = hub.new_tab()
    tab.push = lambda kind, data: pushed.append((kind, data))
    from da_app.web.session import CURRENT_TAB
    CURRENT_TAB.set(tab)
    for note, expected in [(NOTE_C, {"grade": "C", "warn": True, "lines": grade_lines(NOTE_C)}), (None, None)]:
        task = asyncio.create_task(hub.approve("save_file", {}, "이유", note=note))
        await asyncio.sleep(0)
        kind, data = pushed[-1]
        assert kind == "approval" and data.get("grade") == expected
        hub.decide(approval_id=data["id"], decision="reject")
        assert await task is False


@pytest.mark.parametrize("save_text", [False, True])
def test_record_hides_keywords(tmp_path, save_text):
    record = ToolCallRecord(name="save_file", args={"content": SECRET}, approval="approved")
    record.set_grade(NOTE_C)
    result = AgentResult(run_id="r", tool_calls=[record, ToolCallRecord(name="search_docs")])
    JsonlRecorder(folder=str(tmp_path), save_text=save_text).write(question="q", result=result)
    [row], _ = read_runs(str(tmp_path))
    assert (SECRET in json.dumps(row, ensure_ascii=False)) == save_text
    first, second = row["tool_calls"]
    assert (first["grade"], first["grade_confidence"], first["grade_checked_chars"]) == ("C", 0.91, 5) and "grade" not in second
    text = format_run(row, uses=[])
    assert "승인(사용자) · 등급 C(0.91)" in text and text.count("등급") == 1


# DA-014 정책으로 켜거나 잠글 수 있음 (config.toml 에 있는 키라서)
def test_policy_can_lock(tmp_path):
    path = tmp_path / "policy.toml"
    path.write_text('version = 1\n[fixed]\n"guard.classify.enabled" = true\n"guard.classify.base_url" = "http://127.0.0.1:1"\n', encoding="utf-8")
    assert isinstance(make_grade_checker(load_config(DEFAULT_CONFIG_PATH, policy_path=str(path))), MoaiGradeChecker)
