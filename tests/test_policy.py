#----------------------------------------------------------------------
# 관리자 잠금 정책 시험 (DA-014) — 서버 없이. 정책 파일은 임시 폴더에 만들고 정해진 위치 함수를 바꿔 끼운다
#----------------------------------------------------------------------
import json
import os
import sys
import time
import tomllib
from types import SimpleNamespace

import pytest

from da_adapters import JsonlRecorder, read_runs
from da_app import cli, config as config_module, eval_cli, policy as policy_module
from da_app.config import DEFAULT_CONFIG_PATH, EVAL_BASE_URL_ENV, EVAL_MODEL_ENV, load_config
from da_app.doctor import _policy_row
from da_app.history import format_run
from da_app.mpower_setup import check_text_stays_inside
from da_app.policy import (STANDARD_BLOCKS, check_output_dir, default_policy_path, known_values, policy_notices, policy_report,
                           read_policy)
from da_core import AgentResult, ConfigError, MpowerError
from fakes import make_link, plain


#----------------------------------------------------------------------
# 임시 설정 · 정책 만들기
# -out: 함수(local, policy) → 설정 파일 경로. 정책은 정해진 위치 대신 임시 파일로 (사용자가 바꾸는 길이 아니라 시험만)
#----------------------------------------------------------------------
@pytest.fixture
def setup(tmp_path, monkeypatch):
    for name in [EVAL_MODEL_ENV, EVAL_BASE_URL_ENV]:
        monkeypatch.delenv(name, raising=False)
    config_dir = tmp_path / "config"
    config_dir.mkdir()
    policy_path = tmp_path / "policy.toml"
    monkeypatch.setattr(config_module, "default_policy_path", lambda: str(policy_path))

    def write(local:str="", policy:str | None=None)->str:
        with open(DEFAULT_CONFIG_PATH, encoding="utf-8") as f:
            (config_dir / "config.toml").write_text(f.read(), encoding="utf-8")
        (config_dir / "config.local.toml").write_text(local, encoding="utf-8")
        if policy is not None:
            policy_path.write_text("version = 1\n" + policy, encoding="utf-8")
        return str(config_dir / "config.toml")
    write.policy_path = policy_path
    return write


#######################################################################################################
# 정책 없음 · 파일 읽기
#######################################################################################################
def test_no_policy_changes_nothing(setup):
    path = setup(local='[mpower]\nallow_external_llm = true\n[_policy]\npath = "가짜"\n')
    config = load_config(path)
    assert config["mpower"]["allow_external_llm"] is True and "_policy" not in config       # 설정에 적은 가짜 보고는 버림
    assert policy_report(config) is None and policy_notices(config) == []
    row = _policy_row(config)
    assert row["ok"] and row["detail"] == "없음 (사용자 설정만 씀)"


@pytest.mark.parametrize("raw, reason", [
    (b"", "비어"), (b"version = = 1", "문법"), (b"\xff\xfe", "UTF-8"), (b'name = "a"', "version"), (b"version = 9", "version"),
    (b"version = true", "version"), (b"version = 1\nfixd = 1", "fixd"), (b"version = 1\n[tools]\ndenny = []", "denny"),
    (b'version = 1\n[tools]\ndeny = "mpower_save"', "deny"), (b'version = 1\n[eval]\nallow_external = "false"', "allow_external"),
    (b"version = 1\n[agent]\nmax_tool_calls = 0", "max_tool_calls"), (b"version = 1\n[agent]\ntime_budget_sec = nan", "time_budget_sec")])
def test_broken_policy_refuses_to_run(setup, capsys, raw, reason):
    path = setup()
    setup.policy_path.write_bytes(raw)
    with pytest.raises(ConfigError, match=reason) as error:
        load_config(path)
    assert str(setup.policy_path) in str(error.value) and "관리자에게" in str(error.value)
    assert cli.main(["history", "--config", path]) == 2                 # 기록만 보는 명령도 (US1-5)


