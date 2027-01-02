#----------------------------------------------------------------------
# 구글 로그인 (DA-050 FR-001 ~ FR-004) — 브라우저에서 사용자가 직접 허락하고, 읽기 권한만 받는다
# - 구글 콘솔에서 만든 '데스크톱 앱' 등록 파일(client_file)이 있어야 한다. 비밀번호는 받지 않는다
# - 돌아오는 곳은 이 컴퓨터(127.0.0.1)의 잠깐 여는 문. PKCE 로 코드를 가로채도 쓸 수 없게 함
# - 오래가는 열쇠(refresh token)는 보관함에만, 짧은 열쇠(access token)는 메모리에만
# - 출처 : https://developers.google.com/identity/protocols/oauth2/native-app
#--------------------------------------------------------------------------------
# 호출 예시
# login = GoogleLogin(client_file='~/.deepagent/google_client.json', vault=Vault())
# login.connect(open_browser=webbrowser.open);  login.token();  login.disconnect()
#--------------------------------------------------------------------------------
import base64
import hashlib
import hmac
import json
import os
import secrets
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlencode, urlsplit

import httpx

from da_core import PortError

from .types import MailAuthError
from .vault import Vault

__all__ = ["GMAIL_SCOPE", "GoogleLogin", "REVOKE_PAGE"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
GMAIL_SCOPE = "https://www.googleapis.com/auth/gmail.readonly"          # 이것 하나만 (보내기 · 지우기 권한 없음)
AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"               # 등록 파일에 적힌 주소는 쓰지 않음 => 파일이 바뀌어도 다른 곳으로 가지 않게
TOKEN_URL = "https://oauth2.googleapis.com/token"
REVOKE_URL = "https://oauth2.googleapis.com/revoke"
REVOKE_PAGE = "https://myaccount.google.com/connections"                # 직접 끊는 곳
KEY_NAME = "gmail"
LOGIN_SEC = 300                                 # 브라우저에서 허락하기를 기다리는 시간
EARLY_SEC = 60                                  # 짧은 열쇠는 끝나기 이만큼 전에 새로 받음
TIMEOUT_SEC = 20
DONE_PAGE = '<!DOCTYPE html><html lang="ko"><meta charset="utf-8"><title>deepagent</title><body style="font-family:sans-serif;padding:3em"><h1>{text}</h1><p>이 창을 닫고 deepagent 로 돌아가세요.</p></body></html>'


class GoogleLogin:

    # -in : client_file = 구글 콘솔에서 받은 JSON, vault = Vault
    # -option : urls = 시험에서 바꿔 넣는 주소 {'auth', 'token', 'revoke'}, transport = 시험에서 바꿔 넣는 통신
    def __init__(self, client_file:str, vault:Vault, urls:dict | None=None, transport=None):
        self.client_file = os.path.expanduser(client_file)
        self.vault = vault
        self.urls = urls or {"auth": AUTH_URL, "token": TOKEN_URL, "revoke": REVOKE_URL}
        self.transport = transport
        self._token = ""
        self._until = 0.0
        self._lock = threading.Lock()
        self._cancelled = threading.Event()

    # 등록 파일 읽기 -out: (client_id, client_secret). 데스크톱 앱의 secret 은 구글도 비밀로 보지 않지만 화면 · 기록에는 내지 않음
    def _client(self)->tuple[str, str]:
        if self.client_file == "" or not os.path.isfile(self.client_file):
            raise PortError("mail", "구글 등록 파일이 없습니다. 설정 [mail].client_file 에 구글 콘솔에서 받은 JSON 파일의 경로를 적으세요")
        try:
            with open(self.client_file, encoding="utf-8") as f:
                installed = json.load(f)["installed"]
            return installed["client_id"], installed.get("client_secret", "")
        except (OSError, ValueError, KeyError, TypeError):
            raise PortError("mail", "구글 등록 파일을 읽을 수 없습니다. 콘솔에서 '데스크톱 앱' 으로 만든 것인지 확인하세요") from None

    def is_connected(self)->bool:
        return self.vault.get(KEY_NAME) is not None

    # 폼 하나 보내기 -out: (상태 번호, 답 dict)
    def _post(self, url:str, values:dict)->tuple[int, dict]:
        try:
            with httpx.Client(timeout=TIMEOUT_SEC, transport=self.transport) as client:
                response = client.post(url, data=values)
        except httpx.HTTPError as e:
            raise PortError("mail", f'구글에 연결하지 못했습니다 ({type(e).__name__})') from None      # 오류 글에 열쇠가 섞이지 않게 까닭은 종류만
        try:
            body = response.json()
        except ValueError:
            body = {}
        return response.status_code, body if isinstance(body, dict) else {}

    #------------------------------------------------------------------
    # 브라우저로 연결하기 => 끝날 때까지 기다리므로 웹에서는 따로 스레드에서 부름
    # -in : open_browser = webbrowser.open -option : timeout_sec
    #------------------------------------------------------------------
    def connect(self, open_browser, timeout_sec:float=LOGIN_SEC):
        client_id, client_secret = self._client()
        self.vault.get(KEY_NAME)                        # 보관함을 못 쓰면 브라우저를 열기 전에 멈춤
        self._cancelled.clear()
        door = _ReturnDoor()
        try:
            verifier = secrets.token_urlsafe(48)        # 이 프로그램만 아는 값
            challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode("ascii")).digest()).decode("ascii").rstrip("=")
            state = secrets.token_urlsafe(24)
            query = urlencode({"client_id": client_id, "redirect_uri": door.url, "response_type": "code", "scope": GMAIL_SCOPE, "state": state,
                               "code_challenge": challenge, "code_challenge_method": "S256", "access_type": "offline", "prompt": "consent"})
            open_browser(f'{self.urls["auth"]}?{query}')
            answer = door.wait(state=state, timeout_sec=timeout_sec, cancelled=self._cancelled)
            if "code" not in answer:
                raise PortError("mail", "구글에서 허락하지 않았습니다" if len(answer) > 0 else "시간 안에 허락을 받지 못했습니다")
            status, body = self._post(self.urls["token"], {"grant_type": "authorization_code", "code": answer["code"], "redirect_uri": door.url,
                                                           "client_id": client_id, "client_secret": client_secret, "code_verifier": verifier})
        finally:
            door.close()
        if status != 200 or "refresh_token" not in body:
            raise PortError("mail", f'구글에서 연결 열쇠를 받지 못했습니다 ({status})')
        # 읽기 권한을 빼고 허락했거나, 부탁하지 않은 권한이 섞였으면 쓰지 않음
        if str(body.get("scope", "")).split() != [GMAIL_SCOPE]:
            self._post(self.urls["revoke"], {"token": body["refresh_token"]})
            raise PortError("mail", "메일 읽기 권한을 받지 못했습니다. 허락 화면에서 메일 보기 칸을 켜고 다시 연결하세요")
        self.vault.put(KEY_NAME, {"refresh_token": body["refresh_token"]})
        self._keep(body)

    def cancel(self):
        self._cancelled.set()

    def _keep(self, body:dict):
        self._token = str(body.get("access_token", ""))
        self._until = time.monotonic() + float(body.get("expires_in", 0)) - EARLY_SEC

    #------------------------------------------------------------------
    # 지금 쓸 짧은 열쇠 -option : is_forced = 구글이 거절했으면 새로 받음
    # => 권한이 끊겼으면 MailAuthError
    #------------------------------------------------------------------
    def token(self, is_forced:bool=False)->str:
        with self._lock:
            if not is_forced and self._token != "" and time.monotonic() < self._until:
                return self._token
            kept = self.vault.get(KEY_NAME)
            if kept is None:
                raise MailAuthError("Gmail 이 연결되어 있지 않습니다")
            client_id, client_secret = self._client()
            status, body = self._post(self.urls["token"], {"grant_type": "refresh_token", "refresh_token": kept["refresh_token"], "client_id": client_id, "client_secret": client_secret})
            if status in [400, 401] and body.get("error") in ["invalid_grant", "invalid_client", "unauthorized_client"]:
                raise MailAuthError("Gmail 연결이 풀렸습니다. 다시 연결해 주세요")
            if status != 200 or "access_token" not in body:
                raise PortError("mail", f'구글에서 열쇠를 새로 받지 못했습니다 ({status})')
            self._keep(body)
            return self._token

    #------------------------------------------------------------------
    # 연결 끊기 => 이 컴퓨터의 열쇠는 늘 지우고, 구글에도 취소를 부탁함
    # -out: 구글에서도 취소됐는지 (아니면 REVOKE_PAGE 를 안내)
    #------------------------------------------------------------------
    def disconnect(self)->bool:
        kept = self.vault.get(KEY_NAME)
        self.vault.drop(KEY_NAME)
        self._token, self._until = "", 0.0
        if kept is None:
            return True
        try:
            status, _ = self._post(self.urls["revoke"], {"token": kept["refresh_token"]})
        except PortError:
            return False
        return status == 200


