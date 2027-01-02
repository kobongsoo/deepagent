#----------------------------------------------------------------------
# 예약 · 반복 질의 시험 (DA-011) — 가짜 스케줄러 · 가짜 에이전트로
#----------------------------------------------------------------------
import json
import os
import plistlib
import stat
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from xml.etree import ElementTree

import pytest

from da_app.output import run_with_log
from da_app.recipes import open_read_only_recipe           # [bong][2026-12-24] DA-013 2단계
from da_app.schedule import (CronScheduler, LaunchdScheduler, ScheduleStore, SchedulerError, SchtasksScheduler,
                             format_result_md, latest_due, parse_every, run_schedule)
from da_app.schedule.runner import _try_lock, _unlock
from da_app.schedule_cli import (make_store, protected_paths, schedule_add, schedule_argv, schedule_list, schedule_rm,
                                 schedule_settings)
from da_core import AgentResult, Evidence
from test_recipes import write_recipe

KST = timezone(timedelta(hours=9))
SECRET_QUESTION = "비밀 사업 '가나다' 의 이번 주 바뀐 규정을 요약해줘"


#######################################################################################################
# 주기 해석 (T007)
#######################################################################################################
@pytest.mark.parametrize("text, expected", [
    ("매일 18:30", ("daily", 18, 30, 0, 0, "매일 18:30")),
    ("월 09:00", ("weekly", 9, 0, 0, 0, "매주 월 09:00")),
    ("매주 금요일  7:05", ("weekly", 7, 5, 4, 0, "매주 금 07:05")),
    ("매월 1일 08:00", ("monthly", 8, 0, 0, 1, "매월 1일 08:00")),
    ("매월 28일 23:59", ("monthly", 23, 59, 0, 28, "매월 28일 23:59")),
])
def test_parse_every(text, expected):
    every = parse_every(text)
    assert (every.kind, every.hour, every.minute, every.weekday, every.day, every.text()) == expected
    assert parse_every(every.text()) == every                          # 저장한 글을 다시 읽어도 같음


@pytest.mark.parametrize("text", ["매일 24:00", "월 9시", "매월 31일 08:00", "매월 0일 08:00", "*/5 * * * *", "", "화요일"])
def test_parse_every_rejects(text):
    with pytest.raises(ValueError):
        parse_every(text)


def test_latest_due():
    now = datetime(2026, 12, 21, 10, 0, tzinfo=KST)                    # 월요일 10:00
    assert latest_due(parse_every("매일 09:00"), now) == now.replace(hour=9)
    assert latest_due(parse_every("매일 10:00"), now) == now           # 같은 분이면 지금
    assert latest_due(parse_every("매일 11:00"), now) == datetime(2026, 12, 20, 11, 0, tzinfo=KST)
    assert latest_due(parse_every("월 09:00"), now) == datetime(2026, 12, 21, 9, 0, tzinfo=KST)
    assert latest_due(parse_every("월 11:00"), now) == datetime(2026, 12, 14, 11, 0, tzinfo=KST)
    assert latest_due(parse_every("금 09:00"), now) == datetime(2026, 12, 18, 9, 0, tzinfo=KST)
    assert latest_due(parse_every("매월 25일 09:00"), now) == datetime(2026, 11, 25, 9, 0, tzinfo=KST)
    january = datetime(2027, 1, 3, 8, 0, tzinfo=KST)
    assert latest_due(parse_every("매월 5일 09:00"), january) == datetime(2026, 12, 5, 9, 0, tzinfo=KST)   # 해 넘김


#######################################################################################################
# 예약 파일 (T009)
#######################################################################################################
def test_store_add_remove_numbers_and_permission(tmp_path):
    store = ScheduleStore(str(tmp_path / "d" / "schedules.json"))
    assert store.items() == []
    first = store.add(question="질문1", every="매일 09:00", output_dir="/x", os_name="cron")
    second = store.add(question="질문2", every="매일 10:00", output_dir="/x", os_name="cron")
    assert (first["id"], second["id"]) == ("sch_01", "sch_02")
    assert store.remove("sch_01") is True and store.remove("sch_01") is False
    assert store.add(question="질문3", every="매일 11:00", output_dir="/x", os_name="cron")["id"] == "sch_03"   # 지운 번호 안 씀
    assert [item["id"] for item in store.items()] == ["sch_02", "sch_03"]
    store.set_last("sch_02", {"status": "ok"})
    assert store.get("sch_02")["last"] == {"status": "ok"} and store.get("sch_99") is None
    assert os.name == "nt" or stat.S_IMODE(os.stat(store.path).st_mode) == 0o600      # 윈도우는 사용자 폴더의 권한을 따름
    assert [name for name in os.listdir(tmp_path / "d") if name.endswith(".tmp")] == []     # 임시 파일 안 남음


