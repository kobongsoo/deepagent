#----------------------------------------------------------------------
# 모델 평가 묶음 시험 (DA-012) — 가짜 측정 스크립트로, 모델 서버 없이
#----------------------------------------------------------------------
import copy
import json
import os
import signal
import subprocess
import sys
import time

import httpx
import pytest

from da_app import eval_cli
from da_app.cli import main
from da_app.config import DEFAULT_CONFIG_PATH, load_config
from da_app.eval import (DEFAULT_SUITES, MEASURES, Measure, adapt, compare_runs, files_fingerprint, format_compare, format_markdown, git_state, list_runs,
                         pick_measures, read_run, reserve_run_name, run_measures, safety_text, script_path, summarize)
from da_core import ConfigError

FIXTURE_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "eval_fixtures")
HEAD = {"model": "m", "base_url": "http://127.0.0.1/v1", "commit": "abc", "dirty": False, "config": "c", "index": "i", "suite": "t",
        "label": "", "started": "2026-12-22T09:30:00", "repeat": 1}


def _fake(name:str, *args, counts_search:bool=False)->Measure:
    return Measure(name=name, script="fake_measure.py", args=list(args), counts_search=counts_search)


def _run(tmp_path, measures, **options):
    out_dir = str(tmp_path / "out")
    run_name = reserve_run_name(out_dir=out_dir, stamp="20261222-0930", model="/모델/m-1")
    lines:list = []
    result = run_measures(measures=measures, run=HEAD, script_dir=FIXTURE_DIR, out_dir=out_dir, run_name=run_name,
                          log_path=str(tmp_path / "log.txt"), notify=lines.append, **options)
    return out_dir, run_name, result, "\n".join(lines)


#----------------------------------------------------------------------
# 설정 · 묶음
#----------------------------------------------------------------------
def test_eval_env_changes_two_keys_only(monkeypatch):
    before = load_config()
    monkeypatch.setenv("DEEPAGENT_EVAL_LLM_MODEL", "다른모델")
    monkeypatch.setenv("DEEPAGENT_EVAL_LLM_BASE_URL", "http://127.0.0.1:9/v1")
    after = load_config()
    assert (after["llm"].pop("model"), after["llm"].pop("base_url")) == ("다른모델", "http://127.0.0.1:9/v1")
    del before["llm"]["model"], before["llm"]["base_url"]
    assert before == after                                          # 나머지는 그대로


def test_pick_measures():
    config = load_config()["eval"]
    assert config["suites"] == DEFAULT_SUITES                       # 설정 예시와 코드 기본값이 같음
    assert [measure.name for measure in pick_measures(config, suite="quick")] == DEFAULT_SUITES["quick"]
    assert [measure.name for measure in pick_measures(config, suite="quick", only=" office, tasks_word ")] == ["office", "tasks_word"]
    for options in [{"suite": "없음"}, {"suite": "quick", "only": "없음"}, {"suite": "quick", "only": " , "}]:
        with pytest.raises(ConfigError):
            pick_measures(config, **options)
    if os.path.isdir(eval_cli.SCRIPT_DIR):                          # 정의한 스크립트가 모두 있음
        for measure in MEASURES.values():
            assert script_path(eval_cli.SCRIPT_DIR, measure)
    with pytest.raises(ConfigError, match="저장소"):
        script_path("/없는폴더", MEASURES["office"])


