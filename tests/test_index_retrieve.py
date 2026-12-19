#----------------------------------------------------------------------
# 색인 블록 · 검색 블록 시험 (가짜 서버)
#----------------------------------------------------------------------
import itertools
import time
import types

import pytest

from da_core import SearchHit
from da_index import Indexer
from da_retrieve import Retriever, drop_same_body, fuse_by_rank
from fakes import FakeEmbedder, FakeParser, FakeReranker, FakeStore


@pytest.fixture
def parts(tmp_path):
    folder = tmp_path / "docs"
    (folder / "sub").mkdir(parents=True)
    (folder / "여비.md").write_text("숙박비 한도는 7만원\n\n식비 한도는 2만원", encoding="utf-8")
    (folder / "sub" / "연차.md").write_text("연차 이월 규정", encoding="utf-8")
    (folder / "~$임시.md").write_text("x", encoding="utf-8")
    (folder / "그림.xyz").write_text("x", encoding="utf-8")
    store, embedder = FakeStore(), FakeEmbedder()
    indexer = Indexer(parser=FakeParser(), embedder=embedder, store=store, extensions=[".md"])
    return folder, store, embedder, indexer


async def test_index_skip_update_force_prune(parts):
    folder, store, _, indexer = parts
    report = await indexer.index(str(folder), ["all"])
    assert (report.total, report.added, report.chunks, report.stopped) == (2, 2, 3, "")
    assert (await indexer.index(str(folder), ["all"])).skipped == 2

    # 파일 하나로 색인해도 같은 문서
    assert (await indexer.index(str(folder / "여비.md"), ["all"])).skipped == 1
    (folder / "여비.md").write_text("숙박비 한도는 9만원", encoding="utf-8")
    report = await indexer.index(str(folder), ["all"])
    assert (report.updated, report.skipped, len(store.documents)) == (1, 1, 2)
    assert (await indexer.index(str(folder), ["all"], force=True)).updated == 2
    assert (await indexer.index(str(folder), ["인사팀"])).updated == 2          # 그룹이 바뀌면 다시

    # 사라진 문서는 prune 일 때만 지움
    (folder / "sub" / "연차.md").unlink()
    assert (await indexer.index(str(folder), ["인사팀"])).removed == 0
    assert (await indexer.index(str(folder), ["인사팀"], prune=True)).removed == 1
    assert store.lock_owner == ""


async def test_parser_option_change_reindexes(parts):
    folder, _, _, indexer = parts
    await indexer.index(str(folder), ["all"])
    indexer.parser.options = "v2"
    assert (await indexer.index(str(folder), ["all"])).updated == 2


async def test_bad_file_is_reported_and_old_index_kept(parts):
    folder, store, _, indexer = parts
    await indexer.index(str(folder), ["all"])
    (folder / "여비.md").write_text("깨짐", encoding="utf-8")
    report = await indexer.index(str(folder), ["all"])
    assert (len(report.failed), report.skipped) == (1, 1)
    assert sum(len(rows) for rows in store.chunks.values()) == 3                # 예전 청크는 그대로
    (folder / "여비.md").write_text("숙박비", encoding="utf-8")
    assert (await indexer.index(str(folder), ["all"])).updated == 1              # 고치면 다시 됨


async def test_server_down_lock_timeout_and_empty(parts, monkeypatch):
    folder, store, embedder, indexer = parts
    embedder.is_down = True
    report = await indexer.index(str(folder), ["all"])
    assert "embed" in report.stopped and report.added == 0 and store.lock_owner == ""
    embedder.is_down = False
    store.lock_owner = "다른 실행"
    assert "진행 중" in (await indexer.index(str(folder), ["all"])).stopped
    assert store.lock_owner == "다른 실행"                                       # 남의 잠금을 풀지 않음
    store.lock_owner = ""
    ticks = itertools.count()                                                    # 볼 때마다 1초씩 가는 시계 (윈도우 시계는 눈금이 굵음)
    with monkeypatch.context() as patch:
        patch.setattr("da_index.block.time", types.SimpleNamespace(monotonic=lambda: float(next(ticks)), time=time.time))
        assert "시간 상한" in (await indexer.index(str(folder), ["all"], timeout_sec=0.5)).stopped
    assert "지원 형식" in (await indexer.index(str(folder / "그림.xyz"), ["all"])).stopped


def test_rank_fusion_and_dedupe():
    def hit(name, body=""):
        return SearchHit(chunk_id=name, doc_id=name, body_hash=body)
    fused = fuse_by_rank([[hit("a"), hit("b")], [hit("b"), hit("c")]], rrf_k=60)
    assert [item.chunk_id for item in fused] == ["b", "a", "c"]
    assert fused[0].score == pytest.approx(1 / 62 + 1 / 61)
    assert [item.chunk_id for item in drop_same_body([hit("a", "x"), hit("b", "x"), hit("c"), hit("d", "y")])] == ["a", "c", "d"]


async def test_search_degrades_and_respects_acl(parts):
    folder, store, embedder, indexer = parts
    reranker = FakeReranker()
    retriever = Retriever(store=store, embedder=embedder, reranker=reranker)
    assert (await retriever.search("숙박비", 5, ["all"])).status == "empty_index"
    await indexer.index(str(folder / "여비.md"), ["all"])
    await indexer.index(str(folder / "sub"), ["임원"])

    result = await retriever.search("숙박비 한도", 1, ["all"])
    assert result.status == "ok" and len(result.hits) == 1 and "숙박비" in result.hits[0].text
    assert all(hit.title != "연차" for hit in (await retriever.search("연차 이월", 9, ["all"])).hits)
    assert (await retriever.search("연차 이월", 9, ["임원"])).hits[0].title == "연차"

    embedder.is_down = reranker.is_down = True
    result = await retriever.search("숙박비", 5, ["all"])
    assert result.status == "degraded" and result.degraded == ["embed", "rerank"] and len(result.hits) == 1
    store.is_down = True
    assert (await retriever.search("숙박비", 5, ["all"])).status == "error"


async def test_get_document_paging_and_permission(parts):
    folder, store, embedder, indexer = parts
    retriever = Retriever(store=store, embedder=embedder, reranker=FakeReranker())
    await indexer.index(str(folder / "여비.md"), ["임원"])
    doc_id = list(store.documents)[0]
    first = await retriever.get_document(doc_id, ["임원"], max_chars=10)
    rest = await retriever.get_document(doc_id, ["임원"], offset=first.next_offset, max_chars=1000)
    assert first.text + rest.text == store.texts[doc_id] and rest.next_offset is None
    forbidden = await retriever.get_document(doc_id, ["all"])
    assert (forbidden.state, forbidden.title, forbidden.text) == ("forbidden", "", "")
    assert (await retriever.get_document("d_x", ["all"])).state == "not_found"
    assert (await retriever.get_document(doc_id, ["임원"], section_id=1)).text == "식비 한도는 2만원"
