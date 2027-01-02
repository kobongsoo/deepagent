#----------------------------------------------------------------------
# "내일 3시에 계약서 다시 보라고 알려줘" 읽기 (DA-052 US7 T034) — 모델에 맡기지 않고 프로그램이 읽는다
# - 미리 알림을 부탁하는 말인지, 언제인지, 무슨 일인지. 되풀이하는 주기는 when.py 가 따로 읽음
# - 날이나 시각이 없거나, 둘로 읽히거나, 이미 지났으면 짐작하지 않고 무엇을 물을지 돌려준다 (US7 2번)
# - 오전 · 오후를 말하지 않으면 1 ~ 6시는 오후, 9 ~ 11시는 오전, 12시는 낮. 7 · 8시는 물음. 어느 쪽이든 확인 카드에 풀어 보임
#--------------------------------------------------------------------------------
# 호출 예시
# order = read_order(text='내일 3시에 계약서 다시 보라고 알려줘', now=now)
# order.at, order.task      # 2027-01-03 15:00 , '계약서 다시 보기'
# read_drop(text='계약서 알림 지워줘', now=now).words     # ['계약서'] (지우라는 말이 아니면 None)
#--------------------------------------------------------------------------------
import re
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta

from .when import NUMBER_WORDS

__all__ = ["MAX_TASK_CHARS", "DropOrder", "Order", "read_drop", "read_order", "say_when", "task_words"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
MAX_TASK_CHARS = 100                            # 할 일 글 (FR-027)
MAX_TEXT_CHARS = 200                            # 이보다 길거나 여러 줄이면 붙여 넣은 글로 봄 => 남의 글 속 부탁으로 만들지 않게 (FR-025)
MAX_DAYS = 366                                  # 이보다 먼 날은 잘못 읽었을 수 있어 물음
DAY_NAMES = "월화수목금토일"

#--- 수 -----------------------------------------------------------------
SINO_NUMBERS = {"오": 5, "십": 10, "십오": 15, "이십": 20, "삼십": 30, "사십": 40, "오십": 50}
NATIVE = "|".join(sorted(NUMBER_WORDS, key=len, reverse=True))
SINO = "|".join(sorted(SINO_NUMBERS, key=len, reverse=True))
START = r"(?<![가-힣\d])"                       # 낱말의 처음 => '필요한 시험' 의 '한 시' 를 시각으로 읽지 않게

#--- 시각 ---------------------------------------------------------------
HALF = r"(?:(?P<half>오전|오후|아침|새벽|저녁|점심|한밤|낮|밤)(?:\s*에)?\s*)?"
TAIL = r"\s*(?:정각)?\s*(?:쯤|경|즈음)?\s*(?:에는|에|으로|로)?"
CLOCK = re.compile(HALF + rf"(?:(?<!\d)(?P<hour>\d{{1,2}})\s*:\s*(?P<minute>[0-5]\d)(?!\d)|(?:(?<!\d)(?P<hour2>\d{{1,2}})|(?:(?<![가-힣\d])|(?<=오전)|(?<=오후))(?P<hour3>{NATIVE}))\s*시(?![간즌장민세대작점기험각절])(?:\s*(?P<minute2>[0-5]?\d)\s*분|\s*(?P<thirty>반)(?![가-힣]*장))?)" + TAIL)
NOON = re.compile(START + r"정오" + TAIL)
HALF_ALONE = re.compile(r"(?:오늘|내일|모레|요일|\d일)(?:에)?\s*(오전|오후)에(?=\s|$)(?!\s*(?:있|열|하는|시작|예정|온|오는|잡힌))")     # '내일 오전에 계약서 보라고 7시에'. '오후 반차니까 11시 반에' 의 오후는 할 일의 것
AFTER = r"\s*(?:뒤|후|있다가?|이따가?)(?:에)?"
SPAN = re.compile(r"(?<!\d)(?<![가-힣](?=[가-힣]))" + rf"(?:(?P<hours>\d{{1,2}}|{NATIVE})\s*시간\s*(?:(?P<minutes>\d{{1,2}})\s*분|(?P<thirty>반))?|(?P<only>\d{{1,3}}|{SINO})\s*분|(?P<halfhour>반)\s*시간)(?:\s*정도|\s*쯤|만)?" + AFTER)

#--- 날 -----------------------------------------------------------------
NEAR_DAYS = {"내일모레": 2, "낼모레": 2, "내일": 1, "낼": 1, "명일": 1, "모레": 2, "글피": 3, "오늘": 0, "금일": 0}
NEAR = re.compile(START + r"(내일\s*모레|낼\s*모레|내일|낼(?=\s|\d|\0)|명일|모레|글피|오늘|금일)(?:은|에)?")
DAY_COUNTS = {"하루": 1, "이틀": 2, "사흘": 3, "나흘": 4, "닷새": 5, "열흘": 10, "보름": 15, "일주일": 7, "한 주": 7, "한주": 7, "이주일": 14, "이주": 14}
LATER_DAYS = re.compile(START + rf"(?:(?P<word>{'|'.join(DAY_COUNTS)})|(?P<days>\d{{1,3}})\s*일|(?P<weeks>\d{{1,2}}|{NATIVE})\s*주일?)\s*(?:뒤|후)(?:에)?")
ISO_DAY = re.compile(r"(?<!\d)(?P<year>20\d\d)\s*[-./]\s*(?P<month>\d{1,2})\s*[-./]\s*(?P<day>\d{1,2})(?!\d)")
FULL_DAY = re.compile(r"(?<!\d)(?:(?P<year>20\d\d)\s*년\s*)?(?P<month>\d{1,2})\s*월\s*(?P<day>\d{1,2})\s*일(?:에)?")
SLASH_DAY = re.compile(r"(?<![\d/])(?P<month>\d{1,2})\s*/\s*(?P<day>\d{1,2})(?![\d/])(?:에)?")
DOT_DAY = re.compile(r"(?<![\d.])(?P<month>\d{1,2})\.\s?(?P<day>\d{1,2})\.?(?=\s*(?:\(|\0))")          # '1.7 16:30' => 시각 바로 앞에 붙은 것만
MONTH_DAY = re.compile(START + r"(?:(?P<which>이번|다음|담)\s*달\s*)?(?P<day>\d{1,2})\s*일(?!\s*(?:뒤|후|간|동안|차|치|전|[가-힣]*분))(?:에)?")
WEEK_DAY = re.compile(START + r"(?:(?P<which>이번|금|다다음|다음|담|차)\s*주\s*(?P<short>[월화수목금토일])(?:요일|욜)?(?=에|\s|$|\d|\()|(?P<day>[월화수목금토일])(?:요일|욜))(?:에)?")
BRACKET_DAY = re.compile(r"\(\s*([월화수목금토일])(?:요일)?\s*\)")
VAGUE_DAY = re.compile(r"주말|월말|연말|월초|내년|며칠|다음\s*주|담\s*주|다음\s*달|담\s*달|다다음|전날|당일|다음\s*날|이튿날|말일|(?<!\d)\d{1,2}\.\d{1,2}(?!\d)")

PASSED_DAY = re.compile(r"(?:어제|그제|그저께|엊그제)\s*\0")          # '어제 3시에' => 시각 바로 앞에 붙은 것만 ('어제 만든 보고서' 는 할 일)

#--- 할 수 없는 것 --------------------------------------------------------
EVERY = re.compile(r"매일|매주|매월|매달|매년|매시|마다|평일|격주|날마다|주중")
BEFORE = re.compile(r"(?:(?P<number>\d+\s*(?:시간|시|분|일|주일?)|반|하루|이틀|사흘|일주일)|회의|미팅|마감|퇴근|출근|점심|식사|수업|발표|시작|가기|하기|되기|끝나기)\s*전(?:에|까지)?(?=\s|$|알|말)")
SHIFTED = re.compile(r"전주|[첫둘셋넷]째\s*주|마지막\s*(?:주|[월화수목금토일]요일)|말고|아니고|사이에?(?=\s|$)|(?:하루|이틀|사흘|나흘|일주일|\d\s*(?:일|주))\s*전")          # 적힌 날짜가 그대로 알릴 날이 아님
EVENT = re.compile(r"(?:끝나|끝난|마치|마친|하고\s*나|시작하|도착하|들어오|퇴근하)[가-힣]*")
UNTIL = re.compile(r"(?:(?:오전|오후|아침|저녁|밤)\s*)?(?:\d{1,2}\s*:\s*\d\d|\d{1,2}\s*시(?:\s*(?:\d{1,2}\s*분|반))?|\d{1,2}\s*월\s*\d{1,2}\s*일|\d{1,2}\s*/\s*\d{1,2}|\d{1,2}\s*일|(?:(?:이번|다음|담)\s*주\s*)?[월화수목금토일]요일|오늘|내일|모레|(?:이번|다음)\s*[주달])\s*까지")

#--- 부탁하는 말 ----------------------------------------------------------
PLEASE = r"(?:\s*(?:줘(?!야|도|서)|주세요|주십시오|주시겠|주시면|주셔|줄래|줄\s*수\s*(?:있)?|주라|주삼|줘라|줬으면|달라|다오|부탁|드려)[가-힣]*)"
SHORT_ALARM = re.compile(r"\s*(?:알림|알람|리마인더|리마인드)(?:\s*(?:좀|설정|등록|추가|예약|부탁))*(?:\s*해)?(?:요)?[\s.!~]*$|^\s*(?:알림|알람|리마인더|리마인드)\s*(?:설정|등록|추가)?\s*[:：]\s*")          # '치과 예약 알림좀' · '리마인더: 안전교육' => 시각이 있을 때만
SAY = re.compile(rf"(?<=라고)\s*(?:좀\s*|꼭\s*)*해{PLEASE}[\s.!~요]*$")           # '챙기라고 해줘' => 시각이 있을 때만
SELF = r"(?:(?:나|저|내|제)(?:한테|에게|게)\s*|좀\s*|꼭\s*|다시\s*|미리\s*|한\s*번\s*|한번\s*)*"
TELL = re.compile(SELF + rf"(?P<verb>알려|말해|얘기해|이야기해|일러|귀띔해){PLEASE}[\s?.!~요ㅎㅋ]*")
ALARM = re.compile(rf"{SELF}(?:(?:알림|알람|리마인더|리마인드|리마인)(?:을|를|으로|로|도)?\s*{SELF}(?:설정|맞춰|맞추어|만들어|걸어|띄워|울려|보내|등록|추가|예약|하나|해)*(?:\s*해)?{PLEASE}|상기\s*시켜{PLEASE}|깨워{PLEASE})[\s?.!~요]*")
FORGET = re.compile(rf"(?:안\s*)?(?:까먹지|잊지|잊어버리지|까먹|잊어버리)\s*(?:않게|않도록|말게|말고|말라고|게)(?:\s*(?:좀\s*)?해{PLEASE})?[\s.!~요]*")
LINKS = re.compile(r"(?P<link>이라고|라고|으라고|다고|자고|냐고|도록|하게|하라|는\s*거|는\s*것|것|거)\s*$")
ORDER_LINKS = ["라고", "으라고", "이라고", "자고", "도록", "하게", "는 거", "는 것"]           # 시각이 없어도 부탁으로 볼 말끝
QUESTIONS = re.compile(r"누가|누구|무엇|무슨|뭐|뭘|어디|언제|몇|얼마|어떤|어떻게|왜|방법|[가-힣]지(?:\s*$|를|도)|뭔|[는은]\s*(?:법|거야)|여부|장소|내용|결과|사람|참석자|담당자|일정|목록|현황|이유|차이|절차|규정|기준|가격|비용|날씨|뜻|의미|요약|정리해|찾아")
PAST_WORDS = re.compile(r"[았었했]던|열린|지난|어제|작년")
OTHERS = re.compile(r"(?<![가-힣])(?!(?:나|저|내|제)(?:한테|에게|게|께))[가-힣]+(?:한테|에게|께)\s*(?:도\s*)?(?:좀\s*|꼭\s*|미리\s*)*$")

OTHER_ORDER = re.compile(r"(?:써|만들어|요약해|작성해|번역해|정리해|찾아|고쳐|바꿔|답장해|검토해|설명해)\s*(?:줘|주세요|주십시오|줄래)")
TALKING_ABOUT = re.compile(r"^['\"’”]?\s*(?:같은|같이|처럼|이?라고|라는|이?란)|\?")          # '내일 3시에 알려줘 같은 거' => 기능을 묻는 말
OTHER_PEOPLE = re.compile(r"(?<![가-힣])(?!(?:나|저|내|제)(?:한테|에게|게|께))[가-힣]+(?:한테|에게|께)(?=\s|\0|$)")

#--- 할 일 글 다듬기 -------------------------------------------------------
STEM_ENDS = "하보내가오리치기키시주쓰끄두우꾸추자나서타비되켜사그세"          # '챙기라고' 처럼 하는 말의 끝 글자 => '챙기기'. 그 밖은 이름씨로 보고 '라고'만 뗌
TIDY_TAIL = re.compile(r"\s*(?:좀|꼭|다시|미리|그때|그거|이거|나|저)$")
DROP = re.compile(r"^(?P<what>.*?)\s*(?:미리\s*)?(?:알림|알람|리마인더)(?:을|를|은|는|도|들)?\s*(?:은|는)?\s*(?:모두|전부|다|좀|이제|하나)?\s*(?:지워|지우|취소|없애|삭제|빼|꺼)[가-힣\s]*[.!~?]*$")
DROP_FILLERS = ["그", "내", "내가", "제가", "나", "저", "좀", "이제", "모두", "전부", "다", "만든", "만들어", "맞춘", "둔", "놓은", "설정한", "걸어", "에", "관련", "대한", "미리"]
PARTICLE = re.compile(r"(?<=[가-힣\w]{2})(?:으로|에서|까지|을|를|은|는|이|가|의|에|도|와|과|로|랑)$")

ASK_BOTH = "언제 알려 드릴까요? 날짜와 시각을 골라 주세요"
ASK_CLOCK = "몇 시에 알려 드릴까요?"
ASK_DAY = "어느 날 알려 드릴까요?"
ASK_TASK = "무엇을 알려 드릴까요?"
ASK_EVERY = "되풀이하는 알림은 아직 만들 수 없습니다. 한 번 알려 드릴 날짜와 시각을 골라 주세요"
ASK_EVENT = "그 일이 언제인지 제가 알 수 없습니다. 알려 드릴 시각을 골라 주세요"
ASK_MANY = "날짜나 시각이 둘 이상이라 어느 것인지 모르겠습니다. 알려 드릴 때를 골라 주세요"
ASK_HALF = "오전인가요, 오후인가요?"
ASK_FAR = "일 년 안의 날짜만 정할 수 있습니다"


@dataclass
class Order:
    is_asked:bool = False                       # 미리 알려 달라는 말인지
    task:str = ""                               # '계약서 다시 보기'
    day:date | None = None                      # 읽은 날 (못 읽었으면 None)
    clock:str = ""                              # '15:00' (못 읽었으면 '')
    at:datetime | None = None                   # 다 정해졌을 때만
    is_today_assumed:bool = False               # 날을 말하지 않아 오늘로 읽음 => 카드에 그렇게 적음
    question:str = ""                           # 물을 말 ('' = 물을 것 없음)
    choices:list[datetime] = field(default_factory=list)            # 눌러서 고를 시각들


@dataclass
class DropOrder:
    words:list[str]                             # 지울 것을 가리키는 낱말들 (비면 고르게 함)
    day:date | None = None
    times:list[time] = field(default_factory=list)


@dataclass
class _Clock:
    times:list[time]                            # 읽을 수 있는 시각들 (오전 · 오후가 헷갈리면 둘, 못 정하면 빈 것)
    span:tuple[int, int]


#----------------------------------------------------------------------
# 시각을 글로 -in : at = 2027-01-03 15:00 -out: '내일(1/3 일) 15:00'
#----------------------------------------------------------------------
def say_when(at:datetime, now:datetime)->str:
    gap = (at.date() - now.date()).days
    near = {0: "오늘", 1: "내일", 2: "모레"}.get(gap, "")
    year = f'{at.year}/' if at.year != now.year else ""
    day = f'{year}{at.month}/{at.day} {DAY_NAMES[at.weekday()]}'
    return f'{near}({day}) {at:%H:%M}' if near else f'{day.rsplit(" ", 1)[0]}({DAY_NAMES[at.weekday()]}) {at:%H:%M}'


# 수를 나타내는 글 → 수
def _number(word:str)->int:
    if word in NUMBER_WORDS:
        return NUMBER_WORDS.index(word) + 1
    if word in SINO_NUMBERS:
        return SINO_NUMBERS[word]
    return int(word)


#----------------------------------------------------------------------
# 읽은 시각이 하루의 언제인지
# -in : hour = 3, half = '오후' 또는 '' , is_exact = '09:30' 처럼 두 자리로 적음
# -out: [time] => 하나면 정해진 것, 둘이면 물을 것, 비면 알 수 없는 것 (밤 12시는 어느 날인지 헷갈림)
#----------------------------------------------------------------------
def _times_of(hour:int, minute:int, half:str, is_exact:bool)->list[time]:
    if hour > 23 or (hour == 0 and half != ""):
        return []
    if hour > 12 or hour == 0 or (is_exact and half == ""):
        return [time(hour, minute)]
    if half in ["오전", "새벽", "아침"]:
        return [] if hour == 12 else [time(hour, minute)]
    if half in ["오후", "점심", "낮"]:
        is_morning = half != "오후" and hour in [9, 10, 11]          # '낮 11시' 는 오전
        return [time(hour if hour == 12 or is_morning else hour + 12, minute)]
    if half in ["저녁", "밤", "한밤"]:
        return [time(hour + 12, minute)] if 5 <= hour <= 11 else []
    if hour == 12 or 9 <= hour <= 11:
        return [time(hour, minute)]
    if hour in [7, 8]:
        return [time(hour, minute), time(hour + 12, minute)]
    return [time(hour + 12, minute)]                    # 1 ~ 6시


def _read_clocks(text:str)->list[_Clock]:
    clocks:list = []
    halves = set(HALF_ALONE.findall(text))
    for found in CLOCK.finditer(text):
        word = found["hour"] or found["hour2"] or found["hour3"]
        minute = 30 if found["thirty"] else int(found["minute"] or found["minute2"] or 0)
        half = found["half"] or (halves.copy().pop() if len(halves) == 1 else "")        # '내일 오전에 계약서 보라고 7시에'
        is_exact = found["hour"] is not None and len(word) == 2 and word.startswith("0")
        clocks.append(_Clock(times=_times_of(hour=_number(word), minute=minute, half=half, is_exact=is_exact), span=found.span()))
    for found in NOON.finditer(text):
        clocks.append(_Clock(times=[time(12, 0)], span=found.span()))
    return sorted(clocks, key=lambda clock: clock.span)


# 그 달의 그 날 (없는 날이면 None)
def _day_of(year:int, month:int, day:int)->date | None:
    try:
        return date(year, month, day)
    except ValueError:
        return None


#----------------------------------------------------------------------
# 글 속의 날들 -out: [(날 또는 None, 자리)] => None 은 날을 말했지만 정할 수 없는 것 (지난 날 · 없는 날 · 오늘과 같은 요일)
#----------------------------------------------------------------------
def _read_days(text:str, today:date)->list[tuple]:
    days:list = []
    rest = text

    # 읽은 자리는 비워 두어 다른 꼴로 다시 읽지 않게 함 (글의 길이는 그대로)
    def take(found, day:date | None):
        nonlocal rest
        days.append((day, found.span()))
        rest = rest[:found.start()] + "\0" * (found.end() - found.start()) + rest[found.end():]

    for found in list(LATER_DAYS.finditer(rest)):
        count = DAY_COUNTS[found["word"]] if found["word"] else int(found["days"]) if found["days"] else _number(found["weeks"]) * 7
        take(found, today + timedelta(days=count))
    for found in list(NEAR.finditer(rest)):
        take(found, today + timedelta(days=NEAR_DAYS[found[1].replace(" ", "")]))
    for pattern in [ISO_DAY, FULL_DAY, SLASH_DAY, DOT_DAY]:
        for found in list(pattern.finditer(rest)):
            year = found.groupdict().get("year")
            day = _day_of(year=int(year or today.year), month=int(found["month"]), day=int(found["day"]))
            if year is None and day is not None and day < today:             # 12월에 '1월 5일' 은 내년. 며칠 전이면 잘못 적은 것일 수 있음
                day = _day_of(year=today.year + 1, month=day.month, day=day.day) if (today - day).days > 180 else None
            if year is None and day is not None and (day - today).days > 300:             # 1월에 '12월 28일' => 며칠 전일 수도 있음
                day = None
            take(found, day)
    for found in list(WEEK_DAY.finditer(rest)):
        index = DAY_NAMES.index(found["short"] or found["day"])
        monday = today - timedelta(days=today.weekday())
        if found["which"] is not None:
            weeks = {"이번": 0, "금": 0, "다다음": 2}.get(found["which"], 1)
            day = monday + timedelta(days=7 * weeks + index)
            day = None if day < today else day
        else:
            gap = (index - today.weekday()) % 7
            day = None if gap == 0 else today + timedelta(days=gap)         # 오늘과 같은 요일 => 오늘인지 다음 주인지 모름
        take(found, day)
    for found in list(MONTH_DAY.finditer(rest)):
        is_next = found["which"] in ["다음", "담"]
        is_passed = found["which"] is None and int(found["day"]) < today.day
        month = today.month + (1 if is_next or is_passed else 0)
        day = _day_of(year=today.year + (month - 1) // 12, month=(month - 1) % 12 + 1, day=int(found["day"]))
        take(found, None if day is not None and day < today else day)
    # '1/5(화)' => 요일이 날짜와 맞는지
    for found in BRACKET_DAY.finditer(rest):
        is_wrong = len(days) > 0 and days[-1][0] is not None and DAY_NAMES[days[-1][0].weekday()] != found[1]
        days.append((None if is_wrong or len(days) == 0 else days[-1][0], found.span()))
    return sorted(days, key=lambda one: one[1])


#######################################################################################################
# 부탁 읽기
#######################################################################################################
#----------------------------------------------------------------------
# 부탁하는 말의 자리 -out: (시작, 끝, 알림이라는 말을 썼는지) 또는 None
#----------------------------------------------------------------------
def _find_request(text:str)->tuple | None:
    alarm = ALARM.search(text)
    if alarm is not None:
        return alarm.start(), alarm.end(), True
    tells = list(TELL.finditer(text))
    forget = FORGET.search(text)
    if len(tells) > 0:
        return tells[-1].start(), tells[-1].end(), forget is not None
    if forget is not None and re.search(PLEASE, forget.group()) is not None:          # '까먹지 않게 해줘'
        return forget.start(), forget.end(), True
    for pattern in [SHORT_ALARM, SAY]:                  # 짧은 말 => 시각이 있을 때만 부탁으로 봄
        short = pattern.search(text)
        if short is not None:
            return short.start(), short.end(), False
    return None


#----------------------------------------------------------------------
# 미리 알려 달라는 말인지 => '회의실 예약 방법 알려줘' 같은 물음과 가림
# -in : before = 부탁하는 말의 앞 글, is_alarm = '알림 · 리마인드 · 깨워' 같은 말을 씀, has_time = 시각이 있음, is_beside = 시각이 바로 앞에 붙음
#----------------------------------------------------------------------
def _is_request(before:str, is_alarm:bool, has_time:bool, has_day:bool, is_beside:bool)->bool:
    if OTHERS.search(before.rstrip()) is not None:      # '3시에 김 부장님한테 알려줘' => 남에게 전하는 것은 할 수 없음
        return False
    link = LINKS.search(before)
    is_command = link is not None and link["link"] == "라고" and before[:link.start()].rstrip()[-1:] in list(STEM_ENDS)          # '잠갔는지 확인하라고' 는 물음이 아님
    is_news = link is not None and (link["link"] == "다고" or (link["link"] in ["라고", "이라고"] and not is_command)) and OTHER_PEOPLE.search(before) is not None        # '팀원들에게 회식 있다고 알려줘'
    if is_news:
        return False
    is_ordered = link is not None and re.search(r"(?:뭐|뭐이|무엇이|어떻게|얼마)라고\s*$|[^가-힣]라고\s*$", before) is None
    is_question = not is_command and QUESTIONS.search(before) is not None
    is_before = any(before[found.end():].strip() == "" for found in BEFORE.finditer(before + " "))         # '회의 10분 전에 알려줘'
    if is_beside or is_before:
        return True
    if is_alarm:
        return not re.search(r"방법|어떻게|규정|절차|[는은]\s*법", before)
    if is_ordered and (has_time or has_day):
        return True
    if is_ordered:
        return any(before.rstrip().endswith(word) for word in ORDER_LINKS) and not is_question
    return has_time and not is_question and PAST_WORDS.search(before) is None


#----------------------------------------------------------------------
# 할 일 글 다듬기 -in : text = '계약서 다시 보라고' -out: '계약서 다시 보기'
#----------------------------------------------------------------------
def _tidy(text:str)->str:
    task = " ".join(text.split()).strip(" ,.·-~!?")
    task = re.sub(r"^(?:에|에는|쯤|있잖아|저기|혹시|그럼|그리고)\s+", "", task)
    for ending, change in [("으라고", "기"), ("이라고", ""), ("라고", None), ("자고", "기"), ("도록", "기"), ("하게", "하기"), ("하라", "하기"), ("는 거", "기"), ("는 것", "기"), ("다고", "다")]:
        if not task.endswith(ending):
            continue
        body = task[:-len(ending)]
        if change is None:
            change = "기" if body != "" and body[-1] in STEM_ENDS else ""
        task = "있음".join([body[:-1], ""]) if ending == "다고" and body.endswith("있") else body + change
        break
    task = TIDY_TAIL.sub("", task)
    task = re.sub(r"(?<=[가-힣\w]{2})(?:을|를)$", "", task).strip(" ,.·-~")
    return task[:MAX_TASK_CHARS]


# 다른 일에 매인 때인지 ('3시 전에', '회의 10분 전에') => '5시에 퇴근 전 메일 확인하라고' 는 5시로 읽음
def _depends_on_event(words:str, start:int, clocks:list[_Clock], is_beside:bool)->bool:
    for found in BEFORE.finditer(words):
        is_last = words[found.end():start].strip(" ,\0") == ""
        if is_last or len(clocks) == 0 or (found["number"] is not None and not is_beside):
            return True
    return False


# 읽은 자리들을 뺀 글
def _without(text:str, spans:list[tuple])->str:
    marks = list(text)
    for start, end in spans:
        marks[start:end] = ["\0"] * (end - start)
    return re.sub(r"\0+", " ", "".join(marks))


#----------------------------------------------------------------------
# 말 → 미리 알림
# -in : text = '내일 3시에 계약서 다시 보라고 알려줘', now = 지금 (시간대가 있는 것)
# -out: Order => is_asked 가 거짓이면 보통 질문. question 이 있으면 등록하지 말고 물을 것
#----------------------------------------------------------------------
def read_order(text:str, now:datetime)->Order:
    line = text.strip()
    if line == "" or "\n" in line or len(line) > MAX_TEXT_CHARS:
        return Order()
    line = " ".join(line.split())
    request = _find_request(line)
    if request is None or DROP.match(line) is not None:
        return Order()
    start, end, is_alarm = request
    if OTHER_ORDER.search(line[end:]) is not None or TALKING_ABOUT.search(line[end:]) is not None:      # "'… 알려주세요' 이 메일에 답장 써줘" => 옮겨 적은 글
        return Order()
    words = line[:start] + "\0" * (end - start) + line[end:]
    for found in list(FORGET.finditer(words)):          # '까먹지 않게' 는 할 일이 아님
        words = words[:found.start()] + "\0" * (found.end() - found.start()) + words[found.end():]

    # 1) '금요일까지 낼 보고서' 의 기한은 알릴 때가 아님 => 읽지 않고 할 일에 남김
    untils = [found.span() for found in UNTIL.finditer(words)]
    read = words
    for first, last in untils:
        read = read[:first] + "\0" * (last - first) + read[last:]

    # 2) 시각과 날
    later = SPAN.search(read)
    if later is not None:
        read = read[:later.start()] + "\0" * (later.end() - later.start()) + read[later.end():]
    clocks = _read_clocks(read)
    unclocked = read                                    # 시각까지 비운 글 => 날만 남음
    for clock in clocks:
        unclocked = unclocked[:clock.span[0]] + "\0" * (clock.span[1] - clock.span[0]) + unclocked[clock.span[1]:]
    days = _read_days(unclocked, today=now.date())
    is_beside = any(words[span_end:start].strip(" ,\0") == "" for span_end in [clock.span[1] for clock in clocks] + ([later.end()] if later is not None else []) if span_end <= start)
    if not _is_request(before=line[:start], is_alarm=is_alarm, has_time=later is not None or len(clocks) > 0, has_day=len(days) > 0, is_beside=is_beside):
        return Order()

    # 3) 할 수 없는 것 => 시각을 지어내지 않고 물음
    order = Order(is_asked=True)
    if EVERY.search(words) is not None:
        order.question = ASK_EVERY
    elif SHIFTED.search(words) is not None:
        order.question = ASK_MANY if len(days) + len(clocks) > 1 else ASK_BOTH
    elif _depends_on_event(words=words, start=start, clocks=clocks, is_beside=is_beside) or (later is not None and EVENT.search(words[:later.start()]) is not None):
        order.question = ASK_EVENT
    if order.question != "":
        order.task = _tidy(_without(words, [(start, end)]))
        return order

    # 4) 지금부터 얼마 뒤
    if later is not None:
        spans = [(start, end), later.span()]
        order.task = _tidy(_without(words, spans))
        if len(clocks) > 0 or any(day != now.date() for day, _ in days):
            order.question = ASK_MANY
            order.task = _tidy(_without(words, [(start, end)]))
            return order
        order.task = _tidy(_without(words, spans + [span for _, span in days]))
        minutes = 30 if later["halfhour"] else _number(later["only"]) if later["only"] else _number(later["hours"]) * 60 + (30 if later["thirty"] else int(later["minutes"] or 0))
        return _settle(order, at=(now + timedelta(minutes=minutes)).replace(second=0, microsecond=0) + timedelta(minutes=1 if now.second > 0 else 0), now=now)

    is_order_end = LINKS.search(line[:start]) is not None
    # 5) 여럿이면 부탁하는 말 바로 앞의 것 ('3시 회의 있다고 2시 50분에 알려줘')
    clock = clocks[0] if len(clocks) == 1 else None
    if len(clocks) > 1:
        beside = [one for one in clocks if one.span[1] <= start and words[one.span[1]:start].strip(" ,\0") == ""]
        # '내일 2시에 4시 회의 안건 정리하라고' => '에' 가 붙은 것 하나
        marked = [one for one in clocks if re.search(r"에는?\s*$", words[one.span[0]:one.span[1]]) is not None] if is_order_end else []
        clock = beside[0] if len(beside) == 1 else marked[0] if len(marked) == 1 else None
    day_spans = days
    if len({day for day, _ in days}) > 1:
        near = [one for one in days if clock is not None and (is_beside or is_order_end) and 0 <= clock.span[0] - one[1][1] and words[one[1][1]:clock.span[0]].strip(" ,\0") == ""]
        day_spans = near[:1]
    if (len(clocks) > 1 and clock is None) or (len(days) > 0 and len(day_spans) == 0):
        order.question = ASK_MANY
        order.task = _tidy(_without(words, [(start, end)]))
        return order
    spans = [(start, end)] + ([clock.span] if clock is not None else []) + [span for _, span in day_spans]
    order.task = _tidy(_without(words, spans))

    # 6) 날과 시각을 맞춤
    is_day_told = len(day_spans) > 0
    order.day = day_spans[0][0] if is_day_told else None
    is_day_unknown = (is_day_told and order.day is None) or (not is_day_told and (len(untils) > 0 or VAGUE_DAY.search(unclocked) is not None or PASSED_DAY.search(unclocked) is not None))
    times = clock.times if clock is not None else []
    if len(times) == 1:
        order.clock = f'{times[0]:%H:%M}'
    if is_day_unknown:
        order.question = ASK_DAY if order.clock != "" else ASK_BOTH
        return order
    if clock is None:
        order.question = ASK_CLOCK if is_day_told else ASK_BOTH
        return order
    if len(times) == 0:
        order.question = ASK_CLOCK
        return order
    order.is_today_assumed = not is_day_told
    return _fit(order, times=times, clock_text=words[clock.span[0]:clock.span[1]], now=now)


#----------------------------------------------------------------------
# 읽은 시각을 날에 맞춤 => 날을 말하지 않았으면 오늘. 지났거나 둘로 읽히면 고르게 함
#----------------------------------------------------------------------
def _fit(order:Order, times:list[time], clock_text:str, now:datetime)->Order:
    day = order.day if order.day is not None else now.date()
    moments = [datetime.combine(day, one, tzinfo=now.tzinfo) for one in times]
    ahead = [moment for moment in moments if moment > now]
    if len(ahead) == 1 and (len(moments) == 1 or day == now.date()):
        is_early = day == now.date() and now.hour < 6 and re.search(r"오전|오후|새벽|:", clock_text) is None       # 새벽에 '3시' 는 곧 올 3시일 수 있음
        if not is_early:
            return _settle(order, at=ahead[0], now=now)
    if len(ahead) > 1:
        order.question = ASK_HALF
        order.choices = ahead
        return order
    # 지났음 => 오늘 저녁이나 내일 가운데 고르게
    evening = [moment + timedelta(hours=12) for moment in moments if moment.hour < 12 and re.search(r"오전|아침|새벽|0\d:", clock_text) is None]
    tomorrow = [moment + timedelta(days=1) for moment in moments]
    order.choices = [moment for moment in sorted(set(ahead + evening + tomorrow)) if moment > now]
    order.question = f'{say_when(moments[-1], now=now)} 은 이미 지났습니다. 언제 알려 드릴까요?' if len(ahead) == 0 else ASK_HALF
    order.day, order.clock = None, ""
    return order


# 다 정해짐 => 할 일이 비었거나 너무 먼 날이면 물음
def _settle(order:Order, at:datetime, now:datetime)->Order:
    order.day, order.clock = at.date(), f'{at:%H:%M}'
    if (at - now).days > MAX_DAYS:
        order.question = ASK_FAR
    elif order.task == "":
        order.question = ASK_TASK
    else:
        order.at = at
    return order


#######################################################################################################
# 지우기
#######################################################################################################
# 글 → 견줄 낱말들 (토씨는 뗌) => '회의' 가 '회의록' 까지 지우지 않게 온 낱말로 견줌
def task_words(text:str)->list[str]:
    words:list = []
    for word in re.split(r"[\s,.·()\[\]]+", text):
        bare = PARTICLE.sub("", word)
        if bare != "":
            words.append(bare)
    return words


#----------------------------------------------------------------------
# 지우라는 말 읽기
# -in : text = '내일 3시 회의 알림 지워줘' -out: DropOrder(words=['회의'], day=내일, times=[15:00]) , 지우라는 말이 아니면 None
#----------------------------------------------------------------------
def read_drop(text:str, now:datetime)->DropOrder | None:
    line = " ".join(text.split())
    found = DROP.match(line) if "\n" not in text.strip() and len(line) <= MAX_TEXT_CHARS else None
    if found is None:
        return None
    what = found["what"]
    clocks = _read_clocks(what)
    for clock in clocks:
        what = what[:clock.span[0]] + "\0" * (clock.span[1] - clock.span[0]) + what[clock.span[1]:]
    days = _read_days(what, today=now.date())
    words = task_words(_without(what, [span for _, span in days]))
    return DropOrder(words=[word for word in words if word not in DROP_FILLERS], day=days[0][0] if len(days) == 1 else None,
                     times=[] if len(clocks) != 1 else clocks[0].times)
