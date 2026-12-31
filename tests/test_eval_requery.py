#----------------------------------------------------------------------
# 재열람 · 조회/실행 시험 (DA-040) — 모델 서버 없이
#----------------------------------------------------------------------
import copy
import glob
import json
import os

import pytest

from da_app.config import PROJECT_ROOT, load_config
from da_app.eval import (DEFAULT_REGRESS_REQUERY, DOC_KEY_ARGS, Measure, adapt, call_rows, compare_runs, count_requery, format_compare,
                         format_markdown, requery_text, summarize, summarize_requery)
from da_core import ToolCallRecord

SIDE_EFFECTS = {"search_docs": "read", "get_document": "read", "read_document": "read", "mpower_read": "read", "mpower_save": "external",
                "create_document": "write", "bash": "write"}
HEAD = {"model": "m", "base_url": "http://127.0.0.1/v1", "commit": "abc", "dirty": False, "config": "c", "index": "i", "suite": "t",
        "label": "", "started": "2026-12-31T09:30:00", "repeat": 1, "status": "ok"}


def call(name:str, _agent:str="main", _ok:bool=True, _approval:str="none", _reason:str="", **args)->ToolCallRecord:
    return ToolCallRecord(name=name, agent=_agent, ok=_ok, approval=_approval, reason=_reason, args=args)


def rows_of(*records)->list[dict]:
    return call_rows(tool_calls=list(records), side_effects=SIDE_EFFECTS)


#----------------------------------------------------------------------
# SC-001 : 손으로 센 값과 견줌 (재열람, 조회, 실행, 막힘, 하위 에이전트)
#----------------------------------------------------------------------
D17 = {"doc_id": "d_17"}
CASES = [
    ("호출 없음", [], (0, 0, 0, 0, 0)),
    ("스펙의 예: 같은 문서 3번 + 검색 2번", [call("search_docs", query="가"), call("get_document", **D17), call("get_document", **D17),
                                  call("search_docs", query="가"), call("get_document", **D17)], (2, 5, 0, 0, 0)),
    ("다른 문서 둘", [call("get_document", **D17), call("get_document", doc_id="d_18")], (0, 2, 0, 0, 0)),
    ("이어 읽기는 재열람이 아님", [call("get_document", **D17), call("get_document", **D17, offset=8000), call("get_document", **D17, section_id=3)], (0, 3, 0, 0, 0)),
    ("위치 0 · 빈 값은 처음부터와 같음", [call("get_document", **D17), call("get_document", doc_id="[d_17]", offset=0, page=None)], (1, 2, 0, 0, 0)),
    ("실패한 뒤 다시 연 것은 첫 열람", [call("read_document", _ok=False, path="/가.md"), call("read_document", path="/가.md"),
                           call("read_document", path="'/가.md'")], (1, 3, 0, 0, 0)),
    ("하위 에이전트도 같은 문항이면 함께", [call("get_document", **D17), call("task"), call("get_document", _agent="researcher", **D17)], (1, 2, 0, 0, 1)),
    ("실행과 거절한 쓰기", [call("create_document", _approval="approved", file_name="a.md"), call("mpower_save"),
                      call("create_document", _ok=False, _approval="rejected_user", file_name="b.md")], (0, 0, 2, 1, 0)),
    ("막힌 열람은 연 것이 아님", [call("mpower_read", _ok=False, _reason="volume_rejected", file="m_1"), call("mpower_read", file="m_1"),
                        call("mpower_read", _ok=False, _reason="hook_denied", file="m_1")], (0, 1, 0, 2, 0)),
    ("bash 는 되풀이해도 재열람이 아님", [call("bash", command="ls"), call("bash", command="ls")], (0, 0, 2, 0, 0)),
]


@pytest.mark.parametrize("title, records, expected", CASES, ids=[case[0] for case in CASES])
def test_count(title, records, expected):
    assert tuple(count_requery(rows_of(*records)).values()) == expected


# 경로 · 검색어는 결과에 남지 않음
def test_no_text_is_kept():
    text = json.dumps(rows_of(call("read_document", path="/비밀/계약서.docx"), call("search_docs", query="임원 보수")), ensure_ascii=False)
    assert "계약서" not in text and "비밀" not in text and "보수" not in text and "read_document:" in text


# 도구 이름이나 인자 이름이 바뀌면 재열람이 늘 0 으로 보이므로, 실제 도구와 견줌
def test_doc_key_args_match_real_tools():
    from da_core import BlockContext
    from da_tool_document.read_block import ReadToolBlock
    from da_tool_mpower.block import MpowerToolBlock
    from da_tool_rag.block import RagToolBlock
    config = load_config()["tools"]
    tools:dict = {}
    for block, settings in [(RagToolBlock(), {}), (MpowerToolBlock(), {}), (ReadToolBlock(), config["read"])]:
        ports = {name: object() for name in block.info().ports + block.info().optional_ports}
        for tool in block.build_tools(BlockContext(ports=ports, settings=settings, groups=["all"])):
            tools[tool.name] = set(tool.args)
    for name, (doc_arg, place_args) in DOC_KEY_ARGS.items():
        assert {doc_arg, *place_args} == tools[name], name


