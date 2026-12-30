#----------------------------------------------------------------------
# UNI-INDEX 연결 — 색인(DocIndexer) · 검색(DocSearch) 포트 구현
# - 설치 : uv pip install --python .venv/bin/python -e ../UNI-INDEX/bindings/python
# - 켜기 : 설정 [store] backend = "uni"   (기본은 "mongo")
# - 파일 찾기 · 글 뽑기 · 임베딩 · 저장 · 검색 · 리랭크를 모두 라이브러리(Rust)가 한다. 여기서는 자료형과 오류만 바꾼다
#   => 기본은 이 컴퓨터의 SQLite 파일에 저장하므로 MongoDB 가 필요 없다. [bong][2026-12-24] MongoDB · Qdrant 서버에도 둘 수 있음 (UI-002)
#----------------------------------------------------------------------
#--------------------------------------------------------------------------------
# 호출 예시
# store = UniStore(lib_path='…/libuni_index.dylib', db_name='deepagent', store={'type': 'sqlite', 'path': '…/deepagent.db'}, options={'embed': {…}, 'rerank': {…}, 'parser': {…}})
# report = await UniIndexer(store=store).index(path='/문서', groups=['all'])
# result = await UniSearch(store=store).search(query='숙박비 한도', top_k=5, groups=['all'])
# await store.aclose()
#--------------------------------------------------------------------------------
import asyncio
import hashlib
import os
import threading
import time
from typing import Callable

from da_core import (DocumentText, FileIndexState, IndexFailure, IndexReport, MediaFile, MediaResult, PortError, ScanBlocked, SearchHit, SearchResult, SimilarResult,
                     canonical_path, nfc)

__all__ = ["scan_then_index", "UniStore", "UniIndexer", "UniSearch"]

MAX_SPLIT_DOCS = 30             # [bong][2026-12-29] 조건으로 좁힌 문서가 이보다 적으면 문서마다 따로 찾음 (DA-035)
SPLIT_AT_ONCE = 6               # 그때 함께 보낼 수
MAX_TITLES = 10                 # [bong][2026-12-30] 보고에 싣는 제목 수 (DA-039)
SCAN_PROGRESS_EVERY = 20        # [bong][2026-12-30] 안전 검사 중임을 알리는 간격
MEDIA_KINDS = ["cad", "cad3d", "image", "audio", "video"]        # [bong][2026-12-24] cad3d 더함. find_media 가 볼 종류 (문서는 search_docs 가 찾음)


