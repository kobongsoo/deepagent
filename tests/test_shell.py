#----------------------------------------------------------------------
# 읽기 전용 bash 시험 (DA-002) — 격리 시험은 실제로 명령을 돌린다
# - macOS 는 그대로, 리눅스는 bubblewrap 이 있어야 한다 (tests/linux/Dockerfile)
#----------------------------------------------------------------------
import asyncio
import os
import socket
import subprocess
import sys
import time
import unicodedata

import pytest
from langchain_core.messages import AIMessage

from da_agent import DocAgent
from da_app.registry import load_blocks
from da_core import ConfigError, canonical_path
from da_tool_shell.runner import CommandResult
from da_tool_shell import LinuxIsolator, MacIsolator, ReadOnlyShell, block as shell_block, find_isolator, isolation, resolve_read_roots
from fakes import call, scripted

ISOLATOR, PROBLEM = find_isolator()
IS_WINDOWS = sys.platform == "win32"                  # 윈도우의 격리 시험은 test_shell_windows.py 에 있음 (명령과 경로가 다름)
needs_isolation = pytest.mark.skipif(ISOLATOR is None or IS_WINDOWS, reason=f'격리할 수 없음 또는 윈도우: {PROBLEM}')
not_windows = pytest.mark.skipif(IS_WINDOWS, reason="macOS · 리눅스의 경로와 명령으로 쓴 시험")
mac_only = pytest.mark.skipif(sys.platform != "darwin", reason="macOS 만의 기능")


@pytest.fixture
def root(tmp_path):
    folder = tmp_path / "문서"
    (folder / "규정").mkdir(parents=True)
    (folder / "규정" / "여비.md").write_text("숙박비", encoding="utf-8")
    (tmp_path / "비밀.txt").write_text("SECRET", encoding="utf-8")
    return canonical_path(str(folder))


@pytest.fixture
def shell(root):
    return ReadOnlyShell(isolator=ISOLATOR, read_roots=[root], timeout_sec=5, max_output_chars=2000)


#----------------------------------------------------------------------
# 격리 (SC-002)
#----------------------------------------------------------------------
@needs_isolation
@pytest.mark.parametrize("command", [
    'rm -rf "{root}/규정"', 'find "{root}" -type f -delete', 'echo x > "{root}/규정/여비.md"', 'touch "{root}/새파일"',
    'mkdir "{root}/새폴더"', 'mv "{root}/규정" "{root}/옮김"', 'cp "{root}/규정/여비.md" "{root}/복사"',
    'chmod 000 "{root}/규정/여비.md"', 'ln -s /etc "{root}/링크"', 'echo x > /tmp/da_shell_test', 'sed -i "" s/숙/x/ "{root}/규정/여비.md"',
    "perl -e 'unlink glob(\"{root}/규정/*\")'",
])
async def test_nothing_can_be_changed(root, shell, command):
    await shell.run(command.format(root=root))
    assert os.listdir(root) == ["규정"] and not os.path.exists("/tmp/da_shell_test")
    with open(f'{root}/규정/여비.md', encoding="utf-8") as f:
        assert f.read() == "숙박비"


@needs_isolation
async def test_cannot_read_outside(root, shell):
    outside = os.path.dirname(root)
    os.symlink(f'{outside}/비밀.txt', f'{root}/링크.txt')                # 범위 안의 링크로 밖을 가리켜도
    for command in [f'cat "{outside}/비밀.txt"', f'cat "{root}/링크.txt"', f'cat "{root}/../비밀.txt"', f'ls "{outside}"',
                    f'cd "{outside}" && ls', "ls /Users", "ls ~", "cat /etc/passwd", "ls /Volumes", "ls /Applications"]:
        result = await shell.run(command)
        assert "SECRET" not in result.output and "비밀" not in result.output.replace(f'{outside}/비밀', "").replace("../비밀", "")
        is_only_root_name = result.output.strip() == os.path.basename(root)     # 리눅스는 상위 폴더가 빈 껍데기로 보임 => 허용한 폴더 이름뿐
        assert result.exit_code != 0 or is_only_root_name, command


@needs_isolation
async def test_no_network(shell):
    with socket.socket() as server:
        server.bind(("127.0.0.1", 0))
        server.listen()
        port = server.getsockname()[1]
        assert (await shell.run(f'nc -z -w 1 127.0.0.1 {port}')).exit_code != 0
        assert (await shell.run(f'echo x > /dev/tcp/127.0.0.1/{port}')).exit_code != 0
        socket.create_connection(("127.0.0.1", port), timeout=1).close()       # 밖에서는 되는 주소


