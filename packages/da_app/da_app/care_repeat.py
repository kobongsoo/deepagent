#----------------------------------------------------------------------
# 되풀이하는 일을 챙김 카드로 (DA-052 US3) — 권하기 · 제날에 알리기 · 답 적기
# - 권하는 것은 하루 max_repeats 개, 같은 일은 두 번까지. 아침 모음에 넣는다 (FR-012 · FR-013 · FR-015)
# - 제날 알림은 사용자가 [알려만 주기]를 고른 일만, 그날 remind_at 뒤에 한 번
# - 두 번 이어 안 했으면 끝난 것으로 보고 지운다 => 다시 되풀이하면 다시 권함
#--------------------------------------------------------------------------------
# 호출 예시
# watch = RepeatWatch(store=store, settings=settings, cards=cards, same=same, scheduled=[], note_answer=note_answer)
# watch.suggest(now=now);  cards_to_tell = watch.remind(now=now)
# answer_repeat(store=store, cards=cards, repeat_id=3, answer='remind', now=now)
#--------------------------------------------------------------------------------
from datetime import date, datetime

from da_care import CardDraft, CareStore, parse_clock
from da_core import ConfigError
from da_worklog import Rhythm, WorkStore, due_day, find_repeats, is_missed_twice, short_name, word_overlap

