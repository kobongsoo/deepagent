#----------------------------------------------------------------------
# OS 스케줄러에 예약 등록 · 지우기 · 확인 (DA-011)
# - 맥 launchd (~/Library/LaunchAgents/com.deepagent.<ID>.plist), 리눅스 cron (crontab 줄 끝 '# deepagent:<ID>'),
#   윈도우 작업 스케줄러 (작업 이름 deepagent\<ID>)
# - 등록하는 명령에는 실행 파일 절대 경로 · 예약 ID 만 넣는다. 질문 글 · 비밀값은 넣지 않는다 (FR-007)
# - 모두 사용자 영역이라 관리자 권한이 필요 없다
# - 확인(2026-12-21, 맥): launchd 작업은 외장 볼륨(/Volumes/…)의 가상환경도 돌리고, PATH 는 /usr/bin:/bin:/usr/sbin:/sbin 뿐
#   => 실행 파일은 절대 경로로, 작업 폴더를 지정한다
#
# 호출 예시
# scheduler = pick_scheduler()
# scheduler.install(schedule_id='sch_01', every=parse_every('월 09:00'), argv=[…], workdir='/…/deepagent', log_path='/…/logs/schedule-sch_01.log')
# scheduler.is_installed('sch_01') / scheduler.remove('sch_01')
#----------------------------------------------------------------------
import os
import plistlib
import shlex
import subprocess
import sys
import tempfile
from datetime import datetime
from xml.sax.saxutils import escape

from .timing import Every

__all__ = ["LaunchdScheduler", "CronScheduler", "SchtasksScheduler", "pick_scheduler", "run_command", "SchedulerError"]

LAUNCHD_PREFIX = "com.deepagent."            # launchd 작업 이름 앞부분
CRON_MARK = "# deepagent:"                   # crontab 줄 끝 표시
SCHTASKS_FOLDER = "deepagent"                # 작업 스케줄러 폴더


class SchedulerError(Exception):
    pass


#----------------------------------------------------------------------
# 명령 실행 (시험에서는 가짜로 바꿔 끼움)
# -in : command = ['launchctl', 'print', …], input_text = 표준 입력으로 줄 글
# -out: (code:int, stdout:str, stderr:str)
#----------------------------------------------------------------------
def run_command(command:list[str], input_text:str | None=None)->tuple[int, str, str]:
    # [bong][2026-12-23] 윈도우는 콘솔 글자표에 따라 schtasks 의 글을 못 읽을 수 있음 => 알림 글일 뿐이라 깨진 글자만 바꿈
    #   (리눅스의 crontab 은 읽은 글을 다시 쓰므로 바꾸면 안 됨)
    errors = "replace" if sys.platform == "win32" else "strict"
    try:
        completed = subprocess.run(command, input=input_text, capture_output=True, text=True, errors=errors, timeout=30)
    except (OSError, subprocess.TimeoutExpired) as e:
        return 127, "", str(e)
    return completed.returncode, completed.stdout, completed.stderr


#######################################################################################################
# 맥 — launchd
#######################################################################################################
class LaunchdScheduler:
    name = "launchd"

    # -option : agents_dir = plist 폴더 (default=~/Library/LaunchAgents), run = 명령 실행 함수
    def __init__(self, agents_dir:str="", run=run_command):
        if agents_dir == "":
            agents_dir = os.path.expanduser("~/Library/LaunchAgents")
        self.agents_dir = agents_dir
        self.run = run
        self.domain = f'gui/{os.getuid()}'                 # 지금 로그인한 사용자의 영역

    def _label(self, schedule_id:str)->str:
        return LAUNCHD_PREFIX + schedule_id

    def plist_path(self, schedule_id:str)->str:
        return os.path.join(self.agents_dir, self._label(schedule_id) + ".plist")

    # 주기 → StartCalendarInterval (launchd 의 요일은 일=0, 월=1 …)
    @staticmethod
    def calendar(every:Every)->dict:
        interval = {"Hour": every.hour, "Minute": every.minute}
        if every.kind == "weekly":
            interval["Weekday"] = (every.weekday + 1) % 7
        elif every.kind == "monthly":
            interval["Day"] = every.day
        return interval

    #------------------------------------------------------------------
    # plist 내용 => 질문 글은 넣지 않는다
    #------------------------------------------------------------------
    def plist_bytes(self, schedule_id:str, every:Every, argv:list[str], workdir:str, log_path:str)->bytes:
        content = {"Label": self._label(schedule_id), "ProgramArguments": argv, "WorkingDirectory": workdir,
                   "StandardOutPath": log_path, "StandardErrorPath": log_path, "ProcessType": "Background"}
        if every.kind == "minutes":                     # [bong][2027-01-02] 몇 분마다 (DA-050) => 자던 동안 밀린 것은 깨어나서 한 번만 돎
            content["StartInterval"] = every.step_min * 60
        else:
            content["StartCalendarInterval"] = self.calendar(every)
        return plistlib.dumps(content)

    def install(self, schedule_id:str, every:Every, argv:list[str], workdir:str, log_path:str):
        os.makedirs(self.agents_dir, exist_ok=True)
        path = self.plist_path(schedule_id)
        with open(path, "wb") as f:
            f.write(self.plist_bytes(schedule_id=schedule_id, every=every, argv=argv, workdir=workdir, log_path=log_path))
        self.run(["launchctl", "bootout", f'{self.domain}/{self._label(schedule_id)}'])   # 같은 이름이 남아 있으면 먼저 내림 (없으면 실패해도 됨)
        code, out, err = self.run(["launchctl", "bootstrap", self.domain, path])
        if code != 0:
            os.unlink(path)
            raise SchedulerError(f'launchd 등록 실패 (코드 {code}): {(err or out).strip()}')

    def remove(self, schedule_id:str):
        self.run(["launchctl", "bootout", f'{self.domain}/{self._label(schedule_id)}'])
        path = self.plist_path(schedule_id)
        if os.path.exists(path):
            os.unlink(path)

    def is_installed(self, schedule_id:str)->bool:
        if not os.path.exists(self.plist_path(schedule_id)):
            return False
        code, _, _ = self.run(["launchctl", "print", f'{self.domain}/{self._label(schedule_id)}'])
        return code == 0


