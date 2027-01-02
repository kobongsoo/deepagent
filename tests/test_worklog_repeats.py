#----------------------------------------------------------------------
# 되풀이하는 일 시험 (DA-052 T016 · T032) — 주기 세기, 우연을 가리기, 같은 차례 세 번
#----------------------------------------------------------------------
from datetime import date, datetime, timedelta

import pytest

from da_worklog import Rhythm, SameWork, WorkDraft, WorkStore, due_day, find_repeats, find_rhythm, is_missed_twice, short_name

NOW = datetime(2027, 1, 7, 8, 30).astimezone()                              # 목요일 아침
TODAY = NOW.date()
MONDAYS = [date(2026, 12, 7), date(2026, 12, 14), date(2026, 12, 21), date(2026, 12, 28), date(2027, 1, 4)]


@pytest.fixture
def store(tmp_path):
    return WorkStore(str(tmp_path / "w.sqlite"))


def add(store, day, hour=9, **values)->int:
    values = {"kind": "문서", "state": "done", "request": "주간보고 만들어줘", "recipe": "문서초안작성", "tools": ["search_docs", "create_document"], **values}
    return store.add(WorkDraft(**values), now=datetime(day.year, day.month, day.day, hour, 20).astimezone())


def look(store, judge=None, now=NOW):
    return find_repeats(works=store.find(now=now), same=SameWork(store, judge=judge), now=now)


@pytest.mark.parametrize("days, text", [
    (MONDAYS[2:], "월요일마다"),                                                                     # 세 번
    (MONDAYS[1:3] + [date(2026, 12, 29), date(2027, 1, 4)], "월요일마다"),                            # 네 번 가운데 하루 늦게 한 주
    (MONDAYS[:3] + MONDAYS[4:], "월요일마다"),                                                       # 한 번 빠짐
    (MONDAYS + [date(2026, 12, 17)], "월요일마다"),                                                  # 한 번 딴 날에 더 함
    ([date(2026, 11, 3), date(2026, 12, 3), date(2027, 1, 4)], "매월 3일쯤"),
    ([date(2026, 10, 30), date(2026, 11, 30), date(2026, 12, 31)], "매월 30일쯤"),
    ([date(2026, 12, 30), date(2026, 12, 31), date(2027, 1, 4), date(2027, 1, 5), date(2027, 1, 6)], "평일마다"),       # 쉬는 날 하루 낌
])
def test_rhythm(days, text):
    rhythm = find_rhythm(days, TODAY)
    assert rhythm is not None and rhythm.text() == text


@pytest.mark.parametrize("days", [
    [date(2026, 12, 21), date(2026, 12, 29), date(2027, 1, 4)],              # 세 번뿐인데 요일이 어긋남
    MONDAYS[2:] + [date(2026, 12, 10)],                                     # 세 번뿐인데 그 앞에 딴 날에도 함
    MONDAYS[3:],                                                            # 두 번뿐
    [MONDAYS[0], MONDAYS[2], MONDAYS[4]],                                   # 격주 (빠진 것이 두 번)
    MONDAYS[:3],                                                            # 두 번 이어 빠짐 => 끝난 것
    [date(2027, 1, 4), date(2027, 1, 5), date(2027, 1, 6)],                 # 사흘 이어 고친 문서
    MONDAYS + [date(2026, 12, 9), date(2026, 12, 17), date(2026, 12, 31)],  # 아무 때나 하는 일
    [date(2026, 11, 3), date(2026, 12, 15), date(2027, 1, 4)],
    [date(2027, 1, 11), date(2027, 1, 18), date(2027, 1, 25)],              # 앞날 (시계가 틀어짐)
])
def test_not_rhythm(days):
    assert find_rhythm(days, TODAY) is None


def test_due_day():
    assert due_day(Rhythm(kind="week", weekday=0), TODAY) == date(2027, 1, 11)
    assert due_day(Rhythm(kind="day"), date(2027, 1, 9)) == date(2027, 1, 11)                    # 토요일 → 월요일
    assert due_day(Rhythm(kind="month", day=3), date(2027, 1, 2)) == date(2027, 1, 4)            # 3일이 일요일
    assert due_day(Rhythm(kind="month", day=31), date(2027, 2, 1)) == date(2027, 2, 1)           # 1월 31일(일) → 2월 1일
    assert due_day(Rhythm(kind="month", day=31), date(2027, 2, 2)) == date(2027, 3, 1)           # 2월 말일(일) → 3월 1일


def test_missed_twice():
    weekly = Rhythm(kind="week", weekday=0)
    assert not is_missed_twice(weekly, last=date(2026, 12, 28), today=date(2027, 1, 11))         # 두 번째 제날 당일까지는 알림
    assert is_missed_twice(weekly, last=date(2026, 12, 28), today=date(2027, 1, 12))


def test_found_with_name_and_clock(store):
    for day in MONDAYS[2:]:
        add(store, day)
        add(store, day, hour=14)                                            # 같은 날 여러 번 => 한 번으로
    repeat = look(store)[0]
    assert repeat.title() == "월요일마다 하시는 일: 주간보고" and len(repeat.rhythm.dates) == 3
    assert repeat.tools == ["search_docs", "create_document"]


