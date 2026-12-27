#----------------------------------------------------------------------
# UNI-INDEX 저장 방식 시험 (UI-001 1단계) — 실제 라이브러리 · 실제 파서, 임베딩 · 리랭커는 가짜 서버
# => 라이브러리 자체의 시험은 UNI-INDEX/bindings/python/tests 에 있다. 여기서는 deepagent 와 이어지는 것만 본다
#----------------------------------------------------------------------
import asyncio
import hashlib
import json
import os
import threading
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
import tomllib

from da_adapters import MongoDocStore, UniStore
from da_app.app import App
from da_app.config import DEFAULT_CONFIG_PATH, load_config, store_backend, uni_store_settings
from da_core import ConfigError, canonical_path, make_doc_id

DIM = 1024


# 임베딩 · 리랭커 흉내 (두 글자 조각마다 한 칸을 켬)
class _Handler(BaseHTTPRequestHandler):
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        rows:list = []
        if "input" in body:
            for index, text in enumerate(body["input"]):
                vector = [0.01] * DIM
                for start in range(len(text) - 1):
                    vector[int(hashlib.md5(text[start:start + 2].encode()).hexdigest(), 16) % DIM] += 1.0
                rows.append({"index": index, "embedding": vector})
            answer = {"data": rows}
        else:
            for index, text in enumerate(body["documents"]):
                rows.append({"index": index, "relevance_score": sum(word in text for word in body["query"].split())})
            answer = {"results": rows}
        data = json.dumps(answer).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *_args):
        pass


@pytest.fixture
def config(tmp_path):
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f'http://127.0.0.1:{server.server_port}'
    config = load_config()
    config["store"]["backend"] = "uni"
    config["store"]["uni"]["dir"] = str(tmp_path / "색인")
    config["mongo"]["db"] = "uni_test"
    config["embed"].update({"url": url, "model": "fake", "dim": DIM})
    config["rerank"].update({"url": url, "model": "fake"})
    config.pop("jev", None)
    yield config
    server.shutdown()
    server.server_close()


@pytest.fixture
def docs(tmp_path):
    folder = tmp_path / "문서"
    folder.mkdir()
    (folder / "여비.md").write_text("# 여비\n\n숙박비 한도는 하루 팔만원이다.\n", encoding="utf-8")
    (folder / "연차.md").write_text("# 연차\n\n연차는 다음 해로 이월한다.\n", encoding="utf-8")
    return folder


def _needs_library(config):
    pytest.importorskip("uni_index")
    for path in [config["store"]["uni"]["lib_path"], config["parser"]["lib_path"], config["parser"]["chunk"]["tokenizer"]]:
        if not os.path.isfile(path):
            pytest.skip(f'파일 없음:{path}')


def test_backend_setting():
    # [bong][2026-12-24] 기본값은 저장소의 config.toml 만 읽어 확인 => 이 컴퓨터의 config.local.toml 은 "uni" 일 수 있음 (UI-002)
    with open(DEFAULT_CONFIG_PATH, "rb") as file:
        assert tomllib.load(file)["store"]["backend"] == "mongo"    # 기본은 그대로
    config = load_config()
    config["store"]["backend"] = "엉뚱"
    with pytest.raises(ConfigError, match="backend"):
        store_backend(config)
    config["store"]["backend"] = "uni"
    for bad_name in ["../밖", "a/b", "a\\b", ".."]:
        config["mongo"]["db"] = bad_name
        with pytest.raises(ConfigError, match="DB 이름"):
            store_backend(config)


# [bong][2026-12-24] 색인을 서버에 둘 때의 설정 (UI-002)
def test_server_store_setting(config):
    assert uni_store_settings(config)["type"] == "sqlite" and uni_store_settings(config)["path"].endswith("uni_test.db")
    config["store"]["uni"]["type"] = "oracle"
    with pytest.raises(ConfigError, match="type"):
        store_backend(config)
    config["store"]["uni"]["type"] = "mongo"
    with pytest.raises(ConfigError, match="server.*url"):
        store_backend(config)
    server = config["store"]["uni"]["server"]
    server["url"] = "mongodb://127.0.0.1:27017"
    with pytest.raises(ConfigError, match="server.*source"):
        store_backend(config)
    server["source"] = "내PC"
    settings = uni_store_settings(config)
    assert settings["database"] == "uni_uni_test" and "api_key_env" not in settings      # 원래 쓰는 DB 이름과 겹치지 않음
    config["store"]["uni"]["type"] = "qdrant"
    settings = uni_store_settings(config)
    assert settings["collection"] == "uni_uni_test" and "search_mode" not in settings


# [bong][2026-12-24] 진짜 서버로 색인하고 찾기 (UI-002) => 시험용 서버의 주소를 준 때만
# - 실행 : DEEPAGENT_TEST_UNI_MONGO=mongodb://127.0.0.1:27117/?directConnection=true DEEPAGENT_TEST_UNI_QDRANT=http://127.0.0.1:6333 pytest tests/test_uni_store.py
@pytest.mark.parametrize("store_type", ["mongo", "qdrant"])
async def test_server_store_index_and_search(config, docs, store_type):
    _needs_library(config)
    url = os.environ.get(f'DEEPAGENT_TEST_UNI_{store_type.upper()}', "")
    if url == "":
        pytest.skip("시험용 서버 주소가 없음")
    config["mongo"]["db"] = f'test_{uuid.uuid4().hex[:8]}'          # 시험마다 새 이름
    config["store"]["uni"]["type"] = store_type
    config["store"]["uni"]["server"].update({"url": url, "source": "시험"})
    app = App(config=config, notify=lambda text: None)
    try:
        assert (await app.indexer.index(str(docs), ["인사팀"])).added == 2
        result = await app.retriever.search("숙박비 한도", 5, ["인사팀"])
        assert result.status == "ok" and "팔만원" in result.hits[0].text
        assert (await app.retriever.search("숙박비 한도", 5, ["all"])).hits == []
        text = (await app.retriever.get_document(result.hits[0].doc_id, ["인사팀"])).text
        assert "팔만원" in text
    finally:
        await app.aclose()


