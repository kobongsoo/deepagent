#----------------------------------------------------------------------
# 웹 화면 [찾기] · [색인] 탭의 HTTP 길 (DA-024) — 하는 일은 desk.py 에
# - 토큰 · Host 검사는 server.py 의 GuardMiddleware 가 먼저 한다. /play/<표> 만 토큰 대신 표로 연다
#----------------------------------------------------------------------

#--------------------------------------------------------------------------------
# 호출 예시
# routes = media_routes(desk=desk, read_json=_read_json)       # Starlette Route 목록
#--------------------------------------------------------------------------------
import functools
from urllib.parse import unquote

from starlette.requests import ClientDisconnect, Request
from starlette.responses import FileResponse, JSONResponse, Response
from starlette.routing import Route

from .desk import DeskError
from .uploads import UploadError

__all__ = ["PLAY_PREFIX", "media_routes"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
PLAY_PREFIX = "/play/"                  # 이 길만 토큰 없이 (표가 토큰을 대신함)
FILE_NAME_HEADER = "x-file-name"        # 올리는 파일의 이름 (주소에 적으면 기록에 남을 수 있어 머리로, %EC.. 모양)


#----------------------------------------------------------------------
# 길 목록 만들기
# -in : desk = MediaDesk, read_json = 요청 본문을 읽는 함수 (server.py 의 것, 64KB 상한)
#----------------------------------------------------------------------
def media_routes(desk, read_json)->list[Route]:

    # 오류를 화면에 보일 글로 바꾸기 (모든 길에 씌움)
    def guarded(handler):
        @functools.wraps(handler)
        async def run(request:Request):
            try:
                return await handler(request)
            except (DeskError, UploadError) as e:
                return JSONResponse({"error": str(e)}, status_code=e.status)
        return run

    # 본문 JSON 을 읽어 칸의 종류까지 확인 -in : fields = {'query': (str, '')} = 칸 이름 → (종류, 없을 때의 값)
    async def read_fields(request:Request, fields:dict)->dict:
        body, error = await read_json(request)
        if error:
            raise DeskError(error)
        values:dict = {}
        for name, (kind, default) in fields.items():
            value = body.get(name, default)
            is_bool_as_number = kind is int and isinstance(value, bool)
            if not isinstance(value, kind) or is_bool_as_number:
                raise DeskError(f'{name} 값이 잘못됐습니다')
            values[name] = value
        return values

    async def status(request:Request):
        return JSONResponse(await desk.status())

    # POST /api/search — {'query', 'doc_id'(이 파일 안에서만), 'top_k'}
    async def search(request:Request):
        values = await read_fields(request, {"query": (str, ""), "doc_id": (str, ""), "top_k": (int, 5)})
        return JSONResponse(await desk.search(**values))

    # POST /api/search/file — {'file_id'} 또는 {'doc_id'}
    async def search_file(request:Request):
        values = await read_fields(request, {"file_id": (str, ""), "doc_id": (str, ""), "top_k": (int, 5)})
        if (values["file_id"] == "") == (values["doc_id"] == ""):
            raise DeskError("file_id 와 doc_id 가운데 하나만 있어야 합니다")
        return JSONResponse(await desk.search_by_file(**values))

    async def preview(request:Request):
        return Response(await desk.preview(request.path_params["media_id"]), media_type="image/jpeg")

    # [bong][2026-12-29] GET /api/search/pictures?doc_id=d_…&doc_id=d_… — 답의 근거 가운데 도면 · 사진의 그림 번호들 (FR-025)
    async def pictures(request:Request):
        # [bong][2026-12-29] at = 문서와 같은 차례의 시간. 비면 첫 장면 (FR-027)
        times:list = []
        for at_text in request.query_params.getlist("at")[:50]:
            is_time = at_text.isascii() and at_text.isdigit() and len(at_text) <= 10
            times.append(int(at_text) if is_time else None)
        return JSONResponse({"documents": await desk.pictures(request.query_params.getlist("doc_id")[:50], times=times)})

    # [bong][2026-12-29] GET /api/search/scene?doc_id=d_…&at_ms=38000 — 동영상의 그 시간 장면 (FR-026)
    async def scene(request:Request):
        at_text = request.query_params.get("at_ms", "")
        if not at_text.isascii() or not at_text.isdigit() or len(at_text) > 10:
            raise DeskError("at_ms 는 0 이상의 정수여야 합니다")
        return JSONResponse(await desk.scene(doc_id=request.query_params.get("doc_id", ""), at_ms=int(at_text)))

    async def documents(request:Request):
        return JSONResponse({"documents": await desk.documents()})

    async def remove(request:Request):
        values = await read_fields(request, {"doc_id": (str, "")})
        return JSONResponse(await desk.remove(**values))

    # [bong][2026-12-28] GET /api/index/parse?doc_id=d_…&offset=0&limit=50 — 파서가 어떻게 읽고 잘랐는지 (DA-032)
    async def parse_view(request:Request):
        numbers:dict = {}
        for name, default in [("offset", "0"), ("limit", "50")]:
            text = request.query_params.get(name, default)
            if not (text.isascii() and text.isdecimal() and len(text) <= 9):
                raise DeskError(f'{name} 값이 잘못됐습니다')
            numbers[name] = int(text)
        return JSONResponse(await desk.parse_view(doc_id=request.query_params.get("doc_id", ""), **numbers))

    # [bong][2026-12-28] POST /api/index/parse/issue — {'doc_id', 'chunk_no', 'kind', 'note'} => 문제 있음 적기 (DA-032)
    async def parse_issue(request:Request):
        values = await read_fields(request, {"doc_id": (str, ""), "chunk_no": (int, -1), "kind": (str, ""), "note": (str, "")})
        return JSONResponse(await desk.mark_parse_issue(**values))

    # GET /api/index/folders?path=… — 허락한 폴더 안의 폴더들
    async def folders(request:Request):
        return JSONResponse(await desk.folders(request.query_params.get("path", "")))

    # [bong][2026-12-29] POST /api/index/pick — 이 컴퓨터에 폴더 선택 창을 띄움. 경로는 받지 않음 (FR-023)
    async def pick(request:Request):
        return JSONResponse(await desk.pick())

    # [bong][2026-12-29] POST /api/index/unpick — {'path'} => 고른 폴더를 목록에서 뺌
    async def unpick(request:Request):
        return JSONResponse(await desk.unpick(**await read_fields(request, {"path": (str, "")})))

    # POST /api/index/start — {'path', 'confirmed', 'force'} => 202 작업 또는 200 {'confirm': 파일 수}
    async def start(request:Request):
        values = await read_fields(request, {"path": (str, ""), "confirmed": (bool, False), "force": (bool, False)})
        answer = await desk.start_index(path=values["path"], is_confirmed=values["confirmed"], force=values["force"])
        return JSONResponse(answer, status_code=202 if "job" in answer else 200)

    async def stop(request:Request):
        desk.check_on()
        desk.stop_index()
        return Response(status_code=204)

    async def job(request:Request):
        desk.check_on()
        return JSONResponse({"job": desk.job})

    # POST /api/uploads — 본문 = 파일 그대로 (여기만 64KB 상한이 없음. 상한은 [web.search].upload_max_mb)
    async def upload(request:Request):
        name = unquote(request.headers.get(FILE_NAME_HEADER, ""))
        length = request.headers.get("content-length", "")
        size_hint = int(length) if length.isdecimal() else 0
        try:
            saved = await desk.receive(chunks=request.stream(), name=name, size_hint=size_hint)
        except ClientDisconnect:                                    # 올리다가 끊음 => 받다 만 파일은 이미 지움
            return Response(status_code=499)
        return JSONResponse(saved, status_code=201)

    # POST /api/uploads/prepare — {'file_id'} => 보관하고 그 안에서 찾을 수 있게 색인
    async def prepare(request:Request):
        values = await read_fields(request, {"file_id": (str, "")})
        return JSONResponse(await desk.prepare_upload(**values), status_code=202)

    # POST /api/uploads/drop — {'file_id'} => 쓰지 않은 파일 지우기
    async def drop(request:Request):
        values = await read_fields(request, {"file_id": (str, "")})
        desk.uploads.drop(values["file_id"])
        return Response(status_code=204)

    async def fetch_start(request:Request):
        values = await read_fields(request, {"url": (str, "")})
        return JSONResponse({"fetch": desk.start_fetch(**values)}, status_code=202)

    async def fetch_state(request:Request):
        desk.check_on()
        return JSONResponse({"fetch": desk.fetch})

    async def fetch_stop(request:Request):
        desk.stop_fetch()
        return Response(status_code=204)

    async def play(request:Request):
        values = await read_fields(request, {"doc_id": (str, "")})
        return JSONResponse(await desk.play(**values))

    # GET /play/<표> — 파일 내주기. 필요한 부분만(Range) 보내는 일은 FileResponse 가 함
    async def play_file(request:Request):
        path, media_type = desk.tickets.open(request.path_params["ticket"])
        return FileResponse(path, media_type=media_type, content_disposition_type="inline")

    return [
        Route("/api/search/status", guarded(status), methods=["GET"]),
        Route("/api/search", guarded(search), methods=["POST"]),
        Route("/api/search/file", guarded(search_file), methods=["POST"]),
        Route("/api/search/pictures", guarded(pictures), methods=["GET"]),              # [bong][2026-12-29] FR-025
        Route("/api/search/scene", guarded(scene), methods=["GET"]),                    # [bong][2026-12-29] FR-026
        Route("/api/search/preview/{media_id:int}", guarded(preview), methods=["GET"]),
        Route("/api/index/documents", guarded(documents), methods=["GET"]),
        Route("/api/index/remove", guarded(remove), methods=["POST"]),
        Route("/api/index/parse", guarded(parse_view), methods=["GET"]),              # [bong][2026-12-28] DA-032
        Route("/api/index/parse/issue", guarded(parse_issue), methods=["POST"]),
        Route("/api/index/folders", guarded(folders), methods=["GET"]),
        Route("/api/index/pick", guarded(pick), methods=["POST"]),                    # [bong][2026-12-29] FR-023
        Route("/api/index/unpick", guarded(unpick), methods=["POST"]),
        Route("/api/index/start", guarded(start), methods=["POST"]),
        Route("/api/index/stop", guarded(stop), methods=["POST"]),
        Route("/api/index/job", guarded(job), methods=["GET"]),
        Route("/api/uploads", guarded(upload), methods=["POST"]),
        Route("/api/uploads/prepare", guarded(prepare), methods=["POST"]),
        Route("/api/uploads/drop", guarded(drop), methods=["POST"]),
        Route("/api/uploads/url", guarded(fetch_start), methods=["POST"]),
        Route("/api/uploads/url", guarded(fetch_state), methods=["GET"]),
        Route("/api/uploads/url/stop", guarded(fetch_stop), methods=["POST"]),
        Route("/api/play", guarded(play), methods=["POST"]),
        Route("/play/{ticket}", guarded(play_file), methods=["GET"]),
    ]