#######################################################################################################
# 리눅스 — cron
#######################################################################################################
class CronScheduler:
    name = "cron"

    def __init__(self, run=run_command):
        self.run = run

    # 지금 crontab 줄들 (없으면 빈 목록)
    def _read(self)->list[str]:
        code, out, err = self.run(["crontab", "-l"])
        if code != 0:
            if "no crontab" in (err + out).lower():
                return []
            raise SchedulerError(f'crontab 을 읽을 수 없음 (코드 {code}): {err.strip()}')
        return out.splitlines()

    def _write(self, lines:list[str]):
        text = "\n".join(lines) + "\n" if lines else ""
        code, out, err = self.run(["crontab", "-"], text)
        if code != 0:
            raise SchedulerError(f'crontab 을 쓸 수 없음 (코드 {code}): {err.strip()}')

    @staticmethod
    def _is_mine(line:str, schedule_id:str)->bool:
        return line.rstrip().endswith(CRON_MARK + schedule_id)

    #------------------------------------------------------------------
    # crontab 한 줄 => 분 시 일 월 요일 (cron 의 요일도 일=0), '%' 는 cron 에서 줄바꿈이라 막음
    #------------------------------------------------------------------
    @staticmethod
    def line(schedule_id:str, every:Every, argv:list[str], workdir:str, log_path:str)->str:
        month_day = "*"
        weekday = "*"
        if every.kind == "weekly":
            weekday = str((every.weekday + 1) % 7)
        elif every.kind == "monthly":
            month_day = str(every.day)
        quoted_argv = " ".join(shlex.quote(part) for part in argv)          # 빈칸 · 한글 경로를 따옴표로
        command = f'cd {shlex.quote(workdir)} && {quoted_argv} >> {shlex.quote(log_path)} 2>&1'
        command = command.replace("%", "\\%")
        if every.kind == "minutes":                     # [bong][2027-01-02] '*/10 * * * *' · 한 시간부터는 '0 */2 * * *' (DA-050)
            when = f'*/{every.step_min} * * * *' if every.step_min < 60 else f'0 */{every.step_min // 60} * * *'
            return f'{when} {command} {CRON_MARK}{schedule_id}'
        return f'{every.minute} {every.hour} {month_day} * {weekday} {command} {CRON_MARK}{schedule_id}'

    def install(self, schedule_id:str, every:Every, argv:list[str], workdir:str, log_path:str):
        kept:list = []
        for line in self._read():
            if not self._is_mine(line, schedule_id):                         # 같은 ID 의 옛 줄은 바꿈
                kept.append(line)
        kept.append(self.line(schedule_id=schedule_id, every=every, argv=argv, workdir=workdir, log_path=log_path))
        self._write(kept)

    def remove(self, schedule_id:str):
        lines = self._read()
        kept:list = []
        for line in lines:
            if not self._is_mine(line, schedule_id):
                kept.append(line)
        if len(kept) != len(lines):
            self._write(kept)

    def is_installed(self, schedule_id:str)->bool:
        for line in self._read():
            if self._is_mine(line, schedule_id):
                return True
        return False


#######################################################################################################
# 윈도우 — 작업 스케줄러
# [bong][2026-12-23] 명령 옵션 대신 작업 정의(XML)로 등록 (윈도우 11 실기에서 찾은 것 셋을 고침, DA-011 T021)
# - 옵션으로 만들면 '배터리로 쓰는 중에는 실행 안 함' 이 기본이라 노트북에서 말없이 빠진다 => 배터리에서도 실행
# - 실행 때마다 검은 창이 떴다 => 창 없는 파이썬(pythonw.exe)으로
# - 창이 없으니 실패 이유가 사라진다 => --log-file 로 기록 파일에 남김
#######################################################################################################
SCHTASKS_NAMESPACE = "http://schemas.microsoft.com/windows/2004/02/mit/task"
SCHTASKS_DAY_TAGS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
SCHTASKS_MONTH_TAGS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"]


