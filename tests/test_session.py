#----------------------------------------------------------------------
# 이름 붙인 대화 시험 (DA-001 US3 · T016) — 가짜 모델로, 모델 서버 · DB 없이
# - 저장 → 프로그램을 다시 연 것처럼 새 저장소 · 새 에이전트 → 같은 이름이면 앞 대화가 이어짐
# - 문서중앙화 글을 읽은 대화는 다시 열면 새로 시작, 지우면 기록이 남지 않음, 파일은 본인만 읽음
#----------------------------------------------------------------------
import argparse
import os
import sqlite3
import stat

import pytest
from langchain_core.messages import AIMessage

from da_agent import DocAgent
from da_app.cli import run_sessions
from da_app.registry import load_blocks
from da_app.session_store import (SessionStore, check_session_name, list_sessions, remove_session, resume_session,
                                  save_session, thread_id_of)
from da_core import ConfigError, canonical_path
from da_index import Indexer
from da_retrieve import Retriever
from fakes import FakeEmbedder, FakeParser, FakeReranker, FakeStore, call, scripted

TOOLS_CONFIG = {"enabled": ["rag"], "rag": {"block": "da_tool_rag:RagToolBlock"}}
SETTINGS = {"max_model_calls": 6, "max_tool_calls": 3, "time_budget_sec": 20, "subagents": []}


class Setup:
    def __init__(self, tmp_path):
        self.root = canonical_path(str(tmp_path))
        (tmp_path / "규정").mkdir()
        (tmp_path / "규정" / "출장비.md").write_text("숙박비 한도는 1박 7만원", encoding="utf-8")
        self.store = FakeStore()
        self.embedder = FakeEmbedder()
        self.indexer = Indexer(parser=FakeParser(), embedder=self.embedder, store=self.store, extensions=[".md"])
        self.retriever = Retriever(store=self.store, embedder=self.embedder, reranker=FakeReranker())
        self.db_path = str(tmp_path / "logs" / "sessions.sqlite")

    # 프로그램을 새로 연 것처럼 새 저장소 · 새 에이전트
    async def open(self, *script):
        session_store = SessionStore(path=self.db_path)
        await session_store.open()
        blocks = load_blocks(tools_config=TOOLS_CONFIG, ports={"doc_search": self.retriever}, groups=["all"],
                             index_groups=["all"], notify=print)
        self.model = scripted(*script)
        agent = DocAgent(model=self.model, blocks=blocks, settings=SETTINGS, notify=print, checkpointer=session_store.saver)
        return session_store, agent


@pytest.fixture
def setup(tmp_path):
    return Setup(tmp_path)


async def test_named_session_continues_after_reopen(setup):
    await setup.indexer.index(f'{setup.root}/규정', ["all"])
    doc_id = list(setup.store.documents)[0]

    # 1) 첫 실행: 검색해서 답하고 저장
    store, agent = await setup.open(call("search_docs", query="숙박비"), AIMessage(content=f'1박 7만원입니다 [{doc_id}]'))
    session_id, message = await resume_session(agent=agent, store=store, name="출장")
    assert (session_id, message) == (thread_id_of("출장"), "new")
    result = await agent.ask("숙박비 한도는?", session_id=session_id)
    assert result.citation_ok is True
    await save_session(agent=agent, store=store, name="출장", session_id=session_id, mpower_read=False)
    await store.close()

    # 2) 다시 열기: 같은 이름 => 앞 대화가 모델에 이어지고, 앞에서 본 문서를 검색 없이 인용해도 통과
    store, agent = await setup.open(AIMessage(content=f'앞에서 말한 대로 7만원입니다 [{doc_id}]'))
    session_id, message = await resume_session(agent=agent, store=store, name="출장")
    assert "이어갑니다: 출장 (앞 질문 1개" in message
    result = await agent.ask("다시 말해 줘", session_id=session_id)
    sent_texts = [str(item.content) for item in setup.model.seen[0]["messages"]]
    assert any("숙박비 한도는?" in text for text in sent_texts)           # 앞 질문이 들어 있음
    assert result.citation_ok is True and result.bad_citations == []
    await save_session(agent=agent, store=store, name="출장", session_id=session_id, mpower_read=False)
    assert (await store.load("출장"))["turns"] == 2

    # 3) 다른 이름은 섞이지 않음
    other_id, message = await resume_session(agent=agent, store=store, name="다른일")
    assert message == "new"
    setup.model.script.append(AIMessage(content="새 대화"))
    await agent.ask("안녕", session_id=other_id)
    assert not any("숙박비" in str(item.content) for item in setup.model.seen[-1]["messages"])
    await store.close()


