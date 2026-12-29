#----------------------------------------------------------------------
# 근무 시간 (DA-036) — "08:00-20:00" · "월-금" 을 읽고, 지금이 근무 시간 밖인지 봄
# - 쉬는 날 표는 config/holidays/<연도>.toml (DA-026 과 같은 형식). 표가 없는 해는 근무 요일만 봄
#
# 호출 예시
# hours = WorkHours(work_hours="08:00-20:00", work_days="월-금", holidays_dir="config/holidays")
# print(hours.is_off(datetime(2027, 2, 8, 10, 0)))      # True (설날 연휴)
#----------------------------------------------------------------------
import os
import re
import tomllib
from datetime import date, datetime

__all__ = ["WorkHours", "DAY_NAMES"]

DAY_NAMES = "월화수목금토일"
HOURS = re.compile(r"(\d{1,2}):(\d{2})\s*[-~]\s*(\d{1,2}):(\d{2})")


# '08:00-20:00' → (480, 1200) 분. 읽을 수 없으면 ValueError
def _read_hours(text:str)->tuple[int, int]:
    matched = HOURS.fullmatch(text.strip())
    if matched is None:
        raise ValueError(f'work_hours 는 "08:00-20:00" 모양이어야 함:{text!r}')
    start_hour, start_minute, end_hour, end_minute = [int(part) for part in matched.groups()]
    start, end = start_hour * 60 + start_minute, end_hour * 60 + end_minute
    is_valid = start_minute < 60 and end_minute < 60 and start < end <= 24 * 60
    if not is_valid:
        raise ValueError(f'work_hours 는 하루 안에서 앞 시각이 더 일러야 함:{text!r}')
    return start, end


# '월-금' · '월,수,금' → {0, 1, 2, 3, 4}. 읽을 수 없으면 ValueError
def _read_days(text:str)->set[int]:
    days:set = set()
    for part in text.split(","):
        names = [name.strip() for name in part.split("-")]
        is_known = len(names) <= 2 and all(len(name) == 1 and name in DAY_NAMES for name in names)
        if not is_known or DAY_NAMES.index(names[0]) > DAY_NAMES.index(names[-1]):
            raise ValueError(f'work_days 는 "월-금" 이나 "월,수,금" 모양이어야 함:{text!r}')
        days.update(range(DAY_NAMES.index(names[0]), DAY_NAMES.index(names[-1]) + 1))
    return days


class WorkHours:

    #------------------------------------------------------------------
    # 클래스 초기화
    # -in : work_hours = '08:00-20:00', work_days = '월-금', holidays_dir = 쉬는 날 표가 있는 폴더 ('' 이면 표를 보지 않음)
    # => 값이 틀리면 ValueError
    #------------------------------------------------------------------
    def __init__(self, work_hours:str, work_days:str="월-금", holidays_dir:str=""):
        self.start_minute, self.end_minute = _read_hours(work_hours)
        self.days = _read_days(work_days)
        self.holidays_dir = holidays_dir
        self.holidays:dict[int, dict] = {}              # 연도 → {날짜: 이름}
        self.text = f'{work_hours.strip()} {work_days.strip()}'

    #------------------------------------------------------------------
    # 한 해의 쉬는 날 -out: {date(2027, 2, 8): '설날 연휴'} (표가 없으면 {}, 읽을 수 없으면 ValueError)
    #------------------------------------------------------------------
    def holidays_of(self, year:int)->dict[date, str]:
        if year in self.holidays:
            return self.holidays[year]
        table:dict = {}
        path = os.path.join(self.holidays_dir, f'{year}.toml')
        if self.holidays_dir != "" and os.path.isfile(path):
            try:
                with open(path, "rb") as f:
                    data = tomllib.load(f)
                table = {date.fromisoformat(day): str(name) for day, name in data["days"].items()}
            except (OSError, ValueError, KeyError, AttributeError):
                raise ValueError(f'holidays_dir 의 휴일 표를 읽을 수 없음:{path}') from None
        self.holidays[year] = table
        return table

    # 근무 시간 밖인지 (끝 시각 20:00 정각부터 밖)
    def is_off(self, now:datetime)->bool:
        minute = now.hour * 60 + now.minute
        if now.weekday() not in self.days or not self.start_minute <= minute < self.end_minute:
            return True
        return now.date() in self.holidays_of(now.year)
