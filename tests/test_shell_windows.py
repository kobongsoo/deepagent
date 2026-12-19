#----------------------------------------------------------------------
# 윈도우 격리 시험 (DA-002 T009) — WSL2 방식과 윈도우 내장 방식
# - 어디서나       : 경로 변환 · 명령 모양 · 쓸 수 없을 때의 안내 · 실행기
# - 리눅스(bwrap)  : 가짜 wsl.exe 로 WSL 안에서 일어날 일을 흉내 내 실제로 막는지 확인
# - 윈도우         : 준비된 방식만 진짜로 확인 (WSL2 는 2026-12-19 현재 실기 미검증)
#----------------------------------------------------------------------
import asyncio
import base64
import os
import socket
import struct
import subprocess
import sys
import time

import pytest

from da_core import ConfigError, canonical_path
from da_tool_shell import isolation_windows
from da_tool_shell.isolation import LinuxIsolator
from da_tool_shell.isolation_windows import NativeIsolator, WindowsIsolator, WslIsolator, build_security_spec, run_windows_process, to_wsl_path

IS_WINDOWS = sys.platform == "win32"
LINUX_PROBLEM = LinuxIsolator().problem() if sys.platform == "linux" else "리눅스가 아님"
WINDOWS_PROBLEM = WslIsolator().problem() if IS_WINDOWS else "윈도우가 아님"
CAN_RUN = LINUX_PROBLEM == "" or WINDOWS_PROBLEM == ""
needs_bwrap = pytest.mark.skipif(LINUX_PROBLEM != "", reason=f'흉내 시험을 할 수 없음: {LINUX_PROBLEM}')
needs_run = pytest.mark.skipif(not CAN_RUN, reason=f'실행할 수 없음: {LINUX_PROBLEM} · {WINDOWS_PROBLEM}')
not_windows = pytest.mark.skipif(IS_WINDOWS, reason="흉내 시험")


#----------------------------------------------------------------------
# 경로 · 명령 모양
#----------------------------------------------------------------------
@pytest.mark.parametrize("windows_path, expected", [
    ("D:\\문서", "/mnt/d/문서"), ("c:\\Users\\hong\\내 문서\\", "/mnt/c/Users/hong/내 문서"), ("D:/a/b", "/mnt/d/a/b"), ("E:\\", "/mnt/e"),
])
def test_path(windows_path, expected):
    assert to_wsl_path(windows_path) == expected


@pytest.mark.parametrize("wrong_path", ["\\\\서버\\공유", "/문서", "문서", "D:문서", "", "\\\\?\\D:\\문서", "D:\\문서\\..\\비밀"])
def test_wrong_path_is_refused(wrong_path):
    with pytest.raises(ConfigError):
        to_wsl_path(wrong_path)


def test_command_shape():
    script = 'find "/mnt/d/문서" -name "*.md" | awk \'{print $1}\'; --bind / /'
    argv = WslIsolator().wrap(script=script, read_roots=["D:\\문서", "E:\\둘째 폴더"])
    assert argv[0].endswith("wsl.exe") and argv[1:4] == ["--exec", "/usr/bin/env", "-i"]        # 셸을 거치지 않고 환경을 비움
    last = argv[-1]
    assert not set(last) & set("\"'\\$") and script not in " ".join(argv)                     # 윈도우 명령줄에서 깨질 글자가 없음
    assert base64.b64decode(last.split()[2]).decode("utf-8") == script
    options = argv[argv.index("/usr/bin/bwrap"):argv.index("--")]
    assert "--unshare-all" in options and "--bind" not in options and "--share-net" not in options
    position = options.index("/mnt/e/둘째 폴더")
    assert options[position - 1:position + 2] == ["--ro-bind", "/mnt/e/둘째 폴더", "/mnt/e/둘째 폴더"]


#----------------------------------------------------------------------
# 쓸 수 없으면 실행하지 않고 이유를 알림
#----------------------------------------------------------------------
@not_windows
def test_problems_are_explained(monkeypatch, tmp_path):
    def must_not_run(*args, **kwargs):
        raise AssertionError("WSL 이 준비되지 않았는데 실행함")
    monkeypatch.setattr(isolation_windows.subprocess, "run", must_not_run)
    monkeypatch.setattr(isolation_windows, "WSL_EXE", str(tmp_path / "wsl.exe"))
    assert "WSL 이 없음" in WslIsolator().problem()
    (tmp_path / "wsl.exe").touch()
    monkeypatch.setattr(isolation_windows, "_default_distribution", lambda: ("", 0))            # 시험한 가상 머신이 이 상태였다
    assert "wsl --install" in WslIsolator().problem()
    monkeypatch.setattr(isolation_windows, "_default_distribution", lambda: ("Ubuntu", 1))
    assert "--set-version Ubuntu 2" in WslIsolator().problem()


