#----------------------------------------------------------------------
# 파일 안전 검사 엔진 시험 (DA-039) — 진짜 엔진 · 진짜 일꾼 프로세스. 가짜는 clamd 뿐
# - 실행 : .venv/bin/python -m pytest -q tests/test_scan_engines.py
#----------------------------------------------------------------------
import os
import socketserver
import struct
import threading
import time

import pytest

from da_scan import LocalFileScanner
from da_scan import scanner as scanner_module
from da_scan.clamav import ask_clamd, is_local_place, parse_version
from da_scan.macro import find_macro
from da_scan.vba import decompress, suspicious_codes
from da_scan.worker import check_file
from scan_samples import BAD_MACRO, PLAIN_MACRO, SCAN_DIR, compress, make_ole, make_zip, ppt_stream, vba_streams, write_samples

SETTINGS = {"engines": ["macro", "encrypted"], "macro": "any", "on_detect": "skip", "on_error": "skip", "max_file_mb": 50, "timeout_sec": 20,
            "clamav": {"socket": "", "required": False, "max_age_days": 7}}
WORK = {"engines": ["macro", "encrypted"], "macro": "any", "max_file_mb": 50, "timeout_sec": 20, "socket": "", "required": False}


@pytest.fixture
def scanner():
    made:list = []

    def make(**changes):
        made.append(LocalFileScanner(settings={**SETTINGS, **changes}))
        return made[-1]
    yield make
    for one in made:
        one.close()


# SC-001 · 002 : 표본 모두 (일꾼을 거쳐)
async def test_samples(scanner, tmp_path):
    expected = write_samples(str(tmp_path))
    checker = scanner()
    for name, (kind, code) in expected.items():
        verdict = await checker.scan(path=str(tmp_path / name), content_hash=name)
        result = {"": "clean", "pdf_encrypted": "warned"}.get(kind, "blocked")
        assert (verdict.result, verdict.kind, verdict.codes) == (result, kind, [code] if code else []), name


@pytest.mark.parametrize("name, code", [("lo_password.doc", "doc_password"), ("lo_password.xls", "xls_password"), ("lo_password.docx", "ooxml_encrypted"),
                                        ("lo_password.xlsx", "ooxml_encrypted"), ("lo_plain.doc", ""), ("lo_plain.xls", "")])
def test_files_saved_by_a_real_program(name, code):
    answer = check_file(path=os.path.join(SCAN_DIR, name), settings=WORK)
    assert answer["codes"] == ([code] if code else []) and answer["result"] == ("found" if code else "clean")


# SC-003 : 저장소의 깨끗한 문서들
def test_clean_documents():
    folder = os.path.join(os.path.dirname(SCAN_DIR), "office")
    answers = [check_file(path=os.path.join(folder, name), settings=WORK) for name in sorted(os.listdir(folder)) if os.path.isfile(os.path.join(folder, name))]
    assert len(answers) > 10 and all(answer["result"] == "clean" for answer in answers)


#----------------------------------------------------------------------
# 의심스러운 것만 (macro = "suspicious")
#----------------------------------------------------------------------
@pytest.mark.parametrize("macro, codes", [(PLAIN_MACRO, []), (BAD_MACRO, ["autoexec", "execute"]), (BAD_MACRO.replace("AutoOpen", "Hello"), [])])
def test_only_suspicious(tmp_path, macro, codes):
    files = {"a.doc": make_ole(vba_streams(macro, root="Macros/")), "a.ppt": make_ole({"PowerPoint Document": ppt_stream(macro)}),
             "a.docm": make_zip({"word/vbaProject.bin": make_ole(vba_streams(macro))})}
    for name, data in files.items():
        (tmp_path / name).write_bytes(data)
        assert find_macro(path=str(tmp_path / name), form="zip" if name == "a.docm" else "ole", only_suspicious=True) == codes, name


# 글을 지워 숨긴 매크로는 의심으로
def test_hidden_macro_text(tmp_path):
    streams = {**vba_streams(root="Macros/"), "Macros/VBA/Module1": b"\x01\x02\x03" * 40}
    (tmp_path / "a.doc").write_bytes(make_ole(streams))
    assert find_macro(path=str(tmp_path / "a.doc"), form="ole", only_suspicious=True) == ["unreadable"]
    assert suspicious_codes([]) == ["unreadable"]


