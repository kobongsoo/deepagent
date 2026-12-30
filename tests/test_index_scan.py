#----------------------------------------------------------------------
# 색인 · 읽기 전 안전 검사 시험 (DA-039) — 가짜 검사기 · 가짜 저장소. 엔진은 test_scan_engines.py
# - 실행 : .venv/bin/python -m pytest -q tests/test_index_scan.py
#----------------------------------------------------------------------
import json
import os
import sqlite3
from types import SimpleNamespace

import pytest

from da_adapters import UniIndexer, scan_then_index
from da_app import parse_cli
from da_app.app import App
from da_app.config import DEFAULT_CONFIG_PATH, load_config, scan_settings
from da_app.doctor import _scan_row
from da_app.parse_issues import ParseIssueBook
from da_app.registry import load_blocks
from da_app.scan_record import RecordingScanner
from da_core import ConfigError, PortError, ScanVerdict, canonical_path
from da_index import Indexer, make_doc_id
from da_tool_index import format_report
from fakes import FakeEmbedder, FakeParser, FakeStore
from scan_samples import make_ole, vba_streams
from test_document import setup  # noqa: F401
from test_policy import setup as setup_config  # noqa: F401
from test_uni_store import _needs_library, config  # noqa: F401
from test_web_media import Web

MACRO = make_ole(vba_streams(root="Macros/"))


# 파일 이름에 든 낱말로 판정하는 가짜
class FakeScanner:
    def __init__(self, stop=""):
        self.seen:list = []
        self.stop = stop

    def fingerprint(self):
        return "v1"

    async def describe(self):
        return {"engines": [], "notices": ["알릴 것"], "stop": self.stop}

    async def scan(self, path, content_hash):
        self.seen.append(os.path.basename(path))
        kinds = {"매크로": ("blocked", "macro_found", "vba_storage"), "암호": ("blocked", "encrypted", "xls_password"), "주의": ("warned", "pdf_encrypted", "pdf_encrypt")}
        for word, (result, kind, code) in kinds.items():
            if word in os.path.basename(path):
                return ScanVerdict(result=result, kind=kind, engine="macro", codes=[code], format="ole")
        return ScanVerdict()


class CountingParser(FakeParser):
    def __init__(self):
        super().__init__()
        self.parsed:list = []

    async def parse(self, path):
        self.parsed.append(os.path.basename(path))
        return await super().parse(path)


@pytest.fixture
def folder(tmp_path):
    docs = tmp_path / "반입문서"
    docs.mkdir()
    for name in ["가.md", "나.md", "주의.md", "매크로 견적서.md", "암호 급여.md"]:
        (docs / name).write_text(f'{name} 의 글', encoding="utf-8")
    return docs


#######################################################################################################
# 설정 (FR-016)
#######################################################################################################
@pytest.mark.parametrize("change, key", [
    ({"engines": ["macros"]}, "engines"), ({"engines": []}, "engines"), ({"engines": "macro"}, "engines"), ({"macro": "all"}, "macro"), ({"on_detect": "stop"}, "on_detect"),
    ({"on_error": "deny"}, "on_error"), ({"enabled": "true"}, "enabled"), ({"check_read": 1}, "check_read"), ({"max_file_mb": 0}, "max_file_mb"), ({"timeout_sec": -1}, "timeout_sec"),
    ({"timeout_sec": True}, "timeout_sec"), ({"on_detct": "skip"}, "on_detct"), ({"clamav": {"max_age_days": 0}}, "max_age_days"), ({"clamav": {"required": "no"}}, "required"),
    ({"engines": ["clamav"], "clamav": {"socket": "192.168.0.9:3310"}}, "socket"), ({"engines": ["clamav"]}, "socket"), ({"clamav": {"host": "a"}}, "host"), ({"clamav": 1}, "clamav")])
def test_wrong_settings(change, key):
    with pytest.raises(ConfigError) as error:
        scan_settings({"index": {"scan": change}})
    assert key in str(error.value) and "[index.scan" in str(error.value)


def test_default_is_off_and_app_checks():
    assert scan_settings({"index": {}})["enabled"] is False
    loaded = load_config(DEFAULT_CONFIG_PATH)
    loaded["index"]["scan"] = {**loaded["index"]["scan"], "enabled": False}
    assert App(config=loaded, notify=print).scanner_for("index") is None
    loaded["index"]["scan"]["on_detect"] = "틀림"
    with pytest.raises(ConfigError, match="on_detect"):
        App(config=loaded, notify=print)