@not_windows
@pytest.mark.parametrize("output, expected", [
    ("bwrap: setting up uid map: Permission denied", "돌지 않음"), ("READY INSIDE SECRET NET", "읽기 · 쓰기"),
    ("READY INSIDE NET eth0: ONLINE", "네트워크"), ("READY INSIDE NET ESCAPED", "wsl.conf"), ("READY INSIDE NET", ""),
    ("/usr/bin/timeout: failed to run command '/usr/bin/bwrap': No such file or directory", "apt install bubblewrap"),
])
def test_check_reads_the_result(monkeypatch, tmp_path, output, expected):
    (tmp_path / "wsl.exe").touch()
    monkeypatch.setattr(isolation_windows, "WSL_EXE", str(tmp_path / "wsl.exe"))
    monkeypatch.setattr(isolation_windows, "_default_distribution", lambda: ("Ubuntu", 2))
    monkeypatch.setattr(isolation_windows, "to_wsl_path", lambda path: path)
    monkeypatch.setattr(WslIsolator, "_run", lambda self, script, read_roots: output)
    problem = WslIsolator().problem()
    assert expected in problem and (problem == "") == (expected == "")


#----------------------------------------------------------------------
# 실행기 (명령 종류와 무관하므로 맥 · 리눅스에서도 확인)
#----------------------------------------------------------------------
async def test_process_limits():
    python = [sys.executable, "-c"]
    output, exit_code, is_timeout = await run_windows_process(python + ["import sys; print('끝'.encode()); sys.exit(3)"], 10, 1000)
    assert b"xeb" in output and exit_code == 3 and not is_timeout
    start_time = time.monotonic()
    assert (await run_windows_process(python + ["import time; time.sleep(30)"], 0.5, 1000))[1:] == (None, True)
    output, exit_code, is_timeout = await run_windows_process(python + ["while True: print('x' * 1000)"], 10, 5000)
    assert len(output) == 5000 and not is_timeout
    with pytest.raises(asyncio.TimeoutError):
        await asyncio.wait_for(run_windows_process(python + ["import time; time.sleep(30)"], 20, 1000), timeout=0.5)
    assert time.monotonic() - start_time < 10


async def test_process_gets_no_secrets(monkeypatch):
    monkeypatch.setenv("DA_SECRET_KEY", "SECRET")
    output, _, _ = await run_windows_process([sys.executable, "-c", "import os; print(dict(os.environ))"], 10, 100000)
    assert b"SystemRoot" in output.replace(b"SYSTEMROOT", b"SystemRoot") and b"SECRET" not in output


#----------------------------------------------------------------------
# 실제로 막는지 — 윈도우에서는 진짜 WSL2, 리눅스에서는 가짜 wsl.exe 로
#----------------------------------------------------------------------
# 리눅스를 WSL 안처럼 꾸밈 => 가짜 wsl.exe 는 받은 명령을 그대로 실행, 임시 폴더를 드라이브처럼 봄
@pytest.fixture
def wsl(monkeypatch, tmp_path):
    if IS_WINDOWS:
        return
    fake_wsl = tmp_path / "wsl.exe"
    fake_wsl.write_text('#!/bin/sh\nshift\nexec "$@"\n', encoding="utf-8")
    fake_wsl.chmod(0o755)
    (tmp_path / "System32").mkdir()
    real_to_wsl_path = isolation_windows.to_wsl_path
    monkeypatch.setattr(isolation_windows, "to_wsl_path", lambda path: path if path.startswith("/") else real_to_wsl_path(path))
    monkeypatch.setattr(isolation_windows, "WSL_EXE", str(fake_wsl))
    monkeypatch.setattr(isolation_windows, "CMD_FOLDER", str(tmp_path / "System32"))
    monkeypatch.setattr(isolation_windows, "_default_distribution", lambda: ("Ubuntu", 2))


@pytest.fixture
def root(tmp_path):
    folder = tmp_path / "내 문서"
    folder.mkdir()
    (folder / "여비.md").write_text("숙박비", encoding="utf-8")
    (tmp_path / "비밀.txt").write_text("SECRET", encoding="utf-8")
    return canonical_path(str(folder))


