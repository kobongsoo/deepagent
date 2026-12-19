#----------------------------------------------------------------------
# 문서중앙화 색인에서 찾기 — 지금 읽을 수 있는 글만 돌려준다 (DA-006 US2 · US3, FR-003 ~ 009)
# - 1번 거르기 : 볼 수 있는 폴더 안에서만 검색          (속도를 위한 것)
# - 2번 거르기 : 찾은 파일을 서버에 다시 확인          (권한 검사. 리랭커와 모델에 보내기 전에 한다)
# - 확인하지 못하면 MpowerError 를 그대로 올린다 => 부르는 쪽은 문서중앙화 글을 하나도 쓰지 않아야 한다
# - 확인에서 빠진 문서가 있었는지는 결과에도 기록에도 적지 않는다 (FR-007)
#----------------------------------------------------------------------
#--------------------------------------------------------------------------------
# 호출 예시
# retriever = MpowerRetriever(gate=reader, store=store, embedder=embedder, reranker=reranker)
# result = await retriever.search(query='포장비 비중', top_k=5, folders=['0:N2026…'])
#--------------------------------------------------------------------------------
from da_core import SearchHit, SearchResult

from .block import Retriever, drop_same_body

__all__ = ["MpowerRetriever"]

MAX_RETRIES = 2                     # 모자랄 때 다시 찾는 횟수 (FR-008)


class MpowerRetriever:

    #------------------------------------------------------------------
    # 클래스 초기화
    # -in : gate = 서버에 권한을 묻는 포트(MpowerGate), store = 문서중앙화 전용 저장소
    # -option : options = Retriever 와 같은 값 (branch_limit · rrf_k · candidates)
    #------------------------------------------------------------------
    def __init__(self, gate, store, embedder, reranker, **options):
        self.gate = gate
        self.store = store
        # 권한 확인이 없는 검색기라 밖에 내놓지 않고 안에서만 쓴다
        self._searcher = Retriever(store=store, embedder=embedder, reranker=reranker, **options)

    #==================================================================
    # 찾기
    # -in : query = '포장비 비중', top_k = 5
    # -in : folders = 지금 볼 수 있는 폴더들 ['0:N2026…'] (gate.index_folders 가 준 것)
    # -out: SearchResult (status = ok | degraded). 확인하지 못하면 MpowerError
    #==================================================================
    async def search(self, query:str, top_k:int, folders:list[str])->SearchResult:
        assert query, f'query is empty'
        degraded:list = []
        checked:dict[tuple[str, str], bool] = {}        # (폴더, 파일) → 읽어도 되는지. 이 검색 한 번에만 쓴다
        refused_ids:list = []                           # 다시 찾을 때 뺄 문서
        readable:list[SearchHit] = []

        for attempt in range(1 + MAX_RETRIES):
            # 1) 볼 수 있는 폴더 안에서 검색
            found = await self._searcher.hybrid_search(query=query, allowed=folders, degraded=degraded, excluded=refused_ids)
            candidates = found[:self._searcher.candidates]

            # 2) 처음 본 파일만 서버에 확인
            unknown:list = []
            for hit in candidates:
                file_key = (hit.folder_key, hit.file_id)
                if file_key not in checked and file_key not in unknown:
                    unknown.append(file_key)
            if len(unknown) > 0:
                alive = await self.gate.index_check(unknown)
                for file_key in unknown:
                    checked[file_key] = file_key in alive

            # 3) 읽어도 되는 글만 남김. 모자라고 빠진 것이 있으면 그 문서를 빼고 다시
            readable = [hit for hit in candidates if checked[(hit.folder_key, hit.file_id)]]
            newly_refused = set(hit.doc_id for hit in candidates if not checked[(hit.folder_key, hit.file_id)])
            is_enough = len(drop_same_body(readable)) >= top_k
            if is_enough or len(newly_refused) == 0:
                break
            refused_ids = refused_ids + sorted(newly_refused)

        # 4) 남은 것만 리랭커로
        ranked:list = []
        if len(readable) > 0:
            ranked = await self._searcher.rerank(query=query, hits=readable, degraded=degraded)
        unique_names = list(dict.fromkeys(degraded))    # 다시 찾으면서 같은 이름이 여러 번 적힐 수 있음
        return SearchResult(status="degraded" if len(unique_names) > 0 else "ok", degraded=unique_names,
                            hits=drop_same_body(ranked)[:top_k])

    #------------------------------------------------------------------
    # 문서 전체 글 => 열 때마다, 이어 읽을 때도 서버에 다시 확인한다 (FR-009)
    # -in : doc_id = 'm_…', folder_key = '0:N2026…', file_id = 'F2026…'
    # -out: text:str | None = 지금 읽을 수 없거나 저장된 글이 없으면 None
    #------------------------------------------------------------------
    async def open_text(self, doc_id:str, folder_key:str, file_id:str)->str | None:
        alive = await self.gate.index_check([(folder_key, file_id)])
        if (folder_key, file_id) not in alive:
            return None
        text = await self._searcher.whole_text(doc_id)
        return text if text != "" else None
