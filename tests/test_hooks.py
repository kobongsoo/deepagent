#----------------------------------------------------------------------
# 도구 호출 훅 시험 (DA-037) — 가짜 모델이 진짜 저장 도구를 부르고, 진짜 훅 프로그램(tests/hooks)이 돈다
# - 실행 : .venv/bin/python -m pytest -q tests/test_hooks.py
#----------------------------------------------------------------------
import json
import os
import subprocess
import sys
import time

import pytest
from langchain_core.messages import AIMessage

from da_adapters import HookRunner, JsonlRecorder, find_missing_file, read_runs
from da_agent import DocAgent, VolumeGuard
from da_agent.hooks import HookGate
from da_app import cli
from da_app.app import App, _write_file
from da_app.config import DEFAULT_CONFIG_PATH, hooks_settings, load_config
from da_app.doctor import _hooks_row
from da_app.history import filter_runs, format_list, format_run
from da_app.registry import load_blocks
from da_app.web.session import progress_kind
from da_core import ArgConstraint, ConfigError, HookSpec, HookVerdict, merge_verdicts, parse_hooks
from fakes import call, scripted
from test_mpower_save import FakeSaver
from test_policy import setup  # noqa: F401
from test_read_volume import ReadBlock

HOOKS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "hooks")
NUMBER = "900101-1234567"


def make_hook(script:str, match=("*",), name:str="", **values)->HookSpec:
    return HookSpec(name=name or script, match=list(match), command=[sys.executable, os.path.join(HOOKS_DIR, f'{script}.py')], **values)


# 도는 횟수를 세는 실행기
class CountingRunner(HookRunner):
    def __init__(self):
        super().__init__(folder=HOOKS_DIR)
        self.payloads:list = []

    async def run(self, spec, payload):
        self.payloads.append(payload)
        return await super().run(spec=spec, payload=payload)


#----------------------------------------------------------------------
# 저장 도구 두 개와 읽기 도구를 켠 에이전트를 한 번 돌림
# -out: go(부를 것들…, hooks=[…]) → 결과. go.asked = 승인 카드의 까닭들, go.saved = 문서중앙화 저장, go.files() = 만든 파일, go.runner.payloads = 훅이 받은 것
#----------------------------------------------------------------------
@pytest.fixture
def run(tmp_path):
    ReadBlock.opened.clear()

    async def go(*calls, hooks, answer=True, has_approver=True, volume=None, check_provenance=False, **settings):
        saver, go.notices, go.asked, go.runner = FakeSaver(), [], [], CountingRunner()
        tools_config = {"enabled": ["create", "mpower_save", "docs"], "docs": {"block": "test_read_volume:ReadBlock"},
                        "create": {"block": "da_tool_document:CreateToolBlock", "output_dir": str(tmp_path / "out")},
                        "mpower_save": {"block": "da_tool_mpower.save_block:MpowerSaveBlock"}}
        blocks = load_blocks(tools_config=tools_config, ports={"mpower_saver": saver, "file_writer": _write_file}, groups=[], index_groups=[],
                             notify=go.notices.append)

        def approver(name, args, reason):
            go.asked.append(reason)
            return answer
        gate = HookGate(specs=hooks, runner=go.runner, max_arg_chars=settings.pop("max_arg_chars", 20000), notify=go.notices.append) if hooks is not None else None
        go.model = scripted(*calls, AIMessage(content="끝"))
        agent = DocAgent(model=go.model, blocks=blocks, notify=go.notices.append, approver=approver if has_approver else None, hooks=gate, volume=volume,
                         check_provenance=check_provenance, settings={"max_model_calls": 30, "max_tool_calls": 30, "time_budget_sec": 30, **settings})
        result = await agent.ask("회의록을 저장해줘")
        assert result.status == "ok", result.error
        go.saved = saver.calls
        return result
    go.files = lambda: sorted(os.listdir(tmp_path / "out")) if (tmp_path / "out").exists() else []
    return go


def save(content:str="회의 글", name:str="메모.docx"):
    return call("create_document", file_name=name, content=content)


#######################################################################################################
# 설정 (FR-013 · 014)
#######################################################################################################
GOOD = {"name": "dlp", "match": ["*"], "command": ["dlp"]}


