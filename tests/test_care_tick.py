#----------------------------------------------------------------------
# 살피기 · 명령 시험 (DA-050 T011 · T019 · T020 · T021) — 가짜 Gmail · 가짜 모델 · 가짜 스케줄러로
#----------------------------------------------------------------------
import json
import os
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from da_adapters import JsonlRecorder
from da_app.care_cli import CARE_ID, run_care, turn_off, turn_on
from da_app.care_setup import care_settings, care_store, effective_settings, save_settings
from da_app.care_tick import due_text, run_tick
from da_app.mail_cli import disconnect_mail
from da_app.schedule.runner import _try_lock, _unlock
from da_core import ConfigError, PortError
from da_mail import Verdict
from fake_gmail import FakeGoogle

KST = timezone(timedelta(hours=9))
NOW = datetime(2027, 1, 4, 10, 0, tzinfo=KST)                 # 월요일 오전


def make_config(tmp_path, care:dict | None=None, mail:dict | None=None)->dict:
    return {"llm": {"base_url": "http://127.0.0.1:8085/v1", "model": "m"}, "mpower": {"internal_hosts": []}, "trace": {"dir": str(tmp_path / "logs")},
            "care": {"enabled": True, "file": str(tmp_path / "care" / "care.sqlite"), **(care or {})}, "mail": {"enabled": True, **(mail or {})}}


# 제목으로 정하는 가짜 모델
class FakeJudge:
    def __init__(self):
        self.calls = 0
        self.asked:list = []
        self.is_down = False

    def ask(self, mail):
        if self.is_down:
            raise PortError("llm", "꺼짐")
        self.calls += 1
        self.asked.append(mail.title)
        kind = "답필요" if "답" in mail.title else "참고" if "공지" in mail.title else "안알림"
        return Verdict(kind=kind, summary="요약", reason="까닭", due="2027-01-04" if "오늘" in mail.title else "")


# 시험 한 벌 => tick(now) 를 부르면 알림이 alerts 에 쌓임
class Desk:
    def __init__(self, tmp_path, **values):
        self.config = make_config(tmp_path, **values)
        self.google, self.judge, self.alerts = FakeGoogle(), FakeJudge(), []
        self.source = self.google.source(self.google.login(tmp_path), company_addresses=["me@company.example", "*.*"])
        self.store = care_store(self.config)
        self.store.set_memo("on", True)
        self.tick(NOW - timedelta(minutes=1))                 # 켠 때

    def tick(self, now, **values):
        self.google.now = now
        def alert(title, text):
            self.alerts.append((title, text))
            return True
        return run_tick(config=self.config, source=self.source, judge=self.judge, now=now, alert=alert, **values)


#######################################################################################################
# 메일 → 카드 → 알림
#######################################################################################################
def test_reply_mail_alerts_once(tmp_path):
    desk = Desk(tmp_path)
    desk.google.add(title="옛 메일 답", received=NOW - timedelta(hours=3))                # 켜기 전에 온 것
    desk.google.add(title="오늘까지 답", received=NOW)
    desk.google.add(title="공지", received=NOW)
    desk.google.add(title="인사", received=NOW)
    report = desk.tick(NOW + timedelta(minutes=5))
    assert desk.alerts == [("오늘까지 답", "가온상사 이부장 · 오늘까지")]
    assert (report.looked, report.cards, report.quiet, report.alerts) == (3, 2, 1, 1)
    assert desk.tick(NOW + timedelta(minutes=15)).looked == 0 and len(desk.alerts) == 1
    assert {card["title"]: card["place"] for card in desk.store.cards()} == {"오늘까지 답": "now", "공지": "digest"}


def test_rules_and_answered_skip_the_model(tmp_path):
    desk = Desk(tmp_path)
    desk.google.add(title="답 광고", headers={"List-Unsubscribe": "<x>"}, received=NOW)
    desk.google.add(title="답 이미 함", thread="t1", received=NOW)
    desk.google.add(title="Re", thread="t1", labels=["SENT"], received=NOW + timedelta(minutes=1))
    desk.store.add_mute("mail", "person", "lee2@gaon.example", "이과장", now=NOW)
    desk.google.add(title="답 그만한 사람", sender="이과장 <lee2@gaon.example>", received=NOW)
    report = desk.tick(NOW + timedelta(minutes=5))
    assert desk.judge.asked == [] and report.filtered == 3 and desk.alerts == []