#######################################################################################################
# US1 — 색인
#######################################################################################################
async def test_index_skips_blocked_files(folder):
    parser, store, lines = CountingParser(), FakeStore(), []
    plain = Indexer(parser=parser, embedder=FakeEmbedder(), store=store, extensions=[".md"])
    assert (await plain.index(path=str(folder), groups=["all"])).added == 5                  # 검사를 켜기 전에 모두 색인됨
    parser.parsed.clear()
    indexer = Indexer(parser=parser, embedder=FakeEmbedder(), store=store, extensions=[".md"], scanner=FakeScanner())
    report = await indexer.index(path=str(folder), groups=["all"], on_progress=lines.append)
    assert (report.skipped, len(report.blocked), len(report.failed)) == (3, 2, 0) and parser.parsed == []
    blocked_id = make_doc_id(canonical_path(str(folder / "매크로 견적서.md")))
    assert blocked_id not in store.chunks and store.documents[blocked_id]["status"] == "failed" and "매크로 발견" in store.documents[blocked_id]["error"]
    assert any("매크로 견적서.md  안전 검사: 매크로 발견 — 건너뜀" in line for line in lines) and any("주의.md  바뀌지 않아 건너뜀 (안전 검사 주의" in line for line in lines)
    text = format_report(report)
    assert "안전 검사로 건너뜀 2건" in text and "암호 급여.md — 암호 걸린 파일" in text and "알릴 것" in text
    # 처음부터 켠 색인 : 파서는 깨끗한 것만
    fresh = Indexer(parser=parser, embedder=FakeEmbedder(), store=FakeStore(), extensions=[".md"], scanner=FakeScanner())
    report = await fresh.index(path=str(folder), groups=["all"])
    assert report.added == 3 and sorted(parser.parsed) == ["가.md", "나.md", "주의.md"]


async def test_required_engine_stops_the_index(folder):
    parser = CountingParser()
    indexer = Indexer(parser=parser, embedder=FakeEmbedder(), store=FakeStore(), extensions=[".md"], scanner=FakeScanner(stop="ClamAV 없음"))
    report = await indexer.index(path=str(folder), groups=["all"])
    assert report.stopped == "ClamAV 없음" and parser.parsed == []


async def test_file_changed_after_the_scan(folder):
    class ChangingParser(FakeParser):
        async def parse(self, path):
            parsed = await super().parse(path)
            with open(path, "a", encoding="utf-8") as f:
                f.write("바뀜")
            return parsed
    store = FakeStore()
    indexer = Indexer(parser=ChangingParser(), embedder=FakeEmbedder(), store=store, extensions=[".md"], scanner=FakeScanner())
    report = await indexer.index(path=str(folder / "가.md"), groups=["all"])
    assert report.added == 0 and "안전 검사 뒤 파일이 바뀌어" in report.failed[0].reason and store.chunks == {}


#######################################################################################################
# 기록 (FR-008, SC-006)
#######################################################################################################
async def test_issue_rows(folder, tmp_path, capsys, monkeypatch):
    settings = {"trace": {"dir": str(tmp_path / "logs")}, "index": {}, "tools": {}}
    book = ParseIssueBook(settings)
    scanner = RecordingScanner(scanner=FakeScanner(), book=book, source="index", notify=print)
    for no in range(15):
        for name in ["매크로 견적서.md", "주의.md", "가.md"]:
            for _ in range(2):                                          # 이어 읽기처럼 같은 것을 또 물어도 한 줄
                await scanner.scan(path=str(folder / name), content_hash=f'{no}{name}')
    rows, broken = book.read()
    raw = open(book.path, encoding="utf-8").read()
    assert len(rows) == 30 and broken == 0 and "반입문서" not in raw and "의 글" not in raw and str(tmp_path) not in raw
    assert {key: rows[0][key] for key in ["scope", "file_name", "kind", "action", "source", "codes"]} == \
        {"scope": "file", "file_name": "매크로 견적서.md", "kind": "macro_found", "action": "skipped", "source": "index", "codes": ["vba_storage"]}
    assert rows[1]["action"] == "warned"
    if os.name == "posix":
        assert os.stat(book.path).st_mode & 0o077 == 0
    # deepagent parse --issues : 걸린 파일을 다시 열지 않음
    monkeypatch.setattr(parse_cli, "make_doc_parser", lambda _config: SimpleNamespace(fingerprint=lambda: "v", close=lambda: None))
    monkeypatch.setattr(parse_cli, "_parse_same_file", lambda **_: pytest.fail("걸린 파일을 다시 엶"))
    parse_cli._show_issues(config=settings, book=book, as_json=False)
    printed = capsys.readouterr().out
    assert "파일 전체 · 매크로 발견" in printed and "index · 건너뜀" in printed and "PDF 암호 표시" in printed