async def test_default_app_uses_mongo():
    config = load_config()
    config["store"]["backend"] = "mongo"
    app = App(config=config, notify=lambda text: None)
    assert isinstance(app.store, MongoDocStore) and not app.is_uni
    await app.aclose()


async def test_index_search_and_read(config, docs):
    _needs_library(config)
    app = App(config=config, notify=lambda text: None)
    lines:list = []
    try:
        assert isinstance(app.store, UniStore)
        assert (await app.retriever.search("숙박비", 5, ["all"])).status == "empty_index"
        assert [os.path.basename(path) for path in app.indexer.scan(str(docs))] == ["여비.md", "연차.md"]
        report = await app.indexer.index(str(docs), ["인사팀"], on_progress=lines.append)
        await asyncio.sleep(0)                                      # 마지막 진행 알림까지 받기
        assert (report.added, report.stopped, len(lines)) == (2, "", 2)

        # 문서 id 는 지금 방식과 같음 => 근거 번호 · 저장된 대화가 그대로 맞음
        path = canonical_path(str(docs / "여비.md"))
        documents = await app.store.list_documents()
        assert documents[make_doc_id(path)]["acl_groups"] == ["인사팀"]

        # 찾기 · 넓히기 · 열기 · 권한
        result = await app.retriever.search("숙박비 한도", 5, ["인사팀"])
        assert result.status == "ok" and "팔만원" in result.hits[0].text
        assert (await app.retriever.search("숙박비 한도", 5, ["all"])).hits == []
        expanded = await app.retriever.expand_sections(result.hits, max_tokens=500, total_max_tokens=1000)
        assert expanded[0].chunk_id == result.hits[0].chunk_id and expanded[0].score == result.hits[0].score
        assert "팔만원" in (await app.retriever.get_document(make_doc_id(path), ["인사팀"])).text
        assert (await app.retriever.get_document(make_doc_id(path), ["all"])).state == "forbidden"
        content_hash = hashlib.sha256((docs / "여비.md").read_bytes()).hexdigest()
        assert (await app.retriever.check_file(path, content_hash, ["인사팀"])).state == "same"
        assert await app.retriever.judge_relevance("숙박비", result.hits) is None
    finally:
        await app.aclose()


async def test_missing_library_is_a_port_error(config, docs):
    config["store"]["uni"]["lib_path"] = "/없는/라이브러리.dylib"
    app = App(config=config, notify=lambda text: None)
    try:
        assert "색인을 멈춤" in (await app.indexer.index(str(docs), ["all"])).stopped
        assert (await app.retriever.search("숙박비", 5, ["all"])).status == "error"
        assert await app.retriever.expand_sections([], 10, 10) is None
    finally:
        await app.aclose()


# 멈추면(Ctrl+C) 지금 문서까지만 하고 끝남
async def test_cancel_stops_before_next_file(config, docs):
    _needs_library(config)
    app = App(config=config, notify=lambda text: None)
    try:
        await app.store.ping()
        started = asyncio.Event()
        for number in range(30):
            (docs / f'추가{number:02d}.md').write_text(f'추가 문서 {number} 입니다. 내용이 조금 있습니다.', encoding="utf-8")
        task = asyncio.create_task(app.indexer.index(str(docs), ["all"], on_progress=lambda line: started.set()))
        await started.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        # 멈춘 뒤 잠금이 풀리면 다시 색인할 수 있고, 앞에서 다 하지는 않았음
        for _ in range(100):
            report = await app.indexer.index(str(docs), ["all"])
            if "진행 중" not in report.stopped:
                break
            await asyncio.sleep(0.05)
        assert report.stopped == "" and report.added > 0 and report.added + report.skipped == 32
    finally:
        await app.aclose()


# [bong][2026-12-27] 문서 번호로 원본 파일 찾기 (DA-030 T003) => 볼 수 없는 문서는 없는 것과 같음
async def test_media_file(config, docs):
    _needs_library(config)
    app = App(config=config, notify=lambda text: None)
    try:
        await app.indexer.index(str(docs), ["인사팀"])
        path = canonical_path(str(docs / "여비.md"))
        doc_id = (await app.retriever.search("숙박비 한도", 5, ["인사팀"])).hits[0].doc_id
        found = await app.retriever.media_file(doc_id=doc_id, groups=["인사팀"])
        expected_hash = hashlib.sha256((docs / "여비.md").read_bytes()).hexdigest()
        assert (found.path, found.title, found.kind, found.content_hash) == (path, "여비", "document", expected_hash)
        assert await app.retriever.media_file(doc_id=doc_id, groups=["all"]) is None
        assert await app.retriever.media_file(doc_id=doc_id, groups=[]) is None
        assert await app.retriever.media_file(doc_id="d_000000000000", groups=["인사팀"]) is None
    finally:
        await app.aclose()