def test_store_broken_file_is_not_overwritten(tmp_path):
    path = tmp_path / "schedules.json"
    path.write_text("{깨짐", encoding="utf-8")
    store = ScheduleStore(str(path))
    with pytest.raises(ValueError):
        store.add(question="q", every="매일 09:00", output_dir="/x", os_name="cron")
    assert path.read_text(encoding="utf-8") == "{깨짐"


#######################################################################################################
# OS 스케줄러 (T013 · T014 · T015 · T020) — 등록 명령에 질문 글이 없음 (FR-007)
#######################################################################################################
class FakeRun:
    # 명령을 적어 두고, 정한 답을 돌려줌
    def __init__(self, answers=None):
        self.calls:list = []
        self.answers = answers or {}
        self.crontab = ""

    def __call__(self, command, input_text=None):
        self.calls.append((command, input_text))
        if command[:2] == ["crontab", "-l"]:
            if self.crontab == "":
                return 1, "", "no crontab for bong"
            return 0, self.crontab, ""
        if command[:2] == ["crontab", "-"]:
            self.crontab = input_text
            return 0, "", ""
        return self.answers.get(command[1] if len(command) > 1 else command[0], (0, "", ""))


not_windows = pytest.mark.skipif(os.name == "nt", reason="맥의 예약 방식")
ARGV = ["/opt/deepagent/.venv/bin/deepagent", "schedule", "run", "sch_01", "--scheduled", "--quiet"]


@not_windows
def test_launchd_plist_and_install(tmp_path):
    run = FakeRun()
    scheduler = LaunchdScheduler(agents_dir=str(tmp_path), run=run)
    scheduler.install(schedule_id="sch_01", every=parse_every("월 09:30"), argv=ARGV, workdir="/w", log_path="/l/s.log")
    path = scheduler.plist_path("sch_01")
    raw = open(path, "rb").read()
    content = plistlib.loads(raw)
    assert content["Label"] == "com.deepagent.sch_01" and content["ProgramArguments"] == ARGV
    assert content["StartCalendarInterval"] == {"Hour": 9, "Minute": 30, "Weekday": 1}     # launchd 는 일=0
    assert content["WorkingDirectory"] == "/w" and content["StandardErrorPath"] == "/l/s.log"
    assert "비밀" not in raw.decode("utf-8")
    assert ["launchctl", "bootstrap", scheduler.domain, path] in [call[0] for call in run.calls]
    assert scheduler.is_installed("sch_01")
    scheduler.remove("sch_01")
    assert not os.path.exists(path) and not scheduler.is_installed("sch_01")
    assert LaunchdScheduler.calendar(parse_every("일 07:00"))["Weekday"] == 0
    assert LaunchdScheduler.calendar(parse_every("매월 3일 07:00")) == {"Hour": 7, "Minute": 0, "Day": 3}


@not_windows
def test_launchd_install_failure_leaves_no_plist(tmp_path):
    scheduler = LaunchdScheduler(agents_dir=str(tmp_path), run=FakeRun({"bootstrap": (5, "", "Input/output error")}))
    with pytest.raises(SchedulerError):
        scheduler.install(schedule_id="sch_01", every=parse_every("매일 09:00"), argv=ARGV, workdir="/w", log_path="/l")
    assert os.listdir(tmp_path) == []


