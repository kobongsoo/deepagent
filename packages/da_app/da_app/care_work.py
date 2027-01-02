#----------------------------------------------------------------------
# 안 끝난 일을 챙김 카드로 (DA-052 T010 · T031) — 살피기(care_tick)가 하루 한 번 부름
# - 장부에서 규칙으로 찾은 것만. 바로 띄우지 않고 아침 모음에 넣는다 (FR-012)
# - 하루에 max_unfinished 개까지, 같은 일은 규칙마다 정한 횟수까지 (FR-013 · FR-015)
# - 같은 종류를 이어서 세 번 싫다고 하거나 세 번 그냥 접히면 그 종류를 멈추고 한 번 알린다 (FR-024)
#--------------------------------------------------------------------------------
# 호출 예시
# work = WorkWatch.open(config=config, cards=store, is_forced=False)          # 꺼져 있으면 None
# made = work.look(now=now)
#--------------------------------------------------------------------------------
import os
import shutil
from datetime import datetime

from da_care import CardDraft, CareStore, parse_clock
from da_tool_document.check_marks import count_checks
from da_worklog import RULE_LABELS, Unfinished, WorkStore, find_unfinished

from .care_repeat import RepeatWatch, scheduled_questions
from .care_week import WeekWatch
from .worklog_setup import WORK_SOURCE, make_same_work, work_key, worklog_settings

