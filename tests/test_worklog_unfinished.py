#----------------------------------------------------------------------
# 안 끝난 일 시험 (DA-052 T007 · T010 · T031) — 규칙마다 알림 · 안 알림 한 쌍, 챙김 카드로 넘기기
#----------------------------------------------------------------------
import os
from datetime import datetime, timedelta

import httpx
import pytest

from da_app.care_setup import care_store
from da_app.care_tick import run_tick
from da_app.worklog_setup import WORK_SOURCE, work_store
from da_tool_document.check_marks import count_checks
from da_worklog import SameJudge, SameWork, WorkDraft, WorkStore, find_unfinished

NOW = datetime(2027, 1, 7, 8, 30).astimezone()                              # 목요일 아침


@pytest.fixture
def store(tmp_path):
    return WorkStore(str(tmp_path / "w.sqlite"))


def look(store, now=NOW, judge=None):
    return find_unfinished(store=store, same=SameWork(store, judge=judge), now=now, count_marks=count_checks)[0]


def add(store, days=1, hour=15, **values)->int:
    values = {"kind": "문서", "state": "done", "request": "부산 출장 계획서 만들어줘", **values}
    return store.add(WorkDraft(**values), now=(NOW - timedelta(days=days)).replace(hour=hour))


def write(tmp_path, marks:int, name="계획서.md")->str:
    path = str(tmp_path / name)
    with open(path, "w", encoding="utf-8") as file:
        file.write("# 계획서\n" + "- 기간: [확인 필요]\n" * marks)
    return path


def test_marks_left_then_filled(store, tmp_path):
    path = write(tmp_path, marks=3)
    add(store, files=[path], open_marks=4)
    found = look(store)
    assert found[0].rule == "marks" and "3곳" in found[0].reason and "어제" in found[0].reason         # 하나는 고침 => 다시 센 수
    write(tmp_path, marks=0)
    assert look(store) == []


def test_moved_file_is_not_told(store, tmp_path):
    add(store, files=[str(tmp_path / "옮긴파일.docx")], open_marks=2)
    assert look(store) == []


def test_rejected_then_saved(store):
    add(store, state="rejected", days=2)
    assert [one.rule for one in look(store)] == ["rejected"]
    add(store, state="done", days=1, request="부산 출장 계획서 워드로 다시 만들어줘")
    assert look(store) == []


def test_rejected_and_other_work_saved(store):
    add(store, state="rejected", days=2)
    add(store, state="done", days=1, request="신입사원 교육 안내문 써줘")
    assert len(look(store)) == 1


# 여러 번 거절 => 마지막 하나만
def test_rejected_many_times_is_one(store):
    for days in [4, 3, 2]:
        add(store, state="rejected", days=days)
    assert len(look(store)) == 1


def test_failed_and_stopped(store):
    add(store, kind="그림", state="failed", request="포스터 그려줘")
    add(store, kind="음성", state="stopped", request="음성으로 만들어줘")
    assert [one.rule for one in look(store)] == ["failed"]


def test_screen_and_shop_ask_only(store):
    add(store, kind="화면 채우기", state="handed", request="연차 신청해줘", recipe="연차")
    add(store, kind="쇼핑", state="handed", request="마우스 사줘", recipe="쇼핑")
    add(store, kind="메신저", state="handed", request="", recipe="메신저")
    add(store, kind="화면 채우기", state="failed", request="출장 신청해줘", recipe="출장")
    found = look(store)
    assert sorted(one.rule for one in found) == ["handed", "shop"]
    assert all("알 수 없습니다" in one.reason for one in found)                     # 했다고도 안 했다고도 하지 않음 (FR-017)


def test_others_are_not_told(store):
    for kind in ["찾기", "색인", "메일"]:
        add(store, kind=kind, state="failed", request="무엇")
    add(store, state="answered")
    assert look(store) == []


def test_same_day_and_old_ones_wait(store):
    add(store, state="rejected", days=0, hour=7)
    add(store, state="rejected", days=30, request="오래된 안내문")
    assert look(store) == []


def test_told_only_twice(store):
    work_id = add(store, state="rejected")
    for day in ["2027-01-05", "2027-01-06"]:
        store.mark_told(work_id, day=day)
        store.mark_told(work_id, day=day)                                  # 같은 날은 한 번
    assert look(store) == []
    assert store.get(work_id)["is_open"]                                   # 목록에는 남음


# 헷갈릴 때만 모델에, 답은 적어 두고 다시 묻지 않음. 모델이 없으면 '모름' => 알리지 않는 쪽
def test_model_is_asked_once(store):
    asked:list = []
    def answer(request):
        asked.append(request.content)
        return httpx.Response(200, json={"choices": [{"message": {"content": "아니요"}}]})
    judge = SameJudge(base_url="http://127.0.0.1:1/v1", model="m", transport=httpx.MockTransport(answer))
    add(store, state="rejected", days=3, request="부산 출장 계획서 만들어줘")
    add(store, state="done", days=2, request="대전 출장 계획서 만들어줘")
    assert len(look(store, judge=judge)) == 1 and len(look(store, judge=judge)) == 1
    assert len(asked) == 1
    other = WorkStore(store.path + "2")
    add(other, state="rejected", days=3, request="부산 출장 계획서 만들어줘")
    add(other, state="done", days=2, request="대전 출장 계획서 만들어줘")
    assert look(other) == []