#######################################################################################################
# 저장소 — 열린 라이브러리 핸들 하나 (색인과 검색이 함께 씀)
#######################################################################################################
class UniStore:

    #------------------------------------------------------------------
    # 클래스 초기화 => 라이브러리는 처음 쓸 때 연다
    # -in : lib_path = 라이브러리 파일, db_name = 화면에 보일 이름 'deepagent'
    # -in : store = 색인을 둘 곳 {'type': 'sqlite', 'path': '…/deepagent.db'} (없으면 만듦)
    # -in : options = store 를 뺀 나머지 설정 (embed · rerank · parser · extensions · search · media)
    #------------------------------------------------------------------
    def __init__(self, lib_path:str, db_name:str, store:dict, options:dict):
        assert lib_path, f'lib_path is empty'
        assert db_name, f'db_name is empty'
        assert store, f'store is empty'
        self.lib_path = lib_path
        self.db_name = db_name
        self.options = {**options, "store": store}      # [bong][2026-12-24] db → store (UI-002)
        self.fields = None                              # [bong][2026-12-29] 뽑아 저장한 값 (SqliteFieldStore, 없으면 None) => 문서를 지울 때 함께 지움 (DA-035)
        self._index = None
        self._open_lock = threading.Lock()                                  # 여러 스레드가 동시에 열지 않게

    def _open(self):
        with self._open_lock:
            if self._index is None:
                try:
                    from uni_index import UniIndex              # 이 저장 방식을 쓸 때만 필요
                except ImportError as e:
                    raise PortError("uni", "uni_index 패키지가 없음 (UNI-INDEX/bindings/python 을 설치하세요)") from e
                self._index = UniIndex(self.lib_path, options=self.options)
            return self._index

    #------------------------------------------------------------------
    # 라이브러리 부르기
    # -in : method = 'search', params = {'query': …}
    # -option : on_progress = 진행 상황 한 줄을 받는 함수 (False 를 주면 다음 파일 앞에서 멈춤)
    # -out: 결과 사전 (실패하면 PortError)
    #------------------------------------------------------------------
    def call_sync(self, method:str, params:dict, on_progress=None)->dict:
        try:
            return self._open().call(method, params, on_progress=on_progress)
        except PortError:
            raise
        except Exception as e:                  # UniIndexError => 이 파일 밖에서는 라이브러리의 오류 이름을 모름
            service = getattr(e, "service", "uni")
            message = getattr(e, "message", f'{type(e).__name__}: {e}')
            raise PortError(service, message) from e

    # 별도 스레드에서 부르기 => 다른 일이 멈추지 않게
    async def call(self, method:str, params:dict, on_progress=None)->dict:
        if method == "remove_document" and self.fields is not None:         # [bong][2026-12-29] DA-035 FR-014. 값을 먼저 => 못 지우면 문서도 그대로 두고 알림
            await self.fields.remove_fields(doc_id=params["doc_id"])
        return await asyncio.to_thread(self.call_sync, method, params, on_progress)

    async def ping(self):
        await self.call("status", {})

    # -out: {doc_id: 문서 행} (행의 칸 이름은 MongoDB 의 것과 같게)
    async def list_documents(self)->dict[str, dict]:
        answer = await self.call("list_documents", {})
        documents:dict = {}
        for row in answer["documents"]:
            documents[row["doc_id"]] = {**row, "acl_groups": row["groups"]}
        return documents

    async def aclose(self):
        if self._index is not None:
            await asyncio.to_thread(self._index.close)
            self._index = None


