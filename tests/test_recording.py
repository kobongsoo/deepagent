#----------------------------------------------------------------------
# 회의 녹음 붙이기 (DA-047 US1) — 설정 · 자르기 · 받아쓰기 · 지우기 · 웹 길
# - 자르는 프로그램은 가짜 파이썬 파일로, 받아쓰기 서버는 httpx.MockTransport 로
#----------------------------------------------------------------------
import asyncio
import io
import os
import sys
import tempfile
import time
import wave

import httpx
import pytest
from langchain_core.messages import AIMessage

from da_agent import make_attachment
from da_app.recording_setup import NoteDesk, missing_program, recording_settings
from da_app.web import Attachments, Recordings, build_web_app
from da_app.web.recordings import sweep_old_folders
from da_core import ConfigError, FileText
from da_recording import RECORDING_EXTENSIONS, TEMP_PREFIX, Line, Listener, NoteMaker, Transcript
from da_recording.hearing import measure_wav
from fakes import call
from test_recording_notes import Reader, row
from test_web import collect, setup      # noqa: F401  (setup 은 시험 도구)
from test_web_voice import HEADERS, sound

# 가짜 처리기 : 파일 안의 글을 보고 결과를 정함. 'pieces=3' = 2초 조각 3개
WORKER = '''
import argparse, json, os, sys, time, wave, math, struct
parser = argparse.ArgumentParser()
for name in ["--input", "--out-dir", "--ffmpeg"]: parser.add_argument(name)
args = parser.parse_args()
text = open(args.input).read()
values = dict(part.split("=") for part in text.split())
if "sleep" in values: time.sleep(float(values["sleep"]))
if "broken" in values:
    json.dump({"error": "열 수 없음 /비밀/경로"}, open(os.path.join(args.out_dir, "result.json"), "w")); sys.exit()
pieces = []
for number in range(int(values["pieces"])):
    with wave.open(os.path.join(args.out_dir, f"a{number}.wav"), "wb") as f:
        f.setnchannels(1); f.setsampwidth(2); f.setframerate(16000)
        loud = 0.0001 if "quiet" in values else 0.3
        f.writeframes(b"".join(struct.pack("<h", int((loud if index % 16000 < 8000 else 0) * 32767 * math.sin(index / 8))) for index in range(32000)))
    pieces.append({"file": f"a{number}.wav", "start_ms": number * 28000})
minutes = float(values.get("minutes", 2))
json.dump({"kind": values.get("kind", "audio"), "duration_ms": int(minutes * 60000), "audio": pieces, "warnings": []}, open(os.path.join(args.out_dir, "result.json"), "w"))
'''


@pytest.fixture
def desk_of(tmp_path, monkeypatch):
    temp_dir = tmp_path / "temp"
    temp_dir.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(temp_dir))             # 남은 파일을 셀 수 있게
    (tmp_path / "worker.py").write_text(WORKER, encoding="utf-8")

    def make(server):
        settings = recording_settings(config(worker_python=sys.executable, worker=str(tmp_path / "worker.py"), ffmpeg=sys.executable, max_min=10))
        attachments = Attachments(config={}, parser=Parser())
        return Recordings(settings=settings, attachments=attachments, listener=Listener(settings, transport=httpx.MockTransport(server), retry_wait_sec=0))
    make.left = lambda: [name for _, _, names in os.walk(temp_dir) for name in names]
    return make


class Parser:
    async def read_text(self, path, timeout_sec, max_ocr_pages):
        with open(path, encoding="utf-8") as f:
            return FileText(text=f.read())


def config(**changes)->dict:
    return {"web": {"recording": {"enabled": True, "worker_python": "/py", "worker": "/w.py", "ffmpeg": "/ff", "url": "http://127.0.0.1:8092/v1/audio/transcriptions", "model": "whisper", **changes}}}


# 조각마다 두 문장
def hears(request):
    return httpx.Response(200, json={"text": "백업 장비를 바꿉니다 네", "segments": [{"start": 0.5, "text": " 백업 장비를 바꿉니다", "avg_logprob": -0.2}, {"start": 1.5, "text": "네", "avg_logprob": -1.4}]})


async def chunks(text:str):
    yield text.encode()


async def finish(desk, text:str, name:str="회의.m4a"):
    row = await desk.receive(chunks=chunks(text), name=name, size_hint=0)
    await asyncio.gather(desk.jobs[row["key"]].task, return_exceptions=True)
    return row["key"], desk.state(row["key"])


