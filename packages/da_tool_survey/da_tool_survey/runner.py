#----------------------------------------------------------------------
# 훑기 돌리기 (DA-053) — 한쪽은 문서를 열어 묶고, 여러 일꾼이 묶음을 모델에 읽힌다
# - 멈춤이나 시간 상한이면 돌던 것을 버리고, 그때까지 찾은 것을 그대로 남긴다
# - 다른 질문이 모델을 쓰는 동안에는 새 묶음을 보내지 않는다 (FR-018)
#----------------------------------------------------------------------
import asyncio
import time
from typing import Awaitable, Callable

from .batches import Packer
from .check import find_place, find_quote, text_around
from .reader import SurveyReader
from .survey import Finding, Piece, Survey, SurveyDoc

__all__ = ["minutes_text", "run_survey", "run_until_stop", "yield_model"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
AROUND_CHARS = 200                      # 한 번 더 확인할 때 보일 앞뒤 글
TELL_EVERY_SEC = 2.0                    # 진행을 알리는 간격
BUSY_CHECK_SEC = 0.3                    # 다른 질문이 모델을 쓰는지 보는 간격
MAX_YIELD_SEC = 60.0                    # 묶음 하나가 양보하는 상한 => 다른 질문이 이어져도 아주 멈추지는 않게


# 초 → 사람이 읽을 말 -out: '약 21분' | '약 40초'
def minutes_text(seconds:float)->str:
    if seconds < 60:
        return f'약 {max(10, round(seconds / 10) * 10)}초'
    return f'약 {round(seconds / 60)}분'


# 다른 질문이 모델을 쓰는 동안 기다리기
async def yield_model(is_busy:Callable[[], bool]):
    deadline = time.monotonic() + MAX_YIELD_SEC
    while is_busy() and time.monotonic() < deadline:
        await asyncio.sleep(BUSY_CHECK_SEC)


#----------------------------------------------------------------------
# 여러 일을 함께 돌리되 멈춤 · 시간 상한이면 모두 끊기 (끝까지 읽기와 낱말로 찾기가 함께 씀)
# -in : jobs = 아직 시작하지 않은 코루틴들
# -out: seconds:float = 이번에 걸린 시간. survey 에 시간과 멈춘 까닭을 적음
#----------------------------------------------------------------------
async def run_until_stop(survey:Survey, jobs:list, stop:asyncio.Event, max_sec:float)->float:
    survey.stop_reason = ""
    start_time = time.monotonic()
    seconds:float = 0.0
    tasks = [asyncio.create_task(job) for job in jobs]
    everything = asyncio.gather(*tasks)
    stopping = asyncio.create_task(stop.wait())
    try:
        await asyncio.wait([everything, stopping], timeout=max_sec, return_when=asyncio.FIRST_COMPLETED)
        if everything.done():
            everything.result()                         # 뜻밖의 오류는 숨기지 않고 올림
        else:
            survey.stop_reason = "stopped" if stop.is_set() else "time"
    finally:
        for task in [stopping, *tasks]:                 # 하나가 오류로 끝났으면 묶음(everything)을 취소해도 나머지가 남으므로 하나씩
            task.cancel()
        await asyncio.gather(stopping, everything, *tasks, return_exceptions=True)
        seconds = time.monotonic() - start_time
        survey.seconds += seconds
    return seconds


class _Work:

    def __init__(self, survey:Survey, reader:SurveyReader, load, batch_chars:int, workers:int, tell, is_busy):
        self.survey, self.reader, self.load, self.tell, self.is_busy = survey, reader, load, tell, is_busy
        self.packer = Packer(max_chars=batch_chars)
        self.workers = workers
        self.queue:asyncio.Queue = asyncio.Queue(maxsize=workers)
        self.start_time = time.monotonic()
        # 이어서 읽을 때는 앞서 읽은 것도 셈 => 퍼센트가 '76 / 140건' 과 어긋나지 않게
        past_chars = sum(len(doc.text) for doc in survey.docs if doc.state() == "read" and doc.text is not None)
        self.total_chars = max(1, past_chars + survey.left_chars())
        self.told_at = 0.0
        self.read_chars = 0

    # 문서를 열어 묶음으로 (일꾼이 따라올 만큼만 앞서 엶)
    async def open_all(self):
        for finding in [finding for finding in self.survey.findings if finding.around != "" and not finding.is_checked]:      # 앞서 멈춰서 확인하지 못한 것부터
            await self._confirm(finding)
        for doc in self.survey.docs:
            if doc.is_over():
                continue
            if doc.text is None:
                await self.load(doc)
            if doc.is_failed or doc.is_hidden:
                self.show()
                continue
            for batch in self.packer.add(doc):
                await self.queue.put(batch)
        for batch in self.packer.rest():
            await self.queue.put(batch)
        for _ in range(self.workers):
            await self.queue.put(None)

    async def read_all(self):
        while True:
            batch = await self.queue.get()
            if batch is None:
                return
            await yield_model(self.is_busy)
            await self._read_batch(batch)
            self.show()

    #------------------------------------------------------------------
    # 묶음 하나 => 답을 읽을 수 없으면 조각마다 따로 한 번 더. 그래도 안 되면 그 조각만 '읽지 못함'
    #------------------------------------------------------------------
    async def _read_batch(self, batch:list[Piece]):
        found = await self.reader.read(batch)
        if found is None:
            for piece in batch:
                alone = await self.reader.read([piece])
                if alone is None:
                    piece.doc.lost_count += 1
                else:
                    await self._keep(pieces=[piece], found=alone)
            return
        await self._keep(pieces=batch, found=found)

    async def _keep(self, pieces:list[Piece], found:list[tuple[Piece, str]]):
        # 1) 확인하는 사이에 멈춰도 남도록 먼저 '확인 필요' 로 적음
        new:list = []
        for piece, quote in found:
            finding = Finding(doc=piece.doc, quote=quote)
            self.survey.findings.append(finding)
            new.append((finding, piece))
        for piece in pieces:
            piece.doc.done_count += 1
            self.read_chars += len(piece.text)
        # 2) 원문에 있는지, 뜻이 맞는지
        for finding, piece in new:
            span = find_quote(text=piece.text, quote=finding.quote)
            if span is None:
                finding.note = "옮긴 문장이 원문과 다름"
                continue
            finding.place = find_place(doc=finding.doc, quote=finding.quote)
            finding.around = text_around(text=piece.text, span=span, chars=AROUND_CHARS)
            await self._confirm(finding)

    async def _confirm(self, finding:Finding):
        is_right = await self.reader.confirm(quote=finding.quote, around=finding.around)
        if is_right is not None:
            finding.is_checked = True
            finding.is_sure = is_right
            finding.note = "" if is_right else "다시 보니 다른 내용일 수 있음"

    #------------------------------------------------------------------
    # 진행 알리기 => '[훑기] 문서를 끝까지 읽는 중… (37% · 112 / 300건 · 남은 시간 약 13분)'
    #------------------------------------------------------------------
    def show(self):
        now = time.monotonic()
        if now - self.told_at < TELL_EVERY_SEC:
            return
        self.told_at = now
        left = self.survey.left_chars()
        docs = self.survey.shown_docs()
        over = sum(1 for doc in docs if doc.is_over())
        percent = min(99, max(0, round(100 * (1 - left / max(self.total_chars, left, 1)))))
        text = f'{percent}% · {over} / {len(docs)}건'
        if self.read_chars > 0:                         # 지금 속도로 다시 셈
            speed = self.read_chars / (now - self.start_time)
            text += f' · 남은 시간 {minutes_text(left / speed)}'
        self.tell(f'[훑기] 문서를 끝까지 읽는 중… ({text})')


#----------------------------------------------------------------------
# 끝까지 · 멈출 때까지 돌리기
# -in : survey = 읽을 목록 (이미 읽은 문서는 건너뜀), load = 문서 하나를 여는 함수, stop = 멈춤 신호, max_sec = 시간 상한
# -in : is_busy = 다른 질문이 모델을 쓰는 중인지
# -out: speed:float = 1초에 읽은 글자 수 (0 = 읽은 것이 없음). survey 에 결과 · 걸린 시간 · 멈춘 까닭이 채워짐
#----------------------------------------------------------------------
async def run_survey(survey:Survey, reader:SurveyReader, load:Callable[[SurveyDoc], Awaitable[None]], batch_chars:int, workers:int,
                     max_sec:float, stop:asyncio.Event, tell:Callable[[str], None], is_busy:Callable[[], bool]=lambda: False)->float:
    survey.is_by_words = False                          # 낱말로 찾은 뒤라면 이제부터는 끝까지 읽은 결과 (US8)
    for doc in survey.docs:                             # 앞서 읽다가 멈춘 긴 문서는 처음부터 다시 (찾은 것은 문서마다 하나만 보이므로 겹치지 않음)
        if not doc.is_over():
            doc.piece_count = doc.done_count = 0
    work = _Work(survey=survey, reader=reader, load=load, batch_chars=batch_chars, workers=workers, tell=tell, is_busy=is_busy)
    seconds = await run_until_stop(survey=survey, jobs=[work.open_all()] + [work.read_all() for _ in range(workers)], stop=stop, max_sec=max_sec)
    return work.read_chars / seconds if seconds > 0 else 0.0