#######################################################################################################
# 브라우저가 돌아오는 문 => 한 번 쓰고 닫음
#######################################################################################################
class _ReturnDoor:

    def __init__(self):
        self.answer:dict = {}
        self.state = ""
        owner = self

        class Handler(BaseHTTPRequestHandler):
            timeout = 5                                 # 브라우저가 미리 열어 둔 빈 연결에 붙들리지 않게

            def log_message(self, *args):               # 주소에 코드가 들어 있어 찍지 않음
                pass

            def do_GET(self):
                parts = urlsplit(self.path)
                values = {name: texts[0] for name, texts in parse_qs(parts.query).items()}
                is_ours = owner.state != "" and parts.path == "/" and hmac.compare_digest(values.get("state", "").encode(), owner.state.encode())
                text = "잘못된 요청입니다."
                if is_ours:
                    owner.answer = values
                    text = "연결을 마치는 중입니다." if "code" in values else "허락하지 않았습니다."
                body = DONE_PAGE.format(text=text).encode("utf-8")
                self.send_response(200 if is_ours else 400)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Referrer-Policy", "no-referrer")
                self.end_headers()
                self.wfile.write(body)

        self.server = HTTPServer(("127.0.0.1", 0), Handler)
        self.url = f'http://127.0.0.1:{self.server.server_port}/'

    def wait(self, state:str, timeout_sec:float, cancelled:threading.Event)->dict:
        self.state = state
        deadline = time.monotonic() + timeout_sec
        while len(self.answer) == 0 and time.monotonic() < deadline and not cancelled.is_set():
            self.server.timeout = 0.3
            self.server.handle_request()
        return self.answer

    def close(self):
        self.server.server_close()