def test_cron_line_install_replace_remove():
    run = FakeRun()
    run.crontab = "0 1 * * * /usr/bin/backup # 다른 사람 줄\n"
    scheduler = CronScheduler(run=run)
    argv = ["/home/u/deep agent/.venv/bin/deepagent", "schedule", "run", "sch_01", "--scheduled"]
    scheduler.install(schedule_id="sch_01", every=parse_every("금 18:05"), argv=argv, workdir="/home/u/deep agent",
                      log_path="/home/u/logs/schedule-sch_01.log")
    lines = run.crontab.strip().split("\n")
    assert lines[0] == "0 1 * * * /usr/bin/backup # 다른 사람 줄"                  # 남의 줄은 그대로
    assert lines[1] == ("5 18 * * 5 cd '/home/u/deep agent' && '/home/u/deep agent/.venv/bin/deepagent' schedule run "
                        "sch_01 --scheduled >> /home/u/logs/schedule-sch_01.log 2>&1 # deepagent:sch_01")
    # 같은 ID 로 다시 등록하면 줄을 바꿈 (둘이 되지 않음)
    scheduler.install(schedule_id="sch_01", every=parse_every("매월 2일 07:00"), argv=argv, workdir="/w", log_path="/l")
    assert run.crontab.count("# deepagent:sch_01") == 1 and "0 7 2 * * cd /w" in run.crontab
    assert scheduler.is_installed("sch_01") and not scheduler.is_installed("sch_02")
    scheduler.remove("sch_01")
    assert run.crontab == "0 1 * * * /usr/bin/backup # 다른 사람 줄\n"
    assert "%" not in CronScheduler.line("sch_09", parse_every("매일 01:00"), ["/a%b"], "/w", "/l").replace("\\%", "")


def test_cron_empty_crontab_and_errors():
    run = FakeRun()
    scheduler = CronScheduler(run=run)
    assert scheduler.is_installed("sch_01") is False                  # crontab 이 아직 없음
    broken = CronScheduler(run=lambda command, input_text=None: (1, "", "permission denied"))
    with pytest.raises(SchedulerError):
        broken.is_installed("sch_01")


# [bong][2026-12-23] 작업 정의(XML)로 등록 — 배터리에서도 실행 · 창 없음 · 기록 파일 (윈도우 실기에서 고침)
def test_schtasks_xml():
    scheduler = SchtasksScheduler(run=FakeRun())
    argv = [r"C:\내 & 폴더\pythonw.exe", "-m", "da_app", "schedule", "run", "sch_01", "--scheduled"]

    def parts(every_text):
        text = scheduler.task_xml(every=parse_every(every_text), argv=argv, workdir=r"C:\내 & 폴더", log_path=r"C:\내 & 폴더\a.log")
        root = ElementTree.fromstring(text.encode("utf-16"))
        return {element.tag.split("}")[1]: (element.text or "").strip() for element in root.iter()}
    values = parts("수 08:15")
    assert values["Command"] == argv[0] and values["WorkingDirectory"] == r"C:\내 & 폴더"
    assert values["Arguments"] == '-m da_app schedule run sch_01 --scheduled --log-file "C:\\내 & 폴더\\a.log"'
    assert values["DisallowStartIfOnBatteries"] == values["StopIfGoingOnBatteries"] == values["StartWhenAvailable"] == "false"
    assert values["RunLevel"] == "LeastPrivilege" and "Wednesday" in values and "Monday" not in values
    assert values["StartBoundary"].endswith("T08:15:00")
    monthly = parts("매월 9일 01:00")
    assert monthly["Day"] == "9" and "January" in monthly and "December" in monthly
    assert parts("매일 01:00")["DaysInterval"] == "1"


def test_schtasks_install_leaves_no_file():
    seen:list = []

    def run(command, input_text=None):
        path = command[command.index("/XML") + 1]
        with open(path, encoding="utf-16") as f:
            seen.append((command[:4], path, f.read()))
        return (0, "", "") if len(seen) == 1 else (1, "", "거부")
    scheduler = SchtasksScheduler(run=run)
    values = {"schedule_id": "sch_01", "every": parse_every("매일 01:00"), "argv": ["pythonw.exe"], "workdir": "w", "log_path": "l"}
    scheduler.install(**values)
    with pytest.raises(SchedulerError, match="거부"):
        scheduler.install(**values)
    assert seen[0][0] == ["schtasks", "/Create", "/TN", r"deepagent\sch_01"] and "비밀" not in seen[0][2]
    assert not any(os.path.exists(path) for _, path, _ in seen)


def test_windows_runs_without_a_window(tmp_path, monkeypatch):
    for name in ["python.exe", "pythonw.exe"]:
        (tmp_path / name).write_text("", encoding="utf-8")
    monkeypatch.setattr("da_app.schedule_cli.sys", SimpleNamespace(platform="win32", executable=str(tmp_path / "python.exe"), argv=["x"]))
    assert schedule_argv("sch_01")[:3] == [str(tmp_path / "pythonw.exe"), "-m", "da_app"]


