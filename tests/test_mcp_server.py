#----------------------------------------------------------------------
# 검색 · 근거 도구 MCP 서버 시험 (DA-017) — 모델 서버 · DB 없이 (메모리 저장소 + SDK 의 클라이언트)
#----------------------------------------------------------------------
import asyncio
import contextlib
import copy
import json
import os
import sys

import httpx2                       # mcp 가 함께 깔음
import pytest
import uvicorn
from mcp import Client, StdioServerParameters
from mcp.client.streamable_http import streamable_http_client
from mcp.types import Implementation

from da_adapters import JsonlRecorder, read_runs
from da_app.cli import main
from da_app.config import DEFAULT_CONFIG_PATH, load_config
from da_app.history import filter_runs, format_run
from da_app.mcp_server import (CallLimiter, McpRefused, build_http_app, build_mcp_server, check_mcp_clients, http_settings, open_listener,
                               select_exposed)
from da_app.policy import LOCKED_TEXT
from da_app.registry import block_infos
from da_core import BlockContext, BlockInfo, ToolSpec
from da_retrieve import Retriever
from da_tool_rag import RagToolBlock
from fakes import FakeEmbedder, FakeReranker, FakeStore

SECRET_QUERY = "출장비한도비밀낱말"


#----------------------------------------------------------------------
# 문서 두 개(모두 · 인사팀)가 든 저장소와 도구
#----------------------------------------------------------------------
def add_document(store:FakeStore, doc_id:str, group:str, text:str):
    store.documents[doc_id] = {"_id": doc_id, "title": f'{doc_id}.md', "acl_groups": [group], "status": "ok", "content_hash": "h"}
    store.chunks[doc_id] = [{"_id": f'{doc_id}#0', "doc_id": doc_id, "doc_title": f'{doc_id}.md', "text": text, "section_id": 1,
                             "body_hash": doc_id, "acl_groups": [group]}]
    store.texts[doc_id] = text


class Desk:
    def __init__(self, folder, groups=("all",), save_text=False, max_calls=60):
        self.folder = str(folder)
        self.store = FakeStore()
        self.reranker = FakeReranker()
        add_document(self.store, "d_open", "all", "출장비 한도는 하루 7만원")
        add_document(self.store, "d_hr", "hr", "출장비 인사팀 전용 내용")
        retriever = Retriever(store=self.store, embedder=FakeEmbedder(), reranker=self.reranker)
        self.notices:list = []
        context = BlockContext(settings={}, ports={"doc_search": retriever}, groups=list(groups), index_groups=["all"], notify=self.notices.append)
        self.tools = RagToolBlock().build_tools(context)
        self.server = build_mcp_server(tools=self.tools, limiter=CallLimiter(max_calls), notify=self.notices.append,
                                       recorder=JsonlRecorder(folder=self.folder, save_text=save_text))

    def client(self)->Client:
        return Client(self.server, client_info=Implementation(name="시험 클라이언트", version="1"))

    def rows(self)->list[dict]:
        return read_runs(self.folder)[0]


def text_of(result)->str:
    assert len(result.content) == 1
    return result.content[0].text


#######################################################################################################
# 내보낼 도구 고르기 · 켜도 되는지
#######################################################################################################
def test_select_exposed_reasons():
    infos = {"rag": BlockInfo(name="rag", tools=[ToolSpec(name="search_docs")]),
             "shell": BlockInfo(name="shell", tools=[ToolSpec(name="bash")]),
             "document": BlockInfo(name="document", tools=[ToolSpec(name="create_document", side_effect="write")]),
             "mail": BlockInfo(name="mail", tools=[ToolSpec(name="send_mail", side_effect="external")]),
             "mpower": BlockInfo(name="mpower", tools=[ToolSpec(name="mpower_find")])}
    result = select_exposed(infos=infos, allow_list=["search_docs", "search_docs", "bash", "create_document", "send_mail", "mpower_find", "none"])
    assert result.exposed == ["search_docs"]
    assert result.blocks == ["rag"]
    assert result.skipped == [("bash", "내보내기 금지 도구"), ("create_document", "쓰기"), ("send_mail", "외부로 보냄"),
                              ("mpower_find", "내보내기 금지 도구"), ("none", "켜진 블록에 없음")]


def test_default_config_exposes_two_and_is_off():
    config = load_config(DEFAULT_CONFIG_PATH)
    assert config["mcp_server"]["enabled"] is False
    assert config["mcp_server"]["clients_internal_only"] is False
    exposure = select_exposed(infos=block_infos(config["tools"]), allow_list=config["mcp_server"]["tools"])
    assert exposure.exposed == ["search_docs", "get_document"] and exposure.skipped == []


