#----------------------------------------------------------------------
# 한 주 모음을 챙김 카드로 (DA-052 US5) — 금요일 week_at 뒤 첫 살피기에 한 번 바로 알림
# - 금요일에 PC 가 꺼져 있었으면 그 주 일요일까지 본다. 그 뒤에는 알리지 않는다
# - 그 주에 deepagent 로 한 일이 없으면 만들지 않는다
# - 카드에는 몇 건인지만 적는다. 목록은 화면이 장부에서 그때그때 읽는다
#--------------------------------------------------------------------------------
# 호출 예시
# fresh = WeekWatch(store=store, settings=settings, cards=cards, same=same).look(now=now)
#--------------------------------------------------------------------------------
from datetime import date, datetime

from da_care import CardDraft, CareStore, parse_clock
from da_tool_document.check_marks import count_checks
from da_worklog import WorkStore, find_unfinished, monday_of, week_sheet, week_title

__all__ = ["WeekWatch", "is_week_key", "week_day", "week_key"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
SOURCE = "worklog"                              # worklog_setup.WORK_SOURCE 와 같은 값
FRIDAY = 4
WEEK_MEMO = f'{SOURCE}.week'                    # 마지막으로 모음을 보인 주의 월요일
OPEN_STATES = ["new", "seen", "later"]


# 카드의 열쇠 : 'week:2027-01-04' (그 주의 월요일)
def week_key(monday:date)->str:
    return f'week:{monday.isoformat()}'


def is_week_key(key:str)->bool:
    return key.startswith("week:")


def week_day(key:str)->date:
    return date.fromisoformat(key.removeprefix("week:"))


class WeekWatch:

    # -in : settings = worklog_settings 결과 (week_at = '' 이면 안 보임), same = SameWork
    def __init__(self, store:WorkStore, settings:dict, cards:CareStore, same):
        self.store, self.settings, self.cards, self.same = store, settings, cards, same

    # 지금이 보일 때인지 => 금요일은 정한 시각 뒤, 토 · 일은 금요일에 못 보였을 때
    def _is_time(self, now:datetime)->bool:
        if self.settings["week_at"] == "" or now.weekday() < FRIDAY:
            return False
        return now.weekday() > FRIDAY or now.time() >= parse_clock(self.settings["week_at"])

    #------------------------------------------------------------------
    # 살필 때마다 -out: 지금 알릴 카드들 (없거나 한 장)
    #------------------------------------------------------------------
    def look(self, now:datetime)->list[dict]:
        monday = monday_of(now.date())
        is_shown = self.cards.memo(WEEK_MEMO) == monday.isoformat()
        if not self._is_time(now) or is_shown or self.cards.is_muted(SOURCE, "kind", "week"):
            return []
        # 1) 뒤에 끝낸 일을 '남은 일' 에 넣지 않게 먼저 닫음
        find_unfinished(store=self.store, same=self.same, now=now, count_marks=count_checks)
        # 2) 모으기 => 한 일이 없는 주는 조용히
        sheet = week_sheet(store=self.store, day=monday, now=now)
        if sheet.count == 0:
            return []
        # 3) 지난 주 카드는 닫고 새 카드 한 장
        for card in self.cards.cards(states=OPEN_STATES):
            if card["source"] == SOURCE and is_week_key(card["key"]):
                self.cards.set_state(card_id=card["id"], state="done")
        card_id, _ = self.cards.put_card(CardDraft(source=SOURCE, key=week_key(monday), title=week_title(sheet), level="reply", sender_key="week", reason="금요일마다 한 번 모아 보입니다",
                                                   tags=["한 주 모음"], actions=["week"]), now=now)
        self.cards.set_memo(WEEK_MEMO, monday.isoformat())
        return [self.cards.card(card_id)]
