#----------------------------------------------------------------------
# 대량 열람 · 근무 시간 밖 확인 시험 (DA-036) — 가짜 모델 · 가짜 문서 도구 · 바꿀 수 있는 시계로
# - 실행 : .venv/bin/python -m pytest -q tests/test_read_volume.py
#----------------------------------------------------------------------
import json
import sqlite3
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from langchain_core.messages import AIMessage
from langchain_core.tools import tool

from da_adapters import JsonlRecorder, VolumeStore, read_runs
from da_agent import DocAgent, VolumeGuard, volume_question
from da_app import cli
from da_app.config import DEFAULT_CONFIG_PATH, load_config, volume_settings
from da_app.doctor import _volume_row
from da_app.history import filter_runs, format_list, format_run
from da_app.registry import load_blocks
from da_core import BlockInfo, ConfigError, Evidence, RunScope, ToolBlock, ToolSpec, WorkHours, current_scope
from da_tool_document.read_block import ReadToolBlock
from da_tool_mpower.block import MpowerToolBlock
from da_tool_rag.block import RagToolBlock
from fakes import call, scripted
from test_policy import setup  # noqa: F401

KST = timezone(timedelta(hours=9))
WEEKDAY = datetime(2027, 1, 6, 10, 0, tzinfo=KST)               # 수요일 10:00
HOLIDAYS = load_config(DEFAULT_CONFIG_PATH)["guard"]["volume"]["holidays_dir"]
HOURS = {"work_hours": "08:00-20:00", "work_days": "월-금", "holidays_dir": HOLIDAYS}


# 여는 도구와 찾는 도구만 있는 블록
class ReadBlock(ToolBlock):
    opened:list = []

    def info(self):
        return BlockInfo(name="docs", tools=[ToolSpec(name="get_document"), ToolSpec(name="search_docs")])

    def document_key(self, tool_name, args):
        return args["doc_id"]

    def build_tools(self, context):
        opened = self.opened

        @tool
        async def get_document(doc_id:str, offset:int=0)->str:
            """열기"""
            if doc_id.startswith("bad"):
                return "오류: 없는 문서"
            opened.append(doc_id)
            current_scope().add_evidence(Evidence(doc_id=doc_id, title=f'비밀제목{doc_id}'))
            return "문서 글"

        @tool
        async def search_docs(query:str)->str:
            """찾기"""
            current_scope().add_evidence(Evidence(doc_id="d4", title="넷째 규정"))
            return "조각"
        return [get_document, search_docs]


#----------------------------------------------------------------------
# 문턱 3 인 에이전트 -out: go(부를 것들…, answer=허락 여부) → 결과. go.asked = 물은 글들, go.clock = 바꿀 수 있는 시계
#----------------------------------------------------------------------
@pytest.fixture
def run(tmp_path):
    ReadBlock.opened.clear()
    notices, asked = [], []
    clock = SimpleNamespace(now=WEEKDAY)
    store = VolumeStore(folder=str(tmp_path / "logs"))

    async def go(*calls, answer=True, has_approver=True, limit=3, hours=None, allow_scheduled=False, **settings):
        volume = VolumeGuard(store=store, daily_reads=limit, count_tools=["get_document"], work_hours=hours,
                             allow_scheduled_off_hours=allow_scheduled, now=lambda: clock.now)

        def approver(name, args, reason):
            asked.append(reason)
            go.opened_when_asked = list(ReadBlock.opened)
            return answer
        blocks = load_blocks(tools_config={"enabled": ["docs"], "docs": {"block": "test_read_volume:ReadBlock"}}, ports={}, groups=[],
                             index_groups=[], notify=notices.append)
        go.model = scripted(*calls, AIMessage(content="끝"))
        agent = DocAgent(model=go.model, blocks=blocks, notify=notices.append, approver=approver if has_approver else None, volume=volume,
                         settings={"max_model_calls": 20, "max_tool_calls": 20, "time_budget_sec": 20, **settings})
        result = await agent.ask("문서를 모두 열어줘")
        assert result.status == "ok", result.error
        return result
    go.notices, go.asked, go.clock, go.store = notices, asked, clock, store
    return go