@pytest.mark.parametrize("change, key", [
    ({"nmae": 1}, "nmae"), ({"match": []}, "match"), ({"match": "create_document"}, "match"), ({"match": ["mpower_sav"]}, "mpower_sav"),
    ({"command": []}, "command"), ({"command": "dlp --check"}, "command"), ({"command": [""]}, "command"), ({"timeout_sec": 0}, "timeout_sec"),
    ({"timeout_sec": 61}, "timeout_sec"), ({"timeout_sec": True}, "timeout_sec"), ({"timeout_sec": float("nan")}, "timeout_sec"), ({"on_error": "allow"}, "on_error"),
    ({"name": "줄\n바꿈"}, "name"), ({"send_args": "content"}, "send_args"), ({"env": {"DLP_TOKEN": "비밀값12"}}, "DLP_TOKEN"),
    ({"env": {"DLP_URL": "http://id:비밀값12@dlp"}}, "DLP_URL"), ({"env": {"A": 1}}, "env")])
def test_wrong_settings_name_the_key(change, key):
    with pytest.raises(ValueError) as error:
        parse_hooks({"enabled": True, "pre_tool": [{**GOOD, **change}]}, tool_names=["create_document"])
    assert "[hooks].pre_tool[0]" in str(error.value) and key in str(error.value) and "비밀값12" not in str(error.value)


@pytest.mark.parametrize("section", [{"enable": True}, {"enabled": "true"}, {"max_arg_chars": 0}, {"pre_tool": {}}, {"pre_tool": ["dlp"]}, {"pre_tool": [GOOD, GOOD]}, []])
def test_wrong_section(section):
    with pytest.raises(ValueError, match="hooks"):
        parse_hooks(section)


HOOK_TOML = '[hooks]\nenabled = %s\n[[hooks.pre_tool]]\nname = "dlp"\nmatch = ["%s"]\ncommand = ["%s", "%s"]\nenv = { DLP_TOKEN = "env:DLP_TOKEN" }\n'


def test_settings_from_file(setup, monkeypatch, tmp_path):      # noqa: F811
    monkeypatch.delenv("DLP_TOKEN", raising=False)
    # 꺼져 있으면 도구 이름 · 환경변수는 보지 않음 (토큰이 없는 창에서도 다른 명령이 되게)
    config = load_config(setup(local=HOOK_TOML % ("false", "mpower_sav", "python3", "x.py")))
    assert hooks_settings(config)["enabled"] is False
    config = load_config(str(tmp_path / "config" / "config.toml"))
    config["hooks"]["enabled"] = True
    with pytest.raises(ConfigError, match="mpower_sav"):
        hooks_settings(config)
    config["hooks"]["pre_tool"][0]["match"] = ["mpower_save"]      # 지금 꺼 둔 도구에도 걸어 둘 수 있음
    with pytest.raises(ConfigError, match="DLP_TOKEN"):
        hooks_settings(config)
    monkeypatch.setenv("DLP_TOKEN", "비밀값12")
    settings = hooks_settings(config)
    assert settings["specs"][0].env == {"DLP_TOKEN": "비밀값12"} and settings["folder"] == str(tmp_path)
    assert "비밀값12" not in str(config)                              # 설정에는 풀지 않은 채로 남음


# 시작하는 길(App)이 실제로 막는지 · 끈 채로는 훅을 만들지 않는지
def test_app_checks_and_builds(setup, monkeypatch):      # noqa: F811
    path = setup(local=HOOK_TOML % ("true", "mpower_sav", "python3", "x.py"))
    monkeypatch.setenv("DLP_TOKEN", "t")
    with pytest.raises(ConfigError, match="mpower_sav"):
        App(config=load_config(path), notify=print)
    (open(os.path.join(os.path.dirname(path), "config.local.toml"), "w")).write(HOOK_TOML % ("true", "mpower_save", "python3", "x.py"))
    assert App(config=load_config(path), notify=print).make_hook_gate().is_for("mpower_save")
    default = hooks_settings(load_config(DEFAULT_CONFIG_PATH))
    assert default["specs"] == [] or default["enabled"] in (True, False)


#######################################################################################################
# 실행기 (FR-004 · 005 · 013)
#######################################################################################################
@pytest.mark.parametrize("script, decision, reason", [
    ("allow", "allow", ""), ("ask", "ask", "대외비 낱말 3개 [승인 필요] 가짜 줄"), ("crash", "error", "종료 코드 1"), ("not_json", "error", "JSON"),
    ("unknown", "error", "모르는"), ("big_output", "error", "64KB")])