def test_settings():
    assert recording_settings({}) is None and recording_settings(config(enabled=False, url="https://example.com")) is None
    settings = recording_settings(config())
    assert (settings["max_min"], settings["max_mb"], settings["language"], settings["part_chars"]) == (180, 500, "ko", 6000)
    for wrong in [{"enabled": "yes"}, {"url": ""}, {"max_min": 0}, {"max_mb": True}, {"url": "https://api.example.com/v1/audio"}]:
        with pytest.raises(ConfigError):
            recording_settings(config(**wrong))
    assert "ffmpeg" in missing_program(settings)


# [bong][2027-01-02] 기본으로 켜져 있으므로 ffmpeg 를 적지 않아도 멈추지 않음 : 깔린 것을 쓰고, 없으면 까닭만 알림
def test_empty_ffmpeg_is_found_or_reported(monkeypatch):
    monkeypatch.setattr("da_app.recording_setup.find_ffmpeg", lambda: "/찾은/ffmpeg")
    assert recording_settings(config(ffmpeg=""))["ffmpeg"] == "/찾은/ffmpeg"
    monkeypatch.setattr("da_app.recording_setup.find_ffmpeg", lambda: "")
    assert missing_program(recording_settings(config(ffmpeg=""))) == "ffmpeg 가 깔려 있지 않음"


async def test_recording_becomes_text(desk_of):
    desk = desk_of(hears)
    key, state = await finish(desk, "pieces=3")
    assert (state["state"], state["done_sec"], state["total_sec"]) == ("ready", 120, 120)
    attachment = desk.attachments.get(key)
    assert attachment.pieces[0].startswith("[00:00] 백업 장비를 바꿉니다\n[00:01] 네\n[00:28] 백업") and attachment.name == "회의.m4a"
    assert [line.is_unsure for line in attachment.recording.lines[:2]] == [False, True]
    assert state["warnings"] == ["00:57 ~ 02:00 에는 알아들은 말이 없습니다"]
    assert desk_of.left() == []


@pytest.mark.parametrize("text, server, reason", [
    ("broken=1", hears, "열 수 없습니다"), ("pieces=2 minutes=30", hears, "너무 깁니다"), ("pieces=2 kind=video", hears, "동영상"),
    ("pieces=2 quiet=1", hears, "말소리를 알아듣지 못했습니다"),
    ("pieces=2", lambda request: httpx.Response(200, json={"text": "시청해주셔서 감사합니다."}), "말소리를 알아듣지 못했습니다"),
    ("pieces=2", lambda request: httpx.Response(500), "응답 500")])
async def test_bad_recordings(desk_of, text, server, reason):
    desk = desk_of(server)
    key, state = await finish(desk, text)
    assert state["state"] == "failed" and reason in state["reason"] and "/비밀" not in state["reason"]
    assert desk_of.left() == [] and key not in desk.attachments.kept


# 도중에 서버가 꺼지면 앞부분만 온전한 것처럼 쓰지 않음. 한 번 삐끗한 것은 다시 물음
async def test_server_dies_midway(desk_of):
    count = 0

    def dies(request):
        nonlocal count
        count += 1
        if count >= 3:
            raise httpx.ConnectError("꺼짐")
        return hears(request)
    desk = desk_of(dies)
    key, state = await finish(desk, "pieces=5")
    assert state["state"] == "failed" and "꺼져 있습니다" in state["reason"] and count == 4 and desk.attachments.kept == {}

    def blinks(request):
        nonlocal count
        count += 1
        return httpx.Response(500) if count % 2 == 1 else hears(request)
    count = 0
    assert (await finish(desk_of(blinks), "pieces=2"))[1]["state"] == "ready"


# [bong][2027-01-02] 같은 녹음을 또 붙이면 받아쓰기 서버를 다시 부르지 않음. × 로 뺐으면 글도 지웠으므로 다시 받아씀 (DA-047 FR-019)
async def test_same_recording_is_heard_once(desk_of):
    asked:list = []

    def server(request):
        asked.append(1)
        return hears(request)
    desk = desk_of(server)
    first, _ = await finish(desk, "pieces=3")
    heard_count = len(asked)
    second, state = await finish(desk, "pieces=3", name="사본.m4a")
    assert len(asked) == heard_count and (state["state"], state["warnings"]) == ("ready", ["00:57 ~ 02:00 에는 알아들은 말이 없습니다"])
    kept = [desk.attachments.get(key) for key in [first, second]]
    assert kept[0].recording is kept[1].recording and [one.name for one in kept] == ["회의.m4a", "사본.m4a"]
    for key in [first, second]:
        await desk.drop(key)
        desk.attachments.drop(key)
    await finish(desk, "pieces=3")
    assert len(asked) == heard_count * 2


