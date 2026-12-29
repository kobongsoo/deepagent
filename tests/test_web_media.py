#----------------------------------------------------------------------
# 웹 화면 [찾기] · [색인] 탭 시험 (DA-024) — 실제 라이브러리 · 실제 HTTP, 처리기 · 임베딩 · 받아쓰기는 가짜
# - 라이브러리의 찾기 자체는 UNI-INDEX/bindings/python/tests 에서 시험. 여기서는 화면 서버의 규칙을 본다
# - 주소로 받기는 이 컴퓨터에 파일 서버를 띄우고, 이름 → IP 풀기만 바꿔치기함 (실제 인터넷은 부르지 않음)
#----------------------------------------------------------------------
import asyncio
import base64
import hashlib
import ipaddress
import json
import os
import re
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import quote

import httpx
import pytest
import uvicorn

from da_app.app import App
from da_app.config import load_config
from da_app.policy import POLICY_KEY, PolicyReport
from da_app.web import folder_picker
from da_app.web.folder_picker import PickedFolders, PickError
from da_app.web import (FetchError, MediaDesk, PlayTickets, UploadError, Uploads, UrlFetcher, WebHub, build_web_app,
                        make_evidence_reader, search_settings)
from da_core import ConfigError, Evidence, canonical_path
from test_uni_store import _needs_library, config                               # noqa: F401 (pytest 가 씀)

TOKEN = "test-token-0123456789"
MEDIA_DIM = 48


#----------------------------------------------------------------------
# 가짜 서버 (매체 임베딩 · 받아쓰기) => 그림 · 소리 바이트를 글로 봄
#----------------------------------------------------------------------
class _MediaHandler(BaseHTTPRequestHandler):
    def do_POST(self):
        raw = self.rfile.read(int(self.headers["Content-Length"]))
        if self.path.startswith("/v1/audio"):
            text = raw.decode("utf-8").split('name="file"')[1].split("\r\n\r\n", 1)[1].split("\r\n--")[0]
            answer = {"text": text, "segments": [{"start": 1.0, "end": 8.0, "text": text, "no_speech_prob": 0.1, "avg_logprob": -0.2}]}
        else:
            rows:list = []
            for index, item in enumerate(json.loads(raw)["input"]):
                text = item["text"] if "text" in item else base64.b64decode(item["image"]).decode("utf-8")
                vector = [0.01] * MEDIA_DIM
                for start in range(len(text) - 1):
                    vector[int(hashlib.md5(text[start:start + 2].encode()).hexdigest(), 16) % MEDIA_DIM] += 1.0
                rows.append({"index": index, "embedding": vector})
            answer = {"data": rows}
        data = json.dumps(answer).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *_args):
        pass


class Recorder:                                         # 실행 기록 대신
    def __init__(self):
        self.rows:list = []
        self.calls:list = []

    def write(self, question, result, source="", **_options):
        self.rows.append((result.tool_calls[0].name, result.status, source))
        self.calls.append(result.tool_calls[0])                  # [bong][2026-12-28] DA-032


#----------------------------------------------------------------------
# 켜진 화면 하나
#----------------------------------------------------------------------
class Web:
    def __init__(self, config:dict, groups:list[str]):
        self.config = config
        self.recorder = Recorder()
        self.app = App(config=config, notify=lambda _text: None)
        self.store = self.app.store
        self.desk = MediaDesk(store=self.store, config=config, groups=groups, recorder=self.recorder, parser=self.app.parser)
        hub = WebHub(approval_timeout_sec=5, recorder=self.recorder, connection_of=lambda: "")

        async def no_evidence(_evidence):
            return {}
        web_app = build_web_app(hub=hub, token=TOKEN, read_evidence=no_evidence, desk=self.desk)
        self.server = uvicorn.Server(uvicorn.Config(web_app, host="127.0.0.1", port=0, log_level="warning", lifespan="off",
                                                    timeout_graceful_shutdown=1))

    async def __aenter__(self):
        self.task = asyncio.create_task(self.server.serve())
        while not self.server.started:
            await asyncio.sleep(0.02)
        self.port = self.server.servers[0].sockets[0].getsockname()[1]
        self.client = httpx.AsyncClient(base_url=f'http://127.0.0.1:{self.port}', headers={"X-DA-Token": TOKEN}, timeout=30)
        return self

    async def __aexit__(self, *_error):
        await self.client.aclose()
        self.server.should_exit = True
        await self.task
        await self.desk.aclose()
        await self.app.aclose()

    async def post(self, route:str, **body):
        return await self.client.post(route, json=body)

    # 도는 색인이 끝날 때까지 -out: job:dict
    async def wait_job(self)->dict:
        for _ in range(600):
            job = (await self.client.get("/api/index/job")).json()["job"]
            if job["state"] != "running":
                return job
            await asyncio.sleep(0.05)
        raise AssertionError("색인이 끝나지 않음")

    async def index(self, path)->dict:
        response = await self.post("/api/index/start", path=str(path), confirmed=True)
        assert response.status_code == 202, response.text
        return await self.wait_job()

    async def upload(self, name:str, content:str | bytes):
        body = content.encode("utf-8") if isinstance(content, str) else content
        return await self.client.post("/api/uploads", content=body, headers={"X-File-Name": quote(name)})

    async def documents(self)->dict[str, dict]:
        rows = (await self.client.get("/api/index/documents")).json()["documents"]
        return {row["title"]: row for row in rows}


