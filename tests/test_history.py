#----------------------------------------------------------------------
# 실행 기록 다시 보기 시험 (DA-008)
# - 가짜 기록 3일치(예전 판 2일 + 새 판 1일, 깨진 줄 1개)와 문서중앙화 열람 기록 1줄로
#----------------------------------------------------------------------
import json
import os
import stat
import time

import pytest

from da_adapters import JsonlRecorder, read_mpower_uses, read_runs
from da_app.cli import main
from da_app.history import call_approval, filter_runs, find_run, format_list, format_run, run_schema
from da_core import RUN_SCHEMA_VERSION, AgentResult, ToolCallRecord


#----------------------------------------------------------------------
# 가짜 기록 만들기
#----------------------------------------------------------------------
def _old_row(run_id:str, time_text:str, tools:list[str], status:str="ok")->dict:
    # 이 기능 전의 줄 : schema · approval 칸이 없음
    calls = [{"name": name, "agent": "main", "args": ["query"], "ok": True, "elapsed_sec": 0.5, "result_chars": 10}
             for name in tools]                                        # 도구 이름마다 호출 기록 하나
    return {"status": status, "error": None, "evidence": [], "citation_ok": None, "bad_citations": [], "degraded": [],
            "tool_calls": calls, "model_calls": 2, "tokens": {"input": 10, "output": 5}, "elapsed_sec": 3.0,
            "session_id": "s", "run_id": run_id, "time": time_text, "question_chars": 7, "answer_chars": 20}


def _new_row(run_id:str, time_text:str, calls:list[dict], status:str="ok", evidence:list|None=None,
             citation_ok:bool|None=None)->dict:
    row = _old_row(run_id=run_id, time_text=time_text, tools=[], status=status)
    row["schema"] = 1
    row["tool_calls"] = calls
    row["evidence"] = evidence or []
    row["citation_ok"] = citation_ok
    return row


def _call(name:str, approval:str="none", ok:bool=True, agent:str="main")->dict:
    return {"name": name, "agent": agent, "args": ["content", "file_name"], "ok": ok, "elapsed_sec": 0.8,
            "result_chars": 100, "approval": approval}


def _write_lines(path, rows:list, broken_line:str=""):
    with open(path, "w", encoding="utf-8") as f:
        for row in rows:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
        if broken_line:
            f.write(broken_line + "\n")


@pytest.fixture
def logs(tmp_path):
    folder = tmp_path / "logs"
    folder.mkdir()
    _write_lines(folder / "runs-20261218.jsonl", [_old_row("aaaa1111", "2026-12-18T09:00:00+09:00", ["search_docs"]),
                                                   _old_row("aaaa2222", "2026-12-18T10:00:00+09:00", [], status="error")])
    _write_lines(folder / "runs-20261219.jsonl", [_old_row("bbbb1111", "2026-12-19T09:00:00+09:00",
                                                           ["search_docs", "create_document"])],
                 broken_line='{"status": "ok", "run_')                 # 쓰다가 꺼진 줄
    evidence = [{"doc_id": "d_12", "title": "출장 규정", "section_path": "", "page": None},
                {"doc_id": "m_5", "title": "인사 안내", "section_path": "", "page": None}]
    _write_lines(folder / "runs-20261220.jsonl", [
        _new_row("3f2a0001", "2026-12-20T14:02:11+09:00",
                 [_call("search_docs"), _call("get_document", agent="researcher"),
                  _call("create_document", approval="rejected_user", ok=False)],
                 evidence=evidence, citation_ok=True),
        _new_row("3f2b0002", "2026-12-20T15:00:00+09:00", [_call("create_document", approval="rejected_no_approver", ok=False)]),
        _new_row("cccc0003", "2026-12-20T16:00:00+09:00", [_call("create_document", approval="approved")], status="degraded"),
    ])
    _write_lines(folder / "mpower-used-202612.jsonl",
                 [{"time": "2026-12-20T14:02:05+09:00", "run_id": "3f2a0001", "action": "읽기",
                   "files": [{"doc_id": "8812", "name": "안내.docx", "folder": "인사"}]},
                  {"time": "2026-12-20T16:00:00+09:00", "run_id": "other", "action": "찾기", "files": []}])
    return folder