# 한 번에 한 문서씩 / 한 번에 모두
def one_by_one(*names):
    return [call("get_document", doc_id=name) for name in names]


def at_once(*names):
    return [AIMessage(content="", tool_calls=[{"name": "get_document", "args": {"doc_id": name}, "id": f'b_{no}_{name}'} for no, name in enumerate(names)])]


FIVE = ["d1", "d2", "d3", "d4", "d5"]


#######################################################################################################
# 1. 하루 문턱
#######################################################################################################
@pytest.mark.parametrize("make", [one_by_one, at_once])
@pytest.mark.parametrize("repeat", range(5))
async def test_asks_once_before_fourth_and_stops(run, make, repeat):
    result = await run(*make(*FIVE), answer=False)
    assert run.asked == ["[열람 확인] 오늘 열람 4건 (문턱 3건) — 계속 읽을까요?"]
    assert sorted(ReadBlock.opened) == ["d1", "d2", "d3"] and "d4" not in run.opened_when_asked
    refused = [record for record in result.tool_calls if not record.ok]
    assert len(refused) == 2 and refused[0].approval == "rejected_user"
    assert refused[0].volume == {"reason": "daily", "count": 4, "limit": 3, "at": WEEKDAY.isoformat(), "decision": "rejected_user"}
    assert refused[1].reason == "volume_rejected" and refused[1].volume == {}
    assert "열람 확인을 받지 못해 더 읽지 않습니다" in " ".join(str(message.content) for message in run.model.seen[-1]["messages"])
    assert run.store.summary(day="2027-01-06")[0] == 3                                     # 열지 않은 문서는 세지 않음


@pytest.mark.parametrize("make", [one_by_one, at_once])
async def test_approved_question_is_not_asked_again(run, make):
    result = await run(*make(*FIVE))
    assert len(run.asked) == 1 and sorted(ReadBlock.opened) == FIVE
    asked = [record for record in result.tool_calls if record.volume != {}]
    assert len(asked) == 1 and (asked[0].approval, asked[0].volume["decision"], asked[0].args["doc_id"]) == ("approved", "approved", "d4")
    await run(*one_by_one("d6", "d7"))                                                      # 다음 질문은 다시 한 번
    assert len(run.asked) == 2 and "오늘 열람 6건" in run.asked[1]


async def test_no_approver_is_refused(run):
    result = await run(*one_by_one(*FIVE), has_approver=False, read_only=True)
    assert run.asked == [] and ReadBlock.opened == ["d1", "d2", "d3"]
    assert (result.tool_calls[3].approval, result.tool_calls[3].volume["decision"]) == ("rejected_no_approver", "rejected_no_approver")


# 같은 문서 · 이어 읽기 · 실패한 열기는 세지 않음, 찾기만 하는 도구는 상관없음
async def test_what_is_counted(run):
    calls = [call("get_document", doc_id="d1"), call("get_document", doc_id="d1", offset=100), call("get_document", doc_id="bad1"),
             call("get_document", doc_id="bad2"), call("search_docs", query="a"), call("get_document", doc_id="d2"), call("get_document", doc_id="d3")]
    result = await run(*calls)
    assert run.asked == [] and run.store.summary(day="2027-01-06")[0] == 3
    assert all("volume" not in row for row in result.model_dump()["tool_calls"])
    await run(*one_by_one("d1", "d2"))                                                      # 이미 연 문서는 다음 질문에서도 묻지 않음
    assert run.asked == []


async def test_card_has_title_and_new_day_starts_over(run):
    await run(*one_by_one("d1", "d2", "d3"), call("search_docs", query="a"), *one_by_one("d4"))
    assert run.asked == ["[열람 확인] 오늘 열람 4건 (문턱 3건) — 계속 읽을까요? (이번 문서: 넷째 규정)"]
    run.clock.now = WEEKDAY + timedelta(days=1)
    await run(*one_by_one("d5"))
    assert len(run.asked) == 1 and run.store.summary(day="2027-01-07")[0] == 1