@pytest.mark.skipif(sys.platform == "win32" or os.geteuid() == 0, reason="권한으로 막는 시험")
def test_unreadable_policy_is_not_missing(setup):
    path = setup(policy="")
    os.chmod(setup.policy_path, 0)
    with pytest.raises(ConfigError, match="열 수 없음"):
        load_config(path)
    os.remove(setup.policy_path)
    os.symlink("/없는/곳", setup.policy_path)
    with pytest.raises(ConfigError, match="링크"):
        load_config(path)


# 정책 위치는 환경변수 · --config 로 바뀌지 않음 (FR-002)
def test_policy_path_is_fixed(monkeypatch):
    before = default_policy_path()
    for name in ["HOME", "ProgramData", "PROGRAMDATA", "XDG_CONFIG_HOME", "DEEPAGENT_POLICY"]:
        monkeypatch.setenv(name, "/tmp/가짜")
    assert default_policy_path() == before
    monkeypatch.setattr(sys, "platform", "darwin")
    assert plain(default_policy_path()) == "/Library/Application Support/deepagent/policy.toml"
    monkeypatch.setattr(sys, "platform", "linux")
    assert plain(default_policy_path()) == "/etc/deepagent/policy.toml"


def test_example_policy_and_block_names_match_config(setup):
    with open(DEFAULT_CONFIG_PATH, "rb") as f:
        default = tomllib.load(f)
    classes = {name: value["block"].split(":")[1] for name, value in default["tools"].items() if isinstance(value, dict)}
    assert classes == STANDARD_BLOCKS                                   # 블록을 더하면 policy.py 의 목록도 고쳐야 함
    path = setup()
    example = os.path.join(os.path.dirname(DEFAULT_CONFIG_PATH), "policy.example.toml")
    report = policy_report(load_config(path, policy_path=example))
    assert "mpower.internal_hosts" in report.fixed_keys and not any("internal_hosts" in text for text in report.warnings)
    assert "tools.read.read_roots" in known_values(default)


#######################################################################################################
# US1 — 값 고정 · 외부 전송
#######################################################################################################
# 잠근 키마다 사용자 값을 반대로 두어도 정책 값 (SC-001)
@pytest.mark.parametrize("key, user, fixed", [
    ("mpower.allow_external_llm", "true", False), ("mpower.internal_hosts", '["api.example.com"]', []), ("trace.allow_external", "true", False),
    ("trace.save_text", "true", False), ("web.host", '"0.0.0.0"', "127.0.0.1"), ("llm.base_url", '"https://api.example.com/v1"', "http://127.0.0.1:1/v1"),
    ("tools.read.max_file_mb", "900", 50), ("agent.branches.allow_mpower", "true", False)])      # [bong][2026-12-31] 자료원별 조사에서 문서중앙화 빼기 (DA-043)
def test_fixed_value_wins(setup, key, user, fixed):
    section, name = key.rsplit(".", 1)
    value = json.dumps(fixed)
    path = setup(local=f'[{section}]\n{name} = {user}\n', policy=f'[fixed]\n"{key}" = {value}\n')
    config = load_config(path)
    assert known_values({k: v for k, v in config.items() if k != "_policy"})[key] == fixed
    [item] = policy_report(config).overridden
    assert item["key"] == key and item["policy"] == fixed and item["user"] == tomllib.loads(f"a = {user}")["a"]


def test_fixed_key_without_quotes_and_same_value(setup):
    report = policy_report(load_config(setup(policy="[fixed]\ntrace.allow_external = false\n")))
    assert report.fixed_keys == ["trace.allow_external"] and report.overridden == []


@pytest.mark.parametrize("line, reason", [
    ('"mpower.allow_externl_llm" = false', "allow_externl_llm"), ('"mpower" = false', "mpower"), ('"trace.allow_external" = "false"', "종류"),
    ('"trace.allow_external" = 0', "종류"), ('"mpower.internal_hosts" = [1]', "종류"), ('"llm.model" = "env:MY"', "env"),
    ('"llm.timeout_sec" = inf', "종류"), ('"trace.save_text" = false\ntrace.save_text = true', "두 번")])
