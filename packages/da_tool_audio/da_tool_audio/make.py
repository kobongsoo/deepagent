#----------------------------------------------------------------------
# 대본 → 음성 파일 하나 (DA-051 T017) — 에이전트 도구를 거치지 않고 프로그램이 바로 만들 때
# - 목소리 · 숫자 읽기 · 'AI 가 만든 음성' 안내 · 메모리 검사는 create_audio 와 같은 것을 씀
# - 되받아 적어 살펴보기는 하지 않는다 (사람이 없는 시각의 일이라 받아쓰기 서버까지 쓰지 않음)
#--------------------------------------------------------------------------------
# 호출 예시
# seconds = await make_audio(settings=config['tools']['audio'], text=script, out_path='/…/all.m4a', notify=print)
#--------------------------------------------------------------------------------
import asyncio
import os
from typing import Callable

from da_core import private_temp_folder

from .block import OPENING
from .join import join_pieces, make_m4a
from .script import make_script
from .speaker import SpeakError, Speaker, piece_path

__all__ = ["make_audio"]


#----------------------------------------------------------------------
# 만들기 -in : settings = [tools.audio] 절, text = 읽을 대본, out_path = 만들 파일 (부르는 쪽의 임시 폴더)
# -out: seconds:float = 길이 (못 만들면 SpeakError)
#----------------------------------------------------------------------
async def make_audio(settings:dict, text:str, out_path:str, notify:Callable[[str], None])->float:
    assert text, f'text is empty'
    opening = OPENING if settings["spoken_notice"] else ""
    script = make_script(text=text, readings=settings.get("reading_words", {}), opening=opening)
    if len(script.pieces) == 0:
        raise SpeakError("읽을 글이 없습니다")
    speaker = Speaker(python=settings["python"], model_path=settings["model_path"], min_free_gb=settings["min_free_gb"], timeout_sec=settings["timeout_sec"], notify=notify)
    with private_temp_folder() as folder:
        pieces = {number: piece.spoken for number, piece in enumerate(script.pieces)}
        await speaker.speak(pieces=pieces, voice=settings["voice_female"], seconds=script.seconds(), folder=folder)
        wav_path = os.path.join(folder, "all.wav")
        _, seconds = await asyncio.to_thread(join_pieces, [piece_path(folder, number) for number in pieces], wav_path, 1.0)
        await make_m4a(ffmpeg=settings["ffmpeg"], wav_path=wav_path, out_path=out_path)
    return seconds
