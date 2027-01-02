#----------------------------------------------------------------------
# 조사 보고의 허락과 실행 시험 (DA-051 T008 · T017 · T019 · T026 · T039) — 가짜 사이트 · 가짜 모델
#----------------------------------------------------------------------
import copy
import os
from datetime import timedelta

import pytest

from da_app.care_setup import care_store
from da_app.research_cli import put_schedule, run_missed
from da_app.research_order import make_order, order_sha, why_not_allowed
from da_app.research_run import missed_reports, run_research
from da_app.research_setup import research_settings, search_state
from da_app.schedule import run_schedule, schedule_lock
from da_core import ConfigError, PortError
from da_tool_audio import SpeakError
from fake_sites import NOW, FakeLlm, FakeSites
from research_help import BASEBALL, ECONOMY, FakeScheduler, Hands, Notebook, add_schedule, make_store, research_config


@pytest.fixture
def sites():
    with FakeSites() as made:
        yield made


@pytest.fixture
def config(tmp_path):
    return research_config(tmp_path)


async def run(config, store, item, hands, now=NOW, scheduled=True, book=None, **options):
    # 예약을 '어제' 만든 것으로 => 가짜 글의 날짜가 정해져 있어 시험하는 날과 다름
    store.change(item["id"], {"created": (NOW - timedelta(days=1)).isoformat()})
    return await run_research(config=config, item=item, store=store, recorder=book or Notebook(), now=now, scheduled=scheduled, notify=lambda text: None, hands=hands, **options)


#######################################################################################################
# 허락
#######################################################################################################
def test_order_shows_everything_and_is_bound(config):
    scheduler = FakeScheduler()
    store, item = add_schedule(config, scheduler=scheduler)
    assert scheduler.installed["sch_01"][0] == "매일 06:00" and item["order"]["late_until"] == "12:00"
    assert item["order"]["output_dir"].endswith(os.path.join("결과", "아침소식")) and why_not_allowed(config, item) == ""
    # OS 에는 번호만. 주제 · 찾는 말은 들어가지 않음
    assert "경제" not in " ".join(scheduler.installed["sch_01"][1])


@pytest.mark.parametrize("change", [
    lambda order: order["topics"][0]["keywords"].append("사내 비밀"),
    lambda order: order["topics"][1].update(sites=["https://other.test/"]),
    lambda order: order["topics"][0].update(range="sites", sites=["https://econ.test/"]),
    lambda order: order.update(output_dir="/tmp/other"),
    lambda order: order.update(outputs=["html"]),
    lambda order: order.update(every="매일 03:00"),
])
async def test_changed_order_stops_before_going_out(config, sites, change):
    store, item = add_schedule(config)
    order = copy.deepcopy(item["order"])
    change(order)
    store.change("sch_01", {"order": order})
    hands, book = Hands(sites), Notebook()
    outcome = await run(config, store, store.get("sch_01"), hands, book=book)
    assert outcome.status == "refused" and sites.requests == [] and hands.llm.questions == []
    kept = store.get("sch_01")
    assert kept["is_on"] is False and kept["needs_consent"] is True and "바뀌었습니다" in kept["paused"]
    assert len(hands.alerts) == 1 and "멈췄습니다" in hands.alerts[0][0] and book.rows[0]["status"] == "refused"
    assert [card["level"] for card in care_store(config).cards()] == ["notice"]
    # 지문까지 맞춰 고쳐도 설정과 맞지 않는 폴더는 안 됨
    order["output_dir"] = "/tmp/other"
    store.change("sch_01", {"order": order, "every": order["every"], "consent": {"sha": order_sha(order)}, "is_on": True})
    assert why_not_allowed(config, store.get("sch_01")) != ""


def test_changed_recipe_or_policy_needs_consent(config, tmp_path):
    folder = tmp_path / "recipes" / "내조사"
    folder.mkdir(parents=True)
    text = "---\nname: 내조사\ndescription: 시험\nkind: research\n---\n숫자가 있는 글을 먼저 본다.\n"
    (folder / "SKILL.md").write_text(text, encoding="utf-8")
    config["recipes"]["dirs"].append(str(tmp_path / "recipes"))
    store, item = add_schedule(config, recipe="내조사")
    assert why_not_allowed(config, item) == ""
    (folder / "SKILL.md").write_text(text + "광고도 넣는다.\n", encoding="utf-8")
    assert "레시피가 바뀌었습니다: 내조사" in why_not_allowed(config, item)
    (folder / "SKILL.md").write_text(text, encoding="utf-8")
    config["research"]["allowed_ranges"] = ["sites"]                        # 관리자가 범위를 좁힘
    assert "관리자가 허락한 범위" in why_not_allowed(config, item)


