#----------------------------------------------------------------------
# 문서중앙화 도구 · 연결 명령 시험 — 가짜 커넥터로 (DA-005 · DA-007)
# - 둘러보기 · 찾기 · 읽기 자체는 커넥터 프로젝트에서 시험한다
#----------------------------------------------------------------------
import logging
import os
import re

import pytest
from langchain_core.messages import AIMessage

from da_adapters import ConnectorHome, JsonlRecorder
from da_agent import DocAgent
from da_agent.citation import check_citations
from da_app import cli, mpower_reader
from da_app.app import App
from da_app.config import load_config
from da_app.doctor import run_doctor
from da_app.mpower_reader import ConnectorReader
from da_app.mpower_setup import check_text_stays_inside, is_internal_address
from da_app.registry import load_blocks
from da_core import RUN_SCOPE, MpowerError, RunScope
from fake_connector import CONTROL_KEY, FakeConnector, Person
from fakes import call, scripted

MPOWER_TOOLS = {"enabled": ["mpower"], "mpower": {"block": "da_tool_mpower.block:MpowerToolBlock"}}


@pytest.fixture
def server(tmp_path):
    fake = FakeConnector(tmp_path / "home")
    yield fake
    fake.close()


@pytest.fixture
def person(server):
    someone = Person()
    someone.connector = server
    return someone


# 아직 연결하지 않은 읽기 쪽
@pytest.fixture
def reader(server, person):
    made = ConnectorReader(max_reads_per_question=2, notify=print, home=ConnectorHome(server.home_folder))
    made.link.open_browser = person.open_browser
    return made


def make_agent(reader, notices, *script):
    blocks = load_blocks(tools_config=MPOWER_TOOLS, ports={"mpower": reader}, groups=["all"], index_groups=["all"], notify=notices.append)
    model = scripted(*script)
    return DocAgent(model=model, blocks=blocks, settings={"max_model_calls": 8, "max_tool_calls": 6}, notify=notices.append), model


#######################################################################################################
# 에이전트 · 비밀 · 인용 (FR-001 · 003 · 008 · 011 · 018 · 020, US5)
#######################################################################################################
async def test_secrets_never_reach_model_screen_or_log(server, reader, tmp_path, capsys, caplog):
    caplog.set_level(logging.DEBUG)
    notices:list = []
    await reader.connect()

    # 목록 → 검색 → 읽기 → 오류까지 한 번에
    def read_found(messages):
        return call("mpower_read", file=re.search(r"m_[0-9a-f]{16}", messages[-1].content).group(0))
    agent, model = make_agent(reader, notices, call("mpower_list", folder="신제품 기획/재무"), call("mpower_search", query="원가분석"), read_found,
                              call("mpower_read", file="m_0000000000000000"), AIMessage(content="끝"))
    result = await agent.ask("문서중앙화에서 원가 문서 찾아 읽어줘")
    JsonlRecorder(folder=str(tmp_path / "logs"), save_text=True).write(question="q", result=result)
    assert [item.ok for item in result.tool_calls] == [True, True, True, False]
    everything = [str(seen["messages"]) for seen in model.seen] + notices + [result.model_dump_json(), caplog.text]
    everything += [next((tmp_path / "logs").glob("*.jsonl")).read_text(encoding="utf-8")] + list(capsys.readouterr()) + [repr(reader)]
    assert "원가는 100원" in "".join(everything)
    for secret in ["SECRET", CONTROL_KEY, "F_M1", "0:P1A"]:
        assert [text[max(0, text.find(secret) - 80):text.find(secret) + 40] for text in everything if secret in text] == [], secret
    await reader.disconnect()