class SchtasksScheduler:
    name = "schtasks"

    def __init__(self, run=run_command):
        self.run = run

    @staticmethod
    def task_name(schedule_id:str)->str:
        return f'{SCHTASKS_FOLDER}\\{schedule_id}'

    #------------------------------------------------------------------
    # 주기 → XML 한 토막
    # -out: '<ScheduleByWeek>…</ScheduleByWeek>'
    #------------------------------------------------------------------
    @staticmethod
    def _calendar(every:Every)->str:
        if every.kind == "daily":
            return "<ScheduleByDay><DaysInterval>1</DaysInterval></ScheduleByDay>"
        if every.kind == "weekly":
            day_tag = SCHTASKS_DAY_TAGS[every.weekday]
            return f'<ScheduleByWeek><WeeksInterval>1</WeeksInterval><DaysOfWeek><{day_tag} /></DaysOfWeek></ScheduleByWeek>'
        months = "".join(f'<{month} />' for month in SCHTASKS_MONTH_TAGS)          # 모든 달
        return f'<ScheduleByMonth><DaysOfMonth><Day>{every.day}</Day></DaysOfMonth><Months>{months}</Months></ScheduleByMonth>'

    #------------------------------------------------------------------
    # 작업 정의 => 질문 글은 넣지 않는다. 지금 로그인한 사용자로, 관리자 권한 없이 실행
    # -in : argv = ['C:\\…\\pythonw.exe', '-m', 'da_app', 'schedule', 'run', 'sch_01', …]
    #------------------------------------------------------------------
    def task_xml(self, every:Every, argv:list[str], workdir:str, log_path:str)->str:
        arguments = subprocess.list2cmdline(argv[1:] + ["--log-file", log_path])
        start = f'{datetime.now():%Y-%m-%d}T{every.hour:02d}:{every.minute:02d}:00'     # 이 날부터. 이미 지난 시각이면 다음 차례부터
        trigger = f'<CalendarTrigger><StartBoundary>{start}</StartBoundary><Enabled>true</Enabled>{self._calendar(every)}</CalendarTrigger>'
        if every.kind == "minutes":                     # [bong][2027-01-02] 오늘 0시부터 몇 분마다 끝없이 (DA-050)
            trigger = (f'<TimeTrigger><Repetition><Interval>PT{every.step_min}M</Interval><StopAtDurationEnd>false</StopAtDurationEnd></Repetition>'
                       f'<StartBoundary>{start}</StartBoundary><Enabled>true</Enabled></TimeTrigger>')
        return f'''<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.2" xmlns="{SCHTASKS_NAMESPACE}">
  <Triggers>{trigger}</Triggers>
  <Principals><Principal id="Author"><LogonType>InteractiveToken</LogonType><RunLevel>LeastPrivilege</RunLevel></Principal></Principals>
  <Settings>
    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>
    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <StartWhenAvailable>false</StartWhenAvailable>
    <ExecutionTimeLimit>PT1H</ExecutionTimeLimit>
  </Settings>
  <Actions Context="Author"><Exec><Command>{escape(argv[0])}</Command><Arguments>{escape(arguments)}</Arguments><WorkingDirectory>{escape(workdir)}</WorkingDirectory></Exec></Actions>
</Task>
'''

    def install(self, schedule_id:str, every:Every, argv:list[str], workdir:str, log_path:str):
        text = self.task_xml(every=every, argv=argv, workdir=workdir, log_path=log_path)
        descriptor, xml_path = tempfile.mkstemp(prefix="deepagent-task-", suffix=".xml")
        try:
            with os.fdopen(descriptor, "w", encoding="utf-16") as f:          # schtasks 는 UTF-16 파일을 받음
                f.write(text)
            code, out, err = self.run(["schtasks", "/Create", "/TN", self.task_name(schedule_id), "/XML", xml_path, "/F"])
        finally:
            os.unlink(xml_path)
        if code != 0:
            raise SchedulerError(f'작업 스케줄러 등록 실패 (코드 {code}): {(err or out).strip()}')

    def remove(self, schedule_id:str):
        self.run(["schtasks", "/Delete", "/TN", self.task_name(schedule_id), "/F"])

    def is_installed(self, schedule_id:str)->bool:
        code, _, _ = self.run(["schtasks", "/Query", "/TN", self.task_name(schedule_id)])
        return code == 0


#----------------------------------------------------------------------
# 이 OS 의 스케줄러
# -option : platform = sys.platform 값 (default=지금 OS)
#----------------------------------------------------------------------
def pick_scheduler(platform:str=""):
    if platform == "":
        platform = sys.platform
    if platform == "darwin":
        return LaunchdScheduler()
    if platform.startswith("linux"):
        return CronScheduler()
    if platform.startswith("win"):
        return SchtasksScheduler()
    raise SchedulerError(f'예약 실행을 지원하지 않는 OS: {platform}')
