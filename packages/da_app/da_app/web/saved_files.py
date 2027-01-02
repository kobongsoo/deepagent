#----------------------------------------------------------------------
# 저장한 문서 열기 · 미리보기 (DA-010 FR-026)
# - 답 아래에 문서 이름과 [열기] · [미리보기] 를 두려고, 이 대화에서 저장한 파일을 번호로 기억함
# - 화면은 번호만 보냄 => 화면이 보낸 경로를 여는 길이 없음
# - 열기는 이 컴퓨터의 기본 프로그램(워드 · 한글)으로. 웹 화면이 이 컴퓨터에서만 열리므로 여는 사람과 저장한 사람이 같음
#
# 호출 예시
# files = SavedFiles(parser=app.parser)
# rows = files.remember(tab=tab, saved=result.saved_files)      # [{'number': 1, 'name': '안내.docx', 'folder': '/…'}]
# shown = await files.preview(tab.saved[0])                     # {'name', 'folder', 'text', 'note', 'is_cut', 'pages'} (pages = 실제 생김새)
#----------------------------------------------------------------------
import asyncio
import os
import subprocess
from collections.abc import Callable

from da_core import PortError, file_stamp
from da_tool_document.form_look import LOOK_EXTENSIONS, draw_form          # [bong][2027-01-01] 실제 파일의 생김새 (FR-028)
from da_tool_document.office_parts import ContentError
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

from .recipe_desk import open_with_app

