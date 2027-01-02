#----------------------------------------------------------------------
# 메일 글에서 날짜 후보 뽑기 (DA-050 FR-011) — 모델이 적은 기한은 이 안에 있을 때만 쓴다
# - 기준은 메일을 받은 날 ('내일' 은 받은 날의 다음 날). 받은 날보다 앞선 날짜는 기한이 아니므로 뺌
#--------------------------------------------------------------------------------
# 호출 예시
# find_dates('1월 8일까지 회신 주세요', base=date(2027, 1, 4))      # {'2027-01-08': '1월 8일까지'}
#--------------------------------------------------------------------------------
import calendar
import re
from datetime import date, timedelta

__all__ = ["find_dates", "find_deadlines"]

WEEKDAYS = "월화수목금토일"
TAIL = r"(?:\s*\([월화수목금토일]\))?(?:\s*(?:까지|이내|전까지|내로|안에|안으로))?"
FULL = re.compile(r"(?<!\d)(20\d\d)\s*[-./년]\s*(\d{1,2})\s*[-./월]\s*(\d{1,2})(?!\d)\s*일?" + TAIL)
MONTH_DAY = re.compile(r"(?<!\d)(\d{1,2})\s*월\s*(\d{1,2})\s*일" + TAIL)
SLASH = re.compile(r"(?<![\d/.-])(\d{1,2})/(\d{1,2})(?![\d/])" + TAIL)
DAY_ONLY = re.compile(r"(?<![\d월.\-/])(?<!월 )(?<!\d )(\d{1,2})일(?:\s*\([월화수목금토일]\))?\s*(?:까지|전까지|오전|오후|내로)")
AFTER_DAYS = re.compile(r"(?<!\d)(\d{1,2})\s*일\s*(?:이내|안에|내에|안으로)")
NEAR_WORDS = [(re.compile(r"(?:오늘|금일)" + TAIL), 0), (re.compile(r"(?:내일(?!\s*모레)|명일|익일)" + TAIL), 1), (re.compile(r"(?:모레|내일모레)" + TAIL), 2)]
WEEK_WORD = re.compile(r"(이번\s*주|금주|다음\s*주|차주|내주)?\s*([월화수목금토일])요일" + TAIL)
MONTH_END = re.compile(r"(?:이번\s*달|이달|금월)\s*말|월말" + TAIL)
NAMED_MONTH_END = re.compile(r"(?<!\d)(\d{1,2})\s*월\s*말" + TAIL)
WEEK_END = re.compile(r"(?:이번\s*주|금주)\s*(?:중|내|안)(?:으로|에)?" + TAIL)
ENGLISH_MONTHS = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"]
ENGLISH = re.compile(r"\b(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s+(\d{1,2})(?:st|nd|rd|th)?\b", re.IGNORECASE)


