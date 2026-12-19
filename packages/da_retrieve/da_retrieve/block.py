#----------------------------------------------------------------------
# 검색 블록 — DocSearch 포트 구현
# - 검색 : 질의 임베딩 → 벡터 검색 + 전문 검색 → 순위로 합치기(RRF) → 리랭크 → 같은 본문 하나만
# - 원문 : 문서 전체 · 절 · 쪽을 정해진 길이씩 잘라 돌려줌
# - 한쪽 서버가 안 되면 남은 것으로 계속하고 degraded 에 적는다
#----------------------------------------------------------------------
#--------------------------------------------------------------------------------
# 호출 예시
# retriever = Retriever(store=store, embedder=embedder, reranker=reranker)
# result = await retriever.search(query='숙박비 한도', top_k=5, groups=['all'])
#--------------------------------------------------------------------------------
import asyncio
import time

from da_core import DocumentText, FileIndexState, PortError, SearchHit, SearchResult, make_doc_id

__all__ = ["Retriever", "fuse_by_rank", "drop_same_body"]


#----------------------------------------------------------------------
# 순위로 합치기 (Reciprocal Rank Fusion) => 점수 단위가 다른 두 검색을 순위만으로 합친다
# -in : rankings = [벡터 결과, 전문 결과] (각각 순위순)
# -in : rrf_k = 60 (클수록 1등과 2등의 차이가 작아짐)
# -out: fused:list[SearchHit] = 합친 점수 높은 순 (score = Σ 1/(rrf_k + 순위))
#----------------------------------------------------------------------
def fuse_by_rank(rankings:list[list[SearchHit]], rrf_k:int=60)->list[SearchHit]:
    score_by_id:dict = {}
    hit_by_id:dict = {}
    for ranking in rankings:
        for position, hit in enumerate(ranking):
            rank = position + 1
            score_by_id[hit.chunk_id] = score_by_id.get(hit.chunk_id, 0.0) + 1 / (rrf_k + rank)
            hit_by_id[hit.chunk_id] = hit

    fused:list = []
    for chunk_id, hit in hit_by_id.items():
        fused.append(hit.model_copy(update={"score": score_by_id[chunk_id]}))
    return sorted(fused, key=lambda hit: hit.score, reverse=True)


#----------------------------------------------------------------------
# 본문이 같은 청크는 순위가 높은 것 하나만
#----------------------------------------------------------------------
def drop_same_body(hits:list[SearchHit])->list[SearchHit]:
    seen_hashes:set = set()
    kept:list = []
    for hit in hits:
        if hit.body_hash and hit.body_hash in seen_hashes:
            continue
        seen_hashes.add(hit.body_hash)
        kept.append(hit)
    return kept


#----------------------------------------------------------------------
# 청크 글에서 '[문서 > 절]' 머리 줄 빼기 => 원문을 이어 붙일 때만 쓴다
# => 짧은 절이 합쳐진 청크에는 머리 줄이 여러 번 나온다. 제목 앞부분으로 시작하는 [ ] 줄만 뺀다
#----------------------------------------------------------------------
def _strip_prefix_lines(text:str, title:str)->str:
    if title == "":
        return text
    prefix_start = "[" + title[:20]
    kept_lines:list = []
    for line in text.split("\n"):
        is_prefix_line = line.startswith(prefix_start) and line.endswith("]")
        if not is_prefix_line:
            kept_lines.append(line)
    return "\n".join(kept_lines)


