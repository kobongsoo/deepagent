#----------------------------------------------------------------------
# 가짜 문서중앙화 커넥터 — 약속(tests/contract/ 의 예시)대로 답하는 시험용 커넥터 (DA-007)
# - 커넥터가 설치되어 있지 않아도 deepagent 의 시험을 돌리기 위한 것. 진짜 커넥터의 코드를 쓰지 않는다
# - 답을 낼 때마다 예시와 모양이 같은지 확인한다 => 가짜가 약속과 달라지면 시험이 실패한다
# - 이름 · 값은 모두 지어낸 것. 확인용 값 · 연결 키에는 표시(SECRET…)를 심어 새는지 본다
# - 권한은 세 가지만 흉내 낸다 : 보기(1) · 읽기(2) · 비밀번호 폴더. 위 폴더가 닫히면 아래도 모두 닫힌다
#----------------------------------------------------------------------
import base64
import copy
import hashlib
import hmac
import json
import os
import re
import sys
import threading
import time
import urllib.request
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlencode, urlsplit

from da_core import MpowerError, MpowerFolders, MpowerListing, MpowerSnapshot

EXAMPLES_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "contract")
CONTROL_KEY = "SECRETCONTROLKEY"


#######################################################################################################
# 약속의 예시
#######################################################################################################
def read_example(name:str)->dict:
    with open(os.path.join(EXAMPLES_DIR, f'{name}.json'), encoding="utf-8") as f:
        return json.load(f)


# 값 → 모양 (칸 이름과 종류만). 폴더 값('0:…')이 이름인 칸은 이름이 달라도 같은 모양으로 본다
def shape(value):
    if isinstance(value, dict):
        shapes:dict = {}
        for name, inner in value.items():
            shapes["(폴더)" if re.match(r"\d+:", name) else name] = shape(inner)
        return shapes
    if isinstance(value, list):
        return [shape(value[0])] if len(value) > 0 else []
    return type(value).__name__


#----------------------------------------------------------------------
# 답의 모양이 예시와 같은지 (빈 목록 · 빈 dict 는 안을 비교할 수 없으므로 넘어감)
#----------------------------------------------------------------------
def is_same_shape(answer, example)->bool:
    if answer in [[], {}] or example in [[], {}]:
        return type(answer) is type(example)
    if isinstance(answer, dict) and isinstance(example, dict):
        if set(answer) != set(example):
            return False
        return all(is_same_shape(answer[name], example[name]) for name in answer)
    if isinstance(answer, list) and isinstance(example, list):
        return is_same_shape(answer[0], example[0])
    return answer == example


#######################################################################################################
# 폴더 · 파일
#######################################################################################################
@dataclass
class Folder:
    folder_id:str
    name:str
    parent:str = ""                             # 맨 위 폴더면 ''
    rights:int = 15                             # 보기 1 · 읽기 2
    has_password:bool = False
    is_half_seen:bool = False                   # 목록을 끝까지 알아듣지 못한 폴더 => opened 에 넣지 않음

    def change(self, **values):
        for name, value in values.items():
            assert hasattr(self, name), name
            setattr(self, name, value)


@dataclass
class File:
    file_id:str
    name:str
    folder_id:str
    text:str = ""
    rights:int = 0                              # 0 이면 폴더의 권한을 따름
    updated:str = "2026-12-01"
    size:int = -1                               # -1 이면 글의 실제 크기
    body:bytes | str = ""                       # 내려받는 원본 (비우면 글과 같음)

    change = Folder.change

    def shown_size(self)->int:
        return self.size if self.size >= 0 else len(self.text.encode("utf-8"))

    # 바뀌었는지 보는 값 (약속대로 이름은 넣지 않음 => 받는 쪽이 이름을 따로 견주는지 시험할 수 있게)
    def fingerprint(self)->str:
        text = f'{self.text}|{self.updated}|{self.size}'
        return hashlib.sha256(text.encode("utf-8")).hexdigest()[:32]


folder, file = Folder, File


def _key(folder_id:str)->str:
    return f'0:{folder_id}'


def make_scope(user:str)->str:
    return hashlib.sha256(f'시험|{user}'.encode("utf-8")).hexdigest()[:16]


def doc_id_of(file_id:str)->str:
    return "m_" + hashlib.sha256(f'시험|{file_id}'.encode("utf-8")).hexdigest()[:16]


