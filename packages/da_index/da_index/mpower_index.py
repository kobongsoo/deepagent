#----------------------------------------------------------------------
# 문서중앙화 색인 — 고른 폴더의 파일을 하나씩 받아 글과 벡터만 남긴다 (DA-006 US1)
# - 순서 : 목록 받기 → 바뀐 파일만 고르기 → 파일 받기 → 글 뽑기 → 원본 지우기 → 벡터 → 저장
# - 권한 값과 볼 수 있는 사람은 저장하지 않는다. 남기는 것은 파일 ID · 폴더 ID · 지문뿐이다 (FR-002)
# - 파일 하나가 끝날 때마다 저장하므로, 끊겨도 다시 시키면 남은 파일부터 이어서 한다
# - 맞추기(US4) : 바뀐 파일만 다시 받고, 옮긴 파일은 위치만 고치고, 사라진 것이 확실한 파일만 지운다
#----------------------------------------------------------------------
#--------------------------------------------------------------------------------
# 호출 예시
# indexer = MpowerIndexer(source=reader, parser=parser, embedder=embedder, store=store, extensions=['.pdf'], max_file_mb=50)
# listing = await source.index_list(folder='프로젝트/신제품 기획')
# plan = await indexer.make_plan(listing)                  # 무엇을 받을지만 정함 (아직 아무것도 저장하지 않음)
# report = await indexer.run(plan=plan, on_progress=print)  # 사용자가 허락한 뒤에만
#--------------------------------------------------------------------------------
import asyncio
import os
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone

from da_core import (IndexFailure, IndexReport, MpowerError, MpowerIndexFile, MpowerListing, MpowerSnapshot, PortError, nfc,
                     private_temp_folder, safe_file_name, sweep_old_folders)

from .block import SEARCHABLE_TIMEOUT_SEC, Indexer

__all__ = ["MpowerIndexer", "MpowerIndexPlan"]


# 색인하기 전에 사용자에게 알릴 것
@dataclass
class MpowerIndexPlan:
    folder_path:str                                                 # 고른 폴더 ('/프로젝트/신제품 기획')
    index_hash:str                                                  # 색인 방법의 지문 (파서 · 임베딩 모델)
    todo:list[MpowerIndexFile] = field(default_factory=list)        # 받을 파일 (새 파일 · 바뀐 파일)
    old_ids:set[str] = field(default_factory=set)                   # 그중 예전에 색인한 적이 있는 것
    done_count:int = 0                                              # 벌써 색인했고 바뀌지 않은 파일
    excluded:dict[str, int] = field(default_factory=dict)           # 색인하지 않는 이유 → 개수
    is_cut:bool = False                                             # 폴더가 너무 많아 다 보지 못했는지
    roots:dict[str, str] = field(default_factory=dict)              # 고른 폴더 → 경로 (끝나면 맞춘 때를 적음)
    roots_by_doc:dict[str, list[str]] = field(default_factory=dict) # 문서 → 그 문서가 들어 있는 고른 폴더들
    moves:list[MpowerIndexFile] = field(default_factory=list)       # 글은 그대로이고 위치만 바뀐 파일
    gone:list[str] = field(default_factory=list)                    # 서버에서 사라진 것이 확실한 문서
    is_new_folder:bool = False                                      # 처음 고른 폴더인지

    def total_bytes(self)->int:
        return sum(file.size for file in self.todo)

    def has_work(self)->bool:
        return len(self.todo) + len(self.moves) + len(self.gone) > 0


