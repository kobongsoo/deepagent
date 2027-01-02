#----------------------------------------------------------------------
# 만든 그림 보기 · 다시 그리기 · 폴더 열기 (DA-045 US3)
# - 저장한 파일 목록(saved_files.py)을 함께 씀 => 화면은 번호만 보내고, 이 대화에서 만든 그림만 열림 (FR-016)
# - 다시 그리기는 저장해 둔 설명을 프로그램이 질문에 적어 다시 묻는다. 승인은 처음처럼 다시 받는다
# - 설명 글은 메모리에만 있다. 화면의 질문 칸과 실행 기록에는 '…다시 그려 줘' 만 남는다 (FR-011)
#
# 호출 예시
# data = read_picture(tab.saved[0])                  # PNG 내용 (지웠거나 바뀐 파일이면 SavedFileError)
# ask = redraw_question(tab.saved[0])                # {'shown': '…', 'question': '…'}
#----------------------------------------------------------------------
import asyncio
import os
import subprocess

from da_core import file_stamp
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

from .saved_files import SavedFileError

__all__ = ["picture_routes", "read_picture", "redraw_question"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
PNG_HEAD = b"\x89PNG\r\n\x1a\n"               # PNG 파일의 앞 8바이트
MAX_PICTURE_BYTES = 30 * 1024 * 1024
IMAGE_TOOL_NAME = "create_image"


#----------------------------------------------------------------------
# 보여 줄 그림 읽기 => 저장한 그대로일 때만
# -in : file = 저장한 파일 {'path', 'stamp', 'picture', …} -out: data:bytes
#----------------------------------------------------------------------
def read_picture(file:dict)->bytes:
    path = file["path"]
    if not os.path.lexists(path):
        raise SavedFileError("그림 파일이 없습니다. 옮기거나 지웠는지 확인해 주세요")
    is_plain = os.path.isfile(path) and not os.path.islink(path)
    if not is_plain or file_stamp(path) != file["stamp"] or os.path.getsize(path) > MAX_PICTURE_BYTES:
        raise SavedFileError("저장한 뒤 바뀐 파일이라 보여 주지 않습니다. [폴더 열기] 로 확인해 주세요")
    with open(path, "rb") as f:
        data = f.read()
    if not data.startswith(PNG_HEAD):
        raise SavedFileError("그림 파일이 아닙니다")
    return data


#----------------------------------------------------------------------
# 다시 그려 달라는 질문 만들기
# -out: {'shown' = 화면과 기록에 남는 말, 'question' = 모델에 보내는 말}
#----------------------------------------------------------------------
def redraw_question(file:dict)->dict:
    from da_tool_image import DECORATION, next_free_name                # 그림이 있을 때만 불러옴 => 그림 도구를 깔지 않은 곳에서도 웹이 열리게

    picture = file["picture"]
    name = next_free_name(folder=os.path.dirname(file["path"]), name=os.path.basename(file["path"]))
    shown = f'{os.path.basename(file["path"])} 그림을 같은 설명으로 다시 그려 줘'
    question = (f'{shown}. {IMAGE_TOOL_NAME} 를 한 번만 부르고, 아래 값을 글자 하나 바꾸지 말고 그대로 넣어 줘.\n'
                f'asked_kind: {DECORATION}\nfile_name: {name}\ndescription: {picture["description"]}\nprompt_en: {picture["prompt_en"]}\nshape: {picture["shape"]}')
    return {"shown": shown, "question": question}


#----------------------------------------------------------------------
# 주소 세 개 (토큰 · Host 검사는 build_web_app 의 공통 검사가 함)
# - GET  /api/sessions/{s}/files/{n}/picture — PNG
# - POST /api/sessions/{s}/files/{n}/folder  — 저장한 폴더 열기 => 204
# - POST /api/sessions/{s}/files/{n}/again   — 다시 그리기 => 202 {'run', 'question'}
#----------------------------------------------------------------------
def picture_routes(hub)->list[Route]:

    # 이 탭에서 만든 그림 찾기 => 없거나 그림이 아니면 (None, None)
    def find(request:Request)->tuple:
        tab = hub.tabs.get(request.path_params["session"])
        number = request.path_params["number"]
        if tab is None or not 1 <= number <= len(tab.saved) or tab.saved[number - 1].get("picture") is None:
            return None, None
        return tab, tab.saved[number - 1]

    def not_found()->JSONResponse:
        return JSONResponse({"error": "이 대화에서 만든 그림이 아닙니다"}, status_code=404)

    async def show(request:Request):
        _, file = find(request)
        if file is None:
            return not_found()
        try:
            data = await asyncio.to_thread(read_picture, file)
        except SavedFileError as e:
            return JSONResponse({"error": str(e)}, status_code=409)
        except OSError:
            return JSONResponse({"error": "그림 파일을 읽지 못했습니다"}, status_code=409)
        return Response(data, media_type="image/png", headers={"cache-control": "no-store"})

    async def open_folder(request:Request):
        _, file = find(request)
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

    async def draw_again(request:Request):
        tab, file = find(request)
        if file is None:
            return not_found()
        ask = redraw_question(file)
        run_id, error = hub.start_ask(tab=tab, question=ask["shown"], full_question=ask["question"])
        if error != "":
            return JSONResponse({"error": error}, status_code=409)
        return JSONResponse({"run": run_id, "question": ask["shown"]}, status_code=202)

    base = "/api/sessions/{session}/files/{number:int}"
    return [Route(base + "/picture", show, methods=["GET"]), Route(base + "/folder", open_folder, methods=["POST"]),
            Route(base + "/again", draw_again, methods=["POST"])]
