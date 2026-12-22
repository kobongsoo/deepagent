#----------------------------------------------------------------------
# 검색 결과 줄이기 시험 (DA-001 T020c) — 리랭커 점수 문턱 · 관련 판정
#----------------------------------------------------------------------
import httpx
import pytest

from da_adapters import JevJudge
from da_core import RUN_SCOPE, BlockContext, PortError, RunScope, SearchHit, SearchResult
from da_retrieve import Retriever
from da_tool_rag import RagToolBlock
from da_tool_rag.narrow import cut_by_rerank, keep_by_relevance


def _hits(*scores):
    return [SearchHit(chunk_id=f'd_{no:016x}:0', doc_id=f'd_{no:016x}', title=f'문서{no}', text=f'조각{no}', score=score)
            for no, score in enumerate(scores)]


def test_cut_by_rerank():
    hits = _hits(0.9, 0.5, 0.08, 0.001)
    assert [hit.title for hit in cut_by_rerank(hits, keep_ratio=0.1, min_keep=1)] == ["문서0", "문서1"]
    assert [hit.title for hit in cut_by_rerank(hits, keep_ratio=0.1, min_keep=3)] == ["문서0", "문서1", "문서2"]   # 앞 순위는 남김
    assert cut_by_rerank(hits, keep_ratio=0.0, min_keep=1) == hits                                          # 0 = 끔
    assert cut_by_rerank([], keep_ratio=0.1, min_keep=1) == []


def test_keep_by_relevance():
    hits = _hits(0.9, 0.5, 0.4)
    assert [hit.title for hit in keep_by_relevance(hits, [0.1, 0.9, 0.05], threshold=0.2, min_keep=0)] == ["문서1"]
    assert [hit.title for hit in keep_by_relevance(hits, [0.1, 0.9, 0.05], threshold=0.2, min_keep=1)] == ["문서0", "문서1"]
    assert keep_by_relevance(hits, [0.0, 0.0, 0.0], threshold=0.2, min_keep=0) == []
    with pytest.raises(AssertionError):
        keep_by_relevance(hits, [0.5], threshold=0.2, min_keep=0)


#----------------------------------------------------------------------
# search_docs 안에서: 켜면 거른 조각만 모델에 감, 판정 서버가 안 되면 그대로 + degraded
#----------------------------------------------------------------------
class FakeSearch:
    def __init__(self, hits, probs, degraded=()):
        self.hits, self.probs, self.degraded, self.judged = hits, probs, list(degraded), []

    async def search(self, query, top_k, groups):
        return SearchResult(hits=self.hits, degraded=self.degraded)

    async def judge_relevance(self, query, hits):
        self.judged.append([hit.title for hit in hits])
        if self.probs is None:
            return None
        return [self.probs[int(hit.title[2:])] for hit in hits]       # 받은 조각마다 (문서 번호로 찾음)


async def _run(settings, search):
    tools = RagToolBlock().build_tools(BlockContext(settings=settings, ports={"doc_search": search}, groups=["all"]))
    scope = RunScope()
    token = RUN_SCOPE.set(scope)
    try:
        text = await tools[0].ainvoke({"query": "주차증 신청"})
    finally:
        RUN_SCOPE.reset(token)
    return text, scope


async def test_search_docs_narrowing():
    # 기본은 끔 => 5개 그대로, 판정 안 부름
    search = FakeSearch(_hits(0.9, 0.5, 0.01, 0.001, 0.0), probs=[0.9, 0.1, 0.9, 0.0, 0.0])
    text, scope = await _run({}, search)
    assert text.count("[d_") == 5 and search.judged == []

    # 리랭커 문턱만 => 앞 2개 (0.01 은 0.09 미만)
    text, scope = await _run({"keep_ratio": 0.1, "keep_min": 1}, search)
    assert "문서1" in text and "문서2" not in text
    assert [evidence.title for evidence in scope.evidence] == ["문서0", "문서1"]      # 뺀 조각은 인용 장부에도 없음

    # 관련 판정만 => 0.2 이상 (문서0 · 문서2), 판정은 5개 모두에 물음
    text, scope = await _run({"relevance_filter": True, "relevance_min_keep": 0}, search)
    assert ("문서0" in text, "문서1" in text, "문서2" in text) == (True, False, True)
    assert search.judged[-1] == ["문서0", "문서1", "문서2", "문서3", "문서4"]

    # 둘 다 => 리랭커로 줄인 뒤에 판정
    text, scope = await _run({"keep_ratio": 0.1, "keep_min": 1, "relevance_filter": True, "relevance_min_keep": 0}, search)
    assert search.judged[-1] == ["문서0", "문서1"] and "문서1" not in text

    # 모두 빠지면 => '관련된 내용이 없음'
    search.probs = [0.0] * 5
    text, scope = await _run({"relevance_filter": True, "relevance_min_keep": 0}, search)
    assert text == "검색 결과 중 질문과 관련된 내용이 없습니다." and scope.evidence == []

    # 판정 서버가 안 되면 => 거르지 않고 그대로, degraded 에 남김
    search.probs = None
    text, scope = await _run({"relevance_filter": True}, search)
    assert text.count("[d_") == 5 and "관련 판정" in scope.degraded

    # 리랭커가 빠졌으면 점수 문턱을 쓰지 않음 (점수가 순위 합이라)
    search = FakeSearch(_hits(0.03, 0.002, 0.001), probs=None, degraded=["rerank"])
    text, scope = await _run({"keep_ratio": 0.1, "keep_min": 1}, search)
    assert text.count("[d_") == 3


#----------------------------------------------------------------------
# 판정기 · Retriever.judge_relevance
#----------------------------------------------------------------------
async def test_jev_judge_and_retriever():
    seen:list = []

    def answer(request):
        body = __import__("json").loads(request.content)
        seen.append(body)
        return httpx.Response(200, json={"results": [{"probabilities": {"true": 0.7, "false": 0.3}}] * len(body["items"])})

    judge = JevJudge(url="http://jev/")
    judge.client = httpx.AsyncClient(transport=httpx.MockTransport(answer))
    assert await judge.judge(question="임기?", texts=["가" * 2000, "나"]) == [0.7, 0.7]
    assert seen[0]["items"][0]["state"] == "질문: 임기?\n\n문서 조각:\n" + "가" * 1200       # 글은 1200자까지
    assert judge.url == "http://jev/v1/decide/batch"

    retriever = Retriever(store=None, embedder=None, reranker=None, judge=judge)
    assert await retriever.judge_relevance(query="임기?", hits=_hits(0.5)) == [0.7]
    assert await Retriever(store=None, embedder=None, reranker=None).judge_relevance(query="x", hits=_hits(0.5)) is None

    # 서버 오류 => PortError, Retriever 는 None 으로 (거르지 않게)
    judge.client = httpx.AsyncClient(transport=httpx.MockTransport(lambda request: httpx.Response(500)))
    with pytest.raises(PortError):
        await judge.judge(question="x", texts=["a"])
    assert await retriever.judge_relevance(query="x", hits=_hits(0.5)) is None
    # 결과 수가 다르면 실패로 봄
    judge.client = httpx.AsyncClient(transport=httpx.MockTransport(lambda request: httpx.Response(200, json={"results": []})))
    with pytest.raises(PortError):
        await judge.judge(question="x", texts=["a"])