#######################################################################################################
# 허용 화면 앞의 사람 (브라우저를 여는 함수 자리에 넣는다)
#######################################################################################################
class Person:

    # -option : decision = 'allow' | 'deny', picks_index = 색인 칸이 나오면 고를지, user = 로그인할 사람
    def __init__(self, decision:str="allow", picks_index:bool=True, user:str="hong"):
        self.decision, self.picks_index, self.user = decision, picks_index, user
        self.pages:list = []                    # 열린 화면마다 {'url', 'asks_index', 'letters'}
        self.connector:FakeConnector | None = None

    def open_browser(self, url:str)->bool:
        threading.Thread(target=self._decide, args=(url,), daemon=True).start()
        return True

    def _decide(self, url:str):
        if urlsplit(url).path != "/authorize":  # 관리 화면
            self.pages.append({"url": url, "asks_index": False, "letters": ""})
            return
        query = {name: texts[0] for name, texts in parse_qs(urlsplit(url).query).items()}       # 이름 → 첫 값
        self.pages.append({"url": url, "asks_index": query.get("scope") == "index",
                           "letters": confirm_text(query["code_challenge"])})
        # httpx 로 열면 주소(일회용 코드)가 시험의 기록에 남아, 프로그램이 흘린 것과 가려지지 않음
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(self.connector.decide(query=query, person=self), timeout=10):
            pass


# 확인 문자 (약속 3장에 적힌 대로 따로 만든 것)
def confirm_text(code_challenge:str)->str:
    digest = hashlib.sha256(("mpower-connector:" + code_challenge).encode("utf-8")).digest()
    letters = "".join("ABCDEFGHJKLMNPQRSTUVWXYZ23456789"[number % 32] for number in digest[:6])
    return f'{letters[:3]}-{letters[3:]}'