def test_wrong_fixed_refuses(setup, line, reason):
    with pytest.raises(ConfigError, match=reason):
        load_config(setup(policy=f'[fixed]\n{line}\n'))


def test_secret_user_value_is_hidden(setup, monkeypatch):
    monkeypatch.setenv("DA_TEST_URI", "mongodb://u:비밀@127.0.0.1/")
    path = setup(local='[mongo]\nuri = "env:DA_TEST_URI"\n', policy='[fixed]\n"mongo.uri" = "mongodb://127.0.0.1:1/"\n')
    config = load_config(path)
    assert config["mongo"]["uri"] == "mongodb://127.0.0.1:1/"
    assert "비밀" not in json.dumps(_policy_row(config), ensure_ascii=False)


def test_connect_refusal_says_locked(setup):
    local = '[llm]\nbase_url = "https://api.example.com/v1"\n[mpower]\nallow_external_llm = true\n'
    config = load_config(setup(local=local, policy='[fixed]\n"mpower.allow_external_llm" = false\n'))
    with pytest.raises(MpowerError) as error:
        check_text_stays_inside(config)
    assert error.value.message.endswith("(관리자 정책으로 잠김)") and "allow_external_llm = true" not in error.value.message
    assert any("internal_hosts" in text for text in policy_report(config).warnings)         # 돌아갈 길이 남았음을 알림
    check_text_stays_inside(load_config(setup(local=local, policy="")))                     # 잠그지 않은 정책이면 사용자 값대로


def test_tracing_is_off_when_locked(setup, monkeypatch):
    for name in cli.TRACING_VARIABLES:
        monkeypatch.setenv(name, "true")
    config = load_config(setup(local="[trace]\nallow_external = true\n", policy='[fixed]\n"trace.allow_external" = false\n'))
    cli._disable_tracing(config)
    assert all(os.environ[name] == "false" for name in cli.TRACING_VARIABLES)


# 명령 인자는 설정을 읽은 뒤에 덮으므로 따로 막음
@pytest.mark.parametrize("key, value, argv", [("mongo.db", "deepagent", ["status", "--db", "other"]), ("acl.groups", ["all"], ["ask", "q", "--groups", "임원"]),
                                              ("index.groups", ["all"], ["index", "/tmp", "--groups", "임원"])])
def test_locked_value_cannot_change_by_argument(setup, capsys, key, value, argv):
    path = setup(policy=f'[fixed]\n"{key}" = {json.dumps(value)}\n')
    assert cli.main(argv + ["--config", path]) == 2
    assert key in capsys.readouterr().err


def _eval_args(**changes):
    values = dict(repeat=1, suite="quick", only="office", model="", base_url="", allow_external=True, label="", no_answers=True, memory="")
    values.update(changes)
    return SimpleNamespace(**values)


def test_external_eval_is_refused(setup, monkeypatch):
    monkeypatch.setattr(eval_cli, "script_path", lambda **_: "")        # 측정 스크립트가 없는 저장소에서도 주소 검사를 봄
    def reached(**_):
        raise RuntimeError("모델 서버에 물음")
    monkeypatch.setattr(eval_cli, "_available_models", reached)
    config = load_config(setup(policy="[eval]\nallow_external = false\n"))
    with pytest.raises(ConfigError, match="외부 모델 평가를 막았습니다"):
        eval_cli._measure(config=config, args=_eval_args(base_url="https://api.example.com/v1"), notify=print)
    with pytest.raises(RuntimeError):                                   # 사내 주소는 그대로 됨
        eval_cli._measure(config=config, args=_eval_args(base_url="http://127.0.0.1:1/v1"), notify=print)
    monkeypatch.setenv(EVAL_BASE_URL_ENV, "https://api.example.com/v1")
    with pytest.raises(ConfigError, match="외부 모델 평가를 막았습니다"):
        load_config(setup())


