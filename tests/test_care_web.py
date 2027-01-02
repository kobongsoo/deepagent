#----------------------------------------------------------------------
# 웹 화면 [챙김] 탭 시험 (DA-050 T034 · T035 · T037) — 실제 uvicorn 서버 · 연습 메일함 · 가짜 모델
#----------------------------------------------------------------------
import asyncio
import json
import os
from types import SimpleNamespace

import httpx
import pytest
import uvicorn

from da_app.care_tick import run_tick
from da_app.web import CareDesk, build_web_app
from da_core import ConfigError
from da_mail import PRACTICE_MARK, ImapLogin, Vault, Verdict
from fake_gmail import MemoryKeyring
from fake_imap import PASSWORD, USER, FakeImap

TOKEN = "시험토큰".encode().hex()


def care_config(tmp_path, source:str="practice", care:dict | None=None)->dict:
    folder = tmp_path / "연습"
    folder.mkdir(exist_ok=True)
    (folder / PRACTICE_MARK).write_text("")
    return {"llm": {"base_url": "http://127.0.0.1:8085/v1", "model": "m"}, "mpower": {"internal_hosts": []}, "trace": {"dir": str(tmp_path / "logs")},
            "care": {"enabled": True, "file": str(folder / "care.sqlite"), "quiet": "", **(care or {})},
            "mail": {"enabled": True, "source": source, "practice_dir": str(folder / "메일함"), "company_addresses": ["me@hanbit.example"]}}


class FakeJudge:
    def __init__(self):
        self.calls = 0

    def ask(self, mail):
        self.calls += 1
        is_reply = "요청" in mail.title or "긴급" in mail.title
        return Verdict(kind="답필요" if is_reply else "참고", summary="요약한 말", reason="까닭", due="")


class Notes:
    def __init__(self):
        self.rows:list = []

    def write_care(self, **values):
        self.rows.append(values)


class Site:
    def __init__(self, config, **values):
        self.config, self.alerts, self.notes = config, [], Notes()
        def tick(config, alert, recorder):
            return run_tick(config=config, alert=alert, judge=FakeJudge())
        self.desk = CareDesk(config=config, recorder=self.notes, alert=lambda title, text: self.alerts.append(title) or True, tick=tick, **values)
        web_app = build_web_app(hub=SimpleNamespace(tabs={}), token=TOKEN, read_evidence=None, care_desk=self.desk)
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
        await self.desk.aclose()
        self.server.should_exit = True
        await self.task

    async def state(self)->dict:
        return (await self.client.get("/api/care")).json()

    async def post(self, path, body=None):
        return await self.client.post("/api/care" + path, json=body or {})

    async def look(self)->dict:
        assert (await self.post("/tick")).status_code == 202
        while True:
            state = await self.state()
            if not state["is_ticking"]:
                return state
            await asyncio.sleep(0.01)

    async def mail(self, name)->dict:
        assert (await self.post("/practice/mail", {"name": name})).status_code == 200
        return await self.look()


def card_named(state, title)->dict:
    return next(card for card in state["cards"] if card["title"] == title)


async def test_off_hides_everything(tmp_path):
    config = care_config(tmp_path, care={"enabled": False})
    async with Site(config) as site:
        assert await site.state() == {"enabled": False}
        for path in ["/tick", "/power", "/cards/1/done", "/practice/mail"]:
            assert (await site.post(path, {"on": True})).status_code == 404, path
        assert (await site.client.put("/api/care/settings", json={"care.every_min": 30})).status_code == 404
        assert (await site.client.post("/api/mail/connect")).status_code == 404
    assert not os.path.exists(config["care"]["file"])                                   # 파일도 만들지 않음


async def test_needs_token(tmp_path):
    async with Site(care_config(tmp_path)) as site:
        assert (await site.client.get("/api/care", headers={"X-DA-Token": "0"})).status_code == 403


