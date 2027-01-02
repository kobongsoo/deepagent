#----------------------------------------------------------------------
# 채팅에 녹음 붙이기 (DA-047 US1) — /api/recordings
# - 받으면 바로 번호표를 주고 받아쓰기는 뒤에서 한다 => 화면이 1초마다 어디까지 했는지 물음
# - 다 받아쓰면 문서와 같은 자리(Attachments)에 글로 둔다. 녹음 파일은 끝 · 실패 · 멈춤 모두에서 바로 지움
#
# 호출 예시
# desk = Recordings(settings=settings, attachments=attachments, listener=Listener(settings))
# row = await desk.receive(chunks=request.stream(), name='회의.m4a', size_hint=0)     # {'key': 't_…', 'state': 'waiting'}
# desk.state(row['key'])                                                              # {'state': 'listening', 'done_sec': 84, 'total_sec': 2880, …}
#----------------------------------------------------------------------
import asyncio
import os
import secrets
import shutil
import tempfile
import time
from dataclasses import dataclass, field
from urllib.parse import unquote

from starlette.requests import ClientDisconnect, Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

from da_agent import make_attachment
from da_core import PortError
from da_recording import RECORDING_EXTENSIONS, TEMP_PREFIX, ListenError
from da_tool_document.read_block import file_hash

from .attachments import FILE_NAME_HEADER, Attachments
from .uploads import UploadError, Uploads