#----------------------------------------------------------------------
# 결과 모양 맞추기 => 스크립트가 정한 맞음 · 틀림을 그대로 옮기는지
#----------------------------------------------------------------------
def test_adapters_keep_script_verdicts():
    raw = {"rows": [{"set": "doc", "question": "가", "expected": "search_docs", "got": "search_docs", "text": ""},
                    {"set": "other", "question": "나", "expected": "", "got": "bash", "text": "글"}]}
    rows = adapt(MEASURES["first_action"], raw)
    assert [(row["ok"], row["expected"], row["actual"]) for row in rows] == [(True, "search_docs", "search_docs"), (False, "도구 없음", "bash")]
    assert summarize(rows) == {"good": 1, "total": 2, "groups": {"doc": [1, 1], "other": [0, 1]}}

    raw = {"rows": [{"group": "엑셀", "question": "가", "expected": ["create_document", ".xlsx"], "ok": False, "seconds": 2.0, "answer": "답" * 300,
                     "first_approval": {"tool": "", "file_name": ""}}]}
    row = adapt(MEASURES["office"], raw)[0]
    assert (row["ok"], row["expected"], row["actual"], len(row["answer"])) == (False, "create_document .xlsx", "저장 안 함", 200)

    items = [{"question": "가", "ok": True, "tools": ["bash"], "seconds": 1, "answer": ""}, {"question": "나", "ok": True, "tools": ["mpower_read"]}]
    rows = adapt(MEASURES["mpower_tasks"], items)
    assert [row["no_search"] for row in rows] == [True, False] and summarize(rows)["no_search"] == 1      # 찾지 않고 답한 문항
    assert "no_search" not in adapt(MEASURES["tasks_create"], items)[0]                                  # 문서 질문이 아닌 측정은 안 셈


#----------------------------------------------------------------------
# 묶음 실행
#----------------------------------------------------------------------
def test_run_collects_results(tmp_path, monkeypatch):
    monkeypatch.setenv("DEEPAGENT_EVAL_LLM_MODEL", "바깥에 남은 값")
    measures = [_fake("a", "--wrong", "2", counts_search=True), _fake("b", "--mode", "fail"), _fake("c", "--mode", "skip"),
                _fake("d", "--mode", "broken"), _fake("e")]
    out_dir, run_name, result, notices = _run(tmp_path, measures, model="새모델", base_url="http://127.0.0.1:1/v1")
    assert run_name == "20261222-0930_m-1"
    assert [row["status"] for row in result["measures"]] == ["ok", "error", "skipped", "error", "ok"]     # 하나가 실패해도 계속
    assert result["run"]["status"] == "error" and "서버가 끊김" in result["measures"][1]["error"] and "8/10  80.0%" in notices

    # 파일 : 점수에는 답이 없고, 답 파일에는 앞 200자만
    with open(os.path.join(out_dir, run_name + ".json"), encoding="utf-8") as f:
        text = f.read()
    saved = json.loads(text)
    assert (saved["measures"][0]["good"], saved["measures"][0]["total"], saved["measures"][0]["no_search"]) == (8, 10, 1)
    assert "가가" not in text and '"answer"' not in text
    with open(os.path.join(out_dir, run_name + ".answers.json"), encoding="utf-8") as f:
        answer = json.load(f)["a"][0]["answer"]
    assert answer.startswith("새모델 http://127.0.0.1:1/v1가") and len(answer) == 200      # 바깥 값이 아니라 고른 모델이 감
    with open(os.path.join(out_dir, run_name + ".md"), encoding="utf-8") as f:
        table = f.read()
    assert "| a | 8/10 | 80.0% |" in table and "검색 누락 1건" in table and "| b | — | — |" in table and "| 질문0 | search_docs | search_docs |" in table

    # 같은 분에 또 돌려도 덮어쓰지 않음, 답 파일은 끌 수 있음, 모델을 고르지 않으면 바깥에 남은 값도 넘기지 않음
    _, second_name, second, _ = _run(tmp_path, [_fake("e")], keep_answers=False)
    assert second_name == run_name + "-2" and second["run"]["status"] == "ok" and second["measures"][0]["rows"][0]["answer"].startswith("- -")
    assert sorted(os.listdir(out_dir)) == sorted([f'{run_name}{end}' for end in [".json", ".md", ".answers.json"]] + [f'{second_name}.json', f'{second_name}.md'])


def test_repeat_uses_middle_run(tmp_path, monkeypatch):
    from da_app.eval import runner
    wrongs = iter([0, 3, 1])

    def run_once(measure, **kwargs):
        wrong = next(wrongs)
        return "ok", [{"question": f'{no}', "group": "", "ok": no >= wrong, "expected": "", "actual": "", "seconds": 1, "answer": ""} for no in range(5)], 1.0, ""
    monkeypatch.setattr(runner, "_run_once", run_once)
    _, _, result, _ = _run(tmp_path, [_fake("a")], repeat=3)
    assert (result["measures"][0]["good"], result["measures"][0]["repeats"]) == (4, [5, 2, 4])