#######################################################################################################
# 기록 쓰기 : 판 번호 · 승인 칸 · 파일 권한 (FR-002, SC-005)
#######################################################################################################
def test_new_row_has_schema_and_approval(tmp_path):
    record = ToolCallRecord(name="search_docs")
    assert record.approval == "none"
    result = AgentResult(run_id="r1", answer="비밀 답",
                         tool_calls=[ToolCallRecord(name="create_document", args={"file_name": "비밀.docx"},
                                                    ok=False, approval="rejected_user")])
    JsonlRecorder(folder=str(tmp_path)).write(question="비밀 질문", result=result)
    files = os.listdir(tmp_path)
    text = open(tmp_path / files[0], encoding="utf-8").read()
    row = json.loads(text)
    assert row["schema"] == RUN_SCHEMA_VERSION == 1
    assert row["tool_calls"][0]["approval"] == "rejected_user"
    assert row["tool_calls"][0]["args"] == ["file_name"]               # 값은 빼고 이름만
    assert "비밀" not in text                                          # 질문 · 답 · 인자 값 글이 없음
    assert os.name == "nt" or stat.S_IMODE(os.stat(tmp_path / files[0]).st_mode) == 0o600  # 새 파일은 본인만


@pytest.mark.skipif(os.name == "nt", reason="윈도우는 사용자 폴더의 권한을 따름")
def test_existing_file_permission_is_kept(tmp_path):
    path = tmp_path / f'runs-{time.strftime("%Y%m%d")}.jsonl'
    path.write_text("", encoding="utf-8")
    os.chmod(path, 0o644)
    JsonlRecorder(folder=str(tmp_path)).write(question="q", result=AgentResult(answer="a"))
    assert stat.S_IMODE(os.stat(path).st_mode) == 0o644                 # 이미 있던 파일의 권한은 바꾸지 않음


#######################################################################################################
# 읽기 : 깨진 줄 · 예전 판 (SC-004)
#######################################################################################################
def test_read_runs_skips_broken_and_keeps_rows_as_is(logs):
    rows, broken = read_runs(str(logs))
    assert (len(rows), broken) == (6, 1)
    assert [row["run_id"] for row in rows][:3] == ["aaaa1111", "aaaa2222", "bbbb1111"]     # 파일 · 줄 순서
    assert "schema" not in rows[0] and "approval" not in rows[0]["tool_calls"][0]           # 줄을 고치지 않음 (FR-008)
    assert run_schema(rows[0]) == 0 and run_schema(rows[3]) == 1
    assert call_approval(rows[0]["tool_calls"][0]) == "unknown"
    uses, broken_uses = read_mpower_uses(str(logs))
    assert (len(uses), broken_uses) == (2, 0)


def test_read_runs_without_folder(tmp_path):
    assert read_runs(str(tmp_path / "없음")) == ([], 0)


def test_reading_does_not_change_files(logs):
    before = {name: (logs / name).read_bytes() for name in os.listdir(logs)}
    rows, _ = read_runs(str(logs))
    format_list(filter_runs(rows, limit=0))
    format_run(rows[3], uses=read_mpower_uses(str(logs))[0])
    assert {name: (logs / name).read_bytes() for name in os.listdir(logs)} == before     # FR-007


#######################################################################################################
# 실행 하나 찾기 · 보이기 (FR-003 · 005 · 006, SC-001)
#######################################################################################################
def test_find_run_one_many_none(logs):
    rows, _ = read_runs(str(logs))
    row, candidates = find_run(rows, "3f2a")
    assert row["run_id"] == "3f2a0001" and candidates == []
    row, candidates = find_run(rows, "3F2A0")                          # 대문자 · 긴 앞부분도 됨
    assert row["run_id"] == "3f2a0001"
    row, candidates = find_run(rows, "AAAA")
    assert row is None and [item["run_id"] for item in candidates] == ["aaaa1111", "aaaa2222"]
    assert find_run(rows, "zzzz") == (None, [])


def test_format_run_matches_row(logs):
    rows, _ = read_runs(str(logs))
    uses, _ = read_mpower_uses(str(logs))
    row, _ = find_run(rows, "3f2a")
    text = format_run(row, uses=uses)
    lines = text.split("\n")
    assert lines[0] == "12-20 14:02 · ok · 3.0초 · 질문 7자 (글은 저장 안 함)"
    # 도구 순서가 원래 줄과 같음, 하위 에이전트는 들여 씀, 거절은 '✗ 거절(사용자)'
    tool_lines = lines[2:5]                                            # 머리 두 줄 뒤가 도구 줄
    assert len(tool_lines) == 3
    assert "search_docs" in tool_lines[0] and "✓ 0.8초" in tool_lines[0]
    assert tool_lines[1].startswith(" 2   researcher") and "get_document" in tool_lines[1]
    assert "create_document" in tool_lines[2] and "✗ 거절(사용자)" in tool_lines[2]
    assert "근거 2개" in text and "d_12" in text and "m_5" in text and "인용 검사 통과" in text
    assert "문서중앙화 읽기 1건: 8812 폴더 '인사'" in text
    assert "찾기" not in text                                          # 다른 run_id 의 열람은 안 보임
    assert "질문:" not in text                                         # 글이 없으면 지어내지 않음