__all__ = ["SavedFiles", "SavedFileError", "saved_file_routes"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
OPEN_EXTENSIONS = [".docx", ".hwpx", ".xlsx", ".pptx", ".md", ".txt", ".html"]        # 저장 도구가 만드는 형식만 엶
MAX_SHOWN_CHARS = 50_000                      # 미리보기는 여기까지만
READ_TIMEOUT_SEC = 60


# 사용자에게 그대로 보일 까닭
class SavedFileError(Exception):
    pass


class SavedFiles:

    #------------------------------------------------------------------
    # -in : parser = 문서 파서 (read_text 를 씀, 없으면 실제 파일은 읽지 않음)
    # -option : opener = 파일을 여는 함수 (시험에서 바꿔 넣음)
    #------------------------------------------------------------------
    def __init__(self, parser=None, opener:Callable[[str], None]=open_with_app):
        self.parser = parser
        self.opener = opener

    #------------------------------------------------------------------
    # 이번 답에서 저장한 파일을 탭에 기억
    # -in : saved = [{'path', 'text', 'stamp'}] (text = 저장한 글, 양식을 채운 파일이면 '')
    # -out: rows:list[dict] = 화면에 보낼 값 (번호는 탭 안에서 1부터 이어짐)
    #------------------------------------------------------------------
    def remember(self, tab, saved:list[dict])->list[dict]:
        rows:list = []
        for file in saved:
            tab.saved.append(file)
            row = {"number": len(tab.saved), "name": os.path.basename(file["path"]), "folder": os.path.dirname(file["path"])}
            if file.get("picture") is not None:         # [bong][2027-01-01] 만든 그림 => 화면이 그림으로 보임 (DA-045 US3)
                row["is_picture"] = True
            if file.get("audio") is not None:           # [bong][2027-01-02] 만든 음성 => 화면에서 바로 들음 (DA-049 US4)
                row["audio_sec"] = file["audio"]["seconds"]
            rows.append(row)
        return rows

    # 열어도 되는 파일인지 => 저장한 뒤 지웠거나 다른 것(바로가기)으로 바뀌었으면 거절
    def _checked_path(self, file:dict)->str:
        path = file["path"]
        if not os.path.lexists(path):
            raise SavedFileError("파일이 없습니다. 옮기거나 지웠는지 확인해 주세요")
        is_plain = os.path.isfile(path) and not os.path.islink(path)
        if not is_plain or os.path.splitext(path)[1].lower() not in OPEN_EXTENSIONS:
            raise SavedFileError("열 수 없는 파일입니다")
        return path

    # 기본 프로그램으로 열기
    async def open(self, file:dict):
        path = self._checked_path(file)
        try:
            await asyncio.to_thread(self.opener, path)
        except (OSError, subprocess.SubprocessError):
            raise SavedFileError(f'파일을 열 프로그램을 찾지 못했습니다. 직접 열어 주세요: {path}') from None

    #------------------------------------------------------------------
    # 화면에 보일 글 => 저장한 글을 그대로 씀 (승인할 때 본 모양과 같음)
    # - 양식을 채운 파일 · 저장한 뒤 고친 파일은 저장한 글과 다르므로 실제 파일을 읽음
    #------------------------------------------------------------------
    # - [bong][2027-01-01] 파워포인트 · 워드 · 한글은 실제 파일의 생김새를 함께 보냄 (FR-028). 그리지 못하면 글만
    async def preview(self, file:dict)->dict:
        path = self._checked_path(file)
        if os.path.splitext(path)[1].lower() in LOOK_EXTENSIONS:
            try:
                look = await asyncio.to_thread(draw_form, path=path, is_form=False)
                return {"name": os.path.basename(path), "folder": os.path.dirname(path), "text": "", "note": "", "is_cut": look["is_cut"], "pages": look["pages"]}
            except ContentError:
                pass
        text, note = file["text"], "글꼴 · 색 · 쪽 나눔은 실제 파일과 다릅니다."
        is_changed = file_stamp(path) != file["stamp"]
        if text == "" or is_changed:
            if self.parser is None:
                raise SavedFileError("미리보기를 만들 수 없습니다. [열기] 로 봐 주세요")
            try:
                text = (await self.parser.read_text(path=path, timeout_sec=READ_TIMEOUT_SEC, max_ocr_pages=0)).text
            except PortError:
                raise SavedFileError("파일을 읽지 못했습니다. [열기] 로 봐 주세요") from None
            note = "지금 파일에서 글만 읽은 것이라 제목 크기 · 순서가 다를 수 있습니다. 정확한 모양은 [열기] 로 보세요."
        return {"name": os.path.basename(path), "folder": os.path.dirname(path), "text": text[:MAX_SHOWN_CHARS],
                "note": note, "is_cut": len(text) > MAX_SHOWN_CHARS, "pages": []}


#----------------------------------------------------------------------
# 주소 두 개 (토큰 · Host 검사는 build_web_app 의 공통 검사가 함)
# - GET  /api/sessions/{s}/files/{n}      — 미리보기
# - POST /api/sessions/{s}/files/{n}/open — 기본 프로그램으로 열기 => 204
#----------------------------------------------------------------------
def saved_file_routes(hub)->list[Route]:

    # 이 탭에서 저장한 파일 찾기 => 없으면 None
    def find(request:Request)->dict | None:
        tab = hub.tabs.get(request.path_params["session"])
        number = request.path_params["number"]
        if tab is None or not 1 <= number <= len(tab.saved):
            return None
        return tab.saved[number - 1]

    async def show(request:Request):
        file = find(request)
        if file is None:
            return JSONResponse({"error": "이 대화에서 저장한 문서가 아닙니다"}, status_code=404)
        try:
            return JSONResponse(await hub.saved_files.preview(file))
        except SavedFileError as e:
            return JSONResponse({"error": str(e)}, status_code=409)

    async def open_file(request:Request):
        file = find(request)
        if file is None:
            return JSONResponse({"error": "이 대화에서 저장한 문서가 아닙니다"}, status_code=404)
        try:
            await hub.saved_files.open(file)
        except SavedFileError as e:
            return JSONResponse({"error": str(e)}, status_code=409)
        return Response(status_code=204)

    base = "/api/sessions/{session}/files/{number:int}"
    return [Route(base, show, methods=["GET"]), Route(base + "/open", open_file, methods=["POST"])]