async def test_drop_stops_and_cleans(desk_of):
    desk = desk_of(hears)
    first = await desk.receive(chunks=chunks("pieces=1 sleep=30"), name="가.mp3", size_hint=0)
    second = await desk.receive(chunks=chunks("pieces=1"), name="나.mp3", size_hint=0)
    await asyncio.sleep(0.3)
    assert [desk.state(row["key"])["state"] for row in [first, second]] == ["listening", "waiting"]        # 차례로
    started = time.monotonic()
    await desk.drop(first["key"])
    assert time.monotonic() - started < 3
    await desk.jobs[second["key"]].task
    assert desk.state(second["key"])["state"] == "ready" and desk_of.left() == []
    third = await desk.receive(chunks=chunks("pieces=1 sleep=30"), name="다.mp3", size_hint=0)
    await asyncio.sleep(0.2)
    await desk.aclose()                                                 # 서버를 끔
    assert third["key"] not in desk.jobs and desk_of.left() == []


def test_sweep_only_old_own_folders(desk_of):
    root = tempfile.gettempdir()
    for name in [TEMP_PREFIX + "old", TEMP_PREFIX + "new", "other"]:
        os.mkdir(os.path.join(root, name))
        if "new" not in name:
            os.utime(os.path.join(root, name), (1, 1))
    sweep_old_folders()
    assert sorted(os.listdir(root)) == [TEMP_PREFIX + "new", "other"]


async def test_web_routes(desk_of):
    desk = desk_of(hears)
    app = build_web_app(hub=None, token="token", read_evidence=None, attachments=desk.attachments)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1", headers=HEADERS) as client:
        about = (await client.get("/api/recordings")).json()
        assert about["enabled"] and about["extensions"] == RECORDING_EXTENSIONS and about["max_mb"] == 500
        sent = await client.post("/api/recordings", content=b"pieces=1 sleep=0.5", headers={"x-file-name": "a.m4a"})
        key = sent.json()["key"]
        with pytest.raises(Exception, match="글로 바꾸는 중"):
            desk.attachments.get(key)
        await desk.jobs[key].task
        assert (await client.get(f'/api/recordings/{key}')).json()["state"] == "ready" and desk.attachments.get(key) is not None
        assert (await client.delete(f'/api/attachments/{key}')).status_code == 204
        assert (await client.get(f'/api/recordings/{key}')).status_code == 404 and key not in desk.attachments.kept
        assert (await client.post("/api/recordings", content=b"x", headers={"x-file-name": "a.pdf"})).status_code == 415
        # 시각이 붙은 녹취록은 글 파일이어도 녹음으로 봄
        text = "\n".join(f'[00:{second:02d}] 말 {second}' for second in range(10))
        row = (await client.post("/api/attachments", content=text.encode(), headers={"x-file-name": "b.txt"})).json()
        assert row["is_recording"] and len(desk.attachments.get(row["key"]).recording.lines) == 10


async def test_turned_off():
    attachments = Attachments(config={}, parser=Parser())
    app = build_web_app(hub=None, token="token", read_evidence=None, attachments=attachments)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1", headers=HEADERS) as client:
        assert (await client.get("/api/recordings")).json()["enabled"] is False
        assert (await client.post("/api/recordings", content=b"x")).status_code == 405
        refused = await client.post("/api/attachments", content=b"x", headers={"x-file-name": "a.m4a"})
        assert refused.status_code == 415 and "web.recording" in refused.json()["error"]
        text = "\n".join(f'[00:{second:02d}] 말' for second in range(10))
        assert not (await client.post("/api/attachments", content=text.encode(), headers={"x-file-name": "b.txt"})).json()["is_recording"]
    attachments.aclose()


def test_measure_wav():
    seconds, loudest, is_steady = measure_wav(sound(1.0))
    assert seconds == 1.0 and loudest > 0.1 and is_steady
    with pytest.raises(ValueError):
        measure_wav(sound(1.0, rate=8000))


