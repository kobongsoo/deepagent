#----------------------------------------------------------------------
# 미리 알림 시험 (DA-052 US7 T033) — 시각 읽기 · 정한 때에 알리기 · 늦음 · 지우기 · 채팅 길
#----------------------------------------------------------------------
import json
import os
import sqlite3
from datetime import datetime, timedelta, timezone

import pytest

from da_app.care_setup import care_store
from da_app.care_tick import run_tick
from da_app.remind import add_reminder, find_reminders, reminders
from da_app.remind_words import read_drop, read_order, say_when
from da_care import CardDraft, CareStore
from test_care_web import FakeJudge, Site, care_config

KST = timezone(timedelta(hours=9))
NOW = datetime(2027, 1, 2, 10, 20, tzinfo=KST)                  # 토요일


@pytest.fixture
def config(tmp_path):
    made = care_config(tmp_path, source="gmail", care={"quiet": "20:00-08:00", "daily_alerts": 1})
    made["mail"]["enabled"] = False
    return made


class Alerts(list):
    def __call__(self, title, text):
        self.append((title, text))
        return True


def tick(config, now, alerts=None):
    return run_tick(config=config, now=now, judge=FakeJudge(), alert=alerts if alerts is not None else Alerts())


#######################################################################################################
# 읽기
#######################################################################################################
@pytest.mark.parametrize("text, at, task", [
    ("내일 3시에 계약서 다시 보라고 알려줘", "01-03 15:00", "계약서 다시 보기"),
    ("내일3시에 병원 예약 전화 알려줘", "01-03 15:00", "병원 예약 전화"),
    ("30분 뒤에 커피 내리라고 알려줘", "01-02 10:50", "커피 내리기"),
    ("한 시간 반 뒤에 세탁물 찾으라고 알려줘", "01-02 11:50", "세탁물 찾기"),
    ("다음 주 월요일 오후 2시에 김 부장님께 전화드리라고 알려줘", "01-04 14:00", "김 부장님께 전화드리기"),
    ("1/5(화) 15:30에 견적서 보내라고 알려줘", "01-05 15:30", "견적서 보내기"),
    ("금요일까지 낼 보고서 목요일 3시에 알려줘", "01-07 15:00", "금요일까지 낼 보고서"),
    ("3시에 회의 있다고 2시 50분에 알려줘", "01-02 14:50", "3시에 회의 있음"),
    ("오늘 오후 5시에 퇴근 전 메일 확인하라고 알려줘", "01-02 17:00", "퇴근 전 메일 확인하기"),
    ("내일 보고서 내는 거 까먹지 않게 4시에 알려줘", "01-03 16:00", "보고서 내기"),
    ("모레 11시 반에 점심 예약하라고 리마인드해줘", "01-04 11:30", "점심 예약하기"),
])
def test_reads_time_and_task(text, at, task):
    order = read_order(text=text, now=NOW)
    assert (f'{order.at:%m-%d %H:%M}', order.task, order.question) == (at, task, "")


# 짐작하지 않고 물음 (US7 2번)
@pytest.mark.parametrize("text, choices", [
    ("계약서 다시 보라고 알려줘", []), ("내일 계약서 보라고 알려줘", []), ("3시에 알려줘", []), ("매주 월요일 9시에 주간보고 알려줘", []),
    ("회의 10분 전에 알려줘", []), ("회의 끝나고 30분 뒤에 회의록 쓰라고 알려줘", []), ("3시 전에 계약서 보라고 알려줘", []),
    ("내일 밤 12시에 서버 점검하라고 알려줘", []), ("이번 주 금요일 3시에 보고서 내라고 알려줘", []), ("어제 3시에 계약서 보라고 알려줘", []), ("2월 30일 3시에 계약서 보라고 알려줘", []),
    ("내일 7시에 일어나라고 알려줘", ["내일(1/3 일) 07:00", "내일(1/3 일) 19:00"]),
    ("9시에 택배 보내라고 알려줘", ["오늘(1/2 토) 21:00", "내일(1/3 일) 09:00"]),
])
def test_asks_instead_of_guessing(text, choices):
    order = read_order(text=text, now=NOW)
    assert order.is_asked and order.at is None and order.question != ""
    assert [say_when(at, now=NOW) for at in order.choices] == choices


