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

__all__ = ["Retriever", "fuse_by_rank", "drop_same_body", "can_view"]

NEIGHBOR_WINDOW = 2         # [bong][2026-12-22] 절이 없는 문서(평문)는 앞뒤 이만큼의 조각까지만 넓힘 (DA-001 T020d)


#----------------------------------------------------------------------
# [bong][2026-12-29] 문서를 찾고 열 수 있는지 (DA-033) => 문서 그룹과 보기 범위가 하나라도 겹쳐야 함
# => 그룹이 빈 문서는 아무에게도 안 보임 (검색의 그룹 거르기와 같은 결과). check_file 은 그런 문서를 막지 않음 (파일을 바로 읽는 길)
# -in : acl_groups = ['인사'] | None, groups = ['all']
#----------------------------------------------------------------------
def can_view(acl_groups:list[str] | None, groups:list[str])->bool:
    return len(set(acl_groups or []) & set(groups)) > 0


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


#----------------------------------------------------------------------
# [bong][2026-12-22] 조각의 토큰 수 => 저장된 값이 없으면 글자 수로 어림 (한국어는 대략 두 글자에 한 토큰)
#----------------------------------------------------------------------
def _token_count(hit:SearchHit)->int:
    if hit.tokens > 0:
        return hit.tokens
    return len(hit.text) // 2 + 1