__all__ = ["MAX_NO", "WorkWatch", "note_answer"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
MAX_NO = 3                                      # 이만큼 이어서 싫다고 하면 그 종류를 멈춤
OPEN_STATES = ["new", "seen", "later"]


#----------------------------------------------------------------------
# 카드에 한 답을 세기 -in : rule = RULE_LABELS 의 이름, is_wanted = 쓸모 있었는지 (이어서 하기 · 열기 · 나중에 · 끝났어요)
# -out: 이번에 그 종류를 멈췄는지 => 멈추는 쪽으로만 씀. 눌렀다고 알림을 늘리지 않음
#----------------------------------------------------------------------
def note_answer(cards:CareStore, rule:str, is_wanted:bool, now:datetime)->bool:
    name = f'{WORK_SOURCE}.no.{rule}'
    if is_wanted:
        cards.set_memo(name, 0)
        return False
    count = cards.memo(name, 0) + 1
    cards.set_memo(name, count)
    if count < MAX_NO:
        return False
    stop_rule(cards=cards, rule=rule, now=now)
    label = RULE_LABELS[rule]
    card_id, _ = cards.put_card(CardDraft(source=WORK_SOURCE, key=f'stopped:{rule}', title=f"'{label}' 알림을 멈췄습니다", level="notice", sender="deepagent",
                             summary="이어서 세 번 쓰지 않으셔서 이 종류는 더 알리지 않습니다. [정한 것]에서 되돌릴 수 있습니다", reason="필요 없는 알림을 줄이려고"), now=now)
    cards.set_place([card_id], "digest")
    return True


# 그 종류를 그만 알리기 => 열린 카드도 닫음
def stop_rule(cards:CareStore, rule:str, now:datetime):
    cards.set_memo(f'{WORK_SOURCE}.no.{rule}', 0)
    cards.add_mute(source=WORK_SOURCE, kind="kind", value=rule, label=f'{RULE_LABELS[rule]} 알림', now=now)
    for card in cards.cards():
        if card["source"] == WORK_SOURCE and card["sender_key"] == rule:
            cards.set_state(card_id=card["id"], state="muted")


class WorkWatch:

    # -option : scheduled = 이미 예약해 둔 질문들 (다시 권하지 않음)
    # -in : settings = worklog_settings 결과, same = SameWork, is_forced = 살피는 시각이 아니어도 봄 ([지금 살펴보기])
    def __init__(self, store:WorkStore, settings:dict, cards:CareStore, same, is_forced:bool, scheduled:list[str] | None=None, can_make_recipe:bool=False):
        self.store, self.settings, self.cards, self.same, self.is_forced = store, settings, cards, same, is_forced
        self.repeat = RepeatWatch(store=store, settings=settings, cards=cards, same=same, scheduled=scheduled or [], note_answer=note_answer, can_make_recipe=can_make_recipe)
        self.week = WeekWatch(store=store, settings=settings, cards=cards, same=same)          # 한 주 모음 (US5)
        self.repeats_made = 0                           # 이번에 권한 되풀이 수

    #------------------------------------------------------------------
    # 장부가 켜져 있고 허락을 받았을 때만 만듦
    # -option : same = 시험에서 바꿔 넣음, copy_folder = 미리 보기에서 장부의 사본을 둘 폴더
    #------------------------------------------------------------------
    @classmethod
    def open(cls, config:dict, cards:CareStore, is_forced:bool, same=None, copy_folder:str=""):
        settings = worklog_settings(config)
        store = WorkStore(settings["file"])
        if not settings["enabled"] or not store.is_on():
            return None
        if copy_folder != "":
            copied = WorkStore(os.path.join(copy_folder, "worklog.sqlite"))
            shutil.copyfile(store.path, copied.path)
            os.chmod(copied.path, 0o600)
            store = copied
        return cls(store=store, settings=settings, cards=cards, same=same or make_same_work(config=config, store=store), is_forced=is_forced, scheduled=scheduled_questions(config),
                   can_make_recipe=config.get("recipes", {}).get("make", {}).get("enabled") is True)

    #------------------------------------------------------------------
    # 살피기 -out: 새로 만든 카드 수
    #------------------------------------------------------------------
    def look(self, now:datetime)->int:
        today = f'{now:%Y-%m-%d}'
        is_due = now.time() >= parse_clock(self.settings["check_at"]) and self.cards.memo(f'{WORK_SOURCE}.checked_day') != today
        if not is_due and not self.is_forced:
            return 0
        if is_due:
            self.cards.set_memo(f'{WORK_SOURCE}.checked_day', today)
        self.store.purge(now=now, keep_days=self.settings["keep_days"])

        # 1) 안 끝난 일 찾기 (뒤에 끝낸 일은 여기서 닫힘)
        found, _ = find_unfinished(store=self.store, same=self.same, now=now, count_marks=count_checks)
        self._close_finished(found_ids={one.work["id"] for one in found}, now=now)

        # 2) 하루 상한 안에서 카드로
        told_today = sum(today in one.work["told"] for one in found)
        made = 0
        for one in found:
            is_told = today in one.work["told"]
            if not is_told and told_today >= self.settings["max_unfinished"]:
                continue
            if self.cards.is_muted(WORK_SOURCE, "kind", one.rule):
                continue
            card = self.cards.card_by_key(source=WORK_SOURCE, key=work_key(one.work["id"]))
            is_waiting = card is not None and (card["state"] in ["later", "done", "muted"] or is_told)      # 미뤘거나 닫은 카드를 다시 열지 않음
            if is_waiting:
                continue
            self._put(one, now=now)
            self.store.mark_told(one.work["id"], day=today)
            told_today += 1
            made += 1

        # 3) 되풀이하는 일 권하기 (US3)
        self.repeats_made = self.repeat.suggest(now=now)
        return made

    # 살필 때마다 : [알려만 주기]를 고른 일을 제날에 아직 안 했으면 -out: 지금 알릴 카드들
    def remind(self, now:datetime)->list[dict]:
        return self.repeat.remind(now=now)

    # 금요일 오후의 한 주 모음 (US5) -out: 지금 알릴 카드들
    def gather_week(self, now:datetime)->list[dict]:
        return self.week.look(now=now)

    def _put(self, one:Unfinished, now:datetime):
        work = one.work
        can_resume = work["request"] != "" or len(work["files"]) > 0
        card_id, _ = self.cards.put_card(CardDraft(source=WORK_SOURCE, key=work_key(work["id"]), ref=str(work["id"]), title=one.title[:200], level="reply", sender_key=one.rule,
                                                   summary=work["request"], reason=one.reason, tags=["하던 일"], actions=["resume"] if can_resume else []), now=now)
        self.cards.set_place([card_id], "digest")

    # 끝난 일의 카드는 닫고, 다 알렸는데 아무것도 누르지 않은 카드는 접음
    def _close_finished(self, found_ids:set, now:datetime):
        for card in self.cards.cards(states=OPEN_STATES):
            if card["source"] != WORK_SOURCE or not card["key"].startswith("work:"):
                continue
            work_id = int(card["ref"])
            work = self.store.get(work_id)
            if work is None or not work["is_open"]:
                self.cards.set_state(card_id=card["id"], state="done")
            elif work_id not in found_ids and card["state"] != "later":           # 알릴 횟수를 다 씀 => [한 일] 목록에만 남음
                self.cards.set_state(card_id=card["id"], state="done")
                if card["pressed"] == "":
                    note_answer(cards=self.cards, rule=card["sender_key"], is_wanted=False, now=now)