#######################################################################################################
# [bong][2026-12-30] 안전 검사를 하고 색인 (DA-039) — 터미널 · 대화의 UniIndexer 와 웹의 [색인] 탭이 함께 씀
#######################################################################################################
def _file_hash(path:str)->str:
    with open(path, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


#----------------------------------------------------------------------
# 라이브러리가 폴더를 스스로 훑으므로, 파일 목록을 먼저 받아 모두 검사함
# => 걸린 것이 없으면 지금처럼 한 번에, 있으면 깨끗한 파일만 하나씩 넘김 (그때는 사라진 문서 지우기를 하지 않고 알림)
# -in : params = 라이브러리의 index 인자, scanner = FileScanner | None (None 이면 검사 없이 그대로)
# -in : on_progress = 한 줄을 받는 함수. False 를 주면 멈춤
# -out: 라이브러리의 보고 + 'blocked' · 'notices'
#----------------------------------------------------------------------
async def scan_then_index(store, scanner, params:dict, on_progress)->dict:
    if scanner is None:
        return await store.call("index", params, on_progress=on_progress)
    start_time = time.monotonic()
    state = await scanner.describe()
    if state["stop"] != "":
        return {**IndexReport(path=params["path"], stopped=state["stop"]).model_dump(), "unsupported": {}}

    # 1) 모두 검사
    files = (await store.call("scan", {"path": params["path"], "skip_links": params.get("skip_links", False)}))["files"]
    clean_files:list = []; blocked:list = []; failed:list = []
    for position, file_path in enumerate(files):
        try:
            content_hash = await asyncio.to_thread(_file_hash, file_path)
        except OSError as e:
            failed.append(IndexFailure(path=nfc(file_path), reason=str(e)))
            continue
        verdict = await scanner.scan(path=file_path, content_hash=content_hash)
        note = ""
        if verdict.result == "blocked":
            blocked.append(ScanBlocked(path=nfc(file_path), kind=verdict.kind, reason=verdict.reason()))
            note = f'안전 검사: {verdict.reason()} — 건너뜀'
        else:
            clean_files.append(file_path)
            if verdict.result == "warned":
                note = f'안전 검사 주의: {verdict.reason()}'
        if note != "" or position == 0 or (position + 1) % SCAN_PROGRESS_EVERY == 0:
            line = f'{position + 1}/{len(files)}  {nfc(os.path.basename(file_path))}  {note or "안전 검사 중"}'
            if on_progress(line) is False:
                stopped = f'안전 검사 {position + 1}/{len(files)}건에서 멈춤'
                return {**IndexReport(path=params["path"], total=len(files), blocked=blocked, notices=state["notices"], stopped=stopped).model_dump(), "unsupported": {}}

    # 2) 걸린 것이 없으면 한 번에
    if len(blocked) == 0 and len(failed) == 0:
        answer = await store.call("index", params, on_progress=on_progress)
        return {**answer, "blocked": [], "notices": state["notices"]}

    # 3) 예전에 넣은 걸린 문서는 색인에서 지움
    blocked_paths = {canonical_path(row.path) for row in blocked}
    for doc_id, document in (await store.list_documents()).items():
        if document["path"] in blocked_paths:
            await store.call("remove_document", {"doc_id": doc_id})

    # 4) 깨끗한 파일만 하나씩
    report = IndexReport(path=params["path"], total=len(files), blocked=blocked, failed=failed, notices=list(state["notices"]))
    if params.get("prune", False):
        report.notices.append("안전 검사로 건너뛴 파일이 있어 사라진 문서 지우기는 이번에 하지 않았습니다")
    limit_sec = params.get("timeout_sec", 0)
    for position, file_path in enumerate(clean_files):
        left_sec = limit_sec - (time.monotonic() - start_time) if limit_sec > 0 else 0
        if limit_sec > 0 and left_sec <= 0:
            report.stopped = f'시간 상한 {limit_sec:.0f}초를 넘어 {position}/{len(clean_files)}건에서 멈춤 (다시 시키면 이어서 함)'
            break

        def renumber(line:str, position:int=position):      # 라이브러리는 늘 '1/1  이름' 으로 알림
            return on_progress(line.replace("1/1  ", f'{position + 1}/{len(clean_files)}  ', 1))
        answer = await store.call("index", {**params, "path": file_path, "prune": False, "timeout_sec": float(left_sec)}, on_progress=renumber)
        one = IndexReport.model_validate(answer)
        for name in ["added", "updated", "skipped", "chunks"]:
            setattr(report, name, getattr(report, name) + getattr(one, name))
        report.failed += one.failed
        report.titles = (report.titles + one.titles)[:MAX_TITLES]
        report.searchable = report.searchable and one.searchable
        if one.stopped != "":
            report.stopped = one.stopped
            break
    report.elapsed_sec = round(time.monotonic() - start_time, 1)
    return {**report.model_dump(), "unsupported": {}}


#######################################################################################################
# 색인
#######################################################################################################
class UniIndexer:

    # -in : store = UniStore
    # [bong][2026-12-30] -option : scanner = FileScanner (default=None → 검사 안 함, DA-039)
    def __init__(self, store:UniStore, scanner=None):
        self.store = store
        self.scanner = scanner

    # 색인 대상 파일 찾기 (지원 형식이 없으면 [])
    def scan(self, path:str)->list[str]:
        return self.store.call_sync("scan", {"path": path})["files"]

    #------------------------------------------------------------------
    # 색인 실행 => 뜻은 da_index.Indexer.index 와 같다
    # -out: IndexReport (서버 장애로 멈추면 report.stopped 에 이유)
    #------------------------------------------------------------------
    async def index(self, path:str, groups:list[str], force:bool=False, prune:bool=False, timeout_sec:float=0,
                    on_progress:Callable[[str], None] | None=None)->IndexReport:
        assert path, f'path is empty'
        assert len(groups) > 0, f'groups is empty'
        loop = asyncio.get_running_loop()
        is_cancelled = threading.Event()

        # 라이브러리는 다른 스레드에서 부르므로, 화면에 쓰는 일은 원래 스레드로 넘긴다
        def report_progress(line:str)->bool:
            if on_progress is not None and not is_cancelled.is_set():
                loop.call_soon_threadsafe(on_progress, line)
            return not is_cancelled.is_set()        # False 면 다음 파일 앞에서 멈춤

        params = {"path": path, "groups": list(groups), "force": force, "prune": prune, "timeout_sec": float(timeout_sec)}
        # [bong][2026-12-29] 사라진 파일을 색인에서 지우면 그 문서의 저장 값도 지움 (DA-035 FR-014). 라이브러리는 무엇을 지웠는지 알려 주지 않아 앞뒤를 견줌
        fields = self.store.fields
        cleans_fields = prune and fields is not None and fields.has_file()
        try:
            before = await self.store.list_documents() if cleans_fields else {}
            answer = await scan_then_index(store=self.store, scanner=self.scanner, params=params, on_progress=report_progress)
        except asyncio.CancelledError:              # Ctrl+C => 스레드는 못 끊으므로 지금 문서까지만 하게 알림
            is_cancelled.set()
            raise
        except PortError as e:
            return IndexReport(path=path, stopped=f'색인을 멈춤 — {e}')
        report = IndexReport.model_validate(answer)
        if cleans_fields:
            try:
                after = await self.store.list_documents()
                for doc_id in before.keys() - after.keys():
                    await fields.remove_fields(doc_id=doc_id)
            except PortError as e:                  # 색인은 끝났으므로 그 결과에 덧붙여 알림. 남은 값은 색인에 없는 문서라 찾기에 나오지 않음
                report.stopped = report.stopped or f'색인은 끝났지만 지운 문서의 저장 값을 정리하지 못함 — {e}'
        return report


#######################################################################################################
# 검색
#######################################################################################################
class UniSearch:

    #------------------------------------------------------------------
    # 클래스 초기화
    # -in : store = UniStore
    # -option : judge = 관련 판정기 (default=None → 판정 안 함)
    #------------------------------------------------------------------
    def __init__(self, store:UniStore, judge=None):
        self.store = store
        self.judge = judge

    # -out: SearchResult (status = ok | degraded | empty_index | error)
    async def search(self, query:str, top_k:int, groups:list[str], included:list[str] | None=None)->SearchResult:
        assert query, f'query is empty'
        params = {"query": query, "top_k": top_k, "groups": list(groups)}
        try:
            if included is not None:
                return await self._search_in(params=params, doc_ids=list(included))
            return SearchResult.model_validate(await self.store.call("search", params))
        except PortError as e:
            return SearchResult(status="error", error=str(e))

    #------------------------------------------------------------------
    # [bong][2026-12-29] 정한 문서 안에서만 찾기 (DA-035)
    # => 라이브러리는 글이 똑같은 조각을 하나만 남긴다. 계약서끼리는 같은 조항이 많아, 한 번에 찾으면 다른 문서의 조항이 없는 것처럼 보임
    #    그래서 문서마다 따로 찾아 점수(리랭커가 같은 질문에 준 것)로 합침. 문서가 많으면 어차피 앞의 몇 건만 보이므로 한 번에 찾음
    # -in : params = search 인자, doc_ids = 찾을 문서들
    # -out: SearchResult (하나라도 실패하면 PortError => 빠진 문서를 모른 채 답하지 않게)
    #------------------------------------------------------------------
    async def _search_in(self, params:dict, doc_ids:list[str])->SearchResult:
        if len(doc_ids) == 0 or len(doc_ids) > MAX_SPLIT_DOCS:
            return SearchResult.model_validate(await self.store.call("search", {**params, "doc_ids": doc_ids}))
        slots = asyncio.Semaphore(SPLIT_AT_ONCE)

        async def search_one(doc_id:str)->SearchResult:
            async with slots:
                return SearchResult.model_validate(await self.store.call("search", {**params, "doc_ids": [doc_id]}))

        results = await asyncio.gather(*[search_one(doc_id) for doc_id in doc_ids])
        merged = results[0]
        for result in results[1:]:
            merged.hits += result.hits
            merged.degraded += [name for name in result.degraded if name not in merged.degraded]
            if result.status != "ok":
                merged.status = result.status
        merged.hits = sorted(merged.hits, key=lambda hit: hit.score, reverse=True)[:params["top_k"]]
        return merged

    #------------------------------------------------------------------
    # 도면 · 사진 · 녹음 · 동영상을 말로 찾기 => 적힌 글자로 찾은 것(hits)과 생김새로 찾은 것(media_hits)을 따로
    # -out: MediaResult (실패하면 PortError)
    #------------------------------------------------------------------
    async def find_media(self, query:str, top_k:int, groups:list[str])->MediaResult:
        params = {"query": query, "top_k": top_k, "media_top_k": top_k, "kinds": MEDIA_KINDS, "groups": list(groups)}
        return MediaResult.model_validate(await self.store.call("search", params))

    #------------------------------------------------------------------
    # 이미지 · 도면 파일과 비슷한 것 찾기 (질문 파일은 저장하지 않음)
    # -option : kinds = ['cad', 'cad3d'] 이면 도면 · 3D 캐드만
    # -out: SimilarResult (실패하면 PortError)
    #------------------------------------------------------------------
    async def find_similar(self, path:str, top_k:int, groups:list[str], kinds:list[str] | None=None)->SimilarResult:
        params = {"path": path, "top_k": top_k, "groups": list(groups), "kinds": kinds}
        return SimilarResult.model_validate(await self.store.call("search_by_file", params))

    #------------------------------------------------------------------
    # [bong][2026-12-27] 색인한 원본 파일 찾기 (DA-030 FR-008)
    # -in : doc_id = 'd_70f5…', groups = ['all'] (설정에서만 옴)
    # -out: MediaFile | None = 없거나 볼 수 없음 (둘을 구별해 알리지 않음). 색인을 열 수 없으면 PortError
    #------------------------------------------------------------------
    async def media_file(self, doc_id:str, groups:list[str])->MediaFile | None:
        documents = await self.store.list_documents()
        document = documents.get(doc_id)
        if document is None:
            return None
        is_visible = any(group in groups for group in document["acl_groups"])
        if not is_visible:
            return None
        content_hash = document.get("content_hash")
        if content_hash is None:                        # 색인에 실패한 파일은 지문이 없을 수 있음
            content_hash = ""
        return MediaFile(doc_id=doc_id, title=document["title"], path=document["path"], kind=document["kind"], content_hash=content_hash)

    # 원문 열기 (정해진 글자 수씩). 권한이 없으면 제목도 알리지 않음
    async def get_document(self, doc_id:str, groups:list[str], section_id:int | None=None, page:int | None=None,
                           offset:int=0, max_chars:int=8000)->DocumentText:
        params = {"doc_id": doc_id, "groups": list(groups), "section_id": section_id, "page": page,
                  "offset": offset, "max_chars": max_chars}
        try:
            return DocumentText.model_validate(await self.store.call("get_document", params))
        except PortError as e:
            return DocumentText(state="error", error=str(e), doc_id=doc_id)

    # 파일이 색인돼 있는지 · 볼 수 있는지 (path = canonical_path 결과)
    async def check_file(self, path:str, content_hash:str, groups:list[str])->FileIndexState:
        params = {"path": path, "content_hash": content_hash, "groups": list(groups)}
        try:
            return FileIndexState.model_validate(await self.store.call("check_file", params))
        except PortError as e:
            return FileIndexState(state="error", error=str(e))

    # 조각마다 질문과 관련 있는 확률 (판정기가 없거나 실패하면 None)
    async def judge_relevance(self, query:str, hits:list[SearchHit])->list[float] | None:
        if self.judge is None or len(hits) == 0:
            return None
        texts = [hit.text for hit in hits]      # 글만 뽑음
        try:
            return await self.judge.judge(question=query, texts=texts)
        except PortError:
            return None

    # 조각을 같은 절로 넓히기 (오류면 None). 이미 권한으로 거른 조각만 받으므로 groups 는 보내지 않음
    async def expand_sections(self, hits:list[SearchHit], max_tokens:int, total_max_tokens:int)->list[SearchHit] | None:
        params = {"chunk_ids": [hit.chunk_id for hit in hits], "groups": None,
                  "max_tokens": max_tokens, "total_max_tokens": total_max_tokens}
        try:
            answer = await self.store.call("expand", params)
        except PortError:
            return None
        score_by_id = {hit.chunk_id: hit.score for hit in hits}
        expanded:list = []
        for row in answer["hits"]:
            hit = SearchHit.model_validate(row)
            expanded.append(hit.model_copy(update={"score": score_by_id[hit.chunk_id]}))
        return expanded