async def test_tools_have_no_server_arguments(reader):
    blocks = load_blocks(tools_config=MPOWER_TOOLS, ports={"mpower": reader}, groups=[], index_groups=[], notify=print)
    arguments = {built.name: sorted(built.args) for built in blocks[0].tools}
    assert arguments == {"mpower_list": ["folder", "offset"], "mpower_search": ["folder", "in_content", "query"],
                         "mpower_read": ["file", "offset"]}
    assert all(spec.side_effect == "read" and not spec.for_subagents for spec in blocks[0].info.tools)


async def test_citations_of_mpower_files(reader):
    await reader.connect()
    number = re.search(r"m_[0-9a-f]{16}", await reader.search(query="원가분석")).group(0)
    agent, _ = make_agent(reader, [], call("mpower_search", query="원가분석"), call("mpower_read", file=number),
                          AIMessage(content=f'100원입니다 [{number}] [m_00000000000000ff]'))
    result = await agent.ask("원가분석 읽어줘")
    assert result.bad_citations == ["m_00000000000000ff"] and result.citation_ok is False
    assert (result.evidence[0].title, result.evidence[0].section_path) == ("원가분석_v3.txt", "문서중앙화: /프로젝트/신제품 기획/재무")
    assert check_citations("m_total m_count", [])[2] is None            # 코드 글의 변수 이름은 인용이 아님
    await reader.disconnect()


async def test_not_connected_tells_to_connect(server, reader):
    agent, model = make_agent(reader, [], call("mpower_list"), AIMessage(content="연결하세요"))
    await agent.ask("내 문서함 보여줘")
    assert "/connect mpower" in model.seen[-1]["messages"][-1].content and server.received == []


# 질문 하나에 읽을 파일 수 => 커넥터는 질문의 처음과 끝을 모르므로 여기서 센다 (FR-021)
async def test_reads_per_question_are_limited(server, reader):
    await reader.connect()
    numbers = re.findall(r"\[(m_[0-9a-f]{16})\]", await reader.search(query="원가 메모 회의록"))
    token = RUN_SCOPE.set(RunScope())
    for number in numbers[:2]:
        assert not (await reader.read(file=number)).startswith("오류:")
    server.reset_count()
    assert "2개까지만" in await reader.read(file=numbers[2]) and server.works == []
    assert not (await reader.read(file=f'[{numbers[0]}]')).startswith("오류:")     # 같은 파일은 다시 읽어도 됨
    RUN_SCOPE.reset(token)
    await reader.disconnect()


#######################################################################################################
# 조립 · CLI (US1 · US5-4 · FR-006 · 007)
#######################################################################################################
@pytest.mark.parametrize("url, is_inside", [("http://127.0.0.1:8085/v1", True), ("http://localhost/v1", True), ("http://10.1.2.3/v1", True),
                                            ("http://[::1]/v1", True), ("https://api.example.com/v1", False), ("http://8.8.8.8/v1", False),
                                            ("http://llm.corp/v1", True), ("http://127.0.0.1.example.com/v1", False), ("", False)])
def test_internal_address(url, is_inside):
    assert is_internal_address(url=url, internal_hosts=["LLM.corp"]) is is_inside


def test_external_model_or_trace_is_refused():
    config = {"llm": {"base_url": "https://api.example.com/v1"}, "mpower": {}}
    with pytest.raises(MpowerError, match="밖으로"):
        check_text_stays_inside(config)
    config["mpower"]["allow_external_llm"] = True
    check_text_stays_inside(config)
    with pytest.raises(MpowerError, match="외부 추적"):
        check_text_stays_inside({"llm": {"base_url": "http://127.0.0.1/v1"}, "trace": {"allow_external": True}})


# 설정을 시험용으로 바꾼 CLI
@pytest.fixture
def cli_config(server, person, tmp_path, monkeypatch):
    config = load_config()
    config["tools"]["enabled"] = ["mpower"]
    config["trace"]["dir"] = str(tmp_path / "logs")
    monkeypatch.setenv("MPOWER_CONNECTOR_HOME", server.home_folder)
    monkeypatch.setattr(cli, "load_config", lambda path: config)
    original = mpower_reader.ConnectorLink
    monkeypatch.setattr(mpower_reader, "ConnectorLink", lambda **options: original(**options, open_browser=person.open_browser))
    return config


