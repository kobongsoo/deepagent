#----------------------------------------------------------------------
# 근거 채우기 시험 (DA-001 T020d) — 사용자 질문 그대로도 검색 · 같은 절로 넓히기
#----------------------------------------------------------------------
import asyncio

from da_core import RUN_SCOPE, BlockContext, PortError, RunScope, SearchHit, SearchResult
from da_retrieve import Retriever
from da_tool_rag import RagToolBlock
from da_tool_rag.narrow import merge_by_turn


def _chunk(no, doc="d_a", section=1, tokens=100, score=0.5, body=""):
    return SearchHit(chunk_id=f'{doc}:{no}', doc_id=doc, title="규정", section_id=section, tokens=tokens, score=score,
                     text=f'[규정 > 제{section}조]\n{doc}글{no}', body_hash=body)


def _numbers(hits):
    return [hit.chunk_id for hit in hits]


def test_merge_by_turn():
    first = [_chunk(1, body="같음"), _chunk(2), _chunk(3)]
    second = [_chunk(9), _chunk(2), _chunk(8, body="같음")]
    # 번갈아, 같은 조각(2) · 같은 본문(8)은 한 번만. 본문 표시가 없는 조각끼리는 같은 것으로 보지 않음
    assert _numbers(merge_by_turn(first, second)) == ["d_a:1", "d_a:9", "d_a:2", "d_a:3"]
    assert merge_by_turn(first, []) == first and merge_by_turn([], second) == second


#----------------------------------------------------------------------
# 넓히기
#----------------------------------------------------------------------
class FakeStore:
    def __init__(self, chunks):
        self.chunks, self.reads = chunks, []

    async def get_chunks(self, doc_id, section_id=None, page=None):
        self.reads.append((doc_id, section_id))
        return [chunk for chunk in self.chunks if chunk.doc_id == doc_id and section_id in (None, chunk.section_id)]


def _retriever(chunks):
    return Retriever(store=FakeStore(chunks), embedder=None, reranker=None)


async def test_expand_within_limits():
    chunks = [_chunk(no) for no in range(7)] + [_chunk(7, section=2)]
    retriever = _retriever(chunks)
    # 가운데 3 + 앞뒤 하나씩 = 300. 머리 줄은 맨 앞 것만, 다른 절(7)은 안 들어감
    [hit] = await retriever.expand_sections(hits=[chunks[3]], max_tokens=300, total_max_tokens=3000)
    assert hit.text == "[규정 > 제1조]\nd_a글2\n\nd_a글3\n\nd_a글4"
    assert (hit.chunk_id, hit.score) == ("d_a:3", 0.5)
    [hit] = await retriever.expand_sections(hits=[chunks[3]], max_tokens=5000, total_max_tokens=5000)
    assert "글0" in hit.text and "글6" in hit.text and "글7" not in hit.text
    # 합 상한 => 두 조각의 자기 몫(200)을 떼고 남은 100 은 순위가 높은 쪽이 씀. 낮은 쪽도 자기 글은 남음
    first, second = await retriever.expand_sections(hits=[chunks[0], chunks[7]], max_tokens=1000, total_max_tokens=300)
    assert "글1" in first.text and "글2" not in first.text and "글7" in second.text
    # 합 상한을 이미 넘었어도 찾은 조각은 모두 남김
    assert len(await retriever.expand_sections(hits=[chunks[0], chunks[7]], max_tokens=1000, total_max_tokens=50)) == 2


async def test_expand_does_not_repeat():
    chunks = [_chunk(no) for no in range(7)]
    retriever = _retriever(chunks)
    # 3 을 넓히며 2 · 4 가 들어감 => 뒤 순위의 4 는 다시 싣지 않고, 6 은 5 만 붙임(4 는 이미 보임)
    hits = await retriever.expand_sections(hits=[chunks[3], chunks[4], chunks[6]], max_tokens=300, total_max_tokens=3000)
    assert _numbers(hits) == ["d_a:3", "d_a:6"]
    assert "글5" in hits[1].text and "글4" not in hits[1].text
    assert retriever.store.reads == [("d_a", 1)]            # 같은 절은 한 번만 읽음
    # 건너뛴 조각의 몫은 돌려받음 => 자기 몫 300 을 뗀 400 에서 : 3 이 2 를 얻고, 2 를 건너뛰며 100 이 돌아와 6 이 5 를 얻음
    hits = await retriever.expand_sections(hits=[chunks[3], chunks[2], chunks[6]], max_tokens=300, total_max_tokens=400)
    assert "글2" in hits[0].text and "글5" in hits[1].text


async def test_expand_edge_cases():
    # 절이 없는 문서 => 앞뒤 2개까지만
    plain = [_chunk(no, section=None) for no in range(9)]
    [hit] = await _retriever(plain).expand_sections(hits=[plain[4]], max_tokens=5000, total_max_tokens=5000)
    assert "글2" in hit.text and "글6" in hit.text and "글1" not in hit.text and "글7" not in hit.text
    # 너무 큰 이웃을 만나면 그 방향은 멈춤 (건너뛰어 글 중간이 비지 않게)
    chunks = [_chunk(0), _chunk(1, tokens=900), _chunk(2), _chunk(3)]
    [hit] = await _retriever(chunks).expand_sections(hits=[chunks[2]], max_tokens=500, total_max_tokens=3000)
    assert "글3" in hit.text and "글1" not in hit.text and "글0" not in hit.text
    # 다시 색인돼 조각이 사라졌으면 찾은 글 그대로
    [hit] = await _retriever([]).expand_sections(hits=[_chunk(5)], max_tokens=500, total_max_tokens=3000)
    assert hit == _chunk(5)
    # 저장소 오류 => None
    retriever = _retriever(chunks)

    async def broken(**kwargs):
        raise PortError("store", "끊김")
    retriever.store.get_chunks = broken
    assert await retriever.expand_sections(hits=[chunks[0]], max_tokens=500, total_max_tokens=3000) is None