def make_config(**section)->dict:
    return {"mcp_server": {"enabled": True, "clients_internal_only": True, **section}, "mpower": {}, "trace": {},
            "embed": {"url": "http://127.0.0.1:1"}, "rerank": {"url": "http://127.0.0.1:2"}}


def test_check_clients_ok():
    check_mcp_clients(make_config())
    config = make_config(clients_internal_only=False)
    config["mpower"]["allow_external_llm"] = True           # 밖으로 보내도 된다고 정한 곳
    check_mcp_clients(config)


@pytest.mark.parametrize("change, words", [
    ({"mcp_server": {"enabled": False}}, "꺼져 있습니다"),
    ({"mcp_server": {"clients_internal_only": False}}, "clients_internal_only = true"),
    ({"trace": {"allow_external": True}}, "외부 추적"),
    ({"embed": {"url": "https://embed.example.com"}}, "임베딩"),
    ({"rerank": {"url": "https://rerank.example.com"}}, "리랭커"),
    ({"mcp_server": {"transport": "sse"}}, "transport"),
    ({"mcp_server": {"enabled": "true"}}, "enabled"),
    ({"mcp_server": {"tools": "search_docs"}}, "tools"),
    ({"mcp_server": {"max_calls_per_minute": 0}}, "max_calls_per_minute")])
def test_check_clients_refused(change, words):
    config = copy.deepcopy(make_config())
    for section, values in change.items():
        config[section].update(values)
    with pytest.raises(McpRefused, match=words):
        check_mcp_clients(config)


#######################################################################################################
# [bong][2026-12-24] HTTP 로 켜도 되는지 (US4 · FR-011)
#######################################################################################################
GOOD_TOKEN = "t0ken-" + "a1B2c3D4" * 4


def http_section(monkeypatch, **changes)->dict:
    monkeypatch.setenv("MCP_TOKEN_TEST", GOOD_TOKEN)
    return make_config(**{"transport": "http", "host": "127.0.0.1", "port": 8771, "token": "env:MCP_TOKEN_TEST", **changes})


@pytest.mark.parametrize("host", ["127.0.0.1", "localhost", "::1", "10.20.30.40", "192.168.0.5", "172.16.3.1"])
def test_http_host_allowed(monkeypatch, host):
    config = http_section(monkeypatch, host=host)
    check_mcp_clients(config)
    assert http_settings(config) == {"host": host, "port": 8771, "token": GOOD_TOKEN}


# 0.0.0.0 · :: 은 이 컴퓨터의 모든 주소라, 공인 주소가 있으면 밖에서도 붙음
@pytest.mark.parametrize("changes, words", [
    ({"host": "8.8.8.8"}, "host"), ({"host": "0.0.0.0"}, "host"), ({"host": "::"}, "host"), ({"host": "2001:4860:4860::8888"}, "host"),
    ({"host": "::ffff:8.8.8.8"}, "host"), ({"host": "mcp.example.com"}, "host"), ({"host": ""}, "host"), ({"host": 5}, "host"),
    ({"port": 0}, "port"), ({"port": "8771"}, "port"), ({"port": True}, "port"), ({"port": 70000}, "port"),
    ({"token": ""}, "token"), ({"token": GOOD_TOKEN}, "env:"), ({"token": "env:MCP_TOKEN_NONE"}, "MCP_TOKEN_NONE"), ({"token": 7}, "token")])
def test_http_refused(monkeypatch, changes, words):
    with pytest.raises(McpRefused, match=words) as caught:
        http_settings(http_section(monkeypatch, **changes))
    assert GOOD_TOKEN not in str(caught.value)                      # 파일에 바로 적은 토큰을 화면에 다시 보이지 않음


@pytest.mark.parametrize("token", ["짧은토큰", "short", "a" * 23, " " * 40, "토큰은영문숫자만됩니다" * 4, "a" * 30 + "\n" + "b" * 10])
def test_http_token_shape(monkeypatch, token):
    config = http_section(monkeypatch)
    monkeypatch.setenv("MCP_TOKEN_TEST", token)
    with pytest.raises(McpRefused, match="24자"):
        http_settings(config)


