#----------------------------------------------------------------------
# 조각 소리 이어 붙이기 → m4a (DA-049 FR-006 · FR-009)
# - 조각 사이에 0.5초를 비우고, 파일 정보에 AI 가 만든 음성이라고 적는다. 글 내용은 적지 않는다 (FR-011)
#
# 호출 예시
# starts, seconds = join_pieces(paths=['/임시/piece_0000.wav', …], out_path='/임시/all.wav', tempo=1.0)
# await make_m4a(ffmpeg='/opt/homebrew/bin/ffmpeg', wav_path='/임시/all.wav', out_path='/임시/all.m4a', tempo=1.0)
#----------------------------------------------------------------------
import asyncio
import contextlib
import os
import wave

from .script import GAP_SEC
from .speaker import SpeakError

__all__ = ["AI_NOTE", "add_name_mark", "join_pieces", "make_m4a", "next_free_name"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
AI_NAME_TAIL = "_AI음성"
AUDIO_EXTENSION = ".m4a"
AI_NOTE = "AI 가 만든 음성입니다 (deepagent)"
CONVERT_TIMEOUT_SEC = 300


# 파일 이름 끝에 표시 붙이기 -in : '안전점검' | '안전점검.m4a' -out: '안전점검_AI음성.m4a' (비었으면 '')
def add_name_mark(name:str)->str:
    stem = name.strip()
    for extension in [AUDIO_EXTENSION, ".mp3", ".wav"]:
        if stem.lower().endswith(extension):
            stem = stem[:-len(extension)].rstrip()
    if stem == "":
        return ""
    if not stem.endswith(AI_NAME_TAIL):
        stem += AI_NAME_TAIL
    return stem + AUDIO_EXTENSION


# 폴더에 아직 없는 이름 -in : '안전점검_AI음성.m4a' -out: 그대로, 이미 있으면 '안전점검_2_AI음성.m4a'
def next_free_name(folder:str, name:str)->str:
    base = name.removesuffix(AI_NAME_TAIL + AUDIO_EXTENSION)
    number = 1
    while os.path.lexists(os.path.join(folder, name)):
        number += 1
        name = f'{base}_{number}{AI_NAME_TAIL}{AUDIO_EXTENSION}'
    return name


#----------------------------------------------------------------------
# wav 조각들을 하나로 -out: (starts:list = 조각마다 시작하는 때(초), seconds:float = 전체 길이). 빠르기를 바꾼 뒤의 값
#----------------------------------------------------------------------
def join_pieces(paths:list[str], out_path:str, tempo:float=1.0)->tuple[list[float], float]:
    starts:list = []
    frames = 0
    with wave.open(out_path, "wb") as out:
        for number, path in enumerate(paths):
            with wave.open(path, "rb") as piece:
                if number == 0:
                    rate = piece.getframerate()
                    out.setparams((1, 2, rate, 0, "NONE", "not compressed"))
                elif piece.getframerate() != rate:
                    raise SpeakError("음성 조각의 모양이 서로 달라 잇지 못했습니다.")
                if number > 0:
                    gap = int(rate * GAP_SEC)
                    out.writeframes(b"\0\0" * gap)
                    frames += gap
                starts.append(frames / rate / tempo)
                out.writeframes(piece.readframes(piece.getnframes()))
                frames += piece.getnframes()
    return starts, frames / rate / tempo


#----------------------------------------------------------------------
# ffmpeg 돌리기 (멈추거나 오래 걸리면 그 프로그램을 끝냄) -in : arguments = ffmpeg 뒤에 올 값들
#----------------------------------------------------------------------
async def run_ffmpeg(ffmpeg:str, arguments:list[str]):
    try:
        process = await asyncio.create_subprocess_exec(ffmpeg, "-nostdin", "-v", "error", "-y", *arguments, stdin=asyncio.subprocess.DEVNULL,
                                                       stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL)
    except OSError as e:
        raise SpeakError(f'ffmpeg 를 띄우지 못했습니다 ({e.strerror}).') from None
    try:
        await asyncio.wait_for(process.wait(), timeout=CONVERT_TIMEOUT_SEC)
    except TimeoutError:
        raise SpeakError("음성 파일로 바꾸는 데 너무 오래 걸려 멈췄습니다.") from None
    finally:
        if process.returncode is None:
            with contextlib.suppress(ProcessLookupError):
                process.kill()
            await asyncio.shield(process.wait())
    if process.returncode != 0:
        raise SpeakError("음성 파일로 바꾸지 못했습니다.")


# wav → m4a -option : tempo = 빠르기 (1.0 = 그대로, 0.9 = 느리게). 높낮이는 바뀌지 않음
async def make_m4a(ffmpeg:str, wav_path:str, out_path:str, tempo:float=1.0):
    filters = [] if tempo == 1.0 else ["-af", f'atempo={tempo}']
    await run_ffmpeg(ffmpeg=ffmpeg, arguments=["-i", wav_path, *filters, "-c:a", "aac", "-b:a", "64k", "-map_metadata", "-1",
                                               "-metadata", f'comment={AI_NOTE}', "-movflags", "+faststart", out_path])