def test_not_counted(store):
    for number, day in enumerate(MONDAYS[2:]):
        add(store, day, state="rejected", request="송년회 초대장 만들어줘")
        add(store, day, kind="색인", request="", recipe="")
        add(store, day, kind="메일", request="", recipe="메일답장초안")
        add(store, day, request=["한빛재단 제안서 써줘", "노트북 구매 품의서", "체육대회 공지문"][number])      # 월요일마다 다른 문서
    assert look(store) == []


def test_words_differ_a_little(store):
    for day, request in zip(MONDAYS[2:], ["12월 셋째 주 주간보고 만들어줘", "주간보고 작성해줘", "이번 주 주간보고 다시 만들어줘"]):
        add(store, day, request=request)
    assert look(store) == []                                                # '셋째' 때문에 헷갈림 => 모델이 없으면 권하지 않음
    for day in MONDAYS[2:]:
        add(store, day, request="영업 실적 발표자료 만들어줘")
    assert [repeat.title() for repeat in look(store)] == ["월요일마다 하시는 일: 영업 실적 발표자료"]


# 헷갈릴 때만, 그것도 합쳐서 되풀이가 될 때만 모델에 물음. 답이 없으면 권하지 않음
def test_model_only_when_it_matters(store):
    class Judge:
        asked = 0

        def ask(self, first, second):
            self.asked += 1
            return True
    for day, request in zip(MONDAYS[2:], ["사업 타당성 검토서", "사업 타당성 검토 보고서 만들어줘", "사업 타당성 검토서"]):
        add(store, day, request=request)
    assert look(store) == []
    judge = Judge()
    assert len(look(store, judge=judge)) == 1 and judge.asked == 1
    add(store, MONDAYS[4], request="분기 예산 집행 현황 보고서")
    add(store, MONDAYS[4], request="분기 예산 집행 계획서")
    look(store, judge=judge)
    assert judge.asked == 1


def test_screen_recipe_without_words(store):
    for day in MONDAYS[2:]:
        add(store, day, kind="화면 채우기", state="handed", request="", recipe="출장비정산", tools=[])
    repeat = look(store)[0]
    assert short_name(repeat.work) == "출장비정산" and repeat.tools == []


def test_tools_must_be_same_three_times(store):
    for day, tools in zip(MONDAYS[1:], [["create_document"], ["search_docs", "create_document"], ["search_docs", "create_document"], ["search_docs", "create_image", "create_document"]]):
        add(store, day, tools=tools)
    assert look(store)[0].tools == []


#######################################################################################################
# 챙김 카드로 (T018)
#######################################################################################################
from da_app.care_repeat import answer_repeat, note_done
from da_app.care_setup import care_store
from da_app.care_tick import run_tick
from da_app.worklog_setup import WORK_SOURCE, drop_work, work_store
from test_worklog_unfinished import care_config


class Alerts(list):
    def __call__(self, title, text):
        self.append(title)
        return True


def tick(config, now, alerts=None):
    return run_tick(config=config, alert=Alerts() if alerts is None else alerts, now=now, is_scheduled=True, same=SameWork(work_store(config)))


def at(day, hour, minute=5)->datetime:
    return datetime(day.year, day.month, day.day, hour, minute).astimezone()


def repeat_cards(config, states=None)->list[dict]:
    return [card for card in care_store(config).cards(states=states) if card["source"] == WORK_SOURCE and card["key"].startswith(("repeat:", "remind:"))]


@pytest.fixture
def config(tmp_path):
    config = {**care_config(tmp_path), "schedule": {"file": str(tmp_path / "schedules.json"), "output_dir": str(tmp_path / "결과")}}
    store = work_store(config)
    store.turn_on(NOW - timedelta(days=60))
    return config


def test_suggested_in_morning_one_a_day(config):
    store = work_store(config)
    for day in MONDAYS[1:]:
        add(store, day)
        add(store, day, kind="찾기", request="이번 주 연차 쓰는 사람 누구야", recipe="", tools=["search_docs"])
    alerts = Alerts()
    tick(config, at(TODAY, 8, 40), alerts)
    first = repeat_cards(config)
    assert len(first) == 1 and "12/21 · 12/28 · 1/4" in first[0]["reason"] and first[0]["place"] in ["digest", "morning"]
    assert all("되풀이" not in title and "월요일마다" not in title for title in alerts)                  # 바로 띄우지 않음
    tick(config, at(TODAY + timedelta(days=1), 8, 40))                                          # 둘째 날 => 같은 것을 한 번 더
    assert len(repeat_cards(config)) == 1
    tick(config, at(TODAY + timedelta(days=2), 8, 40))                                          # 셋째 날 => 접고 다음 것
    assert [card["title"] for card in repeat_cards(config)] != [first[0]["title"]] and len(repeat_cards(config)) == 1


