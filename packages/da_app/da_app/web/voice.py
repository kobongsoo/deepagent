#----------------------------------------------------------------------
# 말로 입력하기 (DA-010 US5) — /api/voice
# - 화면이 보낸 소리(WAV)를 받아쓰기 서버에 넘기고 글만 돌려준다. 소리도 글도 파일 · 기록에 남기지 않는다 (FR-019)
# - 받아쓰기 서버는 이 컴퓨터나 사내 주소만 됨 (FR-018). 실행 : ../UNI-INDEX/server/stt_server.py
#
# 호출 예시
# settings = voice_settings(config)                 # 꺼져 있으면 None
# text = await Voice(settings).write_down(wav)      # '연차 이월 규정 알려줘'
#----------------------------------------------------------------------
import asyncio

import httpx
from starlette.requests import ClientDisconnect, Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

from da_core import ConfigError
from da_recording.hearing import BYTES_PER_SEC, QUIET_LEVEL, measure_wav, text_of      # [bong][2027-01-01] 회의 녹음과 함께 쓰게 옮김 (DA-047)

from ..mpower_setup import is_internal_address

__all__ = ["Voice", "VoiceError", "voice_routes", "voice_settings"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
SECTION = "web.voice"
HEADER_BYTES = 4096                 # WAV 머리 몫의 여유
MIN_SEC = 0.3                       # 이보다 짧으면 잘못 누른 것으로 봄


# 화면에 보일 까닭
class VoiceError(Exception):

    def __init__(self, message:str, status:int=400):
        super().__init__(message)
        self.status = status


#----------------------------------------------------------------------
# [web.voice] 절 읽기
# -in : config = load_config 결과
# -out: settings:dict | None = url · model · language · max_sec · timeout_sec (꺼져 있으면 None, 잘못된 값이면 ConfigError)
#----------------------------------------------------------------------
def voice_settings(config:dict)->dict | None:
    section = config.get("web", {}).get("voice", {})
    is_enabled = section.get("enabled", False)
    if not isinstance(is_enabled, bool):
        raise ConfigError(f'[{SECTION}].enabled 는 true · false 여야 합니다 (지금 값: {is_enabled})')
    if not is_enabled:
        return None

    # 1) 글로 적는 값
    settings:dict = {}
    for key, default in {"url": "", "model": "", "language": "ko"}.items():
        value = section.get(key, default)
        if not isinstance(value, str) or (value == "" and key != "language"):       # language 는 비우면 알아서 알아냄
            raise ConfigError(f'설정 값 없음:[{SECTION}].{key}')
        settings[key] = value

    # 2) 수
    for key, default, low, high in [("max_sec", 120, 5, 600), ("timeout_sec", 60, 5, 600)]:
        value = section.get(key, default)
        is_good = isinstance(value, (int, float)) and not isinstance(value, bool) and low <= value <= high
        if not is_good:
            raise ConfigError(f'[{SECTION}].{key} 는 {low} ~ {high} 사이여야 합니다 (지금 값: {value})')
        settings[key] = value

    # 3) 소리는 이 컴퓨터나 사내로만
    internal_hosts = config.get("mpower", {}).get("internal_hosts", [])
    if not is_internal_address(url=settings["url"], internal_hosts=internal_hosts):
        raise ConfigError(f'[{SECTION}].url 은 이 컴퓨터나 사내 주소여야 합니다 (목소리를 회사 밖으로 보내지 않음). 사내 서버의 이름이면 [mpower].internal_hosts 에 적어 주세요')
    return settings


#----------------------------------------------------------------------
# 소리 검사 => 모양 · 길이를 보고 0.1초마다의 크기를 잼
# -in : data = WAV 파일의 바이트, max_sec = 120
# -out: (loudest:float = 가장 큰 0.1초의 크기 0 ~ 1 (평소 말소리는 0.02 이상), is_steady:bool = 내내 크기가 고른지)
#----------------------------------------------------------------------
def check_wav(data:bytes, max_sec:float)->tuple[float, bool]:
    try:
        seconds, loudest, is_steady = measure_wav(data)
    except ValueError as e:
        raise VoiceError(str(e)) from None
    if seconds < MIN_SEC:
        raise VoiceError("너무 짧습니다. 버튼을 누르고 말한 뒤 다시 눌러 주세요")
    if seconds > max_sec + 1:
        raise VoiceError(f'한 번에 {max_sec:g}초까지 말할 수 있습니다', status=413)
    return loudest, is_steady


class Voice:

    # -option : transport = 시험용 가짜 서버 (httpx.MockTransport)
    def __init__(self, settings:dict, transport=None):
        self.settings = settings
        self.transport = transport
        self.max_bytes = int((settings["max_sec"] + 1) * BYTES_PER_SEC) + HEADER_BYTES

    # 소리 → 글 (말이 없으면 VoiceError)
    async def write_down(self, data:bytes)->str:
        level, is_steady = await asyncio.to_thread(check_wav, data=data, max_sec=self.settings["max_sec"])
        if level < QUIET_LEVEL:
            raise VoiceError("소리가 들리지 않습니다. 마이크가 맞게 골라졌는지 봐 주세요", status=422)
        fields = {"model": self.settings["model"], "language": self.settings["language"], "response_format": "verbose_json"}
        try:
            # trust_env=False => 회사 프록시 설정이 있어도 소리가 그쪽으로 가지 않게
            async with httpx.AsyncClient(timeout=self.settings["timeout_sec"], trust_env=False, transport=self.transport) as client:
                response = await client.post(self.settings["url"], data=fields, files={"file": ("voice.wav", data, "audio/wav")})
        except httpx.TimeoutException:
            raise VoiceError("받아쓰기가 너무 오래 걸려 그만두었습니다. 짧게 나눠 말해 주세요", status=504) from None
        except httpx.HTTPError:
            raise VoiceError("받아쓰기 서버가 꺼져 있습니다. 서버를 켠 뒤 다시 눌러 주세요", status=503) from None
        if response.status_code != 200:
            raise VoiceError(f'받아쓰기 서버가 글로 바꾸지 못했습니다 (응답 {response.status_code})', status=502)
        try:
            answer = response.json()
        except ValueError:
            answer = None
        if not isinstance(answer, dict):
            raise VoiceError("받아쓰기 서버의 답을 읽을 수 없습니다", status=502)
        text = text_of(answer, is_steady=is_steady)
        if text == "":
            raise VoiceError("말소리를 알아듣지 못했습니다. 다시 말해 주세요", status=422)
        return text


#----------------------------------------------------------------------
# 길 목록
# -in : desk = Voice | None (꺼져 있으면 None => 화면은 버튼을 숨김)
#----------------------------------------------------------------------
def voice_routes(desk:Voice | None)->list[Route]:

    async def state(request:Request):
        if desk is None:
            return JSONResponse({"enabled": False})
        return JSONResponse({"enabled": True, "max_sec": desk.settings["max_sec"]})

    # 본문 = WAV 그대로. 상한을 넘으면 다 받지 않고 끊음
    async def write_down(request:Request):
        data = bytearray()
        try:
            async for chunk in request.stream():
                data += chunk
                if len(data) > desk.max_bytes:
                    raise VoiceError(f'한 번에 {desk.settings["max_sec"]:g}초까지 말할 수 있습니다', status=413)
            text = await desk.write_down(bytes(data))
        except ClientDisconnect:
            return Response(status_code=499)
        except VoiceError as e:
            return JSONResponse({"error": str(e)}, status_code=e.status)
        return JSONResponse({"text": text})

    routes = [Route("/api/voice", state, methods=["GET"])]
    if desk is not None:
        routes.append(Route("/api/voice", write_down, methods=["POST"]))
    return routes