async def test_practice_from_mail_to_card(tmp_path):
    async with Site(care_config(tmp_path)) as site:
        assert (await site.post("/practice/mail", {"name": "회의 변경 요청"})).json()["cards"] == []
        state = await site.look()
        card = card_named(state, "회의 시간 변경 요청")
        assert state["new_count"] == 1 and card["level"] == "reply" and "회사 메일" in card["tags"] and card["can_mute"] and card["can_always"]
        assert site.alerts == ["[연습] 회의 시간 변경 요청"]
        text = json.dumps(state, ensure_ascii=False)
        assert "4시로 옮길" not in text and "lee@gaon.example" not in text and "sender_key" not in text      # 본문 · 주소는 화면으로도 주지 않음
        assert (await site.mail("특가 광고"))["new_count"] == 1                          # 거른 것은 카드가 아님


async def test_card_buttons(tmp_path):
    async with Site(care_config(tmp_path)) as site:
        card_id = (await site.mail("회의 변경 요청"))["cards"][0]["id"]
        for body in [{}, {"until": "내년"}]:
            assert (await site.post(f'/cards/{card_id}/later', body)).status_code == 400
        later = (await site.post(f'/cards/{card_id}/later', {"until": "hour"})).json()["cards"][0]
        assert later["state"] == "later" and later["until_text"] != ""
        assert (await site.post(f'/cards/{card_id}/back')).json()["cards"][0]["state"] == "seen"
        assert (await site.post(f'/cards/{card_id}/done')).json()["cards"] == []
        assert (await site.post(f'/cards/{card_id}/send')).status_code == 404            # 보내기 길은 없음
        assert (await site.post("/cards/999/done")).status_code == 404
        assert {row["button"] for row in site.notes.rows} == {"later", "back", "done"}
        assert "회의" not in json.dumps(site.notes.rows, ensure_ascii=False)


async def test_mute_then_always(tmp_path):
    async with Site(care_config(tmp_path)) as site:
        card_id = (await site.mail("회의 변경 요청"))["cards"][0]["id"]
        state = (await site.post(f'/cards/{card_id}/mute', {"kind": "person"})).json()
        assert state["cards"] == [] and [mute["is_always"] for mute in state["mutes"]] == [False]
        assert (await site.mail("그림만 있는 메일"))["cards"] == []                       # 같은 사람
        assert (await site.client.delete(f'/api/care/mutes/{state["mutes"][0]["id"]}')).json()["mutes"] == []
        assert (await site.client.delete("/api/care/mutes/99")).status_code == 404
        card = card_named(await site.mail("회의 변경 요청"), "회의 시간 변경 요청")
        state = (await site.post(f'/cards/{card["id"]}/always')).json()
        assert [mute["is_always"] for mute in state["mutes"]] == [True] and not card_named(state, card["title"])["can_always"]
        site.alerts.clear()
        await site.mail("그림만 있는 메일")
        assert site.alerts == ["[연습] 약도입니다"]                                        # 참고 소식이어도 바로


async def test_settings_range_and_lock(tmp_path):
    async with Site(care_config(tmp_path)) as site:
        put = lambda values: site.client.put("/api/care/settings", json=values)
        assert (await put({"care.every_min": 30, "care.quiet": "21:00-07:00"})).json()["settings"]["care.every_min"] == 30
        for bad in [{"care.every_min": 7}, {"care.daily_alerts": 999}, {"care.quiet": "밤"}, {"care.digest_at": "25:00"}, {"care.file": "/tmp/x"}, {"mail.company_addresses": ["주소아님"]},
                    {"care.every_min": 15, "care.daily_alerts": -1}]:
            assert (await put(bad)).status_code == 400, bad
        assert (await site.state())["settings"]["care.every_min"] == 30                  # 하나라도 틀리면 아무것도 안 바뀜


