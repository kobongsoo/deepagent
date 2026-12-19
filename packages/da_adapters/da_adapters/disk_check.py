#----------------------------------------------------------------------
# 폴더가 있는 디스크가 암호화되어 있는지 (DA-006 FR-019)
# - 맥 : FileVault  · 리눅스 : LUKS(dm-crypt)  · 윈도우 : BitLocker
# - 알아내지 못하면 None => 부르는 쪽은 암호화되지 않은 것으로 다룬다
# - 리눅스 · 윈도우는 아직 실제 컴퓨터에서 확인하지 않았다 (2026-12-19)
#----------------------------------------------------------------------
import os
import plistlib
import subprocess
import sys

__all__ = ["is_disk_encrypted"]

COMMAND_TIMEOUT_SEC = 20


# 운영체제 명령 하나 실행 → 출력 (실패하면 None)
def _run(command:list[str])->bytes | None:
    try:
        done = subprocess.run(command, capture_output=True, timeout=COMMAND_TIMEOUT_SEC, check=True)
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout


#----------------------------------------------------------------------
# -in : path = '/Users/hong' (이 폴더가 있는 디스크를 봄)
# -out: True = 암호화됨, False = 아님, None = 알 수 없음
#----------------------------------------------------------------------
def is_disk_encrypted(path:str)->bool | None:
    full_path = os.path.realpath(os.path.expanduser(path))
    if not os.path.exists(full_path):
        return None
    if sys.platform == "darwin":
        return _check_mac(full_path)
    if sys.platform.startswith("linux"):
        return _check_linux(full_path)
    if sys.platform == "win32":
        return _check_windows(full_path)
    return None


# => Encryption 값은 애플 칩에서 비밀번호 없이 열리는 디스크도 true 라서 FileVault 값을 본다
def _check_mac(full_path:str)->bool | None:
    mount_point = full_path
    while not os.path.ismount(mount_point):
        mount_point = os.path.dirname(mount_point)
    output = _run(["/usr/sbin/diskutil", "info", "-plist", mount_point])
    if output is None:
        return None
    try:
        return plistlib.loads(output).get("FileVault")
    except (plistlib.InvalidFileException, ValueError):
        return None


def _check_linux(full_path:str)->bool | None:
    source = _run(["findmnt", "-no", "SOURCE", "-T", full_path])
    if source is None or not source.startswith(b"/dev/"):
        return None
    device = source.decode("utf-8", "replace").strip().split("[")[0]        # btrfs 는 '/dev/sda1[/home]' 모양
    types = _run(["lsblk", "-sno", "TYPE", device])                         # 이 장치와 그 아래 장치들의 종류
    if types is None:
        return None
    return "crypt" in types.decode("utf-8", "replace").split()


# 탐색기가 보여 주는 값 (1 = 보호 켜짐). manage-bde 와 달리 관리자 권한이 없어도 된다
def _check_windows(full_path:str)->bool | None:
    drive = os.path.splitdrive(full_path)[0]
    if len(drive) != 2 or not drive[0].isalpha():
        return None
    script = f"(New-Object -ComObject Shell.Application).NameSpace('{drive}').Self.ExtendedProperty('System.Volume.BitLockerProtection')"
    output = _run(["powershell", "-NoProfile", "-Command", script])
    if output is None or output.strip() == b"":
        return None
    return output.strip() == b"1"
