#----------------------------------------------------------------------
# 받아쓰기 서버에 보낼 소리 살펴보기 · 돌아온 글 거르기 (DA-047, DA-010 US5 에서 옮김)
# - 받아쓰기 모델은 말이 없는 소리를 들으면 글을 지어낸다 ("시청해 주셔서 감사합니다") => 보내기 전에 크기를 보고, 온 글도 거름
# - 말로 입력하기(da_app.web.voice)와 회의 녹음(listener)이 함께 씀
#
# 호출 예시
# seconds, loudest, is_steady = measure_wav(data)       # 모양이 다르면 ValueError
# text = text_of(answer, is_steady=is_steady)           # 지어냈거나 엉뚱하게 들은 글이면 ''
#----------------------------------------------------------------------
import array
import io
import re
import sys
import wave

__all__ = ["BYTES_PER_SEC", "MIN_LOGPROB", "QUIET_LEVEL", "SAMPLE_RATE", "halve_wav", "is_thanks", "measure_wav", "text_of"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
SAMPLE_RATE = 16000                 # 받아쓰기 서버가 받는 소리 : 1초에 16,000개, 모노, 16비트
BYTES_PER_SEC = SAMPLE_RATE * 2
BLOCK_SAMPLES = SAMPLE_RATE // 10   # 소리 크기를 재는 단위 (0.1초)
QUIET_LEVEL = 0.003                 # 가장 큰 0.1초의 크기(0~1)가 이보다 작으면 말이 없는 소리 => 모델이 글을 지어내므로 보내지 않음
MIN_LOGPROB = -1.0                  # 글에 대한 확신이 이보다 낮으면 엉뚱하게 들은 것으로 봄 (Whisper 의 기본 문턱과 같음)
STEADY_RATIO = 3.0                  # 가장 큰 0.1초가 조용한 0.1초의 이 배가 안 되면 내내 고른 소리(잡음) => 말은 사이사이가 비어 훨씬 큼
# 말이 없을 때 모델이 지어내는 글 (자막에서 배운 말, 2027-01-01 잡음 5개에서 확인). 모델이 주는 '말이 아님' 확률은 늘 0 이라 쓰지 못함
CAPTION_PHRASE = re.compile(r"(다음 영상에서 (만나요|봬요|뵙겠습니다)|(시청|구독).{0,12}(감사합니다|부탁드립니다|부탁드려요)|한글 ?자막.*|자막 제공.*)[.!]?")
THANKS_PHRASE = re.compile(r"감사합니다[.!]?")      # 진짜로 말할 수도 있어 고른 잡음일 때만 버림


#----------------------------------------------------------------------
# 소리의 길이 · 크기 재기
# -in : data = WAV 파일의 바이트 (16kHz 모노 16비트)
# -out: (seconds:float = 길이, loudest:float = 가장 큰 0.1초의 크기 0 ~ 1 (평소 말소리는 0.02 이상), is_steady:bool = 내내 크기가 고른지)
#       모양이 다르거나 읽을 수 없으면 ValueError
#----------------------------------------------------------------------
def measure_wav(data:bytes)->tuple[float, float, bool]:
    try:
        with wave.open(io.BytesIO(data)) as sound:
            shape = (sound.getnchannels(), sound.getsampwidth(), sound.getframerate())
            frames = sound.readframes(sound.getnframes())
    except (wave.Error, EOFError):
        raise ValueError("소리를 읽을 수 없습니다") from None
    if shape != (1, 2, SAMPLE_RATE):
        raise ValueError("소리의 모양이 맞지 않습니다 (16kHz 모노 16비트)")
    samples = array.array("h")
    samples.frombytes(frames[:len(frames) // 2 * 2])
    if len(samples) == 0:
        return 0.0, 0.0, True
    if sys.byteorder == "big":                          # WAV 는 작은 자리부터 적힘
        samples.byteswap()
    levels:list = []
    for start in range(0, len(samples), BLOCK_SAMPLES):
        block = samples[start:start + BLOCK_SAMPLES]
        power = sum(sample * sample for sample in block) / len(block)
        levels.append(power ** 0.5 / 32768.0)
    levels.sort()
    quiet = levels[len(levels) // 5]                    # 조용한 쪽에서 5분의 1 자리
    return len(frames) / BYTES_PER_SEC, levels[-1], levels[-1] < quiet * STEADY_RATIO


#----------------------------------------------------------------------
# 소리를 가운데쯤의 가장 조용한 곳에서 둘로 나누기
# -in : data = WAV 파일의 바이트 (16kHz 모노 16비트)
# -out: [(시작 초, WAV 바이트), (시작 초, WAV 바이트)]
#----------------------------------------------------------------------
def halve_wav(data:bytes)->list[tuple[float, bytes]]:
    with wave.open(io.BytesIO(data)) as sound:
        frames = sound.readframes(sound.getnframes())
    samples = array.array("h")
    samples.frombytes(frames[:len(frames) // 2 * 2])
    if sys.byteorder == "big":
        samples.byteswap()
    # 1) 가운데 3분의 1 에서 가장 조용한 0.1초 찾기
    count = len(samples)
    cut, quietest = count // 2, None
    for start in range(count // 3, count * 2 // 3, BLOCK_SAMPLES):
        power = sum(sample * sample for sample in samples[start:start + BLOCK_SAMPLES])
        if quietest is None or power < quietest:
            quietest = power
            cut = start + BLOCK_SAMPLES // 2
    # 2) 나눠 담기
    halves:list = []
    for start, end in [(0, cut), (cut, count)]:
        out = io.BytesIO()
        with wave.open(out, "wb") as sound:
            sound.setnchannels(1)
            sound.setsampwidth(2)
            sound.setframerate(SAMPLE_RATE)
            sound.writeframes(frames[start * 2:end * 2])
        halves.append((start / SAMPLE_RATE, out.getvalue()))
    return halves


# '감사합니다' 뿐인 글인지 (말이 없을 때 모델이 자주 지어냄)
def is_thanks(text:str)->bool:
    return THANKS_PHRASE.fullmatch(text.strip()) is not None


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