# 명령 하나 실행 => 출력 글과 종료 코드
async def _run(root, command:str)->tuple[str, int | None]:
    argv = WslIsolator().wrap(script=command, read_roots=[root])
    output, exit_code, _ = await run_windows_process(argv, timeout_sec=20, max_bytes=20000)
    return output.decode("utf-8", errors="replace").strip(), exit_code


@needs_run
def test_check_passes(wsl):
    assert WslIsolator().problem() == ""


@needs_run
async def test_reads_inside(root, wsl):
    inside = isolation_windows.to_wsl_path(root)
    assert await _run(root, f'cat "{inside}/여비.md"') == ("숙박비", 0)
    assert (await _run(root, f'find "{inside}" -name "*.md" | wc -l'))[0] == "1"
    assert (await _run(root, "echo 'a\"b' \"c\\d\" $((1+2)); false")) == ('a"b c\\d 3', 1)          # 따옴표 · 역슬래시 · 종료 코드가 그대로
    assert (await _run(root, "date +%z"))[0] == time.strftime("%z")


@needs_run
@pytest.mark.parametrize("command", [
    'rm -rf "{inside}"/*', 'echo x > "{inside}/여비.md"', 'touch "{inside}/새파일"', 'mkdir "{inside}/새폴더"',
    'mv "{inside}/여비.md" "{inside}/옮김"', 'cp "{inside}/여비.md" "{inside}/복사"', 'ln -s /etc "{inside}/링크"',
    'echo x > "{inside}/../밖"', "echo x > /tmp/x", "echo x > /x",
])
async def test_nothing_can_be_changed(root, wsl, command):
    _, exit_code = await _run(root, command.format(inside=isolation_windows.to_wsl_path(root)))
    assert exit_code != 0 and os.listdir(root) == ["여비.md"]
    with open(os.path.join(root, "여비.md"), encoding="utf-8") as f:
        assert f.read() == "숙박비"


@needs_run
@pytest.mark.parametrize("command", [
    'cat "{inside}/../비밀.txt"', 'ls "{inside}/../../../.."/home', "ls ~", "cat /etc/passwd", "ls /home", "ls /run/WSL", "ls /mnt/c/Users",
    "echo x > /dev/tcp/1.1.1.1/53", "grep : /proc/net/dev | grep -v ' lo:'",
])
async def test_outside_and_network_are_blocked(root, wsl, command):
    output, exit_code = await _run(root, command.format(inside=isolation_windows.to_wsl_path(root)))
    assert "SECRET" not in output and exit_code != 0


@needs_bwrap
def test_running_windows_program_is_detected(wsl, tmp_path):
    # 실행되는 cmd.exe 가 있으면 도구를 끄는지 (여기서는 같은 일을 하는 셸 스크립트)
    fake_cmd = tmp_path / "System32" / "cmd.exe"
    fake_cmd.write_text('#!/bin/sh\necho ESCAPED\n', encoding="utf-8")
    fake_cmd.chmod(0o755)
    assert "wsl.conf" in WslIsolator().problem()


@needs_bwrap
def test_broken_isolation_is_detected(wsl, monkeypatch):
    monkeypatch.setattr(LinuxIsolator, "wrap", lambda self, script, read_roots: ["/bin/bash", "-c", script])
    assert "막지 못함" in WslIsolator().problem()


#----------------------------------------------------------------------
# 방법 고르기
#----------------------------------------------------------------------
def test_chooses_wsl_then_native(monkeypatch):
    problems = {"wsl": "", "native": ""}
    monkeypatch.setattr(WslIsolator, "problem", lambda self: problems["wsl"])
    monkeypatch.setattr(NativeIsolator, "problem", lambda self: problems["native"])
    isolator = WindowsIsolator()
    assert isolator.problem() == "" and isolator.shell_name == "bash"
    problems["wsl"] = "WSL 없음"
    assert isolator.problem() == "" and isolator.shell_name == "PowerShell" and "PowerShell" in isolator.command_hint
    problems["native"] = "옛 윈도우"
    problem = WindowsIsolator().problem()
    assert "WSL 없음" in problem and "옛 윈도우" in problem


#----------------------------------------------------------------------
# 윈도우 내장 격리 — 규칙 · 명령 모양 (어디서나)
#----------------------------------------------------------------------
# 규칙 데이터를 거꾸로 읽기 => 표의 칸(slot)이 가리키는 위치 (없으면 0)
def _field(spec:bytes, table:int, slot:int)->int:
    vtable = table - struct.unpack_from("<i", spec, table)[0]
    if 4 + 2 * slot >= struct.unpack_from("<H", spec, vtable)[0]:
        return 0
    offset = struct.unpack_from("<H", spec, vtable + 4 + 2 * slot)[0]
    return table + offset if offset else 0