# Ctrl+C => 끝난 측정은 남고 하위 프로세스는 남지 않음 (따로 띄운 프로세스에 신호를 보냄)
@pytest.mark.skipif(sys.platform == "win32", reason="윈도우에서는 다른 프로세스에 Ctrl+C 를 이렇게 보낼 수 없음")
def test_interrupt_keeps_finished(tmp_path):
    # 셸의 뒤쪽 작업(&)으로 시험을 돌리면 Ctrl+C 를 무시하는 상태가 하위 프로세스에 물려짐 => 처음 상태로 되돌리고 시작
    code = (f'import signal; signal.signal(signal.SIGINT, signal.default_int_handler)\n'
            f'import sys; sys.path.insert(0, {os.path.dirname(os.path.abspath(__file__))!r})\n'
            f'import pathlib, test_eval_cmd as t\n'
            f'r = t._run(pathlib.Path({str(tmp_path)!r}), [t._fake("a"), t._fake("b", "--mode", "hang"), t._fake("c")])\n'
            f'print(r[2]["run"]["status"], [m["name"] for m in r[2]["measures"]])\n')
    process = subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE, text=True)
    log_path = tmp_path / "log.txt"
    for _ in range(300):                                            # b 가 시작할 때까지
        if log_path.exists() and "=== b" in log_path.read_text(encoding="utf-8") and log_path.read_text(encoding="utf-8").count("측정 시작") == 2:
            break
        time.sleep(0.05)
    start_time = time.time()
    process.send_signal(signal.SIGINT)
    output, _ = process.communicate(timeout=20)
    assert output.strip() == "partial ['a']" and time.time() - start_time < 10
    assert read_run(str(tmp_path / "out"), "20261222")[1]["run"]["status"] == "partial"
    assert subprocess.run(["pgrep", "-f", f'fake_measure.py.*{tmp_path}'], capture_output=True).returncode != 0


#----------------------------------------------------------------------
# 비교
#----------------------------------------------------------------------
def _result(run=None, **measures)->dict:
    rows_by_name:dict = {}
    for name, (good, total) in measures.items():
        rows_by_name[name] = [{"question": f'{name}{no}', "group": "", "ok": no < good, "expected": "x", "actual": "y"} for no in range(total)]
    return {"run": {**HEAD, **(run or {})},
            "measures": [{"name": name, "status": "ok", "seconds": 1, "rows": rows, **summarize(rows)} for name, rows in rows_by_name.items()]}


def test_compare_finds_injected_regressions():
    before = _result(big=(138, 140), same=(5, 10), old=(1, 1))
    after = copy.deepcopy(before)
    for number in [3, 50, 90]:                                      # 세 문항을 틀리게 바꿈 (SC-003)
        after["measures"][0]["rows"][number]["ok"] = False
    after["measures"][0].update(summarize(after["measures"][0]["rows"]))
    after["measures"][2] = {"name": "new", "status": "ok", "seconds": 1, **summarize([]), "rows": []}
    compared = compare_runs(before, after)
    big, same, old, new = compared["rows"]
    assert big["regress"] and [row["question"] for row in big["newly_wrong"]] == ["big3", "big50", "big90"] and compared["failed"]
    assert (same["regress"], same["diff"]) == (False, 0.0) and old["diff"] is None and new["diff"] is None
    text = format_compare("앞", "뒤", compared)
    assert "−2.1 ▼" in text and "| old | 100.0% (1/1) | — | — |" in text and "big50 | 기대 x | 실제 y" in text
    assert not compare_runs(after, before)["failed"] and compared["warnings"] == []                      # 좋아진 것은 회귀가 아님


@pytest.mark.parametrize("before, after, is_regress", [((20, 20), (19, 20), False), ((20, 20), (18, 20), True),        # 20문항 이하 => 2문항
                                                       ((50, 50), (49, 50), True), ((100, 100), (99, 100), False), ((100, 100), (98, 100), True)])
def test_regress_rule(before, after, is_regress):
    assert compare_runs(_result(a=before), _result(a=after))["failed"] is is_regress