@pytest.mark.parametrize("name", ["a.docx", "a.hwpx", "a.pptx", "a.xlsx", "a.md", "a.html"])
def test_count_checks_in_saved_files(tmp_path, name):
    from da_tool_document.office_writer import write_file
    path = str(tmp_path / name)
    data = write_file(name, "# 계획서\n\n## 일정\n\n출장 기간은 [확인 필요] 입니다.\n\n| 항목 | 값 |\n|---|---|\n| 예산 | [확인 필요: 금액] |\n")
    with open(path, "wb") as file:
        file.write(data)
    assert count_checks(path) == 2


#==============================================================
# 챙김 카드로
#==============================================================
class NoMail:
    calls = 0


def care_config(tmp_path, **worklog)->dict:
    config = {"llm": {"base_url": "http://127.0.0.1:1/v1", "model": "m"}, "mpower": {"internal_hosts": []},
              "care": {"enabled": True, "file": str(tmp_path / "care.sqlite")}, "mail": {"enabled": False},
              "worklog": {"enabled": True, "file": str(tmp_path / "w.sqlite"), **worklog}}
    work_store(config).turn_on(NOW)
    care_store(config).set_memo("on", True)
    care_store(config).set_memo("digest_day", "2027-01-01")
    return config


def tick(config, now, is_scheduled=True):
    alerts:list = []
    report = run_tick(config=config, is_scheduled=is_scheduled, alert=lambda title, text: alerts.append(title) or True, now=now, judge=NoMail(), same=SameWork(work_store(config)))
    return report, alerts


def work_cards(config, states=None)->list[dict]:
    return [card for card in care_store(config).cards(states=states) if card["source"] == WORK_SOURCE]


def test_goes_to_morning_digest(tmp_path):
    config = care_config(tmp_path)
    store = work_store(config)
    for number in range(5):
        add(store, state="rejected", request=["안내문 써줘 체육대회", "품의서 노트북", "공지 사무실 이전", "편지 감사 거래처", "포스터 음악회"][number])
    report, alerts = tick(config, NOW.replace(hour=8, minute=0))           # 살피는 시각 앞
    assert report.works == 0 and alerts == []
    report, alerts = tick(config, NOW)
    assert report.works == 3 and alerts == ["모음: 하던 일 3건"]             # 하루에 셋까지, 한 장으로
    report, alerts = tick(config, NOW.replace(hour=9))
    assert report.works == 0 and alerts == []                               # 하루 한 번
    assert all(card["place"] == "morning" and card["reason"] for card in work_cards(config))


def test_finished_work_closes_card(tmp_path):
    config = care_config(tmp_path)
    store = work_store(config)
    add(store, state="rejected")
    tick(config, NOW)
    assert len(work_cards(config)) == 1
    store.add(WorkDraft(kind="문서", state="done", request="부산 출장 계획서 만들어줘"), now=NOW.replace(hour=10))
    tick(config, NOW.replace(hour=11), is_scheduled=False)
    assert work_cards(config) == []


def test_later_card_is_not_reopened(tmp_path):
    config = care_config(tmp_path)
    add(work_store(config), state="rejected")
    tick(config, NOW)
    card = work_cards(config)[0]
    care_store(config).set_state(card_id=card["id"], state="later", until=NOW + timedelta(days=5))
    tick(config, NOW + timedelta(days=1))
    assert work_cards(config)[0]["state"] == "later"


# FR-024 : 세 번 이어 그냥 접히면 그 종류를 멈추고 한 번 알림
def test_ignored_three_times_stops_rule(tmp_path):
    config = care_config(tmp_path, max_unfinished=1)
    store = work_store(config)
    for request in ["체육대회 안내", "노트북 품의", "사무실 이전 공지"]:
        add(store, state="rejected", request=request, days=1)
    for day in range(8):
        tick(config, NOW + timedelta(days=day))
    mutes = care_store(config).mutes()
    assert [(mute["source"], mute["value"]) for mute in mutes] == [(WORK_SOURCE, "rejected")]
    notices = [card for card in work_cards(config) if card["level"] == "notice"]
    assert len(notices) == 1 and "멈췄습니다" in notices[0]["title"]
    store.add(WorkDraft(kind="문서", state="rejected", request="새로운 초대장"), now=NOW + timedelta(days=8))
    assert tick(config, NOW + timedelta(days=9))[0].works == 0
    care_store(config).drop_mute(mutes[0]["id"])                           # 되돌리면 다시 알림
    assert tick(config, NOW + timedelta(days=10))[0].works == 1


def test_dry_run_leaves_nothing(tmp_path):
    config = care_config(tmp_path)
    work_id = add(work_store(config), state="rejected")
    report, cards = run_tick(config=config, is_dry=True, now=NOW, judge=NoMail(), same=None)
    assert report.works == 1 and len(cards) == 1
    assert work_store(config).get(work_id)["told"] == [] and work_cards(config) == []