def test_eval_model_argument_respects_lock(setup, monkeypatch):
    monkeypatch.setattr(eval_cli, "script_path", lambda **_: "")
    config = load_config(setup(policy='[fixed]\n"llm.model" = "m"\n"llm.base_url" = "http://127.0.0.1:1/v1"\n'))
    for change, name in [({"model": "x"}, "--model"), ({"base_url": "http://127.0.0.1:2/v1"}, "--base-url")]:
        with pytest.raises(ConfigError, match=name):
            eval_cli._measure(config=config, args=_eval_args(**change), notify=print)


# 평가 환경변수도 고정 값을 못 바꿈
def test_eval_environment_does_not_beat_policy(setup, monkeypatch):
    monkeypatch.setenv(EVAL_MODEL_ENV, "other")
    assert load_config(setup(policy='[fixed]\n"llm.model" = "m"\n'))["llm"]["model"] == "m"


#######################################################################################################
# US2 — 도구 · 폴더 · 상한
#######################################################################################################
def test_allow_and_deny(setup):
    local = '[tools]\nenabled = ["rag", "read", "shell", "mpower", "mpower_save"]\n'
    config = load_config(setup(local=local, policy='[tools]\nallow = ["rag", "read", "mpower_save"]\ndeny = ["mpower_save"]\n'))
    assert config["tools"]["enabled"] == ["rag", "read"]
    assert [item["name"] for item in policy_report(config).removed_tools] == ["shell", "mpower", "mpower_save"]
    assert "mpower_save 도구는 관리자 정책으로 꺼져 있습니다" in policy_notices(config)[-1]
    with pytest.raises(ConfigError, match="mpower-save"):               # 금지 목록의 오타
        load_config(setup(policy='[tools]\ndeny = ["mpower-save"]\n'))


# 금지한 블록을 다른 이름 · 허용된 이름으로 등록해도 막힘
@pytest.mark.parametrize("rule", ['deny = ["mpower_save"]', 'allow = ["rag", "내도구"]'])
def test_denied_block_under_another_name(setup, rule):
    local = ('[tools]\nenabled = ["rag", "내도구"]\n[tools."내도구"]\nblock = "da_tool_mpower:MpowerSaveBlock"\n')
    assert load_config(setup(local=local, policy=f'[tools]\n{rule}\n'))["tools"]["enabled"] == ["rag"]
    local = '[tools]\nenabled = ["rag"]\n[tools.rag]\nblock = "da_tool_mpower.save_block:MpowerSaveBlock"\n'
    assert load_config(setup(local=local, policy=f'[tools]\n{rule}\n'))["tools"]["enabled"] == []


def test_fixed_enabled_is_filtered_again(setup):
    config = load_config(setup(policy='[fixed]\n"tools.enabled" = ["rag", "shell"]\n[tools]\ndeny = ["shell"]\n'))
    assert config["tools"]["enabled"] == ["rag"]


def test_read_roots_stay_within(setup, tmp_path):
    allowed, outside = tmp_path / "허용", tmp_path / "다른곳"
    (allowed / "하위").mkdir(parents=True)
    outside.mkdir()
    (tmp_path / "허용2").mkdir()                                        # 이름 앞부분만 같은 폴더
    assert make_link(str(outside), str(allowed / "링크"))
    roots = [str(allowed / "하위"), str(outside), str(allowed / "링크"), str(allowed / ".." / "다른곳"), str(tmp_path / "허용2")]
    local = f'[tools.read]\nread_roots = {json.dumps(roots, ensure_ascii=False)}\n[tools.shell]\nread_roots = {json.dumps([str(outside)], ensure_ascii=False)}\n'
    config = load_config(setup(local=local, policy=f'[read_roots]\nwithin = [{json.dumps(str(allowed), ensure_ascii=False)}]\n'))
    assert config["tools"]["read"]["read_roots"] == roots[:1]
    assert "shell" not in config["tools"]["enabled"] and "read" in config["tools"]["enabled"]       # 폴더가 안 남은 도구는 끔
    report = policy_report(config)
    assert len(report.removed_roots) == 5 and report.removed_tools == [{"name": "shell", "reason": "읽을 폴더가 모두 관리자가 정한 범위 밖"}]