async def test_record_failure_still_blocks(folder, tmp_path):
    (tmp_path / "logs").write_text("폴더가 아님")
    notices:list = []
    scanner = RecordingScanner(scanner=FakeScanner(), book=ParseIssueBook({"trace": {"dir": str(tmp_path / "logs")}}), source="index", notify=notices.append)
    assert (await scanner.scan(path=str(folder / "매크로 견적서.md"), content_hash="a")).result == "blocked" and len(notices) == 1


#######################################################################################################
# US2 — 바로 읽기
#######################################################################################################
async def read(environment, name, scanner):
    blocks = load_blocks(tools_config={"enabled": ["read"], "read": {"block": "da_tool_document:ReadToolBlock", "read_roots": [environment.root], "extensions": [".md"]}},
                         ports={"doc_search": environment.retriever, "doc_parser": environment.parser, "file_scanner": scanner}, groups=environment.groups, index_groups=["all"], notify=print)
    return await blocks[0].tools[0].ainvoke({"path": f'{environment.root}/{name}'})


async def test_read_is_refused(setup):      # noqa: F811
    setup.write("문서/매크로 견적서.md", "단가 100원")
    scanner = FakeScanner()
    text = await read(setup, "매크로 견적서.md", scanner)
    assert text.startswith("오류: 안전 검사에 걸려 읽지 않았습니다 (매크로 발견)") and "단가" not in text and setup.parser.read_paths == []
    assert "단가 100원" in await read(setup, "매크로 견적서.md", None)
    # 볼 수 없는 문서는 권한 거절이 먼저 => 검사도 하지 않음
    await setup.indexer.index(path=f'{setup.root}/매크로 견적서.md', groups=["비밀그룹"])
    scanner.seen.clear()
    assert "보기 범위" in await read(setup, "매크로 견적서.md", scanner) and scanner.seen == []


# 앱이 실제로 이어 주는지 : 읽기 · 등급 확인 · 추출
def scan_config(setup_config, more=""):
    return load_config(setup_config(local='[index.scan]\nenabled = true\n' + more))


def test_app_gives_the_scanner(setup_config):      # noqa: F811
    for more, is_given in [("", True), ("check_read = false\n", False)]:
        app = App(config=scan_config(setup_config, more), notify=print)
        blocks = {loaded.info.name: loaded.block for loaded in app.load_blocks()}
        assert (blocks["read"].file_scanner is not None) is is_given
        assert app.indexer.scanner.source == "index" and app.scanner_for("web").source == "web"
        for name in ["grade", "extract"]:
            if name in blocks:
                assert (blocks[name].file_scanner is not None) is is_given


#######################################################################################################
# US3 — UNI-INDEX · 웹 · doctor
#######################################################################################################
class FakeUni:
    def __init__(self, files):
        self.files = files
        self.calls:list = []
        self.documents = {f'd{no}': {"path": canonical_path(path), "status": "ok", "chunks": 1} for no, path in enumerate(files)}

    async def list_documents(self):
        return dict(self.documents)

    async def call(self, method, params, on_progress=None):
        self.calls.append((method, params.get("path", params.get("doc_id"))))
        if method == "scan":
            return {"files": self.files}
        if method == "remove_document":
            self.documents.pop(params["doc_id"])
            return {}
        self.last = params
        on_progress(f'1/1  {os.path.basename(params["path"])}  청크 1개')
        return {"path": params["path"], "total": 1, "added": 1, "chunks": 2, "titles": ["가"], "unsupported": {}}


