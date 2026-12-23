#----------------------------------------------------------------------
# 검색 · 근거 도구 MCP 서버 시험 (DA-017) — 모델 서버 · DB 없이 (메모리 저장소 + SDK 의 클라이언트)
#----------------------------------------------------------------------
import copy
import json
import os
import sys

import pytest
from mcp import Client, StdioServerParameters
from mcp.types import Implementation

from da_adapters import JsonlRecorder, read_runs
from da_app.cli import main
from da_app.config import DEFAULT_CONFIG_PATH, load_config
from da_app.history import filter_runs, format_run
from da_app.mcp_server import CallLimiter, McpRefused, build_mcp_server, check_mcp_clients, select_exposed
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
    ({"mcp_server": {"transport": "http"}}, "transport"),
    ({"mcp_server": {"enabled": "true"}}, "enabled"),
    ({"mcp_server": {"tools": "search_docs"}}, "tools"),
    ({"mcp_server": {"max_calls_per_minute": 0}}, "max_calls_per_minute")])
def test_check_clients_refused(change, words):
    config = copy.deepcopy(make_config())
    for section, values in change.items():
        config[section].update(values)
    with pytest.raises(McpRefused, match=words):
        check_mcp_clients(config)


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
