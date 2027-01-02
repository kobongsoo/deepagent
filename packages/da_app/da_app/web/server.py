#----------------------------------------------------------------------
# 웹 화면 서버 (DA-010) — 이 컴퓨터(127.0.0.1)에서만, 실행마다 새 토큰
# - 설치 : starlette · uvicorn (requirements.txt 에 고정 판)
# - 실행 : deepagent web   (cli.py 가 이 파일의 build_web_app 으로 앱을 만들어 uvicorn 으로 띄움)
# - 지키는 것
#   - 토큰: 화면 주소(?t=…) · API 머리(X-DA-Token)에 맞는 토큰이 없으면 403 (FR-002)
#   - Host: 127.0.0.1 · localhost 가 아니면 403 => 남의 도메인 이름을 이 컴퓨터로 돌리는 공격(DNS 리바인딩) 막기
#   - 화면 글은 모두 글자로 넣는다(app.js 가 textContent 만 씀, FR-007). 외부 주소는 부르지 않는다(FR-008)
# - 출처 : https://www.starlette.io/ (Starlette 1.10)
#----------------------------------------------------------------------

#--------------------------------------------------------------------------------
# 호출 예시
# web_app = build_web_app(hub=hub, token='abc', read_evidence=read_evidence)
# uvicorn.Server(uvicorn.Config(web_app, host='127.0.0.1', port=8770)).serve()
#--------------------------------------------------------------------------------
import asyncio
import hmac
import json
import shutil
import os
from typing import Awaitable, Callable

from starlette.applications import Starlette          # pip install starlette==1.10.0
from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse, Response, StreamingResponse
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

from da_agent.attachment import MAX_ATTACHMENTS         # [bong][2027-01-01] DA-010 US6
from da_agent.cited_pieces import nearest_pieces        # [bong][2027-01-01] DA-010 FR-039

from ..recipes import RecipeError                    # [bong][2026-12-24] DA-013 2단계
from .care import care_routes                          # [bong][2027-01-02] DA-050
from .schedule import REPORT_PREFIX, schedule_routes   # [bong][2027-01-02] DA-051
from .compare import compare_routes                    # [bong][2026-12-25] DA-027
from .attachments import attachment_routes, MAX_PICTURES        # [bong][2026-12-31] DA-010 US4
from .uploads import UploadError
from .run_template import run_template_routes           # [bong][2026-12-31] DA-044 US8
from .recipe_desk import recipe_routes                 # [bong][2026-12-31] DA-044
from .media_routes import PLAY_PREFIX, media_routes   # [bong][2026-12-24] DA-024
from .audios import audio_routes                  # [bong][2027-01-02] 만든 음성 듣기 (DA-049 US4)
from .pictures import picture_routes              # [bong][2027-01-01] 만든 그림 보기 (DA-045 US3)
from .saved_files import saved_file_routes        # [bong][2027-01-01] DA-010 FR-026
from .session import WebHub
from .recordings import recording_routes               # [bong][2027-01-01] DA-047
from .voice import voice_routes                       # [bong][2027-01-01] DA-010 US5