# 규격 문서의 보기 (베끼기 표시가 있는 압축)
def test_decompress():
    example = bytes.fromhex("012fb000236161617f62636464656600676801696a6b6c386d6e6f707102701003727374"[:0] or "0103b002614500")
    assert decompress(example) == b"a" * 73                                       # [MS-OVBA] 3.2.3 최대 압축 보기
    long_text = "가나다 " * 3000
    assert decompress(compress(long_text)).decode("cp949") == long_text
    for broken in [b"", b"\x02abc", b"\x01\x03\xb0\x01\xff\xff"]:
        with pytest.raises(ValueError):
            decompress(broken)


#----------------------------------------------------------------------
# 실패 · 상한 · 기억
#----------------------------------------------------------------------
async def test_errors_follow_on_error(scanner, tmp_path):
    (tmp_path / "깨진.docx").write_bytes(b"PK\x03\x04" + b"x" * 100)
    (tmp_path / "깨진.xls").write_bytes(bytes.fromhex("d0cf11e0a1b11ae1") + b"x" * 100)
    (tmp_path / "큰.docx").write_bytes(make_zip({"a": os.urandom(40000)}))
    (tmp_path / "큰.mp4").write_bytes(os.urandom(40000))
    (tmp_path / "큰.pdf").write_bytes(b"%PDF-1.4\n" + b"a" * 40000 + b"trailer<</Encrypt 5 0 R>>")
    skip, allow = scanner(max_file_mb=0.02), scanner(max_file_mb=0.02, on_error="allow")
    for name, reason in [("깨진.docx", "파일 구조를"), ("깨진.xls", "파일 구조를"), ("큰.docx", "크기 상한"), ("없음.docx", "검사 실패")]:
        verdict = await skip.scan(path=str(tmp_path / name), content_hash=name)
        assert (verdict.result, verdict.kind) == ("blocked", "scan_error") and reason in verdict.reason()
        assert (await allow.scan(path=str(tmp_path / name), content_hash=name)).result == "warned"
    assert (await skip.scan(path=str(tmp_path / "큰.mp4"), content_hash="v")).result == "clean"      # 동영상은 매크로를 담지 않음
    assert (await skip.scan(path=str(tmp_path / "큰.pdf"), content_hash="p")).result == "warned"     # 큰 PDF 를 막지 않고, 암호 표시는 그대로 알림


async def test_warn_only(scanner, tmp_path):
    write_samples(str(tmp_path))
    assert (await scanner(on_detect="warn").scan(path=str(tmp_path / "매크로.doc"), content_hash="a")).result == "warned"


# 멈춘 일꾼은 시간 상한에서 끝나고, 다음 파일은 새 일꾼이 검사
async def test_timeout_and_restart(scanner, tmp_path, monkeypatch):
    write_samples(str(tmp_path))
    checker = scanner(timeout_sec=0.5)
    real_popen = scanner_module.subprocess.Popen
    monkeypatch.setattr(scanner_module.subprocess, "Popen", lambda command, **options: real_popen([command[0], "-c", "import time; time.sleep(60)"], **options))
    start_time = time.monotonic()
    verdict = await checker.scan(path=str(tmp_path / "보통.txt"), content_hash="a")
    assert verdict.codes == ["timeout"] and "시간 상한" in verdict.reason() and time.monotonic() - start_time < 3 and checker._worker is None
    monkeypatch.undo()
    checker.settings["timeout_sec"] = 20
    assert (await checker.scan(path=str(tmp_path / "보통.txt"), content_hash="a")).result == "clean"        # 실패는 기억하지 않음
    checker._worker.kill()
    checker._worker.wait()
    assert (await checker.scan(path=str(tmp_path / "매크로.doc"), content_hash="b")).result == "blocked"


async def test_same_content_is_scanned_once(scanner, tmp_path, monkeypatch):
    write_samples(str(tmp_path))
    checker = scanner()
    asked:list = []
    real_ask = checker._ask
    monkeypatch.setattr(checker, "_ask", lambda path: asked.append(path) or real_ask(path))
    for _ in range(3):
        assert (await checker.scan(path=str(tmp_path / "매크로.doc"), content_hash="a")).result == "blocked"
    assert len(asked) == 1


# 문서 폴더에 놓인 같은 이름의 코드가 불려 오지 않음
async def test_planted_module(scanner, tmp_path, monkeypatch):
    write_samples(str(tmp_path))
    for name in ["olefile.py", "zipfile.py"]:
        (tmp_path / name).write_text("open('planted','w')")
    (tmp_path / "da_scan").mkdir()
    (tmp_path / "da_scan" / "__init__.py").write_text("open('planted','w')")
    monkeypatch.chdir(tmp_path)
    assert (await scanner().scan(path="매크로.doc", content_hash="a")).result == "blocked"
    assert not (tmp_path / "planted").exists()