# 창이 없는 실행도 결과와 오류를 파일에 남김
def test_log_file_keeps_errors(tmp_path):
    path = tmp_path / "logs" / "a.log"

    def fail():
        print("하는 중")
        raise RuntimeError("서버 꺼짐")
    assert run_with_log(path=str(path), run=lambda: 0) == 0 and run_with_log(path=str(path), run=fail) == 1
    text = path.read_text(encoding="utf-8")
    assert text.count("시작") == 2 and "끝 (코드 0)" in text and "서버 꺼짐" in text and "하는 중" in text


#######################################################################################################
# 실행 (T010 · T012) — 읽기 전용 · 문서중앙화 뺌 · 승인 없음 · 결과 md · 덮어쓰기 없음 · 겹침 · 늦음
#######################################################################################################
class FakeAgent:
    def __init__(self, result:AgentResult):
        self.result = result
        self.questions:list = []

    async def ask(self, question:str, topic:str | None=None)->AgentResult:
        self.topic = topic
        self.questions.append(question)
        return self.result


class FakeRecorder:
    def __init__(self):
        self.rows:list = []

    def write(self, question, result, schedule_id="", recipe=None):
        self.recipe = recipe
        self.rows.append((question, result.run_id, schedule_id))


@pytest.fixture
def runner_setup(tmp_path):
    store = ScheduleStore(str(tmp_path / "store" / "schedules.json"))
    item = store.add(question=SECRET_QUESTION, every="매주 월 09:00", output_dir=str(tmp_path / "out"), os_name="launchd")
    result = AgentResult(run_id="3f2a00", answer="숙박비 한도가 7만원으로 바뀌었습니다 [d_12]", elapsed_sec=4.2,
                         evidence=[Evidence(doc_id="d_12", title="여비 규정", section_path="3장 숙박", page=5)],
                         citation_ok=True)
    agent = FakeAgent(result)
    made:list = []

    def make_agent(approver=None, read_only=False, without=None, **options):       # [bong][2026-12-24] options = {'recipe'} (DA-013)
        made.append({"approver": approver, "read_only": read_only, "without": without, **options})
        return agent
    return SimpleNamespace(store=store, item=item, agent=agent, made=made, make_agent=make_agent, recorder=FakeRecorder(),
                           out=tmp_path / "out")


async def test_run_saves_result_md(runner_setup):
    s = runner_setup
    now = datetime(2026, 12, 28, 9, 0, 30, tzinfo=KST)
    outcome = await run_schedule(make_agent=s.make_agent, item=s.item, store=s.store, recorder=s.recorder, now=now,
                                 scheduled=True, notify=lambda text: None)
    assert outcome.status == "ok"
    assert s.made == [{"approver": None, "read_only": True, "without": ["mpower", "mpower_save"]}]   # FR-002 · 003
    assert outcome.file_path == str(s.out / "sch_01_20261228-0900.md")
    text = open(outcome.file_path, encoding="utf-8").read()
    assert text.startswith("# 예약 sch_01 결과 — 2026-12-28 09:00\n")
    assert f'- 질문: {SECRET_QUESTION}' in text and "run_id 3f2a00" in text and "예약 실행은 읽기만 합니다" in text
    assert "## 답\n\n숙박비 한도가 7만원으로 바뀌었습니다 [d_12]" in text
    assert "- [d_12] 여비 규정 > 3장 숙박 · 5쪽" in text
    assert s.recorder.rows == [(SECRET_QUESTION, "3f2a00", "sch_01")]                              # FR-005
    assert s.store.get("sch_01")["last"]["status"] == "ok" and s.store.get("sch_01")["last"]["run_id"] == "3f2a00"

    # 같은 분에 또 돌아도 덮어쓰지 않음 (FR-004)
    again = await run_schedule(make_agent=s.make_agent, item=s.item, store=s.store, recorder=s.recorder, now=now,
                               notify=lambda text: None)
    assert again.file_path == str(s.out / "sch_01_20261228-0900-2.md")
    assert sorted(os.listdir(s.out)) == ["sch_01_20261228-0900-2.md", "sch_01_20261228-0900.md"]


