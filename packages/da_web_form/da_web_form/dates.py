#----------------------------------------------------------------------
# 날짜 · 일수 계산 (DA-026 FR-012 · 013) — 모델이 아니라 프로그램이 계산한다
# - 읽지 못하는 말은 None 을 돌려준다 => 부르는 쪽이 사람에게 묻는다
#
# 호출 예시
# start = parse_date('낼부터', today=date(2026, 12, 25))                 # 2026-12-26
# holidays = read_holidays('config/holidays', years=[2026])
# choices = make_periods(start=start, days=3, off_days=holidays.days)    # 달력으로 · 근무일로
#----------------------------------------------------------------------
import os
import re
import tomllib
import unicodedata
from dataclasses import dataclass, field
from datetime import date, timedelta

from .types import RecipeFileError

__all__ = ["Holidays", "Period", "parse_date", "parse_days", "parse_until", "read_holidays", "make_periods", "count_workdays", "format_date", "shown_date"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
WEEKDAYS = "월화수목금토일"
DAY_WORDS = {"오늘": 0, "금일": 0, "내일": 1, "낼": 1, "명일": 1, "모레": 2, "내일모레": 2, "낼모레": 2, "글피": 3}
COUNT_WORDS = {"하루": 1, "이틀": 2, "사흘": 3, "나흘": 4, "닷새": 5, "엿새": 6, "이레": 7, "여드레": 8, "아흐레": 9, "열흘": 10}
MAX_DAYS = 60                           # 이보다 긴 기간은 잘못 읽은 것으로 보고 물음


@dataclass
class Holidays:
    days:dict[date, str] = field(default_factory=dict)       # {날짜: '성탄절'}
    missing_years:list[int] = field(default_factory=list)    # 표가 없는 해


@dataclass
class Period:
    label:str                           # '달력으로' · '근무일로' · ''
    start:date
    end:date
    workdays:int


# 빈칸을 없애고 끝의 '부터' 등을 뗌
def _clean(text:str)->str:
    letters = re.sub(r"\s+", "", unicodedata.normalize("NFKC", text))
    return re.sub(r"(부터|까지|에|날)$", "", letters)


def _make_date(year:int, month:int, day:int)->date | None:
    try:
        return date(year, month, day)
    except ValueError:                                  # 2월 30일
        return None


#----------------------------------------------------------------------
# 날짜 말 → 날짜
# -in : text = '낼부터' · '1월 9일' · '1/9' · '2027-01-09' · '다음 주 월요일', today = 오늘
# -out: date | None = 읽지 못함 (해가 없으면 오늘과 같거나 뒤인 가장 가까운 날)
#----------------------------------------------------------------------
def parse_date(text:str, today:date)->date | None:
    word = _clean(text)
    if word in DAY_WORDS:
        return today + timedelta(days=DAY_WORDS[word])

    # 1) 해까지 적은 날짜
    matched = re.fullmatch(r"(\d{4})(?:년|[-./])(\d{1,2})(?:월|[-./])(\d{1,2})일?\.?", word)
    if matched is not None:
        return _make_date(int(matched.group(1)), int(matched.group(2)), int(matched.group(3)))

    # 2) 월 · 일만 => 지났으면 다음 해. 2월 29일처럼 올해 없는 날은 묻게 둠
    matched = re.fullmatch(r"(\d{1,2})(?:월|[-./])(\d{1,2})일?", word)
    if matched is not None:
        found = _make_date(today.year, int(matched.group(1)), int(matched.group(2)))
        if found is not None and found < today:
            found = _make_date(today.year + 1, int(matched.group(1)), int(matched.group(2)))
        return found

    # 3) 이번 주 · 다음 주 요일 (월요일에 시작)
    matched = re.fullmatch(r"(이번|다음|담)주([월화수목금토일])(?:요일)?", word)
    if matched is not None:
        monday = today - timedelta(days=today.weekday())
        weeks = 0 if matched.group(1) == "이번" else 1
        return monday + timedelta(days=7 * weeks + WEEKDAYS.index(matched.group(2)))
    return None


# '3일간' · '사흘' · '하루만' → 일수 (읽지 못하면 None)
def parse_days(text:str)->int | None:
    word = re.sub(r"\s+", "", unicodedata.normalize("NFKC", text))
    word = re.sub(r"(동안|간|만|짜리)+$", "", word)
    if word in COUNT_WORDS:
        return COUNT_WORDS[word]
    matched = re.fullmatch(r"(\d{1,2})일?", word)
    if matched is not None and 1 <= int(matched.group(1)) <= MAX_DAYS:
        return int(matched.group(1))
    return None


#----------------------------------------------------------------------
# '1월 12일까지' → 끝나는 날 (이 모양이 아니면 None)
# -in : start = 시작일 => '12일까지' 처럼 달이 없으면 시작일의 달, 시작일보다 앞이면 None
#----------------------------------------------------------------------
def parse_until(text:str, start:date, today:date)->date | None:
    word = re.sub(r"\s+", "", unicodedata.normalize("NFKC", text))
    if not word.endswith("까지"):
        return None
    word = word.removesuffix("까지")
    only_day = re.fullmatch(r"(\d{1,2})일", word)
    if only_day is not None:
        end = _make_date(start.year, start.month, int(only_day.group(1)))
    elif word in DAY_WORDS or "주" in word:
        end = parse_date(word, today=today)
    else:
        end = parse_date(word, today=start)             # 해가 없으면 시작일 뒤의 가장 가까운 날
    if end is None or end < start or (end - start).days >= MAX_DAYS:
        return None
    return end


#######################################################################################################
# 쉬는 날
#######################################################################################################
#----------------------------------------------------------------------
# 해마다의 휴일 표 읽기 (없는 해는 missing_years 에, 표가 깨졌으면 RecipeFileError)
# -in : folder = 'config/holidays', years = [2026, 2027]
#----------------------------------------------------------------------
def read_holidays(folder:str, years:list[int])->Holidays:
    result = Holidays()
    for year in sorted(set(years)):
        path = os.path.join(folder, f'{year}.toml')
        if not os.path.isfile(path):
            result.missing_years.append(year)
            continue
        try:
            with open(path, "rb") as f:
                data = tomllib.load(f)
            table = {date.fromisoformat(key): str(name) for key, name in data["days"].items()}
        except (OSError, ValueError, KeyError, AttributeError):
            raise RecipeFileError(f'휴일 표를 읽을 수 없습니다: {path}') from None
        if data.get("year") != year or any(day.year != year for day in table):
            raise RecipeFileError(f'휴일 표에 다른 해가 섞여 있습니다: {path}')
        result.days.update(table)
    return result


def _is_off(day:date, off_days:dict)->bool:
    return day.weekday() >= 5 or day in off_days


# 시작일 ~ 종료일의 근무일 수 (양쪽 날을 넣어 셈)
def count_workdays(start:date, end:date, off_days:dict)->int:
    count = 0
    day = start
    while day <= end:
        if not _is_off(day, off_days):
            count += 1
        day += timedelta(days=1)
    return count


#----------------------------------------------------------------------
# '3일간' 을 세는 방법들
# -out: 쉬는 날이 없으면 하나, 있으면 둘 (달력으로 · 근무일로) => 둘이면 사람이 고름
#----------------------------------------------------------------------
def make_periods(start:date, days:int, off_days:dict)->list[Period]:
    end = start + timedelta(days=days - 1)
    workdays = count_workdays(start=start, end=end, off_days=off_days)
    if workdays == days:
        return [Period(label="", start=start, end=end, workdays=workdays)]
    by_calendar = Period(label="달력으로", start=start, end=end, workdays=workdays)

    # 근무일로 => 쉬는 날을 건너뛰며 days 개를 채움. 시작일이 쉬는 날이면 다음 근무일부터
    picked:list = []
    day = start
    while len(picked) < days:
        if not _is_off(day, off_days):
            picked.append(day)
        day += timedelta(days=1)
    return [by_calendar, Period(label="근무일로", start=picked[0], end=picked[-1], workdays=days)]


#######################################################################################################
# 글로 적기
#######################################################################################################
# (2026-12-28, 'yyyy.mm.dd') → '2026.12.28'
def format_date(day:date, pattern:str)->str:
    return pattern.replace("yyyy", f'{day.year:04d}').replace("mm", f'{day.month:02d}').replace("dd", f'{day.day:02d}')


# 사람에게 보일 때 → '2026-12-28(월)'
def shown_date(day:date)->str:
    return f'{day.isoformat()}({WEEKDAYS[day.weekday()]})'
