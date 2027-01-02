#----------------------------------------------------------------------
# 채팅에 파일 붙이기 (DA-010 US4) — /api/attachments
# - 파일은 받아서 글만 뽑고 바로 지운다. 뽑은 글은 메모리에만 두고, 화면은 번호표(key)로만 가리킨다
# - 색인하지 않는다 => 다른 대화 · 검색에는 나오지 않음
#
# - 그림(png · jpg)은 글을 뽑지 않고 파일째 둠 => 파워포인트에 넣을 때 씀. × 로 빼거나 화면을 끄면 지움 (DA-009 US8)
#
# 호출 예시
# desk = Attachments(config=config, parser=parser, scanner=scanner)
# row = await desk.receive(chunks=request.stream(), name='견적서.pdf', size_hint=0)      # {'key': 't_…', 'name': …, 'is_partial': False}
# attachment = desk.get(row['key'])
#----------------------------------------------------------------------
import asyncio
import os
import secrets
import shutil
import tempfile
from urllib.parse import unquote

from starlette.requests import ClientDisconnect, Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

from da_agent import Attachment, make_attachment
from da_agent.attachment import MAX_USED_CHARS
from da_core import PortError
from da_recording import RECORDING_EXTENSIONS, read_transcript          # [bong][2027-01-01] DA-047
from da_tool_document.pptx_extras import PICTURE_EXTENSIONS, load_picture      # [bong][2026-12-31] DA-009 US8
from da_tool_document.office_parts import ContentError
from da_tool_document.read_block import DEFAULT_EXTENSIONS, file_hash

from ..recipes.run_template import is_form_file          # [bong][2027-01-01] DA-010 FR-038
from .uploads import UploadError, Uploads

__all__ = ["MAX_PICTURES", "Attachments", "attachment_routes"]

FILE_NAME_HEADER = "x-file-name"              # 파일 이름은 주소가 아니라 머리로 받음
FIND_TEMPLATE_HEADER = "x-find-template"      # [bong][2027-01-01] '1' 이면 양식 폴더의 템플릿인지 먼저 봄 (DA-010 FR-038)
MAX_FILE_MB = 20                              # 파일 하나의 상한
MAX_KEPT = 20                                 # 글을 들고 있을 파일 수 => 넘으면 오래된 것부터 버림
MAX_PICTURES = 10                             # [bong][2026-12-31] 질문 하나에 붙일 그림 수 (DA-009 US8)
MAX_KEPT_PICTURES = 30
MAX_TEXT_CHARS = 2_000_000                    # 글이 이보다 길면 받지 않음
TRANSCRIPT_EXTENSIONS = [".txt", ".md"]       # [bong][2027-01-01] 다른 앱이 받아쓴 녹취록일 수 있는 형식 (DA-047)
RECORDING_OFF = "녹음 붙이기가 꺼져 있습니다. 설정 파일(config.local.toml)의 [web.recording] 에서 enabled = true 로 켜 주세요"