#----------------------------------------------------------------------
# [bong][2026-12-22] 가운데 조각에서 앞뒤로 번갈아 붙일 조각 고르기 (DA-001 T020d)
# => 이어지는 조각만 붙인다. 상한을 넘거나 이미 보인 조각을 만나면 그 방향은 멈춤 (글 중간이 비지 않게)
# -in : siblings = 같은 절의 조각들 (번호순), center = 가운데 조각의 위치
# -in : max_tokens = 1200 (가운데 조각까지 합한 상한), used_ids = 이미 다른 근거에 들어간 조각 id
# -out: window:list[SearchHit] (번호순, 가운데 조각은 늘 들어감)
#----------------------------------------------------------------------
def _pick_window(siblings:list[SearchHit], center:int, max_tokens:int, used_ids:set)->list[SearchHit]:
    first = center                                      # 창의 첫 위치
    last = center                                       # 창의 끝 위치
    total_tokens = _token_count(siblings[center])
    can_go_front = True
    can_go_back = True
    while can_go_front or can_go_back:
        # 1) 앞으로 하나
        if can_go_front:
            can_go_front = False
            if first > 0:
                candidate = siblings[first - 1]
                fits = total_tokens + _token_count(candidate) <= max_tokens
                if fits and candidate.chunk_id not in used_ids:
                    first -= 1
                    total_tokens += _token_count(candidate)
                    can_go_front = True
        # 2) 뒤로 하나
        if can_go_back:
            can_go_back = False
            if last < len(siblings) - 1:
                candidate = siblings[last + 1]
                fits = total_tokens + _token_count(candidate) <= max_tokens
                if fits and candidate.chunk_id not in used_ids:
                    last += 1
                    total_tokens += _token_count(candidate)
                    can_go_back = True
    return siblings[first:last + 1]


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
    # [bong][2026-12-21] -option : judge = 관련 판정기 (default=None → 판정 안 함, DA-001 T020c)
    def __init__(self, store, embedder, reranker, branch_limit:int=30, rrf_k:int=60, candidates:int=30, judge=None):
        self.store = store
        self.embedder = embedder
        self.reranker = reranker
        self.judge = judge                      # [bong][2026-12-21] 조각마다 '질문과 관련 있나' 확률 (없으면 None)
        self.branch_limit = branch_limit
        self.rrf_k = rrf_k
        self.candidates = candidates

    #------------------------------------------------------------------
    # 검색
    # -in : query = '숙박비 한도', top_k = 5, groups = ['all']
    # -out: SearchResult (status = ok | degraded | empty_index | error)
    #------------------------------------------------------------------
    # [bong][2026-12-29] -option : included = 이 문서들 안에서만 찾음 (default=None → 모두, [] 이면 결과 없음. DA-035)
    async def search(self, query:str, top_k:int, groups:list[str], included:list[str] | None=None)->SearchResult:
        assert query, f'query is empty'
        degraded:list = []
        timings:dict = {}

        try:
            # 1) 색인된 문서가 하나도 없으면 검색하지 않고 알림
            if not await self.store.has_chunks():
                return SearchResult(status="empty_index")

            # 2) 벡터 검색 + 전문 검색
            start_time = time.perf_counter()
            fused = await self.hybrid_search(query=query, allowed=groups, degraded=degraded, included=included)
            timings["search"] = round((time.perf_counter() - start_time) * 1000, 1)
        except PortError as e:
            return SearchResult(status="error", error=str(e), degraded=degraded)

        # 3) 리랭크
        start_time = time.perf_counter()
        ranked = await self.rerank(query=query, hits=fused[:self.candidates], degraded=degraded)
        timings["rerank"] = round((time.perf_counter() - start_time) * 1000, 1)

        # 4) 같은 본문 하나만 → 앞 top_k 건
        if included is not None:                # [bong][2026-12-29] 계약서끼리 똑같은 조항이 많음 => 다른 문서의 것은 함께 둠 (DA-035)
            ranked = [hit.model_copy(update={"body_hash": f'{hit.doc_id}:{hit.body_hash or hit.chunk_id}'}) for hit in ranked]
        hits = drop_same_body(ranked)[:top_k]
        status = "ok"
        if len(degraded) > 0:
            status = "degraded"
        return SearchResult(status=status, degraded=degraded, hits=hits, timings_ms=timings)

    # [bong][2026-12-19] 문서중앙화 검색(mpower_search.py)도 함께 씀. excluded = 뺄 문서 id
    async def hybrid_search(self, query:str, allowed:list[str], degraded:list, excluded:list[str]=(),
                            included:list[str] | None=None)->list[SearchHit]:
        narrow = {} if included is None else {"included": included}         # [bong][2026-12-29] 조건이 없으면 지금까지와 똑같이 부름 (DA-035)
        try:
            vectors = await self.embedder.embed([query])
        except PortError:
            degraded.append("embed")            # 임베딩이 안 되면 전문 검색만
            text_hits = await self.store.text_search(query=query, allowed=allowed, limit=self.branch_limit, excluded=excluded, **narrow)
            return fuse_by_rank([text_hits], rrf_k=self.rrf_k)

        vector_hits, text_hits = await asyncio.gather(
            self.store.vector_search(vector=vectors[0], allowed=allowed, limit=self.branch_limit, excluded=excluded, **narrow),
            self.store.text_search(query=query, allowed=allowed, limit=self.branch_limit, excluded=excluded, **narrow))
        return fuse_by_rank([vector_hits, text_hits], rrf_k=self.rrf_k)

    #------------------------------------------------------------------
    # [bong][2026-12-21] 조각마다 질문과 관련 있는지 확률 (DA-001 T020c)
    # -in : query = '주차증 신청은 어디에?', hits = 검색 결과
    # -out: probs:list[float] | None (판정기가 없거나 실패하면 None → 부르는 쪽이 거르지 않음)
    #------------------------------------------------------------------
    async def judge_relevance(self, query:str, hits:list[SearchHit])->list[float] | None:
        if self.judge is None or len(hits) == 0:
            return None
        texts = [hit.text for hit in hits]      # 글만 뽑음
        try:
            return await self.judge.judge(question=query, texts=texts)
        except PortError:
            return None

    #------------------------------------------------------------------
    # [bong][2026-12-22] 조각을 같은 절로 넓히기 (DA-001 T020d)
    # => 규정은 조건 · 예외가 옆 항에 있는 일이 많아, 찾은 조각 하나만 주면 답에서 빠진다
    # => 모든 조각의 자기 글 몫을 먼저 떼어 두고, 남은 토큰으로 순위가 높은 조각부터 넓힌다
    # => 앞 근거를 넓히다 이미 들어간 조각은 다시 싣지 않는다
    # => 권한 : 같은 문서 안에서만 넓힌다. 권한은 문서 단위라 찾은 조각을 볼 수 있으면 옆 조각도 볼 수 있음
    # -in : hits = 순위순 조각, max_tokens = 1200 (근거 하나), total_max_tokens = 3000 (모두 합쳐)
    # -out: expanded:list[SearchHit] | None (저장소 오류면 None → 부르는 쪽이 넓히지 않은 조각을 씀)
    #------------------------------------------------------------------
    async def expand_sections(self, hits:list[SearchHit], max_tokens:int, total_max_tokens:int)->list[SearchHit] | None:
        spare_tokens = total_max_tokens                         # 넓히는 데 쓸 수 있는 남은 토큰 (0 이하면 넓히지 않음)
        for hit in hits:
            spare_tokens -= _token_count(hit)

        used_ids:set = set()                                    # 이미 실은 조각
        chunks_by_place:dict = {}                               # (문서, 절) → 조각들 (같은 절을 두 번 읽지 않게)
        expanded:list = []
        for hit in hits:
            # 1) 앞 근거에 이미 들어갔으면 건너뛰고, 떼어 둔 몫을 돌려줌
            if hit.chunk_id in used_ids:
                spare_tokens += _token_count(hit)
                continue

            # 2) 같은 절의 조각 (절이 없으면 앞뒤 몇 개)
            place = (hit.doc_id, hit.section_id)
            if place not in chunks_by_place:
                try:
                    chunks_by_place[place] = await self.store.get_chunks(doc_id=hit.doc_id, section_id=hit.section_id)
                except PortError:
                    return None
            siblings = chunks_by_place[place]
            center = -1
            for position, chunk in enumerate(siblings):
                if chunk.chunk_id == hit.chunk_id:
                    center = position
            if center < 0:                                      # 그 사이 다시 색인돼 조각이 바뀜 => 찾은 글 그대로
                used_ids.add(hit.chunk_id)
                expanded.append(hit)
                continue
            if hit.section_id is None:
                start = max(center - NEIGHBOR_WINDOW, 0)
                siblings = siblings[start:center + NEIGHBOR_WINDOW + 1]
                center -= start

            # 3) 상한 안에서 앞뒤로 넓힘
            own_tokens = _token_count(hit)
            window_limit = min(max_tokens, own_tokens + spare_tokens)
            window = _pick_window(siblings=siblings, center=center, max_tokens=window_limit, used_ids=used_ids)
            for chunk in window:
                used_ids.add(chunk.chunk_id)
                if chunk.chunk_id != hit.chunk_id:
                    spare_tokens -= _token_count(chunk)

            # 4) 글 이어 붙이기 ([문서 > 절] 머리 줄은 맨 앞 것만)
            pieces = [window[0].text]
            for chunk in window[1:]:
                pieces.append(_strip_prefix_lines(text=chunk.text, title=chunk.title))
            expanded.append(hit.model_copy(update={"text": "\n\n".join(pieces)}))
        return expanded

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
            has_permission = can_view(acl_groups=document.get("acl_groups"), groups=groups)      # [bong][2026-12-29] 규칙을 함수로 뺌 (DA-033)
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
