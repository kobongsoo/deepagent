#----------------------------------------------------------------------
# 한 주 모음 시험 (DA-052 US5 T021) — 모으기 · 금요일 카드 · 웹 · 터미널
#----------------------------------------------------------------------
import argparse
from datetime import date, datetime, timedelta

import pytest

from da_app.care_setup import care_store
from da_app.care_tick import run_tick
from da_app.care_work import stop_rule
from da_app.care_week import week_key
from da_app.worklog_cli import run_work
from da_app.worklog_setup import drop_work, work_store, worklog_settings
from da_core import ConfigError
from da_worklog import SameWork, WorkDraft, WorkStore, week_lines, week_sheet, week_title
from test_worklog_unfinished import NoMail, care_config, work_cards
from test_worklog_web import WorkSite, work_config

FRIDAY = datetime(2027, 1, 8, 16, 40).astimezone()
REPEAT = {"kind": "문서", "recipe": "문서초안작성", "request": "주간보고 만들어줘", "rhythm": "week", "weekday": 0, "day": 0, "clock": "09:20",
          "dates": ["2026-12-21", "2026-12-28", "2027-01-04"], "tools": []}


def add(store, day, hour=10, **values)->int:
    return store.add(WorkDraft(**{"kind": "문서", "state": "done", "request": "안내문 써줘", **values}), now=datetime(2027, 1, day, hour).astimezone())


def sheet_of(store, now=FRIDAY, day=None):
    return week_sheet(store=store, day=day or now.date(), now=now)


@pytest.fixture
def store(tmp_path):
    return WorkStore(str(tmp_path / "w.sqlite"))


#==============================================================
# 모으기
#==============================================================
def test_sheet(store):
    add(store, 2, files=["/a/지난주.docx"])                                    # 지난 주 토요일
    add(store, 2, state="rejected", request="지난 주에 만들다 만 공지")          # 앞 주의 남은 일도 보임
    add(store, 4, files=["/a/계획.docx"], open_marks=2)
    add(store, 5, files=["/a/계획.docx"])                                      # 같은 파일을 다시 => 한 번만
    add(store, 6, kind="그림", files=["/a/포스터.png"])
    add(store, 6, state="stopped", request="그만둔 것")
    add(store, 7, state="rejected", request="교육 안내문")
    for day in [4, 5, 6]:
        add(store, day, kind="찾기", request="숙박비")
    add(store, 6, kind="메일", request="", recipe="메일답장초안")
    sheet = sheet_of(store)
    assert [work["files"][0] for work in sheet.made] == ["/a/포스터.png", "/a/계획.docx"] and sheet.made[1]["open_marks"] == 0
    assert [work["request"] for work in sheet.left] == ["교육 안내문", "안내문 써줘", "지난 주에 만들다 만 공지"]
    assert sheet.others == {"찾기": 3, "메일": 1}
    assert week_title(sheet) == "이번 주 한 일 (1/4 ~ 1/8) — 그림 1개 · 문서 1개 · 남은 일 3건"
    add(store, 7, kind="화면 채우기", state="handed", request="연차 신청해줘")
    assert any("연차 신청해줘 — 마무리하셨나요?" in line for line in week_lines(sheet_of(store)))          # 넘긴 뒤는 모르므로 묻기만 (FR-017)
    assert "그 밖에: 찾기 3번 · 메일 1번" in week_lines(sheet)


def test_empty_week(store):
    add(store, 2)
    assert sheet_of(store).count == 0 and week_title(sheet_of(store)) == "이번 주 한 일 (1/4 ~ 1/8)"
    assert sheet_of(store, day=date(2027, 1, 1)).count == 1                   # 지난 주를 봄


def test_next_week(store):
    def put(answer="", **values):
        repeat_id = store.put_repeat({**REPEAT, **values})
        store.answer_repeat(repeat_id, answer)
        return repeat_id
    put()
    put(request="연차 쓰는 사람 알려줘", kind="찾기", weekday=1, answer="schedule", dates=["2026-12-01"])         # 예약한 것은 장부에 안 적혀도 보임
    put(request="싫다고 한 것", answer="no")
    put(request="끝난 것", dates=["2026-12-07"])
    put(request="월간 실적", rhythm="month", day=25, dates=["2026-12-24"])                                       # 다음 주가 아님
    put(request="월간 결산", rhythm="month", day=16, dates=["2026-12-16"])                                       # 16일이 토요일 => 18일이라 다음 주가 아님
    put(request="출근 기록", rhythm="day", dates=["2027-01-08"], clock="08:50")
    found = [(one["when"], one["name"], one["is_scheduled"]) for one in sheet_of(store).nexts]
    assert found == [("평일마다", "출근 기록", False), ("1/11(월)", "주간보고", False), ("1/12(화)", "연차 쓰는 사람", True)]


#==============================================================
# 금요일 카드
#==============================================================
def tick(config, now):
    alerts:list = []
    report = run_tick(config=config, is_scheduled=True, alert=lambda title, text: alerts.append(title) or True, now=now, judge=NoMail(), same=SameWork(work_store(config)))
    return report, [title for title in alerts if title.startswith("이번 주")]