#----------------------------------------------------------------------
# 웹 대화 : 긴 녹음은 묻기 전에 끝까지 읽고, 못 읽은 시간대는 승인 카드와 답에 (FR-013)
#----------------------------------------------------------------------
def long_recording():
    lines = [Line(start_ms=number * 10_000, text=f'{number}번 안건은 하기로 했습니다') for number in range(400)]
    attachment = make_attachment(name="회의.m4a", text=Transcript(lines=lines).to_text())
    attachment.recording = Transcript(lines=lines, duration_ms=4_000_000)
    return attachment


async def test_web_reads_first_and_tells_gap(setup):
    hub = setup.hub(call("save_note", text="회의록"), AIMessage(content="만들었습니다"))
    hub.note_desk = NoteDesk(maker=NoteMaker(reader=Reader(fails=["399번"], make=lambda text: [row(line) for line in text.split("\n")[3:5]]), part_chars=2000))
    tab = hub.new_tab()
    hub.start_ask(tab=tab, question="회의록 만들어줘", files=[long_recording()])
    events = await collect(tab, until="approval")
    notices = [event["data"]["text"] for event in events if event["kind"] == "progress"]
    assert any("끝까지 읽는 중… (" in text for text in notices) and not any("가까운 부분만" in text for text in notices)
    card = events[-1]["data"]
    assert "읽지 못해" in card["provenance"]["lines"][-1] and "회의.m4a" in card["provenance"]["lines"][-1]
    hub.decide(approval_id=card["id"], decision="approve")
    answer = (await collect(tab, until="answer"))[-1]["data"]["answer"]
    assert "읽지 못해" in answer


async def test_web_gives_up_when_mostly_unread(setup):
    hub = setup.hub(AIMessage(content="쓰이지 않음"))
    hub.note_desk = NoteDesk(maker=NoteMaker(reader=Reader(fails=["안건"]), part_chars=2000))
    tab = hub.new_tab()
    hub.start_ask(tab=tab, question="회의록 만들어줘", files=[long_recording()])
    failed = (await collect(tab, until="failed"))[-1]["data"]
    assert "절반 넘게" in failed["error"] and setup.model.seen == []


async def test_web_stop_while_reading(setup):
    class Slow:
        async def read(self, text, timeout_sec):
            await asyncio.sleep(60)
    hub = setup.hub(AIMessage(content="쓰이지 않음"))
    hub.note_desk = NoteDesk(maker=NoteMaker(reader=Slow(), part_chars=2000))
    tab = hub.new_tab()
    hub.start_ask(tab=tab, question="회의록 만들어줘", files=[long_recording()])
    await collect(tab, until="progress")
    assert hub.stop(tab)
    await collect(tab, until="stopped")


# 앞이 조용한 조각을 모델이 통째로 지어내면 나눠서 다시 들음 (실제 회의 녹음에서 진짜 말 13초가 버려졌던 일)
async def test_lost_speech_is_heard_again(tmp_path):
    with wave.open(io.BytesIO(sound(12.0, loud=0.3))) as loud:
        spoken = loud.readframes(loud.getnframes())
    gaps = b"".join(spoken[start:start + 16000] + b"\0" * 16000 for start in range(0, len(spoken), 32000))       # 말처럼 사이가 빔
    path = tmp_path / "piece.wav"
    with wave.open(str(path), "wb") as f:
        f.setnchannels(1)
        f.setsampwidth(2)
        f.setframerate(16000)
        f.writeframes(b"\0" * 32000 * 12 + gaps)
    asked:list = []

    def server(request):
        seconds = len(request.content) / 32000
        asked.append(round(seconds))
        text = "다음 영상에서 만나요." if len(asked) == 1 else "현황 진단을 이번 주까지 합니다"
        return httpx.Response(200, json={"text": text, "segments": [{"start": 1.0, "text": text, "avg_logprob": -0.5}]})
    listener = Listener(settings={"url": "http://127.0.0.1:1/v1", "model": "m", "language": "ko"}, transport=httpx.MockTransport(server))
    async with httpx.AsyncClient(transport=listener.transport) as client:
        lines = await listener._hear_piece(client=client, path=str(path), start_ms=60_000)
    assert [line.text for line in lines] == ["현황 진단을 이번 주까지 합니다"] and 68_000 <= lines[0].start_ms <= 77_000
    assert len(asked) == 2 and asked[0] == 24                   # 조용한 앞 반쪽은 서버에 보내지도 않음
