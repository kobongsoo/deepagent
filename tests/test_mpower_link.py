#----------------------------------------------------------------------
# 커넥터에 붙는 코드 시험 — 진짜 확인 · 약속 번호 · 연결 키 (DA-007 SC-007, US3 · US5)
#----------------------------------------------------------------------
import hashlib
import json
import os
import sys
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlsplit

import pytest

from da_adapters import CONTRACT, ConnectorHome, ConnectorLink, LinkError, mpower_link
from da_core import MpowerFolders, MpowerListing, MpowerSnapshot
from fake_connector import CONTROL_KEY, EXAMPLES_DIR, FakeConnector, Person, read_example

# 나란히 있는 커넥터 프로젝트의 원본 (없으면 견주지 않음)
PROJECT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ORIGINAL_DIR = os.path.join(os.path.dirname(PROJECT_DIR), "mpower-connector", "contract", "examples")


@pytest.fixture
def server(tmp_path):
    fake = FakeConnector(tmp_path / "home")
    yield fake
    fake.close()


@pytest.fixture
def link(server):
    person = Person()
    person.connector = server
    made = ConnectorLink(home=ConnectorHome(server.home_folder), program="deepagent", open_browser=person.open_browser)
    made.person = person
    return made


# 확인용 값 · 연결 키 · 허용 요청이 하나도 가지 않았는지
def sent_paths(server)->list[str]:
    for path, headers, body in server.received:
        assert CONTROL_KEY not in str(headers) + body.decode(), path
        assert "Authorization" not in headers, path
    return sorted(set(path.split("?")[0] for path, _, _ in server.received))


#######################################################################################################
# 약속 번호 (US3)
#######################################################################################################
WRONG = [(0, "커넥터를 새로 설치하세요"), (None, "커넥터를 새로 설치하세요"), ("1", "커넥터를 새로 설치하세요"), (True, "커넥터를 새로 설치하세요"),
         (CONTRACT + 1, "deepagent를 새로 설치하세요")]


@pytest.mark.parametrize("number, message", WRONG)
def test_wrong_contract_stops_before_anything_is_sent(server, link, number, message):
    server.contract = number
    server.extra_health = {"x": 1}                                      # 예시와 견주지 않게
    for work in [link.request_approval, lambda: link.control("status"), lambda: link.control("open")]:
        with pytest.raises(LinkError, match=message) as error:
            work()
        assert error.value.code == "wrong_contract"
    assert sent_paths(server) == ["/health"] and link.person.pages == []


# 연결한 뒤에 커넥터가 다른 판으로 바뀌어도 키를 보내지 않음
@pytest.mark.parametrize("number, message", WRONG)
def test_contract_is_checked_on_every_request(server, link, number, message):
    link.asks_index = True
    link.request_approval(timeout_sec=10)
    server.reset_count()
    server.contract = number
    server.extra_health = {"x": 1}
    for work in [lambda: link.call_tool("mpower_list", {}), link.index_folders, lambda: link.index_check([("0:P1A", "F1")])]:
        with pytest.raises(LinkError, match=message):
            work()
    link.revoke()
    assert sent_paths(server) == ["/health"]


# 같은 번호면 되고, 모르는 칸이 더 있어도 됨
def test_same_contract_works_with_unknown_fields(server, link):
    server.extra_health = {"새 칸": {"a": [1]}}
    link.asks_index = True
    link.request_approval(timeout_sec=10)
    assert link.can_index() and link.call_tool("mpower_list", {})["isError"] is False
    assert len(link.index_folders()["folders"]) > 0


#######################################################################################################
# 진짜 커넥터인지 · 주소
#######################################################################################################
def test_program_pretending_to_be_connector_gets_nothing(server, link):
    link.request_approval(timeout_sec=10)
    server.reset_count()
    server.proof_key = "다른값"
    for work in [lambda: link.call_tool("mpower_list", {}), lambda: link.control("status")]:
        with pytest.raises(LinkError, match="꺼져"):
            work()
    assert sent_paths(server) == ["/health"]