async def test_run_skips_late_only_when_scheduled(runner_setup):
    s = runner_setup
    late = datetime(2026, 12, 28, 9, 40, tzinfo=KST)                   # 40분 늦게 깨어남
    outcome = await run_schedule(make_agent=s.make_agent, item=s.item, store=s.store, recorder=s.recorder, now=late,
                                 scheduled=True, skip_if_late_min=15, notify=lambda text: None)
    assert outcome.status == "skipped_late" and s.made == [] and not s.out.exists()
    assert s.store.get("sch_01")["last"]["status"] == "skipped_late"
    manual = await run_schedule(make_agent=s.make_agent, item=s.item, store=s.store, recorder=s.recorder, now=late,
                                scheduled=False, notify=lambda text: None)
    assert manual.status == "ok"                                       # 사람이 돌린 것은 언제든


async def test_run_skips_when_already_running(runner_setup):
    s = runner_setup
    lock = _try_lock(os.path.join(os.path.dirname(s.store.path), "locks", "sch_01.lock"))
    try:
        outcome = await run_schedule(make_agent=s.make_agent, item=s.item, store=s.store, recorder=s.recorder,
                                     now=datetime(2026, 12, 28, 9, 0, tzinfo=KST), notify=lambda text: None)
    finally:
        _unlock(lock)
    assert outcome.status == "skipped_running" and s.made == []         # FR-008


async def test_run_records_connection_error(runner_setup):
    s = runner_setup
    s.agent.result = AgentResult(run_id="e1", status="error", is_connection_error=True,
                                 error="생성 모델 서버에 연결할 수 없음:http://localhost:8085/v1")
    outcome = await run_schedule(make_agent=s.make_agent, item=s.item, store=s.store, recorder=s.recorder,
                                 now=datetime(2026, 12, 28, 9, 0, tzinfo=KST), notify=lambda text: None)
    text = open(outcome.file_path, encoding="utf-8").read()
    assert outcome.status == "error" and "- 상태: error" in text and "연결할 수 없음" in text and "(답 없음)" in text
    assert s.recorder.rows[0][2] == "sch_01"


# [bong][2026-12-29] 같은 동영상을 두 시간에서 찾아도 근거는 한 줄
def test_format_result_md_same_evidence_once():
    evidence = [Evidence(doc_id="d_1", title="동물원", found_ms=0), Evidence(doc_id="d_1", title="동물원", found_ms=9000), Evidence(doc_id="d_1", title="동물원", section_path="3절")]
    text = format_result_md(item={"id": "sch_02", "question": "q", "every": "매일 09:00"}, result=AgentResult(answer="a", evidence=evidence),
                            started=datetime(2026, 12, 21, 9, 0, tzinfo=KST))
    assert text.count("- [d_1] 동물원") == 2 and "> 3절" in text


def test_format_result_md_without_evidence():
    item = {"id": "sch_02", "question": "q", "every": "매일 09:00"}
    text = format_result_md(item=item, result=AgentResult(answer="a", citation_ok=False, bad_citations=["d_x"]),
                            started=datetime(2026, 12, 21, 9, 0, tzinfo=KST))
    assert "(인용한 문서 없음)" in text and "도구 결과에 없는 근거를 인용함 (d_x)" in text


#######################################################################################################
# 등록 · 목록 · 지우기 (T016 · T018 · T019) — 가짜 스케줄러로
#######################################################################################################
class FakeScheduler:
    name = "fake"

    def __init__(self, fail:bool=False):
        self.installed:dict = {}
        self.fail = fail

    def install(self, schedule_id, every, argv, workdir, log_path):
        if self.fail:
            raise SchedulerError("등록 실패 (시험)")
        self.installed[schedule_id] = argv

    def remove(self, schedule_id):
        self.installed.pop(schedule_id, None)

    def is_installed(self, schedule_id):
        return schedule_id in self.installed


def _config(tmp_path)->dict:
    return {"tools": {"create": {"output_dir": str(tmp_path / "docs")}}, "trace": {"dir": str(tmp_path / "logs")},
            "schedule": {"file": str(tmp_path / "s" / "schedules.json"), "output_dir": str(tmp_path / "result")}}


def _args(**values):
    base = {"question": SECRET_QUESTION, "every": "월 09:00", "config": None, "json": False, "schedule_id": "", "recipe": ""}
    base.update(values)
    return SimpleNamespace(**base)