# 하위 에이전트가 연 문서도 셈 => 묻는 것은 주 에이전트의 승인 길
@pytest.mark.parametrize("answer", [True, False])
async def test_subagent(run, answer):
    task = call("task", description="조사", subagent_type="researcher")
    result = await run(task, *one_by_one(*FIVE), AIMessage(content="조사 끝"), answer=answer, subagents=["researcher"])
    assert len(run.asked) == 1 and len(ReadBlock.opened) == (5 if answer else 3) and result.answer == "끝"


# 하위 에이전트 둘이 함께 멈춤 => 카드는 한 번, 둘 다 이어짐
@pytest.mark.parametrize("answer", [True, False])
async def test_two_subagents_stop_together(run, answer):
    both = AIMessage(content="", tool_calls=[{"name": "task", "args": {"description": f'조사{no}', "subagent_type": "researcher"}, "id": f't{no}'} for no in range(2)])

    def next_step(messages):                              # 하위 에이전트 : 처음이면 문서 하나 열기, 그 뒤 끝냄
        texts = [str(message.content) for message in messages]
        for no in range(2):
            if any(f'조사{no}' in text for text in texts) and len(messages) <= 2:
                return AIMessage(content="", tool_calls=[{"name": "get_document", "args": {"doc_id": f's{no}'}, "id": f'sub{no}'}])
        return AIMessage(content="끝")
    result = await run(*one_by_one("d1", "d2", "d3"), both, *[next_step] * 6, answer=answer, subagents=["researcher"])
    assert len(run.asked) == 1 and len(ReadBlock.opened) == (5 if answer else 3) and result.answer == "끝"


# 셀 수 없으면 묻는 쪽으로, 문턱이 0 이면 묻지 않음
async def test_count_failure_asks(run, monkeypatch):
    def broken(**args):
        raise sqlite3.OperationalError("database is locked")
    monkeypatch.setattr(run.store, "look", broken)
    result = await run(*one_by_one("d1", "d2"), answer=False)
    assert run.asked == ["[열람 확인] 오늘 연 문서 수를 확인하지 못함 — 계속 읽을까요?"] and ReadBlock.opened == []
    assert result.tool_calls[0].volume["reason"] == "count_failed"
    run.asked.clear()
    await run(*one_by_one(*FIVE), limit=0)
    assert run.asked == [] and len(ReadBlock.opened) == 5


#######################################################################################################
# 2. 근무 시간
#######################################################################################################
@pytest.mark.parametrize("now, is_off", [(datetime(2027, 1, 9, 2, 14, tzinfo=KST), True), (datetime(2027, 2, 8, 10, 0, tzinfo=KST), True),
                                         (datetime(2027, 1, 6, 21, 0, tzinfo=KST), True), (WEEKDAY, False)])
async def test_off_hours(run, now, is_off):
    run.clock.now = now
    result = await run(*one_by_one("d1", "d2"), hours=WorkHours(**HOURS), answer=False)
    assert len(run.asked) == (1 if is_off else 0) and len(ReadBlock.opened) == (0 if is_off else 2)
    if now.weekday() == 5:
        assert run.asked == ["[열람 확인] 근무 시간 밖 (토 02:14) 문서 열람 — 계속 읽을까요?"]
        assert result.tool_calls[0].volume["reason"] == "off_hours"


# 예약 실행의 예외 => 시간은 넘어가도 하루 수는 그대로
async def test_scheduled_exception(run):
    run.clock.now = datetime(2027, 1, 9, 2, 14, tzinfo=KST)
    options = {"hours": WorkHours(**HOURS), "has_approver": False, "read_only": True}
    await run(*one_by_one("d1"), **options)
    assert ReadBlock.opened == []
    await run(*one_by_one(*FIVE), allow_scheduled=True, **options)
    assert ReadBlock.opened == ["d1", "d2", "d3"]
    ReadBlock.opened.clear()
    await run(*one_by_one("d1"), hours=WorkHours(**HOURS), allow_scheduled=True, answer=False)       # 예약이 아니면 예외 없음
    assert ReadBlock.opened == []


