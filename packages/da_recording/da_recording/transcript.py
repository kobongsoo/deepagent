#----------------------------------------------------------------------
# 받아쓴 글 (DA-047) — 줄마다 말하기 시작한 시각이 있다
# - 메모리에만 둔다. 붙인 파일을 빼면 함께 사라진다
#
# 호출 예시
# transcript = read_transcript('[00:00] 시작하겠습니다\n[00:05] …')      # 시각이 붙은 글이 아니면 None
# text = transcript.to_text()                                            # '[00:00] 시작하겠습니다\n…'
#----------------------------------------------------------------------
import re
from dataclasses import dataclass, field

from .spoken import write_numbers

__all__ = ["Line", "Transcript", "clock_text", "read_transcript"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
TIMED_LINE = re.compile(r"^\s*[\[(]?(?:(\d{1,2}):)?(\d{1,3}):(\d{2})(?:[.,]\d+)?[\])]?\s*(?:-->\s*[\d:.,]+)?\s*[-–:]?\s*(.*)$")     # '[03:10] …' · '1:03:10 …' · '(03:10) …'
SPEAKER_LINE = re.compile(r"^\s*(\D.{0,20}?)\s+(?:(\d{1,2}):)?(\d{1,2}):(\d{2})\s*$")        # '참석자 1 00:01' (말은 다음 줄부터 — 클로바노트 꼴)
MIN_TIMED_LINES = 5                 # 시각이 붙은 줄이 이만큼은 있어야 녹취록으로 봄
MIN_TIMED_RATIO = 0.4               # 글이 있는 줄 가운데 시각이 붙은 줄의 몫 => 본문에 시각이 몇 번 나오는 문서는 녹취록이 아님


@dataclass
class Line:
    start_ms:int                    # 말하기 시작한 시각 (1/1000초)
    text:str
    is_unsure:bool = False          # 받아쓰기 모델의 확신이 낮은 줄


@dataclass
class Transcript:
    lines:list = field(default_factory=list)        # [Line]
    duration_ms:int = 0                             # 녹음 길이 (글로 받은 녹취록이면 마지막 줄의 시각)
    warnings:list = field(default_factory=list)     # 화면에 알릴 것 ['12:00 ~ 14:10 은 말소리가 없어 뺐습니다']
    part_rows:dict = field(default_factory=dict)    # 만들어 둔 메모 {(구간 크기, 차례): [Note]} => 이어서 부탁하면 다시 씀

    def to_text(self)->str:
        return "\n".join(f'[{clock_text(line.start_ms)}] {line.text}' for line in self.lines)


# 시각 글 -in : 190000 -out: '03:10' (한 시간을 넘으면 '1:03:10')
def clock_text(time_ms:int)->str:
    seconds = int(time_ms) // 1000
    hours, minutes, rest = seconds // 3600, seconds // 60 % 60, seconds % 60
    if hours > 0:
        return f'{hours}:{minutes:02d}:{rest:02d}'
    return f'{minutes:02d}:{rest:02d}'


#----------------------------------------------------------------------
# '참석자 1 00:01' 다음 줄부터 말이 적힌 녹취록 → 받아쓴 글
# => 말한 사람은 적지 않음 (사람 나누기가 틀리는 일이 있어, 누가 한 말인지는 문서에 쓰지 않기로 함)
# -out: Transcript | None (이런 꼴이 아니면 None)
#----------------------------------------------------------------------
def _read_speaker_transcript(rows:list[str])->Transcript | None:
    lines, names = [], []
    now_ms = -1                                         # 아직 첫 사람이 나오지 않음 (제목 · 날짜 줄은 버림)
    for row in rows:
        found = SPEAKER_LINE.match(row)
        if found is not None:
            start_ms = (int(found.group(2) or 0) * 3600 + int(found.group(3)) * 60 + int(found.group(4))) * 1000
            if start_ms < now_ms:                       # 말 가운데 '오후 3:30' 으로 끝나는 줄 => 말로 봄
                lines.append(Line(start_ms=now_ms, text=row.strip()))
                continue
            now_ms = start_ms
            names.append(found.group(1))
        elif now_ms >= 0:
            lines.append(Line(start_ms=now_ms, text=row.strip()))
    is_repeated = len(set(names)) * 2 <= len(names)     # 같은 사람이 여러 번 나와야 함 => '조회 09:00 / 점심 12:00' 같은 일정표는 아님
    if len(names) < MIN_TIMED_LINES or not is_repeated or len(lines) == 0:
        return None
    return Transcript(lines=lines, duration_ms=now_ms)


#----------------------------------------------------------------------
# 시각이 붙은 글 → 받아쓴 글
# => 다른 앱이 받아쓴 녹취록(.txt)을 붙였을 때. 시각이 없는 줄은 앞 줄에 이어 붙임
# -out: Transcript | None (녹취록이 아니면 None)
#----------------------------------------------------------------------
def read_transcript(text:str)->Transcript | None:
    text = text.replace("\ufeff", "").replace("\r\n", "\n")
    transcript = _read_timed_transcript(text)
    if transcript is None:
        transcript = _read_speaker_transcript([row for row in text.split("\n") if row.strip() != ""])
    if transcript is None:
        return None
    for line in transcript.lines:                       # 읽은 수는 프로그램이 숫자로 => 모델이 바꾸면 틀림
        line.text = write_numbers(line.text)
    return transcript


# 줄마다 앞에 시각이 있는 꼴 ('[03:10] …')
def _read_timed_transcript(text:str)->Transcript | None:
    lines:list = []
    row_count, timed_count = 0, 0
    last_ms = 0
    for row in text.split("\n"):
        if row.strip() == "":
            continue
        row_count += 1
        found = TIMED_LINE.match(row)
        if found is None:
            if len(lines) > 0:
                lines[-1].text = f'{lines[-1].text} {row.strip()}'.strip()
            continue
        hours = int(found.group(1) or 0)
        start_ms = (hours * 3600 + int(found.group(2)) * 60 + int(found.group(3))) * 1000
        if start_ms < last_ms:                          # 시각이 거꾸로 가면 녹취록이 아님 (표의 근무 시간 등)
            return None
        timed_count += 1
        last_ms = start_ms
        lines.append(Line(start_ms=start_ms, text=found.group(4).strip()))
    if timed_count < MIN_TIMED_LINES or timed_count < row_count * MIN_TIMED_RATIO:
        return None
    return Transcript(lines=[line for line in lines if line.text != ""], duration_ms=last_ms)