# 토큰의 환경변수가 없는 창에서도 다른 명령은 됨. 기본 설정은 stdio
def test_token_is_not_read_by_other_commands(monkeypatch):
    monkeypatch.delenv("DEEPAGENT_MCP_TOKEN", raising=False)
    config = load_config(DEFAULT_CONFIG_PATH)
    assert config["mcp_server"]["transport"] == "stdio" and config["mcp_server"]["host"] == "127.0.0.1"
    assert config["mcp_server"]["token"] == "env:DEEPAGENT_MCP_TOKEN"


#######################################################################################################
# [bong][2026-12-24] HTTP 서버 — 실제로 띄워서 (US4)
#######################################################################################################
@contextlib.asynccontextmanager
async def http_desk(desk:"Desk"):
    listener = open_listener(host="127.0.0.1", port=0)              # 0 = 빈 포트 아무거나
    port = listener.getsockname()[1]
    app = build_http_app(server=desk.server, host="127.0.0.1", port=port, token=GOOD_TOKEN, notify=desk.notices.append)
    server = uvicorn.Server(uvicorn.Config(app, log_level="warning", access_log=False, timeout_graceful_shutdown=1))
    task = asyncio.create_task(server.serve(sockets=[listener]))
    while not server.started:
        await asyncio.sleep(0.01)
    try:
        yield f'http://127.0.0.1:{port}/mcp'
    finally:
        server.should_exit = True
        await task


def http_client(url:str, token:str=GOOD_TOKEN)->Client:
    transport = streamable_http_client(url, http_client=httpx2.AsyncClient(headers={"Authorization": f'Bearer {token}'}))
    return Client(transport, client_info=Implementation(name="사내 챗봇", version="1"), read_timeout_seconds=20)


async def test_http_same_as_stdio(tmp_path):
    desk = Desk(tmp_path)
    async with http_desk(desk) as url, http_client(url) as client:
        assert [tool.name for tool in (await client.list_tools()).tools] == ["search_docs", "get_document"]
        found = await client.call_tool("search_docs", {"query": "출장비 한도"})
        hidden = await client.call_tool("get_document", {"doc_id": "d_hr"})
    assert text_of(found) == await desk.tools[0].ainvoke({"query": "출장비 한도"})
    assert hidden.is_error is True
    assert [row["client"] for row in desk.rows()] == ["사내 챗봇", "사내 챗봇"]


