#----------------------------------------------------------------------
# 문서중앙화 커넥터 프로그램에 붙는 쪽 — 커넥터를 찾고, 브라우저로 허용받고, 도구와 색인 요청을 보낸다 (DA-007)
# - 커넥터의 코드를 쓰지 않는다. 둘 사이의 약속은 커넥터 프로젝트의 contract/README.md 이고, 예시의 사본이 tests/contract/ 에 있다
# - 연결 키나 허용 요청을 보내기 전에 늘 이 차례로 확인한다
#   control.json → /health → 같은 자료 폴더를 보는 진짜 커넥터인지 → 약속 번호가 맞는지
# - 여기에는 비밀번호와 서버 세션이 오지 않는다. 가진 것은 메모리의 연결 키뿐이다
#----------------------------------------------------------------------
#--------------------------------------------------------------------------------
# 호출 예시 (모두 기다리는 함수라 asyncio 에서는 따로 도는 스레드에서 부른다)
# link = ConnectorLink(home=ConnectorHome(), program='deepagent', notify=print)
# link.request_approval()                                  # 브라우저가 열림
# result = link.call_tool(name='mpower_list', arguments={'folder': ''})
# link.revoke()
#--------------------------------------------------------------------------------
import base64
import contextlib
import hashlib
import hmac
import json
import os
import re
import secrets
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import webbrowser
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Callable
from urllib.parse import parse_qs, urlencode, urlsplit

__all__ = ["ConnectorHome", "ConnectorLink", "LinkError", "CONTRACT", "EVIDENCE_KEY"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
CONTRACT = 1                                    # 이 코드가 아는 약속 번호
EVIDENCE_KEY = "mpower-connector/evidence"      # 도구 결과에 덧붙어 오는 출처 목록 (인용 확인용)
HOME_VARIABLE = "MPOWER_CONNECTOR_HOME"         # 커넥터의 자료 폴더를 바꾸는 환경변수 (시험용)
INDEX_SCOPE = "index"                           # 색인 허락을 달라는 표시 (OAuth 의 scope)
SAVE_SCOPE = "save"                             # [bong][2026-12-20] 새 파일 저장 허락을 달라는 표시 (커넥터의 MC-001)
CONFIRM_LETTERS = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"        # 확인 문자에 쓸 글자. 헷갈리는 글자(I·O·0·1)는 뺌
START_WAIT_SEC = 30                 # 커넥터가 켜지기를 기다리는 시간
EXIT_WAIT_SEC = 2                   # 띄운 것이 곧바로 끝났을 때 더 기다리는 시간 (다른 쪽이 함께 켜는 중일 수 있음)
APPROVAL_SEC = 300                  # 사용자가 허용하기를 기다리는 시간
CALL_TIMEOUT_SEC = 240              # 도구 하나의 시간 상한 (스캔 문서를 읽으면 오래 걸림)
PROTOCOL_VERSION = "2025-06-18"     # 말할 MCP 판
NOT_INSTALLED = "문서중앙화 커넥터가 설치되어 있지 않거나 한 번도 켜지 않았습니다. 커넥터를 설치해 한 번 켠 뒤 다시 연결하세요"
START_BY_HAND = "커넥터를 한 번 직접 켜세요. 그다음부터는 저절로 켜집니다"
DONE_PAGE = ('<!doctype html><html lang="ko"><meta charset="utf-8"><title>문서중앙화 커넥터</title>'
             '<body style="font-family:sans-serif;padding:40px"><p>{text} 이 창은 닫아도 됩니다.</p></body></html>')


# code = 'not_running' | 'wrong_contract'(약속 번호가 다름) | 'no_server' | 'not_approved' | 'denied'
#        | 'refused'(그 폴더 · 파일만 안 됨) | 'failed'
class LinkError(Exception):
    def __init__(self, code:str, message:str):
        super().__init__(message)
        self.code = code
        self.message = message


#######################################################################################################
# 커넥터의 자료 폴더 => 커넥터를 찾는 데 필요한 두 파일만 읽는다 (쓰지 않음)
#######################################################################################################
class ConnectorHome:

    # -option : folder = 자료 폴더 (default='' → 운영체제의 기본 위치)
    def __init__(self, folder:str=""):
        self.folder = folder if folder != "" else self._default_folder()
        self.control_path = os.path.join(self.folder, "control.json")       # 지금 도는 커넥터 (번호 · 확인용 값)
        self.launch_path = os.path.join(self.folder, "launch.json")         # 커넥터를 켜는 명령

    # 운영체제마다 다른 위치 (커넥터와 같아야 함)
    @staticmethod
    def _default_folder()->str:
        if os.environ.get(HOME_VARIABLE, "") != "":
            return os.path.abspath(os.environ[HOME_VARIABLE])
        if sys.platform == "darwin":
            return os.path.expanduser("~/Library/Application Support/MpowerConnector")
        if sys.platform == "win32":
            return os.path.join(os.environ.get("LOCALAPPDATA", os.path.expanduser("~")), "MpowerConnector")
        return os.path.expanduser("~/.local/share/mpower-connector")

    # 파일이 없거나 깨졌으면 빈 dict
    @staticmethod
    def read_json(path:str)->dict:
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, ValueError):
            return {}
        return data if isinstance(data, dict) else {}