@pytest.mark.parametrize("control", [{}, {"url": "http://evil.example.com:1", "key": "k"}, {"url": "http://127.0.0.1.evil.example.com:1", "key": "k"},
                                     {"url": "https://127.0.0.1:1", "key": "k"}, {"url": "http://127.0.0.1:1", "key": ""}, []])
def test_odd_control_file_is_not_followed(tmp_path, control, monkeypatch):
    (tmp_path / "control.json").write_text(json.dumps(control), encoding="utf-8")
    link = ConnectorLink(home=ConnectorHome(str(tmp_path)), program="x")
    asked:list = []
    monkeypatch.setattr(link._opener, "open", lambda *args, **options: asked.append(args))
    with pytest.raises(LinkError, match="꺼져"):
        link.find_url()
    assert asked == []


# 환경변수의 프록시로 나가지 않음
def test_proxy_is_not_used(link, monkeypatch):
    for name in ["http_proxy", "HTTP_PROXY", "all_proxy"]:
        monkeypatch.setenv(name, "http://127.0.0.1:9")
    again = ConnectorLink(home=link.home, program="deepagent", open_browser=link.open_browser)
    again.request_approval(timeout_sec=10)
    assert again.call_tool("mpower_list", {})["isError"] is False


# 다른 주소로 넘기는 답을 따라가지 않음 => 연결 키가 새지 않게
def test_redirect_is_not_followed(server, link):
    link.request_approval(timeout_sec=10)
    received:list = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            received.append(dict(self.headers))
            self.send_response(200)
            self.end_headers()
        do_POST = do_GET
    other = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=other.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True).start()
    status, _ = link._post(f'{server.url}/health?nonce=x', data=b"", headers={})
    assert status == 200

    class Redirect(Handler):
        def do_POST(self):
            self.send_response(302)
            self.send_header("Location", f'http://127.0.0.1:{other.server_port}/')
            self.end_headers()
    turning = HTTPServer(("127.0.0.1", 0), Redirect)
    threading.Thread(target=turning.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True).start()
    status, _ = link._post(f'http://127.0.0.1:{turning.server_port}/mcp', data=b"", headers={"Authorization": "Bearer x"})
    assert status == 302 and received == []
    for running in [other, turning]:
        running.shutdown()
        running.server_close()


#######################################################################################################
# 켜기 (US5-2)
#######################################################################################################
def test_not_installed(tmp_path):
    link = ConnectorLink(home=ConnectorHome(str(tmp_path / "없음")), program="x")
    with pytest.raises(LinkError, match="커넥터를 설치해 한 번 켠 뒤"):
        link.request_approval()
    assert not os.path.exists(tmp_path / "없음")


# 켜는 명령이 예전 위치를 가리키면 이유 없이 기다리지 않고 알림
@pytest.mark.parametrize("command", [[sys.executable, "-m", "없는_모듈", "serve"], ["/없는/위치/커넥터", "serve"]])
def test_old_launch_command_is_told_soon(tmp_path, monkeypatch, command):
    monkeypatch.setattr(mpower_link, "EXIT_WAIT_SEC", 0.1)
    (tmp_path / "launch.json").write_text(json.dumps({"command": command}), encoding="utf-8")
    started = time.monotonic()
    with pytest.raises(LinkError, match="커넥터를 한 번 직접 켜세요") as error:
        ConnectorLink(home=ConnectorHome(str(tmp_path)), program="x").start_if_needed()
    assert error.value.code == "not_running" and time.monotonic() - started < 10


def test_server_not_registered_opens_setup(server, link):
    server.server_url = ""
    with pytest.raises(LinkError, match="등록하지 않았습니다") as error:
        link.request_approval()
    assert error.value.code == "no_server"
    deadline = time.monotonic() + 5
    while len(link.person.pages) == 0 and time.monotonic() < deadline:
        time.sleep(0.01)
    assert "/open?ticket=" in link.person.pages[0]["url"]


