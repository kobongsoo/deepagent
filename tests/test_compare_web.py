#----------------------------------------------------------------------
# 웹 화면 [비교] 탭 시험 (DA-027) — 실제 uvicorn 서버 · 가짜 읽기
#----------------------------------------------------------------------
import asyncio
import json
import os
import re
import threading
from types import SimpleNamespace

import httpx
import pytest
import uvicorn

from da_adapters import JsonlRecorder
from da_app.compare_setup import CompareRefused, check_compare_allowed, compare_settings
from da_app.web import STATIC_DIR, CompareDesk, build_web_app
from da_compare import CompareError, ReadStopped
from da_core import ConfigError
from test_compare import picture_bytes

TOKEN = "시험토큰".encode().hex()
SECRET_NAME = "<img src=x onerror=alert(1)> 비밀사과"


def config_of(**compare):
    return {"compare": {"enabled": True, **compare}, "llm": {"base_url": "http://127.0.0.1:8085/v1", "model": "m"}, "web": {}}


def values(name="사과, 1kg", price=10000, **more):
    return {"name": name, "price": price, "rating": 4.5, "reviews": 100, **more}


# 가짜 읽기 => 그림마다 정해 둔 상품을 넘김. gate 를 주면 열릴 때까지 기다림
class FakeListReader:
    def __init__(self, *pages, gate=None, error=None):
        self.pages = list(pages)
        self.gate = gate
        self.error = error
        self.calls = 0

    def read(self, image, on_product, should_stop):
        page = self.pages[self.calls % len(self.pages)]
        self.calls += 1
        for item in page:
            on_product(dict(item))
        while self.gate is not None and not self.gate.wait(0.01):
            if should_stop():
                raise ReadStopped()
        if self.error is not None:
            raise self.error
        return len(page), True


class Site:
    def __init__(self, desk):
        web_app = build_web_app(hub=SimpleNamespace(), token=TOKEN, read_evidence=None, compare_desk=desk)
        self.desk = desk
        self.server = uvicorn.Server(uvicorn.Config(web_app, host="127.0.0.1", port=0, log_level="warning", lifespan="off", timeout_graceful_shutdown=1))

    async def __aenter__(self):
        self.task = asyncio.create_task(self.server.serve())
        while not self.server.started:
            await asyncio.sleep(0.01)
        port = self.server.servers[0].sockets[0].getsockname()[1]
        self.client = httpx.AsyncClient(base_url=f'http://127.0.0.1:{port}', headers={"X-DA-Token": TOKEN}, timeout=10)
        return self

    async def __aexit__(self, *exc):
        await self.client.aclose()
        if self.desk is not None:
            await self.desk.aclose()
        self.server.should_exit = True
        await self.task

    async def add(self, data=None):
        return await self.client.post("/api/compare/images", content=data if data is not None else picture_bytes())

    async def status(self):
        return (await self.client.get("/api/compare")).json()

    async def finish(self):
        for _ in range(500):
            data = await self.status()
            if data["state"] != "reading":
                return data
            await asyncio.sleep(0.01)
        raise AssertionError("끝나지 않음")

    async def edit(self, no, field, value):
        return await self.client.post("/api/compare/edit", json={"no": no, "field": field, "value": value})


def desk_of(tmp_path, *pages, clock=None, config=None, **more):
    recorder = JsonlRecorder(folder=str(tmp_path / "logs"), save_text=True)
    options = {} if clock is None else {"clock": clock}
    return CompareDesk(config=config or config_of(), recorder=recorder, reader=FakeListReader(*(pages or [[]]), **more), **options)


#----------------------------------------------------------------------
# 1. 처음부터 끝까지
#----------------------------------------------------------------------
async def test_whole_flow_and_nothing_left_on_disk(tmp_path):
    page = [values(SECRET_NAME + ", 1kg", 9999), values("사과 나, 2kg", 15000, is_ad=True), values("사과 다, 1kg", 12345, rating=4.9), values("사과 라, 1kg", None)]
    async with Site(desk_of(tmp_path, page)) as site:
        assert (await site.client.post("/api/compare/start")).status_code == 400            # 그림이 없음
        assert (await site.add()).status_code == 200
        assert (await site.client.post("/api/compare/start")).status_code == 202
        data = await site.finish()
        assert data["state"] == "done" and data["unit_text"] == "100g당" and len(data["picks"]) == 3 and data["compared"] == 3
        assert data["products"][0]["name"].startswith("<img") and data["products"][1]["ad"] and data["products"][3]["reason"] == "가격을 못 읽음"
        assert (data["products"][2]["image"], data["products"][2]["order"]) == (1, 3)
        # 지우면 아무것도 안 남음
        data = (await site.client.post("/api/compare/clear")).json()
        assert data["images"] == [] and data["products"] == [] and data["state"] == "idle"

    # 남은 파일은 실행 기록뿐이고, 글을 남기는 설정(save_text)이어도 상품 이름 · 가격이 없음
    files = [os.path.join(folder, name) for folder, _, names in os.walk(tmp_path) for name in names]
    assert len(files) == 1
    text = open(files[0], encoding="utf-8").read()
    assert "비밀사과" not in text and "9999" not in text and "12345" not in text
    row = json.loads(text)
    assert row["source"] == "compare" and row["compare"] == {"end": "done", "images": 1, "products": 4}