def test_work_hours_edges(tmp_path):
    hours = WorkHours(work_hours="08:00-20:00", work_days="월,수-금")
    assert [hours.is_off(datetime(2027, 1, 6, hour, minute)) for hour, minute in [(7, 59), (8, 0), (19, 59), (20, 0)]] == [True, False, False, True]
    assert hours.is_off(datetime(2027, 1, 5, 10, 0)) and not hours.is_off(datetime(2027, 2, 8, 10, 0))     # 화요일은 쉼, 표를 보지 않으면 설날도 월요일
    (tmp_path / "2027.toml").write_text("깨짐", encoding="utf-8")
    with pytest.raises(ValueError, match="휴일 표"):
        WorkHours(work_hours="08:00-20:00", holidays_dir=str(tmp_path)).is_off(datetime(2027, 1, 6, 10, 0))


#######################################################################################################
# 3. 저장소 · 문서 가리키기
#######################################################################################################
# SC-004 : 두 프로세스가 동시에 100건 => 정확히 100
def test_two_processes(tmp_path):
    code = ("import sys; from da_adapters import VolumeStore; store = VolumeStore(folder=sys.argv[1]);\n"
            "for no in range(int(sys.argv[2]), 100, 2): store.add(day='2027-01-06', doc_hash=str(no), at='t', run_id='r'); store.add(day='2027-01-06', doc_hash='0', at='t', run_id='r')")
    for repeat in range(3):
        folder = str(tmp_path / str(repeat))
        workers = [subprocess.Popen([sys.executable, "-c", code, folder, str(start)]) for start in [0, 1]]
        assert [worker.wait(timeout=60) for worker in workers] == [0, 0]
        assert VolumeStore(folder=folder).summary(day="2027-01-06") == (100, "t")


def test_document_keys(tmp_path):
    assert RagToolBlock().document_key("get_document", {"doc_id": " [d_1] ", "offset": 5}) == "d_1"
    assert RagToolBlock().document_key("get_document", {"doc_id": "f_1"}) == ""
    assert MpowerToolBlock().document_key("mpower_read", {"file": "[m_1]", "offset": 3}) == "m_1" and MpowerToolBlock().document_key("mpower_search", {"file": "m_1"}) == ""
    block = ReadToolBlock()
    for located, key in [(SimpleNamespace(error="", candidates=[], canonical="/a/b.md"), "/a/b.md"), (SimpleNamespace(error="없음", candidates=[], canonical=""), ""),
                         (SimpleNamespace(error="", candidates=["a", "b"], canonical=""), "")]:
        block._locate = lambda path_text, located=located: located
        assert block.document_key("read_document", {"path": "b.md"}) == key


def test_question_shows_both_reasons():
    note = {"reason": "off_hours", "count": 51, "limit": 50, "at": "2027-01-09T02:14:05+09:00"}
    assert volume_question(note) == "[열람 확인] 근무 시간 밖 (토 02:14) 문서 열람 · 오늘 열람 51건 (문턱 50건) — 계속 읽을까요?"


#######################################################################################################
# 4. 설정 · 정책 · 화면 · 기록
#######################################################################################################
def test_default_is_off(setup):
    settings = volume_settings(load_config(setup()))
    assert settings["enabled"] is False and settings["daily_reads"] == 50 and settings["hours"] is None and volume_settings({})["enabled"] is False


@pytest.mark.parametrize("line, key", [("daily_reads = -1", "daily_reads"), ("daily_reads = true", "daily_reads"), ('work_hours = "25:00-08:00"', "work_hours"),
                                       ('work_hours = "20:00-08:00"', "work_hours"), ('work_hours = "아침"', "work_hours"), ('enabled = "yes"', "enabled"),
                                       ('work_hours = "08:00-20:00"\nwork_days = "월-쉼"', "work_days"), ('count_tools = ["bash"]', "count_tools"), ("work_days = 5", "work_days")])