#######################################################################################################
# 허용 · 연결 키
#######################################################################################################
# 다른 프로그램이 되돌아올 주소로 먼저 끼어들어도 받지 않음 (state 가 다름)
def test_answer_with_wrong_state_is_ignored(server, link):
    statuses:list = []

    def cut_in(url:str):
        back = parse_qs(urlsplit(url).query)["redirect_uri"][0]
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        for query in ["code=STOLEN&state=x", "code=STOLEN"]:
            try:
                opener.open(f'{back}?{query}', timeout=5).close()
                statuses.append(200)
            except urllib.error.HTTPError as e:
                statuses.append(e.code)
        link.person.open_browser(url)

    def open_browser(url:str)->bool:
        threading.Thread(target=cut_in, args=(url,), daemon=True).start()
        return True
    link.open_browser = open_browser
    link.request_approval(timeout_sec=10)
    assert len(statuses) == 2 and link.has_key()
    assert not any(b"STOLEN" in body for _, _, body in server.received)


def test_denied_by_user(link):
    link.person.decision = "deny"
    with pytest.raises(LinkError, match="거절") as error:
        link.request_approval(timeout_sec=10)
    assert error.value.code == "denied" and not link.has_key()


@pytest.mark.parametrize("asks_index, picks_index, expected", [(False, True, False), (True, False, False), (True, True, True)])
def test_index_needs_its_own_consent(link, asks_index, picks_index, expected):
    link.asks_index, link.person.picks_index = asks_index, picks_index
    link.request_approval(timeout_sec=10)
    assert link.person.pages[0]["asks_index"] is asks_index and link.can_index() is expected
    if not expected:
        with pytest.raises(LinkError) as error:
            link.index_folders()
        assert error.value.code == "denied"


def test_key_is_renewed_once_and_then_given_up(server, link):
    link.request_approval(timeout_sec=10)
    old_key = link.keys["key"]
    server.expire_keys()
    assert link.call_tool("mpower_list", {})["isError"] is False and link.keys["key"] != old_key
    server.grants.clear()                                               # 사용자가 커넥터 화면에서 끊음
    with pytest.raises(LinkError) as error:
        link.call_tool("mpower_list", {})
    assert error.value.code == "not_approved" and not link.has_key()


# 키는 메모리에만 있고, 커넥터의 자료 폴더에 아무것도 쓰지 않음
def test_keys_are_only_in_memory(server, link):
    before = sorted(os.listdir(server.home_folder))
    link.request_approval(timeout_sec=10)
    link.call_tool("mpower_list", {})
    assert sorted(os.listdir(server.home_folder)) == before == ["control.json", "launch.json"]
    for name in before:
        with open(os.path.join(server.home_folder, name), encoding="utf-8") as f:
            assert link.keys["key"] not in f.read()
    link.revoke()
    assert server.grants == {} and not link.has_key()


def test_index_errors_have_their_own_codes(server, link):
    link.asks_index = True
    link.request_approval(timeout_sec=10)
    for cut_at, code in [([], "refused"), ([1], "failed")]:
        server.reset_count(cut_at=cut_at)
        with pytest.raises(LinkError) as error:
            link.index_file("0:P1C", "F3")
        assert error.value.code == code


#######################################################################################################
# 예시를 제대로 읽는지 · 사본이 원본과 같은지
#######################################################################################################
# 예시의 답을 그대로 주는 연결
def link_answering(monkeypatch, name:str)->ConnectorLink:
    response = read_example(name)["response"]
    body = response["bytes_utf8"].encode() if "bytes_utf8" in response else json.dumps(response["json"]).encode()
    link = ConnectorLink(home=ConnectorHome("/없음"), program="x")
    link.keys = {"key": "k", "renew": "r", "client_id": "c", "can_index": True}
    monkeypatch.setattr(link, "find_url", lambda: "http://127.0.0.1:1")
    monkeypatch.setattr(link, "_post", lambda url, data, headers, timeout_sec=30: (response["status"], body))
    return link