@pytest.mark.parametrize("values, words", [
    ({"topics": []}, "주제를 하나"), ({"topics": [BASEBALL, BASEBALL]}, "같은 이름"), ({"outputs": ["audio"]}, "html"), ({"minutes": 30}, "음성 길이"),
    ({"every": "가끔"}, "주기"), ({"late_until": "25:00"}, "늦어도"), ({"topics": [{**ECONOMY, "sites": ["모르는 곳"]}]}, "사이트 주소"), ({"recipe": "하던일확인"}, "조사 보고 레시피가 아닙니다"),
    ({"name": "../../밖"}, None),
])
def test_wrong_orders(config, values, words):
    given = {"name": "아침", "every": "매일 06:00", "topics": [BASEBALL], **values}
    if words is None:
        folder = make_order(config, given)["output_dir"]                    # 이름으로 폴더를 벗어나지 못함
        assert os.path.dirname(folder) == config["schedule"]["output_dir"]
        return
    with pytest.raises(ConfigError, match=words):
        make_order(config, given)


def test_settings_are_checked(tmp_path):
    for wrong in [{"enabled": "yes"}, {"search": "google"}, {"allowed_ranges": []}, {"timeout_sec": 5}, {"late_until": "낮"}, {"search": "searxng", "search_url": ""}]:
        with pytest.raises(ConfigError):
            research_settings({"research": {**research_config(tmp_path)["research"], **wrong}})
    assert research_settings({})["enabled"] is False


#######################################################################################################
# 만들기
#######################################################################################################
async def test_report_audio_card_and_record(config, sites):
    store, item = add_schedule(config)
    hands, book, steps = Hands(sites), Notebook(), []
    outcome = await run(config, store, item, hands, book=book, on_progress=lambda progress: steps.append(progress.text()))
    assert outcome.status == "ok" and outcome.counts == {"프로야구": 2, "경제": 2}
    folder = item["output_dir"]
    assert sorted(os.listdir(folder)) == ["아침소식_2027-01-02.html", "아침소식_2027-01-02.m4a"]
    page = open(outcome.files["html"], encoding="utf-8").read()
    assert "아침소식_2027-01-02.m4a" in page.replace("%EC", "%EC") or "<audio" in page
    assert steps[0] == "프로야구 · 새 글 찾기" and "음성 만들기" in steps and any("요약 4/4" in step for step in steps)
    assert hands.alerts == [("조사 보고가 나왔습니다: 아침소식", "프로야구 2 · 경제 2")]
    card = care_store(config).cards()[0]
    assert card["source"] == "research" and card["actions"] == ["report"] and card["ref"] == "sch_01"
    # 기록에는 서버 이름 · 수만 (FR-022)
    row = book.rows[0]
    assert row["items"] == 4 and row["saved"] == ["html", "audio"] and "econ.test" in row["sites"] and "경제" not in str(row["sites"])
    # 같은 날 다시 불려도 두 번 만들지 않음
    again = await run(config, store, item, hands, now=NOW + timedelta(minutes=40))
    assert again.status == "skipped_done" and len(os.listdir(folder)) == 2


async def test_second_day_has_no_old_news(config, sites):
    store, item = add_schedule(config, topics=[ECONOMY])
    hands = Hands(sites)
    while (await run(config, store, item, hands, scheduled=False)).counts.get("경제", 0) > 0:
        pass                                                                # 새 글이 없어질 때까지
    last = await run(config, store, item, hands, now=NOW + timedelta(days=1))
    assert last.status == "ok" and last.counts == {"경제": 0} and "audio" not in last.files and "html" in last.files
    assert hands.alerts[-1][1] == "새로 볼 만한 글이 없습니다" and store.get("sch_01")["fails"] == 0


async def test_audio_failure_keeps_report(config, sites):
    async def broken(**_):
        raise SpeakError("메모리가 모자라 만들지 않았습니다")
    store, item = add_schedule(config)
    hands = Hands(sites, audio=broken)
    outcome = await run(config, store, item, hands)
    assert outcome.status == "ok" and list(outcome.files) == ["html"] and "메모리가 모자라" in hands.alerts[0][1]


async def test_audio_tool_is_off(config, sites):
    config["tools"]["audio"]["off_reason"] = "음성 도구가 꺼져 있음"
    store, item = add_schedule(config)
    outcome = await run(config, store, item, Hands(sites))
    assert "꺼져 있음" in outcome.message and list(outcome.files) == ["html"]


async def test_without_search_uses_chosen_sites(config, sites):
    store, item = add_schedule(config)
    outcome = await run(config, store, item, Hands(sites, has_search=False))
    assert outcome.status == "ok" and outcome.counts["경제"] == 2 and outcome.counts["프로야구"] == 0
    assert "검색 서비스" in open(outcome.files["html"], encoding="utf-8").read()
    config["research"]["search"] = ""
    assert "검색 서비스를 정하지 않아" in search_state(config)["reason"]


async def test_once_is_used_only_once(config, sites):
    scheduler = FakeScheduler()
    store, item = add_schedule(config, scheduler=scheduler, every="")
    assert scheduler.installed == {} and item["order"]["late_until"] == ""
    assert (await run(config, store, item, Hands(sites), scheduled=False)).status == "ok"
    assert (await run(config, store, item, Hands(sites), scheduled=False)).status == "refused"


