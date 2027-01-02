#----------------------------------------------------------------------
# 미리 알림 (DA-052 US7 T034) — 정한 때에 할 일 글을 PC 알림과 카드로 알린다. 일을 대신 하지는 않는다
# - 새 표를 만들지 않음 : 처음부터 '나중에' 로 미뤄 둔 챙김 카드 한 장이고, 약속한 시각(promised)이 적혀 있음 (plan 결정 6)
# - 할 일 글과 시각만 둔다 (FR-027). 장부가 꺼져 있어도 되지만 챙김은 켜져 있어야 함
# - 만드는 길은 사용자가 확인 카드에서 누르는 것 하나뿐 => 모델이 부를 수 있는 도구로는 주지 않음 (FR-025)
#--------------------------------------------------------------------------------
# 호출 예시
# add_reminder(store=store, task='계약서 다시 보기', at=at, now=now)
# found = find_reminders(store=store, drop=read_drop(text='계약서 알림 지워줘', now=now))
#--------------------------------------------------------------------------------
import hashlib
from datetime import datetime, timedelta

from da_care import CardDraft, CareStore

from .remind_words import MAX_DAYS, MAX_TASK_CHARS, DropOrder, say_when, task_words

__all__ = ["REMIND_SOURCE", "add_reminder", "check_moment", "drop_reminder", "find_reminders", "reminders", "told_text", "window_text"]

REMIND_SOURCE = "remind"                        # 카드의 자료 이름
LATE_MINUTES = 5                                # 살피는 간격에 이만큼 더 지났으면 늦은 것 (PC 가 꺼져 있었음)


# 알릴 수 있는 때인지 (안 되면 ValueError)
def check_moment(at:datetime, now:datetime):
    if at <= now:
        raise ValueError(f'{say_when(at, now=now)} 은 이미 지났습니다')
    if at - now > timedelta(days=MAX_DAYS):
        raise ValueError("일 년 안의 날짜만 정할 수 있습니다")


#----------------------------------------------------------------------
# 만들기 -in : task = '계약서 다시 보기' , at = 알릴 때 -out: 카드 번호. 같은 일 · 같은 때면 하나만
#----------------------------------------------------------------------
def add_reminder(store:CareStore, task:str, at:datetime, now:datetime)->int:
    task = " ".join(task.split())
    if task == "":
        raise ValueError("무엇을 알려 드릴지 적어 주세요")
    if len(task) > MAX_TASK_CHARS:
        raise ValueError(f'할 일은 {MAX_TASK_CHARS}자까지 적을 수 있습니다')
    check_moment(at=at, now=now)
    key = hashlib.sha256(f'{at:%Y-%m-%d %H:%M}|{task}'.encode()).hexdigest()[:24]
    draft = CardDraft(source=REMIND_SOURCE, key=key, title=task, level="reply", reason=f'{say_when(at, now=now)} 에 알려 달라고 하셨습니다')
    card_id, _ = store.put_card(draft, now=now)
    store.set_state(card_id=card_id, state="later", until=at, is_promised=True)
    return card_id


# 아직 알리지 않은 것들 (가까운 것부터)
def reminders(store:CareStore)->list[dict]:
    waiting = [card for card in store.cards(states=["later"]) if card["source"] == REMIND_SOURCE]
    return sorted(waiting, key=lambda card: card["until"])


#----------------------------------------------------------------------
# 지우라는 말에 맞는 것 => 말한 낱말이 모두 온 낱말로 들어 있는 것만 ('회의' 는 '회의록' 과 다름)
#----------------------------------------------------------------------
def find_reminders(store:CareStore, drop:DropOrder)->list[dict]:
    found:list = []
    for card in reminders(store):
        at = datetime.fromisoformat(card["until"])
        words = task_words(card["title"])
        has_words = all(word in words for word in drop.words)
        is_day = drop.day is None or at.date() == drop.day
        is_time = len(drop.times) == 0 or at.time().replace(second=0) in drop.times
        if has_words and is_day and is_time:
            found.append(card)
    return found


# 지우기 -out: 지운 카드 (미리 알림이 아니거나 없으면 None)
def drop_reminder(store:CareStore, card_id:int)->dict | None:
    card = store.card(card_id)
    if card is None or card["source"] != REMIND_SOURCE:
        return None
    store.drop_by_key(source=REMIND_SOURCE, key=card["key"])
    return card


# 실제로 뜨는 때 => 늘 떠 있는 프로그램이 없어 살피는 간격만큼 늦을 수 있음 -out: '15:00 ~ 15:10 사이'
def window_text(at:datetime, every_min:int)->str:
    return f'{at:%H:%M} ~ {at + timedelta(minutes=every_min):%H:%M} 사이'


#----------------------------------------------------------------------
# 알릴 때의 글 -in : card = 깨어난 카드 (promised 가 있음) -out: '15:00 에 알려 드리기로 한 일입니다' (늦었으면 늦었다고)
#----------------------------------------------------------------------
def told_text(card:dict, now:datetime, every_min:int)->str:
    promised = datetime.fromisoformat(card["promised"])
    is_late = now - promised > timedelta(minutes=every_min + LATE_MINUTES)
    moment = f'{promised:%H:%M}' if promised.date() == now.date() else say_when(promised, now=now)
    if is_late:
        return f'{moment} 에 알려 드리기로 한 일입니다. PC 가 꺼져 있었거나 자고 있어 늦었습니다'
    return f'{moment} 에 알려 드리기로 한 일입니다'
