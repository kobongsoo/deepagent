#----------------------------------------------------------------------
# 주기 글 해석 (DA-011)
# - 받는 모양 세 가지 (cron 식은 받지 않음)
#   매일 18:30 / 월 09:00 (= 매주 월 09:00, 요일은 월화수목금토일) / 매월 1일 08:00 (1~28일)
#
# 호출 예시
# every = parse_every("월 09:00")       # Every(kind='weekly', weekday=0, day=0, hour=9, minute=0)
# latest_due(every, now)               # now 이전의 가장 최근 예정 시각
#----------------------------------------------------------------------
import re
from dataclasses import dataclass
from datetime import datetime, timedelta

__all__ = ["Every", "parse_every", "latest_due", "WEEKDAY_NAMES"]

WEEKDAY_NAMES = "월화수목금토일"              # datetime.weekday() 순서 (월=0)
MAX_MONTH_DAY = 28                           # 모든 달에 있는 날까지만 (29~31일은 달마다 없음)
TIME_PATTERN = r'([01]?\d|2[0-3]):([0-5]\d)'


@dataclass(frozen=True)
class Every:
    kind:str                                  # 'daily' | 'weekly' | 'monthly'
    hour:int
    minute:int
    weekday:int = 0                           # weekly 일 때 (월=0 … 일=6)
    day:int = 0                               # monthly 일 때 (1~28)

    # 사람이 읽는 글 (등록 확인 · 목록에 보임)
    def text(self)->str:
        clock = f'{self.hour:02d}:{self.minute:02d}'
        if self.kind == "daily":
            return f'매일 {clock}'
        if self.kind == "weekly":
            return f'매주 {WEEKDAY_NAMES[self.weekday]} {clock}'
        return f'매월 {self.day}일 {clock}'


#----------------------------------------------------------------------
# 주기 글 → Every
# -in : text = '월 09:00' | '매주 월 09:00' | '매일 18:30' | '매월 1일 08:00'
# -out: Every (모양이 틀리면 ValueError, 사용자에게 보여도 되는 글)
#----------------------------------------------------------------------
def parse_every(text:str)->Every:
    cleaned = " ".join(str(text).split())                # 빈칸 여러 개 → 하나
    daily = re.fullmatch(r'매일 ' + TIME_PATTERN, cleaned)
    weekly = re.fullmatch(r'(?:매주 )?([월화수목금토일])(?:요일)? ' + TIME_PATTERN, cleaned)
    monthly = re.fullmatch(r'매월 (\d{1,2})일 ' + TIME_PATTERN, cleaned)

    #-------------------------------------------------------------------
    if daily:
        return Every(kind="daily", hour=int(daily.group(1)), minute=int(daily.group(2)))
    #-------------------------------------------------------------------
    if weekly:
        weekday = WEEKDAY_NAMES.index(weekly.group(1))
        return Every(kind="weekly", weekday=weekday, hour=int(weekly.group(2)), minute=int(weekly.group(3)))
    #-------------------------------------------------------------------
    if monthly:
        day = int(monthly.group(1))
        if day < 1 or day > MAX_MONTH_DAY:
            raise ValueError(f'매월 며칠은 1~{MAX_MONTH_DAY}일만 됩니다: {text}')
        return Every(kind="monthly", day=day, hour=int(monthly.group(2)), minute=int(monthly.group(3)))
    raise ValueError(f'주기를 알 수 없습니다: {text!r} — "매일 18:30", "월 09:00", "매월 1일 08:00" 처럼 적어 주세요')


#----------------------------------------------------------------------
# now 이전(같은 분 포함)의 가장 최근 예정 시각 => 늦게 깨어난 실행을 건너뛸지 정할 때 씀
# -in : every = parse_every 결과, now = 시간대가 있는 지금 시각
# -out: datetime (now 와 같은 시간대)
#----------------------------------------------------------------------
def latest_due(every:Every, now:datetime)->datetime:
    today_at = now.replace(hour=every.hour, minute=every.minute, second=0, microsecond=0)

    #-------------------------------------------------------------------
    if every.kind == "daily":
        if today_at <= now:
            return today_at
        return today_at - timedelta(days=1)
    #-------------------------------------------------------------------
    if every.kind == "weekly":
        days_back = (now.weekday() - every.weekday) % 7               # 지난 그 요일까지 며칠
        candidate = today_at - timedelta(days=days_back)
        if candidate > now:                                           # 오늘이 그 요일인데 아직 시각 전
            candidate -= timedelta(days=7)
        return candidate
    #-------------------------------------------------------------------
    candidate = today_at.replace(day=every.day)
    if candidate > now:                                               # 이번 달 그날이 아직 안 옴 → 지난달
        first_of_month = today_at.replace(day=1)
        last_month_day = first_of_month - timedelta(days=1)
        candidate = last_month_day.replace(day=every.day)
    return candidate