__all__ = ["STATIC_DIR", "TOKEN_HEADER", "GuardMiddleware", "build_web_app", "is_allowed_host"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
STATIC_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")     # 화면 파일 (빌드 없음)
ALLOWED_HOST_NAMES = ["127.0.0.1", "localhost"]          # Host 머리에 올 수 있는 이름 (포트는 뗌)
TOKEN_HEADER = "x-da-token"                              # API 를 부를 때 토큰을 넣는 머리
PING_SEC = 15                                            # SSE 연결이 살아 있는지 이만큼(초)마다 빈 줄을 보냄
WAIT_SEC = 0.5                                           # 이벤트를 기다리다 이만큼(초)마다 서버를 끄는 중인지 봄
MAX_NEAR_CHARS = 2000                                    # [bong][2027-01-01] 조각과 견줄 문장의 글자 수 (FR-039)
MAX_BODY_BYTES = 64 * 1024                               # 요청 본문 상한 (질문 · 결정만 받으므로 작게)
# 화면이 이 서버 말고 다른 곳을 부르지 못하게 (외부 CDN · 추적 없음, FR-008)
# [bong][2027-01-02] media-src blob: => 만든 음성을 답 아래에서 들으려고 (DA-049 US4). 없으면 재생 줄이 0:00 으로 막힘
# [bong][2026-12-24] img-src 에 blob: => 미리보기 그림을 토큰 머리로 받아 붙이려고 (DA-024). 화면 코드가 스스로 만든 것만 가리킴
SECURITY_HEADERS = {
    "content-security-policy": "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data: blob:; media-src blob:; "
                               "connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'",
    "x-content-type-options": "nosniff",
    "referrer-policy": "no-referrer",                    # 주소에 든 토큰이 다른 곳으로 새지 않게
    "cache-control": "no-store",
    "x-frame-options": "DENY",
}


#######################################################################################################
# 토큰 · Host 검사 (모든 요청 앞에서)
#######################################################################################################
class GuardMiddleware:

    # -in : app = 안쪽 ASGI 앱, token = 이번 실행의 토큰
    def __init__(self, app, token:str):
        assert token, f'token is empty'
        self.app = app
        self.token = token

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":                     # lifespan 등은 그대로
            await self.app(scope, receive, send)
            return
        request = Request(scope)
        # 1) Host 검사 => 화면 파일(static)도 포함
        if not is_allowed_host(request.headers.get("host", "")):
            await _forbidden(scope, receive, send, "허용하지 않은 Host")
            return
        # 2) 토큰 검사 => 화면 파일(app.js · app.css)은 코드뿐이라 토큰 없이 줌 (<script src> 에는 머리를 못 붙임)
        is_static = scope["path"].startswith("/static/")
        # [bong][2026-12-24] 재생 주소는 토큰 대신 파일 하나용 표로 엶 (<video> 에는 머리를 못 붙이고, 주소에 토큰을 적지 않으려고. DA-024 FR-012)
        is_play = scope["path"].startswith(PLAY_PREFIX) and scope["method"] == "GET"
        # [bong][2027-01-02] 보고서도 파일마다의 표로 엶. 그 표 없이는 404 (DA-051)
        is_report = scope["path"].startswith(REPORT_PREFIX) and scope["method"] == "GET"
        if not is_static and not is_play and not is_report and not self._has_token(request):
            await _forbidden(scope, receive, send, "토큰이 없거나 맞지 않습니다")
            return
        # 3) 응답마다 보안 머리 붙이기
        async def send_with_headers(message):
            if message["type"] == "http.response.start":
                headers = list(message.get("headers", []))
                own = {name.decode().lower() for name, _ in headers} if is_report else set()       # [bong][2027-01-02] 보고서는 더 좁은 제 규칙을 씀 (DA-051)
                for name, value in SECURITY_HEADERS.items():
                    if name not in own:
                        headers.append((name.encode(), value.encode()))
                message["headers"] = headers
            await send(message)
        await self.app(scope, receive, send_with_headers)

    # 토큰이 맞는지 (같은 길이 비교로 시간 차이가 나지 않게 hmac.compare_digest)
    def _has_token(self, request:Request)->bool:
        given = request.headers.get(TOKEN_HEADER, "") or request.query_params.get("t", "")
        return hmac.compare_digest(given.encode(), self.token.encode())


#----------------------------------------------------------------------
# Host 머리가 이 컴퓨터를 가리키는지
# -in : host = '127.0.0.1:8770' | 'localhost:8770' | 'evil.example:8770'
# -out: ok:bool
#----------------------------------------------------------------------
def is_allowed_host(host:str)->bool:
    name = host.strip().lower()
    if ":" in name:
        name = name.rsplit(":", 1)[0]                   # 포트 떼기
    return name in ALLOWED_HOST_NAMES


async def _forbidden(scope, receive, send, text:str):
    response = JSONResponse({"error": text}, status_code=403, headers=SECURITY_HEADERS)
    await response(scope, receive, send)


#----------------------------------------------------------------------
# 웹 앱 만들기
# -in : hub = WebHub, token = 이번 실행의 토큰
# -in : read_evidence = 근거 하나(dict) → 화면에 보일 값(dict) 을 돌려주는 코루틴 함수
# [bong][2026-12-24] -option : desk = MediaDesk (찾기 · 색인 탭, DA-024). None 이면 그 길을 만들지 않음 => 화면은 탭을 숨김
# [bong][2026-12-25] -option : compare_desk = CompareDesk (비교 탭, DA-027). None 이면 탭을 숨김
# [bong][2026-12-31] -option : recipe_desk = RecipeDesk (레시피 탭, DA-044). None 이면 탭을 숨김
# [bong][2026-12-31] -option : run_templates = RunTemplates (레시피를 쓸 때 붙이는 템플릿, US8)
# [bong][2026-12-31] -option : attachments = Attachments (채팅에 붙인 파일, DA-010 US4)
# [bong][2027-01-01] -option : voice = Voice (말로 입력하기, DA-010 US5). None 이면 마이크 버튼을 숨김
# -out: ASGI 앱 (GuardMiddleware 로 감싼 Starlette)
#----------------------------------------------------------------------
def build_web_app(hub:WebHub, token:str, read_evidence:Callable[[dict], Awaitable[dict]], desk=None, compare_desk=None, recipe_desk=None, run_templates=None, attachments=None, voice=None, care_desk=None, schedule_page=None):      # [bong][2027-01-02] care_desk = CareDesk (챙김 탭, DA-050), schedule_page = SchedulePage (예약 탭, DA-051). None 이면 탭을 숨김

    #------------------------------------------------------------------
    # GET / — 화면
    #------------------------------------------------------------------
    async def index(request:Request):
        return FileResponse(os.path.join(STATIC_DIR, "index.html"), media_type="text/html; charset=utf-8")

    #------------------------------------------------------------------
    # POST /api/sessions — 탭 대화 만들기 => {'session': 's_…'}
    #------------------------------------------------------------------
    async def new_session(request:Request):
        tab = hub.new_tab()
        return JSONResponse({"session": tab.tab_id})

    #------------------------------------------------------------------
    # [bong][2026-12-23] DELETE /api/sessions/{s} — [새 대화]를 누른 뒤 앞 대화 버리기 (DA-019) => 204
    #------------------------------------------------------------------
    async def drop_session(request:Request):
        tab = hub.tabs.get(request.path_params["session"])
        if tab is None:
            return JSONResponse({"error": "대화가 없습니다"}, status_code=404)
        await hub.drop_tab(tab)
        return Response(status_code=204)

    #------------------------------------------------------------------
    # POST /api/sessions/{s}/ask — 질문 {'question': '…'} => 202 {'run': 'r_…'}
    # [bong][2026-12-24] {'question': '덧붙일 말', 'recipe': '규정근거확인'} 이면 그 레시피로 (DA-013)
    #------------------------------------------------------------------
    async def ask(request:Request):
        tab = hub.tabs.get(request.path_params["session"])
        if tab is None:
            return JSONResponse({"error": "대화가 없습니다. 화면을 새로 고쳐 주세요"}, status_code=404)
        body, error = await _read_json(request)
        if error:
            return JSONResponse({"error": error}, status_code=400)
        question = body.get("question", "")
        if not isinstance(question, str):
            return JSONResponse({"error": "question 은 글이어야 합니다"}, status_code=400)
        recipe_name = body.get("recipe", "")
        if not isinstance(recipe_name, str):
            return JSONResponse({"error": "recipe 는 글이어야 합니다"}, status_code=400)
        # [bong][2026-12-31] '…레시피 만들어줘' => 바로 답하지 않고 [레시피] 탭으로 갈지 물음 (DA-044). plain = 그냥 질문으로 보냄
        is_asked = recipe_name == "" and body.get("plain") is not True
        if is_asked and recipe_desk is not None and recipe_desk.is_make_request(question):
            return JSONResponse({"suggest": "recipe"})
        # [bong][2026-12-31] {'attachments': ['t_…']} 이면 그 파일들의 내용도 근거로 (DA-010 US4). [bong][2027-01-01] 여럿 (US6)
        options:dict = {}
        file_keys = body.get("attachments", [])
        if not isinstance(file_keys, list) or any(not isinstance(key, str) for key in file_keys) or (len(file_keys) > 0 and attachments is None):
            return JSONResponse({"error": "파일을 붙일 수 없습니다"}, status_code=400)
        if len(file_keys) > MAX_ATTACHMENTS:
            return JSONResponse({"error": f'파일은 {MAX_ATTACHMENTS}개까지 붙일 수 있습니다'}, status_code=400)
        if len(file_keys) > 0:
            try:
                options["files"] = [attachments.get(key) for key in file_keys]
            except UploadError as e:
                return JSONResponse({"error": str(e)}, status_code=e.status)
        # [bong][2026-12-31] {'pictures': ['p_…']} 이면 파워포인트에 넣을 수 있는 그림 (DA-009 US8)
        picture_keys = body.get("pictures", [])
        if not isinstance(picture_keys, list) or any(not isinstance(key, str) for key in picture_keys) or len(picture_keys) > MAX_PICTURES or (len(picture_keys) > 0 and attachments is None):
            return JSONResponse({"error": "그림을 붙일 수 없습니다"}, status_code=400)
        if len(picture_keys) > 0:
            try:
                options["pictures"] = attachments.pictures_of(picture_keys)
            except UploadError as e:
                return JSONResponse({"error": str(e)}, status_code=e.status)
        # [bong][2026-12-31] {'template': 't_…'} 이면 채팅에서 붙인 템플릿으로 (DA-044 US8)
        template_key = body.get("template", "")
        if not isinstance(template_key, str):
            return JSONResponse({"error": "template 은 글이어야 합니다"}, status_code=400)
        if template_key != "":
            if recipe_name == "" or run_templates is None:
                return JSONResponse({"error": "템플릿은 레시피를 골랐을 때만 붙일 수 있습니다"}, status_code=400)
            try:
                options["template"] = run_templates.take(template_key)
            except RecipeError as e:
                return JSONResponse({"error": str(e)}, status_code=400)
        run_id, error = hub.start_ask(tab=tab, question=question, recipe_name=recipe_name, **options)
        if error and "template" in options:
            shutil.rmtree(options["template"][1], ignore_errors=True)
        if error:
            status_code = 409 if tab.is_busy() else 400   # 409 = 앞 질문에 답하는 중
            return JSONResponse({"error": error}, status_code=status_code)
        return JSONResponse({"run": run_id}, status_code=202)

    #------------------------------------------------------------------
    # [bong][2026-12-24] GET /api/recipes — 고를 수 있는 레시피 => {'recipes': [...], 'error': ''} (DA-013 2단계)
    #------------------------------------------------------------------
    async def recipes(request:Request):
        if hub.recipes is None:
            return JSONResponse({"recipes": [], "error": ""})
        try:
            return JSONResponse({"recipes": hub.recipes.rows(), "error": ""})
        except (RecipeError, OSError) as e:             # [recipes] 설정이 틀렸거나 폴더를 못 엶 => 보통 질문은 그대로 됨
            return JSONResponse({"recipes": [], "error": str(e)})

    #------------------------------------------------------------------
    # GET /api/sessions/{s}/events — SSE (진행 알림 · 승인 요청 · 답)
    # => 연결이 끊기면(탭을 닫음) 기다리던 승인은 거절 (FR-004)
    #------------------------------------------------------------------
    async def events(request:Request):
        tab = hub.tabs.get(request.path_params["session"])
        if tab is None:
            return JSONResponse({"error": "대화가 없습니다"}, status_code=404)

        async def stream():
            try:
                yield "retry: 3000\n\n"                 # 끊기면 3초 뒤 다시 붙음 (브라우저 EventSource 규칙)
                idle_sec = 0.0                          # 마지막으로 보낸 뒤 지난 시간
                while not hub.closing:                  # 서버를 끄면 연결을 닫음
                    try:
                        event = await asyncio.wait_for(tab.events.get(), timeout=WAIT_SEC)
                    except TimeoutError:
                        idle_sec += WAIT_SEC
                        if idle_sec >= PING_SEC:
                            idle_sec = 0.0
                            yield ": ping\n\n"          # 주석 줄 => 화면은 무시, 끊김 확인용
                        continue
                    idle_sec = 0.0
                    data = json.dumps(event["data"], ensure_ascii=False)
                    yield f'id: {event["id"]}\nevent: {event["kind"]}\ndata: {data}\n\n'
            finally:
                hub.on_disconnect(tab)
        return StreamingResponse(stream(), media_type="text/event-stream", headers={"x-accel-buffering": "no"})

    #------------------------------------------------------------------
    # POST /api/sessions/{s}/stop — 지금 질문 멈춤 (FR-009)
    #------------------------------------------------------------------
    async def stop(request:Request):
        tab = hub.tabs.get(request.path_params["session"])
        if tab is None:
            return JSONResponse({"error": "대화가 없습니다"}, status_code=404)
        hub.press_stop(tab)                             # [bong][2027-01-02] 훑는 중이면 그때까지의 결과를 보임 (DA-053)
        return Response(status_code=204)

    #------------------------------------------------------------------
    # POST /api/approvals/{id} — {'decision': 'approve' | 'reject'} => 204, 없거나 끝났으면 410
    #------------------------------------------------------------------
    async def decide(request:Request):
        body, error = await _read_json(request)
        if error:
            return JSONResponse({"error": error}, status_code=400)
        state = hub.decide(approval_id=request.path_params["approval"], decision=str(body.get("decision", "")), mask_id=str(body.get("mask_id", "")))
        if state == "bad":
            return JSONResponse({"error": "decision 은 approve · approve_masked(mask_id 필요) · reject"}, status_code=400)
        if state == "gone":
            return JSONResponse({"error": "이미 끝났거나 시간이 지난 승인 요청입니다"}, status_code=410)
        return Response(status_code=204)

    #------------------------------------------------------------------
    # [bong][2027-01-01] POST /api/approvals/{id}/mask — 개인정보를 가린 초안과 앞뒤 등급 (DA-048)
    # -in : {'types': ['phone']} (없으면 찾은 것 모두) => 고른 종류로 가릴 것이 없으면 400, 끝난 요청이면 410
    #------------------------------------------------------------------
    async def mask_draft(request:Request):
        body, error = await _read_json(request)
        if error:
            return JSONResponse({"error": error}, status_code=400)
        types = body.get("types")
        is_list = isinstance(types, list) and all(isinstance(name, str) for name in types)
        if types is not None and not is_list:
            return JSONResponse({"error": "types 는 글의 목록이어야 합니다"}, status_code=400)
        data, state = await hub.make_masked(approval_id=request.path_params["approval"], types=types)
        if state == "empty":
            return JSONResponse({"error": "가릴 종류를 하나 이상 골라 주세요"}, status_code=400)
        if state == "gone":
            return JSONResponse({"error": "이미 끝났거나 시간이 지난 승인 요청입니다"}, status_code=410)
        return JSONResponse(data)

    #------------------------------------------------------------------
    # [bong][2026-12-25] POST /api/sessions/{s}/form/{id} — 화면 레시피의 물음에 답 {'answer': '2'} => 204, 끝난 물음이면 410 (DA-026)
    #------------------------------------------------------------------
    async def answer_form(request:Request):
        tab = hub.tabs.get(request.path_params["session"])
        if tab is None:
            return JSONResponse({"error": "대화가 없습니다"}, status_code=404)
        body, error = await _read_json(request)
        if error:
            return JSONResponse({"error": error}, status_code=400)
        state = hub.answer_form(tab=tab, question_id=request.path_params["question"], answer=body.get("answer"))
        if state == "bad":
            return JSONResponse({"error": "답은 한 줄 글이어야 합니다 (500자까지)"}, status_code=400)
        if state == "gone":
            return JSONResponse({"error": "이미 끝난 물음입니다"}, status_code=410)
        return Response(status_code=204)

    #------------------------------------------------------------------
    # GET /api/sessions/{s}/evidence/{doc_id}?run=… — 근거 보기 (이 탭의 답에 나온 근거만, FR-006)
    # [bong][2027-01-01] run = 누른 답의 번호 => 그 답이 본 조각을 보임 (FR-024)
    #------------------------------------------------------------------
    async def evidence(request:Request):
        tab = hub.tabs.get(request.path_params["session"])
        if tab is None:
            return JSONResponse({"error": "대화가 없습니다"}, status_code=404)
        doc_id = request.path_params["doc_id"]
        known = tab.evidence.get(doc_id)
        if known is None:
            return JSONResponse({"error": "이 대화의 답에 나온 근거가 아닙니다"}, status_code=404)
        pieces = tab.pieces.get((request.query_params.get("run", ""), doc_id), [])
        return JSONResponse(await _show_evidence(tab=tab, known=known, pieces=pieces))

    # 근거 하나 → 화면에 보일 값 -in : known = 근거 값, pieces = 보일 조각들 (없으면 [])
    async def _show_evidence(tab, known:dict, pieces:list[dict])->dict:
        shown = await read_evidence({**known, "pieces": pieces} if len(pieces) > 0 else known)
        attachment = tab.attached.get(known["doc_id"])
        if attachment is not None:                      # [bong][2026-12-31] 이 대화에 붙인 파일 (DA-010 US4)
            if len(pieces) > 0:                         # [bong][2027-01-01] 늘 앞부분이 아니라 본 조각을 (FR-039)
                shown.update(pieces=[{name: piece[name] for name in ["section_path", "page", "text"]} for piece in pieces], note="이 대화에 붙인 파일입니다.")
            else:
                shown.update(text="\n".join(attachment.pieces[:2]), note="이 대화에 붙인 파일입니다. 앞부분만 보입니다.")
        return shown

    #------------------------------------------------------------------
    # [bong][2027-01-01] POST /api/sessions/{s}/drafts/{승인 id}/evidence — 저장할 글의 근거 보기 (FR-039)
    # -in : {'doc_id': 'f_…', 'near': '번호 앞의 문장'} => 문장은 글이라 주소에 적지 않고 본문으로 받음
    #------------------------------------------------------------------
    async def draft_evidence(request:Request):
        body, error = await _read_json(request)
        if error:
            return JSONResponse({"error": error}, status_code=400)
        doc_id, near = body.get("doc_id"), body.get("near")
        if not isinstance(doc_id, str) or not isinstance(near, str):
            return JSONResponse({"error": "doc_id 와 near 는 글이어야 합니다"}, status_code=400)
        tab = hub.tabs.get(request.path_params["session"])
        draft = tab.drafts.get(request.path_params["approval"]) if tab is not None else None
        known = draft["known"].get(doc_id) if draft is not None else None
        if known is None:
            return JSONResponse({"error": "이 대화에서 본 문서가 아닙니다. 번호가 틀렸을 수 있으니 이 문장은 직접 확인해 주세요"}, status_code=404)
        pieces, is_close = nearest_pieces(near=near[:MAX_NEAR_CHARS], doc_id=doc_id, found=draft["hits"])
        shown = await _show_evidence(tab=tab, known=known, pieces=pieces)
        if "pieces" in shown and not is_close:
            shown["note"] = "이 문장과 꼭 맞는 조각을 찾지 못해 가장 가까운 조각을 보입니다. 원문에 있는 말인지 확인해 주세요."
        return JSONResponse(shown)

    routes = [
        Route("/", index, methods=["GET"]),
        Route("/api/sessions", new_session, methods=["POST"]),
        Route("/api/sessions/{session}", drop_session, methods=["DELETE"]),
        Route("/api/recipes", recipes, methods=["GET"]),
        Route("/api/sessions/{session}/ask", ask, methods=["POST"]),
        Route("/api/sessions/{session}/events", events, methods=["GET"]),
        Route("/api/sessions/{session}/stop", stop, methods=["POST"]),
        Route("/api/sessions/{session}/evidence/{doc_id}", evidence, methods=["GET"]),
        Route("/api/sessions/{session}/drafts/{approval}/evidence", draft_evidence, methods=["POST"]),      # [bong][2027-01-01] FR-039
        Route("/api/sessions/{session}/form/{question}", answer_form, methods=["POST"]),
        Route("/api/approvals/{approval}", decide, methods=["POST"]),
        Route("/api/approvals/{approval}/mask", mask_draft, methods=["POST"]),      # [bong][2027-01-01] DA-048
        Mount("/static", app=StaticFiles(directory=STATIC_DIR), name="static"),
    ]
    routes += saved_file_routes(hub=hub)                # [bong][2027-01-01] DA-010 FR-026
    routes += audio_routes(hub=hub)                     # [bong][2027-01-02] DA-049 US4
    routes += picture_routes(hub=hub)                   # [bong][2027-01-01] DA-045 US3
    if desk is not None:                                # [bong][2026-12-24] DA-024
        routes += media_routes(desk=desk, read_json=_read_json)
    if compare_desk is not None:                        # [bong][2026-12-25] DA-027
        routes += compare_routes(desk=compare_desk, read_json=_read_json)
    if care_desk is not None:                           # [bong][2027-01-02] DA-050
        routes += care_routes(desk=care_desk, read_json=_read_json)
    if schedule_page is not None:                       # [bong][2027-01-02] DA-051
        routes += schedule_routes(page=schedule_page, read_json=_read_json)
    if recipe_desk is not None:                         # [bong][2026-12-31] DA-044
        routes += recipe_routes(desk=recipe_desk, read_json=_read_json)
    if attachments is not None:                         # [bong][2026-12-31] DA-010 US4
        routes += attachment_routes(desk=attachments)
    if run_templates is not None:                       # [bong][2026-12-31] DA-044 US8
        routes += run_template_routes(desk=run_templates, read_json=_read_json)
    routes += recording_routes(desk=None if attachments is None else attachments.recordings)       # [bong][2027-01-01] DA-047
    routes += voice_routes(desk=voice)                  # [bong][2027-01-01] DA-010 US5
    starlette_app = Starlette(routes=routes)
    return GuardMiddleware(app=starlette_app, token=token)


#----------------------------------------------------------------------
# 요청 본문 JSON 읽기
# -out: (body:dict, error:str) = 잘 읽으면 (값, ''), 아니면 ({}, 이유)
#----------------------------------------------------------------------
async def _read_json(request:Request)->tuple[dict, str]:
    raw = await request.body()
    if len(raw) > MAX_BODY_BYTES:
        return {}, "요청이 너무 큽니다"
    try:
        body = json.loads(raw or b"{}")
    except ValueError:
        return {}, "JSON 이 아닙니다"
    if not isinstance(body, dict):
        return {}, "JSON 객체여야 합니다"
    return body, ""
