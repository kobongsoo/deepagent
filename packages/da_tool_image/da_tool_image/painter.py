#----------------------------------------------------------------------
# 그리는 프로그램(draw.py) 띄우기 (DA-045 FR-006 ~ FR-008 · FR-012)
# - 한 장마다 프로그램을 새로 띄우고 끝낸다 => 끝나면 운영체제가 메모리를 모두 돌려받음
# - 시간이 넘거나 사용자가 멈추면 그 프로그램을 끝낸다. 한 번에 하나만 그린다 (다른 창의 deepagent 와도)
#----------------------------------------------------------------------
#--------------------------------------------------------------------------------
# 호출 예시
# painter = Painter(python='~/mlx/.venv-mflux/bin/python', model_path='/…/flux2-klein-4b-4bit', steps=4,
#                   min_free_gb=10, timeout_sec=180, notify=print)
# drawn = await painter.draw(prompt='Flat illustration …', width=1024, height=1024, seed=1, out_path='/임시/a.png')
#--------------------------------------------------------------------------------
# [bong][2027-01-02] 차례 잡기 · 남은 메모리 · 프로그램 띄우기를 da_core 로 옮겨 음성 도구와 함께 씀 => 그림과 음성이 동시에 모델을 올리지 않음 (DA-049)
import contextlib
import os
from typing import Callable

from da_core import HEAVY_LOCK_PATH, HeavyJobError, free_memory_gb, read_result_line, run_program, take_turn

__all__ = ["DrawError", "Painter", "free_memory_gb"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
DRAW_PROGRAM = os.path.join(os.path.dirname(os.path.abspath(__file__)), "draw.py")
LOCK_PATH = HEAVY_LOCK_PATH             # 이 컴퓨터에서 한 번에 하나만 그리게
MAX_REASON_CHARS = 300


# 그리지 못한 까닭 (모델과 사용자에게 그대로 보일 글)
class DrawError(Exception):
    pass


class Painter:

    #------------------------------------------------------------------
    # -in : python = mflux 를 깐 파이썬, model_path = 4비트 모델 폴더, steps = 그리는 단계 수
    # -in : min_free_gb = 남은 메모리가 이보다 적으면 시작하지 않음, timeout_sec = 한 장의 시간 상한 (모델 올리기 포함)
    # -option : program · read_free_gb · lock_path = 시험에서 바꿔 넣음
    #------------------------------------------------------------------
    def __init__(self, python:str, model_path:str, steps:int, min_free_gb:float, timeout_sec:float, notify:Callable[[str], None],
                 program:str=DRAW_PROGRAM, read_free_gb=free_memory_gb, lock_path:str=LOCK_PATH):
        self.python = python
        self.model_path = model_path
        self.steps = steps
        self.min_free_gb = min_free_gb
        self.timeout_sec = timeout_sec
        self.notify = notify
        self.program = program
        self.read_free_gb = read_free_gb
        self.lock_path = lock_path

    # 차례 잡기 => 다른 그림이나 음성을 만드는 중이면 기다림
    @contextlib.asynccontextmanager                     # async with 문으로 쓰게 해 주는 장식
    async def _turn(self):
        try:
            async with take_turn(lock_path=self.lock_path, wait_sec=self.timeout_sec,
                                 on_wait=lambda: self.notify("[그림] 다른 그림이나 음성을 만들고 있어 차례를 기다립니다")) as lock_file:
                yield lock_file
        except HeavyJobError as e:
            raise DrawError(self._words(e)) from None

    # 돌리지 못한 까닭 → 사용자에게 보일 말
    def _words(self, error:HeavyJobError)->str:
        words = {"memory": "남은 메모리를 확인하지 못해 그리지 않았습니다.",
                 "busy": "다른 그림이나 음성을 만드는 중이라 차례를 기다리다 그만두었습니다.",
                 "start": f'그리는 프로그램을 띄우지 못했습니다 ({error.detail}).',
                 "timeout": f'{self.timeout_sec:g}초 안에 다 그리지 못해 멈췄습니다.',
                 "crash": f'그리는 프로그램이 결과 없이 끝났습니다 (끝난 값 {error.detail}).'}
        return words[error.kind]

    #------------------------------------------------------------------
    # 한 장 그리기
    # -in : prompt = 모델에 보낼 영어 설명, out_path = 임시 폴더의 PNG 경로
    # -out: result:dict = draw.py 의 결과 (못 그리면 DrawError)
    #------------------------------------------------------------------
    async def draw(self, prompt:str, width:int, height:int, seed:int, out_path:str)->dict:
        request = {"model_path": self.model_path, "prompt": prompt, "width": width, "height": height,
                   "steps": self.steps, "seed": seed, "out": out_path}
        async with self._turn() as lock_file:
            # 1) 메모리 => 차례가 온 뒤에 봄 (앞 그림이 쓰던 것이 돌아온 다음)
            free_gb = await self.read_free_gb()
            if free_gb < self.min_free_gb:
                raise DrawError(f'메모리가 모자라 그리지 않았습니다. 지금 {free_gb:.1f}GB 남았고 {self.min_free_gb:g}GB 가 있어야 합니다. '
                                "다른 프로그램을 닫고 다시 해 달라고 사용자에게 알리세요.")
            self.notify("[그림] 그리는 중… (보통 10초 안팎)")
            # 2) 프로그램 띄우고 기다리기
            return await self._run(request=request, lock_file=lock_file)

    async def _run(self, request:dict, lock_file:int)->dict:
        output, returncode = await run_program(python=self.python, program=self.program, request=request, timeout_sec=self.timeout_sec, lock_file=lock_file)
        result = read_result_line(output=output, returncode=returncode)
        if not result["ok"]:
            raise DrawError(f'그리지 못했습니다: {str(result.get("reason", ""))[:MAX_REASON_CHARS]}')
        if returncode != 0 or not os.path.isfile(request["out"]):
            raise DrawError("그리는 프로그램이 그림을 남기지 않았습니다.")
        return result
