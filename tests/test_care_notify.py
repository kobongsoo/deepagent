#----------------------------------------------------------------------
# PC 알림 시험 (DA-050 T008) — 남이 쓴 글이 명령이 되지 않는지
#----------------------------------------------------------------------
import base64
import subprocess
import sys
from types import SimpleNamespace

import pytest

from da_care import alert_command, show_alert

BAD_TITLES = ['-e do shell script "touch /tmp/x"', '" & (do shell script "id") & "', "'; rm -rf ~ #", "$(id) `id` $env:PATH", "--help", "줄\n바꿈\u202e뒤집기"]


@pytest.mark.parametrize("title", BAD_TITLES)
def test_mac_passes_text_only_as_arguments(title):
    argv, env = alert_command(title=title, text=title, platform="darwin")
    script = argv[:7]                                   # osascript -e 줄 셋
    assert argv[7] == "deepagent 알림" and len(argv) == 10 and env == {}      # [bong][2027-01-02] 탭 이름을 [알림] 으로
    assert all("item" in part or part in ["-e", "/usr/bin/osascript", "on run argv", "end run"] for part in script)
    assert "\n" not in argv[8] and "\u202e" not in argv[8]


@pytest.mark.parametrize("title", BAD_TITLES)
def test_windows_script_never_changes(title):
    argv, env = alert_command(title=title, text="본문", platform="win32")
    plain, _ = alert_command(title="회의", text="본문", platform="win32")
    assert argv == plain and "DA_CARE_TITLE" in env
    assert "CreateTextNode($env:DA_CARE_TITLE)" in base64.b64decode(argv[-1]).decode("utf-16-le")


def test_linux_stops_options_and_markup():
    argv, _ = alert_command(title="--help", text="<b>굵게</b> & 끝", platform="linux")
    assert argv[argv.index("--") + 1] == "--help" and argv[-1] == "&lt;b&gt;굵게&lt;/b&gt; &amp; 끝"


def test_long_text_is_cut():
    argv, _ = alert_command(title="가" * 500, text="나" * 500, platform="darwin")
    assert len(argv[8]) == 80 and len(argv[9]) == 160


def test_failure_is_quiet():
    def fail(*args, **options):
        raise subprocess.TimeoutExpired(cmd="x", timeout=1)
    assert show_alert("회의", "본문", platform="darwin", run=fail) is False
    assert show_alert("회의", "본문", platform="darwin", run=lambda *args, **options: SimpleNamespace(returncode=1)) is False
    assert show_alert("회의", "본문", platform="aix") is False


@pytest.mark.skipif(sys.platform != "darwin", reason="맥에서만")
def test_real_osascript_reads_bad_title_as_text():
    # 알림 대신 받은 글을 그대로 돌려주게 해, 진짜 osascript 가 인자를 글로만 보는지 확인
    title = BAD_TITLES[0]
    argv, _ = alert_command(title=title, text="본문", platform="darwin")
    argv[4] = "return (item 2 of argv)"
    assert subprocess.run(argv, capture_output=True, text=True).stdout.strip() == title