async def test_edit_recalculates_without_model(tmp_path):
    desk = desk_of(tmp_path, [values("가, 1kg", 1000, unit_price=1000), values("나, 1kg", 9000), values("다", 8000)])
    async with Site(desk) as site:
        await site.add(); await site.client.post("/api/compare/start")
        data = await site.finish()
        assert data["products"][0]["can_confirm"] and data["products"][2]["reason"] == "용량을 모름"
        data = (await site.edit(0, "price", "10,000원")).json()
        assert data["products"][0]["price"] == 10000 and data["products"][0]["reason"] == "" and data["products"][0]["edited"] == ["price"]
        data = (await site.edit(2, "size", "500g x 2개")).json()
        assert data["products"][2]["cost"] == 800 and data["compared"] == 3
        data = (await site.edit(1, "removed", True)).json()
        assert data["products"][1]["reason"] == "직접 뺌" and data["compared"] == 2
        assert (await site.edit(1, "removed", False)).json()["compared"] == 3
        assert (await site.edit(0, "rating", "")).json()["products"][0]["rating"] is None
        for no, field, value in [(0, "price", "만원"), (0, "price", "nan"), (0, "price", "-1"), (0, "rating", 6), (0, "size", "많이"), (0, "name", "x"), (0, "removed", "예"),
                                 (0, "reviews", True), (0, "price", [1])]:
            assert (await site.edit(no, field, value)).status_code == 400, (field, value)
        for no in [-1, 99]:
            assert (await site.edit(no, "price", 1)).status_code == 404
        assert desk._reader.calls == 1                                                       # 모델은 처음 한 번만


#----------------------------------------------------------------------
# 2. 읽는 중 · 멈춤 · 실패
#----------------------------------------------------------------------
async def test_one_at_a_time_and_stop(tmp_path):
    gate = threading.Event()
    async with Site(desk_of(tmp_path, [values()], gate=gate)) as site:
        await site.add(); await site.client.post("/api/compare/start")
        for _ in range(200):
            data = await site.status()
            if len(data["products"]) == 1:
                break
            await asyncio.sleep(0.01)
        assert data["state"] == "reading" and data["picks"] == [] and len(data["products"]) == 1      # 읽은 만큼 먼저 보임
        assert (await site.client.post("/api/compare/start")).status_code == 409
        assert (await site.add()).status_code == 409 and (await site.edit(0, "price", 1)).status_code == 409
        assert (await site.client.post("/api/compare/clear")).status_code == 409
        assert (await site.client.post("/api/compare/stop")).status_code == 204
        data = await site.finish()
        assert data["state"] == "stopped" and len(data["picks"]) == 1
        assert (await site.client.post("/api/compare/start")).status_code == 202               # 멈춘 뒤 다시 시작
        gate.set()
        assert (await site.finish())["state"] == "done"


async def test_nothing_and_errors(tmp_path):
    async with Site(desk_of(tmp_path, [])) as site:
        await site.add(); await site.client.post("/api/compare/start")
        data = await site.finish()
        assert data["state"] == "nothing" and "상품 목록을 찾지 못했습니다" in data["message"]
    async with Site(desk_of(tmp_path, [values()], [])) as site:
        await site.add(); await site.add(); await site.client.post("/api/compare/start")
        data = await site.finish()
        assert data["state"] == "done" and data["message"].startswith("2번째 그림")
    for error, word in [(CompareError("모델 서버가 꺼짐"), "모델 서버가 꺼짐"), (ValueError(SECRET_NAME), "ValueError")]:
        async with Site(desk_of(tmp_path, [values()], error=error)) as site:
            await site.add(); await site.client.post("/api/compare/start")
            data = await site.finish()
            assert data["state"] == "error" and word in data["message"] and "비밀사과" not in data["message"]


