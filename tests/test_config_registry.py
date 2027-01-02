#----------------------------------------------------------------------
# 설정 읽기 · 블록 등록 시험 (FR-011 ~ 017)
#----------------------------------------------------------------------
import os
import tomllib

import pytest

from da_app.config import DEFAULT_CONFIG_PATH, check_db_name, find_old_settings, load_config
from da_app.registry import load_blocks
from da_core import ConfigError


def _blocks(enabled, **sections):
    config = {"enabled": enabled, **sections}
    ports = {"doc_search": object(), "doc_indexer": object()}
    return load_blocks(tools_config=config, ports=ports, groups=["all"], index_groups=["all"], notify=print)


ECHO = {"block": "fakes:EchoToolBlock"}
RAG = {"block": "da_tool_rag:RagToolBlock"}


def test_default_config_is_complete_and_independent():
    config = load_config()
    assert os.path.isabs(config["parser"]["lib_path"])
    # [bong][2026-12-23] grade 는 이 컴퓨터에서 등급 검사를 켰는지에 따라 있거나 없음 (DA-018)
    # [bong][2027-01-01] image 는 기본 켜짐이라 그림 모델이 있는 컴퓨터에만 있음 (DA-045)
    # [bong][2027-01-02] audio 도 기본 켜짐이라 음성 모델이 있는 컴퓨터에만 있음 (DA-049)
    assert [name for name in config["tools"]["enabled"] if name not in ["grade", "image", "audio"]] == ["rag", "index", "shell", "read", "create", "survey"]    # [bong][2026-12-19] DA-004
    with open(DEFAULT_CONFIG_PATH, encoding="utf-8") as f:
        values = [line.split("#")[0] for line in f]                 # 주석을 뺀 값만
    assert not any("AgenticRAG" in value for value in values)       # 실행에 AgenticRAG 폴더가 필요 없음


# [bong][2027-01-02] 음성 · 회의록 · 알림 · 메일 · 하던 일 · 조사 보고는 기본 켜짐 (사용자 결정). 이 컴퓨터의 config.local.toml 은 보지 않음
@pytest.mark.parametrize("keys", [("tools", "audio"), ("tools", "survey"), ("web", "voice"), ("web", "recording"), ("care",), ("mail",), ("worklog",), ("research",)])
def test_daily_features_are_on_by_default(keys):
    with open(DEFAULT_CONFIG_PATH, "rb") as f:
        section = tomllib.load(f)
    for key in keys:
        section = section[key]
    assert section["enabled"] is True


def test_local_config_env_and_relative_path(tmp_path, monkeypatch):
    with open(DEFAULT_CONFIG_PATH, encoding="utf-8") as f:
        text = f.read()
    config_dir = tmp_path / "config"
    config_dir.mkdir()
    (config_dir / "config.toml").write_text(text, encoding="utf-8")
    (config_dir / "config.local.toml").write_text('[llm]\napi_key = "env:DA_TEST_KEY"\n', encoding="utf-8")
    with pytest.raises(ConfigError, match="DA_TEST_KEY"):
        load_config(str(config_dir / "config.toml"))
    monkeypatch.setenv("DA_TEST_KEY", "k")
    config = load_config(str(config_dir / "config.toml"))
    assert config["llm"]["api_key"] == "k"
    assert config["llm"]["model"]                                   # 같은 절의 다른 값은 남음
    assert config["trace"]["dir"] == str(tmp_path / "logs")


# 예전 설정이 남아 있어도 멈추지 않고, 쓰지 않는다고 알림 (DA-007 US5)
def test_old_settings_are_noticed_not_refused(tmp_path):
    assert find_old_settings(load_config()) == []
    config_dir = tmp_path / "config"
    config_dir.mkdir()
    with open(DEFAULT_CONFIG_PATH, encoding="utf-8") as f:
        (config_dir / "config.toml").write_text(f.read(), encoding="utf-8")
    (config_dir / "config.local.toml").write_text(
        '[parser]\nbinding_dir = "../예전"\n[mpower]\nuse_connector = false\nbase_url = "https://mpower.example.com"\nstate_file = "a.json"\n'
        '[tools.mpower]\nmax_items = 10\nindex_top_k = 3\n', encoding="utf-8")
    config = load_config(str(config_dir / "config.toml"))
    notices = find_old_settings(config)
    found = [notice.split(" 은(는)")[0] for notice in notices]
    assert found == ["설정 [parser].binding_dir", "설정 [mpower].use_connector", "설정 [mpower].base_url", "설정 [mpower].state_file",
                     "설정 [tools.mpower].max_items"]
    assert "늘 커넥터 프로그램을 거칩니다" in notices[1]
    assert config["tools"]["mpower"]["index_top_k"] == 3            # 지금도 쓰는 값은 그대로


@pytest.mark.parametrize("name", ["agentic_rag_sdp07", "Agentic_RAG", ""])
def test_agentic_rag_db_is_refused(name):
    with pytest.raises(ConfigError):
        check_db_name(name)


def test_new_block_needs_only_config():
    blocks = _blocks(["rag", "echo"], rag=RAG, echo=ECHO)
    assert [tool.name for loaded in blocks for tool in loaded.tools] == ["search_docs", "get_document", "echo"]
    assert [loaded.info.name for loaded in _blocks(["rag"], rag=RAG, echo=ECHO)] == ["rag"]


@pytest.mark.parametrize("enabled, sections, message", [
    (["a", "b"], {"a": ECHO, "b": ECHO}, "겹침"),
    (["a"], {}, "block"),
    (["a"], {"a": {"block": "no_such_module:X"}}, "불러올 수 없음"),
    (["a"], {"a": {"block": "fakes:LyingToolBlock"}}, "도구 목록이 다름"),
])
def test_wrong_blocks_are_refused(enabled, sections, message):
    with pytest.raises(ConfigError, match=message):
        _blocks(enabled, **sections)
