#----------------------------------------------------------------------
# MCP 서버를 사내망 HTTP 로 (DA-017 US4) — streamable HTTP, 주소는 http://<host>:<port>/mcp
# - 설치 : uvicorn · mcp (이미 깔림)
# - 지키는 것
#   - 토큰: 모든 요청의 'Authorization: Bearer …' 를 먼저 본다. 없거나 틀리면 401, 도구까지 가지 않는다
#   - Host · Origin: 이 서버의 주소가 아니면 거부 => 직원의 브라우저를 거쳐 몰래 부르는 공격 막기
# - 주의 : 암호화(HTTPS)는 하지 않는다. 토큰과 문서 글이 그대로 오가므로 믿는 사내망에서만 쓰거나 앞에 HTTPS 프록시를 둔다
# - 출처 : https://modelcontextprotocol.io/specification (Streamable HTTP · Security)
#----------------------------------------------------------------------

#--------------------------------------------------------------------------------
# 호출 예시
# listener = open_listener(host='127.0.0.1', port=8771)
# await serve_http(server=server, listener=listener, host='127.0.0.1', port=8771, token='…', notify=print)
#--------------------------------------------------------------------------------
import hmac
import socket
import sys
import time
from typing import Callable

import uvicorn                                  # pip install uvicorn==0.55.0
from mcp.server.lowlevel import Server
from mcp.server.transport_security import TransportSecuritySettings
from starlette.responses import JSONResponse

from .guard import McpRefused

__all__ = ["MCP_PATH", "build_http_app", "open_listener", "serve_http"]

MCP_PATH = "/mcp"
MAX_SESSIONS = 200                              # 한꺼번에 붙어 있는 클라이언트 수
NOTICE_GAP_SEC = 60                             # 토큰이 틀린 요청 알림은 이만큼(초)에 한 줄 (알림이 쏟아지지 않게)


#######################################################################################################
# 토큰 검사 (모든 요청 앞에서)
#######################################################################################################
class TokenGuard:

    # -in : app = 안쪽 ASGI 앱, token = 맞아야 하는 토큰, notify = 알림 함수
    def __init__(self, app, token:str, notify:Callable[[str], None]):
        assert token, f'token is empty'
        self.app = app
        self.token = token
        self.notify = notify
        self.last_notice:float | None = None

    async def __call__(self, scope, receive, send):
        if scope["type"] == "lifespan":                 # 서버가 켜지고 꺼질 때의 신호
            await self.app(scope, receive, send)
            return
        if scope["type"] == "http" and self._has_token(scope):
            await self.app(scope, receive, send)
            return
        if scope["type"] == "http":                     # 그 밖(websocket)은 답 없이 끝냄 => 서버가 거절로 처리
            self._notify_denied(scope)
            response = JSONResponse({"error": "토큰이 없거나 맞지 않습니다"}, status_code=401, headers={"www-authenticate": "Bearer"})
            await response(scope, receive, send)

    # 머리의 토큰이 맞는지 (걸린 시간으로 짐작하지 못하게 compare_digest)
    def _has_token(self, scope)->bool:
        for name, value in scope["headers"]:
            if name.lower() == b"authorization":
                kind, _, given = value.partition(b" ")
                return kind.lower() == b"bearer" and hmac.compare_digest(given, self.token.encode("ascii"))
        return False

    # 누가 틀린 토큰으로 붙으려 했는지 (주소만, 보낸 토큰은 적지 않음)
    def _notify_denied(self, scope):
        now = time.monotonic()
        if self.last_notice is not None and now - self.last_notice < NOTICE_GAP_SEC:
            return
        self.last_notice = now
        address = scope["client"][0] if scope.get("client") else "?"
        self.notify(f'[mcp] 토큰이 없거나 맞지 않는 요청을 거절함 ({address})')


# 주소에 쓰는 모양 => IPv6 은 대괄호로
def _url_host(host:str)->str:
    return f'[{host}]' if ":" in host else host


#----------------------------------------------------------------------
# HTTP 앱 만들기
# -in : server = build_mcp_server 결과, host · port = 여는 주소 (Host 머리와 견줌)
# -out: ASGI 앱 (TokenGuard 로 감쌈)
#----------------------------------------------------------------------
def build_http_app(server:Server, host:str, port:int, token:str, notify:Callable[[str], None]):
    names = [_url_host(host)]
    if host in ["127.0.0.1", "::1", "localhost"]:       # 같은 컴퓨터는 어느 이름으로 불러도 됨
        names = ["127.0.0.1", "localhost", "[::1]"]
    allowed_hosts = [f'{name}:{port}' for name in names]
    if port == 80:
        allowed_hosts.extend(names)                     # 80 은 주소에 포트를 적지 않음
    allowed_origins = [f'http://{name}' for name in allowed_hosts]
    security = TransportSecuritySettings(allowed_hosts=allowed_hosts, allowed_origins=allowed_origins)
    inner = server.streamable_http_app(streamable_http_path=MCP_PATH, transport_security=security, max_sessions=MAX_SESSIONS)
    return TokenGuard(app=inner, token=token, notify=notify)


#----------------------------------------------------------------------
# 포트 열기 => 켜기 전에 열어 보아, 못 열면 이유를 알리고 멈춤
# -out: listener:socket (serve_http 가 닫음)
#----------------------------------------------------------------------
def open_listener(host:str, port:int)->socket.socket:
    family = socket.AF_INET6 if ":" in host else socket.AF_INET
    listener = socket.socket(family, socket.SOCK_STREAM)
    if sys.platform == "win32":
        # 윈도우의 REUSEADDR 은 남이 쓰는 포트도 함께 열어 버림 => 혼자만 쓰게
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
    else:
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)      # 껐다 바로 켤 수 있게
    try:
        listener.bind((host, port))
        listener.listen(128)                            # 미리 듣기 => 같은 포트를 둘이 열면 여기서 오류
    except OSError as e:
        listener.close()
        raise McpRefused(f'{_url_host(host)}:{port} 를 열 수 없습니다 (이미 쓰는 포트이거나 이 컴퓨터의 주소가 아님): {e.strerror}') from e
    return listener


#----------------------------------------------------------------------
# HTTP 로 돌리기 => Ctrl+C 를 받을 때까지
#----------------------------------------------------------------------
async def serve_http(server:Server, listener:socket.socket, host:str, port:int, token:str, notify:Callable[[str], None]):
    app = build_http_app(server=server, host=host, port=port, token=token, notify=notify)
    config = uvicorn.Config(app, log_level="warning", access_log=False, timeout_graceful_shutdown=2)
    await uvicorn.Server(config).serve(sockets=[listener])