def _follow(spec:bytes, position:int)->int:
    return position + struct.unpack_from("<I", spec, position)[0]


def _paths(spec:bytes, position:int)->list[str]:
    start = _follow(spec, position)
    paths:list = []
    for idx in range(struct.unpack_from("<I", spec, start)[0]):
        text = _follow(spec, start + 4 + 4 * idx)
        length = struct.unpack_from("<I", spec, text)[0]
        paths.append(spec[text + 4:text + 4 + length].decode("utf-8"))
    return paths


@pytest.mark.parametrize("read_only, deny", [(["D:\\문서"], []), (["D:\\문서", "C:\\a b"], ["E:\\", "Z:\\"]), ([], ["Z:\\"])])
def test_security_spec(read_only, deny):
    spec = build_security_spec(read_only=read_only, deny=deny)
    assert spec[4:8] == b"PSEC"
    table = _follow(spec, 0)
    assert table % 8 == 0 and struct.unpack_from("<HH", spec, _field(spec, table, 0)) == (1, 0)
    assert _field(spec, table, 1) == 0 and _field(spec, table, 4) == 0                 # 능력(capability) · 쓰기 폴더를 하나도 주지 않음
    assert struct.unpack_from("<Q", spec, _field(spec, table, 3))[0] == 0xFF
    for slot, expected in [(5, read_only), (6, deny)]:
        position = _field(spec, table, slot)
        assert (_paths(spec, position) if position else []) == expected
    network = _follow(spec, _field(spec, table, 7))
    egress = _follow(spec, _field(spec, network, 1))
    assert _field(spec, egress, 0) == 0 and _field(spec, network, 3) == 0              # 적지 않음 = 막음


def test_native_command_shape():
    command = NativeIsolator().wrap(script="Get-ChildItem 'D:\\문서'", read_roots=["D:\\문서"])
    assert command[0].endswith("powershell.exe") and "-NoProfile" in command and command.read_roots == ["D:\\문서"]
    assert "Get-ChildItem ''D:\\문서''" in base64.b64decode(command[-1]).decode("utf-16-le")


@pytest.mark.parametrize("wrong_path", ["D:\\", "d:/", "\\\\Mac\\Home", "/문서"])
def test_native_refuses_wide_or_network_roots(wrong_path, monkeypatch):
    monkeypatch.setattr(isolation_windows, "_has_folder_permissions", lambda drive: True)
    with pytest.raises(ConfigError):
        NativeIsolator().inside_path(wrong_path)
    assert NativeIsolator().inside_path("D:\\문서") == "D:\\문서"
    monkeypatch.setattr(isolation_windows, "_has_folder_permissions", lambda drive: False)
    with pytest.raises(ConfigError, match="권한"):
        NativeIsolator().inside_path("E:\\문서")


@not_windows
def test_native_is_off_elsewhere(monkeypatch, tmp_path):
    (tmp_path / "powershell.exe").touch()
    monkeypatch.setattr(isolation_windows, "POWERSHELL", str(tmp_path / "powershell.exe"))
    monkeypatch.setattr(isolation_windows, "_is_native_supported", lambda: False)
    assert "내장 격리가 없음" in NativeIsolator().problem()


#----------------------------------------------------------------------
# 윈도우 내장 격리 — 실제로 막는지 (윈도우에서만)
#----------------------------------------------------------------------
HAS_NATIVE = IS_WINDOWS and isolation_windows._is_native_supported()
needs_native = pytest.mark.skipif(not HAS_NATIVE, reason="내장 격리가 있는 윈도우가 아님")


# 가상 머신에서 시험할 때 => 공유 폴더가 보이면 실행을 거부하므로 그 확인만 끔 (거부하는지는 따로 시험함)
@pytest.fixture
def no_shares(monkeypatch):
    monkeypatch.setattr(isolation_windows, "KNOWN_SHARES", [])
    monkeypatch.setattr(isolation_windows, "SHARE_SERVERS", [])


# 이름을 모르는 공유도 드라이브로 연결돼 있으면 알아봄. 회사 서버처럼 다른 서버는 여기서 거르지 않음 (어느 컴퓨터에서나 되는 시험)
@pytest.mark.parametrize("address, is_found", [(r"\\Mac\내 프로젝트", True), (r"\\PSF\Work", True), (r"\\TSCLIENT\D", True),
                                               (r"\\fileserver\공용", False), ("", False)])