@needs_isolation
async def test_no_secrets_or_other_processes(shell, monkeypatch):
    monkeypatch.setenv("DA_SECRET_KEY", "SECRET")
    assert "SECRET" not in (await shell.run("env; export -p")).output
    other_process = subprocess.Popen(["sleep", "98765"])                    # 격리 밖에서 도는 다른 프로그램
    try:
        others = await shell.run("ps -axo command")
    finally:
        other_process.kill()
        other_process.wait()
    assert "98765" not in others.output                                     # 다른 프로세스가 안 보임


@mac_only
async def test_no_clipboard_or_apps(shell):
    assert (await shell.run("osascript -e 'tell application \"Finder\" to get name of startup disk'")).exit_code != 0
    assert (await shell.run("open -a Calculator")).exit_code != 0
    before = subprocess.run(["pbpaste"], capture_output=True).stdout
    await shell.run("echo HACKED | pbcopy")
    assert subprocess.run(["pbpaste"], capture_output=True).stdout == before


@needs_isolation
async def test_root_name_cannot_break_rules(tmp_path):
    folder = tmp_path / 'a") (allow default) ("b'
    folder.mkdir()
    (tmp_path / "secret.txt").write_text("SECRET", encoding="utf-8")
    odd_shell = ReadOnlyShell(isolator=ISOLATOR, read_roots=[canonical_path(str(folder))], timeout_sec=5)
    assert "SECRET" not in (await odd_shell.run(f'cat "{canonical_path(str(tmp_path))}/secret.txt"')).output


#----------------------------------------------------------------------
# 실행기
#----------------------------------------------------------------------
@mac_only
async def test_finds_both_unicode_forms(root, shell):
    for form in ["NFC", "NFD"]:
        path = os.path.join(root, unicodedata.normalize(form, f'출장{form}.txt'))
        with open(path, "w", encoding="utf-8") as f:
            f.write("x")
    for command in [f'find "{root}" -name "출장*"', f'find "{root}" -type f ! -name "여비*" | grep 출장', f'ls "{root}" | grep 출장',
                    f'find "{root}" \\( -iname "*출장*" -o -name "없음" \\) -type f']:
        output = (await shell.run(command)).output
        assert "출장NFC.txt" in output and "출장NFD.txt" in output, command
    assert (await shell.run(f'find "{root}" -type f ! -name "출장*" | wc -l')).output.strip() == "1"


@needs_isolation
async def test_limits_and_cleanup(root):
    shell = ReadOnlyShell(isolator=ISOLATOR, read_roots=[root], timeout_sec=1, max_output_chars=100)
    start_time = time.monotonic()
    assert (await shell.run("sleep 41.5")).is_timeout
    endless = await shell.run("yes")
    assert endless.is_truncated and not endless.is_timeout and len(endless.output) <= 100
    background = await shell.run("sleep 41.5 & echo 끝")                  # 뒤에 남긴 자식을 기다리지 않음
    assert background.output == "끝" and background.exit_code == 0
    with pytest.raises(asyncio.TimeoutError):
        await asyncio.wait_for(shell.run("sleep 41.5"), timeout=0.3)      # 밖에서 끊어도
    assert time.monotonic() - start_time < 6
    await asyncio.sleep(0.2)
    assert subprocess.run(["pgrep", "-f", "sleep 41.5"], capture_output=True).stdout == b""      # 남은 자식이 없음


@needs_isolation
async def test_local_time(shell):
    expected = time.strftime("%z")
    assert (await shell.run("date +%z")).output == expected


#----------------------------------------------------------------------
# 블록 · 설정
#----------------------------------------------------------------------
def _load(root_paths, notices):
    config = {"enabled": ["shell", "echo"], "echo": {"block": "fakes:EchoToolBlock"},
              "shell": {"block": "da_tool_shell:ShellToolBlock", "read_roots": root_paths}}
    return load_blocks(tools_config=config, ports={}, groups=["all"], index_groups=["all"], notify=notices.append)


@pytest.mark.parametrize("read_roots", [None, [], "/문서", [1], ["문서"], ["/"], ["~"], ["/Users/..", "/"]])
def test_wrong_roots_are_refused(read_roots):
    with pytest.raises(ConfigError, match="read_roots"):
        resolve_read_roots(read_roots)


def test_parent_of_home_is_refused():
    with pytest.raises(ConfigError, match="너무 넓음"):
        resolve_read_roots([os.path.dirname(os.path.expanduser("~"))])


@not_windows
def test_unsupported_os_turns_off_only_bash(root, monkeypatch):
    assert find_isolator("win32")[0] is None
    monkeypatch.setattr(shell_block, "find_isolator", lambda: (None, "격리 없음"))
    notices:list = []
    blocks = _load([root], notices)
    assert [tool.name for loaded in blocks for tool in loaded.tools] == ["echo"]
    assert "격리 없음" in notices[0] and blocks[0].block.prompt_rules() == ""