#----------------------------------------------------------------------
# 요약 · 점수표
#----------------------------------------------------------------------
def _measure(reopens:list[int], name:str="tasks_read")->dict:
    items:list = []
    for number, reopen in enumerate(reopens):
        records = [call("get_document", **D17) for _ in range(reopen + 1)]
        items.append({"question": f'질문{number}', "ok": True, "tools": ["get_document"], "seconds": 1.0, "answer": "답", "calls": rows_of(*records)})
    rows = adapt(measure=Measure(name=name, script="x.py"), raw={"rows": items})
    return {"name": name, "status": "ok", "seconds": 1.0, "rows": rows, **summarize(rows)}


def _result(*measures)->dict:
    return {"schema": 1, "run": dict(HEAD), "measures": list(measures)}


def _without_requery(measure:dict)->dict:                    # 이 기능 전의 결과 모양
    old = copy.deepcopy(measure)
    del old["requery"]
    for row in old["rows"]:
        del row["calls"]
    return old


def test_summary_and_table():
    measure = _measure([0, 2, 5, 0])
    requery = measure["requery"]
    assert (requery["reopen_mean"], requery["reopen_max"], requery["reopen_items"], requery["items"]) == (1.75, 5, 2, 4)
    text = format_markdown(run_name="r", result=_result(measure))
    assert "| tasks_read | 1.8회 (최대 5) | 2/4 | 11 : 0 | 0 | 0 |" in text


# SC-004 : 칸이 없는 예전 결과
def test_old_result():
    old = _without_requery(_measure([1]))
    assert summarize_requery(old["rows"]) is None and "requery" not in summarize(old["rows"])
    assert requery_text(None) == "—"
    assert "재열람" not in format_markdown(run_name="r", result=_result(old))
    for before, after in [(old, old), (old, _measure([9])), (_measure([9]), old)]:
        compared = compare_runs(before=_result(before), after=_result(after))
        assert compared["failed"] is False and compared["rows"][0]["requery_regress"] is False
        format_compare(name_a="a", name_b="b", compared=compared)


def test_real_old_files_are_readable():
    paths = [path for path in glob.glob(os.path.join(PROJECT_ROOT, "report", "eval", "*.json")) if not path.endswith(".answers.json")]
    for path in paths:
        with open(path, encoding="utf-8") as f:
            result = json.load(f)
        format_markdown(run_name="r", result=result)
        format_compare(name_a="a", name_b="b", compared=compare_runs(before=result, after=result))


#----------------------------------------------------------------------
# 견주기
#----------------------------------------------------------------------
@pytest.mark.parametrize("before, after, is_regress", [
    ([0, 0, 1, 1], [2, 2, 3, 2], True), ([0, 0], [0, 1], True), ([0, 0, 0, 0, 0], [1, 1, 0, 0, 0], False), ([3, 3], [0, 0], False)])
def test_regress(before, after, is_regress):
    compared = compare_runs(before=_result(_measure(before)), after=_result(_measure(after)))
    row = compared["rows"][0]
    assert row["requery_regress"] is is_regress and compared["failed"] is is_regress
    assert row["regress"] is False                          # 정답률은 그대로
    assert ("▼" in format_compare(name_a="a", name_b="b", compared=compared)) is is_regress


def test_threshold_and_item_count():
    before, after = _result(_measure([0, 0])), _result(_measure([1, 1, 1]))
    assert compare_runs(before=before, after=after, regress_requery=1.5)["failed"] is False
    compared = compare_runs(before=before, after=after, regress_requery=1.0)
    assert compared["failed"] is True and any("문항이 다름" in warning for warning in compared["warnings"])
    assert load_config()["eval"]["regress_requery"] == DEFAULT_REGRESS_REQUERY


# eval compare 가 설정의 문턱을 쓰는지
def test_compare_command_uses_setting(tmp_path, monkeypatch, capsys):
    from types import SimpleNamespace

    from da_app import eval_cli
    for name, reopens in [("a", [0, 0]), ("b", [1, 1])]:
        with open(tmp_path / f'{name}.json', "w", encoding="utf-8") as f:
            json.dump(_result(_measure(reopens)), f)
    args = SimpleNamespace(action="compare", names=["a", "b"], json=False)
    assert eval_cli.run_eval(config={"eval": {"out_dir": str(tmp_path)}}, args=args, notify=print) == 1
    assert "0.0회 (최대 0) → 1.0회 (최대 1) ▼" in capsys.readouterr().out
    assert eval_cli.run_eval(config={"eval": {"out_dir": str(tmp_path), "regress_requery": 2}}, args=args, notify=print) == 0
