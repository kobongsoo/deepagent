#----------------------------------------------------------------------
# PC 알림 띄우기 (DA-050 T009) — 맥 osascript · 윈도우 PowerShell · 리눅스 notify-send
# - 제목 · 보낸 사람은 남이 쓴 글 => 명령 글에 끼워 넣지 않고 늘 인자나 환경변수로만 넘김 (명령으로 해석되지 않게)
# - 띄우지 못해도 살피기는 계속함 => 웹 [알림] 탭의 숫자로 보임
#--------------------------------------------------------------------------------
# 호출 예시
# is_shown = show_alert(title='회의 시간 변경 요청', text='가온상사 이부장 · 오늘까지')
#--------------------------------------------------------------------------------
import base64
import os
import subprocess
import sys
import unicodedata

__all__ = ["alert_command", "show_alert"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
TIMEOUT_SEC = 15
MAX_TITLE_CHARS = 80
MAX_TEXT_CHARS = 160
APP_NAME = "deepagent 알림"      # [bong][2027-01-02] 탭 이름을 [알림] 으로
# 첫 인자를 늘 우리 말(APP_NAME)로 둠 => 제목이 '-e …' 로 시작해도 osascript 의 옵션으로 읽히지 않음
MAC_SCRIPT = ["on run argv", "display notification (item 3 of argv) with title (item 1 of argv) subtitle (item 2 of argv)", "end run"]
WINDOWS_APP_ID = "{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\\WindowsPowerShell\\v1.0\\powershell.exe"
WINDOWS_SCRIPT = f"""
[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] | Out-Null
$xml = [Windows.UI.Notifications.ToastNotificationManager]::GetTemplateContent([Windows.UI.Notifications.ToastTemplateType]::ToastText02)
$nodes = $xml.GetElementsByTagName('text')
$nodes.Item(0).AppendChild($xml.CreateTextNode($env:DA_CARE_TITLE)) | Out-Null
$nodes.Item(1).AppendChild($xml.CreateTextNode($env:DA_CARE_TEXT)) | Out-Null
$toast = [Windows.UI.Notifications.ToastNotification]::new($xml)
[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier('{WINDOWS_APP_ID}').Show($toast)
"""


# 한 줄로 만들고 보이지 않는 글자를 뺌 -in : text = '회의\n변경', limit = 80
def _one_line(text:str, limit:int)->str:
    shown = "".join(" " if letter in "\r\n\t" else letter for letter in str(text))
    shown = "".join(letter for letter in shown if unicodedata.category(letter) not in ["Cc", "Cf", "Cs"])
    shown = " ".join(shown.split())
    return shown if len(shown) <= limit else shown[:limit - 1] + "…"


#----------------------------------------------------------------------
# 운영체제마다의 명령
# -option : platform = sys.platform 값 (default=지금 OS)
# -out: (argv:list, env:dict = 더할 환경변수). 모르는 OS 면 ([], {})
#----------------------------------------------------------------------
def alert_command(title:str, text:str, platform:str="")->tuple[list[str], dict[str, str]]:
    if platform == "":
        platform = sys.platform
    title, text = _one_line(title, MAX_TITLE_CHARS), _one_line(text, MAX_TEXT_CHARS)
    #-------------------------------------------------------------------
    if platform == "darwin":
        argv = ["/usr/bin/osascript"]
        for line in MAC_SCRIPT:
            argv += ["-e", line]
        return argv + [APP_NAME, title, text], {}
    #-------------------------------------------------------------------
    if platform.startswith("win"):
        encoded = base64.b64encode(WINDOWS_SCRIPT.encode("utf-16-le")).decode("ascii")          # 늘 같은 글 (남의 글이 안 들어감)
        return ["powershell.exe", "-NoProfile", "-NonInteractive", "-WindowStyle", "Hidden", "-EncodedCommand", encoded], {"DA_CARE_TITLE": title, "DA_CARE_TEXT": text}
    #-------------------------------------------------------------------
    if platform.startswith("linux"):
        # 본문 칸은 <b> 같은 꾸밈을 해석하는 곳이 있어 글자로 바꿔 넘김
        plain = text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
        return ["notify-send", "--app-name", APP_NAME, "--", title, plain], {}
    return [], {}


#----------------------------------------------------------------------
# 알림 하나 띄우기 -option : run = 시험에서 바꿔 넣는 subprocess.run -out: 띄웠는지
#----------------------------------------------------------------------
def show_alert(title:str, text:str, platform:str="", run=subprocess.run)->bool:
    argv, extra = alert_command(title=title, text=text, platform=platform)
    if len(argv) == 0:
        return False
    try:
        completed = run(argv, env={**os.environ, **extra}, stdin=subprocess.DEVNULL, capture_output=True, timeout=TIMEOUT_SEC)
    except (OSError, subprocess.TimeoutExpired):
        return False
    return completed.returncode == 0