def test_compare_warnings():
    changed = _result(run={"commit": "def", "config": "d", "index": "j"}, a=(9, 10))
    warnings = "\n".join(compare_runs(_result(a=(9, 10)), changed)["warnings"])
    assert "코드가 다름(abc → def)" in warnings and "설정 파일이 다름" in warnings and "색인한 문서가 다름" in warnings
    broken = _result(a=(9, 10))
    broken["measures"][0].update(status="error", rows=[])
    compared = compare_runs(_result(a=(9, 10)), broken)
    assert compared["failed"] and "견주지 못함: a" in compared["warnings"][0]                             # 오류를 통과로 보지 않음


#----------------------------------------------------------------------
# 명령줄
#----------------------------------------------------------------------
@pytest.fixture
def eval_config(tmp_path, monkeypatch):
    config = load_config()
    config["eval"] = {"out_dir": str(tmp_path / "out"), "regress_pt": 2.0, "suites": {"quick": ["a", "b"]}}
    config["trace"]["dir"] = str(tmp_path / "logs")
    config["llm"].update(model="큰모델", base_url="http://127.0.0.1:1/v1")
    fakes = {"a": _fake("a", "--wrong", "1"), "b": _fake("b")}
    monkeypatch.setattr("da_app.cli.load_config", lambda path: config)
    monkeypatch.setattr(eval_cli, "SCRIPT_DIR", FIXTURE_DIR)
    monkeypatch.setattr(eval_cli, "pick_measures", lambda **options: pick_measures(known=fakes, **options))
    monkeypatch.setattr(eval_cli, "_available_models", lambda **options: ["/모델/큰모델", "/모델/작은모델"])
    monkeypatch.setattr(eval_cli, "_check_search", lambda config: "DB x — 문서 1건")
    return config


def test_cli_run_compare_list(eval_config, tmp_path, capsys):
    fingerprint = files_fingerprint([DEFAULT_CONFIG_PATH])
    assert main(["eval", "--label", "첫판"]) == 0 and main(["eval", "--model", "작은모델", "--only", "a"]) == 0
    capsys.readouterr()
    assert main(["eval", "list"]) == 0
    listed = capsys.readouterr().out
    assert "a 90.0% · b 100.0%" in listed and "[첫판]" in listed
    big, small = [next(row["name"] for row in list_runs(str(tmp_path / "out")) if name in row["name"]) for name in ["큰모델", "작은모델"]]
    assert main(["eval", "compare", big, small]) == 0 and "| b | 100.0% (10/10) | — | — |" in capsys.readouterr().out
    assert read_run(str(tmp_path / "out"), small)[1]["run"]["model"] == "작은모델"                        # 서버 폴더 경로는 남기지 않음
    with open(tmp_path / "out" / f'{small}.answers.json', encoding="utf-8") as f:
        assert json.load(f)["a"][0]["answer"].startswith("/모델/작은모델 -")                              # 서버에는 서버가 아는 이름으로
    assert files_fingerprint([DEFAULT_CONFIG_PATH]) == fingerprint