# HOME 을 바꿔 정책의 '~' 를 옮기지 못함
@pytest.mark.skipif(sys.platform == "win32", reason="유닉스의 사용자 목록")
def test_home_variable_does_not_move_policy(setup, tmp_path, monkeypatch):
    (tmp_path / "집" / "공유").mkdir(parents=True)
    monkeypatch.setenv("HOME", str(tmp_path / "집"))
    config = load_config(setup(local='[tools.read]\nread_roots = ["~/공유"]\n', policy='[read_roots]\nwithin = ["~/공유"]\n'))
    assert "read" not in config["tools"]["enabled"]


def test_output_dir_outside_refuses(setup, tmp_path):
    inside = json.dumps(str(tmp_path / "저장"), ensure_ascii=False)
    policy = f'[output]\nwithin = [{inside}]\n'
    with pytest.raises(ConfigError, match="저장 폴더 밖"):
        load_config(setup(local='[tools.create]\noutput_dir = "/tmp/다른곳"\n', policy=policy))
    config = load_config(setup(local=f'[tools.create]\noutput_dir = {inside}\n', policy=policy))
    with pytest.raises(ConfigError, match="schedule"):                  # 예약 결과 폴더는 등록 · 실행 때
        check_output_dir(report=policy_report(config), output_dir="/tmp/다른곳", label="[schedule].output_dir")
    check_output_dir(report=None, output_dir="/tmp/다른곳", label="정책 없음")
    load_config(setup(local='[tools]\nenabled = ["rag"]\n[tools.create]\noutput_dir = "/tmp/다른곳"\n', policy=policy))      # 저장 도구를 안 켰음
    with pytest.raises(ConfigError, match="절대경로"):
        load_config(setup(policy='[output]\nwithin = ["문서"]\n'))


@pytest.mark.parametrize("user, result", [("30", 5), ("3", 3), ("nan", 5), ("inf", 5), ('"30"', 5), ("5", 5)])
def test_agent_limit_takes_smaller(setup, user, result):
    config = load_config(setup(local=f'[agent]\nmax_tool_calls = {user}\n', policy="[agent]\nmax_tool_calls = 5\n"))
    assert config["agent"]["max_tool_calls"] == result
    assert len(policy_report(config).capped) == (0 if result == tomllib.loads(f"a = {user}")["a"] else 1)


def test_every_agent_limit(setup):
    keys = ["max_model_calls", "max_tool_calls", "time_budget_sec"]
    local = "[agent]\n" + "".join(f"{key} = 900\n" for key in keys)
    config = load_config(setup(local=local, policy=local.replace("900", "7")))
    assert [config["agent"][key] for key in keys] == [7, 7, 7]


# 예약 실행도 정책을 받음 : 등록해 둔 결과 폴더가 나중에 생긴 정책 밖이면 실행하지 않음
def test_schedule_run_respects_output_limit(setup, tmp_path, monkeypatch, capsys):
    from da_app.schedule import ScheduleStore
    local = f'[schedule]\nfile = "{plain(str(tmp_path))}/s.json"\noutput_dir = "/tmp/da014-결과"\n[tools.create]\noutput_dir = "/tmp/da014-저장"\n'
    ScheduleStore(f'{tmp_path}/s.json').add(question="q", every="매일 09:00", output_dir="/tmp/da014-결과", os_name="cron")
    monkeypatch.setattr("da_app.schedule_cli.protected_paths", lambda **_: [])
    path = setup(local=local, policy='[output]\nwithin = ["/tmp/da014-저장"]\n')
    assert cli.main(["schedule", "run", "sch_01", "--config", path]) == 2
    assert "저장 폴더 밖" in capsys.readouterr().err