HELLO = {"jsonrpc": "2.0", "id": 1, "method": "initialize",
         "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "x", "version": "1"}}}


async def test_http_token_and_host(tmp_path):
    desk = Desk(tmp_path)
    accept = {"accept": "application/json, text/event-stream"}
    good = {**accept, "authorization": f'Bearer {GOOD_TOKEN}'}
    async with http_desk(desk) as url, httpx2.AsyncClient() as web:
        async def status(headers, method="POST", address=url)->int:
            body = HELLO if method == "POST" else None
            return (await web.request(method, address, json=body, headers=headers)).status_code

        assert await status(good) == 200
        assert await status({**accept, "authorization": f'bearer {GOOD_TOKEN}'}) == 200             # 방식 이름은 대소문자를 가리지 않음
        wrong_heads = [None, "", GOOD_TOKEN, f'Basic {GOOD_TOKEN}', "Bearer", f'Bearer {GOOD_TOKEN}x', f'Bearer {GOOD_TOKEN[:-1]}']
        for head in wrong_heads:
            headers = accept if head is None else {**accept, "authorization": head}
            assert await status(headers) == 401, head
        assert await status({**accept, "authorization": "Bearer 토큰".encode()}) == 401
        for method in ["GET", "DELETE"]:
            assert await status(accept, method=method) == 401
        assert await status(accept, address=url + "?token=" + GOOD_TOKEN) == 401                    # 주소에 적은 토큰은 안 받음 (기록에 남기 쉬움)
        assert await status(accept, address=url.replace("/mcp", "/other")) == 401                   # 없는 주소도 토큰부터
        assert await status({**good, "host": "evil.example"}) == 421                                # DNS 리바인딩
        assert await status({**good, "origin": "http://evil.example"}) == 403                       # 다른 웹 화면에서 부름
        denied = await web.post(url, json=HELLO, headers=accept)
        assert denied.headers["www-authenticate"] == "Bearer" and GOOD_TOKEN not in denied.text
    assert desk.rows() == []                                                                        # 도구까지 가지 않음
    refused = [text for text in desk.notices if "토큰" in text]
    assert len(refused) == 1 and "127.0.0.1" in refused[0] and GOOD_TOKEN not in refused[0]          # 알림은 1분에 한 줄


def test_listener_busy():
    first = open_listener(host="127.0.0.1", port=0)
    try:
        with pytest.raises(McpRefused, match="열 수 없습니다"):
            open_listener(host="127.0.0.1", port=first.getsockname()[1])
    finally:
        first.close()


def test_limiter_window():
    now = [0.0]
    limiter = CallLimiter(max_calls=2, clock=lambda: now[0])
    assert [limiter.take(), limiter.take(), limiter.take()] == [True, True, False]
    now[0] = 60.0
    assert limiter.take() is True


#######################################################################################################
# 서버 (US1 · US3)
#######################################################################################################
async def test_list_tools_same_as_cli(tmp_path):
    desk = Desk(tmp_path)
    async with desk.client() as client:
        tools = (await client.list_tools()).tools
    assert [tool.name for tool in tools] == ["search_docs", "get_document"]
    for shown, original in zip(tools, desk.tools):
        assert shown.description == original.description
        assert shown.input_schema == original.tool_call_schema.model_json_schema()
        assert shown.annotations.read_only_hint is True


async def test_result_same_as_cli(tmp_path):
    desk = Desk(tmp_path)
    async with desk.client() as client:
        found = await client.call_tool("search_docs", {"query": "출장비 한도"})
        opened = await client.call_tool("get_document", {"doc_id": "[d_open]"})
    assert found.is_error is False and opened.is_error is False
    assert text_of(found) == await desk.tools[0].ainvoke({"query": "출장비 한도"})
    assert text_of(opened) == await desk.tools[1].ainvoke({"doc_id": "[d_open]"})
    assert "[d_open]" in text_of(found) and "7만원" in text_of(opened)


# 그룹은 켤 때 정한 것만 => 클라이언트가 인자로 넣어도 그대로
async def test_groups_fixed_at_start(tmp_path):
    desk = Desk(tmp_path)
    async with desk.client() as client:
        found = await client.call_tool("search_docs", {"query": "출장비", "groups": ["hr"]})
        opened = await client.call_tool("get_document", {"doc_id": "d_hr", "groups": ["hr"]})
        tools = (await client.list_tools()).tools
    assert "인사팀" not in text_of(found) and "d_hr" not in text_of(found)
    assert opened.is_error is True and "인사팀" not in text_of(opened)
    for tool in tools:
        assert "groups" not in tool.input_schema["properties"]

    async with Desk(tmp_path, groups=("hr", "all")).client() as client:
        assert "인사팀" in text_of(await client.call_tool("search_docs", {"query": "출장비"}))


async def test_errors_keep_server_running(tmp_path):
    desk = Desk(tmp_path)
    async with desk.client() as client:
        unknown = await client.call_tool("bash", {"command": "ls"})
        wrong = await client.call_tool("search_docs", {"query": "출장비", "top_k": "많이많이"})
        missing = await client.call_tool("get_document", {"doc_id": "d_none"})
        empty = await client.call_tool("search_docs", {"query": " "})
        file_id = await client.call_tool("get_document", {"doc_id": "[f_0123]"})
        desk.store.is_down = True
        down = await client.call_tool("search_docs", {"query": "출장비"})
        desk.store.is_down = False
        again = await client.call_tool("search_docs", {"query": "출장비"})
    for result in [unknown, wrong, missing, empty, file_id, down]:
        assert result.is_error is True
        assert text_of(result).startswith("오류:") and "\n" not in text_of(result)
    assert "이 서버에 없는 도구" in text_of(unknown)
    assert "top_k" in text_of(wrong) and "많이많이" not in text_of(wrong)
    assert "이 서버에서 열 수 없습니다" in text_of(file_id)
    assert "문서 검색을 쓸 수 없습니다" in text_of(down)
    assert again.is_error is False


async def test_degraded_line(tmp_path):
    desk = Desk(tmp_path)
    desk.reranker.is_down = True
    async with desk.client() as client:
        result = await client.call_tool("search_docs", {"query": "출장비"})
    assert result.is_error is False
    assert text_of(result).endswith("(빠진 기능: rerank)")
    assert desk.rows()[0]["degraded"] == ["rerank"]


async def test_unexpected_error_hides_details(tmp_path):
    desk = Desk(tmp_path)

    async def broken(*args, **kwargs):
        raise RuntimeError("mongodb://user:pw@host")
    desk.store.get_document = broken
    async with desk.client() as client:
        result = await client.call_tool("get_document", {"doc_id": "d_open"})
    assert result.is_error is True and "mongodb" not in text_of(result)


async def test_call_limit(tmp_path):
    desk = Desk(tmp_path, max_calls=1)
    async with desk.client() as client:
        first = await client.call_tool("search_docs", {"query": "출장비"})
        second = await client.call_tool("search_docs", {"query": "출장비"})
    assert first.is_error is False
    assert second.is_error is True and "호출이 너무 잦습니다" in text_of(second)
    assert [row["status"] for row in desk.rows()] == ["ok", "error"]


#######################################################################################################
# 실행 기록 (US3)
#######################################################################################################
async def test_record_without_query(tmp_path):
    desk = Desk(tmp_path)
    async with desk.client() as client:
        await client.call_tool("search_docs", {"query": f'출장비 {SECRET_QUERY}'})
        await client.call_tool("get_document", {"doc_id": "d_open"})
    rows = desk.rows()
    assert len(rows) == 2
    for row in rows:
        assert row["source"] == "mcp" and row["client"] == "시험 클라이언트" and row["schema"] == 1
        assert row["question_chars"] == 0 and row["model_calls"] == 0 and len(row["tool_calls"]) == 1
        assert [item["doc_id"] for item in row["evidence"]] == ["d_open"]
    assert rows[0]["run_id"] != rows[1]["run_id"]
    assert rows[0]["tool_calls"][0]["args"] == ["query"]
    assert SECRET_QUERY not in json.dumps(rows, ensure_ascii=False)
    assert "출처 mcp 시험 클라이언트" in format_run(row=rows[0], uses=[])


async def test_record_query_when_save_text(tmp_path):
    desk = Desk(tmp_path, save_text=True)
    async with desk.client() as client:
        await client.call_tool("search_docs", {"query": SECRET_QUERY})
    assert desk.rows()[0]["tool_calls"][0]["args"] == {"query": SECRET_QUERY}


async def test_record_failure_keeps_result(tmp_path):
    (tmp_path / "logs").write_text("폴더가 아니라 파일")
    desk = Desk(tmp_path / "logs")
    async with desk.client() as client:
        assert (await client.call_tool("search_docs", {"query": "출장비"})).is_error is False


def test_history_source_filter():
    rows = [{"run_id": "aaaa", "time": "1"}, {"run_id": "bbbb", "time": "2", "source": "mcp"}]
    assert [row["run_id"] for row in filter_runs(rows=rows, source="mcp")] == ["bbbb"]
    assert len(filter_runs(rows=rows)) == 2


#######################################################################################################
# 명령 (켜지 않는 경우 · 실제 stdio)
#######################################################################################################
def write_config(tmp_path, extra:str)->str:
    with open(DEFAULT_CONFIG_PATH, encoding="utf-8") as f:
        text = f.read()
    text = text.replace("[mcp_server]\nenabled = false", "[mcp_server]\nenabled = true") if "ON" in extra else text
    path = tmp_path / "config.toml"
    path.write_text(text, encoding="utf-8")
    return str(path)


def test_serve_refused(tmp_path, capsys):
    assert main(["mcp", "serve", "--config", write_config(tmp_path, "")]) == 1
    shown = capsys.readouterr()
    assert "MCP 서버가 꺼져 있습니다" in shown.err and shown.out == ""
    assert main(["mcp", "serve", "--config", write_config(tmp_path, "ON")]) == 1
    assert "사내 모델만 쓰는 클라이언트라면" in capsys.readouterr().err


# 다른 프로세스로 띄워 실제 stdio 로 (도구가 stdout 에 글을 찍어도 통신이 깨지지 않는지)
async def test_real_stdio(tmp_path):
    script = tmp_path / "serve_fake.py"
    script.write_text("""
import asyncio, sys
from test_mcp_server import Desk
from da_app.mcp_server import serve_stdio
desk = Desk(sys.argv[1])
search = desk.store.text_search
async def noisy(*args, **kwargs):
    print("stdout 에 찍힌 글", flush=True)
    return await search(*args, **kwargs)
desk.store.text_search = noisy
asyncio.run(serve_stdio(desk.server))
""", encoding="utf-8")
    env = {**os.environ, "PYTHONPATH": os.pathsep.join(path for path in sys.path if path)}
    server = StdioServerParameters(command=sys.executable, args=[str(script), str(tmp_path / "logs")], env=env)
    async with Client(server, read_timeout_seconds=20) as client:
        assert len((await client.list_tools()).tools) == 2
        for _ in range(3):
            assert "7만원" in text_of(await client.call_tool("search_docs", {"query": "출장비"}))


# 관리자 정책으로 잠기면 켜라고만 하지 않고 잠긴 것을 알림 (US2-4)
def test_policy_lock(tmp_path, monkeypatch, capsys):
    policy_path = tmp_path / "policy.toml"
    policy_path.write_text('version = 1\n[fixed]\n"mcp_server.enabled" = false\n', encoding="utf-8")
    monkeypatch.setattr("da_app.config.default_policy_path", lambda: str(policy_path))
    assert main(["mcp", "serve", "--config", write_config(tmp_path, "ON")]) == 1
    assert LOCKED_TEXT in capsys.readouterr().err


# 저장소에 못 붙으면 2, 켠 뒤에는 내보낼 도구가 든 블록만 만듦
def test_serve_loads_only_needed_blocks(tmp_path, monkeypatch, capsys):
    from da_adapters import MongoDocStore
    from da_app import mcp_cli
    from da_core import PortError

    path = write_config(tmp_path, "ON")
    text = open(path, encoding="utf-8").read().replace("clients_internal_only = false", "clients_internal_only = true")
    text = text.replace('tools = ["search_docs", "get_document"]', 'tools = ["search_docs", "bash", "create_document"]')
    open(path, "w", encoding="utf-8").write(text)

    async def down(self):
        raise PortError("mongo", "꺼짐")
    monkeypatch.setattr(MongoDocStore, "ping", down)
    assert main(["mcp", "serve", "--config", path]) == 2
    assert "bash(내보내기 금지 도구), create_document(쓰기)" in capsys.readouterr().err

    async def up(self):
        return None
    served:list = []
    loaded:list = []
    load_blocks = mcp_cli.App.load_blocks

    def spy(self, **kwargs):
        blocks = load_blocks(self, **kwargs)
        loaded.extend(block.info.name for block in blocks)
        return blocks

    async def fake_serve(server):
        async with Client(server) as client:
            served.extend(tool.name for tool in (await client.list_tools()).tools)
    monkeypatch.setattr(MongoDocStore, "ping", up)
    monkeypatch.setattr(mcp_cli.App, "load_blocks", spy)
    monkeypatch.setattr(mcp_cli, "serve_stdio", fake_serve)
    assert main(["mcp", "serve", "--config", path, "--groups", "hr"]) == 0
    shown = capsys.readouterr()
    assert served == ["search_docs"] and loaded == ["rag"]              # 같은 블록의 get_document 도 목록에 없으면 안 나감
    assert "검색 범위: hr, all" in shown.err and shown.out == ""


# [bong][2026-12-24] transport = "http" 면 HTTP 로 켜고, 토큰이 없으면 저장소에 붙기 전에 멈춤 (US4)
def test_serve_http_command(tmp_path, monkeypatch, capsys):
    from da_adapters import MongoDocStore
    from da_app import mcp_cli

    path = write_config(tmp_path, "ON")
    text = open(path, encoding="utf-8").read().replace("clients_internal_only = false", "clients_internal_only = true")
    free = open_listener(host="127.0.0.1", port=0)                  # 빈 포트 고르기 (시험을 나란히 돌려도 겹치지 않게)
    port = free.getsockname()[1]
    free.close()
    text = text.replace('transport = "stdio"', 'transport = "http"').replace("\nport = 8771", f'\nport = {port}')
    open(path, "w", encoding="utf-8").write(text)
    pings:list = []

    async def up(self):
        pings.append(1)
    monkeypatch.setattr(MongoDocStore, "ping", up)
    monkeypatch.delenv("DEEPAGENT_MCP_TOKEN", raising=False)
    assert main(["mcp", "serve", "--config", path]) == 1
    assert "DEEPAGENT_MCP_TOKEN" in capsys.readouterr().err and pings == []

    calls:list = []

    async def fake_serve(**options):
        options["listener"].close()
        calls.append(options)
    monkeypatch.setenv("DEEPAGENT_MCP_TOKEN", GOOD_TOKEN)
    monkeypatch.setattr(mcp_cli, "serve_http", fake_serve)
    assert main(["mcp", "serve", "--config", path]) == 0
    shown = capsys.readouterr()
    assert calls[0]["token"] == GOOD_TOKEN and calls[0]["port"] == port
    assert f'http://127.0.0.1:{port}/mcp' in shown.err and GOOD_TOKEN not in shown.err + shown.out