__all__ = ["RepeatWatch", "answer_repeat", "note_done", "remind_key", "repeat_key", "rhythm_of", "scheduled_questions"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
MAX_TOLD = 2                                    # 답하지 않아도 이만큼만 권함. 그 뒤에는 [한 일] 목록에만
SAME_QUESTION = 0.9                             # 예약해 둔 질문과 이만큼 겹치면 같은 것
GENERAL_RECIPES = ["", "문서초안작성"]                # 이미 그 일만의 레시피가 있으면 레시피로 만들라고 권하지 않음
DONE_SLACK = {"day": 0, "week": 1, "month": 3}      # 제날보다 이만큼 먼저 했어도 한 것
SOURCE = "worklog"                              # worklog_setup.WORK_SOURCE 와 같은 값


def repeat_key(repeat_id:int)->str:
    return f'repeat:{repeat_id}'


def remind_key(repeat_id:int)->str:
    return f'remind:{repeat_id}'


# 장부의 한 줄 → 주기
def rhythm_of(row:dict)->Rhythm:
    return Rhythm(kind=row["rhythm"], weekday=row["weekday"], day=row["day"], dates=[date.fromisoformat(day) for day in row["dates"]])


# 이미 예약해 둔 질문들 => 읽지 못하면 없는 것으로 (권하는 것이 하나 늘 뿐)
def scheduled_questions(config:dict)->list[str]:
    from .schedule import ScheduleStore
    from .schedule_cli import schedule_settings
    try:
        return [str(item.get("question", "")) for item in ScheduleStore(schedule_settings(config)["file"]).items() if "order" not in item]
    except (ConfigError, OSError, ValueError):
        return []


#----------------------------------------------------------------------
# 사용자의 답 -in : answer = 'remind' | 'schedule' | 'no' | ''(다시 권하기) -out: 있던 것인지
#----------------------------------------------------------------------
def answer_repeat(store:WorkStore, cards:CareStore | None, repeat_id:int, answer:str, now:datetime)->bool:
    from .care_work import note_answer
    if store.repeat(repeat_id) is None:
        return False
    store.answer_repeat(repeat_id, answer)
    if cards is None:
        return True
    card = cards.card_by_key(source=SOURCE, key=repeat_key(repeat_id))
    is_open = card is not None and card["state"] in ["new", "seen", "later"]
    if is_open:
        cards.mark_pressed(card_id=card["id"], now=now)
        cards.set_state(card_id=card["id"], state="done")
        note_answer(cards=cards, rule="repeat", is_wanted=answer != "no", now=now)
    if answer != "remind":
        cards.close_by_key(source=SOURCE, key=remind_key(repeat_id))
    return True


# 제날 알림에 [끝났어요] => 다른 프로그램에서 했어도 그날 한 것으로 셈 (빠진 것으로 잘못 세지 않게)
def note_done(store:WorkStore, repeat_id:int, now:datetime):
    store.set_memo(f'repeat.done.{repeat_id}', f'{now:%Y-%m-%d}')


class RepeatWatch:

    # -in : same = SameWork, scheduled = 예약해 둔 질문들, note_answer = care_work.note_answer
    def __init__(self, store:WorkStore, settings:dict, cards:CareStore, same, scheduled:list[str], note_answer, can_make_recipe:bool=False):
        self.can_make_recipe = can_make_recipe          # [레시피] 탭이 켜져 있는지
        self.store, self.settings, self.cards, self.same, self.scheduled, self.note_answer = store, settings, cards, same, scheduled, note_answer

    #------------------------------------------------------------------
    # 장부를 다시 보고 표를 맞춤 => 답한 것은 답을 그대로 두고, 답하지 않았는데 더는 되풀이가 아닌 것은 지움
    #------------------------------------------------------------------
    def refresh(self, now:datetime)->list[dict]:
        rows = self.store.repeats()
        found_ids:set = set()
        for repeat in find_repeats(works=self.store.find(now=now), same=self.same, now=now):
            row = self._row_of(repeat.work, [one for one in rows if one["id"] not in found_ids])
            values = {"kind": repeat.work["kind"], "recipe": repeat.work["recipe"], "request": repeat.work["request"], "rhythm": repeat.rhythm.kind, "weekday": repeat.rhythm.weekday,
                      "day": repeat.rhythm.day, "clock": repeat.clock, "dates": [day.isoformat() for day in repeat.rhythm.dates], "tools": repeat.tools}
            found_ids.add(self.store.put_repeat(values, repeat_id=None if row is None else row["id"]))
        for row in rows:
            if row["id"] not in found_ids and row["answer"] == "":
                self.store.drop_repeat(row["id"])
                self.cards.close_by_key(source=SOURCE, key=repeat_key(row["id"]))
        return self.store.repeats()

    # 이 일이 표의 어느 줄인지 => 확실한 것 먼저, 없으면 '모름'도 같은 것으로 (싫다고 한 것을 다시 권하지 않게)
    def _row_of(self, work:dict, rows:list[dict])->dict | None:
        answers = [(row, self.same.check({**row, "files": []}, work)) for row in rows]
        for wanted in [True, None]:
            for row, answer in answers:
                if answer is wanted:
                    return row
        return None

    def _is_scheduled(self, row:dict)->bool:
        return row["kind"] == "찾기" and any(word_overlap(row["request"], question) >= SAME_QUESTION for question in self.scheduled)

    #==================================================================
    # 권하기 (하루 한 번) -out: 카드로 만든 수
    #==================================================================
    def suggest(self, now:datetime)->int:
        if self.settings["max_repeats"] == 0:
            return 0
        today = f'{now:%Y-%m-%d}'
        rows = [row for row in self.refresh(now=now) if row["answer"] == "" and not self._is_scheduled(row)]
        self._close_silent(rows, today=today, now=now)
        if self.cards.is_muted(SOURCE, "kind", "repeat"):
            return 0
        left = self.settings["max_repeats"] - sum(today in row["told"] for row in rows)
        made = 0
        rows.sort(key=lambda row: (-len(row["told"]), -len(row["dates"])))       # 한 번 권한 것 먼저 마침
        for row in rows:
            card = self.cards.card_by_key(source=SOURCE, key=repeat_key(row["id"]))
            is_closed = card is not None and card["state"] in ["later", "done", "muted"]
            if made >= left or today in row["told"] or len(row["told"]) >= MAX_TOLD or is_closed:
                continue
            card_id, _ = self.cards.put_card(self._draft(row), now=now)
            self.cards.set_place([card_id], "digest")
            self.store.mark_repeat_told(row["id"], day=today)
            made += 1
        return made

    # 두 번 권했는데 아무것도 누르지 않음 => 접음
    def _close_silent(self, rows:list[dict], today:str, now:datetime):
        for row in rows:
            card = self.cards.card_by_key(source=SOURCE, key=repeat_key(row["id"]))
            is_over = len(row["told"]) >= MAX_TOLD and today not in row["told"]
            if card is None or not is_over or card["state"] not in ["new", "seen"]:
                continue
            self.cards.set_state(card_id=card["id"], state="done")
            if card["pressed"] == "":
                self.note_answer(cards=self.cards, rule="repeat", is_wanted=False, now=now)

    def _draft(self, row:dict)->CardDraft:
        rhythm = rhythm_of(row)
        days = " · ".join(f'{day.month}/{day.day}' for day in rhythm.dates[-3:])
        actions = ["schedule", "remind"] if row["kind"] == "찾기" else ["remind"]
        if self.can_make_recipe and row["kind"] == "문서" and row["tools"] and row["recipe"] in GENERAL_RECIPES:
            actions.append("recipe")
        summary = "" if row["kind"] == "찾기" else "만들거나 올릴 때는 사람이 허락해야 해서 예약으로는 못 합니다. 하시는 날에 알려만 드릴 수 있습니다"
        return CardDraft(source=SOURCE, key=repeat_key(row["id"]), ref=str(row["id"]), title=f'{rhythm.text()} 하시는 일: {short_name(row)}', level="reply", sender_key="repeat",
                         summary=summary, reason=f'{days} 에 하셨습니다', tags=["되풀이"], actions=actions)

    #==================================================================
    # 제날에 알리기 (살필 때마다) -out: 지금 알릴 카드들
    #==================================================================
    def remind(self, now:datetime)->list[dict]:
        today = now.date()
        self._close_old(today=today.isoformat())
        if now.time() < parse_clock(self.settings["remind_at"]):
            return []
        fresh:list = []
        for row in self.store.repeats():
            rhythm = rhythm_of(row)
            if row["answer"] != "remind" or row["reminded"] == today.isoformat():
                continue
            last = self._last_done(row, now=now)
            if is_missed_twice(rhythm, last=last, today=today):
                self.store.drop_repeat(row["id"])
                continue
            is_done = (today - last).days <= DONE_SLACK[rhythm.kind]
            if due_day(rhythm, today) != today or is_done:
                continue
            verb = "만드셨습니다" if row["kind"] in ["문서", "그림", "음성"] else "하셨습니다"
            card_id, _ = self.cards.put_card(CardDraft(source=SOURCE, key=remind_key(row["id"]), ref=str(row["id"]), title=f'오늘은 아직 안 {verb}: {short_name(row)}', level="reply",
                                                       sender_key="remind", reason=f'{rhythm.text()} 하시던 일 · 마지막은 {last.month}/{last.day}', tags=["되풀이"], actions=["start"]), now=now)
            self.store.mark_reminded(row["id"], day=today.isoformat())
            fresh.append(self.cards.card(card_id))
        return fresh

    # 어제까지의 '오늘은 아직' 카드는 닫음 (미뤄 둔 것은 그대로)
    def _close_old(self, today:str):
        for card in self.cards.cards(states=["new", "seen"]):
            if card["source"] == SOURCE and card["key"].startswith("remind:") and card["updated"][:10] < today and card["until"] == "":
                self.cards.set_state(card_id=card["id"], state="done")

    # 마지막으로 한 날 => 말을 조금 바꿔 부탁한 것도 한 것으로 봄 (헛알림을 줄이는 쪽)
    def _last_done(self, row:dict, now:datetime)->date:
        last = max(date.fromisoformat(row["dates"][-1]), date.fromisoformat(self.store.memo(f'repeat.done.{row["id"]}', "2000-01-01")))
        for work in self.store.find(now=now):                            # 새것부터
            day = datetime.fromisoformat(work["time"]).date()
            if day <= last:
                break
            if work["state"] in ["done", "handed"] and day <= now.date() and self.same.check({**row, "files": []}, work) is not False:
                return day
        return last