# [bong][2027-01-01] 차트 · 그림 · 도식이 든 파일을 받기 시작한 커넥터의 판 (커넥터 MC-010, DA-009 US17)
PICTURE_VERSION = (0, 10)


# 찾은 커넥터 (같은 자료 폴더를 보는 진짜인지 확인한 것)
@dataclass(frozen=True)
class RunningConnector:
    url:str                         # 'http://127.0.0.1:47615'
    key:str                         # 커넥터에 직접 시킬 때 쓰는 값
    version:str                     # '0.2.0'
    contract:int                    # 약속 번호 (알려 주지 않는 예전 커넥터는 0)


#----------------------------------------------------------------------
# 확인 문자 => 이 화면과 커넥터의 허용 화면에 같은 글자가 보이면 서로 짝이 맞는 것
# -in : code_challenge = PKCE 의 공개 값 (두 쪽이 모두 앎)
# -out: 'K7P-2QX'
#----------------------------------------------------------------------
def _confirm_text(code_challenge:str)->str:
    digest = hashlib.sha256(("mpower-connector:" + code_challenge).encode("utf-8")).digest()
    letters = ""
    for number in digest[:6]:
        letters += CONFIRM_LETTERS[number % len(CONFIRM_LETTERS)]
    return f'{letters[:3]}-{letters[3:]}'


#----------------------------------------------------------------------
# 약속 번호가 다르면 어느 쪽을 새로 설치할지 알리고 멈춤
#----------------------------------------------------------------------
def _check_contract(connector:RunningConnector):
    if connector.contract < CONTRACT:
        raise LinkError("wrong_contract", "문서중앙화 커넥터를 새로 설치하세요. 지금 것은 오래되어 이 deepagent 와 맞지 않습니다")
    if connector.contract > CONTRACT:
        raise LinkError("wrong_contract", "deepagent를 새로 설치하세요. 문서중앙화 커넥터가 더 새 판이라 이 deepagent 와 맞지 않습니다")


# 리다이렉트를 따르지 않음 => 연결 키가 다른 주소로 새지 않게
class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