# 등록할 때도 정책 밖 결과 폴더는 묻기 전에 거부
def test_schedule_add_respects_output_limit(setup, tmp_path, monkeypatch):
    from da_app.schedule_cli import schedule_add
    local = f'[schedule]\nfile = "{plain(str(tmp_path))}/s.json"\noutput_dir = "/tmp/da014-결과"\n[tools.create]\noutput_dir = "/tmp/da014-저장"\n'
    monkeypatch.setattr("da_app.schedule_cli.protected_paths", lambda **_: [])
    config = load_config(setup(local=local, policy='[output]\nwithin = ["/tmp/da014-저장"]\n'))
    asked:list = []
    with pytest.raises(ConfigError, match="저장 폴더 밖"):
        schedule_add(config=config, args=SimpleNamespace(recipe="", question="q", every="매일 09:00", config=None), read_yes=lambda text: asked.append(text),
                     scheduler=SimpleNamespace(name="cron"), is_terminal=True)
    assert asked == []


def test_locked_web_port(setup):
    commands = cli.Commands.__new__(cli.Commands)
    commands.config = load_config(setup(policy='[fixed]\n"web.port" = 8770\n'))
    commands.args = SimpleNamespace(port=9000)
    with pytest.raises(ConfigError, match="--port"):
        commands.web()


#----------------------------------------------------------------------
# 문서중앙화 : 금지했으면 연결 · 색인 명령도 안 됨
#----------------------------------------------------------------------
def _commands(config):
    commands = cli.Commands.__new__(cli.Commands)
    commands.config = config
    calls:list = []
    commands._run = lambda value: calls.append(value) or "내 폴더"
    commands.app = SimpleNamespace(approve_mpower=lambda: "연결", mpower=SimpleNamespace(
        link=SimpleNamespace(can_index=lambda: True, can_save=lambda: False)))
    commands._sync_mpower = lambda: calls.append("맞추기")
    commands._index_mpower = lambda folder: calls.append("색인")
    return commands, calls


def test_denied_mpower_cannot_connect_or_index(setup, capsys):
    commands, calls = _commands(load_config(setup(policy='[tools]\ndeny = ["mpower", "mpower_save"]\n')))
    assert commands._connect_mpower() is False
    commands._run_mpower_command('/mpower index "규정"')
    assert calls == [] and capsys.readouterr().err.count("관리자 정책") == 2
    # 읽기만 막고 저장은 켠 정책 => 연결은 되지만 색인을 맞추지 않음
    commands, calls = _commands(load_config(setup(local='[tools]\nenabled = ["rag", "mpower_save"]\n', policy='[tools]\ndeny = ["mpower"]\n')))
    assert commands._connect_mpower() is True and calls == ["연결"]
    # 정책이 없으면 지금처럼
    setup.policy_path.unlink()
    commands, calls = _commands(load_config(setup()))
    commands._run_mpower_command('/mpower index "규정"')
    assert commands._connect_mpower() is True and calls == ["색인", "연결", "맞추기"]


#######################################################################################################
# US3 — 보이기 · 기록
#######################################################################################################
def test_doctor_row_shows_everything(setup, tmp_path):
    local = '[mpower]\nallow_external_llm = true\n[agent]\nmax_tool_calls = 30\n[tools]\nenabled = ["rag", "read", "mpower_save"]\n[tools.read]\nread_roots = ["/tmp"]\n'
    policy = ('name = "시험 정책"\n[fixed]\n"mpower.allow_external_llm" = false\n[agent]\nmax_tool_calls = 15\n[tools]\ndeny = ["mpower_save"]\n'
              '[read_roots]\nwithin = ["/없는곳"]\n')
    row = _policy_row(load_config(setup(local=local, policy=policy)))
    sha = read_policy(str(setup.policy_path)).sha256
    for text in [str(setup.policy_path), f'sha256:{sha[:12]}', "시험 정책", "잠긴 항목 4", "무시한 사용자 값 2", "mpower.allow_external_llm true → false",
                 "agent.max_tool_calls 30 → 15", "mpower_save (관리자가 끈 도구)", "/tmp ([tools.read])", "일반 사용자가 고칠 수 있습니다"]:
        if sys.platform == "win32" and text.startswith("일반 사용자"):     # 파일 주인 확인은 맥 · 리눅스만
            continue
        assert text in row["detail"], text
    data = json.loads(json.dumps(row, ensure_ascii=False))["policy"]    # --json 으로도 나감
    assert data["sha256"] == sha and data["overridden"][0]["user"] is True