def test_wrong_settings(setup, line, key):
    with pytest.raises(ConfigError, match=rf"\[guard.volume\]\.{key}"):
        volume_settings(load_config(setup(local=f'[guard.volume]\n{line}\n')))


def test_policy_and_doctor(setup, tmp_path):
    path = setup(local='[guard.volume]\nenabled = false\ndaily_reads = 1000\n',
                 policy='[fixed]\n"guard.volume.enabled" = true\n"guard.volume.daily_reads" = 50\n"guard.volume.work_hours" = "08:00-20:00"\n')
    config = load_config(path)
    config["trace"]["dir"] = str(tmp_path / "logs")
    app = SimpleNamespace(config=config)
    assert _volume_row(app)["detail"] == "켜짐 · 하루 50건 · 근무 08:00-20:00 월-금 · 오늘 0건 (아직 센 적 없음) · 관리자 정책으로 잠김"
    assert not (tmp_path / "logs").exists()
    VolumeStore(folder=config["trace"]["dir"]).add(day=datetime.now().date().isoformat(), doc_hash="a", at="2027-01-06T10:00:00+09:00", run_id="r")
    assert "오늘 1건 (2027-01-06 10:00 부터 셈)" in _volume_row(app)["detail"]
    (tmp_path / "logs" / "read_volume.sqlite").write_bytes(b"broken" * 1000)
    row = _volume_row(app)
    assert not row["ok"] and "읽지 못함" in row["detail"]


def test_terminal_card(monkeypatch, capsys):
    monkeypatch.setattr(cli, "_read_yes", lambda prompt: True)
    cli._ask_approval("get_document", {"doc_id": "d_1"}, volume_question({"reason": "daily", "count": 51, "limit": 50, "at": ""}))
    lines = capsys.readouterr().err.strip().split("\n")
    assert lines[0] == "[열람 확인] 오늘 열람 51건 (문턱 50건) — 계속 읽을까요?" and "[승인 필요]" not in "".join(lines) and "d_1" in "".join(lines)


# SC-006 : 기록 · 집계 파일에 문서 이름이 없음, history --volume 로 거름
async def test_history(run, tmp_path):
    folder = tmp_path / "logs"
    recorder = JsonlRecorder(folder=str(folder))
    recorder.write(question="q", result=await run(*one_by_one("비밀1")))
    recorder.write(question="q", result=await run(*one_by_one("비밀2", "비밀3", "비밀4", "비밀5"), answer=False))
    rows, _ = read_runs(str(folder))
    assert len(rows) == 2
    [picked] = filter_runs(rows=rows, volume=True)
    assert "열람 4/3 거절" in format_run(picked, uses=[]) and "열람 확인을 받지 못해 실행 안 함" in format_run(picked, uses=[])
    assert "get_document✗거절 · 열람 4/3 거절" in format_list([picked]) and "get_document✗열람확인" in format_list([picked])
    calls_text = json.dumps([row["tool_calls"] for row in rows], ensure_ascii=False)
    assert "비밀" not in calls_text
    for path in folder.iterdir():
        if path.name.startswith("read_volume"):
            assert "비밀".encode() not in path.read_bytes()


def test_unknown_key_uses_arguments():
    from da_agent.guard import read_key

    class Broken(ToolBlock):
        def document_key(self, tool_name, args):
            raise OSError("끊김")
    assert "휴가.hwp" in read_key(block=Broken(), name="read_document", args={"path": "휴가.hwp"})


def test_nothing_pending_after_failed_open(tmp_path):
    guard, scope = VolumeGuard(store=VolumeStore(folder=str(tmp_path)), daily_reads=1, count_tools=["get_document"]), RunScope()
    assert guard.check(key="a", scope=scope) is None and len(scope.volume_pending) == 1
    guard.finish(key="a", scope=scope, is_ok=False)
    assert len(scope.volume_pending) == 0 and guard.check(key="b", scope=scope) is None and guard.check(key="c", scope=scope)["count"] == 2
