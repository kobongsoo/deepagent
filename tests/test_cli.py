#----------------------------------------------------------------------
# CLI 시험 — 종료 코드 · 출력 나누기 · 기록 (서버 없이)
#----------------------------------------------------------------------
import json
import os

import pytest

from da_adapters import JsonlRecorder
from da_app import cli
from da_tool_shell import find_isolator
from da_core import AgentResult, Evidence, ToolCallRecord

# 격리할 수 없는 운영체제에서는 bash 도구가 빠진다
BASH_TOOLS = ["bash"] if find_isolator()[0] is not None else []


def test_config_errors_exit_2(capsys):
    assert cli.main(["status", "--config", "/없는/config.toml"]) == 2
    assert cli.main(["status", "--db", "agentic_rag_sdp07"]) == 2
    captured = capsys.readouterr()
    assert captured.out == "" and "agentic_rag_sdp07" in captured.err


def test_tools_command_json(capsys):
    assert cli.main(["tools", "--json"]) == 0
    rows = json.loads(capsys.readouterr().out)
    # [bong][2027-01-01] image · audio 는 기본 켜짐이라 모델이 있는 컴퓨터에만 있음 (DA-045 · DA-049)
    names = [row["tool"] for row in rows if row["tool"] not in ["check_grade", "create_image", "create_audio"]]    # [bong][2026-12-23] 등급 검사를 켠 컴퓨터에만 있음 (DA-018)
    assert names == ["search_docs", "get_document", "index_documents"] + BASH_TOOLS + [
        "read_document", "create_document", "survey_documents"]      # [bong][2026-12-19] DA-004 · [2027-01-02] DA-053
    assert rows[2]["side_effect"] == "write"


def test_missing_path_exit_1(capsys):
    assert cli.main(["index", "/없는/폴더"]) == 1


def test_external_tracing_is_turned_off(monkeypatch):
    for name in cli.TRACING_VARIABLES:
        monkeypatch.setenv(name, "true")
    assert len(cli._disable_tracing({"trace": {}})) == 3
    assert all(os.environ[name] == "false" for name in cli.TRACING_VARIABLES)


@pytest.mark.parametrize("status, is_connection_error, code", [("ok", False, 0), ("degraded", False, 0), ("limit", False, 3),
                                                               ("error", False, 1), ("error", True, 2)])
def test_exit_codes(status, is_connection_error, code):
    assert cli._exit_code(AgentResult(status=status, is_connection_error=is_connection_error)) == code


def test_answer_goes_to_stdout_and_warnings_to_stderr(capsys):
    result = AgentResult(answer="답 [d_1]", evidence=[Evidence(doc_id="d_1", title="여비", page=3, section_path="제1조")],
                         bad_citations=["d_2"], citation_ok=False)
    cli._print_answer(result=result, as_json=False)
    captured = capsys.readouterr()
    assert "답 [d_1]" in captured.out and "3쪽 제1조" in captured.out
    assert "d_2" in captured.err and "d_2" not in captured.out


def test_recorder_hides_text_by_default(tmp_path):
    result = AgentResult(answer="비밀 답", tool_calls=[ToolCallRecord(name="search_docs", args={"query": "비밀 질의"})])
    JsonlRecorder(folder=str(tmp_path)).write(question="비밀 질문", result=result)
    text = next(tmp_path.glob("runs-*.jsonl")).read_text(encoding="utf-8")
    assert "비밀" not in text and json.loads(text)["tool_calls"][0]["args"] == ["query"]
    JsonlRecorder(folder=str(tmp_path), save_text=True).write(question="비밀 질문", result=result)
    assert "비밀 질문" in next(tmp_path.glob("runs-*.jsonl")).read_text(encoding="utf-8")


# [bong][2026-12-25] 인용한 근거에 없는 값 => 답과 떨어진 자리(stderr)에 (DA-022)
def test_content_mismatch_goes_to_stderr(capsys):
    cli._print_answer(result=AgentResult(answer="1박 12만원 [d_1]", citation_content=False, content_mismatches=["12만원"]), as_json=False)
    captured = capsys.readouterr()
    assert captured.out == "1박 12만원 [d_1]\n"
    assert captured.err == "[주의] 인용한 근거에서 찾지 못한 값: 12만원 — 계산한 값이 아니라면 원문을 확인하세요\n"
