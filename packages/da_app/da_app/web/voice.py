#----------------------------------------------------------------------
# 말로 입력하기 (DA-010 US5) — /api/voice
# - 화면이 보낸 소리(WAV)를 받아쓰기 서버에 넘기고 글만 돌려준다. 소리도 글도 파일 · 기록에 남기지 않는다 (FR-019)
# - 받아쓰기 서버는 이 컴퓨터나 사내 주소만 됨 (FR-018). 실행 : ../UNI-INDEX/server/stt_server.py
#
# 호출 예시
# settings = voice_settings(config)                 # 꺼져 있으면 None
# text = await Voice(settings).write_down(wav)      # '연차 이월 규정 알려줘'
#----------------------------------------------------------------------
import array
import asyncio
import io
import re
import sys
import wave

import httpx
from starlette.requests import ClientDisconnect, Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

from da_core import ConfigError

from ..mpower_setup import is_internal_address

__all__ = ["Voice", "VoiceError", "voice_routes", "voice_settings"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
SECTION = "web.voice"
SAMPLE_RATE = 16000                 # 받아쓰기 서버가 받는 소리 : 1초에 16,000개, 모노, 16비트
BYTES_PER_SEC = SAMPLE_RATE * 2
HEADER_BYTES = 4096                 # WAV 머리 몫의 여유
MIN_SEC = 0.3                       # 이보다 짧으면 잘못 누른 것으로 봄
BLOCK_SAMPLES = SAMPLE_RATE // 10   # 소리 크기를 재는 단위 (0.1초)
QUIET_LEVEL = 0.003                 # 가장 큰 0.1초의 크기(0~1)가 이보다 작으면 말이 없는 소리 => 모델이 글을 지어내므로 보내지 않음
MIN_LOGPROB = -1.0                  # 글 전체에 대한 확신이 이보다 낮으면 엉뚱하게 들은 것으로 봄 (Whisper 의 기본 문턱과 같음)
STEADY_RATIO = 3.0                  # 가장 큰 0.1초가 조용한 0.1초의 이 배가 안 되면 내내 고른 소리(잡음) => 말은 사이사이가 비어 훨씬 큼
# 말이 없을 때 모델이 지어내는 글 (자막에서 배운 말, 2027-01-01 잡음 5개에서 확인). 모델이 주는 '말이 아님' 확률은 늘 0 이라 쓰지 못함
CAPTION_PHRASE = re.compile(r"(다음 영상에서 (만나요|봬요|뵙겠습니다)|(시청|구독).{0,12}(감사합니다|부탁드립니다|부탁드려요)|한글 ?자막.*|자막 제공.*)[.!]?")
THANKS_PHRASE = re.compile(r"감사합니다[.!]?")      # 진짜로 말할 수도 있어 고른 잡음일 때만 버림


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
        with wave.open(io.BytesIO(data)) as sound:
            shape = (sound.getnchannels(), sound.getsampwidth(), sound.getframerate())
            frames = sound.readframes(sound.getnframes())
    except (wave.Error, EOFError):
        raise VoiceError("소리를 읽을 수 없습니다") from None
    if shape != (1, 2, SAMPLE_RATE):
        raise VoiceError("소리의 모양이 맞지 않습니다 (16kHz 모노 16비트)")
    if len(frames) < MIN_SEC * BYTES_PER_SEC:
        raise VoiceError("너무 짧습니다. 버튼을 누르고 말한 뒤 다시 눌러 주세요")
    if len(frames) > (max_sec + 1) * BYTES_PER_SEC:
        raise VoiceError(f'한 번에 {max_sec:g}초까지 말할 수 있습니다', status=413)

    samples = array.array("h")
    samples.frombytes(frames[:len(frames) // 2 * 2])
    if sys.byteorder == "big":                          # WAV 는 작은 자리부터 적힘
        samples.byteswap()
    levels:list = []
    for start in range(0, len(samples), BLOCK_SAMPLES):
        block = samples[start:start + BLOCK_SAMPLES]
        power = sum(sample * sample for sample in block) / len(block)
        levels.append(power ** 0.5 / 32768.0)
    levels.sort()
    quiet = levels[len(levels) // 5]                    # 조용한 쪽에서 5분의 1 자리
    return levels[-1], levels[-1] < quiet * STEADY_RATIO


#----------------------------------------------------------------------
# 받아쓰기 서버의 답 → 글 (지어냈거나 엉뚱하게 들은 글이면 '')
# => 긴 말의 한 부분만 확신이 낮으면 그대로 둠. 일부가 말없이 빠지는 것보다 사용자가 보고 고치는 편이 나음
# -in : answer = {'text': …, 'segments': [{'text', 'avg_logprob'}]}, is_steady = 내내 고른 소리였는지
#----------------------------------------------------------------------
def text_of(answer:dict, is_steady:bool)->str:
    text = " ".join(str(answer.get("text", "")).split())
    if CAPTION_PHRASE.fullmatch(text) or (is_steady and THANKS_PHRASE.fullmatch(text)):
        return ""
    segments = answer.get("segments")
    if isinstance(segments, list) and len(segments) > 0:            # 조각을 주지 않는 서버도 있음
        is_unsure = all(segment.get("avg_logprob", 0.0) < MIN_LOGPROB for segment in segments)
        if is_unsure:
            return ""
    return text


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