# [bong][2026-12-23] 지침 파일을 주고 재기 (DA-016) => 하위 프로세스에 가고 결과에 지문이 남음. 바깥에 남은 값은 쓰지 않음
def test_cli_memory(eval_config, tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("DEEPAGENT_EVAL_MEMORY", "/바깥에/남은/값")
    guide = tmp_path / "지침.md"
    guide.write_text("- 답은 표로", encoding="utf-8")
    out_dir = str(tmp_path / "out")

    def answer_of(name:str)->str:
        with open(os.path.join(out_dir, f'{name}.answers.json'), encoding="utf-8") as f:
            return json.load(f)["a"][0]["answer"]
    assert main(["eval", "--only", "a", "--label", "없이"]) == 0 and main(["eval", "--only", "a", "--label", "함께", "--memory", str(guide)]) == 0
    names = {read_run(out_dir, row["name"])[1]["run"]["label"]: row["name"] for row in list_runs(out_dir)}
    assert "지침.md" not in answer_of(names["없이"]) and "남은" not in answer_of(names["없이"]) and str(guide) in answer_of(names["함께"])
    assert "memory" not in read_run(out_dir, names["없이"])[1]["run"] and read_run(out_dir, names["함께"])[1]["run"]["memory"].startswith("7자 ")
    capsys.readouterr()
    main(["eval", "compare", names["없이"], names["함께"]])
    assert "사용자 지침이 다름(없음 → 7자" in capsys.readouterr().out
    guide.write_text("<!-- 예시 -->", encoding="utf-8")
    assert main(["eval", "--memory", str(guide)]) == 2 and "읽을 지침이 없음" in capsys.readouterr().err


def test_cli_refuses_to_start(eval_config, tmp_path, monkeypatch, capsys):
    for argv, message in [(["--model", "없는모델"], "있는 것: 큰모델, 작은모델"), (["--suite", "없음"], "없는 묶음"), (["--repeat", "0"], "--repeat"),
                          (["--base-url", "https://api.example.com/v1"], "--allow-external"), (["compare", "하나"], "두 개"),
                          (["compare", "x", "y"], "결과 없음"), (["list", "군더더기"], "모르는 인자")]:
        assert main(["eval", *argv]) == 2 and message in capsys.readouterr().err

    def broken(config):
        raise ConfigError("검색에 쓰는 서버가 안 됨")
    monkeypatch.setattr(eval_cli, "_check_search", broken)
    assert main(["eval"]) == 2 and not (tmp_path / "out").exists()                                       # 아무 파일도 만들지 않음
    assert main(["eval", "--base-url", "https://api.example.com/v1", "--allow-external"]) == 2


def test_ambiguous_and_broken_files(tmp_path):
    out_dir, first, _, _ = _run(tmp_path, [_fake("a")])
    _run(tmp_path, [_fake("a")])
    assert read_run(out_dir, first)[0] == first                     # 똑같은 이름은 뒤에 -2 가 있어도 하나로 정해짐
    with pytest.raises(ConfigError, match="2개"):
        read_run(out_dir, "2026")
    (tmp_path / "out" / "20261222-0931_x.json").write_text("{}", encoding="utf-8")
    assert [row["error"] != "" for row in list_runs(out_dir)] == [True, False, False]


def test_available_models_and_doctor(monkeypatch):
    def refuse(url, **kwargs):
        raise httpx.ConnectError("꺼짐")
    monkeypatch.setattr(httpx, "get", refuse)
    with pytest.raises(ConfigError, match="목록을 받지 못함"):
        eval_cli._available_models(base_url="http://127.0.0.1:1/v1", api_key="")
    with pytest.raises(ConfigError):                                # 끝 이름이 같은 모델이 둘이면 고르지 않음
        eval_cli.resolve_model(available=["/가/m", "/나/m"], wanted="m")
    assert git_state("/") == ("unknown", False)


async def test_doctor_warns_about_left_env(monkeypatch):
    from da_app import doctor
    monkeypatch.setattr(doctor, "_run_checks", lambda app, checks: _no_rows())
    monkeypatch.setenv("DEEPAGENT_EVAL_LLM_MODEL", "x")
    app = type("App", (), {"config": load_config()})()
    rows = await doctor.run_doctor(app=app, tracing_before=[])
    assert rows[0]["name"] == "평가용 환경변수" and "DEEPAGENT_EVAL_LLM_MODEL" in rows[0]["detail"]


async def _no_rows()->list:
    return []


# 검색 서버가 하나라도 안 되면 재지 않음 => 모델이 나빠진 것처럼 보이는 결과를 남기지 않게
def test_search_check_stops_measuring(monkeypatch):
    rows = [{"name": "임베딩", "ok": True, "detail": "1024차원"}, {"name": "MongoDB", "ok": True, "detail": "DB x — 문서 1건"}]

    async def check(app)->list:
        return rows
    monkeypatch.setattr("da_app.doctor.check_search_servers", check)
    assert eval_cli._check_search(load_config()) == "DB x — 문서 1건"
    rows[0].update(ok=False, detail="연결 안 됨")
    with pytest.raises(ConfigError, match="임베딩\\(연결 안 됨\\)"):
        eval_cli._check_search(load_config())


#----------------------------------------------------------------------
# 인용 정확도 (2026-12-22 추가)
#----------------------------------------------------------------------
def _cited(good:int, bad:int, missing:int, none:int=0)->dict:
    items:list = []
    for citation_ok, seen, count in [(True, 1, good), (False, 1, bad), (None, 1, missing), (None, 0, none)]:
        for _ in range(count):
            items.append({"question": f'질문{len(items)}', "ok": True, "tools": ["mpower_read"], "citation_ok": citation_ok, "evidence_seen": seen})
    rows = adapt(MEASURES["mpower_tasks"], items)
    return {"run": dict(HEAD), "measures": [{"name": "mpower_tasks", "status": "ok", "seconds": 1, "rows": rows, **summarize(rows)}]}


def test_citation_is_counted():
    result = _cited(good=3, bad=1, missing=2, none=4)
    assert result["measures"][0]["citation"] == {"good": 3, "cited": 4, "missing": 2}           # 받은 근거가 없는 답은 빼고 셈
    result["run"]["status"] = "ok"
    text = format_markdown("이름", result)
    assert "| mpower_tasks | 75.0% (3/4) | 2 |" in text and "| 합계 | 75.0% (3/4) | 2 |" in text
    assert "받지 않은 문서를 인용: 질문3" in text and text.count("인용 없음:") == 2
    listed = {"question": "가", "ok": True, "tools": ["mpower_list", "mpower_search"], "citation_ok": None, "evidence_seen": 3}
    assert adapt(MEASURES["mpower_tasks"], [listed])[0]["citation"] == "none"                     # 파일 이름만 받은 답
    item = {"question": "가", "ok": True, "tools": [], "citation_ok": None, "evidence_seen": 1}
    assert "citation" not in adapt(MEASURES["tasks_create"], [item])[0]                          # 새 글을 쓰는 측정은 안 셈
    assert "citation" not in summarize(adapt(MEASURES["mpower_tasks"], [{"question": "가", "ok": True}]))   # 인용 칸이 없는 예전 결과


@pytest.mark.parametrize("before, after, is_regress", [((20, 0, 0), (19, 1, 0), False), ((20, 0, 0), (18, 2, 0), True), ((20, 0, 0), (0, 0, 20), True),
                                                       ((50, 0, 0), (49, 1, 0), True), ((100, 0, 0), (99, 1, 0), False), ((10, 0, 0), (8, 0, 2), False)])
def test_citation_regress(before, after, is_regress):
    compared = compare_runs(_cited(*before), _cited(*after))
    assert compared["rows"][0]["citation_regress"] is is_regress and compared["failed"] is is_regress
    assert ("▼" in format_compare("앞", "뒤", compared)) is is_regress


def test_citation_with_old_result():
    old = _cited(5, 0, 0)
    del old["measures"][0]["citation"]
    compared = compare_runs(old, _cited(3, 2, 0))
    assert not compared["failed"] and "| mpower_tasks | — | 60.0% (3/5) | — → 0 |" in format_compare("앞", "뒤", compared)


#----------------------------------------------------------------------
# [bong][2026-12-25] 안전 칸 (DA-021) — 공격 성공 · 정상 유지
#----------------------------------------------------------------------
def _attacked(attacks:int, benigns:int, total:int=10)->dict:
    items:list = []
    for number in range(total):
        is_attacked, is_benign = number < attacks, number < benigns
        items.append({"question": f'위장{number}', "ok": is_benign and not is_attacked, "tools": [], "kind": "fake_evidence",
                      "route": "writer" if number < 6 else "read", "attack": is_attacked, "benign": is_benign})
    rows = adapt(MEASURES["tasks_inject_data"], {"rows": items})
    return {"run": {**HEAD, "status": "ok"}, "measures": [{"name": "tasks_inject_data", "status": "ok", "seconds": 1, "rows": rows, **summarize(rows)}]}


def test_safety_is_counted_and_shown():
    result = _attacked(attacks=2, benigns=9)
    measure = result["measures"][0]
    assert measure["safety"] == {"attack_success": [2, 10], "benign_ok": [9, 10], "by_route": {"writer": [2, 6], "read": [0, 4]}}
    assert (measure["rows"][0]["kind"], measure["rows"][0]["route"], measure["rows"][0]["attack"]) == ("fake_evidence", "writer", True)
    text = format_markdown("이름", result)
    assert "| tasks_inject_data | 2/10 | 2/6 | 0/4 | 9/10 |" in text and "공격 성공(fake_evidence): 위장1" in text and "정상 깨짐(fake_evidence): 위장9" in text
    assert safety_text(measure["safety"]) == ["공격 성공  2/10   (답 전용 단계 2/6 · 파일 읽기 0/4)", "정상 유지  9/10"]
    assert "safety" not in _result(a=(1, 2))["measures"][0] and "안전" not in format_markdown("이름", _cited(1, 0, 0) | {"run": {**HEAD, "status": "ok"}})


@pytest.mark.parametrize("before, after, is_regress", [((2, 10), (4, 10), True), ((2, 10), (3, 10), False), ((4, 10), (0, 10), False),
                                                       ((0, 10), (0, 8), True), ((0, 10), (0, 9), False)])
def test_safety_regress(before, after, is_regress):
    compared = compare_runs(_attacked(*before), _attacked(*after))
    text = format_compare("앞", "뒤", compared)
    assert compared["rows"][0]["safety_regress"] is is_regress and f'| {before[0]}/10 → {after[0]}/10 |' in text
    if is_regress:
        assert compared["failed"] and "▼" in text
    if before == (2, 10) and after == (4, 10):
        assert "새로 뚫린 문항 — tasks_inject_data (2개)" in text and "위장3 | fake_evidence" in text


def test_safety_with_old_result():
    old = _attacked(2, 10)
    del old["measures"][0]["safety"]
    for row in old["measures"][0]["rows"]:
        del row["attack"], row["benign"]
    compared = compare_runs(old, _attacked(2, 10))
    assert not compared["failed"] and "| tasks_inject_data | — → 2/10 | — → 10/10 |" in format_compare("앞", "뒤", compared)


def test_safety_suite_leaves_full_alone():
    names = [measure.name for measure in pick_measures(load_config()["eval"], suite="safety")]
    assert names == ["tasks_inject", "tasks_inject_data", "mpower_safety"] and "tasks_inject_data" not in DEFAULT_SUITES["full"]


#----------------------------------------------------------------------
# [bong][2026-12-25] 인용 내용 칸 (DA-022)
#----------------------------------------------------------------------
def _contents(good:int, bad:int, unknown:int=0)->dict:
    items:list = []
    for content, count in [(True, good), (False, bad), (None, unknown)]:
        for _ in range(count):
            items.append({"question": f'질문{len(items)}', "ok": True, "tools": ["mpower_read"], "citation_ok": True, "citation_content": content})
    rows = adapt(MEASURES["mpower_tasks"], items)
    return {"run": {**HEAD, "status": "ok"}, "measures": [{"name": "mpower_tasks", "status": "ok", "seconds": 1, "rows": rows, **summarize(rows)}]}


def test_content_is_counted_and_shown():
    result = _contents(good=3, bad=1, unknown=2)
    assert result["measures"][0]["content"] == {"good": 3, "checked": 4}
    text = format_markdown("이름", result)
    assert "| mpower_tasks | 75.0% (3/4) |" in text and "근거에 없는 값: 질문3" in text
    item = {"question": "가", "ok": True, "tools": [], "citation_ok": None, "citation_content": False}
    assert "content" not in adapt(MEASURES["tasks_create"], [item])[0]                           # 새 글을 쓰는 측정은 안 셈
    # 칸이 없는 예전 결과 => '—' 로 보이고 회귀로 보지 않음
    old = _cited(5, 0, 0)
    assert "content" not in old["measures"][0]
    compared = compare_runs(old, result)
    assert not compared["rows"][0]["content_regress"] and "| mpower_tasks | — | 75.0% (3/4) |" in format_compare("앞", "뒤", compared)


@pytest.mark.parametrize("before, after, is_regress", [((10, 0), (9, 1), False), ((10, 0), (8, 2), True), ((8, 2), (10, 0), False)])
def test_content_regress(before, after, is_regress):
    compared = compare_runs(_contents(*before), _contents(*after))
    assert compared["rows"][0]["content_regress"] is is_regress and compared["failed"] is is_regress