class MpowerIndexer(Indexer):

    #------------------------------------------------------------------
    # 클래스 초기화
    # -in : source = 파일을 주는 포트(MpowerSource), store = 문서중앙화 전용 저장소 (회사 문서와 다른 DB)
    # -in : extensions = 색인할 확장자, max_file_mb = 이보다 큰 파일은 색인하지 않음
    #------------------------------------------------------------------
    def __init__(self, source, parser, embedder, store, extensions:list[str], max_file_mb:float):
        super().__init__(parser=parser, embedder=embedder, store=store, extensions=extensions)
        self.source = source
        self.max_file_mb = max_file_mb
        # [bong][2026-12-19] 지난번에 강제로 꺼져 남은 원본을 지움 (예전에는 커넥터가 대신 지웠음. DA-007)
        sweep_old_folders()

    #==================================================================
    # 무엇을 받을지 정하기 => 저장된 것을 읽기만 한다
    #==================================================================
    async def make_plan(self, listing:MpowerListing)->MpowerIndexPlan:
        index_hash = await asyncio.to_thread(self._index_hash, [])
        plan = MpowerIndexPlan(folder_path=listing.folder_path, index_hash=index_hash, is_cut=listing.is_cut,
                               roots={listing.folder_key: listing.folder_path})
        plan.is_new_folder = listing.folder_key not in await self.store.list_folders()
        existing_documents = await self.store.list_documents()
        for file in listing.files:
            old_roots = existing_documents.get(file.doc_id, {}).get("roots", [])        # 다른 고른 폴더에서도 색인한 문서
            plan.roots_by_doc[file.doc_id] = sorted(set(old_roots) | {listing.folder_key})
        self._sort_files(plan=plan, files=listing.files, existing=existing_documents, skips_failed=False)
        return plan

    #------------------------------------------------------------------
    # 파일들을 새로 받을 것 · 위치만 고칠 것 · 그대로인 것으로 나누기
    # -in : skips_failed = 앞에서 글을 뽑지 못한 파일이 그대로면 건너뛸지 (맞추기는 True => 연결할 때마다 다시 받지 않게)
    #------------------------------------------------------------------
    def _sort_files(self, plan:MpowerIndexPlan, files:list[MpowerIndexFile], existing:dict[str, dict], skips_failed:bool):
        for file in files:
            reason = self._exclude_reason(file)
            if reason != "":
                plan.excluded[reason] = plan.excluded.get(reason, 0) + 1
                continue
            old = existing.get(file.doc_id)
            if skips_failed and old is not None and old.get("failed_mark") == self._failed_mark(file=file, index_hash=plan.index_hash):
                continue
            if self._is_same_text(old=old, file=file, index_hash=plan.index_hash):
                plan.done_count += 1
                old_place = (old.get("folder_key"), old.get("folder_path"), old.get("roots"))
                if old_place != (file.folder_key, file.folder_path, plan.roots_by_doc[file.doc_id]):
                    plan.moves.append(file)
                continue
            if old is not None and old.get("indexed_at") is not None:
                plan.old_ids.add(file.doc_id)
            plan.todo.append(file)

    # 글을 뽑지 못한 때의 파일과 색인 방법 => 둘 다 그대로면 다시 해도 같은 결과
    @staticmethod
    def _failed_mark(file:MpowerIndexFile, index_hash:str)->str:
        return f'{file.fingerprint}|{index_hash}'

    #==================================================================
    # 맞추기 (US4) — 색인한 폴더들에서 바뀐 것만
    #==================================================================
    #------------------------------------------------------------------
    # 무엇이 바뀌었는지 보기 (아직 고치지 않음)
    # => 지울 것이 있으면 목록을 한 번 더 받아, 두 번 모두 없는 것만 지운다
    # -out: plan:MpowerIndexPlan | None = 색인한 폴더가 없으면 None (목록을 받지 못하면 MpowerError → 아무것도 안 함)
    #------------------------------------------------------------------
    async def plan_sync(self)->MpowerIndexPlan | None:
        folders = await self.store.list_folders()
        if len(folders) == 0:
            return None
        root_keys = sorted(folders)
        existing = await self.store.list_documents()
        snapshot = await self.source.index_snapshot(root_keys)
        plan = MpowerIndexPlan(folder_path="색인한 폴더", index_hash=await asyncio.to_thread(self._index_hash, []), is_cut=snapshot.is_cut,
                               roots=snapshot.roots)
        for file in snapshot.files:
            plan.roots_by_doc[file.doc_id] = sorted(snapshot.roots_of[file.folder_key])
        self._sort_files(plan=plan, files=snapshot.files, existing=existing, skips_failed=True)

        plan.gone = self._find_gone(existing=existing, snapshot=snapshot, root_keys=root_keys)
        if len(plan.gone) > 0:
            again = await self.source.index_snapshot(root_keys)
            still_gone = self._find_gone(existing=existing, snapshot=again, root_keys=root_keys)
            plan.gone = [doc_id for doc_id in plan.gone if doc_id in still_gone]
        return plan

    #------------------------------------------------------------------
    # 사라진 것이 확실한 문서 (spec 2.6, FR-013)
    # => 폴더가 하나라도 안 보이거나 덜 받았으면, 그리로 옮긴 것일 수 있으므로 아무것도 지우지 않는다
    # => 읽기 권한만 잃은 파일은 목록(opened)에 있으므로 여기에 나오지 않는다
    #------------------------------------------------------------------
    @staticmethod
    def _find_gone(existing:dict[str, dict], snapshot:MpowerSnapshot, root_keys:list[str])->list[str]:
        # 1) 색인과 관계있는 폴더를 모두 끝까지 보았는지
        known_folders = set(root_keys)
        for document in existing.values():
            known_folders.add(document["folder_key"])
        has_unseen = any(folder_key not in snapshot.opened for folder_key in known_folders)
        has_half_seen = any(folder_key not in snapshot.opened for folder_key in snapshot.roots_of)
        if snapshot.is_cut or has_unseen or has_half_seen:
            return []

        # 2) 어느 폴더에도 없는 파일 (파일 ID 는 DB 번호마다 따로이므로 함께 견줌)
        present:set = set()
        for folder_key, file_ids in snapshot.opened.items():
            for file_id in file_ids:
                present.add((folder_key.split(":")[0], file_id))
        gone:list = []
        for doc_id, document in existing.items():
            if (document["folder_key"].split(":")[0], document["file_id"]) not in present:
                gone.append(doc_id)
        return gone

    # 색인하지 않을 이유 ('' 이면 색인함)
    def _exclude_reason(self, file:MpowerIndexFile)->str:
        if not self._is_supported(file.name):
            return "지원하지 않는 형식"
        if file.size > self.max_file_mb * 1024 * 1024:
            return f'{self.max_file_mb:g}MB 보다 큼'
        return ""

    # 벌써 색인했고 글이 그대로인지 (내용 · 이름 · 색인 방법) => 이름은 청크 글의 머리 줄에 들어 있어 함께 본다
    @staticmethod
    def _is_same_text(old:dict | None, file:MpowerIndexFile, index_hash:str)->bool:
        if old is None or old.get("status") != "ok":
            return False
        return (old.get("fingerprint"), old.get("name"), old.get("index_hash")) == (file.fingerprint, file.name, index_hash)

    #==================================================================
    # 색인 실행
    # -in : plan = make_plan 결과, on_progress = 진행 상황 한 줄씩 받는 함수
    # -out: IndexReport (중간에 멈추면 report.stopped 에 이유)
    #==================================================================
    async def run(self, plan:MpowerIndexPlan, on_progress=None)->IndexReport:
        report = IndexReport(path=f'문서중앙화 {plan.folder_path}', total=len(plan.todo) + plan.done_count,
                             skipped=plan.done_count, excluded=plan.excluded)

        async def work(rev:str):
            for folder_key, folder_path in plan.roots.items():      # 고른 폴더를 먼저 적음 => 중간에 멈춰도 다음 연결 때 이어서 맞춤
                fields = {"folder_path": folder_path}
                if plan.is_new_folder:
                    fields["added_at"] = datetime.now(timezone.utc)
                await self.store.save_folder(folder_key=folder_key, fields=fields)
            await self._fix_places(plan=plan, report=report)
            await self._index_all(plan=plan, rev=rev, report=report, on_progress=on_progress)
            if report.stopped == "":
                for folder_key in plan.roots:
                    await self.store.save_folder(folder_key=folder_key, fields={"synced_at": datetime.now(timezone.utc)})
        await self._run_locked(report=report, work=work)
        return report

    # 사라진 문서를 지우고, 옮긴 문서는 위치만 고침 (글과 벡터는 그대로)
    async def _fix_places(self, plan:MpowerIndexPlan, report:IndexReport):
        for doc_id in plan.gone:
            await self.store.remove_document(doc_id)
            report.removed += 1
        for file in plan.moves:
            await self.store.update_location(doc_id=file.doc_id, fields={"folder_key": file.folder_key, "folder_path": file.folder_path,
                                                                         "roots": plan.roots_by_doc[file.doc_id]})
            report.moved += 1

    #==================================================================
    # 잊기 (US5) => 고른 폴더 하나에서 색인한 것을 모두 지움. 다른 고른 폴더에도 들어 있는 문서는 남김
    # -in : folder_key = '0:N2026…'
    # -out: IndexReport (removed = 지운 문서 수)
    #==================================================================
    async def forget(self, folder_key:str, folder_path:str)->IndexReport:
        report = IndexReport(path=f'문서중앙화 {folder_path}')

        async def work(rev:str):
            for doc_id, document in (await self.store.list_documents()).items():
                if folder_key not in document.get("roots", []):
                    continue
                other_roots = [root for root in document["roots"] if root != folder_key]
                if len(other_roots) == 0:
                    await self.store.remove_document(doc_id)
                    report.removed += 1
                else:
                    await self.store.update_location(doc_id=doc_id, fields={"roots": other_roots})
            await self.store.remove_folder(folder_key)      # 폴더 기록은 맨 나중에 => 중간에 멈추면 다시 시킬 수 있게
        await self._run_locked(report=report, work=work)
        return report

    async def _index_all(self, plan:MpowerIndexPlan, rev:str, report:IndexReport, on_progress):
        last_written:dict | None = None                 # 마지막에 저장한 문서 => 끝에 검색되는지 확인
        for position, file in enumerate(plan.todo):
            file_start = time.monotonic()
            try:
                last_written = await self._index_file(file=file, plan=plan, rev=rev, report=report)
                outcome = f'청크 {last_written["chunk_count"]}개'
            except (MpowerError, PortError, OSError) as e:
                if not self._is_file_problem(e):
                    report.stopped = f'{position}/{len(plan.todo)}건까지 하고 멈춤 — {self._reason_text(e)} (다시 시키면 이어서 함)'
                    break
                reason = self._reason_text(e)
                report.failed.append(IndexFailure(path=f'{file.folder_path}/{file.name}', reason=reason))
                failed_mark = ""                        # 받지 못한 것은 다음에 다시 해 봄
                if not isinstance(e, MpowerError):
                    failed_mark = self._failed_mark(file=file, index_hash=plan.index_hash)
                await self.store.mark_failed({**self._document_fields(file), "roots": plan.roots_by_doc[file.doc_id], "status": "failed",
                                              "error": reason[:1000], "failed_mark": failed_mark, "failed_at": datetime.now(timezone.utc)})
                outcome = f'실패: {reason}'
            if on_progress is not None:
                elapsed_time = "{:.1f}".format(time.monotonic() - file_start)
                on_progress(f'{position + 1}/{len(plan.todo)}  {file.name}  {outcome} · {elapsed_time}초')

        if last_written is not None:
            report.searchable = await self.store.wait_searchable(rev=rev, timeout_sec=SEARCHABLE_TIMEOUT_SEC, **last_written)

    # 이 파일만의 문제인지 (아니면 서버 · 연결 문제라 전체를 멈춤)
    @staticmethod
    def _is_file_problem(error:Exception)->bool:
        if isinstance(error, MpowerError):
            return error.code == "refused"
        if isinstance(error, PortError):
            return error.service in ["parser", "embed_input"]
        return False                                    # 디스크가 찬 것 같은 문제 => 다음 파일도 안 됨

    @staticmethod
    def _reason_text(error:Exception)->str:
        return error.message if isinstance(error, PortError) else str(error)

    #------------------------------------------------------------------
    # 파일 하나 => 받기 → 글 뽑기 → 원본 지우기 → 벡터 → 저장
    # -out: written:dict = 검색되는지 확인할 때 쓸 값
    #------------------------------------------------------------------
    async def _index_file(self, file:MpowerIndexFile, plan:MpowerIndexPlan, rev:str, report:IndexReport)->dict:
        # 1) 받아서 글을 뽑음 (with 를 나가면 원본은 지워진다)
        content = await self.source.index_file(folder_key=file.folder_key, file_id=file.file_id)
        with private_temp_folder() as work_dir:
            # [bong][2026-12-24] 이름을 먼저 합침(NFC) => 자모로 풀린 이름은 60자 자르기에서 일찍 잘려 청크 머리 줄의 제목이 깨진다
            path = os.path.join(work_dir, safe_file_name(nfc(file.name)))
            with open(path, "wb") as f:
                f.write(content)
            parsed = await self.parser.parse(path)
        if len(parsed.chunks) == 0:
            raise PortError("parser", "문서에서 글을 찾지 못함")

        # 2) 벡터 · 저장
        vectors = await self.embedder.embed([chunk.text for chunk in parsed.chunks])        # 청크 글만 뽑음
        title = nfc(os.path.splitext(file.name)[0])
        rows = self._chunk_rows(parsed=parsed, vectors=vectors, doc_id=file.doc_id, title=title, rev=rev,
                                extra={"folder_key": file.folder_key, "file_id": file.file_id})
        document = {**self._document_fields(file), "format": parsed.format, "status": "ok", "error": None,
                    "roots": plan.roots_by_doc[file.doc_id],
                    "fingerprint": file.fingerprint, "index_hash": plan.index_hash, "chunks": len(rows),
                    "warnings": parsed.warnings[:20], "indexed_at": datetime.now(timezone.utc)}
        await self.store.replace_document(document=document, chunks=rows, markdown=parsed.markdown)

        # 3) 보고에 더하기
        self._add_to_report(report=report, title=title, chunk_count=len(rows), is_old=file.doc_id in plan.old_ids)
        return {"doc_id": file.doc_id, "chunk_count": len(rows), "vector": vectors[0]}

    # 파일을 가리키는 칸들 => 권한 값은 없다 (FR-002)
    @staticmethod
    def _document_fields(file:MpowerIndexFile)->dict:
        return {"_id": file.doc_id, "title": nfc(os.path.splitext(file.name)[0]), "name": file.name, "folder_path": file.folder_path,
                "folder_key": file.folder_key, "file_id": file.file_id, "size": file.size}