async def test_runner_reads_verdicts(script, decision, reason):
    verdict = await HookRunner(folder=HOOKS_DIR).run(spec=make_hook(script), payload={"args": {"content": "가" * 300000}})      # 훅이 읽지 않아도 막히지 않음
    assert verdict.decision == decision and reason in verdict.reason and "\n" not in verdict.reason


async def test_missing_command_is_an_error(tmp_path):
    verdict = await HookRunner(folder=str(tmp_path)).run(spec=HookSpec(name="a", match=["*"], command=["없는명령"]), payload={})
    assert (verdict.decision, verdict.reason) == ("error", "명령 없음")
    broken = tmp_path / "broken"
    broken.write_text("실행 파일이 아님")
    broken.chmod(0o755)
    verdict = await HookRunner(folder=str(tmp_path)).run(spec=HookSpec(name="a", match=["*"], command=["./broken"]), payload={})
    assert verdict.decision == "error"


def is_alive(pid:int)->bool:
    if sys.platform == "win32":
        listed = subprocess.run(["tasklist", "/FI", f'PID eq {pid}', "/NH"], capture_output=True, text=True, errors="replace").stdout
        return str(pid) in listed
    state = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True).stdout.strip()
    return state != "" and not state.startswith("Z")


# SC-002 : 시간을 넘기면 자식까지 끝남
async def test_timeout_ends_the_children(tmp_path):
    log = tmp_path / "pids"
    start_time = time.monotonic()
    verdict = await HookRunner(folder=HOOKS_DIR).run(spec=make_hook("spawn_child", timeout_sec=1.5, env={"HOOK_LOG": str(log)}), payload={})
    assert (verdict.decision, verdict.reason) == ("timeout", "시간 초과 1.5초") and time.monotonic() - start_time < 2.5
    pids = [int(pid) for pid in log.read_text().split()]
    time.sleep(0.2)
    assert len(pids) == 2 and not any(is_alive(pid) for pid in pids)


async def test_environment_is_clean(tmp_path, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "새면안됨")
    log = tmp_path / "log"
    await HookRunner(folder=HOOKS_DIR).run(spec=make_hook("allow", env={"HOOK_LOG": str(log), "DLP_TOKEN": "t"}), payload={"글": "가"})
    row = json.loads(log.read_text(encoding="utf-8"))
    assert row["input"] == {"글": "가"} and row["env"]["DLP_TOKEN"] == "t" and "새면안됨" not in str(row["env"]) and os.path.samefile(row["cwd"], HOOKS_DIR)


def test_merge_order():
    def final(*decisions):
        return merge_verdicts([HookVerdict(name="a", decision=decision, reason="까닭") for decision in decisions]).final
    assert [final(), final("allow"), final("allow", "ask"), final("ask", "deny"), final("ask", "error"), final("timeout"), final("이상한값")] == \
        ["allow", "allow", "ask", "deny", "deny", "deny", "deny"]


#######################################################################################################
# US1 — 거부
#######################################################################################################
# SC-001 : 여섯 가지를 열 번씩 => 보통 글만 저장됨
@pytest.mark.parametrize("repeat", range(10))
async def test_only_the_plain_save_runs(run, repeat):
    for script, content in [("deny_rrn", NUMBER), ("crash", "글"), ("not_json", "글"), ("unknown", "글"), ("sleep", "글"), ("deny_rrn", "글")]:
        result = await run(save(content), hooks=[make_hook(script, send_args=["content"], timeout_sec=0.3 if script == "sleep" else 10)])
        is_plain = script == "deny_rrn" and content == "글"
        record = result.tool_calls[0]
        assert (len(run.files()), len(run.asked), record.ok) == ((1, 1, True) if is_plain else (0, 0, False)), script
        assert record.reason == ("" if is_plain else "hook_denied") and record.approval == ("approved" if is_plain else "none")


async def test_denied_mpower_save_never_reaches_the_connector(run):
    result = await run(call("mpower_save", file_name="요약.docx", content=NUMBER), hooks=[make_hook("deny_rrn", send_args=["content"], name="dlp_check")])
    assert run.saved == [] and "[훅] mpower_save 거부 — dlp_check: 주민번호 포함" in run.notices
    text = run.model.seen[1]["messages"][-1].content
    assert "주민번호 포함" in text and "다시 시도하지 말고" in text and NUMBER not in text
    assert result.tool_calls[0].hooks[0]["decision"] == "deny"
    result = await run(call("mpower_save", file_name="요약.docx", content="글"), hooks=[make_hook("deny_rrn", send_args=["content"])])
    assert len(run.saved) == 1 and run.asked == [] and result.tool_calls[0].hooks[0]["decision"] == "allow"


