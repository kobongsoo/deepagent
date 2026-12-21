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

from .timing import Every

__all__ = ["LaunchdScheduler", "CronScheduler", "SchtasksScheduler", "pick_scheduler", "run_command", "SchedulerError"]

LAUNCHD_PREFIX = "com.deepagent."            # launchd 작업 이름 앞부분
CRON_MARK = "# deepagent:"                   # crontab 줄 끝 표시
SCHTASKS_FOLDER = "deepagent"                # 작업 스케줄러 폴더
SCHTASKS_DAYS = ["MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN"]


class SchedulerError(Exception):
    pass


#----------------------------------------------------------------------
# 명령 실행 (시험에서는 가짜로 바꿔 끼움)
# -in : command = ['launchctl', 'print', …], input_text = 표준 입력으로 줄 글
# -out: (code:int, stdout:str, stderr:str)
#----------------------------------------------------------------------
def run_command(command:list[str], input_text:str | None=None)->tuple[int, str, str]:
    try:
        completed = subprocess.run(command, input=input_text, capture_output=True, text=True, timeout=30)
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
                   "StartCalendarInterval": self.calendar(every), "StandardOutPath": log_path,
                   "StandardErrorPath": log_path, "ProcessType": "Background"}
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
# 윈도우 — 작업 스케줄러 (3단계, 실기 확인 전)
#######################################################################################################
class SchtasksScheduler:
    name = "schtasks"

    def __init__(self, run=run_command):
        self.run = run

    @staticmethod
    def task_name(schedule_id:str)->str:
        return f'{SCHTASKS_FOLDER}\\{schedule_id}'

    #------------------------------------------------------------------
    # schtasks /Create 인자 => /TR 은 261자까지라 길면 등록 전에 알림
    #------------------------------------------------------------------
    def create_command(self, schedule_id:str, every:Every, argv:list[str])->list[str]:
        task_run = subprocess.list2cmdline(argv)
        if len(task_run) > 261:
            raise SchedulerError(f'실행 명령이 261자를 넘어 작업 스케줄러에 넣을 수 없음 ({len(task_run)}자) — 짧은 경로에 설치해 주세요')
        command = ["schtasks", "/Create", "/TN", self.task_name(schedule_id), "/TR", task_run,
                   "/ST", f'{every.hour:02d}:{every.minute:02d}', "/F"]
        if every.kind == "daily":
            command += ["/SC", "DAILY"]
        elif every.kind == "weekly":
            command += ["/SC", "WEEKLY", "/D", SCHTASKS_DAYS[every.weekday]]
        else:
            command += ["/SC", "MONTHLY", "/D", str(every.day)]
        return command

    def install(self, schedule_id:str, every:Every, argv:list[str], workdir:str, log_path:str):
        # 작업 스케줄러는 작업 폴더 · 출력 파일을 /Create 로 줄 수 없어, 실행하는 쪽(runner)이 기록을 남긴다
        code, out, err = self.run(self.create_command(schedule_id=schedule_id, every=every, argv=argv))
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
