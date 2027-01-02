#----------------------------------------------------------------------
# 말에서 시각 읽기 (DA-051 T021 · FR-028) — 모델에 맡기지 않고 프로그램이 읽는다
# - '매일 아침 6시' → 매일 06:00 · '매주 월요일 오전 9시 반' → 매주 월 09:30 · '매월 1일 8시' → 매월 1일 08:00 · '지금' → 바로 한 번
# - 시각이 없거나 정할 수 없으면 지어내지 않고 무엇을 물어야 하는지 돌려준다 (FR-004)
#--------------------------------------------------------------------------------
# 호출 예시
# when = read_when('매일 아침 6시에 프로야구 소식 보고해줘')
# when.every.text()   # '매일 06:00'
# when.rest           # '프로야구 소식 보고해줘'
#--------------------------------------------------------------------------------
import re
from dataclasses import dataclass

from .schedule.timing import Every, parse_every

__all__ = ["When", "read_when"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
NUMBER_WORDS = ["한", "두", "세", "네", "다섯", "여섯", "일곱", "여덟", "아홉", "열", "열한", "열두"]
HALVES = {"오전": "am", "아침": "am", "새벽": "am", "오후": "pm", "낮": "pm", "저녁": "pm", "밤": "pm"}
HALF = r"(?P<half>오전|오후|아침|새벽|저녁|점심|낮|밤)?(?:\s*에)?\s*"
WORDS = "|".join(sorted(NUMBER_WORDS, key=len, reverse=True))
CLOCKS = [re.compile(HALF + r"(?P<hour>[01]?\d|2[0-4])\s*:\s*(?P<minute>[0-5]\d)(?:분)?\s*(?:에는|에|까지|마다)?"),
          re.compile(HALF + rf"(?P<hour>\d{{1,2}}|{WORDS})\s*시(?!간|즌|장|민|세|대|작)\s*(?:(?P<minute>[0-5]?\d)\s*분|(?P<thirty>반))?\s*(?:에는|에|까지|마다)?")]
NAMED_CLOCKS = {"정오": (12, 0), "자정": (0, 0)}
WEEKLY = re.compile(r"(?:매주|주마다)\s*(?P<day>[월화수목금토일])(?:요일)?(?:마다|에)?(?=\s|$|\d)|(?P<only>[월화수목금토일])요일\s*마다|매\s*(?P<short>[월화수목금토일])요일")
MONTHLY = re.compile(r"(?:매월|매달|달마다)\s*(?P<day>\d{1,2})\s*일(?:마다|에)?")
DAILY = re.compile(r"매일(?:매일)?(?:\s*(?=아침|새벽|저녁|밤|오전|오후))?|날마다|하루에?\s*한\s*번(?:씩)?|(?P<part>아침|새벽|저녁|밤|점심)\s*마다")
WORKDAYS = re.compile(r"평일(?:마다|에)?|주중(?:마다|에)?|주말(?:마다|에)?|매시간|시간마다|격주|격일|이틀에\s*한\s*번|매주\s*(?:[월화수목금토일](?:요일)?\s*[,·와과랑]\s*)+[월화수목금토일](?:요일)?")
NOW = re.compile(r"(?:지금|바로|당장|한\s*번만|이번\s*한\s*번)(?:\s*(?:한\s*번(?:만)?|바로|당장))?(?=\s|$|[,.])")

ASK_TIME = "몇 시에 만들까요? 시각을 골라 주세요"
ASK_DAY = "매일 · 매주 · 매월 가운데 언제 만들까요?"
ASK_KIND = "정한 시각마다 만들까요, 지금 한 번만 만들까요?"
ASK_UNSUPPORTED = "매일, 요일 하나, 매월 며칠만 정할 수 있습니다. 가까운 것으로 골라 주세요"


@dataclass
class When:
    every:Every | None = None                   # 정한 주기 (못 정했으면 None)
    is_now:bool = False                         # '지금' 이라고 말함
    question:str = ""                           # 사용자에게 물을 말 ('' = 물을 것 없음)
    clock:str = ""                              # 시각만 알았을 때 '06:00' (화면의 칸을 미리 채움)
    rest:str = ""                               # 시각을 뺀 나머지 말 (주제를 읽을 글)


#----------------------------------------------------------------------
# 시각 하나 읽기 -in : text = '아침 6시 반' , daypart = 시각과 떨어져 적힌 말('아침마다') -out: ('06:30', 읽은 자리) 또는 ('', None)
#----------------------------------------------------------------------
def _read_clock(text:str, daypart:str)->tuple:
    for name, (hour, minute) in NAMED_CLOCKS.items():
        found = re.search(name + r"(?:에는|에|마다)?", text)
        if found is not None:
            return f'{hour:02d}:{minute:02d}', found.span()
    for pattern in CLOCKS:
        found = pattern.search(text)
        if found is None:
            continue
        word = found["hour"]
        hour = NUMBER_WORDS.index(word) + 1 if word in NUMBER_WORDS else int(word)
        groups = found.groupdict()
        minute = 30 if groups.get("thirty") else int(groups.get("minute") or 0)
        half = HALVES.get(found["half"] or daypart, "")
        if found["half"] == "밤" and hour == 12:        # '밤 12시' 는 자정
            hour = 0
        elif half == "pm" and hour < 12:
            hour += 12
        elif half == "am" and hour == 12:
            hour = 0
        if hour == 24:
            hour = 0
        if hour > 23:
            return "", None
        return f'{hour:02d}:{minute:02d}', found.span()
    return "", None


def _without(text:str, span)->str:
    return text if span is None else text[:span[0]] + " " + text[span[1]:]


#----------------------------------------------------------------------
# 말 → 언제
# -in : text = '매일 아침 6시에 프로야구랑 경제 뉴스 보고해줘' -out: When
#----------------------------------------------------------------------
def read_when(text:str)->When:
    rest = " ".join(text.split())
    # 1) 할 수 없는 주기 => 비슷한 것으로 슬쩍 바꾸지 않고 물음
    unsupported = WORKDAYS.search(rest)
    rest = _without(rest, unsupported.span() if unsupported is not None else None)

    # 2) 매월 · 매주 · 매일
    monthly, weekly, daily = MONTHLY.search(rest), WEEKLY.search(rest), DAILY.search(rest)
    found = monthly or weekly or daily
    daypart = (daily["part"] or "") if found is daily and daily is not None else ""
    rest = _without(rest, found.span() if found is not None else None)

    # 3) 시각
    is_timed = found is not None or unsupported is not None
    clock, span = _read_clock(rest, daypart=daypart)
    if clock != "" and (is_timed or re.search(r"(?:에|마다)\s*$", rest[span[0]:span[1]]) is not None):
        is_every_day = found is None and unsupported is None and re.search(r"마다\s*$", rest[span[0]:span[1]]) is not None       # '아침 6시마다' 는 날마다
        rest = _without(rest, span)
    else:
        clock, is_every_day = "", False
    now = NOW.search(rest)
    if now is not None and not is_timed:
        rest = _without(rest, now.span())
    when = When(clock=clock, rest=" ".join(rest.split()).strip(" ,."))

    # 4) 모자란 것
    if unsupported is not None:
        when.question = ASK_UNSUPPORTED
    elif is_every_day:
        when.every = parse_every(f'매일 {clock}')
    elif found is None and now is not None:
        when.is_now = True
    elif found is None:
        when.question = ASK_DAY if clock != "" else ASK_KIND
    elif clock == "":
        when.question = ASK_TIME
    else:
        try:
            if monthly is not None:
                when.every = parse_every(f'매월 {int(monthly["day"])}일 {clock}')
            elif weekly is not None:
                when.every = parse_every(f'{weekly["day"] or weekly["only"] or weekly["short"]} {clock}')
            else:
                when.every = parse_every(f'매일 {clock}')
        except ValueError as e:                         # 매월 31일
            when.question = str(e)
    return when