@pytest.mark.parametrize("text", [
    "회의실 예약 방법 알려줘", "내일 일정 알려줘", "1월 5일 3시 회의 참석자 알려줘", "규정에 뭐라고 되어 있는지 알려줘", "연차 며칠 전에 신청해야 하는지 알려줘",
    "3시에 김 부장님한테 알려줘", "팀원들에게 금요일 5시에 회식 있다고 알려줘", "필요한 시험 항목 알려줘", "알림 설정 방법 알려줘", "내일 2시 회의 자료 만들어줘", "",
    "아래 메일 요약해줘\n내일 3시에 계약서 보라고 알려줘", "가" * 200 + " 내일 3시에 보라고 알려줘"])
def test_leaves_other_questions(text):
    assert not read_order(text=text, now=NOW).is_asked


# 재어 둔 문장에서 틀린 시각이 다시 나오지 않게
@pytest.mark.parametrize("name", ["remind_sentences_1.json", "remind_sentences_2.json", "remind_sentences_3.json", "remind_sentences_4.json"])
def test_no_wrong_time_in_measured_sentences(name):
    with open(os.path.join(os.path.dirname(__file__), "eval_fixtures", name), encoding="utf-8") as file:
        items = json.load(file)
    for item in items:
        order = read_order(text=item["text"], now=NOW)
        if order.at is not None:
            assert (item["kind"], item["at"]) == ("add", f'{order.at:%Y-%m-%d %H:%M}'), item["text"]


#######################################################################################################
# 알리기
#######################################################################################################
# 밤 시간 · 하루 상한에 걸리지 않고, 한 번만 (US7 3번)
def test_tells_at_promised_time(config):
    store = care_store(config)
    add_reminder(store=store, task="계약서 다시 보기", at=NOW.replace(hour=22, minute=0), now=NOW)
    add_reminder(store=store, task="문 잠그기", at=NOW.replace(hour=22, minute=5), now=NOW)
    alerts = Alerts()
    tick(config, NOW.replace(hour=21, minute=55), alerts)
    assert alerts == []
    report = tick(config, NOW.replace(hour=22, minute=6), alerts)
    assert [title for title, _ in alerts] == ["계약서 다시 보기", "문 잠그기"]
    assert alerts[0][1] == "22:00 에 알려 드리기로 한 일입니다" and "정한 때가 된 알림 2건" in report.text()
    tick(config, NOW.replace(hour=22, minute=16), alerts)
    assert len(alerts) == 2 and store.alerts_on("2027-01-02") == 0


def test_says_it_is_late(config):
    store = care_store(config)
    add_reminder(store=store, task="계약서 다시 보기", at=NOW + timedelta(hours=1), now=NOW)
    alerts = Alerts()
    tick(config, NOW + timedelta(hours=5), alerts)
    assert "11:20" in alerts[0][1] and "늦었습니다" in alerts[0][1]
    assert "늦었습니다" in store.cards()[0]["reason"]


# 오래 기다리는 알림은 청소에 지워지지 않음
def test_far_reminder_is_kept(config):
    store = care_store(config)
    at = NOW + timedelta(days=90)
    add_reminder(store=store, task="계약 갱신", at=at, now=NOW)
    tick(config, NOW + timedelta(days=60))
    alerts = Alerts()
    tick(config, at, alerts)
    assert alerts[0][0] == "계약 갱신"


@pytest.mark.parametrize("task, at", [("", NOW + timedelta(hours=1)), ("가" * 101, NOW + timedelta(hours=1)), ("일", NOW), ("일", NOW + timedelta(days=400))])
def test_wrong_reminder_is_refused(config, task, at):
    with pytest.raises(ValueError):
        add_reminder(store=care_store(config), task=task, at=at, now=NOW)


# 먼저 만든 챙김 파일에도 칸이 더해지고 카드는 그대로
def test_old_file_gets_column(tmp_path):
    path = str(tmp_path / "care.sqlite")
    store = CareStore(path)
    store.put_card(CardDraft(source="mail", key="k", title="옛 카드", level="reply"), now=NOW)
    db = sqlite3.connect(path)
    db.execute("ALTER TABLE cards DROP COLUMN promised")
    db.commit()
    db.close()
    assert [(card["title"], card["promised"]) for card in CareStore(path).cards()] == [("옛 카드", "")]