async def test_stop_while_making_audio(config, sites):
    import asyncio
    pressed = []

    async def slow(**_):
        pressed.append(True)
        await asyncio.sleep(30)
    store, item = add_schedule(config)
    outcome = await run(config, store, item, Hands(sites, audio=slow), scheduled=False, is_stopped=lambda: len(pressed) > 0)
    assert outcome.status == "ok" and "멈춰서" in outcome.message and list(outcome.files) == ["html"]


#######################################################################################################
# 늦음 · 실패 (FR-005 · FR-032)
#######################################################################################################
async def test_late_until(config, sites):
    store, item = add_schedule(config)
    late = await run(config, store, item, Hands(sites), now=NOW.replace(hour=12, minute=1))
    assert late.status == "skipped_late" and sites.requests == []
    assert (await run(config, store, item, Hands(sites), now=NOW.replace(hour=11, minute=59))).status == "ok"
    # 저녁 예약에는 '낮 12시까지' 가 뜻이 없음
    assert make_order(config, {"name": "저녁", "every": "매일 18:00", "topics": [BASEBALL]})["late_until"] == ""


class BrokenLlm(FakeLlm):
    def ask(self, rules, question, max_tokens):
        raise PortError("llm", "모델 서버에 연결할 수 없음")


async def test_broken_model_is_a_failure(config, sites):
    store, item = add_schedule(config)
    outcome = await run(config, store, item, Hands(sites, llm=BrokenLlm()))
    assert outcome.status == "error" and "모델 서버" in outcome.message and not os.path.exists(item["output_dir"])
    assert (await run(config, store, item, Hands(sites), scheduled=False)).counts == {"프로야구": 2, "경제": 2}          # 실패한 날의 글은 '본 글' 이 아님


async def test_three_bad_days_pause(config, sites):
    store, item = add_schedule(config, topics=[BASEBALL])                   # 웹에서만 찾는데 검색 서비스가 안 됨
    hands = Hands(sites, has_search=False)
    for day in range(3):
        outcome = await run(config, store, item, hands, now=NOW + timedelta(days=day))
        assert outcome.status == "error"
    assert len(hands.waits) == 3                                            # 날마다 한 번씩만 다시 함
    kept = store.get("sch_01")
    assert kept["is_on"] is False and "3번 이어 실패" in kept["paused"] and "쉬게 했습니다" in hands.alerts[-1][0] and len(hands.alerts) == 3
    assert (await run(config, store, kept, hands, now=NOW + timedelta(days=3))).status == "skipped_off"


async def test_only_one_runs_at_a_time(config, sites):
    store, item = add_schedule(config)
    with schedule_lock(store, "sch_01") as is_mine:
        assert is_mine and (await run(config, store, item, Hands(sites))).status == "skipped_running"


def test_missed_reports(config):
    store, item = add_schedule(config)
    store.change("sch_01", {"created": (NOW - timedelta(days=1)).isoformat()})
    assert missed_reports(store.items(), now=NOW + timedelta(minutes=5)) == []              # OS 가 부를 틈
    assert missed_reports(store.items(), now=NOW + timedelta(hours=2)) == ["sch_01"]
    assert missed_reports(store.items(), now=NOW + timedelta(hours=7)) == []                # 늦어도 12시
    store.change("sch_01", {"created": (NOW + timedelta(hours=1)).isoformat()})             # 06:00 이 지난 뒤 만든 예약
    assert missed_reports(store.items(), now=NOW + timedelta(hours=2)) == []


def test_off_means_nothing(config, sites):
    config["research"]["enabled"] = False

    async def never(**_):
        raise AssertionError("돌면 안 됨")
    run_missed(config, recorder=None, run=never)
    assert not os.path.exists(config["research"]["file"])


#######################################################################################################
# 옛 예약은 그대로 (FR-003)
#######################################################################################################
async def test_old_schedules_cannot_write(config):
    store = make_store(config)
    old = store.add(question="규정 요약", every="매일 09:00", output_dir="/tmp/x", os_name="fake")
    assert "order" not in old and "consent" not in old and missed_reports(store.items(), now=NOW) == []
    _, item = add_schedule(config)
    with pytest.raises(AssertionError):
        await run_schedule(make_agent=None, item=item, store=store, recorder=None, now=NOW)


def test_edit_keeps_number_and_undo(config):
    class Broken(FakeScheduler):
        def install(self, **_):
            from da_app.schedule import SchedulerError
            raise SchedulerError("등록 실패")
    store, item = add_schedule(config)
    order = make_order(config, {"name": "아침소식", "every": "매일 07:00", "topics": [BASEBALL]})
    with pytest.raises(Exception, match="등록 실패"):
        put_schedule(config, store=store, order=order, old=item, scheduler=Broken())
    assert store.get("sch_01")["every"] == "매일 06:00" and why_not_allowed(config, store.get("sch_01")) == ""
    assert put_schedule(config, store=store, order=order, old=item, scheduler=FakeScheduler())["id"] == "sch_01" and len(store.items()) == 1