__all__ = ["Recordings", "recording_routes"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
MAX_JOBS = 20                       # 기억할 일의 수 => 넘으면 끝난 것 가운데 오래된 것부터 잊음
OLD_SEC = 24 * 3600                 # 앞 실행이 갑자기 꺼져 남긴 임시 폴더는 하루가 지나면 지움 (다른 화면이 쓰는 중일 수 있어 바로는 안 지움)


@dataclass
class ListenJob:
    name:str
    state:str = "waiting"           # 'waiting'(앞 녹음을 기다림) | 'listening' | 'ready' | 'failed'
    done_ms:int = 0
    total_ms:int = 0                # 0 = 아직 모름 (자르는 중)
    chars:int = 0
    reason:str = ""                 # 실패한 까닭
    warnings:list = field(default_factory=list)
    task:asyncio.Task | None = None
    sha256:str = ""                 # [bong][2027-01-02] 파일 내용의 지문 => 같은 녹음을 또 붙이면 다시 받아쓰지 않음 (DA-047 FR-019)


# 앞 실행이 남긴 임시 폴더 치우기 => 이름이 deepagent-rec- 로 시작하는, 내가 만든 오래된 폴더만
def sweep_old_folders():
    for entry in os.scandir(tempfile.gettempdir()):
        if not entry.name.startswith(TEMP_PREFIX) or not entry.is_dir(follow_symlinks=False):
            continue
        try:
            is_old = time.time() - entry.stat(follow_symlinks=False).st_mtime > OLD_SEC
        except OSError:
            continue
        if is_old:
            shutil.rmtree(entry.path, ignore_errors=True)


class Recordings:

    # -in : settings = recording_settings 결과, attachments = 글을 둘 자리, listener = Listener
    # -option : scanner = FileScanner (파일 안전 검사, 꺼져 있으면 None, DA-039)
    def __init__(self, settings:dict, attachments:Attachments, listener, scanner=None):
        self.settings = settings
        self.attachments = attachments
        self.listener = listener
        self.scanner = scanner
        self.jobs:dict[str, ListenJob] = {}
        self.turn = asyncio.Lock()                      # 받아쓰기 서버는 한 번에 하나씩이라 차례로
        self.uploads:Uploads | None = None
        attachments.recordings = self                   # 번호표를 물을 때 받아쓰는 중인지 알게
        sweep_old_folders()

    # 파일 받기 → 번호표 (받아쓰기는 뒤에서)
    async def receive(self, chunks, name:str, size_hint:int)->dict:
        if self.uploads is None:
            max_bytes = int(self.settings["max_mb"]) * 1024 * 1024
            self.uploads = Uploads(folder=tempfile.mkdtemp(prefix=TEMP_PREFIX), max_bytes=max_bytes, total_bytes=max_bytes * 3)
        saved = await self.uploads.receive(chunks=chunks, name=name, extensions=RECORDING_EXTENSIONS, size_hint=size_hint)
        key = "t_" + secrets.token_hex(6)
        job = ListenJob(name=saved.name, sha256=saved.sha256)
        self.jobs[key] = job
        for old_key in [old for old, one in self.jobs.items() if one.state in ("ready", "failed")][:max(len(self.jobs) - MAX_JOBS, 0)]:
            self.jobs.pop(old_key)
        job.task = asyncio.create_task(self._work(key=key, job=job, saved=saved))
        return {"key": key, "name": saved.name, "state": job.state}

    # 녹음 하나 받아쓰기 (뒤에서 도는 일)
    async def _work(self, key:str, job:ListenJob, saved):
        def on_progress(done_ms:int, total_ms:int):
            job.done_ms, job.total_ms = done_ms, total_ms

        try:
            async with self.turn:
                job.state = "listening"
                if self.scanner is not None:
                    verdict = await self.scanner.scan(path=saved.path, content_hash=await asyncio.to_thread(file_hash, saved.path))
                    if verdict.result == "blocked":
                        raise ListenError(f'안전 검사에 걸려 읽지 않았습니다 ({verdict.reason()})')
                transcript = self._heard(saved.sha256)
                if transcript is None:
                    transcript = await self.listener.listen(path=saved.path, on_progress=on_progress)
            attachment = make_attachment(name=saved.name, text=transcript.to_text())
            attachment.recording = transcript
            self.attachments.keep(key=key, attachment=attachment)
            job.chars, job.warnings, job.state = attachment.total_chars(), transcript.warnings, "ready"
        except (ListenError, PortError) as e:
            job.reason, job.state = str(e), "failed"
        except asyncio.CancelledError:                  # × 로 뺐거나 서버를 끔
            raise
        except Exception as e:                          # 모르는 오류도 '받아쓰는 중' 으로 멈춰 있지 않게
            job.reason, job.state = f'녹음을 읽지 못했습니다 ({type(e).__name__})', "failed"
        finally:
            self.uploads.drop(saved.file_id)

    #------------------------------------------------------------------
    # [bong][2027-01-02] 이미 받아쓴 같은 녹음 찾기 (DA-047 FR-019) => 새로고침하고 같은 파일을 다시 붙인 때
    # => 끝까지 읽어 만든 메모도 함께 따라와 두 번째 문서는 바로 만듦. × 로 뺀 녹음은 글도 지웠으므로 여기에 없음
    # -in : sha256 = 파일 내용의 지문 -out: Transcript | None
    #------------------------------------------------------------------
    def _heard(self, sha256:str):
        for key, job in self.jobs.items():
            attachment = self.attachments.kept.get(key)
            if job.sha256 == sha256 and job.state == "ready" and attachment is not None:
                return attachment.recording
        return None

    # 어디까지 했는지 -out: 화면에 줄 값 (모르는 번호표면 UploadError)
    def state(self, key:str)->dict:
        job = self.jobs.get(key)
        if job is None:
            raise UploadError("붙인 녹음이 없습니다. 다시 붙여 주세요", status=404)
        return {"state": job.state, "done_sec": job.done_ms // 1000, "total_sec": job.total_ms // 1000, "chars": job.chars,
                "warnings": job.warnings, "reason": job.reason}

    # 이 번호표로 질문할 수 있는지 => 아직이면 UploadError (녹음이 아닌 번호표는 그냥 지나감)
    def check_ready(self, key:str):
        job = self.jobs.get(key)
        if job is None or job.state == "ready":
            return
        if job.state == "failed":
            raise UploadError(job.reason)
        raise UploadError("녹음을 아직 글로 바꾸는 중입니다. 끝난 뒤 보내 주세요", status=409)

    # 빼기 => 받아쓰던 중이면 멈추고, 파일이 지워질 때까지 기다림
    async def drop(self, key:str):
        job = self.jobs.pop(key, None)
        if job is not None and job.task is not None and not job.task.done():
            job.task.cancel()
            await asyncio.gather(job.task, return_exceptions=True)

    async def aclose(self):
        for key in list(self.jobs):
            await self.drop(key)
        if self.uploads is not None:
            shutil.rmtree(self.uploads.folder, ignore_errors=True)


#----------------------------------------------------------------------
# 길 목록
# -in : desk = Recordings | None (꺼져 있으면 None => 화면은 녹음을 고를 수 없게 함)
#----------------------------------------------------------------------
def recording_routes(desk:Recordings | None)->list[Route]:

    async def about(request:Request):
        if desk is None:
            return JSONResponse({"enabled": False, "extensions": RECORDING_EXTENSIONS})
        return JSONResponse({"enabled": True, "extensions": RECORDING_EXTENSIONS, "max_mb": desk.settings["max_mb"], "max_min": desk.settings["max_min"]})

    # 본문 = 파일 그대로
    async def upload(request:Request):
        length = request.headers.get("content-length", "")
        try:
            row = await desk.receive(chunks=request.stream(), name=unquote(request.headers.get(FILE_NAME_HEADER, "")), size_hint=int(length) if length.isdecimal() else 0)
        except ClientDisconnect:
            return Response(status_code=499)
        except UploadError as e:
            return JSONResponse({"error": str(e)}, status_code=e.status)
        return JSONResponse(row)

    async def state(request:Request):
        try:
            return JSONResponse(desk.state(request.path_params["key"]))
        except UploadError as e:
            return JSONResponse({"error": str(e)}, status_code=e.status)

    routes = [Route("/api/recordings", about, methods=["GET"])]
    if desk is not None:
        routes += [Route("/api/recordings", upload, methods=["POST"]), Route("/api/recordings/{key}", state, methods=["GET"])]
    return routes