def week_cards(config, states=None)->list[dict]:
    return [card for card in work_cards(config, states=states) if card["key"].startswith("week:")]


def test_friday_once(tmp_path):
    config = care_config(tmp_path)
    add(work_store(config), 6, files=["/a/계획.docx"])
    for now in [FRIDAY - timedelta(days=1), FRIDAY.replace(hour=16, minute=20)]:                     # 목요일 · 금요일 정한 시각 앞
        assert tick(config, now)[0].weeks == 0
    report, alerts = tick(config, FRIDAY)
    assert report.weeks == 1 and alerts == ["이번 주 한 일 (1/4 ~ 1/8) — 문서 1개"] and report.text().startswith("한 주 모음")
    for hours in [1, 20]:                                                                          # 그날 · 토요일
        assert tick(config, FRIDAY + timedelta(hours=hours))[0].weeks == 0
    assert [card["key"] for card in week_cards(config)] == [week_key(date(2027, 1, 4))]


def test_saturday_when_friday_was_off(tmp_path):
    config = care_config(tmp_path)
    add(work_store(config), 6)
    assert tick(config, FRIDAY + timedelta(days=1, hours=-5))[0].weeks == 1
    config2 = care_config(tmp_path / "b")
    add(work_store(config2), 6)
    assert tick(config2, FRIDAY + timedelta(days=3))[0].weeks == 0                                 # 월요일에는 지난 주 것을 알리지 않음


def test_quiet_week_and_off(tmp_path):
    config = care_config(tmp_path)
    assert tick(config, FRIDAY)[0].weeks == 0                                                      # 한 일이 없음
    add(work_store(config), 6)
    config["worklog"]["week_at"] = ""
    assert tick(config, FRIDAY)[0].weeks == 0
    config["worklog"]["week_at"] = "16:30"
    stop_rule(cards=care_store(config), rule="week", now=FRIDAY)
    assert tick(config, FRIDAY)[0].weeks == 0
    assert [mute["label"] for mute in care_store(config).mutes()] == ["한 주 모음 알림"]


def test_next_week_closes_last(tmp_path):
    config = care_config(tmp_path)
    add(work_store(config), 6)
    add(work_store(config), 13)
    tick(config, FRIDAY)
    tick(config, FRIDAY + timedelta(days=7))
    assert [card["key"] for card in week_cards(config, states=["new"])] == [week_key(date(2027, 1, 11))]


def test_finished_work_is_not_left(tmp_path):
    config = care_config(tmp_path)
    store = work_store(config)
    add(store, 6, state="rejected", request="부산 출장 계획서 만들어줘")
    add(store, 8, hour=15, request="부산 출장 계획서 만들어줘")
    care_store(config).set_memo("worklog.checked_day", "2027-01-08")                               # 아침에 이미 살핀 뒤에 끝냄
    assert tick(config, FRIDAY)[1] == ["이번 주 한 일 (1/4 ~ 1/8) — 문서 1개"]


def test_wrong_time():
    with pytest.raises(ConfigError, match="week_at"):
        worklog_settings({"worklog": {"week_at": "오후 네 시"}})


def test_cli(tmp_path, capsys):
    config = care_config(tmp_path)
    work_store(config).add(WorkDraft(kind="문서", state="done", request="안내문 써줘"), now=datetime.now().astimezone())
    assert run_work(config=config, args=argparse.Namespace(work_command="week"), read_yes=None) == 0
    assert "만든 것 (1)" in capsys.readouterr().out


#==============================================================
# 웹
#==============================================================
@pytest.mark.asyncio
async def test_web_card_follows_ledger(tmp_path):
    config = work_config(tmp_path, week_at="16:30")
    async with WorkSite(config) as site:
        assert (await site.post("/practice/clock", {"to": "friday"})).status_code == 200
        assert (await site.post("/practice/work")).status_code == 200
        card = next(card for card in (await site.look())["cards"] if card["week"])
        names = [work["files"][0]["name"] for work in card["week"]["made"]]
        assert "부산출장계획서.md" in names and len(card["week"]["left"]) == 5 and "찾기" in card["week"]["others"]
        assert [one["name"] for one in card["week"]["nexts"]] == ["주간보고", "이번 주 연차 쓰는 사람 누구야"]
        status, page = await site.work(path="/week")
        assert status == 200 and page == card["week"]
        # 지운 일은 카드에서도 없어짐 (제목의 수도)
        drop_work(config, card["week"]["made"][0]["id"])
        again = next(card for card in (await site.state())["cards"] if card["week"])
        assert len(again["week"]["made"]) == len(names) - 1 and again["title"] != card["title"]
        # 그만
        state = (await site.post(f'/cards/{card["id"]}/mute', {"kind": "kind"})).json()
        assert not any(one["week"] for one in state["cards"]) and [mute["label"] for mute in state["mutes"]] == ["한 주 모음 알림"]