async def test_practice_never_connects(tmp_path):
    async with Site(care_config(tmp_path)) as site:
        for path in ["connect", "disconnect"]:
            assert (await site.client.post("/api/mail/" + path)).status_code == 403


async def test_practice_routes_only_in_practice(tmp_path):
    async with Site(care_config(tmp_path, source="gmail")) as site:
        assert (await site.state())["practice"] is None
        for path in ["mail", "clock", "reset"]:
            assert (await site.post("/practice/" + path, {"name": "모두", "to": "evening"})).status_code == 404


async def test_practice_clock_and_reset(tmp_path):
    async with Site(care_config(tmp_path, care={"quiet": "20:00-08:00"})) as site:
        assert (await site.post("/practice/clock", {"to": "evening"})).json()["practice"]["now"].endswith("21:00")
        state = await site.mail("회의 변경 요청")
        assert site.alerts == [] and state["cards"][0]["place"] == "digest"              # 밤이라 아침 모음으로
        assert (await site.post("/practice/clock", {"to": "morning"})).json()["practice"]["now"].endswith("08:35")
        await site.look()
        assert len(site.alerts) == 1 and "모음" in site.alerts[0]
        state = (await site.post("/practice/reset")).json()
        assert state["cards"] == [] and not state["practice"]["is_moved"]
        assert (await site.post("/practice/clock", {"to": "내일"})).status_code == 400


async def test_two_looks_at_once(tmp_path):
    async with Site(care_config(tmp_path)) as site:
        gate = asyncio.Event()
        async def slow():
            await gate.wait()
        site.desk.tick_task = asyncio.create_task(slow())
        assert (await site.post("/tick")).status_code == 409
        gate.set()


# 연습 폴더 표시가 없으면 가짜 메일함을 쓰는 설정으로는 아예 띄우지 못함
def test_practice_needs_mark(tmp_path):
    config = care_config(tmp_path)
    os.remove(tmp_path / "연습" / PRACTICE_MARK)
    with pytest.raises(ConfigError):
        Site(config)


# 회사 메일 연결 (US4) => 비밀번호는 보관함에만. 상태 · 기록 · 챙김 파일에 없음
async def test_company_mail(tmp_path):
    with FakeImap() as server:
        keyring = MemoryKeyring()
        config = care_config(tmp_path, source="gmail")
        config["mail"].update(imap_enabled=True, imap_host="127.0.0.1", imap_port=server.port)
        login = ImapLogin(vault=Vault(backend=keyring), context=server.context)
        async with Site(config, company_login=login) as site:
            connect = lambda **body: site.client.post("/api/mail/company/connect", json=body)
            assert (await site.state())["company"] == {"state": "none", "host": "127.0.0.1", "port": server.port, "is_locked": False}
            for bad in [{}, {"user": USER, "password": "wrong"}, {"user": USER, "password": 5}, {"user": USER, "password": PASSWORD, "port": 99999}]:
                response = await connect(**bad)
                assert response.status_code == 400 and "wrong" not in response.text
            assert keyring.values == {} and (await site.state())["company"]["state"] == "none"
            response = await connect(user=USER, password=PASSWORD)
            assert response.json()["company"]["state"] == "connected" and "IMAP-SECRET" not in response.text
            assert len(keyring.values) == 1 and b"IMAP-SECRET" not in (tmp_path / "연습" / "care.sqlite").read_bytes()
            assert (await site.client.post("/api/mail/company/disconnect")).json()["company"]["state"] == "none" and keyring.values == {}


async def test_company_mail_is_off_by_default(tmp_path):
    async with Site(care_config(tmp_path, source="gmail")) as site:
        assert (await site.state())["company"] == {"state": "off"}
        assert (await site.client.post("/api/mail/company/connect", json={"user": "a@b.example", "password": "x"})).status_code == 400
    async with Site(care_config(tmp_path)) as site:
        assert (await site.client.post("/api/mail/company/connect", json={"user": "a@b.example", "password": "x"})).status_code == 403
