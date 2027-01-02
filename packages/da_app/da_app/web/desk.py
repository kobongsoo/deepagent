#----------------------------------------------------------------------
# 웹 화면 [찾기] · [색인] 탭이 하는 일 (DA-024) — HTTP 는 모름 (media_routes.py 가 이 파일을 부름)
# - 찾기 : AI 답변을 거치지 않고 UNI-INDEX 에 바로 묻는다. 종류(칸)마다 따로 물어 섞지 않는다
# - 색인 : 한 번에 하나. 진행 상황은 self.job 에 두고 화면이 물어 간다
# - 볼 수 있는 범위(groups)는 설정에서만 온다. 화면이 보낸 값은 쓰지 않는다
#----------------------------------------------------------------------

#--------------------------------------------------------------------------------
# 호출 예시
# desk = MediaDesk(store=app.store, config=config, groups=['all'], recorder=recorder)
# found = await desk.search(query='누수', top_k=5)
# => {'columns': {'document': {'text': [...], 'looks': []}, 'picture': …, 'model': …, 'av': …}, 'notes': []}
#--------------------------------------------------------------------------------
import asyncio
import base64
import os
import re
import threading
import time
from urllib.parse import urlsplit
from uuid import uuid4

from da_adapters import scan_then_index      # [bong][2026-12-30] DA-039
from da_core import AgentResult, PortError, ToolCallRecord, canonical_path, degraded_text, is_network_path, is_same_or_under, nfc
from da_tool_document.read_block import file_hash              # [bong][2026-12-28] DA-032

from ..config import av_settings, media_settings, store_backend
from ..parse_issues import ISSUE_KINDS, ParseIssueBook        # [bong][2026-12-28] DA-032
from ..parse_view import cut_view, index_hash_now, make_view
from ..policy import is_tool_blocked, locked_mark
from .fetch_url import FetchError, UrlFetcher
from .folder_picker import PickedFolders, PickError, is_too_wide, pick_folder      # [bong][2026-12-29] FR-023
from .media_settings import search_settings
from .uploads import PLAY_TYPES, PlayTickets, UploadError, Uploads, is_seek_rough