async def test_uni_skips_blocked_files(folder):
    files = sorted(str(path) for path in folder.iterdir())
    params = {"path": str(folder), "groups": ["all"], "prune": True, "timeout_sec": 60.0}
    store, lines = FakeUni(files), []
    answer = await scan_then_index(store=store, scanner=FakeScanner(), params=params, on_progress=lines.append)
    indexed = [os.path.basename(path) for method, path in store.calls if method == "index"]
    assert indexed == ["가.md", "나.md", "주의.md"] and len(store.documents) == 3 and store.last["prune"] is False
    assert (answer["added"], answer["chunks"], len(answer["blocked"])) == (3, 6, 2) and any("지우기는 이번에 하지" in notice for notice in answer["notices"])
    assert "3/3  주의.md  청크 1개" in lines
    # 걸린 것이 없으면 한 번에 (지우기도 그대로)
    store = FakeUni([path for path in files if "가.md" in path])
    answer = await scan_then_index(store=store, scanner=FakeScanner(), params=params, on_progress=lines.append)
    assert [method for method, _ in store.calls] == ["scan", "index"] and store.last["prune"] is True and answer["blocked"] == []
    # 꺼져 있으면 지금과 같은 한 번 호출
    store = FakeUni(files)
    await scan_then_index(store=store, scanner=None, params=params, on_progress=lines.append)
    assert store.calls == [("index", str(folder))]
    # 멈춤 · 필요한 백신이 없음
    store = FakeUni(files)
    answer = await scan_then_index(store=store, scanner=FakeScanner(), params=params, on_progress=lambda _line: False)
    assert "멈춤" in answer["stopped"] and [method for method, _ in store.calls] == ["scan"]
    answer = await scan_then_index(store=store, scanner=FakeScanner(stop="ClamAV 없음"), params=params, on_progress=lines.append)
    assert answer["stopped"] == "ClamAV 없음"
    report = await UniIndexer(store=FakeUniWithFields(files), scanner=FakeScanner()).index(path=str(folder), groups=["all"])
    assert len(report.blocked) == 2 and report.added == 3


class FakeUniWithFields(FakeUni):
    fields = None


# 진짜 라이브러리와 웹 화면으로 : 폴더 색인 · 올리기

async def test_web_index(config, tmp_path):      # noqa: F811
    _needs_library(config)
    config["trace"]["dir"] = str(tmp_path / "logs")                    # 실제 기록 폴더에 쓰지 않게
    config["index"]["scan"] = {"enabled": True}
    config["web"]["search"].update({"enabled": True, "index_roots": [str(tmp_path / "문서")], "upload_dir": str(tmp_path / "uploads")})
    docs = tmp_path / "문서"
    docs.mkdir(exist_ok=True)
    (docs / "숙박비.md").write_text("# 숙박비\n\n서울은 7만원이다.", encoding="utf-8")
    (docs / "견적서.doc").write_bytes(MACRO)
    async with Web(config=config, groups=["all"]) as web:
        web.desk.scanner = web.app.scanner_for("web")
        job = await web.index(docs)
        assert job["report"]["added"] >= 1 and [os.path.basename(row["path"]) for row in job["report"]["blocked"]] == ["견적서.doc"], job
        assert all("견적서" not in document["title"] for document in (await web.documents()).values())
    rows, _ = ParseIssueBook(config).read()
    assert rows[0]["source"] == "web" and rows[0]["kind"] == "macro_found"


async def test_doctor_row(setup_config):      # noqa: F811
    app = App(config=scan_config(setup_config), notify=print)
    row = await _scan_row(app)
    assert row["ok"] and row["detail"].startswith("켜짐 · 매크로(olefile ") and "hwp 매크로는 보지 않음" in row["detail"]
    app = App(config=scan_config(setup_config, 'engines = ["macro", "clamav"]\n[index.scan.clamav]\nsocket = "127.0.0.1:1"\n'), notify=print)
    row = await _scan_row(app)
    assert row["ok"] and "ClamAV(찾지 못함)" in row["detail"]
    app = App(config=scan_config(setup_config, 'engines = ["macro", "clamav"]\n[index.scan.clamav]\nsocket = "127.0.0.1:1"\nrequired = true\n'), notify=print)
    assert (await _scan_row(app))["ok"] is False