def test_same_mail_in_two_boxes_and_same_thread(tmp_path):
    desk = Desk(tmp_path)
    desk.google.add(title="답 요청", thread="t1", message_id="<same@x>", received=NOW)
    desk.google.add(title="답 요청", thread="t2", message_id="<same@x>", received=NOW + timedelta(seconds=1), to="me@company.example")
    desk.tick(NOW + timedelta(minutes=5))
    assert len(desk.store.cards()) == 1 and len(desk.alerts) == 1
    desk.google.add(title="Re: 답 요청", thread="t1", received=NOW + timedelta(minutes=6))
    desk.tick(NOW + timedelta(minutes=10))
    assert len(desk.store.cards()) == 1                                                # 같은 대화는 카드 하나


def test_model_down_keeps_the_mail(tmp_path):
    desk = Desk(tmp_path)
    desk.google.add(title="답 요청", received=NOW)
    desk.judge.is_down = True
    report = desk.tick(NOW + timedelta(minutes=5))
    assert report.status == "model_down" and report.left == 1 and desk.alerts == []
    desk.judge.is_down = False
    assert desk.tick(NOW + timedelta(hours=1)).cards == 1 and len(desk.alerts) == 1


def test_mail_server_down(tmp_path):
    desk = Desk(tmp_path)
    desk.google.add(title="답 요청", received=NOW)
    desk.google.is_down = True
    assert desk.tick(NOW + timedelta(minutes=5)).status == "mail_down"
    desk.google.is_down = False
    assert desk.tick(NOW + timedelta(hours=5)).cards == 1


# 구글 프로젝트에서 Gmail API 를 켜지 않음 => 할 일을 알려 줌
def test_api_turned_off(tmp_path, monkeypatch):
    desk = Desk(tmp_path)
    def refuse(**values):
        raise PortError("mail_api", "꺼짐")
    monkeypatch.setattr(desk.source, "new_refs", refuse)
    report = desk.tick(NOW + timedelta(minutes=5))
    assert report.status == "mail_api" and "[사용]" in report.text()


def test_lost_login_tells_once(tmp_path):
    desk = Desk(tmp_path)
    desk.google.is_revoked = True
    desk.source.login._token = ""
    assert desk.tick(NOW + timedelta(minutes=5)).status == "login"
    assert [title for title, _ in desk.alerts] == ["메일을 다시 연결해 주세요"]
    count = len(desk.google.requests)
    assert desk.tick(NOW + timedelta(minutes=15)).status == "login"
    assert len(desk.alerts) == 1 and len(desk.google.requests) == count                # 다시 연결할 때까지 묻지도 않음


def test_many_at_once_is_one_alert(tmp_path):
    desk = Desk(tmp_path)
    for index in range(7):
        desk.google.add(title=f'답 {index}', received=NOW)
    desk.tick(NOW + timedelta(hours=4))
    assert len(desk.alerts) == 1 and "7건" in desk.alerts[0][0]


def test_hide_titles(tmp_path):
    desk = Desk(tmp_path, care={"show_title": False})
    desk.google.add(title="비밀 답", received=NOW)
    desk.tick(NOW + timedelta(minutes=5))
    assert "비밀" not in str(desk.alerts) and "이부장" not in str(desk.alerts) and len(desk.alerts) == 1


def test_max_per_tick(tmp_path):
    desk = Desk(tmp_path, mail={"max_per_tick": 2})
    for index in range(5):
        desk.google.add(title=f'공지 {index}', received=NOW + timedelta(seconds=index))
    assert desk.tick(NOW + timedelta(minutes=5)).left == 3
    assert desk.tick(NOW + timedelta(minutes=6)).left == 1 and desk.tick(NOW + timedelta(minutes=7)).left == 0
    assert len(desk.store.cards()) == 5


#######################################################################################################
# 하루 40통 (US2)
#######################################################################################################
def test_one_day(tmp_path):
    desk = Desk(tmp_path)
    for index in range(40):                                   # 30분마다 한 통 : 답 12 · 공지 14 · 나머지 14
        kind = ["답", "공지", "인사"][index % 3] if index < 36 else ["공지", "공지", "인사", "인사"][index - 36]
        desk.google.add(title=f'{kind} {index}', received=NOW + timedelta(minutes=30 * index))
    moment = NOW
    while moment < NOW + timedelta(hours=22):                 # 다음 날 08:00 까지 10분마다
        desk.tick(moment)
        moment += timedelta(minutes=10)
    day_alerts = len(desk.alerts)
    assert day_alerts == 7                                    # 10:00 ~ 20:00 에 온 답 7통만. 밤에는 없음
    desk.tick(moment + timedelta(minutes=30))                 # 08:30 모음
    assert len(desk.alerts) == 8 and desk.alerts[-1][0] == "모음: 답할 것 5건 · 참고 14건"
    desk.tick(moment + timedelta(minutes=40))
    assert len(desk.alerts) == 8                              # 모음은 하루 한 번