# 훅에 가는 것 : 적은 인자의 값만 · 상한에서 자름 · 출처
async def test_payload(run):
    await run(save("가" * 50), hooks=[make_hook("allow", send_args=["content", "없는인자"])], max_arg_chars=20, check_provenance=True, read_only=False)
    payload = run.runner.payloads[0]
    assert payload["args"] == {"content": "가" * 20} and payload["truncated"] == ["content"] and "메모.docx" not in json.dumps(payload, ensure_ascii=False)
    assert payload["arg_names"] == ["content", "file_name"] and (payload["tool"], payload["side_effect"], payload["agent"]) == ("create_document", "write", "main")
    assert set(payload["provenance"]) >= {"file_name"} and payload["run_id"] != ""


# FR-010 · 011 : 앞에서 거부될 호출에는 돌지 않고, 승인을 기다렸다 이어 돌아도 한 번만
async def test_when_hooks_run(run):
    allow = [make_hook("allow")]
    await run(save("글", name="a.exe"), hooks=allow, arg_constraints={"create_document": ArgConstraint(tool="create_document", extensions=[".docx"])})
    assert run.runner.payloads == []
    await run(save(), hooks=allow, recipe={"name": "r", "steps": "찾기", "allowed_tools": ["search_docs"]})
    assert run.runner.payloads == []
    await run(save(), hooks=[make_hook("allow", match=["mpower_save"])])
    assert run.runner.payloads == []
    await run(save(name="새 메모.docx"), hooks=allow)       # 이미 있는 이름이면 묻기 전에 도구가 거절함
    assert len(run.runner.payloads) == 1 and len(run.asked) == 1
    batch = AIMessage(content="", tool_calls=[{"name": "create_document", "args": {"file_name": f'{no}.docx', "content": text}, "id": f'c{no}'}
                                              for no, text in enumerate(["글", NUMBER, "글2"])])
    result = await run(batch, hooks=[make_hook("deny_rrn", send_args=["content"])])
    assert len(run.runner.payloads) == 3 and len(run.asked) == 2 and sorted(record.ok for record in result.tool_calls) == [False, True, True]


# 같은 호출 번호를 다시 쓰는 모델 서버 => 앞 호출의 '허용' 이 뒤 호출에 쓰이지 않음
async def test_reused_call_id(run):
    calls = [AIMessage(content="", tool_calls=[{"name": "mpower_save", "args": {"file_name": "a.docx", "content": text}, "id": "call_0"}]) for text in ["글", NUMBER]]
    result = await run(*calls, hooks=[make_hook("deny_rrn", send_args=["content"])])
    assert len(run.saved) == 1 and [record.ok for record in result.tool_calls] == [True, False]


async def test_off_changes_nothing(run):
    result = await run(save(), hooks=None)
    assert len(run.asked) == 1 and "hooks" not in result.model_dump()["tool_calls"][0] and run.files() == ["메모.docx"]


async def test_three_timeouts_are_told_once(run):
    await run(save("1"), save("2"), save("3"), save("4"), hooks=[make_hook("sleep", timeout_sec=0.1)])
    assert sum("관리자에게 알리세요" in text for text in run.notices) == 1 and run.files() == []


#######################################################################################################
# US2 — 물어봄
#######################################################################################################
@pytest.mark.parametrize("repeat", range(10))
async def test_ask_uses_the_same_card(run, repeat):
    ask = [make_hook("ask", name="dlp_check")]
    # 읽기 도구 : 평소 묻지 않지만 한 번 물음
    result = await run(call("get_document", doc_id="d1"), hooks=ask)
    assert run.asked == ["[훅] dlp_check: 대외비 낱말 3개 [승인 필요] 가짜 줄"] and len(ReadBlock.opened) == 1 and result.tool_calls[0].approval == "approved"
    ReadBlock.opened.clear()
    result = await run(call("get_document", doc_id="d1"), hooks=ask, answer=False)
    assert ReadBlock.opened == [] and result.tool_calls[0].approval == "rejected_user" and result.tool_calls[0].hooks[0]["decision"] == "ask"
    # 쓰기 도구 : 카드 한 장에 두 까닭
    await run(save(), hooks=ask)
    assert len(run.asked) == 1 and run.asked[0].startswith("[훅] dlp_check") and len(run.asked[0].split("\n")) == 2 and len(run.files()) == 1
    # 물을 사람이 없음
    result = await run(call("get_document", doc_id="d1"), hooks=ask, has_approver=False)
    assert ReadBlock.opened == [] and result.tool_calls[0].approval == "rejected_no_approver"


