#----------------------------------------------------------------------
# 바로 알릴지 · 모음에 넣을지 정하기 (DA-050 US2) — 하루 상한 · 밤 시간 · 아침 모음
# - 저장도 화면도 모른다. 값만 받아 정한다
#--------------------------------------------------------------------------------
# 호출 예시
# quiet = parse_quiet('20:00-08:00')
# choose_place(level='reply', now=now, quiet=quiet, alerts_today=3, daily_alerts=8)      # 'now' | 'digest' | 'card'
#--------------------------------------------------------------------------------
import re
from datetime import date, datetime, time, timedelta

__all__ = ["DIGEST_MANY", "choose_place", "is_digest_time", "is_quiet", "next_clock", "parse_clock", "parse_quiet", "sort_digest"]

DIGEST_MANY = 5                                 # 한 번에 이보다 많으면 알림 여러 개 대신 한 장으로 (PC 가 자던 동안 쌓인 것)
SOON_DAYS = 3                                   # 기한이 이 안이면 '가까운 것'
CLOCK_PATTERN = re.compile(r"([01]\d|2[0-3]):([0-5]\d)")


# '08:30' → time(8, 30) (틀리면 ValueError)
def parse_clock(text:str)->time:
    found = CLOCK_PATTERN.fullmatch(str(text).strip())
    if found is None:
        raise ValueError(f'시각은 "08:30" 처럼 적어야 합니다: {text!r}')
    return time(int(found.group(1)), int(found.group(2)))


# '20:00-08:00' → (time(20, 0), time(8, 0)), '' → None (밤 시간을 쓰지 않음)
def parse_quiet(text:str)->tuple[time, time] | None:
    cleaned = str(text).replace(" ", "")
    if cleaned == "":
        return None
    parts = cleaned.split("-")
    if len(parts) != 2:
        raise ValueError(f'밤 시간은 "20:00-08:00" 처럼 적어야 합니다: {text!r}')
    start, end = parse_clock(parts[0]), parse_clock(parts[1])
    if start == end:
        raise ValueError("밤 시간의 시작과 끝이 같습니다. 쓰지 않으려면 비워 두세요")
    return start, end


# 밤 시간인지 (자정을 넘는 것도) -in : clock = 지금의 시:분
def is_quiet(clock:time, quiet:tuple[time, time] | None)->bool:
    if quiet is None:
        return False
    start, end = quiet
    if start < end:
        return start <= clock < end
    return clock >= start or clock < end


#----------------------------------------------------------------------
# 카드 하나를 어디에서 알릴지
# -in : level = 'reply' | 'info' | 'notice', alerts_today = 오늘 띄운 알림 수, daily_alerts = 하루 상한
# -out: 'now' = 바로 PC 알림, 'digest' = 아침 모음, 'card' = 상한에 닿아 카드만
#----------------------------------------------------------------------
def choose_place(level:str, now:datetime, quiet:tuple[time, time] | None, alerts_today:int, daily_alerts:int)->str:
    if level == "info":
        return "digest"
    if is_quiet(clock=now.time(), quiet=quiet):
        return "digest"
    if alerts_today >= daily_alerts:
        return "card"
    return "now"


#----------------------------------------------------------------------
# 모음을 보일 때인지 => 하루 한 번, 정한 시각이 지난 첫 살피기
# - PC 를 저녁에야 켰으면 밤 시간에는 띄우지 않음 (모음 시각 자체를 밤 시간 안에 정했으면 그대로 띄움)
# -in : last_day = 마지막으로 모음을 보인 날 '2027-01-02' ('' = 없음)
#----------------------------------------------------------------------
def is_digest_time(now:datetime, digest_at:time, quiet:tuple[time, time] | None, last_day:str)->bool:
    if last_day == f'{now:%Y-%m-%d}' or now.time() < digest_at:
        return False
    is_late_night = is_quiet(clock=now.time(), quiet=quiet) and not is_quiet(clock=digest_at, quiet=quiet)
    return not is_late_night


# 다음에 그 시각이 오는 때 -in : clock = time(8, 30) -out: datetime (지금과 같은 시간대)
def next_clock(now:datetime, clock:time)->datetime:
    today_at = now.replace(hour=clock.hour, minute=clock.minute, second=0, microsecond=0)
    return today_at if today_at > now else today_at + timedelta(days=1)


#----------------------------------------------------------------------
# 모음의 차례 => 답할 것 → 기한이 가까운 것 → 참고할 것 (US2 4번)
# -in : cards = 카드들, today = 오늘
#----------------------------------------------------------------------
def sort_digest(cards:list[dict], today:date)->list[dict]:
    def order(card:dict)->tuple:
        is_soon = card["due"] != "" and (date.fromisoformat(card["due"]) - today).days <= SOON_DAYS
        group = 0 if card["level"] != "info" else 1 if is_soon else 2
        return group, card["due"] or "9999-12-31", card["id"]
    return sorted(cards, key=order)
