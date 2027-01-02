#----------------------------------------------------------------------
# 한 주 모음 (DA-052 US5) — 한 주 동안 만든 것 · 남은 일 · 다음 주에 되풀이할 일을 장부에서 셈
# - 모델을 쓰지 않는다. 장부에 적힌 상태와 날짜로만 모은다
# - 모은 글을 따로 저장하지 않고 볼 때마다 새로 센다 => 지운 일이 모음에 남지 않는다
# - 한 주는 월요일부터 일요일까지
#--------------------------------------------------------------------------------
# 호출 예시
# sheet = week_sheet(store=store, day=date(2027, 1, 8), now=now)
# week_title(sheet)         # '이번 주 한 일 (1/4 ~ 1/8) — 문서 4개 · 남은 일 5건'
# print('\n'.join(week_lines(sheet)))
#--------------------------------------------------------------------------------
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

from .repeats import WEEKDAYS, Rhythm, due_day, is_missed_twice, short_name
from .store import MADE_KINDS, WorkStore, open_rule, state_text, work_title

__all__ = ["WeekSheet", "day_name", "left_text", "monday_of", "week_lines", "week_sheet", "week_title"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
DONE_STATES = ["done", "handed", "answered"]            # 그 밖에 한 일로 세는 상태 (멈췄거나 실패한 것은 안 셈)
MAX_LINES = 10                                          # 터미널에서 묶음마다 보이는 줄 수


# 한 주 모음 한 장
@dataclass
class WeekSheet:
    monday:date
    last_day:date                               # 모음에 적는 끝 날 (이번 주면 오늘, 지난 주면 일요일)
    made:list[dict] = field(default_factory=list)           # 만든 것 (새것부터, 같은 파일은 한 번)
    left:list[dict] = field(default_factory=list)           # 남은 일 (새것부터, 앞 주의 것도)
    nexts:list[dict] = field(default_factory=list)          # 다음 주에 되풀이할 일 {'when', 'clock', 'name', 'is_scheduled'}
    others:dict[str, int] = field(default_factory=dict)     # 그 밖에 한 일 {'찾기': 12}
    count:int = 0                               # 이 주에 장부에 적힌 일의 수 (0 이면 모음을 만들지 않음)


# 그 날이 든 주의 월요일
def monday_of(day:date)->date:
    return day - timedelta(days=day.weekday())


# '1/8(금)'
def day_name(day:date)->str:
    return f'{day.month}/{day.day}({WEEKDAYS[day.weekday()]})'


#----------------------------------------------------------------------
# 모으기 -in : day = 보고 싶은 주의 아무 날, now = 지금
# -out: WeekSheet
#----------------------------------------------------------------------
def week_sheet(store:WorkStore, day:date, now:datetime)->WeekSheet:
    monday = monday_of(day)
    sunday = monday + timedelta(days=6)
    sheet = WeekSheet(monday=monday, last_day=max(monday, min(sunday, now.date())))

    # 1) 이 주까지의 일 (새것부터)
    until_week:list = []
    for work in store.find(now=now):
        if _day_of(work) <= sunday:
            until_week.append(work)
    this_week = [work for work in until_week if _day_of(work) >= monday]
    sheet.count = len(this_week)

    # 2) 만든 것 => 같은 파일을 여러 번 고쳤으면 마지막 것만
    seen_names:set = set()
    others:Counter = Counter()
    for work in this_week:
        if work["kind"] in MADE_KINDS:
            name = work["files"][0] if len(work["files"]) > 0 else work["request"]
            is_again = name != "" and name in seen_names
            if work["state"] == "done" and not is_again:
                sheet.made.append(work)
                seen_names.add(name)
        elif work["state"] in DONE_STATES and not work["is_open"]:
            others[work["kind"]] += 1
    sheet.others = dict(others.most_common())

    # 3) 남은 일
    sheet.left = [work for work in until_week if work["is_open"]]

    # 4) 다음 주에 되풀이할 일
    sheet.nexts = _next_week(store=store, monday=monday + timedelta(days=7), today=now.date())
    return sheet


def _day_of(work:dict)->date:
    return datetime.fromisoformat(work["time"]).date()


# 다음 주에 제날이 드는 되풀이 => 싫다고 한 것과 이미 끝난 것은 뺌 -in : monday = 다음 주 월요일
def _next_week(store:WorkStore, monday:date, today:date)->list[dict]:
    found:list = []
    for row in store.repeats():
        if row["answer"] == "no":
            continue
        rhythm = Rhythm(kind=row["rhythm"], weekday=row["weekday"], day=row["day"])
        is_scheduled = row["answer"] == "schedule"
        last = date.fromisoformat(max(row["dates"][-1], store.memo(f'repeat.done.{row["id"]}', "")))
        if not is_scheduled and is_missed_twice(rhythm, last=last, today=today):         # 예약한 것은 장부에 적히지 않으므로 안 한 것으로 보지 않음
            continue
        due = due_day(rhythm, monday)
        if due > monday + timedelta(days=6):
            continue
        when = "평일마다" if rhythm.kind == "day" else day_name(due)
        found.append({"due": due, "when": when, "clock": row["clock"], "name": short_name(row), "is_scheduled": is_scheduled})
    found.sort(key=lambda one: (one["due"], one["clock"]))
    return found


#----------------------------------------------------------------------
# 글로
#----------------------------------------------------------------------
# '이번 주 한 일 (1/4 ~ 1/8) — 문서 4개 · 남은 일 5건' (카드 · PC 알림의 제목 => 한 일의 이름은 넣지 않음)
def week_title(sheet:WeekSheet)->str:
    kinds = Counter(work["kind"] for work in sheet.made)
    parts = [f'{kind} {count}개' for kind, count in kinds.most_common()]
    if len(sheet.left) > 0:
        parts.append(f'남은 일 {len(sheet.left)}건')
    if len(sheet.nexts) > 0:
        parts.append(f'다음 주 {len(sheet.nexts)}건')
    period = f'{sheet.monday.month}/{sheet.monday.day} ~ {sheet.last_day.month}/{sheet.last_day.day}'
    return f'이번 주 한 일 ({period})' + (f' — {" · ".join(parts)}' if len(parts) > 0 else "")


# 남은 일의 상태 => 화면을 넘긴 뒤는 deepagent 가 알 수 없으므로 물음으로만 (FR-017)
def left_text(work:dict)->str:
    return "마무리하셨나요?" if open_rule(work) in ["handed", "shop"] else state_text(work)


# 터미널에 보일 줄들
def week_lines(sheet:WeekSheet)->list[str]:
    made = [f'{day_name(_day_of(work))} [{work["kind"]}] {work_title(work)} — {state_text(work)}' for work in sheet.made]
    left = [f'{day_name(_day_of(work))} [{work["kind"]}] {work_title(work)} — {left_text(work)}' for work in sheet.left]
    nexts = [f'{one["when"]} {one["clock"]}쯤 {one["name"]}' + (" (예약해 둠)" if one["is_scheduled"] else "") for one in sheet.nexts]
    lines = [week_title(sheet)]
    for title, rows in [("만든 것", made), ("남은 일", left), ("다음 주에 되풀이할 일", nexts)]:
        lines += ["", f'{title} ({len(rows)})'] + [f'  {row}' for row in rows[:MAX_LINES]]
        if len(rows) > MAX_LINES:
            lines.append(f'  … 밖에 {len(rows) - MAX_LINES}건')
    if len(sheet.others) > 0:
        lines += ["", "그 밖에: " + " · ".join(f'{kind} {count}번' for kind, count in sheet.others.items())]
    return lines