def test_examples_are_read(monkeypatch):
    listing = MpowerListing.model_validate(link_answering(monkeypatch, "index_list").index_list("신제품 기획"))
    assert listing.files[0].doc_id.startswith("m_") and listing.files[0].folder_path == "/프로젝트/신제품 기획/재무"
    snapshot = MpowerSnapshot.model_validate(link_answering(monkeypatch, "index_snapshot").index_snapshot(["0:P1"]))
    assert snapshot.roots == {"0:P1": "/프로젝트/신제품 기획"} and "F1" in snapshot.opened["0:P1A"]
    folders = MpowerFolders.model_validate(link_answering(monkeypatch, "index_folders").index_folders())
    assert folders.scope == listing.scope and "0:P1A" in folders.folders
    assert link_answering(monkeypatch, "index_check").index_check([("0:P1A", "F1"), ("0:P1C", "F3")]) == [("0:P1A", "F1")]
    assert "100원" in link_answering(monkeypatch, "index_file").index_file("0:P1A", "F1").decode()
    result = link_answering(monkeypatch, "tool_read").call_tool("mpower_read", {})
    assert "100원" in result["content"][0]["text"] and result["_meta"][mpower_link.EVIDENCE_KEY][0]["title"] == "원가분석_v3.txt"
    assert link_answering(monkeypatch, "tool_error").call_tool("mpower_read", {})["isError"] is True


@pytest.mark.parametrize("name, code", [("index_not_approved", "not_approved"), ("index_denied", "denied"), ("index_refused", "refused"),
                                        ("index_failed", "failed"), ("index_wrong_shape", "failed"), ("tool_not_approved", "not_approved")])
def test_failure_examples_are_read(monkeypatch, name, code):
    link = link_answering(monkeypatch, name)
    with pytest.raises(LinkError) as error:
        link.call_tool("mpower_list", {}) if name.startswith("tool") else link.index_folders()
    assert error.value.code == code


# 양쪽이 따로 만드는 값은 예시와 정확히 같아야 함
def test_made_values_are_exact():
    confirm = read_example("confirm_text")
    assert mpower_link._confirm_text(confirm["code_challenge"]) == confirm["text"]


def test_proof_of_the_example_is_accepted(tmp_path, monkeypatch):
    proof, health = read_example("proof"), read_example("health")["response"]["json"]
    (tmp_path / "control.json").write_text(json.dumps(read_example("control_file")["file"]), encoding="utf-8")
    link = ConnectorLink(home=ConnectorHome(str(tmp_path)), program="x")

    class Answer:
        def __enter__(self): return self
        def __exit__(self, *args): return None
        def read(self, size): return json.dumps(health).encode()
    monkeypatch.setattr(mpower_link.secrets, "token_hex", lambda size: proof["nonce"])
    monkeypatch.setattr(link._opener, "open", lambda *args, **options: Answer())
    assert link._find_running().contract == CONTRACT == health["contract"] and health["proof"] == proof["proof"]


# 커넥터 프로젝트가 나란히 있으면 예시의 사본이 원본과 같은지 (다르면 contract/examples 를 다시 복사)
def test_copied_examples_equal_the_original():
    if not os.path.isdir(ORIGINAL_DIR):
        pytest.skip("커넥터 프로젝트가 옆에 없음")

    def digests(folder:str)->dict:
        result:dict = {}
        for name in os.listdir(folder):
            with open(os.path.join(folder, name), "rb") as f:
                result[name] = hashlib.sha256(f.read()).hexdigest()
        return result
    assert digests(EXAMPLES_DIR) == digests(ORIGINAL_DIR)