#----------------------------------------------------------------------
# -in : text = 제목 + 본문, base = 메일을 받은 날
# -out: {'2027-01-08': '1월 8일까지'} (날짜 → 메일에 적힌 말, 가까운 날부터)
#----------------------------------------------------------------------
def find_dates(text:str, base:date)->dict[str, str]:
    found:dict = {}

    def add(year:int, month:int, day:int, words:str):
        try:
            value = date(year, month, day)
        except ValueError:                      # 2월 30일 · 13월 같은 것
            return
        if value >= base:
            found.setdefault(value.isoformat(), " ".join(words.split()))

    # 해를 적지 않은 것 => 이미 지난 지 오래면 내년으로 (12월에 받은 '1월 8일')
    def add_near(month:int, day:int, words:str):
        year = base.year + 1 if month < base.month and base.month - month >= 6 else base.year
        add(year, month, day, words)

    for match in FULL.finditer(text):
        add(int(match[1]), int(match[2]), int(match[3]), match[0])
    text = FULL.sub(" ", text)                  # 해까지 적힌 것은 뺌 => '2026년 12월 1일' 을 올해 12월 1일로 또 세지 않게
    for pattern in [MONTH_DAY, SLASH]:
        for match in pattern.finditer(text):
            add_near(int(match[1]), int(match[2]), match[0])
    for match in ENGLISH.finditer(text):
        add_near(ENGLISH_MONTHS.index(match[1].lower()) + 1, int(match[2]), match[0])
    for match in DAY_ONLY.finditer(text):       # '8일까지' => 이번 달, 지났으면 다음 달
        month_start = base.replace(day=1)
        if int(match[1]) < base.day:
            month_start = (month_start + timedelta(days=32)).replace(day=1)
        add(month_start.year, month_start.month, int(match[1]), match[0])
    for match in AFTER_DAYS.finditer(text):
        later = base + timedelta(days=int(match[1]))
        add(later.year, later.month, later.day, match[0])
    for pattern, days in NEAR_WORDS:
        for match in pattern.finditer(text):
            later = base + timedelta(days=days)
            add(later.year, later.month, later.day, match[0])
    for match in WEEK_WORD.finditer(text):
        wanted = WEEKDAYS.index(match[2])
        head = re.sub(r"\s", "", match[1] or "")
        later = base + timedelta(days=(wanted - base.weekday()) % 7)
        if head != "":                          # 이번 주 · 다음 주 (월요일부터 셈)
            monday = base - timedelta(days=base.weekday())
            later = monday + timedelta(days=wanted + (0 if head in ["이번주", "금주"] else 7))
        add(later.year, later.month, later.day, match[0])
    for match in WEEK_END.finditer(text):
        friday = base - timedelta(days=base.weekday()) + timedelta(days=4)
        add(friday.year, friday.month, friday.day, match[0])
    for match in MONTH_END.finditer(text):
        add(base.year, base.month, calendar.monthrange(base.year, base.month)[1], match[0])
    for match in NAMED_MONTH_END.finditer(text):                    # '2월 말까지'
        month = int(match[1])
        if 1 <= month <= 12:
            year = base.year + 1 if month < base.month else base.year
            add(year, month, calendar.monthrange(year, month)[1], match[0])
    return dict(sorted(found.items()))


# 기한을 뜻하는 말 : 날짜 뒤의 '까지 · 이내', 앞의 'by · 마감'
AFTER_DEADLINE = re.compile(r"^(?:\s*중(?:으로|에)?(?![가-힣])|[^.\n]{0,10}?(?:까지|이내|내로|안에|안으로|전에|마감|기한))")
BEFORE_DEADLINE = re.compile(r"(?:\bby|\bbefore|\buntil|\bdue(?:\s+on)?|\bdeadline(?:\s+is)?|마감(?:일|은|일은)?|기한(?:은)?)\s*:?\s*$", re.IGNORECASE)


#----------------------------------------------------------------------
# 기한으로 쓸 수 있는 날짜만 => '1월 13일에 방문' 같은 행사 날을 모델이 기한으로 고르지 못하게 후보에서 뺌
# -in / -out : find_dates 와 같음
#----------------------------------------------------------------------
def find_deadlines(text:str, base:date)->dict[str, str]:
    flat = " ".join(text.split())
    deadlines:dict = {}
    for day, words in find_dates(text=text, base=base).items():
        start = flat.find(words)
        has_word = AFTER_DEADLINE.search(words) is not None
        if start >= 0:
            has_word = has_word or AFTER_DEADLINE.search(flat[start + len(words):]) is not None or BEFORE_DEADLINE.search(flat[:start]) is not None
            is_period = re.match(r"\s*(?:부터|~)", flat[start + len(words):]) is not None or re.search(r"(?:부터|~)\s*$", flat[:start]) is not None
            has_word = has_word and not is_period               # '11일부터 13일까지' => 휴가 · 행사 기간
        if has_word:
            deadlines[day] = words
    return deadlines
