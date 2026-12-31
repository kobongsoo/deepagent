#----------------------------------------------------------------------
# 말로 입력하기 (DA-010 US5) — 설정 · 소리 검사 · 받아쓰기 서버와 주고받기
#----------------------------------------------------------------------
import io
import math
import struct
import wave

import httpx
import pytest

from da_app.web import Voice, build_web_app, voice_settings
from da_app.web.voice import check_wav, text_of
from da_core import ConfigError

URL = "http://127.0.0.1:8092/v1/audio/transcriptions"
HEADERS = {"x-da-token": "token"}


def config(**changes)->dict:
    return {"web": {"voice": {"enabled": True, "url": URL, "model": "whisper", "max_sec": 5, **changes}}}


# 소리 만들기 (loud = 0 ~ 1)
def sound(seconds:float=1.0, loud:float=0.2, rate:int=16000)->bytes:
    out = io.BytesIO()
    with wave.open(out, "wb") as f:
        f.setnchannels(1)
        f.setsampwidth(2)
        f.setframerate(rate)
        f.writeframes(b"".join(struct.pack("<h", int(loud * 32767 * math.sin(index / 8))) for index in range(int(seconds * rate))))
    return out.getvalue()


class Server:

    def __init__(self, answer=None, status:int=200, error=None):
        self.answer = {"text": " 연차 이월 규정 알려줘"} if answer is None else answer
        self.status = status
        self.error = error
        self.bodies:list = []

    def __call__(self, request):
        self.bodies.append(request.content)
        if self.error is not None:
            raise self.error
        return httpx.Response(self.status, json=self.answer)


def client(server=None, **changes):
    voice = None if server is None else Voice(voice_settings(config(**changes)), transport=httpx.MockTransport(server))
    app = build_web_app(hub=None, token="token", read_evidence=None, voice=voice)
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1", headers=HEADERS)


def test_settings():
    assert voice_settings({}) is None and voice_settings(config(enabled=False, url="https://example.com")) is None
    settings = voice_settings(config())
    assert (settings["url"], settings["language"], settings["max_sec"], settings["timeout_sec"]) == (URL, "ko", 5, 60)
    for wrong in [{"enabled": "yes"}, {"url": ""}, {"model": ""}, {"max_sec": 0}, {"max_sec": True}, {"timeout_sec": "길게"}, {"language": 1}]:
        with pytest.raises(ConfigError):
            voice_settings(config(**wrong))


# 목소리는 이 컴퓨터나 사내로만
def test_outside_address_is_refused():
    for url in ["https://api.example.com/v1/audio/transcriptions", "http://8.8.8.8/v1", "http://stt.company.local/v1"]:
        with pytest.raises(ConfigError, match="회사 밖"):
            voice_settings(config(url=url))
    known = config(url="http://stt.company.local/v1")
    known["mpower"] = {"internal_hosts": ["stt.company.local"]}
    assert voice_settings(known) is not None


async def test_off_hides_button():
    async with client() as web:
        assert (await web.get("/api/voice")).json() == {"enabled": False}
        assert (await web.post("/api/voice", content=sound())).status_code == 405


async def test_voice_becomes_text():
    server = Server()
    async with client(server) as web:
        assert (await web.get("/api/voice")).json() == {"enabled": True, "max_sec": 5}
        answer = await web.post("/api/voice", content=sound())
        assert (answer.status_code, answer.json()) == (200, {"text": "연차 이월 규정 알려줘"})
        assert sound() in server.bodies[0] and b'name="model"\r\n\r\nwhisper' in server.bodies[0] and b'name="language"\r\n\r\nko' in server.bodies[0]
        # 토큰이 없으면 막힘
        assert (await web.post("/api/voice", content=sound(), headers={"x-da-token": "no"})).status_code == 403


# 받아쓰기 서버를 부르지 않고 거절
@pytest.mark.parametrize("data, status, word", [
    (b"", 400, "읽을 수 없습니다"), (b"RIFF1234WAVE", 400, "읽을 수 없습니다"), (sound(rate=8000), 400, "모양"),
    (sound(seconds=0.1), 400, "짧습니다"), (sound(loud=0.0), 422, "들리지 않습니다"), (sound(loud=0.002), 422, "들리지 않습니다"), (sound(seconds=7), 413, "5초까지")])
async def test_bad_sound_is_refused(data, status, word):
    server = Server()
    async with client(server) as web:
        answer = await web.post("/api/voice", content=data)
    assert answer.status_code == status and word in answer.json()["error"] and server.bodies == []


# 짧은 말 한마디가 긴 침묵에 묻히지 않음 (평균이 아니라 가장 큰 0.1초로 봄)
async def test_short_word_in_long_silence():
    quiet = sound(seconds=4, loud=0.0)
    word = sound(seconds=0.3, loud=0.03)
    mixed = bytearray(quiet)
    mixed[44 + 32000:44 + 32000 + len(word) - 44] = word[44:]
    async with client(Server()) as web:
        assert (await web.post("/api/voice", content=bytes(mixed))).status_code == 200


@pytest.mark.parametrize("server, status, word", [
    (Server(error=httpx.ConnectError("no")), 503, "꺼져 있습니다"), (Server(error=httpx.ReadTimeout("slow")), 504, "오래 걸려"),
    (Server(status=500), 502, "응답 500"), (Server(answer=["이상함"]), 502, "읽을 수 없습니다"), (Server(answer={"text": " ", "segments": []}), 422, "알아듣지 못했습니다")])
async def test_server_trouble(server, status, word):
    async with client(server) as web:
        answer = await web.post("/api/voice", content=sound())
    assert answer.status_code == status and word in answer.json()["error"]


# 말이 없을 때 지어내는 글만 버림
def test_made_up_text_is_dropped():
    for phrase in [" 다음 영상에서 만나요.", "시청해 주셔서 감사합니다", "구독과 좋아요 부탁드립니다!"]:
        assert text_of({"text": phrase}, is_steady=False) == ""
    assert text_of({"text": "감사합니다."}, is_steady=True) == "" and text_of({"text": "감사합니다."}, is_steady=False) == "감사합니다."
    for said in ["다음 영상에서 만나요 라는 문서 찾아줘", "감사합니다 인사말 써 줘"]:
        assert text_of({"text": said}, is_steady=True) == said


# 확신이 모두 낮으면 버리고, 일부만 낮으면 빠뜨리지 않음
def test_unsure_text():
    sure, unsure = {"avg_logprob": -0.2}, {"avg_logprob": -1.4}
    assert text_of({"text": "기상시장 속도", "segments": [unsure]}, is_steady=False) == ""
    assert text_of({"text": "연차 규정 알려줘", "segments": [sure, unsure]}, is_steady=False) == "연차 규정 알려줘"


def test_steady_sound():
    word = sound(seconds=1, loud=0.3)
    speech = sound(seconds=2, loud=0.01)
    assert check_wav(data=sound(), max_sec=5)[1] is True
    assert check_wav(data=speech[:44 + 32000] + word[44:], max_sec=5)[1] is False