#----------------------------------------------------------------------
# 3. 상한 · 지우기 · 막기
#----------------------------------------------------------------------
async def test_limits(tmp_path):
    async with Site(desk_of(tmp_path, config=config_of(max_images=2))) as site:
        assert (await site.add(b"not a picture")).status_code == 400
        assert (await site.add(b"x" * (10 * 1024 * 1024 + 1))).status_code == 413
        first = (await site.add()).json()["image"]
        assert (await site.add()).status_code == 200 and (await site.add()).status_code == 400
        data = (await site.client.delete("/api/compare/images/" + first)).json()
        assert len(data["images"]) == 1 and first not in data["images"]


async def test_old_things_are_forgotten(tmp_path):
    now = [1000.0]
    desk = desk_of(tmp_path, [values()], clock=lambda: now[0])
    async with Site(desk) as site:
        await site.add(); await site.client.post("/api/compare/start"); await site.finish()
        now[0] += 29 * 60
        desk.drop_old()
        assert len(desk.images) == 1 and len(desk.products) == 1
        now[0] += 2 * 60
        desk.drop_old()                                                                    # 화면이 묻지 않아도 스스로 지우는 길
        assert desk.images == {} and desk.products == [] and "지웠습니다" in (await site.status())["message"]


async def test_guard_token_and_host(tmp_path):
    async with Site(desk_of(tmp_path)) as site:
        for method, path in [("GET", "/api/compare"), ("POST", "/api/compare/images"), ("POST", "/api/compare/start"), ("POST", "/api/compare/edit")]:
            assert (await site.client.request(method, path, headers={"X-DA-Token": "wrong"})).status_code == 403
            assert (await site.client.request(method, path, headers={"Host": "evil.example"})).status_code == 403


async def test_off_or_outside_model(tmp_path):
    async with Site(desk_of(tmp_path, config={**config_of(), "compare": {}})) as site:
        assert await site.status() == {"enabled": False} and (await site.add()).status_code == 403
    outside = {**config_of(), "llm": {"base_url": "https://api.example.com/v1", "model": "m"}}
    async with Site(desk_of(tmp_path, config=outside)) as site:
        assert "밖으로 나갑니다" in (await site.status())["reason"] and (await site.add()).status_code == 403


#----------------------------------------------------------------------
# 4. 설정 · 이력 · 다른 길로 시작할 수 없음
#----------------------------------------------------------------------
def test_settings():
    assert compare_settings({}) == {"enabled": False, "max_images": 5, "min_reviews": 10, "keep_minutes": 30, "price_weight": 0.5, "skip_ads": False}
    for wrong in [{"enabled": "yes"}, {"max_images": 0}, {"max_images": 11}, {"min_reviews": 1.5}, {"keep_minutes": True},
                  {"price_weight": 1.1}, {"price_weight": True}, {"skip_ads": 1}]:
        with pytest.raises(ConfigError):
            compare_settings({"compare": wrong})
    with pytest.raises(CompareRefused, match="enabled = true"):
        check_compare_allowed({"compare": {}, "llm": {"base_url": "http://127.0.0.1:1"}})


def test_default_config_is_off_and_not_a_tool():
    import tomllib
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    with open(os.path.join(root, "config", "config.toml"), "rb") as f:
        config = tomllib.load(f)
    assert config["compare"]["enabled"] is False and "compare" not in config["tools"]["enabled"]
    # 예약 · MCP · 에이전트 쪽 코드는 상품 비교를 모름 (FR-018). [bong][2026-12-25] 사람이 시작하는 쇼핑 레시피는 씀 (DA-028)
    for folder, _, names in os.walk(os.path.join(root, "packages")):
        for name in names:
            path = os.path.join(folder, name)
            if not name.endswith(".py") or "da_compare" in path or "/build/" in path:
                continue
            with open(path, encoding="utf-8") as f:
                if re.search(r"\bda_compare\b", f.read()):
                    assert path.endswith(("web/compare.py", "shop_choice.py")), path


def test_static_compare_js():
    with open(os.path.join(STATIC_DIR, "compare.js"), encoding="utf-8") as f:
        script = f.read()
    for dangerous in ["innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval(", "new Function", "DOMParser", "createContextualFragment", "localStorage"]:
        assert dangerous not in script, dangerous
    with open(os.path.join(STATIC_DIR, "index.html"), encoding="utf-8") as f:
        page = f.read()
    for name in re.findall(r'\$\("([a-z-]+)"\)', script):
        assert f'id="{name}"' in page, name
    assert re.search(r'id="compare-tab"[^>]*hidden', page)                                  # 켜져 있다고 할 때까지 숨김