async def test_session_with_mpower_text_starts_new(setup):
    store, agent = await setup.open(AIMessage(content="문서중앙화에서 본 내용"))
    session_id, _ = await resume_session(agent=agent, store=store, name="엠파워")
    await agent.ask("내 문서함 요약", session_id=session_id)
    await save_session(agent=agent, store=store, name="엠파워", session_id=session_id, mpower_read=True)
    await store.close()

    store, agent = await setup.open(AIMessage(content="새로"))
    session_id, message = await resume_session(agent=agent, store=store, name="엠파워")
    assert "문서중앙화 글이 들어 있어 이어가지 않고 새로" in message
    await agent.ask("계속", session_id=session_id)
    assert not any("내 문서함 요약" in str(item.content) for item in setup.model.seen[0]["messages"])
    assert await store.load("엠파워") is None                      # 정보도 비움
    await store.close()


async def test_remove_session_leaves_no_text(setup):
    store, agent = await setup.open(AIMessage(content="비밀 답 글"))
    session_id, _ = await resume_session(agent=agent, store=store, name="지울것")
    await agent.ask("비밀 질문 글", session_id=session_id)
    await save_session(agent=agent, store=store, name="지울것", session_id=session_id, mpower_read=False)
    await store.close()

    assert [row["name"] for row in list_sessions(setup.db_path)] == ["지울것"]
    assert remove_session(path=setup.db_path, name="지울것") is True
    assert list_sessions(setup.db_path) == [] and remove_session(path=setup.db_path, name="지울것") is False
    connection = sqlite3.connect(setup.db_path)
    left = connection.execute("SELECT COUNT(*) FROM checkpoints WHERE thread_id = ?", (thread_id_of("지울것"),)).fetchone()[0]
    connection.close()
    assert left == 0
    with open(setup.db_path, "rb") as f:
        assert "비밀 질문 글".encode() not in f.read()               # VACUUM 으로 빈 곳에도 안 남음


async def test_session_file_is_private(setup):
    store, agent = await setup.open(AIMessage(content="답"))
    session_id, _ = await resume_session(agent=agent, store=store, name="권한")
    await agent.ask("질문", session_id=session_id)
    await save_session(agent=agent, store=store, name="권한", session_id=session_id, mpower_read=False)
    await store.close()
    for suffix in ["", "-wal", "-shm"]:
        path = setup.db_path + suffix
        if os.path.exists(path):
            assert os.name == "nt" or stat.S_IMODE(os.stat(path).st_mode) == 0o600, path


def test_session_name_rules():
    assert check_session_name(" 출장-2026_1 ") == "출장-2026_1"
    for bad in ["", "a/b", "a b", "가" * 41, "x;drop"]:
        with pytest.raises(ConfigError):
            check_session_name(bad)


async def test_sessions_command(setup, capsys):
    config = {"session": {"db_path": setup.db_path}}
    args = argparse.Namespace(action="list", name="", json=False)
    assert run_sessions(config=config, args=args) == 0
    assert "저장된 대화가 없습니다" in capsys.readouterr().out

    store, agent = await setup.open(AIMessage(content="답"))
    session_id, _ = await resume_session(agent=agent, store=store, name="회의")
    await agent.ask("질문", session_id=session_id)
    await save_session(agent=agent, store=store, name="회의", session_id=session_id, mpower_read=True)
    await store.close()

    assert run_sessions(config=config, args=args) == 0
    output = capsys.readouterr().out
    assert "회의" in output and "질문 1개" in output and "다시 열면 새로 시작" in output
    assert run_sessions(config=config, args=argparse.Namespace(action="rm", name="회의", json=False)) == 0
    assert run_sessions(config=config, args=argparse.Namespace(action="rm", name="회의", json=False)) == 1
    assert run_sessions(config=config, args=argparse.Namespace(action="rm", name="", json=False)) == 1