def type_lines(monkeypatch, lines):
    remaining = list(lines)
    monkeypatch.setattr("builtins.input", lambda prompt="": remaining.pop(0))


def test_chat_connects_and_disconnects(server, person, cli_config, monkeypatch, capsys):
    type_lines(monkeypatch, ["/connect mpower", "/disconnect mpower", "/disconnect mpower", "/connect", "/connect mpower", "종료"])
    assert cli.main(["chat"]) == 0
    output = "".join(capsys.readouterr())
    assert output.count("확인 문자:") == 2 and "볼 수 있는 곳: 내 폴더 · 프로젝트" in output
    assert "연결을 끊었습니다" in output and "연결되어 있지 않습니다" in output and "이렇게 쓰세요" in output
    assert [f'확인 문자: {page["letters"]}' in output for page in person.pages] == [True, True]     # 허용 화면과 같은 글자
    assert "비밀번호" not in output and "SECRET" not in output
    assert server.grants == {}                                          # 프로그램을 끝낼 때도 스스로 끊음


# 회사 밖의 모델이면 커넥터에 묻기 전에 거절
def test_connect_needs_internal_model(server, cli_config, capsys):
    cli_config["llm"]["base_url"] = "https://api.example.com/v1"
    assert cli.main(["ask", "--connect", "내 문서함 보여줘"]) == 2
    assert "밖으로" in capsys.readouterr().err and server.received == []


# 커넥터가 없어도 다른 기능은 그대로, 문서중앙화를 쓰려 하면 설치하라고 안내 (US2-3)
def test_without_connector(tmp_path, cli_config, monkeypatch, capsys):
    monkeypatch.setenv("MPOWER_CONNECTOR_HOME", str(tmp_path / "없음"))
    type_lines(monkeypatch, ["/connect mpower", "종료"])
    assert cli.main(["chat"]) == 0 and "커넥터를 설치해 한 번 켠 뒤" in capsys.readouterr().err
    assert cli.main(["tools"]) == 0 and "mpower_list" in capsys.readouterr().out
    assert not os.path.exists(tmp_path / "없음")                          # 커넥터의 자료 폴더를 만들지도 않음


def test_mpower_is_off_by_default():
    config = load_config()
    assert "mpower" not in config["tools"]["enabled"]
    app = App(config=config, notify=print)
    assert "mpower_list" not in [tool.name for loaded in app.load_blocks() for tool in loaded.tools]


#----------------------------------------------------------------------
# 점검(doctor) => 커넥터의 판과 약속 번호를 보이고, 번호가 다르면 실패
#----------------------------------------------------------------------
async def connector_row(config)->dict:
    app = App(config=config, notify=print)
    for name in ["llm", "embed", "rerank"]:                             # 다른 서버는 부르지 않게 닫힌 번호로
        config[name]["base_url" if name == "llm" else "url"] = "http://127.0.0.1:9/v1"
    rows = await run_doctor(app=app, tracing_before=[])
    return next(row for row in rows if row["name"] == "문서중앙화 커넥터")


async def test_doctor_shows_contract(server, cli_config, monkeypatch):
    async def skip(app):
        return ""
    for name in ["_check_mongo", "_check_parser"]:
        monkeypatch.setattr(f'da_app.doctor.{name}', skip)
    row = await connector_row(cli_config)
    assert row["ok"] and "판 0.2.0 · 약속 번호 1" in row["detail"]
    server.contract = 2
    row = await connector_row(cli_config)
    assert not row["ok"] and "deepagent를 새로 설치하세요" in row["detail"]
    server.close()
    row = await connector_row(cli_config)
    assert row["ok"] and "꺼져 있습니다" in row["detail"]                    # 꺼진 것은 실패가 아님 (/connect 하면 켜짐)