#######################################################################################################
# 커넥터와의 연결 하나
#######################################################################################################
class ConnectorLink:

    #------------------------------------------------------------------
    # 클래스 초기화 (아직 아무 데도 접속하지 않음)
    # -in : home = 커넥터의 자료 폴더, program = 허용 화면에 보일 이름
    # -option : notify = 안내 글을 낼 함수, open_browser = 브라우저를 여는 함수
    # -option : asks_index = True 면 색인도 허락해 달라고 함 (default=False → 읽기만)     [bong][2026-12-19]
    # -option : asks_save = True 면 내 폴더에 새 파일 저장도 허락해 달라고 함 (default=False)     [bong][2026-12-20]
    #------------------------------------------------------------------
    def __init__(self, home:ConnectorHome, program:str, notify:Callable[[str], None]=lambda text: None,
                 open_browser:Callable[[str], bool]=webbrowser.open, asks_index:bool=False, asks_save:bool=False):
        assert program, f'program is empty'
        self.home = home
        self.program = program
        self.notify = notify
        self.open_browser = open_browser
        self.asks_index = asks_index
        self.asks_save = asks_save
        self.keys:dict = {}                         # {'client_id', 'key', 'renew', 'can_index'}
        self._key_lock = threading.Lock()           # 여러 요청이 함께 키를 새로 받지 않게
        self._is_cancelled = threading.Event()      # 허용을 기다리다 그만둘 때
        self._opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())

    def has_key(self)->bool:
        return self.keys.get("key", "") != ""

    # 사용자가 색인도 허락했는지
    def can_index(self)->bool:
        return self.has_key() and self.keys.get("can_index", False)

    def can_save(self)->bool:                       # [bong][2026-12-20]
        return self.has_key() and self.keys.get("can_save", False)

    # 토큰 응답 → 저장할 키
    @staticmethod
    def _keys_of(client_id:str, token:dict)->dict:
        scopes = (token.get("scope") or "").split()             # 실제로 허락받은 것들 'index save'
        return {"client_id": client_id, "key": token["access_token"], "renew": token["refresh_token"],
                "can_index": INDEX_SCOPE in scopes, "can_save": SAVE_SCOPE in scopes}

    #==================================================================
    # 커넥터 찾기 · 켜기
    # -out: url:str = 'http://127.0.0.1:47615' (진짜 커넥터인지 확인한 것)
    #==================================================================
    def find_url(self)->str:
        connector = self._find_running()
        if connector is None:
            raise LinkError("not_running", "문서중앙화 커넥터가 꺼져 있습니다")
        _check_contract(connector)
        return connector.url

    #------------------------------------------------------------------
    # 지금 도는 커넥터 찾기 (약속 번호는 아직 보지 않음)
    # => 다른 프로그램이 같은 번호를 차지하고 커넥터인 척할 수 있으므로, 확인용 값으로 만든 답을 맞춰 본다
    # -out: connector:RunningConnector|None = 꺼져 있거나 진짜가 아니면 None
    #------------------------------------------------------------------
    def _find_running(self)->RunningConnector | None:
        # 1) 자료 폴더에 적힌 주소와 확인용 값
        control = self.home.read_json(self.home.control_path)
        url = str(control.get("url", ""))
        key = str(control.get("key", ""))
        if not url.startswith("http://127.0.0.1:") or key == "":
            return None

        # 2) 켜져 있는지 (여기서는 아무 키도 보내지 않음)
        nonce = secrets.token_hex(16)
        try:
            with self._opener.open(f'{url}/health?nonce={nonce}', timeout=3) as response:
                answer = json.loads(response.read(4096))
        except (OSError, ValueError):
            return None
        if not isinstance(answer, dict):
            return None

        # 3) 진짜인지
        expected = hmac.new(key.encode("utf-8"), nonce.encode("utf-8"), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(str(answer.get("proof", "")).encode("utf-8"), expected.encode("utf-8")):
            return None
        contract = answer.get("contract", 0)
        if type(contract) is not int:                   # (True 도 숫자로 치므로 isinstance 를 쓰지 않음) 알 수 없는 모양이면 예전 커넥터로 봄
            contract = 0
        return RunningConnector(url=url, key=key, version=str(answer.get("version", "")), contract=contract)

    def start_if_needed(self)->str:
        connector = self._find_running()
        if connector is not None:
            _check_contract(connector)
            return connector.url
        command = self.home.read_json(self.home.launch_path).get("command", [])
        if not isinstance(command, list) or len(command) == 0:
            raise LinkError("not_running", NOT_INSTALLED)
        self.notify("문서중앙화 커넥터를 켭니다.")
        options:dict = {"stdin": subprocess.DEVNULL, "stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL}
        if sys.platform == "win32":
            options["creationflags"] = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
        else:
            options["start_new_session"] = True     # 이 프로그램이 끝나도 커넥터는 계속 돎
        try:
            process = subprocess.Popen(command, **options)
        except OSError as e:
            raise LinkError("not_running", f'문서중앙화 커넥터를 켜지 못했습니다 ({type(e).__name__}). {START_BY_HAND}') from e
        return self._wait_started(process)

    #------------------------------------------------------------------
    # 켜질 때까지 기다리기
    # => 켜는 명령이 예전 위치를 가리키면 띄운 것이 곧바로 끝난다. 그때는 끝까지 기다리지 않고 알린다
    #------------------------------------------------------------------
    def _wait_started(self, process:subprocess.Popen)->str:
        deadline = time.monotonic() + START_WAIT_SEC
        has_exited = False
        while time.monotonic() < deadline:
            time.sleep(0.2)
            connector = self._find_running()
            if connector is not None:
                _check_contract(connector)
                return connector.url
            if process.poll() is not None and not has_exited:
                has_exited = True
                deadline = min(deadline, time.monotonic() + EXIT_WAIT_SEC)
        if has_exited:
            raise LinkError("not_running", f'문서중앙화 커넥터가 켜지자마자 끝났습니다. {START_BY_HAND}')
        raise LinkError("not_running", f'문서중앙화 커넥터가 {START_WAIT_SEC}초 안에 켜지지 않았습니다')

    #------------------------------------------------------------------
    # 커넥터에 직접 시키기 => 같은 자료 폴더를 보는 쪽만 할 수 있다
    # -in : action = 'open' (관리 화면의 일회용 주소) | 'status'
    #------------------------------------------------------------------
    def control(self, action:str)->dict:
        connector = self._find_running()
        if connector is None:
            raise LinkError("not_running", "문서중앙화 커넥터가 꺼져 있습니다")
        _check_contract(connector)
        status, body = self._post(f'{connector.url}/control/{action}', data=b"", headers={"X-Control-Key": connector.key})
        if status != 200:
            raise LinkError("failed", f'커넥터가 요청을 받지 않았습니다 ({status})')
        answer = self._read_json(status=status, body=body)
        return {**answer, "version": connector.version, "contract": connector.contract}

    #------------------------------------------------------------------
    # 요청 하나
    # -out: (상태 번호, 본문 bytes)
    #------------------------------------------------------------------
    def _post(self, url:str, data:bytes, headers:dict, timeout_sec:float=30)->tuple[int, bytes]:
        request = urllib.request.Request(url, data=data, headers=headers, method="POST")
        try:
            with self._opener.open(request, timeout=timeout_sec) as response:
                return response.status, response.read()
        except urllib.error.HTTPError as e:
            return e.code, e.read()
        except OSError as e:
            raise LinkError("failed", f'커넥터와 통신하지 못했습니다 ({type(e).__name__})') from e

    def _post_form(self, url:str, values:dict)->tuple[int, dict]:
        status, body = self._post(url, data=urlencode(values).encode("ascii"),
                                  headers={"Content-Type": "application/x-www-form-urlencoded"})
        try:
            return status, json.loads(body)
        except ValueError:
            return status, {}

    #==================================================================
    # 브라우저로 허용받기 (OAuth 2.1 · PKCE)
    #==================================================================
    def request_approval(self, timeout_sec:float=APPROVAL_SEC):
        url = self.start_if_needed()
        self._is_cancelled.clear()
        if self.control("status")["server"] == "":          # 처음 쓰는 경우 => 서버 등록 화면부터
            self.open_browser(self.control("open")["url"])
            raise LinkError("no_server", "문서중앙화 서버를 아직 등록하지 않았습니다. 열린 브라우저에서 서버를 등록한 뒤 다시 연결하세요")
        waiter = _CallbackServer()
        try:
            # 1) 이 프로그램을 알리기
            registration = {"client_name": self.program, "redirect_uris": [waiter.url], "response_types": ["code"],
                            "grant_types": ["authorization_code", "refresh_token"], "token_endpoint_auth_method": "none"}
            scopes:list = []                                # [bong][2026-12-20] 읽기 말고 더 허락해 달라는 것
            if self.asks_index:
                scopes.append(INDEX_SCOPE)
            if self.asks_save:
                scopes.append(SAVE_SCOPE)
            scope = {"scope": " ".join(scopes)} if len(scopes) > 0 else {}
            registration.update(scope)
            status, body = self._post(f'{url}/register', data=json.dumps(registration).encode("utf-8"),
                                      headers={"Content-Type": "application/json"})
            if status != 201:
                raise LinkError("failed", f'커넥터가 등록을 받지 않았습니다 ({status})')
            client_id = json.loads(body)["client_id"]

            # 2) 브라우저 열기. 코드 확인값(verifier)은 이 프로그램만 안다
            verifier = secrets.token_urlsafe(48)
            challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode("ascii")).digest()).decode("ascii").rstrip("=")
            state = secrets.token_urlsafe(24)
            query = urlencode({"response_type": "code", "client_id": client_id, "redirect_uri": waiter.url, "state": state,
                               "code_challenge": challenge, "code_challenge_method": "S256", "resource": f'{url}/mcp', **scope})
            page_url = f'{url}/authorize?{query}'
            self.notify(f'브라우저에서 허용해 주세요. 확인 문자: {_confirm_text(challenge)}')
            if not self.open_browser(page_url):
                self.notify(f'브라우저가 열리지 않으면 이 주소를 여세요: {page_url}')

            # 3) 되돌아온 답
            answer = waiter.wait(state=state, timeout_sec=timeout_sec, is_cancelled=self._is_cancelled)
            if answer.get("error") == "access_denied":
                raise LinkError("denied", "사용자가 거절했습니다")
            if "code" not in answer:
                raise LinkError("denied", "허용받지 못했습니다" if len(answer) > 0 else f'{timeout_sec:g}초 안에 허용하지 않았습니다')

            # 4) 코드 → 연결 키
            status, token = self._post_form(f'{url}/token', {
                "grant_type": "authorization_code", "code": answer["code"], "redirect_uri": waiter.url,
                "client_id": client_id, "code_verifier": verifier, "resource": f'{url}/mcp'})
            if status != 200:
                raise LinkError("failed", f'연결 키를 받지 못했습니다 ({token.get("error", status)})')
            self.keys = self._keys_of(client_id=client_id, token=token)
        finally:
            waiter.close()

    # 허용을 기다리는 중이면 그만두기
    def cancel(self):
        self._is_cancelled.set()

    # 기한이 지난 키를 새로 받기 → 됐는지
    def _renew(self, url:str, old_key:str)->bool:
        with self._key_lock:
            if self.keys.get("key", "") != old_key:
                return self.has_key()               # 다른 요청이 벌써 새로 받음
            status, token = self._post_form(f'{url}/token', {
                "grant_type": "refresh_token", "refresh_token": self.keys.get("renew", ""),
                "client_id": self.keys.get("client_id", "")})
            if status != 200:
                self.keys = {}                 # 사용자가 끊었거나 허용의 기한이 지남
                return False
            self.keys = self._keys_of(client_id=self.keys["client_id"], token=token)
            return True

    #==================================================================
    # MCP 요청 하나 보내기
    # -in : message = JSON-RPC 요청 {'jsonrpc': '2.0', 'id': 1, 'method': 'tools/call', …}
    # -out: answer:dict|None (알림이면 None)
    #==================================================================
    def send(self, message:dict)->dict | None:
        status, body = self._post_with_key(path="/mcp", data=message)
        if status == 202 or len(body) == 0:
            return None
        return self._read_json(status=status, body=body)

    #------------------------------------------------------------------
    # 연결 키를 붙여 보내기 => 키의 기한이 지났으면 새로 받아 한 번만 다시 보낸다
    # -in : path = '/mcp' | '/index/check', data = 보낼 값
    # -out: (상태 번호, 본문 bytes)
    #------------------------------------------------------------------
    def _post_with_key(self, path:str, data:dict)->tuple[int, bytes]:
        url = self.find_url()                       # 키를 보내기 전에 진짜 커넥터인지 매번 확인
        for attempt in range(2):
            old_key = self.keys.get("key", "")
            if old_key == "":
                raise LinkError("not_approved", "허용받지 않았습니다")
            status, body = self._post(f'{url}{path}', data=json.dumps(data, ensure_ascii=False).encode("utf-8"),
                                      timeout_sec=CALL_TIMEOUT_SEC,
                                      headers={"Content-Type": "application/json", "Accept": "application/json, text/event-stream",
                                               "MCP-Protocol-Version": PROTOCOL_VERSION, "Authorization": f'Bearer {old_key}'})
            if status == 401:
                if attempt == 0 and self._renew(url=url, old_key=old_key):
                    continue
                raise LinkError("not_approved", "연결이 끊겼거나 허용의 기한이 지났습니다")
            return status, body
        raise LinkError("not_approved", "연결이 끊겼습니다")

    @staticmethod
    def _read_json(status:int, body:bytes)->dict:
        try:
            return json.loads(body)
        except ValueError as e:
            raise LinkError("failed", f'커넥터의 답을 읽지 못했습니다 ({status})') from e

    #==================================================================
    # 색인용 요청 => 색인을 허락받은 연결만 된다
    # => 실패하면 LinkError. 부르는 쪽은 문서중앙화에서 찾은 글을 모두 버려야 한다
    #==================================================================
    def _call_index(self, action:str, data:dict)->dict:
        return self._read_json(status=200, body=self._post_index(action=action, data=data))

    # 요청을 보내고 본문을 그대로 받기 (되지 않았으면 LinkError)
    def _post_index(self, action:str, data:dict)->bytes:
        status, body = self._post_with_key(path=f'/index/{action}', data=data)
        if status == 200:
            return body
        answer = self._read_json(status=status, body=body)
        code = {403: "denied", 409: "refused"}.get(status, "failed")
        raise LinkError(code, answer.get("message", f'커넥터가 거절했습니다 ({status})'))

    #==================================================================
    # [bong][2026-12-20] 새 파일 저장 요청 (커넥터의 MC-001) => 여기서는 올라가지 않는다. 사용자가 확인 화면에서 눌러야 한다
    #==================================================================
    def _call_save(self, action:str, data:dict)->dict:
        status, body = self._post_with_key(path=f'/save/{action}', data=data)
        if status == 404:
            raise LinkError("failed", "문서중앙화 커넥터가 오래되어 저장할 수 없습니다. 커넥터를 새로 설치하세요 (0.3.0 이상)")
        answer = self._read_json(status=status, body=body)
        if status == 200:
            return answer
        code = {403: "denied", 409: "refused"}.get(status, "failed")
        raise LinkError(code, answer.get("message", f'커넥터가 거절했습니다 ({status})'))

    #------------------------------------------------------------------
    # [bong][2027-01-01] 차트 · 그림 · 도식이 든 파일을 받는 커넥터인지 (DA-009 US17)
    # => 낮은 판은 그런 파일을 거절하므로 예전의 단순한 파일을 보내야 함. 판을 알 수 없으면 False
    #------------------------------------------------------------------
    def takes_pictures(self)->bool:
        self.start_if_needed()
        connector = self._find_running()
        numbers = re.match(r"(\d+)\.(\d+)", connector.version) if connector is not None else None
        return numbers is not None and (int(numbers.group(1)), int(numbers.group(2))) >= PICTURE_VERSION

    # 저장해 달라고 하고 확인 화면 열기 → {'request', 'path', 'url', 'confirm'}
    def save_start(self, folder:str, name:str, data:bytes)->dict:
        content = base64.b64encode(data).decode("ascii")
        started = self._call_save(action="start", data={"folder": folder, "name": name, "content": content})
        if not started["url"].startswith("http://127.0.0.1:"):
            raise LinkError("failed", "확인 화면의 주소가 이 컴퓨터가 아니라 열지 않았습니다")
        if started.get("confirm", True) is False:              # [bong][2027-01-01] 사용자가 커넥터에서 '확인 없이 바로 저장'을 골라 둠 (커넥터 MC-010)
            self.notify(f'확인 없이 바로 저장합니다(커넥터 설정): {started["path"]}')
            return started
        self.notify(f'브라우저에서 저장할 내용을 확인하고 정해 주세요: {started["path"]}')
        if not self.open_browser(started["url"]):
            self.notify(f'브라우저가 열리지 않으면 이 주소를 여세요: {started["url"]}')
        return started

    # 지금 상태 → {'state', 'message', 'path', 'doc_id'}
    def save_result(self, request:str)->dict:
        return self._call_save(action="result", data={"request": request})

    def save_cancel(self, request:str)->dict:
        return self._call_save(action="cancel", data={"request": request})

    # 고른 폴더에서 색인할 수 있는 파일들 → MpowerListing 모양의 dict
    def index_list(self, folder:str)->dict:
        return self._call_index(action="list", data={"folder": folder})

    # 색인한 폴더들의 지금 모습 → MpowerSnapshot 모양의 dict
    def index_snapshot(self, folders:list[str])->dict:
        return self._call_index(action="snapshot", data={"folders": folders})

    # 색인할 파일 하나의 내용
    def index_file(self, folder_key:str, file_id:str)->bytes:
        return self._post_index(action="file", data={"files": [[folder_key, file_id]]})

    # 볼 수 있는 폴더 → {'scope': 'a1b2…', 'folders': ['0:N2026…', …], 'is_cut': False}  (folder 를 주면 그 아래만)
    def index_folders(self, folder:str="")->dict:
        return self._call_index(action="folders", data={} if folder == "" else {"folder": folder})

    # 지금 읽어도 되는 파일 [('0:N2026…', 'F2026…'), …]
    def index_check(self, files:list[tuple[str, str]])->list[tuple[str, str]]:
        answer = self._call_index(action="check", data={"files": [list(file) for file in files]})
        return [(folder_key, file_id) for folder_key, file_id in answer["files"]]

    # 도구 하나 부르기 → MCP 결과 {'content': […], 'isError': …, '_meta': …}
    def call_tool(self, name:str, arguments:dict)->dict:
        answer = self.send({"jsonrpc": "2.0", "id": secrets.randbelow(2 ** 31), "method": "tools/call",
                            "params": {"name": name, "arguments": arguments}})
        if answer is None or "result" not in answer:
            error = (answer or {}).get("error", {})
            raise LinkError("failed", f'커넥터가 요청을 처리하지 못했습니다 ({error.get("message", "답 없음")})')
        return answer["result"]

    # 연결 끊기 => 커넥터에서도 이 프로그램의 허용을 지운다
    def revoke(self):
        keys = self.keys
        self.keys = {}
        self.revoke_keys(keys)

    # 예전 키만 끊기 (새로 허용받은 뒤 앞의 허용을 치울 때)
    def revoke_keys(self, keys:dict):
        if keys.get("key", "") == "":
            return
        with contextlib.suppress(LinkError):
            self._post_form(f'{self.find_url()}/revoke', {"token": keys["renew"], "token_type_hint": "refresh_token",
                                                          # 비밀값은 없지만 칸은 있어야 받아 줌 (mcp 2.3.0)
                                                          "client_id": keys["client_id"], "client_secret": ""})


