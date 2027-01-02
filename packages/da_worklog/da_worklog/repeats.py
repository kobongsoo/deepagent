#----------------------------------------------------------------------
# 되풀이하는 일 찾기 (DA-052 US3, plan 결정 4) — 날짜로만 정한다. 모델은 두 부탁이 같은 일인지에만 쓴다
# - 매일(쉬는 날 빼고) : 이어진 근무일 5번 이상 · 매주 : 같은 요일 ± 1일 3번 이상 · 매월 : 같은 날짜 ± 3일 3번 이상
# - 네 번 이상 했으면 한 번 빠진 것과 하루 어긋난 것, 다섯 번 이상이면 한 번 딴 날에 더 한 것도 봐준다 (세 번뿐이면 우연이 많음)
# - 같은 날 여러 번은 한 번으로. 두 번 이어 빠졌으면 끝난 것으로 본다
#--------------------------------------------------------------------------------
# 호출 예시
# found = find_repeats(works=store.find(now=now), same=SameWork(store, judge=judge), now=now)
# found[0].title()          # '월요일마다 하시는 일: 주간보고'
#--------------------------------------------------------------------------------
import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

from .same_work import SameWork

__all__ = ["REPEAT_KINDS", "Rhythm", "Repeat", "due_day", "find_repeats", "find_rhythm", "is_missed_twice", "short_name"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
REPEAT_KINDS = ["문서", "그림", "음성", "화면 채우기", "찾기"]           # 메일 · 색인 · 쇼핑 · 메신저는 무엇을 했는지 적지 않아 가릴 수 없음
MIN_DATES = {"day": 5, "week": 3, "month": 3}                        # 매일은 사흘이면 문서 하나를 고치는 중일 수 있어 5번
MIN_FOR_SLIP = 4                                # 이만큼 제날에 했을 때만 한 번 빠짐 · 하루 어긋남을 봐줌
MIN_FOR_STRAY = 5                               # 딴 날에 한 번 더 한 것은 이만큼 했을 때만
SLACK_DAYS = {"week": 1, "month": 3}            # 제날로 보는 폭
LEAD_DAYS = 28                                  # 되풀이가 시작하기 전 이만큼 안에 딴 날에 했는지도 봄
WEEKDAYS = "월화수목금토일"
# 이름 끝에서 떼는 시키는 말 : '주간보고 만들어줘' → '주간보고'
ASKING = re.compile(r"\s*(?:(?:워드|한글|엑셀|파워포인트|음성)(?:\s*파일)?(?:으로|로)\s*)?(?:초안\s*)?(?:(?:좀|다시)\s*)?(?:만들어|작성해|써|그려|정리해|알려|찾아|보여|요약해|저장해)\s*(?:줘|주세요|줄래|봐)\S*\s*[.!?~]*$")


# 되풀이하는 주기
@dataclass
class Rhythm:
    kind:str                                    # 'day' | 'week' | 'month'
    weekday:int = 0                             # week 일 때 (월=0)
    day:int = 0                                 # month 일 때 (1 ~ 31)
    dates:list[date] = field(default_factory=list)          # 제날에 한 날들 (옛것부터)

    # -out: '평일마다' | '월요일마다' | '매월 3일쯤'
    def text(self)->str:
        if self.kind == "day":
            return "평일마다"
        return f'{WEEKDAYS[self.weekday]}요일마다' if self.kind == "week" else f'매월 {self.day}일쯤'


# 되풀이하는 일 하나
@dataclass
class Repeat:
    work:dict                                   # 가장 새 기록 (이름 · 부탁한 말 · 레시피)
    rhythm:Rhythm
    clock:str                                   # 늘 하던 때 '09:20' (가운데 값)
    tools:list[str]                             # 세 번 모두 같던 도구 차례 ([] = 달랐음)

    def title(self)->str:
        return f'{self.rhythm.text()} 하시는 일: {short_name(self.work)}'


# 부르는 이름 -in : work = 장부의 한 줄 -out: '주간보고' | '출장계획서 만들기' (부탁한 말이 없으면 레시피 이름)
def short_name(work:dict)->str:
    text = ASKING.sub("", work["request"]).strip() or work["request"] or work["recipe"] or work["kind"]
    return text if len(text) <= 40 else text[:39].rstrip() + "…"


#######################################################################################################
# 날짜 → 주기
#######################################################################################################
#----------------------------------------------------------------------
# -in : days = 한 날들 (차례 · 겹침 상관없음), today -out: Rhythm | None
#----------------------------------------------------------------------
def find_rhythm(days:list[date], today:date)->Rhythm | None:
    dates = sorted({day for day in days if day <= today})
    for find in [_daily, _weekly, _monthly]:
        rhythm = find(dates, today)
        if rhythm is not None:
            return rhythm
    return None


# 근무일 번호 => 금요일 다음이 월요일. 주말에 한 것은 금요일로 봄
def _workday(day:date)->int:
    week = (day.toordinal() - 1) // 7                   # 월요일에 시작하는 주
    return week * 5 + min(day.weekday(), 4)


# 늘 하던 것인지 => 번호가 이어지는 마지막 묶음만 봄
# -in : beats = {번호: 한 날}, last_beat = 지금의 번호, kind = MIN_DATES 의 이름 -out: 제날에 한 날들 ([] = 되풀이 아님)
def _run(beats:dict[int, date], last_beat:int, kind:str)->list[date]:
    numbers = sorted(beats)
    if len(numbers) == 0 or last_beat - numbers[-1] > 1:                     # 마지막이 한 주기 안이어야 함
        return []
    run = [numbers[-1]]
    skips = 0
    for number in reversed(numbers[:-1]):
        gap = run[-1] - number
        if gap > 2 or (gap == 2 and skips == 1):        # 두 번 이어 빠졌거나, 빠진 것이 두 번째
            break
        skips += gap == 2
        run.append(number)
    needed = max(MIN_DATES[kind], MIN_FOR_SLIP) if skips > 0 else MIN_DATES[kind]
    return [beats[number] for number in reversed(run)] if len(run) >= needed else []


# 딴 날에 한 것이 많으면 되풀이가 아님 (거의 아무 때나 하는 일) -in : lead_days = 묶음이 시작하기 전 이만큼도 봄
def _has_many_strays(strays:list[date], run:list[date], lead_days:int)->bool:
    count = sum(day >= run[0] - timedelta(days=lead_days) for day in strays)
    return count > (1 if len(run) >= MIN_FOR_STRAY else 0)


def _daily(dates:list[date], today:date)->Rhythm | None:
    beats = {_workday(day): day for day in dates}
    run = _run(beats=beats, last_beat=_workday(today), kind="day")
    return Rhythm(kind="day", dates=run) if len(run) > 0 else None


def _weekly(dates:list[date], today:date)->Rhythm | None:
    for weekday, _ in Counter(day.weekday() for day in dates).most_common():
        beats:dict = {}
        strays:list = []
        for day in dates:
            shift = (day.weekday() - weekday + 3) % 7 - 3                   # 제날에서 며칠 떨어졌는지 -3 ~ 3
            week = (day - timedelta(days=shift) - timedelta(days=weekday)).toordinal() // 7
            if abs(shift) > SLACK_DAYS["week"]:
                strays.append(day)
            elif week not in beats or shift == 0:        # 같은 주에 두 번이면 제 요일 것
                beats[week] = day
        last_beat = (today - timedelta(days=weekday)).toordinal() // 7
        run = _run(beats=beats, last_beat=last_beat, kind="week")
        is_exact = all(day.weekday() == weekday for day in run)
        if len(run) < MIN_FOR_SLIP and not is_exact:     # 세 번뿐이면 요일이 똑같아야 함 (우연이 많음)
            continue
        if len(run) > 0 and not _has_many_strays(strays, run, lead_days=LEAD_DAYS):
            return Rhythm(kind="week", weekday=weekday, dates=run)
    return None


def _monthly(dates:list[date], today:date)->Rhythm | None:
    for month_day, _ in Counter(day.day for day in dates).most_common():
        beats:dict = {}
        strays:list = []
        for day in dates:
            month = day.year * 12 + day.month
            # 그 달 · 앞달 · 다음 달의 제날 가운데 가까운 것 (31일과 1일은 하루 차이)
            near, distance = min(((number, abs((day - _month_date(number, month_day)).days)) for number in [month - 1, month, month + 1]), key=lambda pair: pair[1])
            if distance > SLACK_DAYS["month"]:
                strays.append(day)
            else:
                beats.setdefault(near, day)
        this_month = today.year * 12 + today.month
        last_beat = this_month if today >= _month_date(this_month, month_day) else this_month - 1
        if len(beats) > 0:
            last_beat = max(last_beat, max(beats))      # 제날보다 며칠 먼저 한 것
        run = _run(beats=beats, last_beat=last_beat, kind="month")
        if len(run) > 0 and not _has_many_strays(strays, run, lead_days=LEAD_DAYS):
            return Rhythm(kind="month", day=month_day, dates=run)
    return None


# 그 달의 제날 (없는 날이면 말일) -in : number = 해 × 12 + 달
def _month_date(number:int, month_day:int)->date:
    year, month = (number - 1) // 12, (number - 1) % 12 + 1
    last_day = (date(year + month // 12, month % 12 + 1, 1) - timedelta(days=1)).day
    return date(year, month, min(month_day, last_day))


#######################################################################################################
# 제날
#######################################################################################################
# 쉬는 날이면 다음 월요일
def _to_workday(day:date)->date:
    return day + timedelta(days=max(0, 7 - day.weekday())) if day.weekday() >= 5 else day


#----------------------------------------------------------------------
# 그날이나 그 뒤의 첫 제날 -in : start = 이날부터 봄 -out: date (달마다 하는 일의 제날이 주말이면 다음 월요일)
#----------------------------------------------------------------------
def due_day(rhythm:Rhythm, start:date)->date:
    if rhythm.kind == "day":
        return _to_workday(start)
    if rhythm.kind == "week":
        return start + timedelta(days=(rhythm.weekday - start.weekday()) % 7)
    month = start.year * 12 + start.month
    return next(day for day in [_to_workday(_month_date(number, rhythm.day)) for number in [month - 1, month, month + 1]] if day >= start)


# 두 번 이어 빠졌는지 => 알려만 주기를 그만둘 때 (Edge Cases) -in : last = 마지막으로 한 날
def is_missed_twice(rhythm:Rhythm, last:date, today:date)->bool:
    slack = SLACK_DAYS.get(rhythm.kind, 0)
    first = due_day(rhythm, last + timedelta(days=slack + 1))
    second = due_day(rhythm, first + timedelta(days=slack + 1))
    return second < today


#######################################################################################################
# 장부 → 되풀이하는 일
#######################################################################################################
#----------------------------------------------------------------------
# -in : works = 장부의 줄들 (새것부터), same = SameWork -out: [Repeat] 많이 한 것부터
# => 규칙으로 먼저 묶고, 합치면 되풀이가 되는 묶음만 모델에 물음 (묻는 수를 줄이려고). '모름'은 다른 일로 봄
#----------------------------------------------------------------------
def find_repeats(works:list[dict], same:SameWork, now:datetime)->list[Repeat]:
    today = now.date()
    rule_only = SameWork(store=same.store)
    groups:list[list[dict]] = []
    known:dict = {}                                     # 같은 글은 한 번만 견줌
    for work in works:
        is_counted = work["kind"] in REPEAT_KINDS and work["state"] in ["done", "handed"] and (work["request"] != "" or work["kind"] == "화면 채우기")
        if not is_counted:
            continue
        mark = (work["kind"], work["recipe"], work["request"])
        group = known.get(mark)
        if group is None:
            group = next((one for one in groups if rule_only.check(one[0], work)), None)
        if group is None:
            group = []
            groups.append(group)
        group.append(work)
        known[mark] = group

    # 헷갈리는 묶음 합치기
    index = 0
    while index < len(groups):
        for other in groups[index + 1:]:
            if rule_only.check(groups[index][0], other[0]) is not None:
                continue
            days = _days(groups[index] + other)
            if len(days) > max(len(_days(groups[index])), len(_days(other))) and find_rhythm(days, today) is not None and same.check(groups[index][0], other[0]):
                groups[index] = sorted(groups[index] + other, key=lambda work: work["time"], reverse=True)
                groups.remove(other)
        index += 1

    found:list = []
    for group in groups:
        rhythm = find_rhythm(_days(group), today)
        if rhythm is not None:
            found.append(Repeat(work=group[0], rhythm=rhythm, clock=_usual_clock(group), tools=_same_tools(group, rhythm)))
    found.sort(key=lambda repeat: -len(repeat.rhythm.dates))
    return found


def _days(group:list[dict])->list[date]:
    return sorted({datetime.fromisoformat(work["time"]).date() for work in group})


def _usual_clock(group:list[dict])->str:
    minutes = sorted(moment.hour * 60 + moment.minute for moment in [datetime.fromisoformat(work["time"]) for work in group])
    middle = minutes[len(minutes) // 2]
    return f'{middle // 60:02d}:{middle % 60:02d}'


# 제날에 한 마지막 세 번의 도구 차례가 처음부터 끝까지 같을 때만 (plan 결정 7)
def _same_tools(group:list[dict], rhythm:Rhythm)->list[str]:
    chains:list = []
    for day in rhythm.dates[-3:]:
        chains += [work["tools"] for work in group if datetime.fromisoformat(work["time"]).date() == day][:1]
    is_same = len(chains) == 3 and all(chain == chains[0] for chain in chains)
    return chains[0] if is_same and len(chains[0]) >= 2 else []
