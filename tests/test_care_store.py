#----------------------------------------------------------------------
# 챙김 카드 · 상한 · 밤 시간 · 모음 · 그만 시험 (DA-050 T005)
#----------------------------------------------------------------------
import os
import stat
import sys
from datetime import date, datetime, time, timedelta

import pytest

from da_care import CardDraft, CareStore, choose_place, is_digest_time, is_quiet, next_clock, parse_clock, parse_quiet, sort_digest

NOW = datetime.fromisoformat("2027-01-04T10:00:00+09:00")
NIGHT = parse_quiet("20:00-08:00")


def make_draft(key="t1", **options)->CardDraft:
    return CardDraft(**{"source": "mail", "key": key, "title": "회의 시간 변경 요청", "level": "reply", "sender": "이부장", "sender_key": "lee@gaon.example", **options})


@pytest.fixture
def store(tmp_path):
    return CareStore(str(tmp_path / "care" / "care.sqlite"))


def test_same_talk_is_one_card(store):
    first, is_new = store.put_card(make_draft(), now=NOW)
    second, is_second_new = store.put_card(make_draft(title="Re: 회의 시간 변경 요청"), now=NOW + timedelta(hours=1))
    assert first == second and is_new and not is_second_new
    assert [card["title"] for card in store.cards()] == ["Re: 회의 시간 변경 요청"]


def test_done_card_comes_back_when_new_mail_arrives(store):
    card_id, _ = store.put_card(make_draft(), now=NOW)
    store.set_state(card_id, "done")
    assert store.cards() == []
    store.put_card(make_draft(), now=NOW + timedelta(days=1))
    assert store.cards()[0]["state"] == "new"


@pytest.mark.skipif(sys.platform == "win32", reason="윈도우는 권한 비트가 없음")
def test_file_is_private(store):
    store.cards()
    assert stat.S_IMODE(os.stat(store.path).st_mode) == 0o600


def test_later_wakes_up_once(store):
    card_id, _ = store.put_card(make_draft(), now=NOW)
    store.set_state(card_id, "later", until=NOW + timedelta(hours=1))
    assert store.wake_later(NOW + timedelta(minutes=59)) == []
    assert [card["id"] for card in store.wake_later(NOW + timedelta(hours=1))] == [card_id]
    assert store.wake_later(NOW + timedelta(hours=2)) == []


def test_mute_and_undo(store):
    store.add_mute("mail", "person", "lee@gaon.example", "이부장", now=NOW)
    store.add_mute("mail", "person", "lee@gaon.example", "이부장", now=NOW)
    assert store.is_muted("mail", "person", "lee@gaon.example") and len(store.mutes()) == 1
    assert store.drop_mute(store.mutes()[0]["id"])
    assert not store.is_muted("mail", "person", "lee@gaon.example")


def test_purge_keeps_mutes_and_recent_cards(store):
    store.put_card(make_draft(key="old"), now=NOW - timedelta(days=31))
    store.put_card(make_draft(key="new"), now=NOW - timedelta(days=29))
    store.add_seen("mail", ["m1"], now=NOW - timedelta(days=31))
    store.add_mute("mail", "kind", "info", "참고", now=NOW - timedelta(days=300))
    assert store.purge(now=NOW, keep_days=30) == 1
    assert [card["key"] for card in store.cards()] == ["new"]
    assert not store.has_seen("mail", "m1") and len(store.mutes()) == 1


def test_queue_keeps_order_and_tries(store):
    store.add_queue("mail", ["a", "b"])
    store.add_queue("mail", ["b", "c"])
    store.add_try("mail", "a")
    assert store.queue("mail") == [("a", 1), ("b", 0), ("c", 0)]
    store.drop_queue("mail", "b")
    assert [ref for ref, _ in store.queue("mail")] == ["a", "c"]


def test_forget_source_clears_place_but_keeps_cards(store):
    store.put_card(make_draft(), now=NOW)
    store.add_queue("mail", ["a"])
    store.set_memo("mail.cursor", 12)
    store.set_memo("settings", {"every_min": 30})
    store.forget_source("mail")
    assert store.queue("mail") == [] and store.memo("mail.cursor") is None
    assert store.memo("settings") == {"every_min": 30} and len(store.cards()) == 1


def test_press_rate(store):
    first, _ = store.put_card(make_draft(key="1"), now=NOW)
    second, _ = store.put_card(make_draft(key="2"), now=NOW)
    store.put_card(make_draft(key="3"), now=NOW)
    store.add_alert([first, second], now=NOW)
    store.mark_pressed(first, now=NOW)
    assert store.press_rate(since=NOW - timedelta(days=1)) == (2, 1)
    assert store.alerts_on("2027-01-04") == 1


@pytest.mark.parametrize("clock, expected", [("19:59", False), ("20:00", True), ("23:59", True), ("00:00", True), ("07:59", True), ("08:00", False)])
def test_night_goes_over_midnight(clock, expected):
    assert is_quiet(parse_clock(clock), NIGHT) is expected


def test_no_night():
    assert parse_quiet("") is None and not is_quiet(time(3, 0), None)


@pytest.mark.parametrize("text", ["20:00", "25:00-08:00", "8:00-9:00", "20:00-20:00", "a-b"])
def test_wrong_night(text):
    with pytest.raises(ValueError):
        parse_quiet(text)


@pytest.mark.parametrize("level, hour, alerts, expected", [
    ("reply", 10, 0, "now"), ("reply", 10, 7, "now"), ("reply", 10, 8, "card"), ("reply", 21, 0, "digest"), ("reply", 21, 9, "digest"),
    ("info", 10, 0, "digest"), ("notice", 10, 0, "now"), ("notice", 3, 0, "digest")])
def test_where_to_tell(level, hour, alerts, expected):
    assert choose_place(level=level, now=NOW.replace(hour=hour), quiet=NIGHT, alerts_today=alerts, daily_alerts=8) == expected


@pytest.mark.parametrize("clock, last_day, expected", [
    ("08:29", "2027-01-03", False), ("08:30", "2027-01-03", True), ("11:00", "2027-01-03", True), ("11:00", "2027-01-04", False),
    ("22:00", "2027-01-03", False)])
def test_digest_once_a_day(clock, last_day, expected):
    at = parse_clock(clock)
    assert is_digest_time(now=NOW.replace(hour=at.hour, minute=at.minute), digest_at=time(8, 30), quiet=NIGHT, last_day=last_day) is expected


def test_digest_time_inside_night_still_works():
    assert is_digest_time(now=NOW.replace(hour=7), digest_at=time(7, 0), quiet=NIGHT, last_day="")


def test_next_clock():
    assert next_clock(NOW, time(8, 30)).isoformat() == "2027-01-05T08:30:00+09:00"
    assert next_clock(NOW.replace(hour=7), time(8, 30)).isoformat() == "2027-01-04T08:30:00+09:00"


def test_digest_order():
    cards = [{"id": 1, "level": "info", "due": ""}, {"id": 2, "level": "info", "due": "2027-01-06"}, {"id": 3, "level": "reply", "due": ""},
             {"id": 4, "level": "reply", "due": "2027-01-05"}, {"id": 5, "level": "info", "due": "2027-02-01"}]
    assert [card["id"] for card in sort_digest(cards, today=date(2027, 1, 4))] == [4, 3, 2, 5, 1]