def test_document_cannot_be_scheduled_and_offers_recipe(config):
    config["recipes"] = {"make": {"enabled": True}}
    for day in MONDAYS[1:]:
        add(work_store(config), day)
    tick(config, at(TODAY, 8, 40))
    card = repeat_cards(config)[0]
    assert card["actions"] == ["remind", "recipe"] and "허락" in card["summary"]
    config["recipes"]["make"]["enabled"] = False                            # [레시피] 탭이 꺼져 있으면 그 단추는 없음
    tick(config, at(TODAY + timedelta(days=1), 8, 40))
    assert repeat_cards(config)[0]["actions"] == ["remind"]


def test_already_scheduled_question_is_not_suggested(config):
    from da_app.schedule import ScheduleStore
    for day in MONDAYS[1:]:
        add(work_store(config), day, kind="찾기", request="이번 주 연차 쓰는 사람 누구야", recipe="")
    ScheduleStore(config["schedule"]["file"]).add(question="이번 주 연차 쓰는 사람 누구야?", every="매주 월 09:00", output_dir="", os_name="launchd")
    tick(config, at(TODAY, 8, 40))
    assert repeat_cards(config) == []


def test_no_is_never_suggested_again(config):
    store = work_store(config)
    for day in MONDAYS[1:]:
        add(store, day)
    tick(config, at(TODAY, 8, 40))
    answer_repeat(store=store, cards=care_store(config), repeat_id=store.repeats()[0]["id"], answer="no", now=NOW)
    for week in range(1, 5):
        add(store, MONDAYS[-1] + timedelta(days=7 * week), request="주간보고 작성해줘")
        tick(config, at(MONDAYS[-1] + timedelta(days=7 * week + 1), 8, 40))
    assert repeat_cards(config) == [] and len(store.repeats()) == 1


# 고른 일만, 제날 오후에 한 번. 했으면 알리지 않음. 두 번 이어 빠지면 그만
def test_remind_on_due_day(config):
    store = work_store(config)
    for day in MONDAYS[1:]:
        add(store, day)
    tick(config, at(TODAY, 8, 40))
    monday = date(2027, 1, 11)
    alerts = Alerts()
    tick(config, at(monday, 16), alerts)
    assert not any("오늘은 아직" in title for title in alerts)                                      # 아직 고르지 않음
    answer_repeat(store=store, cards=care_store(config), repeat_id=store.repeats()[0]["id"], answer="remind", now=at(monday, 16))
    tick(config, at(monday, 15), alerts)
    assert not any("오늘은 아직" in title for title in alerts)
    tick(config, at(monday, 16), alerts)
    tick(config, at(monday, 17), alerts)
    assert sum("오늘은 아직 안 만드셨습니다: 주간보고" in title for title in alerts) == 1
    tick(config, at(monday + timedelta(days=1), 9))                                            # 다음 날 => 지난 말은 닫음
    assert [card for card in repeat_cards(config) if card["key"].startswith("remind:")] == []

    next_monday = monday + timedelta(days=7)
    add(store, next_monday, request="이번 주 주간보고 작성해줘")
    alerts.clear()
    tick(config, at(next_monday, 16), alerts)
    assert not any("오늘은 아직" in title for title in alerts)                                      # 오늘 함
    tick(config, at(next_monday + timedelta(days=7), 16), alerts)
    tick(config, at(next_monday + timedelta(days=14), 16), alerts)
    assert sum("오늘은 아직" in title for title in alerts) == 2
    tick(config, at(next_monday + timedelta(days=21), 16), alerts)
    assert sum("오늘은 아직" in title for title in alerts) == 2 and store.repeats() == []


# 다른 프로그램에서 하고 [끝났어요]만 누른 주는 빠진 것으로 세지 않음
def test_done_elsewhere_keeps_reminding(config):
    store = work_store(config)
    for day in MONDAYS[1:]:
        add(store, day)
    tick(config, at(TODAY, 8, 40))
    repeat_id = store.repeats()[0]["id"]
    answer_repeat(store=store, cards=care_store(config), repeat_id=repeat_id, answer="remind", now=NOW)
    alerts = Alerts()
    for week in range(1, 6):
        tick(config, at(MONDAYS[-1] + timedelta(days=7 * week), 16), alerts)
        note_done(store=store, repeat_id=repeat_id, now=at(MONDAYS[-1] + timedelta(days=7 * week), 17))
    assert sum("오늘은 아직" in title for title in alerts) == 5


def test_dropped_words_leave_repeats_too(config):
    store = work_store(config)
    ids = [add(store, day) for day in MONDAYS[1:]]
    tick(config, at(TODAY, 8, 40))
    assert len(store.repeats()) == 1
    for work_id in ids:
        drop_work(config, work_id)
    assert store.repeats() == [] and repeat_cards(config, states=["new", "seen", "later", "done", "muted"]) == []


def test_zero_turns_off(config):
    config["worklog"]["max_repeats"] = 0
    for day in MONDAYS[1:]:
        add(work_store(config), day)
    tick(config, at(TODAY, 8, 40))
    assert repeat_cards(config) == []