#######################################################################################################
# 검색기
#######################################################################################################
class Retriever:

    #------------------------------------------------------------------
    # 클래스 초기화
    # -in : store · embedder · reranker = 포트
    # -option : branch_limit = 벡터 · 전문 각각 가져올 수 (default=30)
    # -option : rrf_k = 순위 합치기 상수 (default=60), candidates = 리랭커에 넣을 수 (default=30)
    #------------------------------------------------------------------
    def __init__(self, store, embedder, reranker, branch_limit:int=30, rrf_k:int=60, candidates:int=30):
        self.store = store
        self.embedder = embedder
        self.reranker = reranker
        self.branch_limit = branch_limit
        self.rrf_k = rrf_k
        self.candidates = candidates

    #------------------------------------------------------------------
    # 검색
    # -in : query = '숙박비 한도', top_k = 5, groups = ['all']
    # -out: SearchResult (status = ok | degraded | empty_index | error)
    #------------------------------------------------------------------
    async def search(self, query:str, top_k:int, groups:list[str])->SearchResult:
        assert query, f'query is empty'
        degraded:list = []
        timings:dict = {}

        try:
            # 1) 색인된 문서가 하나도 없으면 검색하지 않고 알림
            if not await self.store.has_chunks():
                return SearchResult(status="empty_index")

            # 2) 벡터 검색 + 전문 검색
            start_time = time.perf_counter()
            fused = await self.hybrid_search(query=query, allowed=groups, degraded=degraded)
            timings["search"] = round((time.perf_counter() - start_time) * 1000, 1)
        except PortError as e:
            return SearchResult(status="error", error=str(e), degraded=degraded)

        # 3) 리랭크
        start_time = time.perf_counter()
        ranked = await self.rerank(query=query, hits=fused[:self.candidates], degraded=degraded)
        timings["rerank"] = round((time.perf_counter() - start_time) * 1000, 1)

        # 4) 같은 본문 하나만 → 앞 top_k 건
        hits = drop_same_body(ranked)[:top_k]
        status = "ok"
        if len(degraded) > 0:
            status = "degraded"
        return SearchResult(status=status, degraded=degraded, hits=hits, timings_ms=timings)

    # [bong][2026-12-19] 문서중앙화 검색(mpower_search.py)도 함께 씀. excluded = 뺄 문서 id
    async def hybrid_search(self, query:str, allowed:list[str], degraded:list, excluded:list[str]=())->list[SearchHit]:
        try:
            vectors = await self.embedder.embed([query])
        except PortError:
            degraded.append("embed")            # 임베딩이 안 되면 전문 검색만
            text_hits = await self.store.text_search(query=query, allowed=allowed, limit=self.branch_limit, excluded=excluded)
            return fuse_by_rank([text_hits], rrf_k=self.rrf_k)

        vector_hits, text_hits = await asyncio.gather(
            self.store.vector_search(vector=vectors[0], allowed=allowed, limit=self.branch_limit, excluded=excluded),
            self.store.text_search(query=query, allowed=allowed, limit=self.branch_limit, excluded=excluded))
        return fuse_by_rank([vector_hits, text_hits], rrf_k=self.rrf_k)

    async def rerank(self, query:str, hits:list[SearchHit], degraded:list)->list[SearchHit]:
        texts = [hit.text for hit in hits]      # 글만 뽑음
        try:
            scores = await self.reranker.rerank(query, texts)
        except PortError:
            degraded.append("rerank")           # 리랭커가 안 되면 합친 순서 그대로
            return hits
        scored:list = []
        for hit, score in zip(hits, scores):
            scored.append(hit.model_copy(update={"score": score}))
        return sorted(scored, key=lambda hit: hit.score, reverse=True)

    #------------------------------------------------------------------
    # 원문 열기
    # -in : doc_id = 'd_…', groups = ['all']
    # -option : section_id = 절 하나만, page = 그 쪽만 (둘 다 없으면 문서 전체)
    # -option : offset = 시작 글자 위치 (default=0), max_chars = 한 번에 돌려줄 글자 수 (default=8000)
    # -out: DocumentText (남은 글이 있으면 next_offset)
    #------------------------------------------------------------------
    async def get_document(self, doc_id:str, groups:list[str], section_id:int | None=None, page:int | None=None,
                           offset:int=0, max_chars:int=8000)->DocumentText:
        try:
            # 1) 문서와 권한 확인 => 권한이 없으면 제목도 알리지 않음
            document = await self.store.get_document(doc_id)
            if document is None or document.get("content_hash") is None:
                return DocumentText(state="not_found", error="문서 없음", doc_id=doc_id)
            has_permission = len(set(document.get("acl_groups") or []) & set(groups)) > 0
            if not has_permission:
                return DocumentText(state="forbidden", error="권한 없음", doc_id=doc_id)

            # 2) 글 모으기
            title = document.get("title", "")
            section_path:str = ""
            first_page = page
            full_text:str = ""
            is_whole_document = section_id is None and page is None
            if is_whole_document:
                full_text = await self.store.get_markdown(doc_id)
            if full_text == "":
                chunks = await self.store.get_chunks(doc_id=doc_id, section_id=section_id, page=page)
                if len(chunks) == 0:
                    return DocumentText(state="not_found", error="그 절 · 쪽의 글이 없음 (쪽 정보는 PDF 만 있음)",
                                        doc_id=doc_id, title=title)
                full_text = self._join_chunks(chunks=chunks, title=title)
                if not is_whole_document:
                    section_path = " > ".join(chunks[0].path)
                    first_page = chunks[0].page_from if page is None else page
        except PortError as e:
            return DocumentText(state="error", error=str(e), doc_id=doc_id)

        # 3) 정해진 길이만 자르기
        start = max(offset, 0)
        text = full_text[start:start + max_chars]
        next_offset = None
        if start + max_chars < len(full_text):
            next_offset = start + max_chars
        return DocumentText(doc_id=doc_id, title=title, section_path=section_path, page=first_page, text=text,
                            total_chars=len(full_text), next_offset=next_offset)

    @staticmethod
    def _join_chunks(chunks:list[SearchHit], title:str)->str:
        pieces = [_strip_prefix_lines(text=chunk.text, title=title) for chunk in chunks]        # 머리 줄 뺀 글
        return "\n\n".join(pieces)

    # [bong][2026-12-19] 문서 전체 글 (없으면 ''). 권한을 보지 않으므로 부르는 쪽이 먼저 확인해야 한다
    async def whole_text(self, doc_id:str)->str:
        text = await self.store.get_markdown(doc_id)
        if text != "":
            return text
        chunks = await self.store.get_chunks(doc_id=doc_id)
        title = chunks[0].title if len(chunks) > 0 else ""
        return self._join_chunks(chunks=chunks, title=title)

    #------------------------------------------------------------------
    # [bong][2026-12-19] 파일이 색인돼 있는지 · 지금 보기 범위로 볼 수 있는지 (DA-004)
    # => 파일을 바로 읽으면 문서 권한이 적용되지 않으므로, 읽기 전에 색인할 때의 권한을 확인한다
    # -in : path = canonical_path 결과, content_hash = 지금 파일의 sha256, groups = ['all']
    # -out: FileIndexState
    #------------------------------------------------------------------
    async def check_file(self, path:str, content_hash:str, groups:list[str])->FileIndexState:
        doc_id = make_doc_id(path)
        try:
            document = await self.store.get_document(doc_id)
        except PortError as e:
            return FileIndexState(state="error", error=str(e))
        if document is None:
            return FileIndexState(state="none")

        # 1) 권한 먼저 => 다시 색인하다 실패한 문서도 앞서 저장한 권한이 남아 있음
        acl_groups = document.get("acl_groups") or []
        is_forbidden = len(acl_groups) > 0 and len(set(acl_groups) & set(groups)) == 0
        if is_forbidden:
            return FileIndexState(state="forbidden")

        # 2) 바뀌었는지
        indexed_hash = document.get("content_hash")
        if indexed_hash is None:                        # 한 번도 색인에 성공하지 못한 문서
            return FileIndexState(state="none")
        if indexed_hash == content_hash:
            return FileIndexState(state="same", doc_id=doc_id)
        return FileIndexState(state="changed", doc_id=doc_id)