def test_settings_default_output_dir(tmp_path, monkeypatch):
    settings = schedule_settings(_config(tmp_path))
    assert settings["output_dir"] == os.path.realpath(tmp_path / "result") and settings["skip_if_late_min"] == 15
    monkeypatch.setattr("da_app.schedule_cli.protected_paths", lambda **kwargs: [])
    config = _config(tmp_path)
    config["schedule"]["output_dir"] = ""
    assert schedule_settings(config)["output_dir"] == os.path.realpath(os.path.expanduser("~/deepagent/예약결과"))


#----------------------------------------------------------------------
# 맥 보호 폴더 (문서 · 데스크탑 · 다운로드 · iCloud) — 예약 실행이 열면 허락을 기다리며 멈춤 → 미리 거부
#----------------------------------------------------------------------
def test_protected_paths_on_mac():
    config = {"tools": {"enabled": ["read", "shell", "create"],
                        "read": {"read_roots": ["~/Documents/문서", "/Volumes/data/dataset"]},
                        "shell": {"read_roots": ["/Users/u/Desktop"]},
                        "create": {"output_dir": "~/Documents/deepagent"},           # 예약 실행에서 만들지 않는 블록
                        "off": {"read_roots": ["~/Downloads"]}}}                     # 꺼진 블록은 안 봄
    found = protected_paths(config=config, output_dir="~/deepagent/예약결과", platform="darwin", home="/Users/u")
    assert found == ["[tools.read].read_roots: ~/Documents/문서", "[tools.shell].read_roots: /Users/u/Desktop"]
    assert protected_paths(config={}, output_dir="/Users/u/Library/Mobile Documents/x", platform="darwin",
                           home="/Users/u") == ["[schedule].output_dir: /Users/u/Library/Mobile Documents/x"]
    assert protected_paths(config={}, output_dir="/Users/u/Documents2/x", platform="darwin", home="/Users/u") == []
    assert protected_paths(config=config, output_dir="~/Documents/x", platform="linux", home="/home/u") == []


def test_settings_refuses_protected(tmp_path, monkeypatch):
    from da_core import ConfigError
    monkeypatch.setattr("da_app.schedule_cli.sys.platform", "darwin")
    config = _config(tmp_path)
    config["schedule"]["output_dir"] = "~/Documents/deepagent/예약결과"
    with pytest.raises(ConfigError, match="허락을 기다리며 멈춥니다"):
        schedule_settings(config)


# [bong][2027-01-02] 읽을 폴더가 기본값(~/Documents/…)인 맥에서도 목록 · 조사 보고 · 웹 화면은 됨. 질문 예약의 등록만 거절
def test_read_folder_does_not_block_list(tmp_path, monkeypatch):
    from da_app.web import SchedulePage
    from da_core import ConfigError
    monkeypatch.setattr("da_app.schedule_cli.sys.platform", "darwin")
    config = _config(tmp_path)
    config["tools"] = {"enabled": ["read"], "read": {"read_roots": ["~/Documents/문서"]}}
    with pytest.raises(ConfigError, match="read_roots"):
        schedule_settings(config)
    assert schedule_settings(config, reads_folders=False)["file"] == config["schedule"]["file"]
    assert make_store(config).items() == []
    SchedulePage(config=config, recorder=None)


def test_add_list_rm(tmp_path, capsys):
    config = _config(tmp_path)
    scheduler = FakeScheduler()
    asked:list = []

    def read_yes(prompt):
        asked.append(prompt)
        return True
    assert schedule_add(config=config, args=_args(), read_yes=read_yes, scheduler=scheduler, is_terminal=True) == 0
    assert schedule_add(config=config, args=_args(every="매일 18:30", question="둘째"), read_yes=read_yes,
                        scheduler=scheduler, is_terminal=True) == 0
    err = capsys.readouterr().err
    assert f'result{os.sep} 에 실행마다 새 md 파일' in err and "읽기 도구만" in err and len(asked) == 2
    argv = scheduler.installed["sch_01"]
    assert argv[-5:] == ["schedule", "run", "sch_01", "--scheduled", "--quiet"]
    assert all("비밀" not in part for part in argv) and os.path.isabs(argv[0])               # FR-007

    # 사용자가 OS 에서 직접 지운 예약은 목록에 표시 (US2-2)
    scheduler.installed.pop("sch_02")
    assert schedule_list(config=config, args=_args(), scheduler=scheduler) == 0
    out = capsys.readouterr().out.strip().split("\n")
    assert out[0].startswith("sch_01  매주 월 09:00") and "지난 실행 없음" in out[0] and "OS 등록 없음" not in out[0]
    assert out[1].startswith("sch_02  매일 18:30") and "OS 등록 없음" in out[1]

    # 지우기 (SC-004) — 결과 파일은 남김
    assert schedule_rm(config=config, args=_args(schedule_id="sch_01"), scheduler=scheduler) == 0
    assert "sch_01" not in scheduler.installed
    assert [item["id"] for item in ScheduleStore(config["schedule"]["file"]).items()] == ["sch_02"]
    assert schedule_rm(config=config, args=_args(schedule_id="sch_01"), scheduler=scheduler) == 1
    assert "지움: sch_01 (결과 파일은 남김:" in capsys.readouterr().out

    schedule_list(config=config, args=_args(json=True), scheduler=scheduler)
    rows = json.loads(capsys.readouterr().out)
    assert [(row["id"], row["os_installed"]) for row in rows] == [("sch_02", False)]