def test_daily_limit(tmp_path):
    desk = Desk(tmp_path, care={"daily_alerts": 2})
    for index in range(4):
        desk.google.add(title=f'답 {index}', received=NOW + timedelta(minutes=10 * index))
        desk.tick(NOW + timedelta(minutes=10 * index + 1))
    assert len(desk.alerts) == 2 and len(desk.store.cards()) == 4


def test_morning_drops_answered(tmp_path):
    desk = Desk(tmp_path)
    night = NOW.replace(hour=22)
    desk.google.add(title="답 밤", thread="t1", received=night)
    desk.tick(night + timedelta(minutes=5))
    assert desk.alerts == []
    desk.google.add(title="Re", thread="t1", labels=["SENT"], received=night + timedelta(hours=9))
    desk.tick(NOW + timedelta(days=1))
    assert desk.alerts == [] and desk.store.cards() == []


#######################################################################################################
# 겹침 · 미리 보기 · 기록
#######################################################################################################
def test_off_running_and_dry(tmp_path):
    desk = Desk(tmp_path)
    desk.google.add(title="답 요청", received=NOW)
    desk.google.now = None
    report, cards = run_tick(config=desk.config, source=desk.source, judge=desk.judge, now=NOW + timedelta(minutes=5), is_dry=True)
    assert [card["title"] for card in cards] == ["답 요청"] and desk.store.cards() == [] and desk.alerts == []
    lock = _try_lock(os.path.join(os.path.dirname(desk.store.path), "locks", "care.sqlite.lock"))
    assert desk.tick(NOW + timedelta(minutes=5)).status == "running"
    _unlock(lock)
    desk.store.set_memo("on", False)
    assert desk.tick(NOW + timedelta(minutes=5), is_scheduled=True).status == "off"
    desk.config["care"]["enabled"] = False
    assert desk.tick(NOW + timedelta(minutes=5)).status == "off"


def test_record_has_only_counts(tmp_path):
    desk = Desk(tmp_path)
    desk.google.add(title="비밀 답", text="비밀 본문", received=NOW)
    recorder = JsonlRecorder(folder=str(tmp_path / "logs"), save_text=True)
    desk.tick(NOW + timedelta(minutes=5), recorder=recorder)
    text = "".join(path.read_text(encoding="utf-8") for path in (tmp_path / "logs").rglob("*.jsonl"))
    row = json.loads(text.splitlines()[-1])
    assert row["source"] == "care" and row["care"]["cards"] == 1
    assert not any(word in text for word in ["비밀", "이부장", "lee@", "요약", "SECRET"])


def test_model_must_be_inside(tmp_path):
    config = make_config(tmp_path)
    config["llm"]["base_url"] = "https://api.cloud.example/v1"
    with pytest.raises(ConfigError, match="사내"):
        run_tick(config=config)


#######################################################################################################
# 설정 · 명령
#######################################################################################################
class FakeScheduler:
    def __init__(self):
        self.jobs:dict = {}

    def install(self, schedule_id, every, argv, workdir, log_path):
        self.jobs[schedule_id] = (every.step_min, argv)

    def remove(self, schedule_id):
        self.jobs.pop(schedule_id, None)

    def is_installed(self, schedule_id):
        return schedule_id in self.jobs


def test_on_and_off(tmp_path):
    config, scheduler = make_config(tmp_path), FakeScheduler()
    store = care_store(config)
    save_settings(config=config, store=store, values={"care.every_min": 30})
    turn_on(config=config, config_path="", scheduler=scheduler)
    step_min, argv = scheduler.jobs[CARE_ID]
    assert step_min == 30 and "care" in argv and "tick" in argv and "--scheduled" in argv
    assert store.memo("on") is True and store.memo("mail.started") is not None
    turn_off(config=config, scheduler=scheduler)
    assert scheduler.jobs == {} and store.memo("on") is False


def test_status_text(tmp_path, capsys):
    config = make_config(tmp_path)
    args = SimpleNamespace(care_command="status", config="")
    assert run_care(config=config, args=args, recorder=None, scheduler=FakeScheduler()) == 0
    assert "꺼짐" in capsys.readouterr().out


@pytest.mark.parametrize("section, key, value", [("care", "every_min", 7), ("care", "every_min", True), ("care", "daily_alerts", 99), ("care", "quiet", "밤"), ("care", "digest_at", "25:00"),
                                                 ("care", "keep_days", 0), ("mail", "company_addresses", ["주소아님"]), ("mail", "source", "pop"), ("mail", "max_per_tick", 0), ("care", "enabled", "yes")])