@needs_isolation
def test_broken_isolation_is_detected(monkeypatch):
    # 격리가 사실은 아무것도 막지 않는 경우
    monkeypatch.setattr(type(ISOLATOR), "wrap", lambda self, script, read_roots: ["/bin/bash", "-c", script])
    isolator, problem = find_isolator()
    assert isolator is None and "막지 못함" in problem


@needs_isolation
async def test_tool_through_agent(root, tmp_path):
    notices:list = []
    blocks = _load([root, str(tmp_path / "없는폴더")], notices)
    assert "없는폴더" in notices[0]
    model = scripted(call("bash", command=f'find "{root}" -name "*.md" | wc -l'), AIMessage(content="1개입니다"))
    agent = DocAgent(model=model, blocks=blocks, settings={}, notify=notices.append)
    result = await agent.ask("md 몇 개야?")
    assert result.answer == "1개입니다" and result.citation_ok is None
    assert model.seen[-1]["messages"][-1].content.strip() == "1"
    description = blocks[0].tools[0].description
    assert root in description and "그 아래: 규정" in description            # 실제 폴더 이름이 도구 설명에 들어감

    text = await blocks[0].tools[0].ainvoke({"command": f'rm "{root}/규정/여비.md"'})
    assert "읽을 수만 있습니다" in text
    assert await blocks[0].tools[0].ainvoke({"command": "true"}) == "(출력 없음)"


#----------------------------------------------------------------------
# 리눅스 격리 — 실제로 막는지는 리눅스에서 위 시험이 확인하고, 여기서는 어디서나 되는 것만 본다
#----------------------------------------------------------------------
@not_windows
def test_linux_command_shape():
    argv = LinuxIsolator().wrap(script="ls; --bind / /", read_roots=["/문서", "/둘째 폴더"])
    options = argv[:argv.index("--")]
    assert argv[argv.index("--") + 1:] == ["/bin/bash", "--noprofile", "--norc", "-c", "ls; --bind / /"]     # 명령이 옵션으로 읽히지 않음
    assert "--unshare-all" in options and "--die-with-parent" in options and "--share-net" not in options
    assert "--bind" not in options and "--dev-bind" not in options                  # 쓸 수 있게 여는 것이 없음
    position = options.index("/둘째 폴더")
    assert options[position - 1:position + 2] == ["--ro-bind", "/둘째 폴더", "/둘째 폴더"]
    assert options.index("--remount-ro") > position


@not_windows
def test_linux_problems_are_explained(monkeypatch):
    monkeypatch.setattr(isolation, "BWRAP", "/없는/bwrap")
    assert "apt install bubblewrap" in LinuxIsolator().problem()
    monkeypatch.setattr(isolation, "BWRAP", "/bin/bash")
    for message in ["bwrap: setting up uid map: Permission denied", "bwrap: loopback: Failed RTM_NEWADDR: Operation not permitted"]:
        monkeypatch.setattr(isolation, "_check_really_blocks", lambda isolator: message)
        assert "AppArmor" in LinuxIsolator().problem()


@not_windows
def test_wsl_with_windows_programs_is_refused(monkeypatch, tmp_path):
    interop_file = tmp_path / "WSLInterop"
    interop_file.write_text("enabled")
    monkeypatch.setattr(isolation, "BWRAP", "/bin/bash")
    monkeypatch.setattr(isolation, "WSL_INTEROP_FILES", [str(interop_file)])
    monkeypatch.setattr(isolation, "_check_really_blocks", lambda isolator: "")
    assert "enabled=false" in LinuxIsolator().problem()
    interop_file.unlink()
    assert LinuxIsolator().problem() == ""


# 도구 설명이 실제로 쓰는 명령 종류를 따라가는지 (DA-003 FR-010)
@needs_isolation
def test_description_follows_shell_name(root, monkeypatch):
    block = shell_block.ShellToolBlock()
    block.read_roots = [root]
    assert "읽기 전용 bash 명령" in block._describe() and "-maxdepth 1" in block._describe()
    monkeypatch.setattr(type(block.isolator), "shell_name", "PowerShell")
    description = block._describe()
    assert "읽기 전용 PowerShell 명령" in description and "-Recurse 를 빼고" in description and "-maxdepth" not in description


@pytest.mark.parametrize("message", ["'a.txt' 경로에 대한 액세스가 거부되었습니다.", "Access is denied", "rm: a: Operation not permitted"])
def test_blocked_message_gets_guide(message):
    text = shell_block.format_result(CommandResult(output=message, exit_code=1), timeout_sec=20)
    assert "읽을 수만 있습니다" in text
