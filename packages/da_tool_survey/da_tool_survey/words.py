#----------------------------------------------------------------------
# 낱말로 먼저 찾기 (DA-053 US8)
# - 낱말은 모델이 정하고, 고르는 일은 프로그램이 한다. 검색 순위를 쓰지 않고 문서마다 글을 견주므로 걸린 문서가 몇 건이든 끊지 않는다
# - 걸린 문장은 모델이 한 번 확인한다. 맞는 곳이 나올 때까지 그 문서의 다음 곳을 본다
# - 낱말이 없는 문서는 '없음' 이 아니라 '아직 읽지 않음' 으로 남는다 => 이어 읽기(run_survey)가 그대로 읽음
#----------------------------------------------------------------------
import asyncio
import bisect
import re
import time
import unicodedata
from typing import Awaitable, Callable

from .check import compact, find_place, text_around
from .reader import MAX_QUOTE_CHARS, SurveyReader
from .runner import TELL_EVERY_SEC, run_until_stop, yield_model
from .survey import Finding, Survey, SurveyDoc

__all__ = ["clean_words", "find_word_places", "look_for_words", "run_words"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
MAX_WORDS = 10
MIN_WORD_CHARS = 2                      # 한 글자('늦')는 거의 모든 문서에 걸림
BEFORE_WORD_CHARS = 60                  # 문장이 아주 길 때 낱말 앞에 남길 글자 수
MAX_HEADING_CHARS = 40
AROUND_WORD_CHARS = 100                 # 확인할 때 함께 보일 앞뒤 글 (200자보다 빠르고, 아니라고 한 것도 '확인 필요' 로 남음)
SENTENCE_END = re.compile(r"(?<=[.!?。])\s+|\n")
NUMBERED_HEADING = re.compile(r"^(?:제\s*\d+\s*[조장절관]|\d+\.)")


#----------------------------------------------------------------------
# 모델이 준 낱말 다듬기 => 빈칸만 다른 것은 하나로, 한 글자는 빼고, 10개까지
# -in : words = ['지체상금', '지체 상금'] 또는 '지체상금, 지연배상금' (모델이 글 하나로 줄 때가 있음)
# -out: ['지체상금']
#----------------------------------------------------------------------
def clean_words(words)->list[str]:
    if isinstance(words, str):
        words = words.split(",")
    if not isinstance(words, list):
        return []
    cleaned:list = []
    known:set = set()
    for word in words:
        if not isinstance(word, str):
            continue
        letters = _letters(word)[0]
        if len(letters) < MIN_WORD_CHARS or letters in known:
            continue
        known.add(letters)
        cleaned.append(" ".join(word.split()))
    return cleaned[:MAX_WORDS]


# 견줄 글자들과 원래 자리 => 빈칸 · 기호를 빼고 영어는 소문자로
def _letters(text:str)->tuple[str, list[int]]:
    letters, places = compact(unicodedata.normalize("NFC", text))
    lowered = letters.lower()
    if len(lowered) != len(letters):                    # 소문자로 바꾸면 길이가 달라지는 글자(İ)는 그대로 둠 => 자리가 어긋나지 않게
        lowered = "".join(letter.lower() if len(letter.lower()) == 1 else letter for letter in letters)
    return lowered, places


# 제목만 있는 줄인지 => 색인할 때 파서가 조항 전체를 '# 제5조 을은 … 낸다.' 처럼 제목으로 두기도 함. 문장이면 제목으로 보지 않음
def _is_heading(line:str)->bool:
    plain = line.strip().strip("*").strip()
    if plain.endswith(".") or len(plain) > MAX_HEADING_CHARS:
        return False
    return plain.startswith("#") or NUMBERED_HEADING.match(plain) is not None


#----------------------------------------------------------------------
# 낱말이 든 문장들 => 제목에만 있으면 그 아래 첫 문장을 (제목은 근거가 되지 못함)
# -out: [(문장, 앞뒤 글)] 글에 나온 차례. 같은 문장은 한 번만
#----------------------------------------------------------------------
def find_word_places(text:str, words:list[str])->list[tuple[str, str]]:
    # 1) 낱말이 있는 자리 모두
    text = unicodedata.normalize("NFC", text)
    letters, places = _letters(text)
    spans:list = []
    for word in words:
        wanted = _letters(word)[0]
        found = letters.find(wanted) if wanted != "" else -1
        while found >= 0:
            spans.append((places[found], places[found + len(wanted) - 1] + 1))
            found = letters.find(wanted, found + len(wanted))
    if len(spans) == 0:
        return []

    # 2) 자리 → 문장
    cuts = [(matched.start(), matched.end()) for matched in SENTENCE_END.finditer(text)]
    starts = [0] + [end for _, end in cuts]             # 문장이 시작하는 자리들
    ends = [start for start, _ in cuts] + [len(text)]   # 문장이 끝나는 자리들
    rows:list = []
    known:set = set()
    for span_start, span_end in sorted(spans):
        first = bisect.bisect_right(starts, span_start) - 1
        last = bisect.bisect_left(ends, span_end)       # 낱말이 줄을 걸치면 두 줄을 함께
        if _is_heading(text[starts[first]:ends[last]]):
            below = last + 1
            while below < len(starts) and text[starts[below]:ends[below]].strip() == "":
                below += 1
            if below < len(starts) and not _is_heading(text[starts[below]:ends[below]]):
                first = last = below
                span_start = starts[below]
        start, end = starts[first], ends[last]
        if end - start > MAX_QUOTE_CHARS:
            start = max(start, span_start - BEFORE_WORD_CHARS)
            end = min(end, start + MAX_QUOTE_CHARS)
        quote = text[start:end].strip().lstrip("#").strip()
        mark = compact(quote)[0]
        if mark in known:
            continue
        known.add(mark)
        rows.append((quote, text_around(text=text, span=(start, end), chars=AROUND_WORD_CHARS)))
    return rows


# 연 문서에서 낱말 찾아 두기 (한 번만)
def look_for_words(doc:SurveyDoc, words:list[str]):
    if doc.places is None and doc.text is not None and not doc.is_failed and not doc.is_hidden:
        doc.places = find_word_places(text=doc.text, words=words)


#######################################################################################################
# 문서를 열어 낱말을 찾는 쪽 하나 + 걸린 문장을 확인하는 일꾼 여럿
#######################################################################################################
class _WordWork:

    def __init__(self, survey:Survey, reader:SurveyReader, load, workers:int, tell, is_busy):
        self.survey, self.reader, self.load, self.tell, self.is_busy = survey, reader, load, tell, is_busy
        self.workers = workers
        self.queue:asyncio.Queue = asyncio.Queue()
        self.told_at = 0.0
        self.looked = 0                                 # 낱말을 찾아본 문서 수
        self.waiting = 0                                # 그중 확인이 끝나지 않은 수

    async def look_all(self):
        for doc in self.survey.docs:
            if doc.text is None:
                await self.load(doc)
            look_for_words(doc=doc, words=self.survey.words)
            self.looked += 1
            if doc.places is not None and len(doc.places) > 0:
                # 확인하기 전에 멈춰도 남도록 먼저 '확인 필요' 로 적음
                quote, around = doc.places[0]
                finding = Finding(doc=doc, quote=quote, around=around, place=find_place(doc=doc, quote=quote))
                self.survey.findings.append(finding)
                self.waiting += 1
                await self.queue.put(finding)
            self.show()
            await asyncio.sleep(0)                      # 글이 모두 열려 있어도 확인하는 일꾼과 멈춤이 끼어들 수 있게
        for _ in range(self.workers):
            await self.queue.put(None)

    async def check_all(self):
        while True:
            finding = await self.queue.get()
            if finding is None:
                return
            await self._check(finding)
            self.waiting -= 1
            self.show()

    # 맞는 곳이 나올 때까지 차례로 => 끝내 없으면 첫 곳을, 확인하지 못한 곳이 있으면 그곳을 '확인 필요' 로
    async def _check(self, finding:Finding):
        doc = finding.doc
        unknown = None                                  # 모델이 답하지 못한 첫 곳
        for quote, around in doc.places:
            await yield_model(self.is_busy)
            is_right = await self.reader.confirm_word(quote=quote, around=around)
            if is_right is True:
                self._set(finding=finding, quote=quote, around=around)
                finding.is_checked = finding.is_sure = True
                finding.note = ""
                doc.is_word_found = True
                doc.piece_count = doc.done_count = 1    # 이 문서는 더 읽지 않음
                return
            if is_right is None and unknown is None:
                unknown = (quote, around)
        if unknown is not None:
            self._set(finding=finding, quote=unknown[0], around=unknown[1])
            return
        finding.is_checked = True
        finding.note = "다시 보니 다른 내용일 수 있음"

    def _set(self, finding:Finding, quote:str, around:str):
        finding.quote, finding.around = quote, around
        finding.place = find_place(doc=finding.doc, quote=quote)

    # '[훑기] 낱말로 찾는 중… (37% · 112 / 300건)'
    def show(self):
        now = time.monotonic()
        if now - self.told_at < TELL_EVERY_SEC:
            return
        self.told_at = now
        total = len(self.survey.docs)
        over = self.looked - self.waiting
        self.tell(f'[훑기] 낱말로 찾는 중… ({min(99, over * 100 // total)}% · {over} / {total}건)')


#----------------------------------------------------------------------
# 낱말로 찾기 => 인자는 run_survey 와 같음. survey 에 찾은 것 · 걸린 시간 · 멈춘 까닭이 채워짐
#----------------------------------------------------------------------
async def run_words(survey:Survey, reader:SurveyReader, load:Callable[[SurveyDoc], Awaitable[None]], workers:int, max_sec:float,
                    stop:asyncio.Event, tell:Callable[[str], None], is_busy:Callable[[], bool]=lambda: False):
    assert len(survey.words) > 0, f'words is empty'
    work = _WordWork(survey=survey, reader=reader, load=load, workers=workers, tell=tell, is_busy=is_busy)
    await run_until_stop(survey=survey, jobs=[work.look_all()] + [work.check_all() for _ in range(workers)], stop=stop, max_sec=max_sec)