def test_wrong_settings(tmp_path, section, key, value):
    with pytest.raises(ConfigError):
        care_settings(make_config(tmp_path, **{section: {key: value}}))


def test_practice_needs_marked_folder(tmp_path):
    with pytest.raises(ConfigError, match="연습용"):
        care_settings(make_config(tmp_path, mail={"source": "practice", "practice_dir": str(tmp_path / "box")}))


def test_web_values_are_all_or_nothing(tmp_path):
    config = make_config(tmp_path)
    store = care_store(config)
    with pytest.raises(ValueError):
        save_settings(config=config, store=store, values={"care.every_min": 30, "care.daily_alerts": 999})
    with pytest.raises(ValueError):
        save_settings(config=config, store=store, values={"llm.base_url": "x"})
    assert effective_settings(config=config, store=store)["care"]["every_min"] == 10


def test_disconnect_forgets_place(tmp_path):
    desk = Desk(tmp_path)
    assert disconnect_mail(config=desk.config, login=desk.source.login) is True
    assert desk.store.memo("mail.started") is None and desk.google.keyring.values == {}


def test_due_text():
    today = NOW.date()
    assert [due_text(due, today) for due in ["", "2027-01-04", "2027-01-05", "2027-01-08", "2027-01-02"]] == ["", "오늘까지", "내일까지", "1월 8일까지", "1월 2일 기한 지남"]


#######################################################################################################
# 늘 알릴 사람 (FR-028) · 못 본 채 만든 모음 (FR-032)
#######################################################################################################
def test_always_person_passes_filters(tmp_path):
    desk = Desk(tmp_path)
    desk.store.add_mute("mail", "always", "lee@gaon.example", "이부장", now=NOW)
    desk.google.add(title="소식지", headers={"List-Unsubscribe": "<x>"}, labels=["INBOX", "CATEGORY_PROMOTIONS"], received=NOW)
    desk.google.add(title="스팸", labels=["SPAM"], received=NOW)
    desk.google.add(title="인사", sender="다른 사람 <park@gaon.example>", received=NOW)
    desk.tick(NOW + timedelta(minutes=5))
    cards = desk.store.cards()
    assert [title for title, _ in desk.alerts] == ["소식지"] and len(cards) == 1
    assert "늘 알림으로 정한 사람" in cards[0]["reason"] and cards[0]["level"] == "info"


def test_always_person_keeps_quiet_hours(tmp_path):
    desk = Desk(tmp_path)
    desk.store.add_mute("mail", "always", "lee@gaon.example", "이부장", now=NOW)
    night = NOW.replace(hour=22)
    desk.google.add(title="인사", received=night)
    desk.tick(night + timedelta(minutes=5))
    assert desk.alerts == [] and desk.store.cards()[0]["place"] == "digest"


# 주소는 꾸밀 수 있으므로 AI 에게 시키는 글이면 늘 알릴 사람이어도 바로 띄우지 않음
def test_always_person_with_orders(tmp_path):
    desk = Desk(tmp_path)
    desk.judge.ask = lambda mail: Verdict(kind="참고", summary="", reason="AI 에게 시키는 글이 들어 있음", due="", has_order=True)
    desk.store.add_mute("mail", "always", "lee@gaon.example", "이부장", now=NOW)
    desk.google.add(title="인사", received=NOW)
    desk.tick(NOW + timedelta(minutes=5))
    assert desk.alerts == [] and len(desk.store.cards()) == 1


def test_mute_and_always_replace_each_other(tmp_path):
    desk = Desk(tmp_path)
    desk.store.add_mute("mail", "person", "lee@gaon.example", "이부장", now=NOW)
    desk.store.add_mute("mail", "always", "lee@gaon.example", "이부장", now=NOW)
    assert [mute["kind"] for mute in desk.store.mutes()] == ["always"]
    desk.store.add_mute("mail", "person", "lee@gaon.example", "이부장", now=NOW)
    assert [mute["kind"] for mute in desk.store.mutes()] == ["person"]


def test_digest_says_mail_was_not_seen(tmp_path):
    desk = Desk(tmp_path)
    desk.google.add(title="공지", received=NOW)
    desk.tick(NOW + timedelta(minutes=5))
    desk.google.is_down = True
    desk.tick((NOW + timedelta(days=1)).replace(hour=8, minute=35))
    assert len(desk.alerts) == 1 and desk.alerts[0][0].startswith("모음") and desk.alerts[0][1].startswith("새 메일은 아직 못 봤습니다")