class Attachments:

    # -option : scanner = FileScanner (파일 안전 검사, 꺼져 있으면 None, DA-039)
    def __init__(self, config:dict, parser, scanner=None):
        self.config = config
        settings = config.get("tools", {}).get("read", {})
        self.extensions = [extension.lower() for extension in settings.get("extensions", DEFAULT_EXTENSIONS)]
        self.timeout_sec = float(settings.get("timeout_sec", 60))
        self.max_ocr_pages = int(settings.get("max_ocr_pages", 10))
        self.parser = parser
        self.scanner = scanner
        self.uploads:Uploads | None = None
        self.kept:dict[str, Attachment] = {}
        self.recordings = None                          # [bong][2027-01-01] Recordings (회의 녹음, DA-047). 꺼져 있으면 None
        self.pictures:dict[str, object] = {}            # [bong][2026-12-31] p_… → 둔 그림 파일 (UploadedFile, DA-009 US8)

    # 파일 받기 → 글 뽑기 → 파일 지우기
    # [bong][2027-01-01] -option : finds_template = True 면 양식 폴더의 템플릿인지 먼저 봄 (default=False)
    #   => 템플릿이면 글을 뽑지 않고 {'is_template': True} 만 돌려줌. 화면이 템플릿으로 다시 올림 (DA-010 FR-038)
    async def receive(self, chunks, name:str, size_hint:int, finds_template:bool=False)->dict:
        if self.uploads is None:
            max_bytes = MAX_FILE_MB * 1024 * 1024
            self.uploads = Uploads(folder=tempfile.mkdtemp(prefix="deepagent-attach-"), max_bytes=max_bytes, total_bytes=max_bytes * 6)
        if self.recordings is None and os.path.splitext(name)[1].lower() in RECORDING_EXTENSIONS:
            raise UploadError(RECORDING_OFF, status=415)            # [bong][2027-01-01] DA-047 FR-001
        saved = await self.uploads.receive(chunks=chunks, name=name, extensions=self.extensions + PICTURE_EXTENSIONS, size_hint=size_hint)
        is_picture = saved.extension in PICTURE_EXTENSIONS
        is_kept = False
        try:
            if self.scanner is not None:
                verdict = await self.scanner.scan(path=saved.path, content_hash=await asyncio.to_thread(file_hash, saved.path))
                if verdict.result == "blocked":
                    raise UploadError(f'안전 검사에 걸려 읽지 않았습니다 ({verdict.reason()})')
            if is_picture:                              # [bong][2026-12-31] 열리는 그림인지만 보고 파일째 둠 (DA-009 US8)
                await asyncio.to_thread(load_picture, saved.path)
                is_kept = True
                return self._keep_picture(saved)
            if finds_template and await asyncio.to_thread(is_form_file, config=self.config, size=saved.size, sha256=saved.sha256):
                return {"is_template": True}
            parsed = await self.parser.read_text(saved.path, timeout_sec=self.timeout_sec, max_ocr_pages=self.max_ocr_pages)
            if len(parsed.text) > MAX_TEXT_CHARS:
                raise UploadError("파일의 글이 너무 깁니다. 색인해서 물어봐 주세요", status=413)
            attachment = make_attachment(name=saved.name, text=parsed.text)
            if self.recordings is not None and saved.extension in TRANSCRIPT_EXTENSIONS:        # [bong][2027-01-01] 시각이 붙은 녹취록이면 녹음처럼 끝까지 읽음 (DA-047)
                transcript = read_transcript(parsed.text)
                if transcript is not None:
                    attachment = make_attachment(name=saved.name, text=transcript.to_text())
                    attachment.recording = transcript
        except PortError as e:
            raise UploadError(f'파일을 읽지 못했습니다: {e.message}') from None
        except ContentError as e:                       # 임시 파일 이름 대신 올린 이름으로
            raise UploadError(str(e).replace(os.path.basename(saved.path), saved.name)) from None
        except ValueError as e:
            raise UploadError(str(e)) from None
        finally:
            if not is_kept:
                self.uploads.drop(saved.file_id)
        key = "t_" + secrets.token_hex(6)
        self.keep(key=key, attachment=attachment)
        return {"key": key, "name": attachment.name, "chars": attachment.total_chars(), "is_recording": attachment.recording is not None, "is_partial": attachment.total_chars() > MAX_USED_CHARS}      # [bong][2027-01-01] chars = 여럿일 때 화면이 더해 봄 (US6)

    # [bong][2027-01-01] 글 두기 => 많아지면 오래된 것부터 버림 (받아쓴 녹음도 여기에, DA-047)
    def keep(self, key:str, attachment:Attachment):
        self.kept[key] = attachment
        while len(self.kept) > MAX_KEPT:
            self.kept.pop(next(iter(self.kept)))

    # [bong][2026-12-31] 그림 두기 (DA-009 US8) => 많아지면 오래된 것부터 지움
    def _keep_picture(self, saved)->dict:
        key = "p_" + secrets.token_hex(6)
        self.pictures[key] = saved
        while len(self.pictures) > MAX_KEPT_PICTURES:
            self.drop(next(iter(self.pictures)))
        return {"key": key, "name": saved.name, "is_picture": True}

    # 번호표들 → {'로고.png': 경로} (이름이 같은 그림 둘은 어느 것인지 알 수 없어 거절)
    def pictures_of(self, keys:list)->dict:
        found:dict = {}
        for key in dict.fromkeys(keys):
            if key not in self.pictures or not os.path.isfile(self.pictures[key].path):
                raise UploadError("붙인 그림이 없습니다. 다시 붙여 주세요", status=404)
            if self.pictures[key].name in found:
                raise UploadError(f'이름이 같은 그림이 둘입니다: {self.pictures[key].name}')
            found[self.pictures[key].name] = self.pictures[key].path
        return found

    # 빼기 (글도 그림도)
    def drop(self, key:str):
        self.kept.pop(key, None)
        saved = self.pictures.pop(key, None)
        if saved is not None:
            self.uploads.drop(saved.file_id)

    def get(self, key:str)->Attachment:
        if self.recordings is not None:                 # [bong][2027-01-01] 아직 받아쓰는 중이면 그렇다고 (DA-047)
            self.recordings.check_ready(key)
        if key not in self.kept:
            raise UploadError("붙인 파일이 없습니다. 다시 붙여 주세요", status=404)
        return self.kept[key]

    def aclose(self):
        self.kept.clear()
        self.pictures.clear()
        if self.uploads is not None:
            shutil.rmtree(self.uploads.folder, ignore_errors=True)


# 길 목록
def attachment_routes(desk:Attachments)->list[Route]:

    # 본문 = 파일 그대로 (상한은 MAX_FILE_MB)
    async def upload(request:Request):
        length = request.headers.get("content-length", "")
        try:
            row = await desk.receive(chunks=request.stream(), name=unquote(request.headers.get(FILE_NAME_HEADER, "")), size_hint=int(length) if length.isdecimal() else 0,
                                     finds_template=request.headers.get(FIND_TEMPLATE_HEADER, "") == "1")
        except ClientDisconnect:
            return Response(status_code=499)
        except UploadError as e:
            return JSONResponse({"error": str(e)}, status_code=e.status)
        return JSONResponse(row)

    async def drop(request:Request):
        if desk.recordings is not None:                 # [bong][2027-01-01] 받아쓰던 중이면 멈춤 (DA-047)
            await desk.recordings.drop(request.path_params["key"])
        desk.drop(request.path_params["key"])
        return Response(status_code=204)

    return [Route("/api/attachments", upload, methods=["POST"]), Route("/api/attachments/{key}", drop, methods=["DELETE"])]