def test_add_refused_cases(tmp_path, capsys):
    config = _config(tmp_path)
    scheduler = FakeScheduler()
    store = ScheduleStore(config["schedule"]["file"])
    # 터미널이 아니면 거부
    assert schedule_add(config=config, args=_args(), read_yes=lambda p: True, scheduler=scheduler, is_terminal=False) == 1
    # 잘못된 주기
    assert schedule_add(config=config, args=_args(every="매시간"), read_yes=lambda p: True, scheduler=scheduler,
                        is_terminal=True) == 1
    # 사용자가 아니오
    assert schedule_add(config=config, args=_args(), read_yes=lambda p: False, scheduler=scheduler, is_terminal=True) == 0
    assert store.items() == [] and scheduler.installed == {}
    # OS 등록 실패면 예약 파일에도 남지 않음
    assert schedule_add(config=config, args=_args(), read_yes=lambda p: True, scheduler=FakeScheduler(fail=True),
                        is_terminal=True) == 1
    assert store.items() == []


def test_schedule_argv_with_config(tmp_path, monkeypatch):
    monkeypatch.setattr("sys.argv", ["/x/.venv/bin/python", "-m", "pytest"])
    argv = schedule_argv("sch_05", config_path="config/my.toml")
    assert argv[1:3] == ["-m", "da_app"] and argv[3:8] == ["schedule", "run", "sch_05", "--scheduled", "--quiet"]
    assert argv[-2] == "--config" and os.path.isabs(argv[-1])


#######################################################################################################
# [bong][2026-12-24] 레시피 예약 (DA-013 2단계) — 읽기만 하는 레시피만
#######################################################################################################
def _recipe_config(tmp_path)->dict:
    config = _config(tmp_path)
    config["recipes"] = {"dirs": [str(tmp_path / "레시피")]}
    config["tools"].update({"enabled": ["rag", "create", "index", "mpower"], "rag": {"block": "da_tool_rag:RagToolBlock"},
                            "index": {"block": "da_tool_index:IndexToolBlock"}, "mpower": {"block": "da_tool_mpower:MpowerToolBlock"}})
    config["tools"]["create"]["block"] = "da_tool_document:CreateToolBlock"
    return config


def test_add_recipe(tmp_path, capsys):
    config = _recipe_config(tmp_path)
    write_recipe(tmp_path / "레시피")
    scheduler = FakeScheduler()
    options = {"config": config, "read_yes": lambda prompt: True, "scheduler": scheduler, "is_terminal": True}
    assert schedule_add(args=_args(recipe="확인", question="의료비 비밀낱말"), **options) == 0
    shown = capsys.readouterr().err
    assert "레시피 확인" in shown and "search_docs" in shown and "의료비 비밀낱말" in shown
    assert schedule_add(args=_args(recipe="확인", question=""), **options) == 0                      # 덧붙일 말은 없어도 됨
    first, second = ScheduleStore(config["schedule"]["file"]).items()
    assert first["recipe"]["name"] == "확인" and len(first["recipe"]["sha"]) == 12 and first["question"] == "의료비 비밀낱말"
    assert second["question"] == ""
    assert all("비밀" not in part and "확인" not in part for part in scheduler.installed["sch_01"])   # OS 에는 예약 ID 만
    capsys.readouterr()
    assert schedule_list(config=config, args=_args(), scheduler=scheduler) == 0
    listed = capsys.readouterr().out
    assert "[레시피 확인] 의료비 비밀낱말" in listed


