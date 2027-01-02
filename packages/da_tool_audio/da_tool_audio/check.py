#----------------------------------------------------------------------
# 만든 소리를 되받아 적어 대본과 견주기 (DA-049 US3, FR-018)
# - 받아쓰기도 글자를 조금씩 틀리므로('위원회' → '의원회') 숫자가 다르거나 문장이 통째로 빠졌을 때만 다르다고 본다
# - 소리는 이 컴퓨터나 사내 주소의 받아쓰기 서버로만 보낸다 (주소는 config.py 가 검사)
#
# 호출 예시
# problem = find_problem(piece=piece, heard='예산은 4200만 원입니다')         # '' 이면 맞음
# heard = await Hearer(url='http://127.0.0.1:8092/v1/audio/transcriptions', model='…', ffmpeg='…').hear('/임시/piece_0000.wav')
#----------------------------------------------------------------------
import asyncio
import difflib
import os
import re

import httpx

from .join import run_ffmpeg
from .reading import read_digits, to_spoken
from .script import Piece

__all__ = ["HearError", "Hearer", "find_problem"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
HEAR_TIMEOUT_SEC = 120
MIN_SENTENCE_MATCH = 0.5                # 문장의 글자가 이만큼도 들리지 않으면 빠진 것
MIN_SENTENCE_CHARS = 6                  # 이보다 짧은 문장은 빠졌는지 보지 않음 (받아쓰기가 흔히 흘림)
MAX_SHOWN_CHARS = 30
NEXT_CHARS = 2                          # 수를 찾을 때 함께 보는 뒤의 글자 수
# 같은 수를 다르게 적는 것 => 읽는 말과 들은 말을 같은 모양으로 맞춤
SAME_SOUNDS = [("영", "공"), ("의", "이"), ("륙", "육"), ("스물", "스무"), ("하나", "한"), ("둘", "두"), ("셋", "세"), ("넷", "네")]


DIGIT_SOUNDS = re.compile(r"[공일이삼사오육칠팔구]{2,}")      # 한 자씩 읽는 수 (전화번호)


# 되받아 적지 못한 까닭
class HearError(Exception):
    pass


# 견줄 모양으로 => 숫자를 읽는 말로 바꾸고 글자만 남김
def _plain(text:str)->str:
    plain = re.sub(r"[^가-힣]", "", to_spoken(text)[0])
    for written, same in SAME_SOUNDS:
        plain = plain.replace(written, same)
    return plain


#----------------------------------------------------------------------
# 수가 들린 횟수 => 받아쓰기가 전화번호를 '3456789' 처럼 붙여 적으면 큰 수로 읽히므로, 한 자씩 읽은 것과도 견줌
# -in : key = '삼사오', heard = '공이 3456789로' -out: 1
#----------------------------------------------------------------------
def heard_count(key:str, heard:str)->int:
    count = _plain(heard).count(key)
    if count == 0 and DIGIT_SOUNDS.fullmatch(key):
        digits = re.sub(r"\d[\d\- ]*", lambda found: read_digits(re.sub(r"\D", "", found.group(0))) + " ", heard)
        count = _plain(digits).count(key)
    return count


#----------------------------------------------------------------------
# 수 하나가 다르게 들렸는지 => '칠' 처럼 짧은 수는 다른 말에도 있고 '이십' 은 '이십일' 에도 있어, 바로 뒤의 두 글자까지 함께 찾음
# -in : number = '칠', spoken = '… 날부터 칠 일 안에 …', times = 대본에 나온 횟수
# -out: 다르게 들렸으면 True
#----------------------------------------------------------------------
def is_misheard(number:str, spoken:str, times:int, heard:str)->bool:
    heard_plain = _plain(heard)
    # 1) 대본에서 그 수가 나온 자리마다 뒤의 두 글자를 붙인 열쇠
    places = list(re.finditer(rf"(?<![가-힣]){re.escape(number)}(?![가-힣])", spoken))
    keys:list = []
    for place in places:
        after = re.sub(r"[^가-힣]", "", spoken[place.end():])[:NEXT_CHARS]
        keys.append(_plain(f'{number} {after}'))
    is_clear = len(places) == times and all(len(key) > len(_plain(number)) for key in keys)
    if not is_clear or DIGIT_SOUNDS.fullmatch(_plain(number)):          # 어느 자리인지 모르거나 전화번호면 수만 봄
        key = _plain(number)
        return len(key) >= 2 and heard_count(key=key, heard=heard) < times
    # 2) 열쇠마다 나온 만큼 들려야 함
    return any(heard_plain.count(key) < keys.count(key) for key in set(keys))


#----------------------------------------------------------------------
# 대본과 들은 글의 다른 점 하나
# -in : piece = 대본 조각, heard = 되받아 적은 글
# -out: problem:str = '' (맞음) | '사천이백만' 이 다르게 들림 | 문장이 들리지 않음
#----------------------------------------------------------------------
def find_problem(piece:Piece, heard:str)->str:
    heard_plain = _plain(heard)
    # 1) 숫자 => 같은 수가 두 번 나오면 두 번 들려야 함
    for number in dict.fromkeys(piece.numbers):
        if is_misheard(number=number, spoken=piece.spoken, times=piece.numbers.count(number), heard=heard):
            return f'"{number}" 이(가) 다르게 들림'
    # 2) 문장
    for sentence in re.split(r"(?<=[.!?])\s+", piece.spoken):
        key = _plain(sentence)
        if len(key) < MIN_SENTENCE_CHARS:
            continue
        blocks = difflib.SequenceMatcher(None, key, heard_plain, autojunk=False).get_matching_blocks()
        matched = sum(block.size for block in blocks if block.size >= 2)
        if matched / len(key) < MIN_SENTENCE_MATCH:
            return f'"{sentence[:MAX_SHOWN_CHARS]}" 이(가) 들리지 않음'
    return ""


class Hearer:

    # -in : url = 받아쓰기 서버 주소, model = 서버의 모델 이름, ffmpeg = 16kHz 로 바꿀 때 씀
    # -option : transport = 시험용 가짜 서버
    def __init__(self, url:str, model:str, ffmpeg:str, transport=None):
        self.url = url
        self.model = model
        self.ffmpeg = ffmpeg
        self.transport = transport

    # wav 하나 되받아 적기 -out: text:str (못 하면 HearError)
    async def hear(self, path:str)->str:
        small_path = path + ".16k.wav"
        await run_ffmpeg(ffmpeg=self.ffmpeg, arguments=["-i", path, "-ar", "16000", "-ac", "1", small_path])
        data = await asyncio.to_thread(_read_bytes, small_path)
        os.remove(small_path)
        try:
            # trust_env=False => 회사 프록시 설정이 있어도 소리가 그쪽으로 가지 않게
            async with httpx.AsyncClient(timeout=HEAR_TIMEOUT_SEC, trust_env=False, transport=self.transport) as client:
                response = await client.post(self.url, data={"model": self.model, "language": "ko"}, files={"file": ("piece.wav", data, "audio/wav")})
            response.raise_for_status()
            return str(response.json()["text"])
        except (httpx.HTTPError, ValueError, KeyError, TypeError):
            raise HearError("받아쓰기 서버가 꺼져 있거나 답하지 않음") from None


def _read_bytes(path:str)->bytes:
    with open(path, "rb") as f:
        return f.read()