@pytest.fixture
def media_config(config, tmp_path, monkeypatch):                                 # noqa: F811
    _needs_library(config)
    worker = os.path.join(os.path.dirname(config["store"]["uni"]["lib_path"]), "../../../bindings/python/tests/fake_worker.py")
    if not os.path.isfile(worker):
        pytest.skip("UNI-INDEX 의 가짜 처리기 없음")
    monkeypatch.setenv("FAKE_WORKER_LOG", str(tmp_path / "처리기.log"))
    server = ThreadingHTTPServer(("127.0.0.1", 0), _MediaHandler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f'http://127.0.0.1:{server.server_port}'
    media = config["store"]["uni"]["media"]
    media.update({"enabled": True, "url": f'{url}/v1/embeddings', "model": "fake@1", "dim": MEDIA_DIM, "worker_python": sys.executable, "worker": worker})
    media["av"].update({"enabled": True, "worker": worker, "ffmpeg": sys.executable, "stt_url": f'{url}/v1/audio/transcriptions', "stt_model": "fake"})
    folder = tmp_path / "자료"
    folder.mkdir()
    (folder / "규정.md").write_text("# 숙박비\n\n숙박비 한도는 하루 팔만원이다.\n", encoding="utf-8")
    (folder / "펌프.dxf").write_text("ok 원심펌프 조립도 축 임펠러 케이싱", encoding="utf-8")
    (folder / "부품.step").write_text("ok 육각 볼트 나사산 머리", encoding="utf-8")
    (folder / "회의.mp3").write_text("주간 시설 회의를 시작하겠습니다\n화장실 배관 누수 공사는 목요일 저녁에 합니다", encoding="utf-8")
    config["web"]["search"].update({"enabled": True, "index_roots": [str(folder)], "folder_picker": False, "upload_dir": str(tmp_path / "올린파일")})
    config["trace"]["dir"] = str(tmp_path / "기록")          # [bong][2026-12-29] 고른 폴더 목록이 진짜 기록 폴더에 남지 않게
    yield config
    server.shutdown()
    server.server_close()


@pytest.fixture
def make_web(media_config):
    def make(groups=("all",)):
        return Web(config=media_config, groups=list(groups))
    return make


#----------------------------------------------------------------------
# 1. 설정 · 꺼짐
#----------------------------------------------------------------------
def test_settings():
    config = load_config()
    config["web"]["search"] = {}
    assert search_settings(config)["enabled"] is False
    for bad in [{"enabled": "예"}, {"index_roots": "~/자료"}, {"index_roots": ["자료"]}, {"folder_picker": "예"}, {"upload_max_mb": 0}, {"enabled": True},
                {"url_hosts": ["https://files.example.com"]}, {"url_hosts": ["*.example.com"]}, {"url_private_nets": ["10.1.1"]}]:
        config["web"]["search"] = bad
        with pytest.raises(ConfigError):
            search_settings(config)
    config["web"]["search"] = {"index_roots": ["~/Documents"], "url_hosts": ["Files.Example.com", "files.example.com:8443"]}
    settings = search_settings(config)
    assert settings["index_roots"] == [canonical_path(os.path.expanduser("~/Documents"))]
    assert settings["url_hosts"] == ["files.example.com", "files.example.com:8443"]


async def test_off(make_web, media_config):
    media_config["web"]["search"]["enabled"] = False
    async with make_web() as web:
        status = (await web.client.get("/api/search/status")).json()
        assert status["enabled"] is False and "web.search" in status["reason"]
        assert (await web.post("/api/search", query="가")).status_code == 409
        assert (await web.upload("a.mp3", "가")).status_code == 409


#----------------------------------------------------------------------
# 2. 색인하고 글로 찾기 (US1 · US2)
#----------------------------------------------------------------------
async def test_index_and_search_in_columns(make_web, media_config, tmp_path):
    async with make_web() as web:
        job = await web.index(tmp_path / "자료")
        assert (job["report"]["added"], job["report"]["failed"], job["error"]) == (4, [], "")
        assert (await web.index(tmp_path / "자료"))["report"]["skipped"] == 4
        documents = await web.documents()
        assert {title: row["kind"] for title, row in documents.items()} == {"규정": "document", "펌프": "cad", "부품": "cad3d", "회의": "audio"}

        # 칸마다 그 종류만 (FR-002)
        found = (await web.post("/api/search", query="배관 누수")).json()
        assert list(found["columns"]) == ["document", "picture", "model", "av"]
        assert found["columns"]["av"]["text"][0]["title"] == "회의" and found["columns"]["av"]["text"][0]["start_ms"] is not None
        kinds = {name: {hit["kind"] for hit in column["text"] + column["looks"]} for name, column in found["columns"].items()}
        assert kinds == {"document": {"document"}, "picture": {"cad"}, "model": {"cad3d"}, "av": {"audio"}}
        # 라이브러리를 바로 부른 것과 순서가 같음 (SC-001)
        direct = await web.store.call("search", {"query": "배관 누수", "top_k": 5, "groups": ["all"], "kinds": ["document"]})
        assert [hit["text"] for hit in found["columns"]["document"]["text"]] == [hit["text"] for hit in direct["hits"]]
        # 이력에는 '웹' 으로 (FR-020)
        assert ("web_search", "ok", "web") in web.recorder.rows and ("web_index", "ok", "web") in web.recorder.rows

        # 미리보기 그림
        media_id = found["columns"]["picture"]["looks"][0]["media_id"]
        preview = await web.client.get(f'/api/search/preview/{media_id}')
        assert preview.status_code == 200 and "원심펌프" in preview.content.decode("utf-8")
        assert (await web.client.get("/api/search/preview/99999")).status_code == 404
        assert (await web.post("/api/search", query="  ")).status_code == 400
        assert (await web.post("/api/search", query="가", top_k=True)).status_code == 400


async def test_media_server_down_still_finds_text(make_web, media_config, tmp_path):
    async with make_web() as web:
        await web.index(tmp_path / "자료")
    media_config["store"]["uni"]["media"]["url"] = "http://127.0.0.1:9/v1/embeddings"
    async with make_web() as web:
        found = (await web.post("/api/search", query="배관 누수")).json()
        assert found["columns"]["av"]["text"][0]["title"] == "회의" and any("생김새" in note for note in found["notes"])
        servers = {row["name"]: row["ok"] for row in (await web.client.get("/api/search/status")).json()["servers"]}
        assert servers["매체 임베딩"] is False and servers["글 임베딩"] is True


# [bong][2026-12-27] 관련도 · 유사도 % => 점수에서 그대로 옴. 리랭커가 빠지면 순위를 합친 값이라 관련도를 보이지 않음
async def test_percent_of_scores(make_web, media_config, tmp_path):
    from da_app.web.desk import _percent
    assert [_percent(score) for score in [0.7349, 1.0000002, -0.2, 0.0004]] == [73.5, 100.0, 0.0, 0.0]
    async with make_web() as web:
        await web.index(tmp_path / "자료")
        columns = (await web.post("/api/search", query="배관 누수")).json()["columns"]
        hits = [hit for column in columns.values() for hit in column["text"] + column["looks"]]
        assert len(hits) > 0 and all(hit["percent"] == _percent(hit["score"]) for hit in hits)
        saved = (await web.upload("질문.mp3", "화장실 배관 누수 공사는 목요일 저녁")).json()
        similar = (await web.post("/api/search/file", file_id=saved["file_id"])).json()["speech_hits"][0]
        assert similar["percent"] == _percent(similar["score"])
    media_config["rerank"]["url"] = "http://127.0.0.1:9/v1/rerank"
    async with make_web() as web:
        columns = (await web.post("/api/search", query="배관 누수")).json()["columns"]
        assert len(columns["av"]["text"]) > 0 and all(hit["percent"] is None for column in columns.values() for hit in column["text"])
        assert all(hit["percent"] is not None for column in columns.values() for hit in column["looks"])      # 생김새는 리랭커를 쓰지 않음


async def test_index_only_allowed_folders(make_web, media_config, tmp_path):
    outside = tmp_path / "밖"
    outside.mkdir()
    (outside / "비밀.md").write_text("# 비밀\n\n밖에 있는 글\n", encoding="utf-8")
    (tmp_path / "자료" / "링크").symlink_to(outside)
    (tmp_path / "자료" / "링크글.md").symlink_to(outside / "비밀.md")
    async with make_web() as web:
        for path in [outside, tmp_path / "자료" / ".." / "밖", tmp_path / "자료" / "링크", tmp_path / "자료" / "링크글.md", tmp_path / "없음", tmp_path,
                     "자료", "", "\\\\서버\\공유", "/자료\x00"]:
            for call in [web.post("/api/index/start", path=str(path), confirmed=True), web.client.get("/api/index/folders", params={"path": str(path)})]:
                response = await call
                assert response.status_code == 403 and "허락된 폴더가 아닙니다" in response.json()["error"], path
        # 허락한 폴더를 색인해도 바로가기 파일은 딸려 들어오지 않음
        await web.index(tmp_path / "자료")
        assert "비밀" not in str(await web.documents()) and "링크글" not in str(await web.documents())
        folders = (await web.client.get("/api/index/folders", params={"path": str(tmp_path / "자료")})).json()["folders"]
        assert folders == []                                    # 바로가기 폴더는 보이지도 않음


#----------------------------------------------------------------------
# [bong][2026-12-29] 폴더 고르기 · 파일 보기 (FR-023 · FR-024) => 창은 띄우지 않고 고른 결과만 흉내
#----------------------------------------------------------------------
def fake_pick(monkeypatch, answer):
    async def pick():
        if isinstance(answer, Exception):
            raise answer
        return str(answer)
    monkeypatch.setattr("da_app.web.desk.pick_folder", pick)


async def test_open_shows_files(make_web, tmp_path):
    folder = tmp_path / "자료"
    (folder / "안쪽").mkdir()
    (folder / "모르는것.xyz").write_text("x", encoding="utf-8")
    (folder / ".숨김.md").write_text("x", encoding="utf-8")
    (folder / "링크.md").symlink_to(folder / "규정.md")
    async with make_web() as web:
        found = (await web.client.get("/api/index/folders", params={"path": str(folder)})).json()
        assert sorted(file["name"] for file in found["files"]) == sorted(["규정.md", "펌프.dxf", "부품.step", "회의.mp3"])
        assert found["file_count"] == 4 and found["other_count"] == 1 and found["parent"] == "" and [one["name"] for one in found["folders"]] == ["안쪽"]
        inner = (await web.client.get("/api/index/folders", params={"path": found["folders"][0]["path"]})).json()
        assert inner["files"] == [] and inner["parent"] == canonical_path(str(folder))
        # 파일 하나만 색인
        path = next(file["path"] for file in found["files"] if file["name"] == "규정.md")
        assert (await web.index(path))["report"]["added"] == 1 and list(await web.documents()) == ["규정"]
        assert (await web.client.get("/api/index/folders", params={"path": path})).status_code == 400


async def test_pick_folder_then_index(make_web, media_config, tmp_path, monkeypatch):
    media_config["web"]["search"]["folder_picker"] = True
    other = tmp_path / "다른 곳"
    other.mkdir()
    (other / "지침.md").write_text("# 재택근무\n\n한 주에 이틀까지 한다.\n", encoding="utf-8")
    async with make_web() as web:
        assert (await web.post("/api/index/start", path=str(other), confirmed=True)).status_code == 403        # 고르기 전
        fake_pick(monkeypatch, "")
        assert (await web.post("/api/index/pick")).json() == {"path": ""}
        fake_pick(monkeypatch, other)
        path = (await web.post("/api/index/pick", path="/etc")).json()["path"]                                 # 화면이 보낸 경로는 쓰지 않음
        assert path == canonical_path(str(other))
        roots = (await web.client.get("/api/search/status")).json()["roots"]
        assert [(root["path"], root["picked"]) for root in roots] == [(canonical_path(str(tmp_path / "자료")), False), (path, True)]
        await web.index(path)
        assert "지침" in await web.documents()
        assert (await web.client.get("/api/index/folders", params={"path": str(tmp_path)})).status_code == 403   # 그 위는 그대로 막힘
    async with make_web() as web:                                                                              # 다시 켜도 남음
        assert web.desk.index_roots()[-1] == path
        assert (await web.post("/api/index/unpick", path=str(tmp_path / "자료"))).status_code == 404            # 설정에 적은 것은 못 뺌
        assert (await web.post("/api/index/unpick", path=path)).status_code == 200
        assert (await web.post("/api/index/start", path=path, confirmed=True)).status_code == 403
        assert "지침" in await web.documents()                                                                 # 색인한 것은 그대로


async def test_pick_refuses(make_web, media_config, tmp_path, monkeypatch):
    async with make_web() as web:                                                                              # 기본은 꺼짐
        fake_pick(monkeypatch, tmp_path)
        assert (await web.post("/api/index/pick")).status_code == 403
        assert (await web.client.get("/api/search/status")).json()["can_pick"] is False
    media_config["web"]["search"]["folder_picker"] = True
    async with make_web() as web:
        for wide in ["/", os.path.expanduser("~"), os.path.dirname(os.path.expanduser("~"))]:
            fake_pick(monkeypatch, wide)
            assert (await web.post("/api/index/pick")).status_code == 400, wide
        with monkeypatch.context() as patch:                                                                   # 네트워크 주소 (판정은 윈도우에서만 참이라 흉내)
            patch.setattr("da_app.web.desk.is_network_path", lambda path: True)
            fake_pick(monkeypatch, tmp_path / "자료")
            assert "네트워크" in (await web.post("/api/index/pick")).json()["error"]
        fake_pick(monkeypatch, tmp_path / "없음")
        assert (await web.post("/api/index/pick")).status_code == 404
        fake_pick(monkeypatch, PickError("창을 띄우지 못함"))
        assert (await web.post("/api/index/pick")).json() == {"error": "창을 띄우지 못함"}
        assert web.desk.picked.folders == []
        async with web.desk._pick_lock:                                                                        # 창은 한 번에 하나
            assert (await web.post("/api/index/pick")).status_code == 409


async def test_policy_locks_picked_folders(make_web, media_config, tmp_path, monkeypatch):
    other = tmp_path / "다른곳"
    other.mkdir()
    media_config["web"]["search"]["folder_picker"] = True
    fake_pick(monkeypatch, other)
    async with make_web() as web:
        assert (await web.post("/api/index/pick")).status_code == 200
        monkeypatch.setattr("da_app.web.desk.locked_mark", lambda config, key: " (관리자가 고정)" if key == "web.search.index_roots" else "")
        assert (await web.post("/api/index/pick")).status_code == 403
        assert (await web.post("/api/index/start", path=str(other), confirmed=True)).status_code == 403          # 전에 고른 것도 못 씀


def test_picked_file(tmp_path):
    good = tmp_path / "좋은곳"
    good.mkdir()
    (tmp_path / "링크").symlink_to(good)
    book_path = tmp_path / "기록" / "picked.json"
    book = PickedFolders(path=str(book_path))
    book.add(canonical_path(str(good)))
    book.add(canonical_path(str(good)))
    assert book.folders == [canonical_path(str(good))]
    if os.name != "nt":
        assert book_path.stat().st_mode & 0o777 == 0o600
    book_path.write_text(json.dumps([canonical_path(str(good)), "/", "자료", 3, canonical_path(str(tmp_path)) + "/링크"]), encoding="utf-8")
    assert PickedFolders(path=str(book_path)).folders == [canonical_path(str(good))]                          # 넓은 곳 · 바로가기 · 모양이 틀린 줄은 뺌
    for broken in ["{", "3", '{"a": 1}']:
        book_path.write_text(broken, encoding="utf-8")
        assert PickedFolders(path=str(book_path)).folders == []


async def test_pick_folder_command(monkeypatch, tmp_path):
    if os.name == "nt":
        pytest.skip("맥 · 리눅스의 셸로 흉내")
    for script, answer in [("printf '/자료/한글 폴더/\\n'", "/자료/한글 폴더/"), ("true", "")]:
        monkeypatch.setattr(folder_picker, "_command", lambda script=script: ["/bin/sh", "-c", script])
        assert await folder_picker.pick_folder() == answer
    for command in [["/bin/sh", "-c", "exit 3"], ["/없는/명령"], []]:
        monkeypatch.setattr(folder_picker, "_command", lambda command=command: command)
        with pytest.raises(PickError):
            await folder_picker.pick_folder()
    monkeypatch.setattr(folder_picker, "PICK_TIMEOUT_SEC", 0.2)
    monkeypatch.setattr(folder_picker, "_command", lambda: ["/bin/sh", "-c", f'echo $$ > "{tmp_path}/pid"; exec sleep 20'])
    started = time.monotonic()
    assert await folder_picker.pick_folder() == "" and time.monotonic() - started < 5
    with pytest.raises(ProcessLookupError):                                                                    # 창 프로그램이 남지 않음
        os.kill(int((tmp_path / "pid").read_text()), 0)


async def test_many_files_ask_first_and_stop_then_continue(make_web, media_config, tmp_path):
    media_config["tools"]["index"]["confirm_over_files"] = 5
    for number in range(30):
        (tmp_path / "자료" / f'글{number:02d}.md').write_text(f'# 글 {number}\n\n내용 {number}\n', encoding="utf-8")
    async with make_web() as web:
        path = str(tmp_path / "자료")
        assert (await web.post("/api/index/start", path=path)).json() == {"confirm": 34}
        assert (await web.client.get("/api/index/job")).json()["job"]["state"] == "none"
        assert (await web.post("/api/index/start", path=path, confirmed=True)).status_code == 202
        assert (await web.post("/api/index/start", path=path, confirmed=True)).status_code == 409      # 한 번에 하나
        while web.desk.job["current"] < 2:
            await asyncio.sleep(0.005)
        await web.client.post("/api/index/stop")
        job = await web.wait_job()
        assert job["report"]["stopped"] != "" and 0 < job["report"]["added"] < 34
        rest = await web.index(path)                            # 이어서 하면 남은 것만
        assert rest["report"]["added"] + job["report"]["added"] == 34 and rest["report"]["skipped"] == job["report"]["added"]


async def test_remove_keeps_original(make_web, tmp_path):
    async with make_web() as web:
        await web.index(tmp_path / "자료")
        doc_id = (await web.documents())["규정"]["doc_id"]
        assert (await web.post("/api/index/remove", doc_id=doc_id)).json() == {"title": "규정", "file_removed": False}
        assert "규정" not in await web.documents() and (tmp_path / "자료" / "규정.md").is_file()
        assert (await web.post("/api/index/remove", doc_id=doc_id)).status_code == 404


async def test_policy_blocks_index(make_web, media_config, tmp_path):
    media_config[POLICY_KEY] = PolicyReport(path="", sha256="", tools_deny=["index"])
    async with make_web() as web:
        assert (await web.post("/api/index/start", path=str(tmp_path / "자료"))).status_code == 403
        assert (await web.client.get("/api/search/status")).json()["index_reason"] != ""


#----------------------------------------------------------------------
# 3. 파일로 찾기 (US3) · 올리기
#----------------------------------------------------------------------
def left_files(folder)->list[str]:
    return [os.path.join(place, name) for place, _, names in os.walk(folder) for name in names]


async def test_search_by_picture_deletes_file(make_web, tmp_path):
    async with make_web() as web:
        await web.index(tmp_path / "자료")
        saved = (await web.upload("사진 <b>.png", "ok 원심펌프 임펠러 축 사진")).json()
        assert saved["mode"] == "picture" and saved["name"] == "사진 <b>.png" and len(left_files(tmp_path / "올린파일")) == 1
        found = (await web.post("/api/search/file", file_id=saved["file_id"])).json()
        assert found["mode"] == "picture" and found["columns"]["picture"]["looks"][0]["title"] == "펌프"
        assert [hit["kind"] for hit in found["columns"]["model"]["looks"]] == ["cad3d"]
        assert left_files(tmp_path / "올린파일") == []                                                 # 찾은 뒤 지움 (FR-010)
        assert (await web.post("/api/search/file", file_id=saved["file_id"])).status_code == 404
        # 이미 색인한 도면으로 => 자기 자신은 뺌
        doc_id = (await web.documents())["펌프"]["doc_id"]
        found = (await web.post("/api/search/file", doc_id=doc_id)).json()
        assert "펌프" not in [hit["title"] for hit in found["columns"]["picture"]["looks"]] and len(found["columns"]["model"]["looks"]) == 1
        # 똑같은 파일을 올리면 이미 있다고 알림
        same = (tmp_path / "자료" / "회의.mp3").read_text(encoding="utf-8")
        saved = (await web.upload("같은것.mp3", same)).json()
        found = (await web.post("/api/search/file", file_id=saved["file_id"])).json()
        assert any('"회의"' in note for note in found["notes"])
        # 깨진 파일이어도 남지 않음
        broken = (await web.upload("깨짐.png", "die")).json()
        response = await web.post("/api/search/file", file_id=broken["file_id"])
        assert response.status_code == 502 and left_files(tmp_path / "올린파일") == []


async def test_upload_limits(make_web, media_config, tmp_path):
    media_config["web"]["search"].update({"upload_max_mb": 1, "upload_total_mb": 1.5})
    folder = tmp_path / "올린파일"
    async with make_web() as web:
        assert (await web.upload("나쁨.exe", "가")).status_code == 415
        assert (await web.upload("", "가")).status_code == 415
        assert (await web.upload("빈것.mp3", "")).status_code == 400
        too_big = await web.upload("큼.mp3", b"a" * (1024 * 1024 + 1))
        assert too_big.status_code == 413 and "1MB" in too_big.json()["error"]

        # 크기를 알리지 않고 보내도 받다가 멈춤
        async def pieces():
            for _ in range(30):
                yield b"a" * 100_000
        response = await web.client.post("/api/uploads", content=pieces(), headers={"X-File-Name": "a.mp3"})
        assert response.status_code == 413
        assert left_files(folder) == []
        # 이름으로 폴더 밖에 쓸 수 없음
        saved = (await web.upload("../../밖.mp3", b"a" * 900_000)).json()
        assert saved["name"] == "밖.mp3" and all(path.startswith(str(folder)) for path in left_files(folder)) and len(left_files(folder)) == 1
        assert (await web.upload("둘째.mp3", b"a" * 900_000)).status_code == 507                       # 폴더 전체 상한
        assert (await web.post("/api/uploads/drop", file_id=saved["file_id"])).status_code == 204
        assert left_files(folder) == []
        if os.name != "nt":
            assert os.stat(folder).st_mode & 0o077 == 0


async def test_cut_upload_leaves_nothing(make_web, tmp_path):
    async with make_web() as web:
        reader, writer = await asyncio.open_connection("127.0.0.1", web.port)
        writer.write(f'POST /api/uploads HTTP/1.1\r\nHost: 127.0.0.1\r\nX-DA-Token: {TOKEN}\r\nX-File-Name: a.mp3\r\nContent-Length: 5000000\r\n\r\n'.encode()
                     + b"a" * 2_000_000)
        await writer.drain()
        for _ in range(100):
            if left_files(tmp_path / "올린파일"):
                break
            await asyncio.sleep(0.02)
        assert len(left_files(tmp_path / "올린파일")) == 1
        writer.close()
        for _ in range(100):
            if not left_files(tmp_path / "올린파일"):
                break
            await asyncio.sleep(0.02)
        assert left_files(tmp_path / "올린파일") == []


#----------------------------------------------------------------------
# 4. 올린 파일 안에서 찾기 · 재생 (US4)
#----------------------------------------------------------------------
async def test_search_inside_uploaded_file(make_web, tmp_path):
    async with make_web() as web:
        await web.index(tmp_path / "자료")
        saved = (await web.upload("새 회의.mp3", "옥상 배관 누수 점검 이야기\n승강기 교체 이야기")).json()
        assert saved["mode"] == "av"
        assert (await web.post("/api/uploads/prepare", file_id=saved["file_id"])).status_code == 202
        job = await web.wait_job()
        assert job["error"] == "" and job["doc_id"] != ""
        row = (await web.documents())["새 회의"]                                                        # 제목은 올린 이름
        assert row["is_upload"] is True and row["path"] == "" and row["doc_id"] == job["doc_id"]

        # 이 파일에서만 => 다른 파일 0건 (SC-003)
        found = (await web.post("/api/search", query="배관 누수", doc_id=job["doc_id"])).json()
        assert list(found["columns"]) == ["av"]
        assert {hit["doc_id"] for hit in found["columns"]["av"]["text"]} == {job["doc_id"]}

        # 같은 파일을 다시 올려도 한 벌
        again = (await web.upload("다른 이름.mp3", "옥상 배관 누수 점검 이야기\n승강기 교체 이야기")).json()
        await web.post("/api/uploads/prepare", file_id=again["file_id"])
        assert (await web.wait_job())["doc_id"] == job["doc_id"] and len(left_files(tmp_path / "올린파일")) == 1

        # 빼면 보관한 파일도 지움 (FR-010)
        assert (await web.post("/api/index/remove", doc_id=job["doc_id"])).json()["file_removed"] is True
        assert left_files(tmp_path / "올린파일") == [] and (tmp_path / "자료" / "회의.mp3").is_file()


# 비슷한 것 찾기 (US5) => 장면과 말을 따로, 맞는 자리와 함께. 찾은 뒤 파일은 지움
async def test_similar_recording(make_web, tmp_path):
    async with make_web() as web:
        await web.index(tmp_path / "자료")
        saved = (await web.upload("질문.mp3", "화장실 배관 누수 공사는 목요일 저녁")).json()
        found = (await web.post("/api/search/file", file_id=saved["file_id"])).json()
        assert found["mode"] == "av" and found["scene_hits"] == [] and found["speech_hits"][0]["title"] == "회의"
        span = found["speech_hits"][0]["spans"][0]
        assert span["start_ms"] <= 11000 <= span["end_ms"] and found["notes"] == []
        assert "path" not in found["speech_hits"][0] and left_files(tmp_path / "올린파일") == []
        # 이미 색인한 파일로 => 자기 자신은 빼고, 똑같은 파일이 있다고도 하지 않음. 원본은 지우지 않음
        doc_id = (await web.documents())["회의"]["doc_id"]
        found = (await web.post("/api/search/file", doc_id=doc_id)).json()
        assert found["speech_hits"] == [] and found["notes"] == [] and (tmp_path / "자료" / "회의.mp3").is_file()


async def test_failed_prepare_leaves_nothing(make_web, tmp_path):
    async with make_web() as web:
        saved = (await web.upload("깨짐.mp3", "die")).json()
        await web.post("/api/uploads/prepare", file_id=saved["file_id"])
        job = await web.wait_job()
        assert job["doc_id"] == "" and job["error"] != ""
        assert left_files(tmp_path / "올린파일") == [] and await web.documents() == {}


async def test_play_with_range(make_web, tmp_path):
    async with make_web() as web:
        await web.index(tmp_path / "자료")
        documents = await web.documents()
        whole = (tmp_path / "자료" / "회의.mp3").read_bytes()
        answer = (await web.post("/api/play", doc_id=documents["회의"]["doc_id"])).json()
        assert answer["media_type"] == "audio/mpeg" and TOKEN not in answer["url"]
        async with httpx.AsyncClient(base_url=f'http://127.0.0.1:{web.port}') as guest:                 # 토큰 없이 표만으로
            response = await guest.get(answer["url"])
            assert response.status_code == 200 and response.content == whole and response.headers["x-content-type-options"] == "nosniff"
            part = await guest.get(answer["url"], headers={"Range": "bytes=10-19"})                       # 필요한 부분만 (FR-013)
            assert part.status_code == 206 and part.content == whole[10:20]
            assert (await guest.get(answer["url"], headers={"Host": "evil.example"})).status_code == 403
            assert (await guest.get("/play/아무거나")).status_code == 403
            assert (await guest.get("/api/index/documents")).status_code == 403
            assert (await guest.post("/api/uploads", content=b"a", headers={"X-File-Name": "a.mp3"})).status_code == 403
            web.desk.tickets.tickets = {key: (path, time.monotonic() - 1) for key, (path, _) in web.desk.tickets.tickets.items()}
            assert (await guest.get(answer["url"])).status_code == 403                                    # 지난 표
        assert (await web.post("/api/play", doc_id=documents["규정"]["doc_id"])).status_code == 415
        # 색인한 뒤 원본을 바로가기로 바꿔치기해도 다른 파일이 나가지 않음
        secret = tmp_path / "비밀.txt"
        secret.write_text("비밀", encoding="utf-8")
        (tmp_path / "자료" / "회의.mp3").unlink()
        (tmp_path / "자료" / "회의.mp3").symlink_to(secret)
        assert (await web.post("/api/play", doc_id=documents["회의"]["doc_id"])).status_code == 404


# 자리가 크게 어긋나는 mp3 만 알아보기 (압축률이 바뀌고 길이 정보가 없는 것)
def test_seek_rough(tmp_path):
    from da_app.web.uploads import is_seek_rough

    # 44.1kHz MPEG1 Layer3 조각 하나 -in : number = 압축률 칸 번호 (5 → 64kbps, 9 → 128kbps)
    def frame(number:int, inside:bytes=b"")->bytes:
        size = 144 * {5: 64, 9: 128}[number] * 1000 // 44100
        return (b"\xff\xfb" + bytes([number << 4]) + b"\x00" + inside).ljust(size, b"\x00")

    tag = b"ID3\x04\x00\x00\x00\x00\x02\x00" + b"\xff" * 256       # 곡 정보 256바이트 (안에 조각처럼 보이는 글자)
    cases = {"고정.mp3": (frame(5) * 40, False), "바뀜.mp3": ((frame(5) + frame(9)) * 20, True), "곡정보_바뀜.mp3": (tag + (frame(5) + frame(9)) * 20, True),
             "길이있음.mp3": (frame(5, inside=b"\x00" * 32 + b"Xing") + (frame(5) + frame(9)) * 20, False), "빈파일.mp3": (b"", False), "바뀜.wav": ((frame(5) + frame(9)) * 20, False)}
    for name, (data, expected) in cases.items():
        (tmp_path / name).write_bytes(data)
        assert is_seek_rough(str(tmp_path / name)) is expected, name
    assert is_seek_rough(str(tmp_path / "없음.mp3")) is False


def test_play_ticket_types(tmp_path):
    tickets = PlayTickets()
    page = tmp_path / "화면.html"
    page.write_text("<script>", encoding="utf-8")
    with pytest.raises(UploadError, match="형식"):
        tickets.issue(canonical_path(str(page)))


#----------------------------------------------------------------------
# 5. 볼 수 없는 문서 (FR-007) — 없는 것과 같은 말
#----------------------------------------------------------------------
async def test_hidden_documents(make_web, tmp_path):
    async with make_web() as web:
        await web.index(tmp_path / "자료")
        documents = await web.documents()
        found = (await web.post("/api/search", query="펌프")).json()
        media_id = found["columns"]["picture"]["looks"][0]["media_id"]
    async with make_web(groups=["영업"]) as web:
        assert await web.documents() == {}
        found = (await web.post("/api/search", query="펌프")).json()
        assert all(column == {"text": [], "looks": []} for column in found["columns"].values())
        for doc_id in [documents["회의"]["doc_id"], "d_000000000000"]:
            answers = [await web.post("/api/play", doc_id=doc_id), await web.post("/api/index/remove", doc_id=doc_id),
                       await web.post("/api/search", query="펌프", doc_id=doc_id), await web.post("/api/search/file", doc_id=doc_id)]
            assert [(answer.status_code, answer.json()["error"]) for answer in answers] == [(404, "찾을 수 없습니다")] * 4
        assert (await web.client.get(f'/api/search/preview/{media_id}')).json() == (await web.client.get("/api/search/preview/99999")).json()


#----------------------------------------------------------------------
# 6. 주소로 받기 (US6 · FR-011)
#----------------------------------------------------------------------
class _FileHandler(BaseHTTPRequestHandler):
    seen:list = []

    def do_GET(self):
        _FileHandler.seen.append((self.path, self.headers["Host"]))
        body, status, headers = b"a" * 300_000, 200, {"Content-Type": "audio/mpeg"}
        if self.path.startswith("/page"):
            headers = {"Content-Type": "text/html; charset=utf-8"}
        if self.path.startswith("/move?to="):
            status, body, headers = 302, b"", {"Location": self.path[len("/move?to="):]}
        if self.path.startswith("/loop"):
            status, body, headers = 302, b"", {"Location": "/loop.mp3"}
        if self.path.startswith("/named"):
            headers["Content-Disposition"] = 'attachment; filename="talk.mp3"'
        self.send_response(status)
        for name, value in headers.items():
            self.send_header(name, value)
        if not self.path.startswith("/unknown"):
            self.send_header("Content-Length", str(len(body) * (2 if self.path.startswith("/cut") else 1)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_args):
        pass


@pytest.fixture
def file_server():
    _FileHandler.seen = []
    server = ThreadingHTTPServer(("127.0.0.1", 0), _FileHandler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server
    server.shutdown()
    server.server_close()


# 이름 풀기와 접속할 곳만 바꾼 받기 => 검사한 IP 를 connected 에 적고 시험 서버로 잇는다
class TestFetcher(UrlFetcher):
    __test__ = False

    def __init__(self, port:int, addresses:dict, **options):
        super().__init__(hosts=options.pop("hosts", ["files.test", f'files.test:{port}', f'inside.test:{port}']), private_nets=options.pop("private_nets", []),
                         timeout_sec=options.pop("timeout_sec", 30))
        self.addresses = addresses
        self.test_port = port
        self.connected:list = []

    def _resolve(self, host, port):
        answers = self.addresses[host]
        if len(answers) > 0 and isinstance(answers[0], list):               # 물을 때마다 다른 답
            return answers.pop(0)
        return answers

    def _open_socket(self, ip, port):
        self.connected.append(ip)
        return super()._open_socket("127.0.0.1", self.test_port)


def test_url_text_checks():
    fetcher = UrlFetcher(hosts=["files.test", "big.test:8443", "xn--9k3b21rm1d.test"], private_nets=[], timeout_sec=5)
    for bad in ["ftp://files.test/a.mp3", "file:///etc/passwd", "//files.test/a.mp3", "files.test/a.mp3", "", "http://", "http://files.test:99999/a.mp3",
                "http://user:pw@files.test/a.mp3", "http://files.test@evil.test/a.mp3", "http://evil.test/a.mp3", "http://files.test.evil.test/a.mp3",
                "http://sub.files.test/a.mp3", "http://files.test:22/a.mp3", "http://big.test/a.mp3", "http://127.0.0.1/a.mp3", "http://[::1]/a.mp3",
                "http://files.test\\@evil.test/a.mp3"]:
        with pytest.raises(FetchError):
            fetcher.check_url(bad)
    assert fetcher.check_url("https://FILES.test/회의 1.mp3?x=가")[1:] == ("files.test", 443, "/" + quote("회의 1.mp3") + "?x=" + quote("가"))
    assert fetcher.check_url("https://big.test:8443/a.mp3")[2] == 8443


def test_blocked_addresses():
    fetcher = UrlFetcher(hosts=[], private_nets=[ipaddress.ip_network("192.168.10.0/24"), ipaddress.ip_network("127.0.0.0/8")], timeout_sec=5)
    for bad in ["127.0.0.1", "127.8.8.8", "0.0.0.0", "10.0.0.5", "172.16.0.1", "192.168.0.7", "169.254.169.254", "100.64.0.1", "224.0.0.1", "255.255.255.255",
                "::1", "::", "fe80::1", "fc00::1", "::ffff:127.0.0.1", "::ffff:10.0.0.5", "64:ff9b::7f00:1", "2002:7f00:1::", "ff02::1", "fe80::1%en0"]:
        assert fetcher.is_allowed_ip(bad) is False, bad
    for good in ["8.8.8.8", "192.168.10.9", "::ffff:192.168.10.9", "2606:4700::1111"]:
        assert fetcher.is_allowed_ip(good) is True, good


def test_fetch_checks_every_hop(file_server):
    port = file_server.server_port
    base = f'http://files.test:{port}'

    def fetch(path, addresses, **options):
        fetcher = TestFetcher(port, addresses, **options)
        return fetcher, lambda: fetcher.open(path)
    public = {"files.test": ["93.184.216.34"], "inside.test": ["10.0.0.5"]}

    # 정상 => 검사한 IP 로 접속하고 Host 는 이름 그대로
    fetcher, run = fetch(f'{base}/a/%ED%9A%8C%EC%9D%98.mp3', public)
    opened = run()
    assert opened.name == "회의.mp3" and opened.size == 300_000 and fetcher.connected == ["93.184.216.34"]
    assert _FileHandler.seen[-1][1] == f'files.test:{port}'
    opened.close()
    assert fetch(f'{base}/named/x', public)[1]().name == "talk.mp3"

    # 막힘 => 접속하지 않음
    for path, addresses in [(f'{base}/a.mp3', {"files.test": ["10.0.0.5"]}), (f'{base}/a.mp3', {"files.test": ["93.184.216.34", "127.0.0.1"]}),
                            (f'{base}/a.mp3', {"files.test": []})]:
        fetcher, run = fetch(path, addresses)
        with pytest.raises(FetchError):
            run()
        assert fetcher.connected == []
    # 허락한 서버가 사내 주소 · 허락하지 않은 서버로 보냄 => 첫 접속 하나뿐 (SC-008)
    for target in [f'http://inside.test:{port}/a.mp3', "http://169.254.169.254/latest/meta.mp3", "http://localhost/a.mp3", "file:///etc/passwd", "//evil.test/a.mp3"]:
        fetcher, run = fetch(f'{base}/move?to={target}', public)
        with pytest.raises(FetchError):
            run()
        assert len(fetcher.connected) == 1, target
    # 이름이 두 번째에는 사내 주소를 가리킴 (DNS 바꿔치기)
    fetcher, run = fetch(f'{base}/move?to=/b.mp3', {"files.test": [["93.184.216.34"], ["127.0.0.1"]]})
    with pytest.raises(FetchError, match="사내 주소"):
        run()
    # 끝없이 옮겨 감 · 웹 페이지 · 파일이 아닌 주소
    for path, reason in [("/loop.mp3", "너무 여러 번"), ("/page.mp3", "바로 가리키는"), ("/", "바로 가리키는")]:
        with pytest.raises(FetchError, match=reason):
            fetch(base + path, public)[1]()
    # 사내 대역을 적었으면 됨
    assert fetch(f'http://inside.test:{port}/a.mp3', public, private_nets=[ipaddress.ip_network("10.0.0.0/24")])[1]().size == 300_000
    # 시간 상한
    opened = fetch(f'{base}/a.mp3', public, timeout_sec=0)[1]()
    with pytest.raises(FetchError, match="시간"):
        opened.read(1000)


async def test_url_over_http(make_web, media_config, tmp_path, file_server):
    port = file_server.server_port
    public = {"files.test": ["93.184.216.34"], "inside.test": ["10.0.0.5"]}
    async with make_web() as web:
        assert (await web.post("/api/uploads/url", url="http://files.test/a.mp3")).status_code == 403             # url_hosts 가 비면 꺼짐
    media_config["web"]["search"].update({"url_hosts": [f'files.test:{port}'], "url_max_mb": 1})
    async with make_web() as web:
        web.desk.fetcher = TestFetcher(port, public)

        async def fetch(path:str)->dict:
            response = await web.post("/api/uploads/url", url=f'http://files.test:{port}{path}')
            assert response.status_code == 202, response.text
            while True:
                state = (await web.client.get("/api/uploads/url")).json()["fetch"]
                if state["state"] == "done":
                    return state
                await asyncio.sleep(0.02)
        state = await fetch("/녹음.mp3")
        assert state["error"] == "" and state["file"]["name"] == "녹음.mp3" and state["file"]["mode"] == "av" and state["file"]["size"] == 300_000
        assert len(left_files(tmp_path / "올린파일")) == 1
        await web.post("/api/uploads/drop", file_id=state["file"]["file_id"])
        assert "끊겼" in (await fetch("/cut.mp3"))["error"]                                                      # 알린 크기보다 덜 옴
        assert "받을 수 없는 형식" in (await fetch("/a.exe"))["error"]
        assert left_files(tmp_path / "올린파일") == []
        bad = await web.post("/api/uploads/url", url="http://evil.test/a.mp3")
        assert bad.status_code == 403 and "허락되지 않은 서버" in bad.json()["error"]


#----------------------------------------------------------------------
# 7. 화면 파일
#----------------------------------------------------------------------
def test_static_find_js():
    from da_app.web import STATIC_DIR
    with open(os.path.join(STATIC_DIR, "find.js"), encoding="utf-8") as f:
        script = f.read()
    for dangerous in ["innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval(", "new Function", "setTimeout(\"", "DOMParser",
                      "createContextualFragment"]:
        assert dangerous not in script, dangerous
    with open(os.path.join(STATIC_DIR, "index.html"), encoding="utf-8") as f:
        page = f.read()
    for name in re.findall(r'\$\("([a-z-]+)"\)', script):                                                       # 화면에 없는 칸을 찾지 않는지
        assert f'id="{name}"' in page, name


#----------------------------------------------------------------------
# [bong][2026-12-27] 근거 칸에 모델이 본 장면의 시간 (DA-030 T011)
#----------------------------------------------------------------------
async def test_evidence_shows_looked_times(make_web, tmp_path):
    async with make_web() as web:
        await web.index(tmp_path / "자료")
        doc_id = (await web.documents())["회의"]["doc_id"]
        evidence = Evidence(doc_id=doc_id, title="회의", section_path="본 장면 0:01, 0:04", looked_ms=[1600, 4800]).model_dump()
        shown = await make_evidence_reader(doc_search=web.app.retriever, groups=["all"])(evidence)
        assert shown["looked_ms"] == [1600, 4800] and "배관 누수" in shown["text"] and shown["section_path"] == ""
        # 볼 수 없는 문서 => 시간도 재생 표도 나오지 않음
        hidden = await make_evidence_reader(doc_search=web.app.retriever, groups=["영업"])(evidence)
        assert "looked_ms" not in hidden and hidden["text"] == ""
    async with make_web(groups=["영업"]) as web:
        assert (await web.post("/api/play", doc_id=doc_id)).status_code == 404 and web.desk.tickets.tickets == {}


#----------------------------------------------------------------------
# [bong][2026-12-28] 파싱 보기 · 문제 표시 (DA-032)
#----------------------------------------------------------------------
async def parse_of(web, doc_id, **options):
    return await web.client.get("/api/index/parse", params={"doc_id": doc_id, **options})


async def test_parse_view(make_web, media_config, tmp_path):
    media_config["trace"]["dir"] = str(tmp_path / "logs")
    sections = "\n\n".join(f'## 제{number}조\n\n' + f'{number}번째 조항의 글이다. ' * 60 for number in range(1, 71))
    (tmp_path / "자료" / "긴글.md").write_text(f'# 긴글\n\n{sections}\n\n| 지역 | 금액 |\n|---|---|\n| 서울 | 9만원 |\n', encoding="utf-8")
    async with make_web() as web:
        await web.index(tmp_path / "자료")
        documents = await web.documents()
        doc_id = documents["긴글"]["doc_id"]
        first = (await parse_of(web, doc_id)).json()
        assert first["chunk_count"] == documents["긴글"]["chunks"] > 50 and len(first["chunks"]) == 50 and first["same_as_index"] is True
        rest = (await parse_of(web, doc_id, offset=50, limit=200)).json()
        numbers = [chunk["no"] for chunk in first["chunks"] + rest["chunks"]]
        assert numbers == list(range(first["chunk_count"])) and [chunk["no"] for chunk in rest["chunks"] if chunk["has_table"]] == [numbers[-1]]
        # 이력에는 이름과 청크 수만 (FR-011)
        call = web.recorder.calls[-1]
        assert (call.name, call.result_count, list(call.args)) == ("web_parse_view", first["chunk_count"], ["doc_id"])
        # 문제 표시 => 글은 남지 않음
        assert first["issue_kinds"]["table_broken"] == "표 깨짐"
        answer = await web.post("/api/index/parse/issue", doc_id=doc_id, chunk_no=3, kind="table_broken", note="비밀 메모")
        assert answer.json() == {"ok": True, "text_saved": False}
        row = json.loads((tmp_path / "logs" / "parse_issues.jsonl").read_text(encoding="utf-8"))
        assert (row["file_name"], row["chunk_no"], row["source"], row["note_len"]) == ("긴글.md", 3, "web", 5) and "비밀" not in str(row) and "조항" not in str(row)
        for wrong in [{"chunk_no": 9999, "kind": "other"}, {"chunk_no": 3, "kind": "엉뚱"}, {"chunk_no": "3", "kind": "other"}, {"chunk_no": 3, "kind": "other", "note": "가" * 1001}]:
            assert (await web.post("/api/index/parse/issue", doc_id=doc_id, **wrong)).status_code == 400
        for wrong in [{"offset": "-1"}, {"limit": "0"}, {"limit": "9999"}, {"limit": "가"}]:
            assert (await parse_of(web, doc_id, **wrong)).status_code == 400
    # 색인한 뒤 청킹 설정을 바꾸면 알림 (FR-010)
    media_config["parser"]["chunk"]["tokens"] = 128
    async with make_web() as web:
        assert (await parse_of(web, doc_id)).json()["same_as_index"] is False


# 볼 수 없는 것 => 모두 거절 (SC-005)
async def test_parse_view_refuses(make_web, media_config, tmp_path):
    async with make_web() as web:
        await web.index(tmp_path / "자료")
        documents = {title: row["doc_id"] for title, row in (await web.documents()).items()}
        assert (await parse_of(web, documents["회의"])).status_code == 415
        # 색인 중이면 기다리게
        web.desk.is_indexing = lambda: True
        assert (await parse_of(web, documents["규정"])).status_code == 409
        del web.desk.is_indexing
        # 원본이 사라짐
        (tmp_path / "자료" / "규정.md").rename(tmp_path / "자료" / "옮김.md")
        gone = await parse_of(web, documents["규정"])
        assert gone.status_code == 404 and gone.json()["error"] == "원본 파일이 없어 다시 읽을 수 없습니다"
        (tmp_path / "자료" / "옮김.md").rename(tmp_path / "자료" / "규정.md")
        unknown = [await parse_of(web, doc_id) for doc_id in ["d_없음", "", "../규정"]]
        assert {(answer.status_code, answer.json()["error"]) for answer in unknown} == {(404, "찾을 수 없습니다")}
        for doc_id in ["m_1234", "m_없음"]:
            assert (await parse_of(web, doc_id)).status_code == 403
    # 보기 범위 밖 => 없는 문서와 같은 말
    async with make_web(groups=["인사팀"]) as web:
        for answer in [await parse_of(web, documents["규정"]), await web.post("/api/index/parse/issue", doc_id=documents["규정"], chunk_no=0, kind="other")]:
            assert (answer.status_code, answer.json()["error"]) == (404, "찾을 수 없습니다")
    # 허락한 폴더가 바뀌어 밖이 된 문서 · 원본 자리에 놓인 바깥 바로가기
    outside = tmp_path / "밖.md"
    outside.write_text("밖의 비밀", encoding="utf-8")
    (tmp_path / "자료" / "규정.md").unlink()
    (tmp_path / "자료" / "규정.md").symlink_to(outside)
    async with make_web() as web:
        answer = await parse_of(web, documents["규정"])
        assert answer.status_code == 403 and "비밀" not in answer.text
    media_config["web"]["search"]["index_roots"] = [str(tmp_path / "다른곳")]
    async with make_web() as web:
        assert (await parse_of(web, documents["규정"])).status_code == 403


#----------------------------------------------------------------------
# [bong][2026-12-29] 채팅에서 도면 · 사진 미리보기 (FR-025)
#----------------------------------------------------------------------
async def test_chat_pictures(make_web, media_config, tmp_path):
    async def ask(web, *doc_ids):
        return (await web.client.get("/api/search/pictures", params={"doc_id": list(doc_ids)})).json()["documents"]

    for number in range(3):
        (tmp_path / "자료" / f'도면{number}.dxf').write_text(f'ok 도면 {number} 번', encoding="utf-8")
    async with make_web() as web:
        await web.index(tmp_path / "자료")
        documents = await web.documents()
        pump, bolt, rule, talk = [documents[name]["doc_id"] for name in ["펌프", "부품", "규정", "회의"]]
        found = await ask(web, rule, bolt, pump, pump, talk, "d_0000000000000000")
        assert [(row["title"], row["kind"]) for row in found] == [("부품", "cad3d"), ("펌프", "cad")]            # 답에 적힌 차례, 글 · 녹음 · 없는 문서는 빠짐
        assert len(found[0]["pictures"]) >= 1 and found[0]["pictures"] == sorted(found[0]["pictures"])
        preview = await web.client.get(f'/api/search/preview/{found[1]["pictures"][0]}')
        assert "원심펌프" in preview.content.decode("utf-8")                                                  # 바로 그 문서의 그림
        many = await ask(web, *[row["doc_id"] for row in documents.values()])
        assert len(many) == 3                                                                                  # 문서는 3개까지
        assert await ask(web) == []
    async with make_web(groups=["영업"]) as web:                                                               # 볼 수 없는 문서
        assert await ask(web, pump) == []
    media_config["store"]["uni"]["media"]["enabled"] = False
    async with make_web() as web:
        assert web.desk.can_show_pictures() is False and await ask(web, pump) == []
    media_config["web"]["search"]["enabled"] = False
    async with make_web() as web:
        assert web.desk.can_show_pictures() is False
        assert (await web.client.get("/api/search/pictures", params={"doc_id": pump})).status_code == 409


def test_picture_docs():
    from da_app.web.session import WebTab, picture_docs
    from da_core import AgentResult, ToolCallRecord
    tab = WebTab.__new__(WebTab)
    tab.last_docs = []
    first, second = "d_" + "1" * 16, "d_" + "2" * 16
    result = AgentResult(answer=f'나 [{second}] 가 [{first}]', evidence=[Evidence(doc_id=first), Evidence(doc_id=second), Evidence(doc_id="f_123456")])
    assert picture_docs(tab, "캐드 있어?", result) == [second, first]                                          # 답에 적힌 차례
    plain = AgentResult(answer="네, 아래에 있습니다.")
    assert picture_docs(tab, "화면 보여줘", plain) == [second, first]                                          # 번호 없이 답해도 앞의 것
    assert picture_docs(tab, "고마워", plain) == []
    searched = AgentResult(answer="없습니다.", tool_calls=[ToolCallRecord(name="find_media", agent="main", args={}, ok=True)])
    assert picture_docs(tab, "헬리콥터 도면 보여줘", searched) == []                                           # 새로 찾아 없었으면 앞의 것을 내놓지 않음
    assert picture_docs(tab, "화면 보여줘", AgentResult(answer=f'[{first}]', evidence=[Evidence(doc_id=first)], status="error")) == []


# [bong][2026-12-29] 찾기 탭 오른쪽 칸의 동영상 장면 (FR-026)
async def test_video_scene_at_time(make_web, media_config, tmp_path):
    (tmp_path / "자료" / "공장.mp4").write_text("컨베이어 점검을 시작합니다---ok 노란 크레인---ok 빨간 소화기", encoding="utf-8")
    (tmp_path / "자료" / "창고.mp4").write_text("재고를 확인합니다---ok 파란 상자", encoding="utf-8")
    async with make_web() as web:
        await web.index(tmp_path / "자료")
        documents = await web.documents()

        async def scene(title, at_ms):
            return await web.client.get("/api/search/scene", params={"doc_id": documents[title]["doc_id"], "at_ms": at_ms})
        for at_ms, words in [(0, "크레인"), (19999, "크레인"), (20000, "소화기")]:
            found = (await scene("공장", at_ms)).json()
            assert found["start_ms"] <= at_ms < found["end_ms"]
            preview = await web.client.get(f'/api/search/preview/{found["media_id"]}')
            assert words in preview.content.decode("utf-8")
        assert (await scene("공장", 40000)).json()["media_id"] is None                      # 맞는 장면이 없으면 다른 그림을 내지 않음
        assert (await scene("회의", 0)).json()["media_id"] is None                          # 녹음
        for bad in ["-1", "가", "", "1.5", "9" * 11]:
            assert (await scene("공장", bad)).status_code == 400
        video_id = documents["공장"]["doc_id"]

        # [bong][2026-12-29] 채팅의 미리보기에도 그 시간 장면 (FR-027). 시간이 없거나 이상하면 첫 장면
        async def picture(*at):
            return (await web.client.get("/api/search/pictures", params={"doc_id": [documents["펌프"]["doc_id"], video_id], "at": list(at)})).json()["documents"]
        for at, words, is_found in [(["", "20000"], "소화기", True), (["", "0"], "크레인", True), (["20000", ""], "크레인", False), ([], "크레인", False), (["", "가"], "크레인", False)]:
            pump, video = await picture(*at)
            assert (pump["kind"], video["kind"], video["is_found"], len(video["pictures"])) == ("cad", "video", is_found, 1)
            preview = await web.client.get(f'/api/search/preview/{video["pictures"][0]}')
            assert words in preview.content.decode("utf-8"), at
        assert [row["kind"] for row in await picture("", "99000")] == ["cad"]               # 맞는 장면이 없으면 뺌
    async with make_web(groups=["영업"]) as web:                                            # 볼 수 없는 동영상
        assert (await web.client.get("/api/search/scene", params={"doc_id": video_id, "at_ms": 0})).status_code == 404


# [bong][2026-12-29] 번호 없이 이름만 적은 답에서도 그림을 찾음 (FR-027)
async def test_named_in(make_web, media_config, tmp_path):
    folder = tmp_path / "자료"
    (folder / "현장배치도.dxf").write_text("ok 현장", encoding="utf-8")
    (folder / "현장배치도_1.dxf").write_text("ok 현장 하나", encoding="utf-8")
    (folder / "현장배치도_10.dxf").write_text("ok 현장 열", encoding="utf-8")
    (folder / "숙박비규정.md").write_text("# 숙박비\n\n하루 팔만원", encoding="utf-8")
    async with make_web() as web:
        await web.index(folder)

        async def names(text):
            return [row["title"] for row in await web.desk.named_in(text)]
        assert await names("**현장배치도_10**과 현장배치도를 찾았습니다") == ["현장배치도_10", "현장배치도"]      # 답에 적힌 차례, _1 은 아님
        assert await names("| 현장배치도_1.dxf | 도면 |") == ["현장배치도_1"]
        assert await names("숙박비규정 과 펌프") == []                                                        # 글 문서 · 너무 짧은 이름
    async with make_web(groups=["영업"]) as web:
        assert await web.desk.named_in("현장배치도") == []
    media_config["web"]["search"]["enabled"] = False
    async with make_web() as web:
        assert await web.desk.named_in("현장배치도") == []
