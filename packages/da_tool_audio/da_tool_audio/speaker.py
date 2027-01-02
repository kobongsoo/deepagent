#----------------------------------------------------------------------
# 소리 만드는 프로그램(speak.py) 띄우기 (DA-049 FR-006 ~ FR-008 · FR-013)
# - 그림 도구(DA-045)와 같은 차례를 쓴다 => 그림과 음성이 동시에 모델을 올리지 않음
#
# 호출 예시
# speaker = Speaker(python='~/mlx/.venv/bin/python', model_path='/…', min_free_gb=14, timeout_sec=1500, notify=print)
# result = await speaker.speak(pieces={0: '안녕하세요.'}, voice='sohee', seconds=1.5, folder='/임시')      # /임시/piece_0000.wav
#----------------------------------------------------------------------
import json
import os
from typing import Callable

from da_core import HEAVY_LOCK_PATH, HeavyJobError, free_memory_gb, read_result_line, run_program, take_turn

from .script import MADE_RATIO

__all__ = ["SpeakError", "Speaker", "piece_path", "time_words"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
SPEAK_PROGRAM = os.path.join(os.path.dirname(os.path.abspath(__file__)), "speak.py")
LOAD_SEC = 6                            # 모델 올리는 시간 어림
MAX_REASON_CHARS = 300


# 만들지 못한 까닭 (모델과 사용자에게 그대로 보일 글)
class SpeakError(Exception):
    pass


# 조각 번호 → wav 경로 (speak.py 가 쓰는 이름과 같음)
def piece_path(folder:str, number:int)->str:
    return os.path.join(folder, f'piece_{number:04d}.wav')


# -in : 165 -out: '2분 45초'
def time_words(seconds:float)->str:
    whole = max(1, round(seconds))
    if whole < 60:
        return f'{whole}초'
    return f'{whole // 60}분 {whole % 60}초' if whole % 60 > 0 else f'{whole // 60}분'


class Speaker:

    #------------------------------------------------------------------
    # -in : python = mlx-audio 를 깐 파이썬, model_path = 음성 모델 폴더
    # -in : min_free_gb = 남은 메모리가 이보다 적으면 시작하지 않음, timeout_sec = 한 번의 시간 상한
    # -option : program · read_free_gb · lock_path = 시험에서 바꿔 넣음
    #------------------------------------------------------------------
    def __init__(self, python:str, model_path:str, min_free_gb:float, timeout_sec:float, notify:Callable[[str], None],
                 program:str=SPEAK_PROGRAM, read_free_gb=free_memory_gb, lock_path:str=HEAVY_LOCK_PATH):
        self.python = python
        self.model_path = model_path
        self.min_free_gb = min_free_gb
        self.timeout_sec = timeout_sec
        self.notify = notify
        self.program = program
        self.read_free_gb = read_free_gb
        self.lock_path = lock_path

    #------------------------------------------------------------------
    # 조각들 만들기
    # -in : pieces = {번호: 읽는 말}, voice = 'sohee', seconds = 어림한 소리 길이, folder = wav 를 둘 임시 폴더
    # -option : seed = 다시 만들 때 다른 값을 넣으면 다르게 읽음 (default=0)
    # -out: result:dict = speak.py 의 결과 (못 만들면 SpeakError)
    #------------------------------------------------------------------
    async def speak(self, pieces:dict[int, str], voice:str, seconds:float, folder:str, seed:int=0)->dict:
        request = {"model_path": self.model_path, "voice": voice, "pieces": {str(number): text for number, text in pieces.items()},
                   "folder": folder, "seed": seed}
        total = len(pieces)
        made = 0

        # 조각이 끝날 때마다 몇 번째인지 알림
        def on_line(line:bytes):
            nonlocal made
            try:
                row = json.loads(line)
            except ValueError:
                return
            if isinstance(row, dict) and "piece" in row:
                made += 1
                if made < total:
                    self._tell(made=made, total=total, seconds=seconds)
        try:
            async with take_turn(lock_path=self.lock_path, wait_sec=self.timeout_sec,
                                 on_wait=lambda: self.notify("[음성] 다른 그림이나 음성을 만들고 있어 차례를 기다립니다")) as lock_file:
                # 메모리 => 차례가 온 뒤에 봄 (앞 일이 쓰던 것이 돌아온 다음)
                free_gb = await self.read_free_gb()
                if free_gb < self.min_free_gb:
                    raise SpeakError(f'메모리가 모자라 만들지 않았습니다. 지금 {free_gb:.1f}GB 남았고 {self.min_free_gb:g}GB 가 있어야 합니다. '
                                     "다른 프로그램을 닫고 다시 해 달라고 사용자에게 알리세요.")
                self._tell(made=0, total=total, seconds=seconds)
                output, returncode = await run_program(python=self.python, program=self.program, request=request, timeout_sec=self.timeout_sec,
                                                       lock_file=lock_file, on_line=on_line)
            result = read_result_line(output=output, returncode=returncode)
        except HeavyJobError as e:
            raise SpeakError(self._words(e)) from None
        if not result["ok"]:
            raise SpeakError(f'음성을 만들지 못했습니다: {str(result.get("reason", ""))[:MAX_REASON_CHARS]}')
        if returncode != 0 or not all(os.path.isfile(piece_path(folder, number)) for number in pieces):
            raise SpeakError("음성을 만드는 프로그램이 소리를 남기지 않았습니다.")
        return result

    def _tell(self, made:int, total:int, seconds:float):
        left_sec = seconds * MADE_RATIO * (total - made) / total + (LOAD_SEC if made == 0 else 0)
        self.notify(f'[음성] 음성을 만드는 중… ({made}/{total} 문단 끝남, 약 {time_words(left_sec)} 남음)')

    # 돌리지 못한 까닭 → 사용자에게 보일 말
    def _words(self, error:HeavyJobError)->str:
        words = {"memory": "남은 메모리를 확인하지 못해 만들지 않았습니다.",
                 "busy": "다른 그림이나 음성을 만드는 중이라 차례를 기다리다 그만두었습니다.",
                 "start": f'음성을 만드는 프로그램을 띄우지 못했습니다 ({error.detail}).',
                 "timeout": f'{time_words(self.timeout_sec)} 안에 다 만들지 못해 멈췄습니다.',
                 "crash": f'음성을 만드는 프로그램이 결과 없이 끝났습니다 (끝난 값 {error.detail}).'}
        return words[error.kind]