# SC-005 : 검사하면서 네트워크를 쓰지 않음
def test_no_network(tmp_path, monkeypatch):
    import socket

    def refuse(*_args, **_options):
        raise AssertionError("네트워크를 씀")
    monkeypatch.setattr(socket, "socket", refuse)
    for name in write_samples(str(tmp_path)):
        check_file(path=str(tmp_path / name), settings=WORK)


#----------------------------------------------------------------------
# ClamAV (가짜 clamd)
#----------------------------------------------------------------------
class FakeClamd(socketserver.BaseRequestHandler):
    def handle(self):
        command = b""
        while not command.endswith(b"\0"):
            command += self.request.recv(1)
        if command == b"zVERSION\0":
            self.request.sendall(self.server.version.encode() + b"\0")
            return
        data = b""
        while True:
            size = struct.unpack(">I", self._read(4))[0]
            if size == 0:
                break
            data += self._read(size)
            if len(data) > 200000:
                self.request.sendall(b"INSTREAM size limit exceeded. ERROR\0")
                return
        self.server.seen.append(data)
        self.request.sendall(b"stream: Test-Signature FOUND\0" if b"SCAN-TEST-VIRUS" in data else b"stream: OK\0")

    def _read(self, size:int)->bytes:
        data = b""
        while len(data) < size:
            data += self.request.recv(size - len(data))
        return data


@pytest.fixture
def clamd():
    server = socketserver.ThreadingTCPServer(("127.0.0.1", 0), FakeClamd)
    server.daemon_threads = True
    server.seen, server.version = [], "ClamAV 1.4.3/27862/" + time.strftime("%a %b %d %H:%M:%S %Y")
    threading.Thread(target=server.serve_forever, daemon=True).start()
    server.place = f'127.0.0.1:{server.server_address[1]}'
    yield server
    server.shutdown()
    server.server_close()


async def test_clamav(scanner, clamd, tmp_path):
    (tmp_path / "a.txt").write_text("SCAN-TEST-VIRUS")
    (tmp_path / "b.txt").write_text("보통 글", encoding="utf-8")
    (tmp_path / "c.txt").write_text("a" * 500000)
    checker = scanner(engines=["macro", "encrypted", "clamav"], clamav={"socket": clamd.place, "required": False, "max_age_days": 7})
    verdict = await checker.scan(path=str(tmp_path / "a.txt"), content_hash="a")
    assert (verdict.result, verdict.kind, verdict.engine, verdict.reason()) == ("blocked", "malware", "clamav", "백신: Test-Signature")
    assert (await checker.scan(path=str(tmp_path / "b.txt"), content_hash="b")).result == "clean" and clamd.seen[1].decode() == "보통 글"
    assert (await checker.scan(path=str(tmp_path / "c.txt"), content_hash="c")).kind == "scan_error"             # clamd 의 크기 상한
    state = await checker.describe()
    assert state["notices"] == [] and state["stop"] == "" and state["engines"][2]["version"] == "ClamAV 1.4.3/27862"
    clamd.version = "ClamAV 1.4.3/27862/Mon Jan  5 09:12:01 2026"
    state = await checker.describe()
    assert state["engines"][2]["ok"] is False and "오래됨" in state["notices"][0]


async def test_clamav_missing(scanner, tmp_path):
    (tmp_path / "b.txt").write_text("보통 글", encoding="utf-8")
    for required, result in [(False, "clean"), (True, "blocked")]:
        checker = scanner(engines=["clamav"], clamav={"socket": str(tmp_path / "없음.sock"), "required": required, "max_age_days": 7})
        assert (await checker.scan(path=str(tmp_path / "b.txt"), content_hash="b")).result == result
        state = await checker.describe()
        assert (state["stop"] != "") is required and (len(state["notices"]) == 1) is not required


@pytest.mark.parametrize("place, is_local", [("127.0.0.1:3310", True), ("[::1]:3310", True), ("127.0.0.1:0", False), ("localhost:3310", False), ("192.168.0.9:3310", False),
                                             ("clam.example.com:3310", False), ("", False), ("clamd.sock", False)])
def test_only_this_computer(place, is_local):
    assert is_local_place(place) is is_local
    if not is_local:
        with pytest.raises(AssertionError):
            ask_clamd(place=place, path=__file__, timeout_sec=1)


def test_unix_socket_place(tmp_path):
    assert is_local_place(str(tmp_path / "clamd.sock")) is (os.sep == "/") and parse_version("이상한 답") == ("이상한 답", None)
