#----------------------------------------------------------------------
# 색인 블록 — DocIndexer 포트 구현
# - 순서 : 대상 찾기 → 텍스트 추출 + 청킹(파서) → 벡터 생성 → 저장 → 검색되는지 확인
# - CLI `index` 와 대화 도구 index_documents 가 같은 이 코드를 쓴다
# - 안 바뀐 문서는 건너뛰므로, 중간에 멈춰도 다시 시키면 나머지부터 이어서 한다
#----------------------------------------------------------------------
#--------------------------------------------------------------------------------
# 호출 예시
# indexer = Indexer(parser=parser, embedder=embedder, store=store, extensions=['.pdf', '.hwp'])
# report = await indexer.index(path='/docs/규정', groups=['all'], on_progress=print)
#--------------------------------------------------------------------------------
import asyncio
import hashlib
import os
import time
import uuid
from datetime import datetime, timezone
from typing import Callable

# [bong][2026-12-19] make_doc_id 는 da_core 로 옮김 (여기서도 같은 이름으로 쓸 수 있음)
from da_core import IndexFailure, IndexReport, PortError, ScanBlocked, canonical_path, is_same_or_under, make_doc_id, nfc

__all__ = ["Indexer", "make_doc_id"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
LOCK_LEASE_SEC = 180            # 색인 잠금 기한(초) — 돌고 있는 동안 계속 늘린다
LOCK_RENEW_SEC = 60             # 잠금을 늘리는 간격(초)
SEARCHABLE_TIMEOUT_SEC = 60     # 새 문서가 검색될 때까지 기다리는 최대 시간(초)
MAX_TITLES = 10                 # 보고에 싣는 제목 수


# 파일 내용 지문
def _file_hash(path:str)->str:
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            block = f.read(1024 * 1024)     # 1MB 씩
            if not block:
                break
            digest.update(block)
    return digest.hexdigest()


#######################################################################################################
# 색인기
#######################################################################################################
class Indexer:

    #------------------------------------------------------------------
    # 클래스 초기화
    # -in : parser · embedder · store = 포트
    # -in : extensions = 색인할 확장자 ['.pdf', '.hwp', …]
    #------------------------------------------------------------------
    # [bong][2026-12-30] -option : scanner = FileScanner (default=None → 검사 안 함, DA-039)
    def __init__(self, parser, embedder, store, extensions:list[str], scanner=None):
        self.scanner = scanner
        self.parser = parser
        self.embedder = embedder
        self.store = store
        self.extensions = [extension.lower() for extension in extensions]      # 소문자로 비교

    #------------------------------------------------------------------
    # 색인 대상 파일 찾기
    # -in : path = 파일 또는 폴더 (폴더면 하위까지)
    # -out: files:list = 절대경로 목록 (이름순). 지원 형식이 없으면 []
    #------------------------------------------------------------------
    def scan(self, path:str)->list[str]:
        if os.path.isfile(path):
            if self._is_supported(os.path.basename(path)):
                return [path]
            return []

        files:list = []
        for folder, folder_names, file_names in os.walk(path):
            # 숨김 폴더(.git 등)는 들어가지 않음, 나머지는 이름순
            folder_names[:] = sorted(name for name in folder_names if not name.startswith("."))
            for file_name in sorted(file_names):
                if self._is_supported(file_name):
                    files.append(os.path.join(folder, file_name))
        return files

    def _is_supported(self, file_name:str)->bool:
        is_temporary = file_name.startswith(".") or file_name.startswith("~$")      # 숨김 · 오피스 임시 파일
        extension = os.path.splitext(file_name)[1].lower()
        return not is_temporary and extension in self.extensions

    #------------------------------------------------------------------
    # 색인 실행
    # -in : path = 파일 또는 폴더, groups = 문서에 붙일 ACL 그룹 ['all']
    # -option : force = 안 바뀐 문서도 다시 (default=False)
    # -option : prune = 폴더에서 사라진 문서를 색인에서 지움 (default=False)
    # -option : timeout_sec = 넘으면 지금 문서까지만 하고 멈춤 (default=0 → 제한 없음)
    # -option : on_progress = 진행 상황 한 줄씩 받는 함수
    # -out: IndexReport (서버 장애로 멈추면 report.stopped 에 이유)
    #------------------------------------------------------------------
    async def index(self, path:str, groups:list[str], force:bool=False, prune:bool=False, timeout_sec:float=0,
                    on_progress:Callable[[str], None] | None=None)->IndexReport:
        assert path, f'path is empty'
        assert len(groups) > 0, f'groups is empty'
        start_time = time.monotonic()
        root_path = canonical_path(path)
        report = IndexReport(path=root_path)
        files = await asyncio.to_thread(self.scan, path)
        report.total = len(files)

        # 할 일이 없으면 DB 를 건드리지 않음
        nothing_to_do = len(files) == 0 and not prune
        if nothing_to_do:
            report.stopped = f'색인할 수 있는 파일이 없음 (지원 형식: {" ".join(self.extensions)})'
            return report

        if self.scanner is not None:            # [bong][2026-12-30] 쓰려던 검사기가 있는지 먼저 (DA-039 FR-012)
            state = await self.scanner.describe()
            report.notices += state["notices"]
            if state["stop"] != "":
                report.stopped = state["stop"]
                return report

        async def work(rev:str):
            await self._index_files(files=files, groups=groups, force=force, rev=rev, report=report,
                                    timeout_sec=timeout_sec, on_progress=on_progress)
            can_prune = prune and os.path.isdir(path) and report.stopped == ""
            if can_prune:
                await self._prune(root_path=root_path, files=files, report=report)
        await self._run_locked(report=report, work=work)
        report.elapsed_sec = round(time.monotonic() - start_time, 1)       # 파일을 찾은 시간까지
        return report

    #------------------------------------------------------------------
    # [bong][2026-12-19] 잠금을 잡고 실행 => 문서중앙화 색인(MpowerIndexer)도 함께 쓰려고 나눔
    # -in : work = 할 일 (rev 를 받는 async 함수), report = 멈춘 이유와 걸린 시간을 적을 곳
    #------------------------------------------------------------------
    async def _run_locked(self, report:IndexReport, work):
        start_time = time.monotonic()
        rev = uuid.uuid4().hex                  # 이번 실행 id (잠금 주인 · 반영 확인용)
        renew_task = None
        try:
            await self.store.ensure_schema(dim=self.embedder.dim)
            if not await self.store.acquire_lock(owner=rev, lease_sec=LOCK_LEASE_SEC):
                report.stopped = "다른 색인이 진행 중입니다. 끝난 뒤 다시 시도하세요"
                return
            renew_task = asyncio.create_task(self._renew_lock(owner=rev))
            await work(rev)
        except PortError as e:
            report.stopped = f'색인을 멈춤 — {e}'
        finally:
            if renew_task is not None:
                renew_task.cancel()
                await self.store.release_lock(owner=rev)
            report.elapsed_sec = round(time.monotonic() - start_time, 1)

    # 색인이 도는 동안 잠금 기한 늘리기
    async def _renew_lock(self, owner:str):
        while True:
            await asyncio.sleep(LOCK_RENEW_SEC)
            try:
                await self.store.acquire_lock(owner=owner, lease_sec=LOCK_LEASE_SEC)
            except PortError:
                continue                        # 잠깐 끊긴 것일 수 있어 다음에 다시

    #------------------------------------------------------------------
    # 파일 차례로 처리
    #------------------------------------------------------------------
    async def _index_files(self, files:list, groups:list, force:bool, rev:str, report:IndexReport,
                           timeout_sec:float, on_progress):
        start_time = time.monotonic()
        existing_documents = await self.store.list_documents()
        index_hash = await asyncio.to_thread(self._index_hash, groups)
        last_written:dict | None = None         # 마지막에 저장한 문서 => 끝에 검색되는지 확인

        for position, file_path in enumerate(files):
            is_over_time = timeout_sec > 0 and time.monotonic() - start_time > timeout_sec
            if is_over_time:
                report.stopped = f'시간 상한 {timeout_sec:.0f}초를 넘어 {position}/{len(files)}건에서 멈춤 (다시 시키면 이어서 함)'
                break

            file_start = time.monotonic()
            file_name = nfc(os.path.basename(file_path))
            try:
                outcome, written = await self._index_one(file_path=file_path, groups=groups, force=force, rev=rev,
                                                         index_hash=index_hash, existing=existing_documents,
                                                         report=report)
            except (PortError, OSError) as e:
                # 파일 하나의 문제(파싱 실패 · 읽기 실패 · 잘못된 글)면 적고 다음 파일로, 서버 장애면 전체를 멈춤
                is_file_problem = isinstance(e, OSError) or e.service in ["parser", "embed_input"]
                if not is_file_problem:
                    raise
                report.failed.append(IndexFailure(path=nfc(file_path), reason=str(e)))
                await self._mark_failed(file_path=file_path, reason=str(e))
                outcome, written = f'실패: {e}', None

            if written is not None:
                last_written = written
            if on_progress is not None:
                elapsed_time = "{:.1f}".format(time.monotonic() - file_start)
                on_progress(f'{position + 1}/{len(files)}  {file_name}  {outcome} · {elapsed_time}초')

        # 새 문서가 실제로 검색되는지 확인
        if last_written is not None:
            report.searchable = await self.store.wait_searchable(rev=rev, timeout_sec=SEARCHABLE_TIMEOUT_SEC,
                                                                 **last_written)

    #------------------------------------------------------------------
    # 문서 하나 => 바뀌었는지 확인 → 파싱 + 청킹 → 벡터 → 저장
    # -out: (outcome:str = 진행 표시용 글, written:dict|None = 저장했으면 확인에 쓸 값)
    #------------------------------------------------------------------
    async def _index_one(self, file_path:str, groups:list, force:bool, rev:str, index_hash:str, existing:dict,
                         report:IndexReport)->tuple:
        # 1) 안 바뀐 문서면 건너뜀
        path = canonical_path(file_path)
        doc_id = make_doc_id(path)
        content_hash = await asyncio.to_thread(_file_hash, file_path)
        old = existing.get(doc_id)

        #==============================================================
        # [bong][2026-12-30] 파싱하기 전 안전 검사 (DA-039) => 검사를 나중에 켜도 이미 색인된 문서를 잡게 '안 바뀜' 판단보다 앞
        #==============================================================
        notice = ""
        if self.scanner is not None:
            verdict = await self.scanner.scan(path=file_path, content_hash=content_hash)
            if verdict.result == "blocked":
                if old is not None:
                    await self.store.remove_document(doc_id)            # 예전에 넣은 조각이 검색에 나오지 않게
                await self._mark_failed(file_path=file_path, reason=f'안전 검사: {verdict.reason()}')
                report.blocked.append(ScanBlocked(path=nfc(file_path), kind=verdict.kind, reason=verdict.reason()))
                return f'안전 검사: {verdict.reason()} — 건너뜀', None
            if verdict.result == "warned":
                notice = f' (안전 검사 주의: {verdict.reason()})'
        is_unchanged = (old is not None and old.get("status") == "ok" and old.get("content_hash") == content_hash
                        and old.get("index_hash") == index_hash)
        if is_unchanged and not force:
            report.skipped += 1
            return f'바뀌지 않아 건너뜀{notice}', None

        # 2) 텍스트 추출 + 청킹
        parsed = await self.parser.parse(file_path)
        if self.scanner is not None and await asyncio.to_thread(_file_hash, file_path) != content_hash:      # [bong][2026-12-30] DA-039
            raise PortError("parser", "안전 검사 뒤 파일이 바뀌어 색인하지 않음. 다시 색인하세요")
        if len(parsed.chunks) == 0:
            raise PortError("parser", "문서에서 글을 찾지 못함")

        # 3) 벡터 생성
        texts = [chunk.text for chunk in parsed.chunks]                 # 청크 글만 뽑음
        vectors = await self.embedder.embed(texts)

        # 4) 저장
        now = datetime.now(timezone.utc)
        title = nfc(parsed.title)
        rows = self._chunk_rows(parsed=parsed, vectors=vectors, doc_id=doc_id, title=title, rev=rev,
                                extra={"acl_groups": list(groups)})
        document = {"_id": doc_id, "title": title, "path": path, "format": parsed.format, "status": "ok",
                    "error": None, "content_hash": content_hash, "index_hash": index_hash,
                    "acl_groups": list(groups), "chunks": len(rows), "warnings": parsed.warnings[:20],
                    "indexed_at": now}
        await self.store.replace_document(document=document, chunks=rows, markdown=parsed.markdown)

        # 5) 보고에 더하기
        had_chunks = old is not None and old.get("content_hash") is not None     # 예전에 성공한 적이 있는 문서
        self._add_to_report(report=report, title=title, chunk_count=len(rows), is_old=had_chunks)
        return f'청크 {len(rows)}개{notice}', {"doc_id": doc_id, "chunk_count": len(rows), "vector": vectors[0]}

    #------------------------------------------------------------------
    # [bong][2026-12-19] 청크 → 저장할 행 (문서중앙화 색인도 함께 씀)
    # -in : extra = 거르는 데 쓸 칸 {'acl_groups': ['all']} | {'folder_key': '0:N2026…', 'file_id': 'F2026…'}
    #------------------------------------------------------------------
    @staticmethod
    def _chunk_rows(parsed, vectors:list, doc_id:str, title:str, rev:str, extra:dict)->list[dict]:
        rows:list = []
        for chunk, vector in zip(parsed.chunks, vectors):
            rows.append({"_id": f'{doc_id}:{chunk.no}', "doc_id": doc_id, "doc_title": title, "no": chunk.no,
                         "section_id": chunk.section_id, "path": chunk.path, "page_from": chunk.page_from,
                         "page_to": chunk.page_to, "tokens": chunk.tokens, "text": chunk.text,
                         "body_hash": chunk.body_hash, **extra, "rev": rev, "embedding": vector})
        return rows

    @staticmethod
    def _add_to_report(report:IndexReport, title:str, chunk_count:int, is_old:bool):
        if is_old:
            report.updated += 1
        else:
            report.added += 1
        report.chunks += chunk_count
        if len(report.titles) < MAX_TITLES:
            report.titles.append(title)

    #------------------------------------------------------------------
    # 색인 방법의 지문 => 파서 판 · 청킹 · 임베딩 모델 · 그룹이 바뀌면 내용이 같아도 다시 색인
    #------------------------------------------------------------------
    def _index_hash(self, groups:list)->str:
        parts = [self.parser.fingerprint(), self.embedder.model_name, str(self.embedder.dim), ",".join(sorted(groups))]
        return hashlib.sha256("|".join(parts).encode("utf-8")).hexdigest()[:16]

    async def _mark_failed(self, file_path:str, reason:str):
        path = canonical_path(file_path)
        title = nfc(os.path.splitext(os.path.basename(file_path))[0])
        await self.store.mark_failed({"_id": make_doc_id(path), "title": title, "path": path, "status": "failed",
                                      "error": reason[:1000], "failed_at": datetime.now(timezone.utc)})

    # 폴더에서 사라진 문서 지우기 (이 폴더 아래 문서만)
    async def _prune(self, root_path:str, files:list, report:IndexReport):
        live_ids = set(make_doc_id(canonical_path(file_path)) for file_path in files)     # 지금 있는 문서 id
        documents = await self.store.list_documents()
        for doc_id, document in documents.items():
            is_in_folder = is_same_or_under(path=document.get("path", ""), parent=root_path)
            if is_in_folder and doc_id not in live_ids:
                await self.store.remove_document(doc_id)
                report.removed += 1