@pytest.mark.parametrize("tools, reason", [
    ("search_docs, create_document", "create_document"), ("index_documents", "index_documents"), ("mpower_search", "mpower_search"),
    ("bash", "꺼져 있음")])
def test_add_recipe_refused(tmp_path, capsys, tools, reason):
    config = _recipe_config(tmp_path)
    write_recipe(tmp_path / "레시피", tools=tools)
    asked:list = []
    code = schedule_add(config=config, args=_args(recipe="확인"), read_yes=asked.append, scheduler=FakeScheduler(), is_terminal=True)
    assert code == 1 and asked == [] and reason in capsys.readouterr().err
    assert ScheduleStore(config["schedule"]["file"]).items() == []


def test_add_without_recipe_needs_question(tmp_path):
    options = {"config": _recipe_config(tmp_path), "read_yes": lambda prompt: True, "scheduler": FakeScheduler(), "is_terminal": True}
    assert schedule_add(args=_args(question=""), **options) == 1
    assert schedule_add(args=_args(question="", recipe="없음"), **options) == 1


# 돌 때마다 레시피를 다시 읽고 다시 검사 => 등록한 뒤 저장 도구를 더했으면 돌지 않음
async def test_run_recipe(runner_setup, tmp_path):
    s = runner_setup
    config = _recipe_config(tmp_path)
    path = write_recipe(tmp_path / "레시피")
    sha = open_read_only_recipe(config=config, name="확인").sha
    item = {**s.item, "question": "의료비", "recipe": {"name": "확인", "sha": sha}}
    options = {"make_agent": s.make_agent, "item": item, "store": s.store, "recorder": s.recorder, "notify": lambda text: None,
               "now": datetime(2026, 12, 28, 9, 0, tzinfo=KST), "open_recipe": lambda name: open_read_only_recipe(config=config, name=name)}
    outcome = await run_schedule(**options)
    assert outcome.status == "ok" and s.made[0]["recipe"].name == "확인" and s.made[0]["read_only"] is True
    assert s.agent.questions[-1] == "'확인' 레시피를 단계대로 실행해 줘.\n덧붙인 말: 의료비" and s.agent.topic == "의료비"
    assert s.recorder.recipe == {"name": "확인", "sha": sha}
    text = open(outcome.file_path, encoding="utf-8").read()
    assert f'- 레시피: 확인 (지문 {sha})\n- 덧붙인 말: 의료비\n' in text and "바뀜" not in text

    # 단계만 고쳤으면 돌되, 바뀌었다고 결과에 적음
    path.write_text(path.read_text(encoding="utf-8").replace("1. 찾는다", "1. 꼼꼼히 찾는다"), encoding="utf-8")
    changed = await run_schedule(**options)
    assert changed.status == "ok" and "등록한 뒤 레시피 파일이 바뀜" in open(changed.file_path, encoding="utf-8").read()

    # 저장 도구를 더했거나 지웠으면 묻지 않고, 까닭을 결과 파일에 남김
    path.write_text(path.read_text(encoding="utf-8").replace("search_docs", "search_docs, create_document"), encoding="utf-8")
    refused = await run_schedule(**options)
    path.unlink()
    missing = await run_schedule(**options)
    assert len(s.made) == 2                                             # 에이전트를 만들지도 않음
    for outcome, reason in [(refused, "create_document"), (missing, "레시피가 없습니다")]:
        assert outcome.status == "error" and outcome.result.run_id != ""
        assert reason in open(outcome.file_path, encoding="utf-8").read()
    assert s.store.get("sch_01")["last"]["status"] == "error"


#######################################################################################################
# [bong][2027-01-02] 몇 분마다 (DA-050 T010)
#######################################################################################################
def test_every_minutes_on_three_systems(tmp_path):
    from da_app.schedule import every_minutes
    every = every_minutes(10)
    assert every.text() == "10분마다"
    launchd = LaunchdScheduler(agents_dir=str(tmp_path), run=lambda argv, text="": (0, "", ""))
    plist = plistlib.loads(launchd.plist_bytes(schedule_id="care", every=every, argv=["x"], workdir="/", log_path="/l"))
    assert plist["StartInterval"] == 600 and "StartCalendarInterval" not in plist
    xml = SchtasksScheduler().task_xml(every=every, argv=["x"], workdir="/", log_path="/l")
    assert "PT10M" in xml
    for wrong in [0, 7, 1440]:
        with pytest.raises(ValueError):
            every_minutes(wrong)