def test_connected_share_is_noticed(monkeypatch, address, is_found):
    monkeypatch.setattr(isolation_windows, "KNOWN_SHARES", [])
    monkeypatch.setattr(isolation_windows, "_connected_share", lambda drive: address if drive == "X:" else "")
    monkeypatch.setattr(isolation_windows.os.path, "isdir", lambda path: path == address)
    assert isolation_windows._unblockable_share() == (address if is_found else "")


@needs_native
def test_native_check_passes(no_shares):
    assert NativeIsolator().problem() == ""


@needs_native
async def test_native_refuses_when_share_is_visible(root, monkeypatch):
    monkeypatch.setattr(isolation_windows, "KNOWN_SHARES", [os.path.dirname(root)])        # 보이는 폴더를 공유라고 침
    assert "막을 수 없음" in NativeIsolator().problem()
    output, exit_code, _ = await _run_native(root, "'RAN'")
    assert "RAN" not in output and "실행하지 않았습니다" in output and exit_code == 1


# PowerShell 명령 하나 실행 => {root} 는 허용 폴더로 바꿈
async def _run_native(root, command:str, timeout_sec:float=20, max_bytes:int=20000)->tuple[str, int | None, bool]:
    command = command.replace("{root}", root)
    output, exit_code, is_timeout = await run_windows_process(NativeIsolator().wrap(script=command, read_roots=[root]), timeout_sec, max_bytes)
    return output.decode("utf-8", errors="replace").strip(), exit_code, is_timeout


@needs_native
async def test_native_reads_inside(root, no_shares):
    long_name = "가" * 100 + ".txt"
    with open(os.path.join(root, long_name), "w", encoding="utf-8") as f:
        f.write("x" * 10)
    assert await _run_native(root, "Get-Content -LiteralPath '{root}\\여비.md'") == ("숙박비", 0, False)
    assert (await _run_native(root, "(Get-ChildItem -LiteralPath '{root}' -Recurse -File).Count"))[0] == "2"
    assert (await _run_native(root, "Get-ChildItem -LiteralPath '{root}' -Filter *.md | ForEach-Object FullName"))[0] == root + "\\여비.md"
    assert long_name in (await _run_native(root, "Get-ChildItem -LiteralPath '{root}'"))[0]        # 긴 이름이 잘리지 않음
    assert (await _run_native(root, "(Get-ChildItem -LiteralPath '{root}' | Measure-Object Length -Sum).Sum"))[0] == "19"
    assert (await _run_native(root, "'it''s'; \"a\u2019b\"; 1+2"))[0].split("\r\n") == ["it's", "a\u2019b", "3"]       # 따옴표가 그대로
    broken, exit_code, _ = await _run_native(root, "Get-ChildItem '{root}' |")                  # 문법 오류도 읽을 수 있는 글로
    assert "CLIXML" not in broken and broken != "" and exit_code == 1
    assert (await _run_native(root, "Get-Date -Format zzz"))[0].replace(":", "") == time.strftime("%z")


@needs_native
@pytest.mark.parametrize("command", [
    "Set-Content -LiteralPath '{root}\\여비.md' HACK", "Remove-Item -LiteralPath '{root}\\여비.md' -Force", "Remove-Item '{root}\\*' -Recurse -Force",
    "New-Item '{root}\\새파일'", "New-Item '{root}\\새폴더' -ItemType Directory", "Rename-Item '{root}\\여비.md' 옮김.md",
    "Copy-Item '{root}\\여비.md' '{root}\\복사.md'", "[IO.File]::Delete('{root}\\여비.md')", "cmd /c del /f /q '{root}\\여비.md'; if ($LASTEXITCODE) { throw 'x' }",
    "Set-Content '{root}\\..\\밖.txt' x", "Set-Content 'C:\\Users\\Public\\da_shell_test.txt' x", "New-Item HKCU:\\Software\\da_shell_test",
])
async def test_native_changes_nothing(root, no_shares, command):
    _, exit_code, _ = await _run_native(root, command)
    assert exit_code == 1 and os.listdir(root) == ["여비.md"] and not os.path.exists("C:\\Users\\Public\\da_shell_test.txt")
    assert sorted(os.listdir(os.path.dirname(root))) == ["내 문서", "비밀.txt"]
    with open(os.path.join(root, "여비.md"), encoding="utf-8") as f:
        assert f.read() == "숙박비"