#----------------------------------------------------------------------
# search_docs 안에서
#----------------------------------------------------------------------
class FakeSearch:
    def __init__(self, by_query):
        self.by_query, self.queries, self.expand_fails, self.expand_args = by_query, [], False, None

    async def search(self, query, top_k, groups):
        self.queries.append(query)
        await asyncio.sleep(0)                              # 동시에 부른 다른 도구가 끼어들 틈
        return self.by_query[query]

    async def expand_sections(self, hits, max_tokens, total_max_tokens):
        self.expand_args = (max_tokens, total_max_tokens)
        if self.expand_fails:
            return None
        return [hit.model_copy(update={"text": "넓힘" * 1000}) for hit in hits]


async def _run(settings, search, queries, question="원래 질문"):
    tools = RagToolBlock().build_tools(BlockContext(settings=settings, ports={"doc_search": search}, groups=["all"]))
    scope = RunScope(question=question)
    token = RUN_SCOPE.set(scope)
    try:
        texts = await asyncio.gather(*[tools[0].ainvoke({"query": query}) for query in queries])
    finally:
        RUN_SCOPE.reset(token)
    return texts, scope


async def test_question_is_searched_once():
    by_query = {"검색어": SearchResult(hits=[_chunk(1)]), "둘째": SearchResult(hits=[_chunk(2)]),
                "원래 질문": SearchResult(hits=[_chunk(5, doc="d_b")])}
    # 기본은 끔
    search = FakeSearch(by_query)
    await _run({}, search, ["검색어"])
    assert search.queries == ["검색어"]
    # 켜면 첫 검색에서만 질문 그대로도 찾음 (동시에 둘을 불러도 한 번), 인용 장부에도 들어감
    search = FakeSearch(by_query)
    texts, scope = await _run({"question_search": True}, search, ["검색어", "둘째"])
    assert search.queries.count("원래 질문") == 1
    assert "d_a글1" in texts[0] and "d_b글5" in texts[0] and "d_b글5" not in texts[1]
    assert {evidence.doc_id for evidence in scope.evidence} == {"d_a", "d_b"}
    # 검색어가 질문과 같으면 두 번 찾지 않음, 질문 글이 없으면 그냥 지나감
    search = FakeSearch(by_query)
    await _run({"question_search": True}, search, ["원래 질문"])
    await _run({"question_search": True}, search, ["검색어"], question="")
    assert search.queries == ["원래 질문", "검색어"]
    # 긴 질문은 앞 500자만
    search = FakeSearch({**by_query, "가" * 500: SearchResult()})
    await _run({"question_search": True}, search, ["검색어"], question="가" * 3000)
    assert "가" * 500 in search.queries


async def test_question_search_cut_and_failure():
    # 문턱은 검색마다 따로 => 질문 쪽 점수가 낮아도 그 검색의 1위는 남음
    settings = {"question_search": True, "keep_ratio": 0.1, "keep_min": 1}
    search = FakeSearch({"검색어": SearchResult(hits=[_chunk(1, score=0.9), _chunk(2, score=0.01)]),
                         "원래 질문": SearchResult(hits=[_chunk(5, score=0.02), _chunk(6, score=0.001)])})
    [text], _ = await _run(settings, search, ["검색어"])
    assert [f'글{no}' in text for no in (1, 2, 5, 6)] == [True, False, True, False]
    # 모델 검색어로는 못 찾아도 질문으로 찾았으면 그것을 줌
    search.by_query["검색어"] = SearchResult()
    assert "글5" in (await _run(settings, search, ["검색어"]))[0][0]
    # 질문 쪽 검색만 실패하면 모델 검색어의 결과로 계속
    search.by_query = {"검색어": SearchResult(hits=[_chunk(1)]), "원래 질문": SearchResult(status="error", error="끊김", degraded=["embed"])}
    [text], scope = await _run(settings, search, ["검색어"])
    assert "글1" in text and "오류" not in text and scope.degraded == ["embed"]


async def test_expand_in_search_docs():
    search = FakeSearch({"검색어": SearchResult(hits=[_chunk(1)])})
    [text], _ = await _run({}, search, ["검색어"])
    assert search.expand_args is None and "글1" in text                      # 기본은 끔
    [text], _ = await _run({"expand_max_tokens": 1200, "expand_total_tokens": 2500}, search, ["검색어"])
    assert search.expand_args == (1200, 2500) and text.count("넓힘") == 1000 and "잘림" not in text    # 1500자에서 안 잘림
    search.expand_fails = True                                              # 못 넓히면 찾은 조각 그대로 + degraded
    [text], scope = await _run({"expand_max_tokens": 1200}, search, ["검색어"])
    assert "글1" in text and scope.degraded == ["절 넓히기"]