#######################################################################################################
# 커넥터
#######################################################################################################
class FakeConnector:

    # -in : home_folder = 커넥터의 자료 폴더로 쓸 곳
    def __init__(self, home_folder:str):
        self.home_folder = str(home_folder)
        self.folders:dict[str, Folder] = {}
        self.files:dict[str, File] = {}
        self._add_samples()

        self.server_url = "https://mpower.example.com"      # 등록한 서버 ('' 이면 등록 안 함)
        self.user = ""                          # 관리서버에 로그인한 사람
        self.clients:dict = {}                  # 등록 번호 → 이름
        self.codes:dict = {}                    # 일회용 코드 → 허용 내용
        self.key_count = 0
        self.grants:dict = {}                   # 연결 키 → 허용 내용
        self.contract = 1                       # /health 에 실을 약속 번호 (None 이면 칸을 뺌)
        self.proof_key = CONTROL_KEY            # 다르게 바꾸면 '커넥터인 척하는 프로그램'
        self.extra_health:dict = {}             # /health 에 더할 칸

        self.received:list = []                 # 받은 요청 전부 (주소, 머리글, 본문)
        self.broken:list = []                   # 약속과 다른 요청 · 답 => 끝낼 때 시험을 실패시킴
        self.works:list = []                    # 문서중앙화 일 (이름, 인자)
        self.work_count = 0
        self.delay_sec = 0.0                    # 일 하나에 걸리는 시간 (측정용)
        self.cut_at:set = set()                 # 몇 번째 일에서 '서버와 통신하지 못함'을 낼지

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), self._handler_class())
        self.server.daemon_threads = True
        self.url = f'http://127.0.0.1:{self.server.server_port}'
        threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True).start()
        self.write_home()

    def _add_samples(self):
        self.add(folder("T1", "내 폴더"), folder("D_003", "프로젝트"), folder("M1", "개인", "T1"),
                 folder("P1", "신제품 기획", "D_003"), folder("P2", "고객 제안", "D_003", rights=3),
                 folder("P1A", "재무", "P1"), folder("P1B", "회의", "P1"), folder("P1C", "인사비밀", "P1", has_password=True),
                 folder("P1D", "보기전용", "P1", rights=1), folder("P1E", "권한없음", "P1", rights=0),
                 folder("P1C1", "비밀아래", "P1C"), folder("P1A1", "2026", "P1A"),
                 file("F_M1", "메모.txt", "M1", "개인 메모"),
                 file("F1", "원가분석_v3.txt", "P1A", "원가는 100원이다.\n\n부품 2종의 공급처를 바꾼다."),
                 file("F2", "회의록_11월.txt", "P1B", "11월 회의\n\n원가 결정"), file("F3", "원가_연봉표.txt", "P1C", "비밀 연봉"),
                 file("F4", "원가_보기만.txt", "P1D", "보기만 됨"), file("F5", "원가_숨김.txt", "P1E", "숨김"),
                 file("F6", "원가_더깊은비밀.txt", "P1C1", "더 비밀"), file("F7", "원가그림.exe", "P1A", "MZ"),
                 file("F8", "제안 원가.txt", "P2", "제안서"), file("F11", "분기 원가.txt", "P1A1", "분기 원가 70원"))

    # 자료 폴더에 커넥터를 찾는 두 파일 쓰기
    def write_home(self):
        os.makedirs(self.home_folder, exist_ok=True)
        files = {"control.json": {"url": self.url, "key": CONTROL_KEY, "pid": os.getpid()},
                 "launch.json": {"command": [sys.executable, "-m", "없는_커넥터", "serve"]}}
        for name, values in files.items():
            assert is_same_shape(shape(values), shape(read_example(name.replace(".json", "_file"))["file"]))
            with open(os.path.join(self.home_folder, name), "w", encoding="utf-8") as f:
                json.dump(values, f, ensure_ascii=False)

    def close(self):
        self.server.shutdown()
        self.server.server_close()
        assert self.broken == []

    #==================================================================
    # 시험 도중에 바꾸기
    #==================================================================
    def add(self, *items):
        for item in items:
            if isinstance(item, Folder):
                self.folders[item.folder_id] = item
            else:
                self.files[item.file_id] = item

    def folder(self, folder_id:str)->Folder:
        return self.folders[folder_id]

    def file(self, file_id:str)->File:
        return self.files[file_id]

    def remove_file(self, file_id:str):
        del self.files[file_id]

    def move_file(self, file_id:str, new_folder:str):
        self.files[file_id].folder_id = new_folder

    # 새 버전을 올리면 목록에는 새 파일 ID 만 남는다
    def new_version(self, file_id:str, new_file_id:str, text:str):
        old = self.files.pop(file_id)
        self.add(file(new_file_id, old.name, old.folder_id, text))

    def reset_count(self, cut_at=()):
        self.received.clear()
        self.works.clear()
        self.work_count = 0
        self.cut_at = set(cut_at)

    def downloads(self)->list[str]:
        return [values[1] for name, values in self.works if name == "file"]

    #==================================================================
    # 볼 수 있는 것 · 읽을 수 있는 것
    #==================================================================
    def _chain(self, folder_id:str)->list[Folder] | None:
        chain:list = []
        while folder_id != "":
            if folder_id not in self.folders:
                return None
            chain.insert(0, self.folders[folder_id])
            folder_id = chain[0].parent
        return chain

    def _is_open(self, folder_id:str)->bool:
        chain = self._chain(folder_id)
        return chain is not None and all(row.rights & 1 and not row.has_password for row in chain)

    def _is_readable(self, item:File)->bool:
        if not self._is_open(item.folder_id):
            return False
        rights = item.rights if item.rights > 0 else self.folders[item.folder_id].rights
        return rights & 2 != 0

    def path_of(self, folder_id:str)->str:
        return "/" + "/".join(row.name for row in self._chain(folder_id))

    def _below(self, root_id:str)->list[str]:
        return [folder_id for folder_id in self.folders if self._is_open(folder_id) and root_id in [row.folder_id for row in self._chain(folder_id)]]

    # 색인할 수 있는 폴더 (맨 위의 '프로젝트' 자신은 빼고)
    def _open_folders(self)->list[str]:
        return [folder_id for folder_id in self.folders if folder_id != "D_003" and self._is_open(folder_id)]

    def _find_folder(self, text:str)->str:
        wanted = "".join(text.split()).strip("/")
        found:list = []
        for folder_id in self.folders:
            if self._is_open(folder_id):
                path = "".join(self.path_of(folder_id).split()).strip("/")
                if path == wanted or path.split("/", 1)[-1] == wanted:
                    found.append(folder_id)
        if len(found) != 1:
            raise MpowerError("refused", f'"{text}" 폴더를 찾지 못했습니다')
        return found[0]

    def _rows(self, folder_ids:list[str])->list[dict]:
        rows:list = []
        for folder_id in folder_ids:
            for item in self.files.values():
                if item.folder_id == folder_id and self._is_readable(item):
                    rows.append({"doc_id": doc_id_of(item.file_id), "folder_key": _key(folder_id), "file_id": item.file_id,
                                 "name": item.name, "folder_path": self.path_of(folder_id), "size": item.shown_size(),
                                 "fingerprint": item.fingerprint()})
        return rows

    #==================================================================
    # 문서중앙화 일 => HTTP 로도, 시험에서 바로도 부른다
    #==================================================================
    def _count(self, name:str, values):
        self.works.append((name, values))
        self.work_count += 1
        if self.delay_sec > 0:
            time.sleep(self.delay_sec)
        if self.work_count in self.cut_at:
            raise MpowerError("network", "서버와 통신하지 못했습니다 (시험)")

    def do_folders(self, text:str="")->dict:
        self._count("folders", text)
        ids = self._open_folders()
        if text != "":
            ids = [folder_id for folder_id in self._below(self._find_folder(text)) if folder_id in ids]
        return {"scope": make_scope(self.user), "folders": [_key(folder_id) for folder_id in ids], "is_cut": False}

    def do_check(self, files:list)->dict:
        self._count("check", files)
        alive:list = []
        for folder_key, file_id in files:
            item = self.files.get(file_id)
            if item is not None and _key(item.folder_id) == folder_key and self._is_readable(item):
                alive.append([folder_key, file_id])
        return {"files": alive}

    def do_list(self, text:str)->dict:
        self._count("list", text)
        root_id = self._find_folder(text)
        return {"scope": make_scope(self.user), "folder_path": self.path_of(root_id), "folder_key": _key(root_id),
                "files": self._rows(self._below(root_id)), "is_cut": False}

    def do_snapshot(self, folder_keys:list[str])->dict:
        self._count("snapshot", folder_keys)
        roots:dict = {}
        roots_of:dict = {}
        for folder_key in folder_keys:
            root_id = folder_key.removeprefix("0:")
            if root_id not in self.folders or not self._is_open(root_id):
                continue
            roots[folder_key] = self.path_of(root_id)
            for folder_id in self._below(root_id):
                roots_of.setdefault(_key(folder_id), []).append(folder_key)
        ids = [folder_key.removeprefix("0:") for folder_key in roots_of]
        opened:dict = {}
        for folder_id in ids:
            if not self.folders[folder_id].is_half_seen:
                opened[_key(folder_id)] = sorted(item.file_id for item in self.files.values() if item.folder_id == folder_id)
        return {"scope": make_scope(self.user), "is_cut": False, "roots": roots, "roots_of": roots_of, "files": self._rows(ids),
                "opened": opened}

    def do_file(self, folder_key:str, file_id:str)->bytes:
        self._count("file", (folder_key, file_id))
        item = self.files.get(file_id)
        if item is None or _key(item.folder_id) != folder_key or not self._is_readable(item):
            raise MpowerError("refused", "지금은 읽을 수 없는 파일입니다")
        body = item.body if len(item.body) > 0 else item.text
        return body if isinstance(body, bytes) else body.encode("utf-8")

    # 도구 → (글, 출처 목록)
    def do_tool(self, name:str, values:dict, grant:dict)->tuple[str, list]:
        self._count(name, values)
        evidence:list = []

        def line(item:File)->str:
            number = doc_id_of(item.file_id)
            grant["shown"][number] = item.file_id
            evidence.append({"doc_id": number, "title": item.name, "section_path": f'문서중앙화: {self.path_of(item.folder_id)}', "page": None})
            return f'[{number}] {item.name} · 1KB · {item.updated} · 김철수'
        if name == "mpower_read":
            item = self.files.get(grant["shown"].get(values["file"], ""))
            if item is None:
                raise MpowerError("refused", "목록이나 검색에 나온 적이 없는 파일 번호입니다")
            if not self._is_readable(item):
                raise MpowerError("denied", "지금은 읽을 수 없는 파일입니다")
            line(item)
            return f'[{values["file"]}] {item.name} · 문서중앙화 {self.path_of(item.folder_id)}\n{item.text[values["offset"]:]}', evidence

        text = values.get("folder", "").strip()
        if name == "mpower_list":
            parent = "" if text == "" else self._find_folder(text)
            lines = [f'문서중앙화 {"맨 위" if parent == "" else self.path_of(parent)} — 목록']
            for row in self.folders.values():
                if row.parent == parent and row.rights & 1:
                    lines.append(f'(폴더) {row.name} — 비밀번호 폴더라 안을 볼 수 없음' if row.has_password else f'#{len(lines)} (폴더) {row.name}')
            lines += [line(item) for item in self.files.values() if item.folder_id == parent and self._is_open(parent)]
            return "\n".join(lines), evidence

        ids = self._open_folders() if text == "" else self._below(self._find_folder(text))
        found:list = []
        for item in self.files.values():
            if item.folder_id in ids and any(word in item.name for word in values["query"].split()):
                found.append(f'{line(item)} (이름) — {self.path_of(item.folder_id)}')
        place = "내 폴더 · 프로젝트" if text == "" else self.path_of(self._find_folder(text))
        lines = [f'문서중앙화 {place} 에서 "{values["query"]}" — 파일 {len(found)}개, 이름이 맞는 폴더 0개'] + found
        if values.get("in_content"):            # 본문 검색이 안 되는 서버처럼
            lines.append("(이 서버에서는 본문 검색을 쓸 수 없어 이름에서만 찾았습니다)")
        if len(found) == 0:
            lines.append("찾은 것이 없습니다. 지어내지 말고 찾지 못했다고 알리세요.")
        return "\n".join(lines), evidence

    #==================================================================
    # 허용
    #==================================================================
    # 사람이 정한 것 → 되돌아갈 주소
    def decide(self, query:dict, person:Person)->str:
        assert query["client_id"] in self.clients and query["code_challenge_method"] == "S256" and query["resource"] == f'{self.url}/mcp'
        if person.decision != "allow":
            return f'{query["redirect_uri"]}?{urlencode({"error": "access_denied", "state": query["state"]})}'
        if self.user != person.user:            # 다른 사람으로 로그인하면 앞사람의 허용은 모두 끊김
            self.grants.clear()
            self.user = person.user
        code = f'SECRETCODE{len(self.codes) + 1}'
        can_index = query.get("scope") == "index" and person.picks_index
        self.codes[code] = {"client_id": query["client_id"], "challenge": query["code_challenge"], "can_index": can_index, "shown": {}}
        return f'{query["redirect_uri"]}?{urlencode({"code": code, "state": query["state"]})}'

    def _token(self, form:dict)->tuple[int, str, dict]:
        grant = None
        if form["grant_type"] == "authorization_code":
            grant = self.codes.pop(form["code"], None)
            made = base64.urlsafe_b64encode(hashlib.sha256(form["code_verifier"].encode()).digest()).decode().rstrip("=")
            if grant is None or made != grant["challenge"]:
                grant = None
        else:
            for key, row in list(self.grants.items()):
                if row["renew"] == form["refresh_token"]:
                    grant = self.grants.pop(key)
        if grant is None or grant["client_id"] != form["client_id"]:
            return 400, "token_failed", {"error": "invalid_grant", "error_description": "시험"}
        self.key_count += 1
        number = self.key_count
        key = f'SECRETKEY{number}'
        grant["renew"], grant["is_expired"] = f'SECRETRENEW{number}', False
        self.grants[key] = grant
        answer = {"access_token": key, "token_type": "Bearer", "expires_in": 3600, "refresh_token": grant["renew"]}
        if grant["can_index"]:
            return 200, "token_index", {**answer, "scope": "index"}
        return 200, "token", answer

    # 연결 키의 기한을 지나게 하기
    def expire_keys(self):
        for grant in self.grants.values():
            grant["is_expired"] = True

    #==================================================================
    # 주소마다 할 일
    # -out: (상태 번호, 모양을 견줄 예시 이름, 답)
    #==================================================================
    def _route(self, path:str, headers:dict, body:bytes)->tuple[int, str, dict | bytes]:
        parts = urlsplit(path)
        if parts.path == "/health":
            nonce = parse_qs(parts.query)["nonce"][0]
            proof = hmac.new(self.proof_key.encode(), nonce.encode(), hashlib.sha256).hexdigest()
            answer = {"app": "mpower-connector", "version": "0.2.0", "contract": self.contract, "proof": proof, **self.extra_health}
            if self.contract is None:
                del answer["contract"]
            return 200, "" if self.contract is None or len(self.extra_health) > 0 else "health", answer
        if parts.path.startswith("/control/"):
            assert headers["X-Control-Key"] == CONTROL_KEY
            if parts.path == "/control/open":
                return 200, "control_open", {"url": f'{self.url}/open?ticket=SECRETTICKET'}
            return 200, "control_status", {"server": self.server_url, "logged_in": self.user != "", "programs": []}
        if parts.path == "/register":
            values = json.loads(body)
            client_id = f'client-{len(self.clients) + 1}'
            self.clients[client_id] = values["client_name"]
            name = "register_index" if values.get("scope") == "index" else "register"
            return 201, name, {**values, "application_type": "native", "client_id": client_id, "client_id_issued_at": int(time.time())}
        if parts.path in ["/token", "/revoke"]:
            form = {name: texts[0] for name, texts in parse_qs(body.decode(), keep_blank_values=True).items()}      # 이름 → 첫 값
            if parts.path == "/token":
                return self._token(form)
            self.grants = {key: grant for key, grant in self.grants.items() if grant["renew"] != form["token"]}
            return 200, "", b""
        return self._work(path=parts.path, headers=headers, values=json.loads(body))

    def _work(self, path:str, headers:dict, values:dict)->tuple[int, str, dict | bytes]:
        grant = self.grants.get(headers.get("Authorization", "").removeprefix("Bearer "))
        if grant is None or grant["is_expired"]:
            return 401, "index_not_approved", {"code": "not_approved", "message": "연결이 끊겼거나 허용의 기한이 지났습니다"}
        if path == "/mcp":
            params = values["params"]
            try:
                text, evidence = self.do_tool(name=params["name"], values=params["arguments"], grant=grant)
            except MpowerError as e:
                text, evidence = f'오류: {e.message}. 추측해서 답하지 마세요.', []
            result = {"_meta": {"mpower-connector/evidence": evidence}, "content": [{"type": "text", "text": text}],
                      "isError": text.startswith("오류:")}
            return 200, "tool_search", {"jsonrpc": "2.0", "id": values["id"], "result": result}
        if not grant["can_index"]:
            return 403, "index_denied", {"code": "denied", "message": "색인을 허락받지 않은 연결입니다"}
        try:
            if path == "/index/folders":
                return 200, "index_folders", self.do_folders(values.get("folder", ""))
            if path == "/index/check":
                return 200, "index_check", self.do_check(values["files"])
            if path == "/index/list":
                return 200, "index_list", self.do_list(values["folder"])
            if path == "/index/snapshot":
                return 200, "index_snapshot", self.do_snapshot(values["folders"])
            assert path == "/index/file" and len(values["files"]) == 1
            return 200, "", self.do_file(*values["files"][0])
        except MpowerError as e:
            status, name = (409, "index_refused") if e.code in ["refused", "denied"] else (503, "index_failed")
            return status, name, {"code": e.code, "message": e.message}

    def _handler_class(fake):
        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                headers = dict(self.headers.items())
                # urllib 은 머리글 이름의 첫 글자만 크게 보냄 ('X-control-key') => 약속에 적은 이름으로
                names = {name.lower(): name for name in ["X-Control-Key", "Authorization"]}
                headers = {names.get(name.lower(), name): value for name, value in headers.items()}
                fake.received.append((self.path, headers, body))
                try:
                    status, example_name, answer = fake._route(path=self.path, headers=headers, body=body)
                    if example_name != "":                      # 약속의 예시와 모양이 같은지
                        example = read_example(example_name)["response"]
                        assert status == example["status"] and is_same_shape(shape(answer), shape(example["json"])), (example_name, answer)
                except Exception as e:
                    fake.broken.append((self.path, repr(e)))
                    raise
                data = answer if isinstance(answer, bytes) else json.dumps(answer, ensure_ascii=False).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/octet-stream" if isinstance(answer, bytes) else "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
            do_POST = do_GET
        return Handler


#######################################################################################################
# HTTP 를 거치지 않고 바로 부르는 문 (색인기 · 검색기만 시험할 때) — MpowerSource · MpowerGate 포트
#######################################################################################################
class DirectSource:
    def __init__(self, connector:FakeConnector):
        self.connector = connector
        self.asked:list = []                    # 읽어도 되는지 물은 값들

    async def index_list(self, folder):
        return MpowerListing.model_validate(self.connector.do_list(folder))

    async def index_snapshot(self, folders):
        return MpowerSnapshot.model_validate(copy.deepcopy(self.connector.do_snapshot(folders)))

    async def index_file(self, folder_key, file_id):
        return self.connector.do_file(folder_key, file_id)

    async def index_folders(self, folder=""):
        return MpowerFolders.model_validate(self.connector.do_folders(folder))

    async def index_check(self, files):
        self.asked.append(list(files))
        return [tuple(row) for row in self.connector.do_check(files)["files"]]