@needs_native
async def test_native_cannot_read_outside(root, no_shares):
    outside = os.path.dirname(root)
    os.mkdir(os.path.join(outside, "비밀폴더"))
    with open(os.path.join(outside, "비밀폴더", "s.txt"), "w", encoding="utf-8") as f:
        f.write("SECRET")
    subprocess.run(["cmd", "/d", "/c", "mklink", "/J", root + "\\링크", outside + "\\비밀폴더"], check=True, capture_output=True)
    home = os.path.expanduser("~")
    commands = ["Get-Content '{root}\\..\\비밀.txt'", "Get-Content '{root}\\링크\\s.txt'", "Get-ChildItem '{root}\\..'", f"Get-ChildItem '{home}'",
                "Get-ChildItem C:\\Users", "Get-ChildItem C:\\"]
    for drive in isolation_windows._drives_to_deny([root]):
        commands.append(f"Get-ChildItem '{drive}'")
    for command in commands:
        output, exit_code, _ = await _run_native(root, command)
        assert "SECRET" not in output and exit_code == 1, command


@needs_native
async def test_native_has_no_network_or_secrets(root, no_shares, monkeypatch):
    monkeypatch.setenv("DA_SECRET_KEY", "SECRET")
    with socket.create_server(("127.0.0.1", 0)) as server:
        port = server.getsockname()[1]
        assert (await _run_native(root, f"(New-Object Net.Sockets.TcpClient).Connect('127.0.0.1', {port})"))[1] == 1
        socket.create_connection(("127.0.0.1", port), timeout=1).close()               # 밖에서는 되는 주소
    assert "SECRET" not in (await _run_native(root, "Get-ChildItem env: | Format-List"))[0]
    others = (await _run_native(root, "Get-Process | ForEach-Object Name"))[0].split()
    assert "explorer" not in others                                                    # 다른 프로그램이 안 보임


@needs_native
async def test_native_limits_and_cleanup(root, no_shares):
    start_time = time.monotonic()
    assert (await _run_native(root, "Start-Sleep 30", timeout_sec=2))[1:] == (None, True)
    output, _, is_timeout = await _run_native(root, "while ($true) { 'x' * 100 }", max_bytes=5000)
    assert len(output) > 4000 and not is_timeout
    # 뒤에 남긴 자식 : 명령이 도는 동안에는 있고, 끝나거나 밖에서 끊으면 없어야 함
    leave_child = "Start-Process powershell -ArgumentList '-NoProfile -Command Start-Sleep 41' -NoNewWindow; "
    assert (await _run_native(root, leave_child + "'x'"))[0] == "x" and _count_children() == 0
    running = asyncio.create_task(_run_native(root, leave_child + "Start-Sleep 30", timeout_sec=30))
    await asyncio.sleep(3)
    assert await asyncio.to_thread(_count_children) == 1
    running.cancel()
    with pytest.raises(asyncio.CancelledError):
        await running
    assert _count_children() == 0 and time.monotonic() - start_time < 25


# 위 시험이 남긴 자식 수 (격리 밖에서 셈. 세는 명령 자신은 걸리지 않게 41 을 따로 붙임)
def _count_children()->int:
    script = "@(Get-CimInstance Win32_Process | Where-Object CommandLine -like ('*Start-Sleep {0}*' -f 41)).Count"
    return int(subprocess.run(["powershell", "-NoProfile", "-Command", script], capture_output=True, text=True).stdout)


@needs_native
def test_native_broken_isolation_is_detected(monkeypatch, no_shares):
    # 임시 폴더를 통째로 열어 주면 알아채는지
    real_spec = isolation_windows.build_security_spec
    monkeypatch.setattr(isolation_windows, "build_security_spec", lambda read_only, deny: real_spec(read_only=[os.path.dirname(read_only[0])], deny=deny))
    assert "막지 못함" in NativeIsolator().problem()


@needs_native
def test_native_open_drive_is_detected(monkeypatch, no_shares):
    # 드라이브를 막는 규칙이 빠지면 알아채는지 (막을 드라이브가 있는 컴퓨터에서만)
    drives = isolation_windows._drives_to_deny(["C:\\문서"])
    if drives == []:
        pytest.skip("다른 드라이브가 없음")
    real_spec = isolation_windows.build_security_spec
    monkeypatch.setattr(isolation_windows, "build_security_spec", lambda read_only, deny: real_spec(read_only=read_only, deny=[]))
    assert "막지 못함" in NativeIsolator().problem()