def test_format_run_rejection_kinds_and_old_rows(logs):
    rows, _ = read_runs(str(logs))
    no_approver, _ = find_run(rows, "3f2b")
    approved, _ = find_run(rows, "cccc")
    old, _ = find_run(rows, "bbbb")
    assert "✗ 거절(승인 불가 실행)" in format_run(no_approver, uses=[])
    assert "승인(사용자)" in format_run(approved, uses=[])
    old_text = format_run(old, uses=[])
    assert "기록 판 0" in old_text and old_text.count("승인 기록 없음") == 2


def test_format_run_shows_question_only_when_saved():
    row = _new_row("dddd", "2026-12-20T10:00:00+09:00", [])
    row["question"] = "숙박비 한도는?"
    assert "질문: 숙박비 한도는?" in format_run(row, uses=[])


#######################################################################################################
# 목록 · 거르기 (FR-004)
#######################################################################################################
@pytest.mark.parametrize("options, expected", [
    ({}, ["cccc0003", "3f2b0002", "3f2a0001", "bbbb1111", "aaaa2222", "aaaa1111"]),
    ({"tool": "create_document", "since": "2026-12-19"}, ["cccc0003", "3f2b0002", "3f2a0001", "bbbb1111"]),
    ({"status": "error"}, ["aaaa2222"]),
    ({"rejected": True}, ["3f2b0002", "3f2a0001"]),
    ({"since": "2026-12-20", "limit": 2}, ["cccc0003", "3f2b0002"]),
    ({"tool": "search_docs", "rejected": True}, ["3f2a0001"]),
])
def test_filter_runs(logs, options, expected):
    rows, _ = read_runs(str(logs))
    assert [row["run_id"] for row in filter_runs(rows, **options)] == expected


def test_format_list_marks(logs):
    rows, _ = read_runs(str(logs))
    text = format_list(filter_runs(rows, since="2026-12-20"))
    assert text.split("\n")[2] == "12-20 14:02  ok       3도구   3f2a0001  search_docs · get_document · create_document✗거절"


#######################################################################################################
# CLI (종료 코드 · --json)
#######################################################################################################
@pytest.fixture
def cli(tmp_path, logs, monkeypatch, capsys):
    import da_app.cli as cli_module
    monkeypatch.setattr(cli_module, "load_config", lambda path: {"trace": {"dir": str(logs)}})

    def run(*argv):
        code = main(["history", *argv])
        captured = capsys.readouterr()
        return code, captured.out, captured.err
    return run


def test_cli_history_list_and_run(cli):
    code, out, err = cli()
    assert code == 0 and out.count("\n") == 6 and "깨진 줄 1개 건너뜀" in err
    code, out, err = cli("--run", "3f2a")
    assert code == 0 and "✗ 거절(사용자)" in out
    code, out, err = cli("--run", "aaaa")
    assert code == 1 and "2개입니다" in err and "aaaa1111" in err and "aaaa2222" in err
    assert cli("--run", "zzzz")[0] == 1
    assert cli("--run", "3f")[0] == 1                                  # 너무 짧음
    assert cli("--since", "12/20")[0] == 1
    code, out, err = cli("--status", "limit")
    assert code == 0 and "조건에 맞는 실행이 없습니다" in out


def test_cli_json_is_row_as_is(cli, logs):
    code, out, err = cli("--json", "--rejected")
    lines = out.strip().split("\n")
    original = [json.loads(line) for line in open(logs / "runs-20261220.jsonl", encoding="utf-8")]
    assert [json.loads(line) for line in lines] == [original[1], original[0]]   # 칸을 더하거나 빼지 않음
    code, out, err = cli("--json", "--run", "bbbb")
    assert json.loads(out) == json.loads(open(logs / "runs-20261219.jsonl", encoding="utf-8").readline())


def test_cli_without_logs(tmp_path, monkeypatch, capsys):
    import da_app.cli as cli_module
    monkeypatch.setattr(cli_module, "load_config", lambda path: {"trace": {"dir": str(tmp_path / "없음")}})
    assert main(["history"]) == 0
    assert f'기록이 없습니다 ([trace].dir = {tmp_path / "없음"})' in capsys.readouterr().out


#######################################################################################################
# 속도 : 30일치 3,000줄 (SC-003)
#######################################################################################################
def test_history_speed_3000_rows(tmp_path):
    folder = tmp_path / "logs"
    folder.mkdir()
    for day in range(30):
        rows = [_new_row(f'{day:02d}{number:04d}', f'2026-11-{day + 1:02d}T10:00:00+09:00',
                         [_call("search_docs"), _call("create_document", approval="approved")])
                for number in range(100)]                              # 하루 100줄
        _write_lines(folder / f'runs-202611{day + 1:02d}.jsonl', rows)
    start_time = time.perf_counter()
    rows, _ = read_runs(str(folder))
    text = format_list(filter_runs(rows, tool="create_document"))
    elapsed = time.perf_counter() - start_time
    assert len(rows) == 3000 and text.count("\n") == 19
    assert elapsed < 1.0, f'{elapsed:.2f}초'


