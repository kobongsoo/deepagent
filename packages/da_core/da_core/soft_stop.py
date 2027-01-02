#----------------------------------------------------------------------
# 도구만 멈추기 (DA-053) — [멈춤]을 눌러도 질문을 버리지 않고, 도는 도구가 그때까지의 결과를 내게 한다
# - 화면(웹 · 터미널)이 질문마다 하나 만들어 SOFT_STOP 에 넣고, 멈출 수 있는 도구가 도는 동안만 열어 둔다
# - 열려 있지 않거나 이미 한 번 눌렀으면 request() 가 False => 화면은 예전처럼 질문을 통째로 멈춤
#----------------------------------------------------------------------
#--------------------------------------------------------------------------------
# 호출 예시
# SOFT_STOP.set(SoftStop())                                # 화면 : 질문을 시작할 때
# event = SOFT_STOP.get().open(); …; SOFT_STOP.get().close()     # 도구
# if not soft_stop.request(): task.cancel()                # 화면 : [멈춤]을 눌렀을 때
#--------------------------------------------------------------------------------
import asyncio
from contextvars import ContextVar

__all__ = ["SOFT_STOP", "SoftStop"]


class SoftStop:

    def __init__(self):
        self.event:asyncio.Event | None = None          # 지금 멈출 수 있는 도구의 신호 (None = 없음)
        self.loop:asyncio.AbstractEventLoop | None = None
        self.is_requested = False

    # 도구가 시작할 때 -out: 멈춤을 누르면 켜지는 신호
    def open(self)->asyncio.Event:
        self.event = asyncio.Event()
        self.loop = asyncio.get_running_loop()
        self.is_requested = False
        return self.event

    # 도구가 끝날 때
    def close(self):
        self.event = None

    #------------------------------------------------------------------
    # 멈춰 달라고 하기 -out: 도구가 받았으면 True
    # => 터미널의 Ctrl+C 처리기에서도 부르므로, 기다리는 쪽이 바로 깨어나게 call_soon_threadsafe
    #------------------------------------------------------------------
    def request(self)->bool:
        if self.event is None or self.is_requested:
            return False
        self.is_requested = True
        self.loop.call_soon_threadsafe(self.event.set)
        return True


SOFT_STOP:ContextVar[SoftStop | None] = ContextVar("deepagent_soft_stop", default=None)