__all__ = ["COLUMNS", "DeskError", "MediaDesk"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
# 칸 이름 → 그 칸에 넣을 종류. 종류끼리 점수를 견주면 순위가 나빠지므로 칸마다 따로 찾는다 (FR-002)
COLUMNS = {"document": ["document"], "picture": ["cad", "image"], "model": ["cad3d"], "av": ["audio", "video"]}
MODEL_EXTENSIONS = [".step", ".stp", ".iges", ".igs", ".stl"]
MAX_TOP_K = 50
MAX_QUERY_CHARS = 1000
STATUS_CACHE_SEC = 10                   # 서버 상태를 다시 묻는 간격
STATUS_TIMEOUT_SEC = 5
PROGRESS_PATTERN = re.compile(r"^(\d+)/(\d+)  (.*)$", re.DOTALL)
READ_BYTES = 1024 * 1024
PARSE_TIMEOUT_SEC = 180                 # [bong][2026-12-28] 파싱 보기가 기다리는 시간 (스캔 PDF 는 글자 인식이 오래 걸림, DA-032)
MAX_PARSE_CHUNKS = 200                  # 파싱 보기가 한 번에 보낼 청크 수의 상한
MAX_FILE_ROWS = 300                     # [bong][2026-12-29] 폴더를 열었을 때 보일 파일 수의 상한
# [bong][2026-12-29] 채팅의 미리보기 그림 (FR-025)
PICTURE_KINDS = ["cad", "cad3d", "image", "video"]      # 미리보기가 있는 것 ([bong][2026-12-29] 동영상은 찾은 시간의 장면 하나, FR-027)
MIN_NAME_CHARS = 4                              # 답에서 찾을 파일 이름의 길이 => '도면' 같은 보통 말과 헷갈리지 않게
MAX_PICTURE_DOCS = 3                            # 답 하나에 그림을 붙일 문서 수
MAX_SCENES = 1000                               # 동영상 하나에서 살펴볼 장면 수 (FR-026)
MAX_PICTURES = 6                                # 문서 하나에서 보일 그림 수 (3D 는 3장, 여러 장짜리 그림도 있음)
NOT_FOUND = "찾을 수 없습니다"             # 없는 것과 볼 수 없는 것을 같은 말로 (FR-007)


# 사용자에게 그대로 보일 까닭 (status = HTTP 상태)
class DeskError(Exception):
    def __init__(self, message:str, status:int=400):
        super().__init__(message)
        self.status = status


class MediaDesk:

    #------------------------------------------------------------------
    # 클래스 초기화
    # -in : store = UniStore (저장 방식이 다르면 쓰지 않음), config = 설정, groups = 볼 수 있는 값들, recorder = JsonlRecorder
    # -option : parser = StructDocParser (파싱 보기에 씀) [bong][2026-12-28] DA-032
    #------------------------------------------------------------------
    # -option : scanner = [bong][2026-12-30] FileScanner (default=None → 검사 안 함, DA-039)
    def __init__(self, store, config:dict, groups:list[str], recorder, parser=None, scanner=None):
        self.scanner = scanner
        self.store = store
        self.config = config
        self.groups = groups
        self.recorder = recorder
        self.settings = search_settings(config)
        self.index_groups = config["index"].get("groups", ["all"])
        self.off_reason = self._why_off()
        self.media = media_settings(config) if self.off_reason == "" else None
        self.av = av_settings(config) if self.off_reason == "" else None
        self.uploads = Uploads(folder=self.settings["upload_dir"] or "uploads", max_bytes=self.settings["upload_max"],
                               total_bytes=self.settings["upload_total"])
        self.tickets = PlayTickets()
        self.fetcher = UrlFetcher(hosts=self.settings["url_hosts"], private_nets=self.settings["url_private_nets"],
                                  timeout_sec=self.settings["url_timeout_sec"])
        self.job:dict = {"state": "none"}                           # 색인 작업 (마지막 하나)
        self.fetch:dict = {"state": "none"}                         # 주소로 받기 (마지막 하나)
        self._job_task:asyncio.Task | None = None
        self._fetch_task:asyncio.Task | None = None
        self._stop = threading.Event()
        self._file_search = asyncio.Lock()                          # 파일로 찾기는 한 번에 하나 (처리기 · 모델이 무거움)
        self.parser = parser                                        # [bong][2026-12-28] DA-032
        self.worklog = None                                         # [bong][2027-01-02] WorkLog (DA-052). None 이면 적지 않음
        self.issue_book = ParseIssueBook(config)
        self._parse_lock = asyncio.Lock()                           # 파싱 보기도 한 번에 하나
        self._parsed:tuple | None = None                            # 마지막으로 읽은 문서 (열쇠, ParsedDoc, 파일 지문) => [더 보기]마다 다시 읽지 않게
        self._servers:list = []
        self._servers_at = 0.0
        self.picked = PickedFolders(path=os.path.join(config["trace"]["dir"], "picked_folders.json"))      # [bong][2026-12-29] 사람이 창에서 고른 폴더 (FR-023)
        self._pick_lock = asyncio.Lock()                            # 폴더 선택 창은 한 번에 하나

    # 쓸 수 없는 까닭 (쓸 수 있으면 '')
    def _why_off(self)->str:
        if not self.settings["enabled"]:
            return "꺼져 있습니다. 설정 [web.search].enabled 를 true 로 바꾸면 켜집니다" + locked_mark(self.config, "web.search.enabled")
        if store_backend(self.config) != "uni":
            return 'UNI-INDEX 를 켜야 쓸 수 있습니다. 설정 [store].backend 를 "uni" 로 바꾸고 다시 색인해 주세요'
        return ""

    def check_on(self):
        if self.off_reason != "":
            raise DeskError(self.off_reason, status=409)

    # 색인 탭을 쓸 수 있는지 (관리자가 색인 도구를 막았으면 화면에서도 막음, FR-019) -out: 까닭 ('' = 됨)
    def index_block_reason(self)->str:
        if is_tool_blocked(self.config, "index"):
            return "관리자 정책으로 색인이 막혀 있습니다"
        return ""

    def _check_index_allowed(self):
        self.check_on()
        reason = self.index_block_reason()
        if reason != "":
            raise DeskError(reason, status=403)

    #==============================================================
    # [bong][2026-12-29] 폴더 고르기 (FR-023) => 화면은 경로를 보내지 못하고, 사람이 운영체제의 창에서 고른 것만 받음
    #==============================================================
    def can_pick(self)->bool:
        is_locked = locked_mark(self.config, "web.search.index_roots") != ""       # 관리자가 폴더를 고정했으면 늘릴 수 없음
        return self.settings["folder_picker"] and not is_locked and self.index_block_reason() == ""

    # 색인할 수 있는 폴더들 = 설정에 적은 것 + 고른 것
    def index_roots(self)->list[str]:
        return self.settings["index_roots"] + (self.picked.folders if self.can_pick() else [])

    def _check_can_pick(self):
        self._check_index_allowed()
        if not self.can_pick():
            raise DeskError("폴더 고르기가 꺼져 있습니다. 설정 [web.search].folder_picker 를 true 로 바꾸면 켜집니다"
                            + locked_mark(self.config, "web.search.index_roots"), status=403)

    # -out: {'path': 고른 폴더} ('' = 취소)
    async def pick(self)->dict:
        self._check_can_pick()
        if self._pick_lock.locked():
            raise DeskError("폴더 선택 창이 이미 열려 있습니다. 다른 창 뒤에 있는지 봐 주세요", status=409)
        start_time = time.monotonic()
        async with self._pick_lock:
            try:
                chosen = await pick_folder()
            except PickError as e:
                raise DeskError(str(e), status=502) from e
        if chosen == "":
            return {"path": ""}
        if is_network_path(chosen):
            raise DeskError("네트워크 주소는 고를 수 없습니다. 설정 [web.search].index_roots 에 적어 주세요", status=400)
        real_path = canonical_path(chosen)
        if is_too_wide(real_path):
            raise DeskError("너무 넓은 곳입니다. 디스크나 사용자 폴더 전체 대신 그 안의 폴더를 골라 주세요", status=400)
        if not os.path.isdir(real_path):
            raise DeskError("폴더가 없습니다", status=404)
        if not any(is_same_or_under(real_path, root) for root in self.index_roots()):       # 이미 되는 곳이면 더하지 않고 열기만
            try:
                self.picked.add(real_path)
            except OSError as e:
                raise DeskError(f'고른 폴더를 적어 두지 못했습니다: {e.strerror}', status=502) from e
        self.record(name="web_pick_folder", args={"path": real_path}, ok=True, start_time=start_time)
        return {"path": real_path}

    # 고른 폴더를 목록에서 빼기 => 색인한 문서와 원본은 그대로
    async def unpick(self, path:str)->dict:
        self._check_can_pick()
        if path not in self.picked.folders:
            raise DeskError(NOT_FOUND, status=404)
        self.picked.remove(path)
        return {"path": path}

    # 받을 수 있는 형식 (켜 둔 것만)
    def picture_extensions(self)->list[str]:
        return [] if self.media is None else [extension.lower() for extension in self.media.get("extensions", [])]

    def av_extensions(self)->list[str]:
        return [] if self.av is None else [extension.lower() for extension in self.av.get("extensions", [])]

    #------------------------------------------------------------------
    # 화면이 처음 물어보는 것 => 켜짐 · 쓸 수 있는 형식 · 폴더 · 서버 상태
    #------------------------------------------------------------------
    async def status(self)->dict:
        if self.off_reason != "":
            return {"enabled": False, "reason": self.off_reason}
        picked = self.picked.folders
        roots = [{"path": root, "exists": os.path.isdir(root), "picked": root in picked and root not in self.settings["index_roots"]}
                 for root in self.index_roots()]
        index_reason = self.index_block_reason()
        return {"enabled": True, "reason": "", "picture_extensions": self.picture_extensions(), "av_extensions": self.av_extensions(),
                "model_extensions": MODEL_EXTENSIONS, "roots": roots, "can_pick": self.can_pick(), "index_reason": index_reason,
                "can_url": len(self.settings["url_hosts"]) > 0, "url_hosts": self.settings["url_hosts"],
                "upload_max": self.settings["upload_max"], "servers": await self.server_states()}

    #------------------------------------------------------------------
    # 서버 상태 (FR-021) => 접속되는지만 봄. 꺼져 있어도 대신 켜지 않음
    # -out: [{'name', 'ok', 'effect' = 꺼졌을 때 안 되는 것}]
    #------------------------------------------------------------------
    async def server_states(self)->list[dict]:
        if time.monotonic() - self._servers_at < STATUS_CACHE_SEC and self._servers:
            return self._servers
        targets = [("글 임베딩", self.config["embed"]["url"], "뜻으로 찾기와 색인이 안 됨 (낱말 찾기는 됨)"),
                   ("순서 매기기", self.config["rerank"]["url"], "찾은 순서가 덜 정확함")]
        if self.media is not None:
            targets.append(("매체 임베딩", self.media["url"], "생김새로 찾기와 그림 · 동영상 색인이 안 됨"))
        if self.av is not None:
            targets.append(("받아쓰기", self.av["stt_url"], "녹음 · 동영상 색인이 안 됨"))
        states = await asyncio.gather(*[_can_connect(url) for _, url, _ in targets])
        self._servers = [{"name": name, "ok": is_ok, "effect": effect} for (name, _, effect), is_ok in zip(targets, states)]
        self._servers_at = time.monotonic()
        return self._servers

    #######################################################################################################
    # 찾기
    #######################################################################################################
    #------------------------------------------------------------------
    # 글로 찾기
    # -in : query = '누수 이야기', top_k = 칸마다 몇 개
    # -option : doc_id = 이 문서 안에서만 ('' = 색인한 전체)
    # -out: {'columns': {칸: {'text': 적힌 글 · 말로 찾은 것, 'looks': 생김새로 찾은 것}}, 'notes': [알릴 글], 'elapsed_ms'}
    #------------------------------------------------------------------
    async def search(self, query:str, top_k:int=5, doc_id:str="")->dict:
        self.check_on()
        query = query.strip()
        if query == "":
            raise DeskError("찾을 말을 적어 주세요")
        if len(query) > MAX_QUERY_CHARS:
            raise DeskError(f'찾을 말은 {MAX_QUERY_CHARS:,}자까지입니다')
        top_k = min(max(top_k, 1), MAX_TOP_K)
        start_time = time.monotonic()

        # 1) 어느 칸을 찾을지
        columns = dict(COLUMNS)
        if self.media is None:
            columns = {"document": COLUMNS["document"]}
        elif self.av is None:
            columns.pop("av")
        if doc_id != "":                                            # 한 파일 안에서만 => 그 파일의 칸만
            document = await self.visible_document(doc_id)
            columns = {name: kinds for name, kinds in columns.items() if document["kind"] in kinds}

        # 2) 칸마다 따로 찾기 (함께)
        async def find(name:str, kinds:list[str])->dict:
            params = {"query": query, "top_k": top_k, "groups": self.groups, "kinds": kinds}
            if name != "document":
                params["media_top_k"] = top_k
            if doc_id != "":
                params.update({"doc_ids": [doc_id], "media_per_doc": top_k})
            return await self.store.call("search", params)
        try:
            answers = await asyncio.gather(*[find(name, kinds) for name, kinds in columns.items()])
        except PortError as e:
            self.record(name="web_search", args={"query": query}, ok=False, start_time=start_time)
            raise DeskError(f'찾지 못했습니다: {e}', status=502) from e

        # 3) 화면에 보낼 모양으로
        result = {"columns": {}, "notes": [], "elapsed_ms": 0}
        for name, answer in zip(columns, answers):
            looks = answer["model_hits"] if name == "model" else answer["media_hits"]
            # [bong][2026-12-27] 순서 매기기(리랭커)가 빠지면 점수가 '순위를 합친 값'이라 % 로 보이지 않음
            is_ranked = "rerank" not in answer["degraded"]
            result["columns"][name] = {"text": [_text_row(hit, is_ranked=is_ranked) for hit in answer["hits"]], "looks": [_media_row(hit) for hit in looks]}
            _add_notes(result["notes"], answer["degraded"])
            if answer["status"] == "empty_index":
                _add_note(result["notes"], "색인한 것이 없습니다. [색인] 탭에서 먼저 색인해 주세요")
        self.record(name="web_search", args={"query": query}, ok=True, start_time=start_time)
        result["elapsed_ms"] = round((time.monotonic() - start_time) * 1000)
        return result

    #------------------------------------------------------------------
    # 파일로 비슷한 것 찾기
    # -in : file_id = 올린 파일 (찾은 뒤 지움) 또는 doc_id = 이미 색인한 파일
    # -out: 이미지 · 도면 · 3D 면 {'mode': 'picture', 'columns': …}, 동영상 · 녹음이면 {'mode': 'av', 'scene_hits', 'speech_hits', …}
    #------------------------------------------------------------------
    async def search_by_file(self, file_id:str="", doc_id:str="", top_k:int=5)->dict:
        self.check_on()
        if self.media is None:
            raise DeskError("그림 · 동영상 찾기가 꺼져 있습니다 (설정 [store.uni.media])", status=409)
        top_k = min(max(top_k, 1), MAX_TOP_K)
        start_time = time.monotonic()
        try:
            if doc_id != "":
                document = await self.visible_document(doc_id)
                path = document["path"]
                name, own_title = os.path.basename(path), document["title"]
                if not os.path.isfile(path):
                    raise DeskError("원본 파일이 없습니다 (옮겼거나 지움)", status=404)
            else:
                saved = self.uploads.get(file_id)
                path, name, own_title = saved.path, saved.name, ""
            extension = os.path.splitext(path)[1].lower()
            async with self._file_search:
                if extension in self.av_extensions() and extension not in self.picture_extensions():
                    result = await self._similar_av(path=path, top_k=top_k, own_title=own_title)
                else:
                    result = await self._similar_picture(path=path, top_k=top_k, own_id=doc_id)
        except PortError as e:
            self.record(name="web_search_file", args={}, ok=False, start_time=start_time)
            raise DeskError(f'찾지 못했습니다: {e}', status=502) from e
        finally:
            if file_id != "":
                self.uploads.drop(file_id)                          # 질문으로만 쓴 파일은 남기지 않음 (FR-010)
        self.record(name="web_search_file", args={"name": name}, ok=True, start_time=start_time)
        result["name"] = name
        result["elapsed_ms"] = round((time.monotonic() - start_time) * 1000)
        return result

    # 이미지 · 도면 · 3D => 동영상 장면은 따로 물어 도면과 섞지 않음
    # -option : own_id = 이미 색인한 파일로 물을 때 그 문서 번호 (자기 자신은 결과에서 뺌)
    async def _similar_picture(self, path:str, top_k:int, own_id:str="")->dict:
        base = {"path": path, "groups": self.groups, "top_k": top_k if own_id == "" else top_k + 1}

        def rows(hits:list[dict])->list[dict]:
            return [_media_row(hit) for hit in hits if hit["doc_id"] != own_id][:top_k]
        calls = [self.store.call("search_by_file", {**base, "kinds": COLUMNS["picture"] + COLUMNS["model"]})]
        if self.av is not None:
            calls.append(self.store.call("search_by_file", {**base, "kinds": ["video"]}))
        answers = await asyncio.gather(*calls)
        columns = {"picture": {"text": [], "looks": rows(answers[0]["hits"])},
                   "model": {"text": [], "looks": rows(answers[0]["model_hits"])}}
        if self.av is not None:
            columns["av"] = {"text": [], "looks": rows(answers[1]["hits"])}
        notes:list = []
        for answer in answers:
            _add_notes(notes, answer["degraded"])
        return {"mode": "picture", "columns": columns, "notes": notes}

    # 동영상 · 녹음 => 장면이 비슷한 것과 말한 내용이 비슷한 것을 따로
    # -option : own_title = 이미 색인한 파일로 물을 때 그 제목 ('똑같은 파일이 있음' 에서 자기 자신은 뺌)
    async def _similar_av(self, path:str, top_k:int, own_title:str="")->dict:
        answer = await self.store.call("search_by_file", {"path": path, "groups": self.groups, "top_k": top_k})
        notes:list = []
        _add_notes(notes, answer["degraded"])
        question = answer["question"]
        same_titles = list(question["same_file"])
        if own_title in same_titles:
            same_titles.remove(own_title)
        for title in same_titles:                                   # 똑같은 파일은 결과에서 빠져 있음 => 이미 색인돼 있다는 것만 알림
            _add_note(notes, f'똑같은 파일이 "{title}"(으)로 이미 색인돼 있어 결과에서 뺐습니다')
        if question["speech"] == 0 and "transcribe" not in answer["degraded"]:
            _add_note(notes, "말한 내용이 없어 말로는 견줄 수 없습니다")
        if question["scenes"] == 0 and question["kind"] == "video":
            _add_note(notes, "화면이 없어 장면으로는 견줄 수 없습니다")
        return {"mode": "av", "scene_hits": [_similar_row(hit) for hit in answer["scene_hits"]],
                "speech_hits": [_similar_row(hit) for hit in answer["speech_hits"]], "question": question, "notes": notes}

    #------------------------------------------------------------------
    # [bong][2026-12-29] 채팅에서 근거로 쓴 도면 · 사진의 미리보기 (FR-025)
    # => UNI-INDEX 에 문서 번호로 그림 목록을 받는 기능이 없어, 그 문서 안에서만 찾아 그림 번호를 얻음
    # -in : doc_ids = 답에 적힌 차례의 문서 번호들
    # -out: [{'doc_id', 'title', 'kind', 'pictures': [그림 번호]}] = 볼 수 없는 문서 · 글 문서 · 그림이 없는 문서는 빠짐
    #------------------------------------------------------------------
    def can_show_pictures(self)->bool:
        return self.off_reason == "" and self.media is not None

    # [bong][2026-12-29] -option : times = 문서마다 보일 시간 [None, 16000] (동영상만 씀, 없으면 첫 장면)
    async def pictures(self, doc_ids:list[str], times:list[int | None]=())->list[dict]:
        self.check_on()
        if not self.can_show_pictures():
            return []
        documents = await self._documents()                          # 볼 수 있는 문서만 (FR-007)
        chosen:list = []
        for doc_id in dict.fromkeys(doc_ids):                       # 같은 번호는 한 번만
            if doc_id in documents and documents[doc_id]["kind"] in PICTURE_KINDS:
                chosen.append(doc_id)
        chosen = chosen[:MAX_PICTURE_DOCS]

        async def find(doc_id:str)->dict:
            document = documents[doc_id]
            if document["kind"] == "video":
                position = doc_ids.index(doc_id)
                at_ms = times[position] if position < len(times) else None
                scene = await self.scene(doc_id=doc_id, at_ms=at_ms or 0)
                pictures = [] if scene["media_id"] is None else [scene["media_id"]]
                return {"doc_id": doc_id, "title": document["title"], "kind": "video", "pictures": pictures,
                        "start_ms": scene["start_ms"], "end_ms": scene["end_ms"], "is_found": at_ms is not None}
            answer = await self.store.call("search", {"query": document["title"], "top_k": 1, "groups": self.groups, "kinds": [document["kind"]],
                                                      "doc_ids": [doc_id], "media_top_k": MAX_PICTURES, "media_per_doc": MAX_PICTURES})
            hits = [hit for hit in answer["media_hits"] + answer["model_hits"] if hit["doc_id"] == doc_id and hit["has_preview"]]
            return {"doc_id": doc_id, "title": document["title"], "kind": document["kind"], "pictures": sorted(hit["media_id"] for hit in hits)}      # 저장한 차례로
        try:
            rows = await asyncio.gather(*[find(doc_id) for doc_id in chosen])
        except PortError as e:
            raise DeskError(f'미리보기를 찾지 못했습니다: {e}', status=502) from e
        return [row for row in rows if len(row["pictures"]) > 0]

    #------------------------------------------------------------------
    # [bong][2026-12-29] 답에 이름이 적힌, 색인한 도면 · 사진 · 동영상 (FR-027) => 모델이 번호를 빼고 이름만 적어도 그림을 붙이려고
    # -in : text = 답 글
    # -out: [{'doc_id', 'title'}] (답에 적힌 차례, 볼 수 있는 문서만)
    #------------------------------------------------------------------
    async def named_in(self, text:str)->list[dict]:
        if not self.can_show_pictures():
            return []
        found:list = []
        for row in (await self._documents()).values():
            if row["kind"] not in PICTURE_KINDS or len(row["title"]) < MIN_NAME_CHARS:
                continue
            # 다른 이름의 일부면 아님 ('도면_1' 이 '도면_10' 에 걸리지 않게). 뒤에 붙은 조사는 괜찮음
            match = re.search(r"(?<!\w)" + re.escape(row["title"]) + r"(?![0-9A-Za-z_])", text)
            if match is not None:
                found.append((match.start(), row["doc_id"], row["title"]))
        return [{"doc_id": doc_id, "title": title} for _, doc_id, title in sorted(found)]

    #------------------------------------------------------------------
    # [bong][2026-12-29] 동영상의 그 시간 장면 (FR-026) => 말로 찾은 결과에는 그림 번호가 없어, 그 동영상 안에서만 찾아 시간이 맞는 것을 고름
    # -in : doc_id = 'd_…', at_ms = 38000
    # -out: {'media_id', 'start_ms', 'end_ms'}. 맞는 장면이 없으면 media_id 가 None (다른 시간의 그림을 대신 내지 않음)
    #------------------------------------------------------------------
    async def scene(self, doc_id:str, at_ms:int)->dict:
        self.check_on()
        document = await self.visible_document(doc_id)
        empty = {"media_id": None, "start_ms": None, "end_ms": None}
        if self.av is None or document["kind"] != "video":
            return empty
        try:
            answer = await self.store.call("search", {"query": document["title"], "top_k": 1, "groups": self.groups, "kinds": ["video"],
                                                      "doc_ids": [doc_id], "media_top_k": MAX_SCENES, "media_per_doc": MAX_SCENES})
        except PortError as e:
            raise DeskError(f'장면을 찾지 못했습니다: {e}', status=502) from e
        for hit in answer["media_hits"]:
            has_place = hit["has_preview"] and hit["start_ms"] is not None and hit["end_ms"] is not None
            if has_place and hit["doc_id"] == doc_id and hit["start_ms"] <= at_ms < hit["end_ms"]:
                return {"media_id": hit["media_id"], "start_ms": hit["start_ms"], "end_ms": hit["end_ms"]}
        return empty

    # 미리보기 그림 -out: bytes (JPEG)
    async def preview(self, media_id:int)->bytes:
        self.check_on()
        try:
            answer = await self.store.call("get_preview", {"media_id": media_id, "groups": self.groups})
        except PortError as e:
            raise DeskError(NOT_FOUND, status=404) from e
        if answer["state"] != "ok":
            raise DeskError(NOT_FOUND, status=404)
        return base64.b64decode(answer["data"])

    #######################################################################################################
    # 색인한 문서 · 재생
    #######################################################################################################
    # 볼 수 있는 문서 줄 하나 (없거나 볼 수 없으면 같은 말로 DeskError)
    async def visible_document(self, doc_id:str)->dict:
        documents = await self._documents()
        document = documents.get(doc_id)
        if document is None:
            raise DeskError(NOT_FOUND, status=404)
        return document

    async def _documents(self)->dict[str, dict]:
        try:
            documents = await self.store.list_documents()
        except PortError as e:
            raise DeskError(f'색인을 열 수 없습니다: {e}', status=502) from e
        return {doc_id: row for doc_id, row in documents.items() if any(group in self.groups for group in row["groups"])}

    # 색인 탭의 목록 (새로 색인한 것부터)
    async def documents(self)->list[dict]:
        self.check_on()
        rows:list = []
        for row in (await self._documents()).values():
            rows.append({"doc_id": row["doc_id"], "title": row["title"], "kind": row["kind"], "format": row["format"], "status": row["status"],
                         "error": row["error"] or "", "chunks": row["chunks"], "warnings": row["warnings"] or [], "indexed_at": row["indexed_at"] or 0,
                         "is_upload": self.uploads.is_kept(row["path"]), "can_play": _can_play(row["path"]),
                         "path": "" if self.uploads.is_kept(row["path"]) else row["path"]})
        return sorted(rows, key=lambda row: row["indexed_at"], reverse=True)

    #------------------------------------------------------------------
    # 색인에서 빼기 => 원본은 지우지 않음. 화면에서 올려 보관한 파일만 함께 지움 (FR-010)
    #------------------------------------------------------------------
    async def remove(self, doc_id:str)->dict:
        self._check_index_allowed()
        document = await self.visible_document(doc_id)
        if self.is_indexing():
            raise DeskError("색인이 끝난 뒤에 빼 주세요", status=409)
        start_time = time.monotonic()
        try:
            await self.store.call("remove_document", {"doc_id": doc_id})
        except PortError as e:
            raise DeskError(f'빼지 못했습니다: {e}', status=502) from e
        is_upload = self.uploads.is_kept(document["path"])
        if is_upload:
            self.uploads.remove_kept(document["path"])
        self.record(name="web_index_remove", args={"doc_id": doc_id}, ok=True, start_time=start_time)
        return {"title": document["title"], "file_removed": is_upload}

    # 재생 표 -out: {'url': '/play/…', 'media_type': 'video/mp4', 'is_rough': 브라우저가 자리를 어림해 몇 분까지 어긋날 수 있는 파일인지}
    async def play(self, doc_id:str)->dict:
        self.check_on()
        document = await self.visible_document(doc_id)
        if document["kind"] not in COLUMNS["av"]:
            raise DeskError("재생할 수 있는 파일이 아닙니다", status=415)
        ticket = self.tickets.issue(document["path"])
        is_rough = await asyncio.to_thread(is_seek_rough, document["path"])
        return {"url": f'/play/{ticket}', "media_type": self.tickets.open(ticket)[1], "is_rough": is_rough}

    #######################################################################################################
    # [bong][2026-12-28] 파싱 보기 · 문제 표시 (DA-032) => 원본을 다시 읽어 파서가 어떻게 자르는지 보임. 색인은 바꾸지 않음
    #######################################################################################################
    #------------------------------------------------------------------
    # 파싱 보기
    # -in : doc_id = 'd_…', offset = 0, limit = 50
    # -out: make_view 결과 (청크는 잘라서) + 'offset' · 'issue_kinds' (문제 종류 → 화면 이름)
    #------------------------------------------------------------------
    async def parse_view(self, doc_id:str, offset:int=0, limit:int=50)->dict:
        start_time = time.monotonic()
        if offset < 0 or not 1 <= limit <= MAX_PARSE_CHUNKS:
            raise DeskError(f'offset 은 0 이상, limit 은 1 ~ {MAX_PARSE_CHUNKS} 이어야 합니다')
        try:
            view, _, _ = await self._read_view(doc_id)
        except DeskError:
            self._record_parse(name="web_parse_view", doc_id=doc_id, count=0, ok=False, start_time=start_time)
            raise
        self._record_parse(name="web_parse_view", doc_id=doc_id, count=view["chunk_count"], ok=True, start_time=start_time)
        return {**cut_view(view=view, offset=offset, limit=limit), "offset": offset, "issue_kinds": ISSUE_KINDS}

    # 문제 표시 -in : chunk_no = 3, kind = 'table_broken', note = '칸 합침'
    async def mark_parse_issue(self, doc_id:str, chunk_no:int, kind:str, note:str="")->dict:
        start_time = time.monotonic()
        view, path, file_sha256 = await self._read_view(doc_id)
        try:
            await asyncio.to_thread(self.issue_book.add, view, path, file_sha256, chunk_no, kind, "web", note)
        except ValueError as e:
            raise DeskError(str(e)) from e
        except OSError as e:
            raise DeskError(f'기록하지 못했습니다: {e.strerror}', status=500) from e
        self._record_parse(name="web_parse_issue", doc_id=doc_id, count=1, ok=True, start_time=start_time)
        return {"ok": True, "text_saved": self.issue_book.save_text}

    #------------------------------------------------------------------
    # 볼 수 있는 문서인지 확인하고 원본을 다시 읽기 -out: (자르지 않은 보기, 실제 경로, 파일 지문)
    #------------------------------------------------------------------
    async def _read_view(self, doc_id:str)->tuple[dict, str, str]:
        # 1) 볼 수 있는 문서인지 => 색인에 있고, 보기 범위 안이고, 허락한 폴더 안
        self.check_on()
        if doc_id.startswith("m_"):                                 # 문서중앙화 문서는 이 컴퓨터에 원본이 없음 (있는지 없는지는 알리지 않음)
            raise DeskError("문서중앙화 문서는 파싱 보기를 할 수 없습니다", status=403)
        document = await self.visible_document(doc_id)
        if document["kind"] not in COLUMNS["document"]:
            raise DeskError("글 문서만 파싱 보기를 할 수 있습니다", status=415)
        if self.is_indexing():
            raise DeskError("색인이 끝난 뒤에 눌러 주세요", status=409)
        path = await asyncio.to_thread(self._original_path, document["path"])

        # 2) 읽기 => 그사이 파일이 바뀌지 않았으면 앞에서 읽은 것을 그대로
        async with self._parse_lock:
            parsed, file_sha256 = await self._parse_original(path)

        # 3) 색인 당시와 파서 · 설정이 같은지
        def build()->dict:
            hash_now = index_hash_now(parser=self.parser, config=self.config, groups=document["groups"])
            return make_view(parsed=parsed, parser_version=self.parser.version(), chunk_fingerprint=self.parser.fingerprint(),
                             hash_now=hash_now, hash_then=document.get("index_hash"))
        try:
            return await asyncio.to_thread(build), path, file_sha256
        except PortError as e:
            raise DeskError(f'파서를 쓸 수 없습니다: {e.message}', status=502) from e

    # 원본 파일의 실제 경로 (화면에서 올려 보관한 파일은 허락한 폴더 밖이어도 됨)
    def _original_path(self, path:str)->str:
        missing = DeskError("원본 파일이 없어 다시 읽을 수 없습니다", status=404)
        if self.uploads.is_kept(path):
            real_path = path
        else:
            try:
                real_path = self.allowed_path(path)
            except DeskError as e:
                raise missing if e.status == 404 else e
        if not os.path.isfile(real_path):
            raise missing
        return real_path

    async def _parse_original(self, path:str)->tuple:
        if self.parser is None:
            raise DeskError("파서가 없어 파싱 보기를 할 수 없습니다", status=409)
        try:
            state = os.stat(path)
            key = (path, state.st_mtime_ns, state.st_size)
            if self._parsed is not None and self._parsed[0] == key:
                return self._parsed[1], self._parsed[2]
            file_sha256 = await asyncio.to_thread(file_hash, path)
            parsed = await asyncio.wait_for(self.parser.parse(path), timeout=PARSE_TIMEOUT_SEC)
        except TimeoutError as e:
            raise DeskError(f'{PARSE_TIMEOUT_SEC}초 안에 다 읽지 못했습니다. 터미널에서 deepagent parse 로 보세요', status=502) from e
        except PortError as e:
            raise DeskError(f'문서를 읽지 못했습니다: {e.message}', status=502) from e
        except OSError as e:
            raise DeskError(f'파일을 열 수 없습니다: {e.strerror}', status=502) from e
        self._parsed = (key, parsed, file_sha256)
        return parsed, file_sha256

    # 실행 이력에는 이름과 결과 수만 (FR-011)
    def _record_parse(self, name:str, doc_id:str, count:int, ok:bool, start_time:float):
        self.record(name=name, args={"doc_id": doc_id}, ok=ok, start_time=start_time, result_count=count)

    #######################################################################################################
    # 색인 작업
    #######################################################################################################
    def is_indexing(self)->bool:
        return self._job_task is not None and not self._job_task.done()

    #------------------------------------------------------------------
    # 폴더 · 파일 색인 시작
    # -in : path = 허락한 폴더 안의 경로
    # -option : is_confirmed = 파일이 많다는 물음에 [색인] 을 다시 눌렀는지, force = 바뀌지 않은 것도 다시
    # -out: {'job': …} 또는 {'confirm': 파일 수} (먼저 물어야 함)
    #------------------------------------------------------------------
    async def start_index(self, path:str, is_confirmed:bool=False, force:bool=False)->dict:
        self._check_index_allowed()
        real_path = await asyncio.to_thread(self.allowed_path, path)
        try:
            files = (await self.store.call("scan", {"path": real_path, "skip_links": True}))["files"]
        except PortError as e:
            raise DeskError(f'색인을 시작할 수 없습니다: {e}', status=502) from e
        limit = int(self.config["tools"].get("index", {}).get("confirm_over_files", 100))
        if len(files) > limit and not is_confirmed:
            return {"confirm": len(files)}
        return {"job": self._start_job(kind="folder", label=os.path.basename(real_path), path=real_path, force=force, title="")}

    #------------------------------------------------------------------
    # 허락한 폴더인지 => 바로가기와 '..' 를 풀어 낸 진짜 경로로 봄 (FR-004)
    #------------------------------------------------------------------
    def allowed_path(self, path:str)->str:
        refused = DeskError("허락된 폴더가 아닙니다. 설정 [web.search].index_roots 에 적었거나 [폴더 고르기]로 고른 폴더 안만 됩니다"
                            + locked_mark(self.config, "web.search.index_roots"), status=403)
        roots = self.index_roots()
        path = path.strip()
        if not os.path.isabs(path) or "\x00" in path:
            raise refused
        # 네트워크 주소는 '있는지' 묻기만 해도 로그인 정보가 나갈 수 있어, 적어 둔 폴더 아래일 때만 열어 봄
        if is_network_path(path) and not any(is_same_or_under(nfc(os.path.normpath(path)), root) for root in roots):
            raise refused
        real_path = canonical_path(path)
        if not any(is_same_or_under(real_path, root) for root in roots):
            raise refused                                           # 밖이면 있는지 없는지도 알리지 않음
        if not os.path.exists(real_path):
            raise DeskError("폴더가 없습니다", status=404)
        return real_path

    # 허락한 폴더 안의 폴더 이름들 (화면에서 고르게)
    # [bong][2026-12-29] 색인할 수 있는 파일도 함께 => 폴더가 없는 곳에서 [열기]가 아무 일도 안 한 것처럼 보였음 (FR-024)
    # -out: {'folders': [{'name', 'path'}], 'files': [{'name', 'path', 'size'}] (앞의 300개), 'file_count', 'other_count' = 색인할 수 없는 형식의 수, 'parent' = 위 폴더 ('' = 더 못 올라감)}
    async def folders(self, path:str)->dict:
        self._check_index_allowed()
        extensions = {extension.lower() for extension in self.config["index"]["extensions"]} | set(self.picture_extensions()) | set(self.av_extensions())

        def read()->dict:
            real_path = self.allowed_path(path)
            if not os.path.isdir(real_path):
                raise DeskError("폴더가 아닙니다", status=400)
            rows:list = []; files:list = []; other_count = 0
            try:
                for entry in os.scandir(real_path):
                    if entry.is_dir(follow_symlinks=False) and not entry.name.startswith("."):
                        rows.append({"name": nfc(entry.name), "path": nfc(entry.path)})
                    elif entry.is_file(follow_symlinks=False) and not entry.name.startswith((".", "~$")):
                        if os.path.splitext(entry.name)[1].lower() in extensions:
                            files.append({"name": nfc(entry.name), "path": nfc(entry.path), "size": entry.stat(follow_symlinks=False).st_size})
                        else:
                            other_count += 1
            except OSError as e:
                raise DeskError(f'폴더를 열 수 없습니다: {e.strerror}', status=403) from e
            files.sort(key=lambda row: row["name"])
            parent = os.path.dirname(real_path)
            is_top = not any(is_same_or_under(parent, root) for root in self.index_roots())
            return {"folders": sorted(rows, key=lambda row: row["name"]), "files": files[:MAX_FILE_ROWS], "file_count": len(files),
                    "other_count": other_count, "parent": "" if is_top else parent}
        return await asyncio.to_thread(read)

    #------------------------------------------------------------------
    # 올린 동영상 · 녹음을 '그 안에서 찾을 수 있게' 준비 => 보관하고 색인
    # -out: {'job': …, 'doc_id': 찾을 때 쓸 문서 번호는 끝난 뒤 job['doc_id'] 에}
    #------------------------------------------------------------------
    async def prepare_upload(self, file_id:str)->dict:
        self._check_index_allowed()
        saved = self.uploads.get(file_id)
        if saved.extension not in self.av_extensions():
            raise DeskError("동영상 · 녹음만 그 안에서 찾을 수 있습니다", status=415)
        if self.is_indexing():
            raise DeskError("다른 색인이 진행 중입니다. 끝난 뒤 다시 눌러 주세요", status=409)
        path = self.uploads.keep(file_id)
        title = os.path.splitext(saved.name)[0]
        for document in (await self._documents()).values():         # 같은 파일을 전에 올렸으면 그때 이름을 그대로 (다시 풀지 않게)
            if document["path"] == path and document["status"] == "ok":
                title = document["title"]
        return {"job": self._start_job(kind="upload", label=saved.name, path=path, force=False, title=title)}

    def _start_job(self, kind:str, label:str, path:str, force:bool, title:str)->dict:
        if self.is_indexing():
            raise DeskError("다른 색인이 진행 중입니다. 끝난 뒤 다시 눌러 주세요", status=409)
        self._stop.clear()
        self.job = {"job_id": "j_" + uuid4().hex[:12], "kind": kind, "label": label, "state": "running", "current": 0, "total": 0, "line": "준비하는 중",
                    "started_at": time.time(), "doc_id": "", "report": None, "error": ""}
        params = {"path": path, "groups": list(self.index_groups), "force": force, "title": title, "show_steps": True, "skip_links": True,
                  "timeout_sec": float(self.config["tools"].get("index", {}).get("timeout_sec", 3600))}
        self._job_task = asyncio.create_task(self._run_job(job=self.job, params=params))
        return self.job

    # 색인 돌리기 => 끝나면 결과를 self.job 에
    async def _run_job(self, job:dict, params:dict):
        start_time = time.monotonic()

        # 라이브러리의 다른 스레드에서 불림 => 값만 바꿔 둠. False 를 주면 다음 파일 앞에서 멈춤
        def on_progress(line:str)->bool:
            matched = PROGRESS_PATTERN.match(line)
            if matched is not None:
                job.update({"current": int(matched.group(1)), "total": int(matched.group(2)), "line": matched.group(3)})
            return not self._stop.is_set()
        try:
            job["report"] = await scan_then_index(store=self.store, scanner=self.scanner, params=params, on_progress=on_progress)      # [bong][2026-12-30] DA-039
            if job["kind"] == "upload":
                await self._finish_upload(job=job, path=params["path"], report=job["report"])
        except PortError as e:
            job["error"] = str(e)
        finally:                                                    # 뜻밖의 오류라도 '도는 중' 으로 남지 않게
            if job["report"] is None and job["error"] == "":
                job["error"] = "색인하다가 멈췄습니다. 터미널의 오류를 봐 주세요"
            is_ok = job["error"] == "" and job["report"]["stopped"] == "" and len(job["report"]["failed"]) == 0
            name = "web_index" if job["kind"] == "folder" else "web_upload_index"
            self.record(name=name, args={"path": params["path"], "label": job["label"]}, ok=is_ok, start_time=start_time)
            if self.worklog is not None:                            # [bong][2027-01-02] 작업 장부에는 색인했다는 것만 (DA-052)
                self.worklog.note_index(is_done=is_ok)
            job["elapsed_sec"] = round(time.monotonic() - start_time, 1)
            job["state"] = "done"

    # 올린 파일의 색인이 끝난 뒤 => 되었으면 문서 번호, 안 되었으면 보관한 파일과 실패 기록을 지움
    async def _finish_upload(self, job:dict, path:str, report:dict):
        for doc_id, document in (await self.store.list_documents()).items():
            if document["path"] != path:
                continue
            if document["status"] == "ok":
                job["doc_id"] = doc_id
                return
            if document["chunks"] == 0:                             # 한 번도 되지 않은 파일
                await self.store.call("remove_document", {"doc_id": doc_id})
        self.uploads.remove_kept(path)
        reasons = [f'안전 검사: {row["reason"]} — 색인하지 않았습니다' for row in report.get("blocked", [])]       # [bong][2026-12-30] DA-039
        reasons += [failure["reason"] for failure in report["failed"]] + [report["stopped"]]
        job["error"] = next((reason for reason in reasons if reason != ""), "준비하지 못했습니다")

    # 멈춤 => 지금 파일까지만
    def stop_index(self):
        if self.is_indexing():
            self._stop.set()
            self.job["is_stopping"] = True

    #######################################################################################################
    # 올리기 · 주소로 받기
    #######################################################################################################
    def upload_extensions(self)->list[str]:
        return self.picture_extensions() + self.av_extensions()

    # -in : chunks = 요청 본문 조각들 -out: {'file_id', 'name', 'size', 'mode' = 'picture' | 'av'}
    async def receive(self, chunks, name:str, size_hint:int)->dict:
        self.check_on()
        if self.media is None:
            raise DeskError("그림 · 동영상 찾기가 꺼져 있습니다 (설정 [store.uni.media])", status=409)
        start_time = time.monotonic()
        try:
            saved = await self.uploads.receive(chunks=chunks, name=name, extensions=self.upload_extensions(), size_hint=size_hint)
        except UploadError:
            self.record(name="web_upload", args={}, ok=False, start_time=start_time)
            raise
        self.record(name="web_upload", args={"name": saved.name, "size": saved.size}, ok=True, start_time=start_time)
        return self._file_row(saved)

    def _file_row(self, saved)->dict:
        is_av = saved.extension in self.av_extensions() and saved.extension not in self.picture_extensions()
        return {"file_id": saved.file_id, "name": saved.name, "size": saved.size, "mode": "av" if is_av else "picture"}

    # 주소로 받기 시작 -out: 받는 상태 (화면이 1초마다 다시 물음)
    def start_fetch(self, url:str)->dict:
        self.check_on()
        if self.media is None:
            raise DeskError("그림 · 동영상 찾기가 꺼져 있습니다 (설정 [store.uni.media])", status=409)
        if len(self.settings["url_hosts"]) == 0:
            raise DeskError("주소로 받기가 꺼져 있습니다. 설정 [web.search].url_hosts 에 받을 서버를 적어야 합니다"
                            + locked_mark(self.config, "web.search.url_hosts"), status=403)
        if self._fetch_task is not None and not self._fetch_task.done():
            raise DeskError("다른 파일을 받는 중입니다", status=409)
        try:
            self.fetcher.check_url(url.strip())                     # 허락하지 않은 서버면 접속하기 전에 바로 알림
        except FetchError as e:
            self.record(name="web_upload_url", args={"url": url}, ok=False, start_time=time.monotonic())
            raise DeskError(str(e), status=403) from e
        self.fetch = {"state": "running", "received": 0, "size": 0, "name": "", "file": None, "error": ""}
        self._fetch_task = asyncio.create_task(self._run_fetch(fetch=self.fetch, url=url))
        return self.fetch

    async def _run_fetch(self, fetch:dict, url:str):
        start_time = time.monotonic()
        opened = None
        try:
            opened = await asyncio.to_thread(self.fetcher.open, url)
            fetch.update({"name": opened.name, "size": opened.size})

            async def chunks():
                while True:
                    data = await asyncio.to_thread(opened.read, READ_BYTES)
                    if data == b"":
                        return
                    yield data
            saved = await self.uploads.receive(chunks=chunks(), name=opened.name, extensions=self.upload_extensions(), size_hint=opened.size,
                                               max_bytes=self.settings["url_max"], on_size=lambda size: fetch.update({"received": size}))
            fetch.update({"file": self._file_row(saved), "received": saved.size})
        except (FetchError, UploadError) as e:
            fetch["error"] = str(e)
        except asyncio.CancelledError:
            fetch["error"] = "멈췄습니다"
        finally:
            if opened is not None:
                opened.close()
            self.record(name="web_upload_url", args={"url": url}, ok=fetch["error"] == "", start_time=start_time)
            fetch["state"] = "done"

    def stop_fetch(self):
        if self._fetch_task is not None and not self._fetch_task.done():
            self._fetch_task.cancel()

    #######################################################################################################
    # 기록 · 끝내기
    #######################################################################################################
    # 실행 이력에 한 줄 (FR-020) => 인자 값은 [trace].save_text 가 켜졌을 때만 남음 (기록기가 이름만 남김)
    # [bong][2026-12-28] -option : result_count = 결과 수 (DA-032)
    def record(self, name:str, args:dict, ok:bool, start_time:float, result_count:int=0):
        elapsed_sec = round(time.monotonic() - start_time, 2)
        call = ToolCallRecord(name=name, args=args, ok=ok, elapsed_sec=elapsed_sec, result_count=result_count)
        result = AgentResult(run_id=uuid4().hex[:12], status="ok" if ok else "error", tool_calls=[call], elapsed_sec=elapsed_sec)
        self.recorder.write(question="", result=result, source="web")

    # 화면을 끌 때 => 도는 색인은 지금 파일까지만 하고 기다림, 임시 파일은 지움
    async def aclose(self):
        self.stop_index()
        self.stop_fetch()
        for task in [self._fetch_task, self._job_task]:
            if task is not None and not task.done():
                await asyncio.wait([task])
        self.uploads.drop_all()


#----------------------------------------------------------------------
# 결과 줄을 화면에 보낼 모양으로 (필요한 칸만)
#----------------------------------------------------------------------
# [bong][2026-12-27] 점수 → 화면에 보일 % (0 ~ 100). 관련도(리랭커) · 유사도(코사인)이며 맞을 확률이 아님
# -in : score = 0.7349 (코사인은 -1 까지 내려갈 수 있어 0 으로 자름)
# -out: 73.5
def _percent(score:float)->float:
    return round(min(max(score, 0.0), 1.0) * 100, 1)


# -option : is_ranked = 리랭커가 매긴 점수인지 (False 면 percent 는 None)
def _text_row(hit:dict, is_ranked:bool=True)->dict:
    return {"doc_id": hit["doc_id"], "title": hit["title"], "kind": hit["kind"], "section": " > ".join(hit["path"]), "page": hit["page_from"],
            "text": hit["text"], "start_ms": hit["start_ms"], "end_ms": hit["end_ms"], "score": hit["score"],
            "percent": _percent(hit["score"]) if is_ranked else None}


def _media_row(hit:dict)->dict:
    return {"doc_id": hit["doc_id"], "title": hit["title"], "kind": hit["kind"], "format": hit["format"], "page": hit["page"], "label": hit["label"],
            "media_id": hit["media_id"] if hit["has_preview"] else None, "start_ms": hit["start_ms"], "end_ms": hit["end_ms"], "score": hit["score"],
            "percent": _percent(hit["score"])}


def _similar_row(hit:dict)->dict:
    row = {key: hit[key] for key in ["doc_id", "title", "kind", "format", "score", "matched", "asked", "spans"]}
    row["percent"] = _percent(hit["score"])
    return row


def _can_play(path:str)->bool:
    return os.path.splitext(path)[1].lower() in PLAY_TYPES


def _add_note(notes:list, text:str):
    if text not in notes:
        notes.append(text)


def _add_notes(notes:list, degraded:list[str]):
    for name in degraded:
        _add_note(notes, degraded_text(name))


# 서버에 접속되는지 (주소의 서버 · 포트에 붙어 보기만)
async def _can_connect(url:str)->bool:
    parts = urlsplit(url)
    port = parts.port or (443 if parts.scheme == "https" else 80)
    try:
        _, writer = await asyncio.wait_for(asyncio.open_connection(parts.hostname, port), timeout=STATUS_TIMEOUT_SEC)
        writer.close()
        return True
    except (OSError, TimeoutError):
        return False
