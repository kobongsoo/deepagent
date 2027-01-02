#----------------------------------------------------------------------
# 만든 음성 듣기 · 폴더 열기 (DA-049 US4)
# - 저장한 파일 목록(saved_files.py)을 함께 씀 => 화면은 번호만 보내고, 이 대화에서 만든 음성만 들림 (FR-019)
#
# 호출 예시
# data = read_audio(tab.saved[0])                    # m4a 내용 (지웠거나 바뀐 파일이면 SavedFileError)
#----------------------------------------------------------------------
import asyncio
import os
import subprocess

from da_core import file_stamp
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

from .saved_files import SavedFileError

__all__ = ["audio_routes", "read_audio"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
M4A_MARK = b"ftyp"                            # m4a 파일의 5 ~ 8번째 바이트
MAX_AUDIO_BYTES = 100 * 1024 * 1024           # 12,000자(약 32분)가 15MB 안팎


#----------------------------------------------------------------------
# 들려줄 음성 읽기 => 저장한 그대로일 때만
# -in : file = 저장한 파일 {'path', 'stamp', 'audio', …} -out: data:bytes
#----------------------------------------------------------------------
def read_audio(file:dict)->bytes:
    path = file["path"]
    if not os.path.lexists(path):
        raise SavedFileError("음성 파일이 없습니다. 옮기거나 지웠는지 확인해 주세요")
    is_plain = os.path.isfile(path) and not os.path.islink(path)
    if not is_plain or file_stamp(path) != file["stamp"] or os.path.getsize(path) > MAX_AUDIO_BYTES:
        raise SavedFileError("저장한 뒤 바뀐 파일이라 들려주지 않습니다. [폴더 열기] 로 확인해 주세요")
    with open(path, "rb") as f:
        data = f.read()
    if data[4:8] != M4A_MARK:
        raise SavedFileError("음성 파일이 아닙니다")
    return data


#----------------------------------------------------------------------
# 주소 두 개 (토큰 · Host 검사는 build_web_app 의 공통 검사가 함)
# - GET  /api/sessions/{s}/files/{n}/audio        — m4a
# - POST /api/sessions/{s}/files/{n}/audio-folder — 저장한 폴더 열기 => 204
#----------------------------------------------------------------------
def audio_routes(hub)->list[Route]:

    # 이 탭에서 만든 음성 찾기 => 없거나 음성이 아니면 None
    def find(request:Request)->dict | None:
        tab = hub.tabs.get(request.path_params["session"])
        number = request.path_params["number"]
        if tab is None or not 1 <= number <= len(tab.saved) or tab.saved[number - 1].get("audio") is None:
            return None
        return tab.saved[number - 1]

    def not_found()->JSONResponse:
        return JSONResponse({"error": "이 대화에서 만든 음성이 아닙니다"}, status_code=404)

    async def play(request:Request):
        file = find(request)
        if file is None:
            return not_found()
        try:
            data = await asyncio.to_thread(read_audio, file)
        except SavedFileError as e:
            return JSONResponse({"error": str(e)}, status_code=409)
        except OSError:
            return JSONResponse({"error": "음성 파일을 읽지 못했습니다"}, status_code=409)
        return Response(data, media_type="audio/mp4", headers={"cache-control": "no-store"})

    async def open_folder(request:Request):
        file = find(request)
        if file is None:
            return not_found()
        folder = os.path.dirname(file["path"])
        if not os.path.isdir(folder) or os.path.islink(folder):
            return JSONResponse({"error": "저장한 폴더가 없습니다"}, status_code=409)
        try:
            await asyncio.to_thread(hub.saved_files.opener, folder)
        except (OSError, subprocess.SubprocessError):
            return JSONResponse({"error": f'폴더를 열지 못했습니다. 직접 열어 주세요: {folder}'}, status_code=409)
        return Response(status_code=204)

    base = "/api/sessions/{session}/files/{number:int}"
    return [Route(base + "/audio", play, methods=["GET"]), Route(base + "/audio-folder", open_folder, methods=["POST"])]