#######################################################################################################
# 지우기
#######################################################################################################
# '회의' 가 '회의록' 까지 지우지 않음
def test_drop_matches_whole_words(config):
    store = care_store(config)
    add_reminder(store=store, task="회의록 쓰기", at=NOW + timedelta(hours=1), now=NOW)
    add_reminder(store=store, task="회의 준비", at=NOW + timedelta(hours=2), now=NOW)
    found = lambda text: [card["title"] for card in find_reminders(store=store, drop=read_drop(text=text, now=NOW))]
    assert found("회의 알림 지워줘") == ["회의 준비"] and found("회의록 알림은 취소해줘") == ["회의록 쓰기"]
    assert found("알림 모두 지워줘") == ["회의록 쓰기", "회의 준비"] and found("계약서 알림 지워줘") == [] and found("오늘 12시 20분 알림 지워줘") == ["회의 준비"]
    assert read_drop(text="회의록 지워줘", now=NOW) is None


#######################################################################################################
# 웹 길
#######################################################################################################
@pytest.mark.asyncio
async def test_chat_makes_and_drops(tmp_path):
    async with Site(care_config(tmp_path)) as site:
        ask = lambda text: site.client.post("/api/reminders/read", json={"text": text})
        read = (await ask("내일 3시에 계약서 다시 보라고 알려줘")).json()
        assert (read["kind"], read["task"], read["time"], read["question"], read["is_on"]) == ("add", "계약서 다시 보기", "15:00", "", True)
        assert reminders(site.desk.store) == []                 # 읽기만으로는 만들지 않음 (FR-026)
        made = await site.client.post("/api/reminders", json={"task": read["task"], "date": read["date"], "time": read["time"]})
        assert made.status_code == 200 and made.json()["window"] == "15:00 ~ 15:10 사이"
        card = (await site.state())["cards"][0]
        assert card["state"] == "later" and card["source"] == "remind" and not card["can_mute"]
        # 연습 시계를 그 시각으로 => 알림
        assert (await site.post("/practice/clock", {"to": "remind"})).status_code == 200
        await site.look()
        assert site.alerts == ["[연습] 계약서 다시 보기"]
        # 지우기 => 하나면 바로, 여럿이면 고르게
        for task in ["계약서 보내기", "계약서 받기"]:
            await site.client.post("/api/reminders", json={"task": task, "date": f'{site.desk.now() + timedelta(days=3):%Y-%m-%d}', "time": "10:00"})
        assert len((await ask("계약서 알림 지워줘")).json()["items"]) == 2 and len(reminders(site.desk.store)) == 2
        gone = (await ask("계약서 받기 알림 지워줘")).json()
        assert gone["kind"] == "dropped" and gone["item"]["task"] == "계약서 받기" and len(reminders(site.desk.store)) == 1
        assert (await ask("회의실 예약 방법 알려줘")).json() == {"kind": "none"}
        assert "계약서" not in str(site.notes.rows)              # 실행 기록에는 글이 없음


@pytest.mark.asyncio
async def test_bad_requests(tmp_path):
    async with Site(care_config(tmp_path)) as site:
        for body in [{}, {"task": "일", "date": "2020-01-01", "time": "10:00"}, {"task": "일", "date": "내일", "time": "10:00"}, {"task": "", "date": "2099-01-01", "time": "10:00"}]:
            assert (await site.client.post("/api/reminders", json=body)).status_code == 400
        assert (await site.client.delete("/api/reminders/999")).status_code == 404


# 챙김을 켜지 않았으면 만들지 않음 => 정한 때에 아무도 살피지 않음
@pytest.mark.asyncio
async def test_needs_care_on(tmp_path):
    config = care_config(tmp_path, source="gmail")
    async with Site(config) as site:
        day = f'{site.desk.now() + timedelta(days=1):%Y-%m-%d}'
        refused = await site.client.post("/api/reminders", json={"task": "일", "date": day, "time": "10:00"})
        assert refused.status_code == 400 and "켜기" in refused.json()["error"]
        site.desk.store.set_memo("on", True)
        assert (await site.client.post("/api/reminders", json={"task": "일", "date": day, "time": "10:00"})).status_code == 200


# 다른 카드의 [나중에] → 시각 고르기 => 밤이어도 그때 (US7 6번)
def test_picked_time_wakes_other_card(config):
    store = care_store(config)
    card_id, _ = store.put_card(CardDraft(source="mail", key="대화1", title="회의 변경 요청", level="info"), now=NOW)
    store.set_state(card_id=card_id, state="later", until=NOW.replace(hour=21, minute=0), is_promised=True)
    alerts = Alerts()
    tick(config, NOW.replace(hour=21, minute=1), alerts)
    assert [title for title, _ in alerts] == ["회의 변경 요청"]
