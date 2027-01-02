#----------------------------------------------------------------------
# 긴 녹음을 끝까지 읽어 메모로 만들기 (DA-047 US2)
# - 왜 : 한 질문에 읽는 글은 8,000자까지라, 한 시간 회의는 뒤쪽 결정이 말없이 빠졌음 (48분 회의에서 핵심 12개 가운데 5개만 담김)
# - 구간마다 모델에 한 번 물어 안건 · 논의 · 결정 · 할 일 · 숫자를 뽑고, '들은 말' 이 정말 그 구간에 있는 줄만 남긴다
# - 모델이 부르는 도구가 아니다 => 질문을 넘기기 전에 프로그램이 모든 구간을 읽음
#
# 호출 예시
# maker = NoteMaker(reader=reader, part_chars=6000, timeout_sec=600)      # reader.read(text, timeout_sec) -> [dict, …]
# parts = await maker.read_all(transcript=transcript, notify=print)
# sheet = make_sheet(parts=parts, room_chars=8000)
# sheet.text, sheet.missed
#----------------------------------------------------------------------
import asyncio
import re
import time
from dataclasses import dataclass, field
from typing import Callable

from da_core import PortError

from .transcript import Line, Transcript, clock_text

__all__ = ["KINDS", "MAX_SHEET_CHARS", "Note", "NoteMaker", "NotePart", "NoteSheet", "make_sheet", "split_parts"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
KINDS = ["결정", "할 일", "숫자", "안건", "논의"]      # 메모의 갈래 (적는 차례)
KEPT_KINDS = ["결정", "할 일", "숫자"]                 # 자리가 모자라도 빼지 않는 것
OVERLAP_LINES = 3                   # 앞 구간의 끝을 겹쳐 줌 => 말이 두 구간에 걸쳐도 이어 읽게
MAX_SHEET_CHARS = 12000             # 결정 · 할 일 · 숫자만으로 자리를 넘을 때 늘려 주는 상한
TRY_COUNT = 2                       # 구간 하나를 읽어 보는 횟수
MIN_QUOTE_CHARS = 4                 # 들은 말이 이보다 짧으면 어디에나 있는 말이라 확인이 안 됨
SERVICE = "recording"


@dataclass
class Note:
    kind:str                        # KINDS 가운데 하나
    text:str                        # '백업 장비를 교체한다'
    who:str                         # 담당 ('' = 말하지 않음)
    due:str                         # 기한 ('' = 말하지 않음)
    start_ms:int                    # 말한 시각 (모델이 아니라 들은 말이 있는 줄에서 정함)
    quote:str                       # 들은 말 그대로


@dataclass
class NotePart:
    start_ms:int                    # 이 구간의 처음
    end_ms:int                      # 이 구간의 끝
    notes:list | None = None        # [Note] (None = 읽지 못함)


@dataclass
class NoteSheet:
    text:str = ""                   # 모델에 넘길 메모
    missed:str = ""                 # 읽지 못한 시간대 ('12:00 ~ 18:30')
    is_cut:bool = False             # 자리가 모자라 논의를 줄였는지


# 글자만 (띄어쓰기 · 기호 빼고) => 들은 말이 원문에 있는지 견줄 때
def _letters(text:str)->str:
    return re.sub(r"[^0-9A-Za-z가-힣]", "", text).lower()


#----------------------------------------------------------------------
# 줄들을 구간으로 나누기 (줄은 자르지 않음)
# -in : lines = [Line], part_chars = 구간 하나의 글자 수
# -out: [(첫 줄 번호, 끝 줄 번호 + 1)]
#----------------------------------------------------------------------
def split_parts(lines:list[Line], part_chars:int)->list[tuple[int, int]]:
    parts:list = []
    first, used = 0, 0
    for number, line in enumerate(lines):
        if used > 0 and used + len(line.text) > part_chars:
            parts.append((first, number))
            first, used = number, 0
        used += len(line.text)
    if first < len(lines):
        parts.append((first, len(lines)))
    return parts


#----------------------------------------------------------------------
# 모델의 줄 하나 → Note (쓸 수 없으면 None)
# => 들은 말이 이 구간에 없으면 버림 (지어낸 것). 담당 이름이 구간에 없으면 담당만 비움
# -in : row = {'kind': '결정', 'text': …, 'who': …, 'due': …, 'quote': …}, lines = 이 구간의 줄들
#----------------------------------------------------------------------
def _check_row(row:dict, lines:list[Line])->Note | None:
    # 1) 갈래와 내용
    values = {key: " ".join(str(row.get(key) or "").split()) for key in ["kind", "text", "who", "due", "quote"]}
    if values["kind"] not in KINDS or values["text"] == "":
        return None
    # 2) 들은 말이 있는 줄 찾기 (두 줄에 걸친 말도 찾게 이어 붙여 봄)
    quote = _letters(values["quote"])
    if len(quote) < MIN_QUOTE_CHARS:
        return None
    joined, starts = "", []
    for line in lines:
        starts.append(len(joined))
        joined += _letters(line.text)
    place = joined.find(quote)
    if place < 0:
        return None
    number = max(index for index, start in enumerate(starts) if start <= place)
    # 3) 담당
    who = values["who"]
    names = [_letters(name) for name in re.split(r"[,·/]| 및 ", who) if _letters(name) != ""]
    is_known = all(any(word in joined for word in [name, name[:3]]) for name in names)      # '서지안대리' 는 이름 세 글자만 있어도 됨
    if not is_known:
        who = ""
    return Note(kind=values["kind"], text=values["text"], who=who, due=values["due"], start_ms=lines[number].start_ms, quote=values["quote"])


class NoteMaker:

    # -in : reader = 구간 글을 읽어 줄들을 돌려주는 것 (await reader.read(text=…, timeout_sec=…) -> [dict])
    # -option : slots = 채팅과 함께 쓰는 모델 자리 (asyncio.Semaphore), part_chars = 한 번에 읽는 글자 수, timeout_sec = 끝까지 읽는 시간 상한
    def __init__(self, reader, slots=None, part_chars:int=6000, timeout_sec:float=600):
        assert part_chars > 0, f'part_chars is wrong'
        self.reader = reader
        self.slots = slots if slots is not None else asyncio.Semaphore(1)
        self.part_chars = part_chars
        self.timeout_sec = timeout_sec

    #------------------------------------------------------------------
    # 모든 구간 읽기 => 읽은 구간은 transcript 에 남겨 다음에 다시 쓰고, 못 읽은 구간만 다시 읽음
    # -in : notify = 진행 알림 함수
    # -option : before_count · all_count = 녹음이 여럿일 때 앞 녹음들의 구간 수와 모두 더한 구간 수 => 진행을 하나로 이어 셈
    # -out: [NotePart] (절반 넘게 못 읽으면 PortError)
    #------------------------------------------------------------------
    async def read_all(self, transcript:Transcript, notify:Callable[[str], None], before_count:int=0, all_count:int=0)->list[NotePart]:
        lines = transcript.lines
        ranges = split_parts(lines=lines, part_chars=self.part_chars)
        deadline = time.monotonic() + self.timeout_sec
        kept = transcript.part_rows
        waiting = [number for number in range(len(ranges)) if (self.part_chars, number) not in kept]
        done_count = len(ranges) - len(waiting)
        last_error = ""
        all_count = all_count if all_count > 0 else len(ranges)

        def tell():
            notify(f'[녹음] 받아쓴 글을 끝까지 읽는 중… ({before_count + done_count} / {all_count})')

        async def read_one(number:int):
            nonlocal done_count, last_error
            first, last = ranges[number]
            try:
                rows = await self._read_part(lines=lines[max(first - OVERLAP_LINES, 0):last], deadline=deadline)
                kept[(self.part_chars, number)] = rows
            except PortError as e:
                last_error = e.message
            done_count += 1
            tell()

        # 1) 함께 읽기 (모델 자리는 slots 가 나누어 줌). 멈추면 TaskGroup 이 모두 멈춤
        if len(waiting) > 0:
            tell()
            async with asyncio.TaskGroup() as group:
                for number in waiting:
                    group.create_task(read_one(number))

        # 2) 모으기
        parts:list = []
        for number, (first, last) in enumerate(ranges):
            end_ms = lines[last].start_ms if last < len(lines) else max(transcript.duration_ms, lines[last - 1].start_ms)
            parts.append(NotePart(start_ms=lines[first].start_ms, end_ms=end_ms, notes=kept.get((self.part_chars, number))))
        failed_count = sum(part.notes is None for part in parts)
        if failed_count * 2 > len(parts):
            raise PortError(SERVICE, f'녹음을 절반 넘게 읽지 못해 문서를 만들지 않았습니다 ({last_error})')
        return parts

    # 이 녹음을 몇 구간으로 나눠 읽는지
    def count_parts(self, transcript:Transcript)->int:
        return len(split_parts(lines=transcript.lines, part_chars=self.part_chars))

    # 구간 하나 (안 되면 한 번 더) -out: [Note]
    async def _read_part(self, lines:list[Line], deadline:float)->list[Note]:
        text = "\n".join(line.text for line in lines)
        for attempt in range(TRY_COUNT):
            try:
                async with self.slots:
                    left_sec = deadline - time.monotonic()
                    if left_sec <= 1:
                        raise PortError(SERVICE, "읽는 시간이 상한을 넘었습니다")
                    rows = await self.reader.read(text=text, timeout_sec=left_sec)
                break
            except PortError:
                if attempt + 1 == TRY_COUNT or deadline - time.monotonic() <= 1:
                    raise
        notes:list = []
        for row in rows:
            note = _check_row(row=row, lines=lines) if isinstance(row, dict) else None
            if note is not None:
                notes.append(note)
        return notes


# 겹쳐 읽은 곳의 같은 줄은 하나로 (같은 갈래 · 같은 시각 · 비슷한 말)
def _drop_same(notes:list[Note])->list[Note]:
    kept:list = []
    for note in notes:
        letters = _letters(note.quote)
        is_same = any(other.kind == note.kind and other.start_ms == note.start_ms
                      and (letters in _letters(other.quote) or _letters(other.quote) in letters) for other in kept)
        if not is_same:
            kept.append(note)
    return kept


# 메모 한 줄 '- (03:10) 백업 장비를 교체한다 | 담당: 서지안 | 기한: 2월 12일 | 들은 말: "…"'
def _row_text(note:Note, with_quote:bool)->str:
    row = f'- ({clock_text(note.start_ms)}) {note.text}'
    if note.kind == "할 일":                            # 비었으면 비었다고 적음 => 모델이 짐작해 채우지 않게
        row += f' | 담당: {note.who or "말하지 않음"} | 기한: {note.due or "말하지 않음"}'
    else:
        if note.who != "":
            row += f' | 담당: {note.who}'
        if note.due != "":
            row += f' | 기한: {note.due}'
    if with_quote:
        row += f' | 들은 말: "{note.quote}"'
    return row


def _sheet_text(notes:list[Note], quoted_kinds:list)->str:
    blocks:list = []
    for kind in KINDS:
        rows = [_row_text(note=note, with_quote=kind in quoted_kinds) for note in notes if note.kind == kind]
        if len(rows) > 0:
            blocks.append(f'## {kind}\n' + "\n".join(rows))
    return "\n\n".join(blocks)


#----------------------------------------------------------------------
# 구간들의 메모 → 모델에 넘길 메모 한 장
# => 자리를 넘으면 들은 말(확인용) → 논의 줄 → 안건 줄 차례로 줄임. 결정 · 할 일 · 숫자는 빼지 않음
# -in : parts = read_all 결과, room_chars = 쓸 수 있는 글자 수
# -out: NoteSheet (결정 · 할 일 · 숫자만으로 MAX_SHEET_CHARS 를 넘으면 PortError)
#----------------------------------------------------------------------
def make_sheet(parts:list[NotePart], room_chars:int)->NoteSheet:
    sheet = NoteSheet()
    sheet.missed = " · ".join(f'{clock_text(part.start_ms)} ~ {clock_text(part.end_ms)}' for part in parts if part.notes is None)
    notes = [note for part in parts for note in (part.notes or [])]
    notes = _drop_same(sorted(notes, key=lambda note: note.start_ms))

    # 1) 들은 말까지 모두 → 중요한 갈래만 들은 말을 → 들은 말 없이
    for quoted_kinds in [KINDS, KEPT_KINDS, []]:
        sheet.text = _sheet_text(notes=notes, quoted_kinds=quoted_kinds)
        if len(sheet.text) <= room_chars:
            return sheet

    # 2) 논의 · 안건을 하나 걸러 하나씩 빼기 => 앞이나 뒤만 남지 않고 회의 전체에서 고르게 줄어듦
    sheet.is_cut = True
    for kind in ["논의", "안건"]:
        while any(note.kind == kind for note in notes):
            same_kind = [note for note in notes if note.kind == kind]
            dropped = same_kind[::2]
            notes = [note for note in notes if not any(note is other for other in dropped)]
            sheet.text = _sheet_text(notes=notes, quoted_kinds=[])
            if len(sheet.text) <= room_chars:
                return sheet

    # 3) 결정 · 할 일 · 숫자만으로도 넘으면 자리를 조금 더 줌
    if len(sheet.text) > max(room_chars, MAX_SHEET_CHARS):
        raise PortError(SERVICE, "녹음에서 나온 결정과 할 일이 너무 많아 한 번에 쓸 수 없습니다. 녹음을 나눠 붙여 주세요")
    return sheet