# 관리자 것이고 남이 못 쓰는 파일 · 폴더면 주의가 없음. 폴더에만 쓸 수 있어도 주의
@pytest.mark.skipif(sys.platform == "win32", reason="1단계는 맥 · 리눅스만")
@pytest.mark.parametrize("file_state, folder_state, count", [((0, 0o100644), (0, 0o40755), 0), ((501, 0o100644), (0, 0o40755), 1),
                                                             ((0, 0o100664), (0, 0o40755), 1), ((0, 0o100644), (0, 0o40777), 1)])
def test_mode_warnings(monkeypatch, file_state, folder_state, count):
    def fake_stat(path):
        uid, mode = file_state if path.endswith("policy.toml") else folder_state
        return SimpleNamespace(st_uid=uid, st_mode=mode)
    monkeypatch.setattr(policy_module.os, "stat", fake_stat)
    monkeypatch.setattr(policy_module.os.path, "realpath", lambda path: path)
    assert len(policy_module._mode_warnings("/정책/policy.toml")) == count


def test_tools_command_marks_locked(setup, capsys):
    path = setup(local='[tools]\nenabled = ["rag"]\n', policy='[tools]\ndeny = ["mpower_save", "rag"]\n')
    assert cli.main(["tools", "--config", path]) == 0
    out = capsys.readouterr().out
    assert "rag  (정책으로 잠김" in out and "mpower_save  (정책으로 잠김 — 관리자가 끈 도구)" in out and "search_docs" not in out
    assert cli.main(["tools", "--json", "--config", path]) == 0
    assert [row["tool"] for row in json.loads(capsys.readouterr().out) if row.get("locked")] == ["rag", "mpower_save"]


def test_chat_and_web_start_notice(setup, monkeypatch, capsys):
    monkeypatch.setattr(cli.Commands, "run", lambda self: 0)
    path = setup(local='[tools]\nenabled = ["rag", "mpower_save"]\n', policy='[tools]\ndeny = ["mpower_save"]\n')
    for command, count in [("chat", 1), ("web", 1), ("status", 0)]:
        assert cli.main([command, "--config", path]) == 0
        assert capsys.readouterr().err.count("관리자 정책으로 꺼져 있습니다") == count


def test_policy_sha_in_run_record(setup, tmp_path):
    folder = str(tmp_path / "logs")
    config = load_config(setup(policy=""))
    commands = cli.Commands.__new__(cli.Commands)
    commands.config = {**config, "trace": {"dir": folder}}
    commands._make_recorder().write(question="q", result=AgentResult(run_id="aaaa"))
    JsonlRecorder(folder=folder).write(question="q", result=AgentResult(run_id="bbbb"))
    rows, _ = read_runs(folder)
    sha = policy_report(config).sha256
    assert rows[0]["policy_sha"] == sha and "policy_sha" not in rows[1]         # 정책이 없으면 칸이 없음 (예약 ID 칸과 같은 규칙)
    assert f'관리자 정책 {sha[:12]}' in format_run(rows[0], uses=[]) and "정책" not in format_run(rows[1], uses=[])


# 정책 때문에 늘어나는 시간 (SC-005 : 20ms 이하)
def test_policy_is_fast(setup):
    path = setup(policy='[fixed]\n"trace.save_text" = false\n[tools]\ndeny = ["mpower_save"]\n[read_roots]\nwithin = ["/tmp"]\n')
    def fastest()->float:
        times:list = []
        for _ in range(5):
            start_time = time.perf_counter()
            load_config(path)
            times.append(time.perf_counter() - start_time)
        return min(times)
    with_policy = fastest()
    setup.policy_path.unlink()
    assert with_policy - fastest() < 0.02