#######################################################################################################
# 허용한 뒤 브라우저가 되돌아오는 곳 (이 컴퓨터 안, 한 번만)
#######################################################################################################
class _CallbackServer:

    def __init__(self):
        self.answer:dict = {}
        self.state:str = ""
        owner = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):               # 주소(코드가 들어 있음)를 화면에 찍지 않음
                pass

            def do_GET(self):
                parts = urlsplit(self.path)
                values = {name: texts[0] for name, texts in parse_qs(parts.query).items()}      # 이름 → 첫 값
                is_ours = parts.path == "/callback" and hmac.compare_digest(values.get("state", "").encode(), owner.state.encode())
                text = "잘못된 요청입니다."
                if is_ours and owner.state != "":
                    owner.answer = values
                    text = "허용했습니다." if "code" in values else "허용하지 않았습니다."
                body = DONE_PAGE.format(text=text).encode("utf-8")
                self.send_response(200 if is_ours else 400)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Referrer-Policy", "no-referrer")
                self.end_headers()
                self.wfile.write(body)

        self.server = HTTPServer(("127.0.0.1", 0), Handler)
        self.url = f'http://127.0.0.1:{self.server.server_port}/callback'

    def wait(self, state:str, timeout_sec:float, is_cancelled:threading.Event)->dict:
        self.state = state
        deadline = time.monotonic() + timeout_sec
        while len(self.answer) == 0 and time.monotonic() < deadline and not is_cancelled.is_set():
            self.server.timeout = min(0.5, max(deadline - time.monotonic(), 0.01))
            self.server.handle_request()
        return self.answer

    def close(self):
        self.server.server_close()