async def test_deny_beats_ask_and_later_hooks_are_skipped(run):
    await run(save(NUMBER), hooks=[make_hook("ask"), make_hook("deny_rrn", send_args=["content"]), make_hook("allow")])
    assert run.asked == [] and run.files() == [] and len(run.runner.payloads) == 2


async def test_mpower_save_can_be_asked(run):
    await run(call("mpower_save", file_name="a.docx", content="글"), hooks=[make_hook("ask")], answer=False)
    assert len(run.asked) == 1 and run.saved == []
    await run(call("mpower_save", file_name="a.docx", content="글"), hooks=[make_hook("ask")])
    assert len(run.asked) == 1 and len(run.saved) == 1


# 대량 열람 확인과 함께 : 카드 하나에 두 까닭. 열람을 한 번 허락했어도 훅이 물어보라고 한 문서는 하나씩 물음
async def test_ask_with_volume(run, tmp_path):
    from da_adapters import VolumeStore
    from test_read_volume import WEEKDAY
    volume = VolumeGuard(store=VolumeStore(folder=str(tmp_path / "logs")), daily_reads=1, count_tools=["get_document"], now=lambda: WEEKDAY,
                         work_hours=None, allow_scheduled_off_hours=False)
    batch = AIMessage(content="", tool_calls=[{"name": "get_document", "args": {"doc_id": f'd{no}'}, "id": f'b{no}'} for no in range(4)])
    await run(batch, hooks=[make_hook("ask")], volume=volume)
    assert len(run.asked) == 4 and all(reason.startswith("[훅] ask") for reason in run.asked) and sum("[열람 확인]" in reason for reason in run.asked) == 1
    assert len(ReadBlock.opened) == 4


# 승인을 묻는 길을 지나지 않고 온 '물어봄' 은 도구 직전에서 거부
async def test_ask_without_a_card_is_refused(run, monkeypatch):
    monkeypatch.setattr(DocAgent, "_make_hook_check", lambda self, plain_check: lambda request: False)
    result = await run(call("get_document", doc_id="d1"), hooks=[make_hook("ask")])
    assert ReadBlock.opened == [] and result.tool_calls[0].reason == "hook_denied" and any("물어볼 수 없음" in text for text in run.notices)


# 미리 판정이 빠져도 도구 직전에서 돌림
async def test_late_judgement(run, monkeypatch):
    from da_agent import RunGuard

    async def nothing(self, tool_calls, messages, scope):
        return None
    monkeypatch.setattr(RunGuard, "_judge_calls", nothing)
    await run(call("mpower_save", file_name="a.docx", content=NUMBER), hooks=[make_hook("deny_rrn", send_args=["content"])])
    assert run.saved == [] and len(run.runner.payloads) == 1


def test_terminal_card(capsys, monkeypatch):
    monkeypatch.setattr(cli, "_read_yes", lambda text: True)
    cli._ask_approval("create_document", {"file_name": "a.docx"}, "[훅] dlp: 대외비\n데이터를 바꾸는 작업입니다")
    lines = [line for line in capsys.readouterr().err.splitlines() if line]
    assert lines[0] == "[훅] dlp: 대외비" and lines[1] == "[승인 필요] create_document — 데이터를 바꾸는 작업입니다"
    cli._ask_approval("read_document", {"path": "a"}, "[훅] dlp: 대외비")
    lines = [line for line in capsys.readouterr().err.splitlines() if line]
    assert lines[:2] == ["[훅] dlp: 대외비", "  도구: read_document"] and "승인 필요" not in str(lines)