#----------------------------------------------------------------------
# 장부 : 허락 하나는 호출 하나에만 붙음 (같은 호출 두 번이면 차례로)
#----------------------------------------------------------------------
def test_scope_approval_is_taken_once():
    from da_core import RunScope
    scope = RunScope()
    scope.note_approved(name="save_note", args={"text": "a"})
    assert scope.take_approval(name="save_note", args={"text": "b"}) == "none"       # 인자가 다르면 다른 호출
    assert scope.take_approval(name="save_note", args={"text": "a"}) == "approved"
    assert scope.take_approval(name="save_note", args={"text": "a"}) == "none"       # 한 번 꺼내면 끝


#----------------------------------------------------------------------
# 판 1 의 칸 정의 (사용설명서 부록과 같아야 함, DA-008 US3)
# => 칸을 빼거나 뜻을 바꾸면 RUN_SCHEMA_VERSION 을 올리고 이 목록과 부록을 함께 고친다
#----------------------------------------------------------------------
RUN_FIELDS_V1 = {"schema", "run_id", "session_id", "time", "status", "error", "is_connection_error", "elapsed_sec",
                 "question_chars", "answer_chars", "evidence", "citation_ok", "bad_citations", "degraded", "tool_calls",
                 "model_calls", "tokens", "citation_content", "content_checked"}           # [bong][2026-12-25] 끝의 두 칸을 더함 (DA-022)
TOOL_CALL_FIELDS_V1 = {"name", "agent", "args", "ok", "elapsed_sec", "result_chars", "approval"}


def test_schema_v1_fields(tmp_path):
    result = AgentResult(run_id="r", tool_calls=[ToolCallRecord(name="search_docs", args={"query": "x"})])
    JsonlRecorder(folder=str(tmp_path)).write(question="q", result=result)
    row = json.loads(open(tmp_path / os.listdir(tmp_path)[0], encoding="utf-8").readline())
    assert set(row) == RUN_FIELDS_V1                                   # save_text=false 의 칸 (답 · 질문 없음)
    assert set(row["tool_calls"][0]) == TOOL_CALL_FIELDS_V1
    assert row["schema"] == RUN_SCHEMA_VERSION == 1


#----------------------------------------------------------------------
# [bong][2026-12-21] 예약 실행 기록 : schedule_id 칸 (있을 때만) · history --schedule (DA-011)
#----------------------------------------------------------------------
def test_schedule_id_written_and_filtered(tmp_path):
    recorder = JsonlRecorder(folder=str(tmp_path))
    recorder.write(question="q", result=AgentResult(run_id="aaaa01"))
    recorder.write(question="q", result=AgentResult(run_id="bbbb02"), schedule_id="sch_01")
    rows, _ = read_runs(str(tmp_path))
    assert "schedule_id" not in rows[0] and rows[1]["schedule_id"] == "sch_01"
    assert [row["run_id"] for row in filter_runs(rows, schedule="sch_01")] == ["bbbb02"]
    assert "예약 sch_01" in format_run(rows[1], uses=[]) and "예약" not in format_run(rows[0], uses=[])


#----------------------------------------------------------------------
# [bong][2026-12-25] 인용 내용 검사 (DA-022) — 글 저장을 끄면 값은 남지 않음
#----------------------------------------------------------------------
@pytest.mark.parametrize("save_text", [False, True])
def test_content_check_is_recorded(tmp_path, save_text):
    result = AgentResult(run_id="r", answer="1박 12만원 [d_1]", citation_content=False, content_checked=3, content_mismatches=["12만원"])
    JsonlRecorder(folder=str(tmp_path), save_text=save_text).write(question="q", result=result)
    written = open(tmp_path / os.listdir(tmp_path)[0], encoding="utf-8").read()
    row = json.loads(written)
    assert (row["citation_content"], row["content_checked"]) == (False, 3)
    assert ("12만원" in written) is save_text and ("content_mismatches" in row) is save_text
    text = format_run(row, uses=[])
    assert "근거에서 찾지 못한 값이 있음 (값 3개를 견줌)" in text and ("12만원" in text) is save_text
    # 맞은 답 · 확인 안 한 답 · 칸이 없는 예전 기록
    assert "인용 내용 검사 통과 (값 3개)" in format_run({**row, "citation_content": True}, uses=[])
    old = {key: value for key, value in row.items() if not key.startswith("content") and key != "citation_content"}
    assert "내용 검사" not in format_run(old, uses=[]) and "내용 검사" not in format_run({**row, "citation_content": None}, uses=[])