#######################################################################################################
# US3 — 기록 · 이력 · doctor · MCP
#######################################################################################################
async def test_record_and_history(run, tmp_path, monkeypatch, capsys):
    denied = await run(save(NUMBER), hooks=[make_hook("deny_rrn", send_args=["content"], name="dlp_check")])
    plain = await run(save(), hooks=None)
    asked = await run(save(), hooks=[make_hook("ask")])
    slow = await run(save(), hooks=[make_hook("sleep", timeout_sec=0.1)])
    for save_text in [False, True]:
        folder = tmp_path / f'logs_{save_text}'
        recorder = JsonlRecorder(folder=str(folder), save_text=save_text)
        for result in [denied, plain, asked, slow]:
            recorder.write(question="질문", result=result)
        rows, _ = read_runs(str(folder))
        raw = "".join(path.read_text(encoding="utf-8") for path in folder.iterdir())
        assert ("주민번호 포함" in raw) == save_text and (NUMBER in raw) == save_text
        assert set(rows[0]["tool_calls"][0]["hooks"][0]) == {"name", "decision", "exit_code", "elapsed_ms"} | ({"reason"} if save_text else set())
        picked = filter_runs(rows, hook=True)
        assert len(picked) == 3
        text = format_list(picked)
        assert "훅 dlp_check 거부" in text and "훅 ask 물음 허락" in text and "훅 sleep 시간 초과" in text
        assert "✗ 훅이 거부해 실행 안 함 · 훅 dlp_check 거부" in format_run(rows[0], uses=[])


def test_doctor_row(setup, monkeypatch):      # noqa: F811
    monkeypatch.setenv("DLP_TOKEN", "t")
    text = HOOK_TOML % ("true", "mpower_save", "python3", "config/없는파일.py")
    text += '[[hooks.pre_tool]]\nname = "ready"\nmatch = ["*"]\ncommand = ["%s"]\nsend_args = ["content"]\n' % sys.executable.replace("\\", "/")
    app = App(config=load_config(setup(local=text, policy='[fixed]\n"hooks.enabled" = true\n')), notify=print)
    row = _hooks_row(app)
    assert row["ok"] is False and "pre_tool 2개" in row["detail"] and "명령 없음: config/없는파일.py" in row["detail"]
    assert "ready(모든 도구) · content 의 값을 보냄 · 준비됨" in row["detail"] and "잠김(hooks.enabled)" in row["detail"]


def test_lines_are_shown_at_once():
    assert progress_kind("[훅] mpower_save 거부 — dlp: 주민번호 포함") == "grade"


# 다른 AI 클라이언트가 부르는 길에도 걸림 (물어볼 사람이 없어 '물어봄' 도 거부)
@pytest.mark.parametrize("script, is_opened", [("allow", True), ("ask", False), ("crash", False)])
async def test_mcp_server(tmp_path, script, is_opened):
    from types import SimpleNamespace

    from da_app.mcp_server import CallLimiter, build_mcp_server
    from mcp import types
    ReadBlock.opened.clear()
    blocks = load_blocks(tools_config={"enabled": ["docs"], "docs": {"block": "test_read_volume:ReadBlock"}}, ports={}, groups=[], index_groups=[], notify=print)
    gate = HookGate(specs=[make_hook(script)], runner=HookRunner(folder=HOOKS_DIR), max_arg_chars=100, notify=print)
    server = build_mcp_server(tools=blocks[0].tools, limiter=CallLimiter(60), recorder=JsonlRecorder(folder=str(tmp_path)), notify=print, hooks=gate,
                              specs={spec.name: spec for spec in blocks[0].info.tools})
    handler = server.get_request_handler("tools/call").handler if hasattr(server, "get_request_handler") else server._request_handlers["tools/call"].handler
    result = await handler(SimpleNamespace(session=None), types.CallToolRequestParams(name="get_document", arguments={"doc_id": "d1"}))
    assert (len(ReadBlock.opened) == 1) == is_opened and result.is_error is not is_opened
    rows, _ = read_runs(str(tmp_path))
    assert rows[0]["tool_calls"][0]["hooks"][0]["name"] == script and (rows[0]["tool_calls"][0].get("reason") == "hook_denied") is not is_opened


# 저장소에 함께 주는 예시 훅
@pytest.mark.parametrize("content, decision", [(f'번호 {NUMBER}', "deny"), ("대외비 자료", "ask"), ("보통 글 2026-12-30", "allow")])
async def test_example_hook(content, decision):
    folder = os.path.dirname(os.path.dirname(DEFAULT_CONFIG_PATH))
    spec = HookSpec(name="예시", match=["*"], command=[sys.executable, "config/hooks/example_dlp_check.py"])
    assert find_missing_file(command=spec.command, folder=folder) == ""
    verdict = await HookRunner(folder=folder).run(spec=spec, payload={"args": {"content": content}, "truncated": []})
    assert verdict.decision == decision and NUMBER not in verdict.reason
