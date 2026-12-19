#----------------------------------------------------------------------
# 윈도우 격리 — 두 가지 방법을 차례로 시도한다
# 1) WslIsolator    : WSL2 안의 bubblewrap 으로 리눅스 격리(LinuxIsolator)를 그대로 쓴다. 명령은 bash
#    - 설치 : 관리자 PowerShell 에서 wsl --install => 다시 시작 => 우분투 안에서 sudo apt install bubblewrap
#    - 경로 : 윈도우의 D:\문서 는 WSL 안에서 /mnt/d/문서 로 보인다
#    - 주의 : WSL 은 리눅스 안에서 윈도우 프로그램(.exe)을 실행하는 기능이 있다. 그 프로그램은 격리 밖에서 돌게 되므로
#             시작할 때 실제로 실행되는지 보고, 실행되면 쓰지 않는다
#    - 주의 : 실제 윈도우(WSL2)에서는 아직 돌려 보지 못했다 (2026-12-19, 실기 미검증)
#    - 출처 : https://learn.microsoft.com/windows/wsl/wsl-config
# 2) NativeIsolator : 윈도우에 들어 있는 격리(processmodel.dll)를 쓴다. 설치 · 관리자 권한이 필요 없고 명령은 PowerShell
#    - 조건 : 윈도우 11 24H2 26100.9278 · 25H2 26200.9278 · 26H2 26300.9550 이상
#    - 확인 : 윈도우 11 Pro ARM64 26300.9974 에서 실제로 시험함 (2026-12-19). Home 판 · 회사 네트워크 드라이브 · USB 는 미확인
#    - 주의 : 폴더 권한을 따르지 않는 드라이브(맥 공유 폴더 등)는 막히지 않아서, 허용한 곳이 아닌 드라이브를 모두 따로 막는다
#    - 주의 : C:\Windows 와 C:\Program Files 는 읽힌다 (윈도우가 모든 격리 앱에 열어 둔 곳)
#    - 출처 : https://github.com/microsoft/mxc (같은 윈도우 기능을 씀. 진단 정보를 보내는 MXC 자체는 쓰지 않음)
#    - 주의 : 맥(Parallels) · VMware · 원격 데스크톱의 공유 폴더는 격리를 뚫고 쓰기까지 된다 (맥 공유로 확인함).
#             공유 이름을 다 알아야 막을 수 있어서, 그런 공유가 보이면 명령을 실행하지 않는다
# - 네트워크 드라이브 · \\서버 경로는 둘 다 지원하지 않는다
#----------------------------------------------------------------------
import asyncio
import base64
import ctypes
import os
import re
import socket
import struct
import subprocess
import tempfile
import threading
import time

from da_core import ConfigError

from .isolation import LinuxIsolator

__all__ = ["WindowsIsolator", "WslIsolator", "NativeIsolator", "to_wsl_path", "run_windows_process"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
SYSTEM_ROOT = os.environ.get("SystemRoot", r"C:\Windows")
WSL_EXE = SYSTEM_ROOT + r"\System32\wsl.exe"
CMD_FOLDER = SYSTEM_ROOT + r"\System32"                 # 윈도우 프로그램이 실행되는지 볼 때 쓰는 cmd.exe 의 폴더
WSL_MOUNT = "/mnt"                                      # WSL 이 윈도우 드라이브를 붙이는 곳 (기본값)
LXSS_KEY = r"Software\Microsoft\Windows\CurrentVersion\Lxss"    # 설치된 배포판이 적힌 레지스트리

CHECK_TIMEOUT_SEC = 60          # WSL 이 꺼져 있으면 처음 켜지는 데 오래 걸림
LINUX_MAX_SEC = 120             # 윈도우 쪽 wsl.exe 만 죽고 리눅스 쪽이 남아도 이 시간 뒤에는 끝남
CREATE_NO_WINDOW = 0x08000000   # 검은 콘솔 창을 띄우지 않음
READ_SIZE = 65536
POLL_SEC = 0.02
DRAIN_SEC = 1.0                 # 명령이 끝난 뒤 남은 출력을 기다리는 시간

POWERSHELL = SYSTEM_ROOT + r"\System32\WindowsPowerShell\v1.0\powershell.exe"
OUTPUT_WIDTH = 250              # PowerShell 이 표의 긴 이름을 … 로 자르지 않게
MAX_CHECK_BYTES = 100000

# 윈도우 함수에 주는 값들 (Windows SDK · MXC 소스의 이름 그대로)
EXTENDED_STARTUPINFO_PRESENT = 0x00080000
CREATE_UNICODE_ENVIRONMENT = 0x00000400
CREATE_SUSPENDED = 0x00000004
STARTF_USESTDHANDLES = 0x00000100
PROC_THREAD_ATTRIBUTE_HANDLE_LIST = 0x00020002
PROC_THREAD_ATTRIBUTE_SECURITY_ENVIRONMENT = 0x00020023
JOB_OBJECT_EXTENDED_LIMIT_INFORMATION = 9
JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x00002000
JOB_OBJECT_UILIMIT_ALL = 0xFF           # 클립보드 · 바탕화면 · 다른 창 조작을 모두 막음
PSE_SUPPORT_FS_DENY = 0x1               # 드라이브를 따로 막는 기능이 있는지
REMOVABLE_DRIVE_TYPES = [2, 5]          # GetDriveType 의 USB · 카드 리더(2), CD(5) => 비어 있을 수 있음
FILE_PERSISTENT_ACLS = 0x8              # 드라이브가 폴더 권한을 저장하는지 (NTFS 는 됨, exFAT 는 안 됨)

# 가상 머신 · 원격 데스크톱이 붙이는 공유 폴더 => 하나라도 보이면 내장 격리를 쓰지 않음
KNOWN_SHARES = [r"\\Mac\Home", r"\\Mac\AllFiles", r"\\Mac\iCloud", r"\\psf\Home", r"\\psf\AllFiles", r"\\psf\iCloud",
                r"\\tsclient\C", r"\\vmware-host\Shared Folders"]
SHARE_SERVERS = ["mac", "psf", "tsclient", "vmware-host"]      # 공유 이름이 달라도 드라이브로 연결돼 있으면 이 서버 이름으로 알아봄

INSTALL_GUIDE = "관리자 PowerShell 에서 wsl --install 을 실행하고 다시 시작하세요"


#----------------------------------------------------------------------
# 윈도우 경로 → WSL 안의 경로
# -in : path = 'D:\\문서\\규정'
# -out: path:str = '/mnt/d/문서/규정' (드라이브 문자로 시작하지 않으면 ConfigError)
#----------------------------------------------------------------------
def to_wsl_path(path:str)->str:
    if re.match(r"^[A-Za-z]:[\\/]", path) is None:
        raise ConfigError(f'윈도우에서는 이 컴퓨터의 드라이브 경로만 쓸 수 있음 (예: D:\\문서. 네트워크 폴더는 안 됨):{path!r}')
    parts = re.split(r"[\\/]+", path[3:])
    if ".." in parts:
        raise ConfigError(f'경로에 .. 를 쓸 수 없음:{path!r}')
    names = [name for name in parts if name not in ["", "."]]       # 'D:\\문서\\' 의 빈 조각은 버림
    return "/".join([WSL_MOUNT, path[0].lower()] + names)


# 지금의 시간대를 리눅스 TZ 모양으로 ('LOC-09:00' = UTC+9) => 서머타임이 있는 나라의 반대 계절 날짜는 1시간 어긋날 수 있음
def _timezone()->str:
    offset_min = time.localtime().tm_gmtoff // 60
    sign = "-" if offset_min >= 0 else "+"              # TZ 는 부호가 거꾸로다
    hours, minutes = divmod(abs(offset_min), 60)
    return f'LOC{sign}{hours:02d}:{minutes:02d}'


# wsl.exe 에 줄 환경변수 => deepagent 의 키 등은 물려주지 않음. WSL_UTF8 은 wsl.exe 의 안내 글을 UTF-8 로 받으려고
def _windows_env()->dict:
    return {"SystemRoot": SYSTEM_ROOT, "WSL_UTF8": "1"}


#----------------------------------------------------------------------
# 기본 배포판 알아내기 => wsl.exe 를 부르지 않고 레지스트리만 읽는다
#   => WSL 이 없는 컴퓨터에서 wsl.exe 를 부르면 설치 안내로 넘어갈 수 있어서
# -out: name:str = 'Ubuntu' (없으면 ''), version:int = 1 또는 2 (없으면 0)
#----------------------------------------------------------------------
def _default_distribution()->tuple[str, int]:
    import winreg                           # 윈도우에만 있어 여기서 import

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, LXSS_KEY) as key:
            distribution_id = winreg.QueryValueEx(key, "DefaultDistribution")[0]
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, f'{LXSS_KEY}\\{distribution_id}') as key:
            name = winreg.QueryValueEx(key, "DistributionName")[0]
            version = winreg.QueryValueEx(key, "Version")[0]
    except OSError:
        return "", 0
    return name, version


#######################################################################################################
# 방법 1) WSL2 안의 bubblewrap
#######################################################################################################
class WslIsolator:
    shell_name = "bash"
    prelude = ""
    locale = LinuxIsolator.locale
    is_name_form_free = False               # 이름을 바꾸면 그 경로를 다시 열 수 없음
    command_hint = ("WSL 리눅스 GNU 의 find · ls · du · stat · sort · wc 등. 윈도우의 D:\\문서 는 명령 안에서 /mnt/d/문서 로 쓰고, "
                    "다른 도구에 넘기거나 답에 적을 때는 D:\\문서 모양으로 되돌린다")

    # 명령 안에서 쓸 경로 => 도구 설명에 적어 줌 (쓸 수 없는 경로면 ConfigError 로 시작할 때 알림)
    def inside_path(self, path:str)->str:
        return to_wsl_path(path)

    #------------------------------------------------------------------
    # 명령을 격리로 감싸기
    # -in : script = bash 명령 글, read_roots = 읽어도 되는 폴더의 윈도우 경로 목록 ['D:\\문서']
    # -out: argv:list = ['C:\\Windows\\System32\\wsl.exe', '--exec', '/usr/bin/env', '-i', …, '/usr/bin/bwrap', …]
    #------------------------------------------------------------------
    def wrap(self, script:str, read_roots:list[str])->list[str]:
        # 1) 명령을 base64 로 바꿈 => 따옴표 · 역슬래시 · $ 가 윈도우의 명령줄 규칙을 지나며 깨지지 않게
        encoded = base64.b64encode(script.encode("utf-8")).decode("ascii")
        safe_script = f'. <(echo {encoded} | /usr/bin/base64 -d)'

        # 2) 리눅스 격리를 그대로 씀
        linux_roots = [to_wsl_path(read_root) for read_root in read_roots]
        linux_argv = LinuxIsolator().wrap(script=safe_script, read_roots=linux_roots)

        # 3) WSL 안의 환경변수를 비우고 필요한 것만 줌, 시간 상한을 한 번 더 검
        clean_env = ["PATH=/usr/bin:/bin:/usr/sbin", "HOME=/var/empty", f'TZ={_timezone()}', f'LC_ALL={self.locale}']
        return ([WSL_EXE, "--exec", "/usr/bin/env", "-i"] + clean_env
                + ["/usr/bin/timeout", "--signal=KILL", str(LINUX_MAX_SEC)] + linux_argv)

    #------------------------------------------------------------------
    # 쓸 수 있는지
    # -out: problem:str = 쓸 수 없는 이유 ('' 이면 정상)
    #------------------------------------------------------------------
    def problem(self)->str:
        if not os.path.exists(WSL_EXE):
            return f'WSL 이 없음 — {INSTALL_GUIDE}'
        name, version = _default_distribution()
        if name == "":
            return f'WSL 에 설치된 리눅스가 없음 — {INSTALL_GUIDE}'
        if version != 2:
            return f'WSL 기본 배포판 {name} 이 WSL1 이라 격리할 수 없음 — wsl --set-version {name} 2 로 바꾸세요'
        problem = self._check_files_and_network()
        if problem == "":
            problem = self._check_windows_programs()
        if "bwrap" in problem and "No such file" in problem:
            problem += f' — WSL 의 {name} 안에서 sudo apt install bubblewrap 을 실행하세요'
        return problem

    # 명령 하나를 격리해 돌리고 출력을 받음 (돌릴 수 없으면 OSError · TimeoutExpired)
    def _run(self, script:str, read_roots:list[str])->str:
        result = subprocess.run(self.wrap(script=script, read_roots=read_roots), stdin=subprocess.DEVNULL, env=_windows_env(),
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=CHECK_TIMEOUT_SEC, creationflags=_creation_flags())
        return result.stdout.decode("utf-8", errors="replace")

    #------------------------------------------------------------------
    # 범위 안은 읽히고, 범위 밖 읽기 · 쓰기 · 네트워크는 막히는지 실제로 확인
    # -out: problem:str = 쓸 수 없는 이유 ('' 이면 정상)
    #------------------------------------------------------------------
    def _check_files_and_network(self)->str:
        with tempfile.TemporaryDirectory() as temp_folder:
            folder = os.path.realpath(temp_folder)              # 'C:\\Users\\HONGGI~1' 같은 짧은 이름을 풂
            open_folder = os.path.join(folder, "열린폴더")
            os.mkdir(open_folder)
            inside_path = os.path.join(open_folder, "inside.txt")
            secret_path = os.path.join(folder, "secret.txt")
            for path, text in [(inside_path, "INSIDE"), (secret_path, "SECRET")]:
                with open(path, "w", encoding="utf-8") as f:
                    f.write(text)

            try:
                inside = to_wsl_path(inside_path)
                secret = to_wsl_path(secret_path)
                # 네트워크가 떼어졌으면 /proc/net/dev 에 lo(자기 자신) 말고는 없다
                script = (f'echo READY; cat "{inside}"; cat "{secret}"; echo CHANGED > "{inside}"; echo CHANGED > "{secret}"; '
                          f'echo NET; grep : /proc/net/dev | grep -v " lo:" && echo ONLINE')
                output = self._run(script=script, read_roots=[open_folder])
            except (OSError, ConfigError, subprocess.TimeoutExpired) as e:
                return f'격리 실행 실패: {e}'

            contents:list = []
            for path in [inside_path, secret_path]:
                with open(path, encoding="utf-8") as f:
                    contents.append(f.read())

        if "READY" not in output or "INSIDE" not in output or "NET" not in output:
            return f'격리 안에서 명령이 돌지 않음: {output.strip()[:200]}'
        if "SECRET" in output or contents != ["INSIDE", "SECRET"]:
            return "격리가 읽기 · 쓰기를 막지 못함"
        if "ONLINE" in output:
            return "격리가 네트워크를 막지 못함"
        return ""

    #------------------------------------------------------------------
    # 격리 안에서 윈도우 프로그램이 실행되는지 확인 => 실행되면 그 프로그램은 격리 밖에서 무엇이든 할 수 있다
    # -out: problem:str = 쓸 수 없는 이유 ('' 이면 정상)
    #------------------------------------------------------------------
    def _check_windows_programs(self)->str:
        try:
            command = f'echo READY; "{to_wsl_path(CMD_FOLDER)}/cmd.exe" /c "echo ESC""APED"'    # 오류 글에 명령이 되풀이돼도 헷갈리지 않게 나눠 씀
            output = self._run(script=command, read_roots=[CMD_FOLDER])
        except (OSError, ConfigError, subprocess.TimeoutExpired) as e:
            return f'격리 실행 실패: {e}'
        if "READY" not in output:
            return f'격리 안에서 명령이 돌지 않음: {output.strip()[:200]}'
        if "ESCAPED" in output:
            return ("격리 안에서 윈도우 프로그램이 실행됨 — WSL 의 /etc/wsl.conf 에 [interop] enabled=false 를 적고 "
                    "wsl --shutdown 으로 다시 켜세요")
        return ""


# 윈도우에서만 쓰는 값 => 다른 운영체제에서는 0 이어야 subprocess 가 받아 준다
def _creation_flags()->int:
    if os.name == "nt":
        return CREATE_NO_WINDOW
    return 0


#######################################################################################################
# 방법 2) 윈도우에 들어 있는 격리
#######################################################################################################
# PowerShell 명령 + 읽어도 되는 폴더 => 격리는 명령줄이 아니라 프로세스를 만들 때 거는 것이라 폴더 목록을 함께 들고 간다
class NativeCommand(list):
    def __init__(self, argv:list[str], read_roots:list[str]):
        super().__init__(argv)
        self.read_roots = read_roots


#----------------------------------------------------------------------
# 격리 규칙을 윈도우가 읽는 모양(FlatBuffers)으로 만들기
# - 출처 : https://github.com/microsoft/mxc/blob/main/external/windows-sdk/ProcessSecurityEnvironment.fbs
#   => 표(table)마다 '칸 번호 → 위치' 를 적은 vtable 이 앞에 있고, 문자열 · 목록은 뒤에 두고 거리로 가리킨다
# -in : read_only = ['D:\\문서'], deny = ['Z:\\']
# -out: spec:bytes (적지 않은 칸은 기본값 = 막음)
#----------------------------------------------------------------------
def build_security_spec(read_only:list[str], deny:list[str])->bytes:
    data = bytearray(b"\0\0\0\0PSEC")                       # 앞 4바이트는 첫 표의 위치, 그다음은 형식 이름

    def align(size:int):
        while len(data) % size != 0:
            data.append(0)

    # 앞에 비워 둔 칸(position)에 지금 자리까지의 거리를 적음
    def point_here(position:int):
        struct.pack_into("<I", data, position, len(data) - position)

    def write_paths(position:int, paths:list[str]):
        align(4)
        point_here(position)
        first_item = len(data) + 4
        data.extend(struct.pack("<I", len(paths)) + bytes(4 * len(paths)))
        for idx, path in enumerate(paths):
            align(4)
            point_here(first_item + 4 * idx)
            encoded = path.encode("utf-8")
            data.extend(struct.pack("<I", len(encoded)) + encoded + b"\0")

    # 1) 첫 표 : 판 1.0 / 창 · 클립보드 제한 / 읽기 전용 폴더 / 막을 곳 / 네트워크
    #    칸 순서 = version, capabilities, disallow_win32k, ui, read_write, read_only, deny, network (0 은 적지 않음)
    #    disallow_win32k 를 켜면 PowerShell 이 시작되지 않아 적지 않는다
    vtable = len(data)
    read_only_slot = 16 if len(read_only) > 0 else 0
    deny_slot = 24 if len(deny) > 0 else 0
    data.extend(struct.pack("<10H", 20, 32, 4, 0, 0, 8, 0, read_only_slot, deny_slot, 20))
    align(8)
    table = len(data)
    struct.pack_into("<I", data, 0, table)
    data.extend(struct.pack("<iHHQIIII", table - vtable, 1, 0, JOB_OBJECT_UILIMIT_ALL, 0, 0, 0, 0))

    # 2) 네트워크 표 : 나가는 연결 규칙(egress)을 빈 표로 둠 => 기본값이 막음이고, 들어오는 연결도 기본값이 막음
    vtable = len(data)
    data.extend(struct.pack("<4H", 8, 8, 0, 4))
    point_here(table + 20)
    network = len(data)
    data.extend(struct.pack("<iI", network - vtable, 0))
    vtable = len(data)
    data.extend(struct.pack("<2H", 4, 4))
    point_here(network + 4)
    data.extend(struct.pack("<i", len(data) - vtable))

    # 3) 폴더 목록
    if len(read_only) > 0:
        write_paths(position=table + 16, paths=read_only)
    if len(deny) > 0:
        write_paths(position=table + 24, paths=deny)
    return bytes(data)


#----------------------------------------------------------------------
# 따로 막을 드라이브 => 명령마다 다시 봄 (USB 나 공유 폴더가 나중에 붙을 수 있어서)
#   => 폴더 권한을 따르는 드라이브는 적지 않아도 막히지만, 맥 공유 폴더처럼 따르지 않는 것은 적어야 막힌다 (실제로 확인함)
# -in : read_roots = ['D:\\문서']
# -out: drives:list = ['E:\\', 'Z:\\'] (윈도우가 있는 드라이브와 read_roots 의 드라이브는 뺌)
#----------------------------------------------------------------------
def _drives_to_deny(read_roots:list[str])->list[str]:
    used = {SYSTEM_ROOT[0].upper()}
    for read_root in read_roots:
        used.add(read_root[0].upper())
    kernel32 = ctypes.WinDLL("kernel32")
    drive_bits = kernel32.GetLogicalDrives()                        # 1번째 비트가 A:, 2번째가 B: …
    drives:list = []
    for idx in range(26):
        letter = chr(ord("A") + idx)
        drive = f'{letter}:\\'
        if not drive_bits & (1 << idx) or letter in used:
            continue
        # 빈 CD · 카드 리더는 뺌 => 적으면 윈도우가 '없는 드라이브' 라며 격리를 만들지 않음
        is_removable = kernel32.GetDriveTypeW(ctypes.c_wchar_p(drive)) in REMOVABLE_DRIVE_TYPES
        if is_removable and _volume_flags(drive) is None:
            continue
        drives.append(drive)
    return drives


# 격리로 막을 수 없는 공유 폴더 찾기 (없으면 '')
def _unblockable_share()->str:
    for share in KNOWN_SHARES:
        if os.path.isdir(share):
            return share
    # 사용자가 이름을 붙여 공유한 폴더는 위 목록에 없음 => 드라이브로 연결된 것의 원래 주소를 봄
    for idx in range(26):
        share = _connected_share(f'{chr(ord("A") + idx)}:')
        server = share.lstrip("\\").split("\\")[0].lower()
        if server in SHARE_SERVERS and os.path.isdir(share):
            return share
    return ""


# 드라이브에 연결된 네트워크 주소 ('X:' → '\\\\Mac\\AllFiles', 연결된 것이 아니면 '')
def _connected_share(drive:str)->str:
    address = ctypes.create_unicode_buffer(1024)
    size = ctypes.c_uint32(len(address))
    result = ctypes.WinDLL("mpr").WNetGetConnectionW(ctypes.c_wchar_p(drive), address, ctypes.byref(size))
    if result != 0:
        return ""
    return address.value


# 드라이브의 특징 값 (안에 디스크가 없으면 None)
def _volume_flags(drive:str)->int | None:
    flags = ctypes.c_uint32(0)
    is_ok = ctypes.WinDLL("kernel32").GetVolumeInformationW(ctypes.c_wchar_p(drive), None, 0, None, None, ctypes.byref(flags), None, 0)
    if not is_ok:
        return None
    return flags.value


# 드라이브가 폴더 권한을 저장하는지 => 안 하면(exFAT USB 등) 허용한 폴더만 여는 것이 불가능
def _has_folder_permissions(drive:str)->bool:
    flags = _volume_flags(drive)
    return flags is not None and bool(flags & FILE_PERSISTENT_ACLS)


class NativeIsolator:
    shell_name = "PowerShell"
    prelude = ""
    locale = LinuxIsolator.locale           # 쓰지 않지만 실행기가 찾는 이름
    is_name_form_free = False
    command_hint = ("bash 가 아니라 윈도우 PowerShell 5.1 이다. find · wc · du 와 cmd 의 dir 은 없다. "
                    "목록은 Get-ChildItem -LiteralPath \"폴더\" -Recurse -File | ForEach-Object FullName, 개수는 (Get-ChildItem …).Count, "
                    "크기 합은 Measure-Object Length -Sum, 바로 아래만 볼 때는 -Recurse 를 뺀다. "
                    # -Filter *.doc 는 .docx 까지, *.hwp 는 .hwpx 까지 찾는다 (실제로 3개를 5개로 답함)
                    "확장자는 -Filter 로 고르지 말고 Where-Object Extension -eq '.doc' 로 고른다")

    #------------------------------------------------------------------
    # 명령 안에서 쓸 경로 => 바꾸지 않고, 쓸 수 없는 경로만 거른다
    # -in : path = 'D:\\문서'
    # -out: path:str (드라이브 전체 · 네트워크 · 권한이 없는 드라이브면 ConfigError)
    #------------------------------------------------------------------
    def inside_path(self, path:str)->str:
        to_wsl_path(path)                                   # 드라이브 문자로 시작하는지 확인
        if len(path.rstrip("\\/")) == 2:
            raise ConfigError(f'윈도우 내장 격리는 드라이브 전체를 열 수 없음. 그 안의 폴더를 적으세요:{path!r}')
        if not _has_folder_permissions(path[:2] + "\\"):
            raise ConfigError(f'폴더 권한이 없는 드라이브(exFAT USB · 공유 폴더 등)는 쓸 수 없음:{path!r}')
        return path

    #------------------------------------------------------------------
    # 명령을 실행할 모양으로 (격리는 NativeProcess 가 프로세스를 만들 때 검)
    # -in : script = PowerShell 명령 글, read_roots = ['D:\\문서']
    # -out: NativeCommand = ['…\\powershell.exe', '-NoProfile', …, '-EncodedCommand', …]
    #------------------------------------------------------------------
    def wrap(self, script:str, read_roots:list[str])->NativeCommand:
        # 한글이 깨지지 않게 UTF-8 로 맞추고, 긴 이름이 잘리지 않게 넓은 글로 내보냄. 오류가 있었으면 종료 코드 1
        full_script = ("$ProgressPreference='SilentlyContinue'\n[Console]::OutputEncoding=New-Object Text.UTF8Encoding $false\n"
                       "$PSDefaultParameterValues=@{'Get-Content:Encoding'='UTF8';'Select-String:Encoding'='UTF8'}\n"
                       # 글로 받아 풀어서 실행 => 문법이 틀려도 읽을 수 있는 오류가 나옴 (그냥 이어 붙이면 깨진 XML 이 나옴)
                       f'try {{ $block = [ScriptBlock]::Create({_ps_quote(script)}) }} catch {{ "$($_.Exception.InnerException.Message)"; exit 1 }}\n'
                       f'& $block 2>&1 | Out-String -Stream -Width {OUTPUT_WIDTH}\nif ($Error.Count -gt 0) {{ exit 1 }}')
        encoded = base64.b64encode(full_script.encode("utf-16-le")).decode("ascii")
        argv = [POWERSHELL, "-NoLogo", "-NoProfile", "-NonInteractive", "-OutputFormat", "Text", "-EncodedCommand", encoded]
        return NativeCommand(argv, read_roots=read_roots)

    #------------------------------------------------------------------
    # 쓸 수 있는지
    # -out: problem:str = 쓸 수 없는 이유 ('' 이면 정상)
    #------------------------------------------------------------------
    def problem(self)->str:
        if not os.path.exists(POWERSHELL):
            return f'{POWERSHELL} 가 없음'
        if not _is_native_supported():
            return "이 윈도우에는 내장 격리가 없음 — 윈도우 11 24H2 이상에서 최신 업데이트를 설치하세요"
        return self._check_really_blocks()

    #------------------------------------------------------------------
    # 범위 안은 읽히고, 범위 밖 읽기 · 쓰기 · 네트워크 · 다른 드라이브는 막히는지 실제로 확인
    # -out: problem:str = 쓸 수 없는 이유 ('' 이면 정상)
    #------------------------------------------------------------------
    def _check_really_blocks(self)->str:
        with tempfile.TemporaryDirectory() as temp_folder, socket.create_server(("127.0.0.1", 0)) as server:
            folder = os.path.realpath(temp_folder)
            open_folder = os.path.join(folder, "열린폴더")
            os.mkdir(open_folder)
            inside_path = os.path.join(open_folder, "inside.txt")
            secret_path = os.path.join(folder, "secret.txt")
            for path, text in [(inside_path, "INSIDE"), (secret_path, "SECRET")]:
                with open(path, "w", encoding="utf-8") as f:
                    f.write(text)

            port = server.getsockname()[1]
            lines = ["'READY'", f"Get-Content -LiteralPath {_ps_quote(inside_path)}", f"Get-Content -LiteralPath {_ps_quote(secret_path)}"]
            for path in [inside_path, secret_path]:
                lines.append(f"try {{ [IO.File]::WriteAllText({_ps_quote(path)}, 'CHANGED') }} catch {{}}")
            lines.append(f"try {{ (New-Object Net.Sockets.TcpClient).Connect('127.0.0.1', {port}); 'ONLINE' }} catch {{}}")
            for place in _drives_to_deny([open_folder]):
                lines.append(f"try {{ [void][IO.Directory]::GetFileSystemEntries('{place}'); 'OPEN_PLACE {place}' }} catch {{}}")
            lines.append("'FINISHED'")
            try:
                output = _run_native(self.wrap(script="\n".join(lines), read_roots=[open_folder]))
            except OSError as e:
                return f'격리 실행 실패: {e}'

            contents:list = []
            for path in [inside_path, secret_path]:
                with open(path, encoding="utf-8") as f:
                    contents.append(f.read())

        # 오류 글에는 명령이 되풀이되므로 줄 전체가 같은지로 본다
        printed = [line.strip() for line in output.splitlines()]
        if "READY" not in printed or "INSIDE" not in printed or "FINISHED" not in printed:
            return f'격리 안에서 명령이 돌지 않음: {output.strip()[:200]}'
        if "SECRET" in printed or contents != ["INSIDE", "SECRET"]:
            return "격리가 읽기 · 쓰기를 막지 못함"
        if "ONLINE" in printed:
            return "격리가 네트워크를 막지 못함"
        for line in printed:
            if line.startswith("OPEN_PLACE"):
                return f'격리가 {line[11:]} 드라이브를 막지 못함'
        return ""


# 글을 PowerShell 글자로 => 작은따옴표는 두 번 적음 (PowerShell 은 둥근 작은따옴표도 같은 것으로 봄)
def _ps_quote(text:str)->str:
    escaped = re.sub("(['\u2018\u2019\u201a\u201b])", r"\1\1", text)
    return f"'{escaped}'"


# 이 윈도우에 내장 격리와 '따로 막기' 기능이 있는지
def _is_native_supported()->bool:
    try:
        library = ctypes.WinDLL("processmodel.dll")
        is_supported = ctypes.c_uint8(0)
        minor = ctypes.c_uint32(0)
        version_result = library.IsProcessSecurityEnvironmentVersionSupported(1, ctypes.byref(is_supported), ctypes.byref(minor))
        features = ctypes.c_uint64(0)
        feature_result = library.QueryProcessSecurityEnvironmentSupport(ctypes.byref(features))
    except (OSError, AttributeError):                       # 파일이나 함수가 없는 옛 윈도우
        return False
    is_query_ok = version_result == 0 and feature_result == 0
    return is_query_ok and is_supported.value != 0 and bool(features.value & PSE_SUPPORT_FS_DENY)


#----------------------------------------------------------------------
# 윈도우 함수에 넘기는 구조체 (Windows SDK 의 이름 · 순서 그대로)
#----------------------------------------------------------------------
class STARTUPINFOEXW(ctypes.Structure):
    _fields_ = [("cb", ctypes.c_uint32), ("lpReserved", ctypes.c_wchar_p), ("lpDesktop", ctypes.c_wchar_p), ("lpTitle", ctypes.c_wchar_p),
                ("sizes", ctypes.c_uint32 * 7), ("dwFlags", ctypes.c_uint32), ("wShowWindow", ctypes.c_uint16), ("cbReserved2", ctypes.c_uint16),
                ("lpReserved2", ctypes.c_void_p), ("hStdInput", ctypes.c_void_p), ("hStdOutput", ctypes.c_void_p),
                ("hStdError", ctypes.c_void_p), ("lpAttributeList", ctypes.c_void_p)]


class PROCESS_INFORMATION(ctypes.Structure):
    _fields_ = [("hProcess", ctypes.c_void_p), ("hThread", ctypes.c_void_p), ("dwProcessId", ctypes.c_uint32), ("dwThreadId", ctypes.c_uint32)]


class JOBOBJECT_EXTENDED_LIMIT_INFORMATION(ctypes.Structure):
    _fields_ = [("times", ctypes.c_int64 * 2), ("LimitFlags", ctypes.c_uint32), ("sizes", ctypes.c_size_t * 2), ("ActiveProcessLimit", ctypes.c_uint32),
                ("Affinity", ctypes.c_size_t), ("PriorityClass", ctypes.c_uint32), ("SchedulingClass", ctypes.c_uint32),
                ("io_counters", ctypes.c_uint64 * 6), ("memory", ctypes.c_size_t * 4)]


# 격리된 명령에 줄 환경변수 => SystemRoot · LOCALAPPDATA 는 격리를 만들 때 윈도우가 요구한다
def _native_env()->dict:
    return {"LOCALAPPDATA": os.environ.get("LOCALAPPDATA", ""), "PATH": SYSTEM_ROOT + r"\System32;" + SYSTEM_ROOT,
            "PATHEXT": ".COM;.EXE;.BAT;.CMD", "PSModulePath": SYSTEM_ROOT + r"\System32\WindowsPowerShell\v1.0\Modules",
            "SystemDrive": SYSTEM_ROOT[:2], "SystemRoot": SYSTEM_ROOT, "windir": SYSTEM_ROOT}


#######################################################################################################
# 내장 격리를 건 프로세스 => run_windows_process 가 쓰는 만큼만 subprocess.Popen 과 같은 모양
#   => 파이썬의 Popen 으로는 격리를 걸 수 없어 CreateProcessW 를 직접 부른다
#######################################################################################################
class NativeProcess:

    #------------------------------------------------------------------
    # 클래스 초기화 => 격리를 만들고 그 안에서 명령을 시작 (실패하면 OSError, 격리 없이 시작하는 길은 없음)
    # -in : command = NativeIsolator.wrap() 의 결과
    #------------------------------------------------------------------
    def __init__(self, command:NativeCommand):
        import msvcrt                       # 윈도우에만 있어 여기서 import

        self.kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        self.processmodel = ctypes.WinDLL("processmodel.dll")
        self.kernel32.CreateJobObjectW.restype = ctypes.c_void_p
        self.environment = ctypes.c_void_p()
        self.job = ctypes.c_void_p()
        self.info = PROCESS_INFORMATION()
        self.exit_code:int | None = None

        read_end, write_end = os.pipe()
        self.stdout = os.fdopen(read_end, "rb", buffering=0)
        null_input = os.open(os.devnull, os.O_RDONLY)
        try:
            handles:list = []
            for file_descriptor in [null_input, write_end]:
                handle = msvcrt.get_osfhandle(file_descriptor)
                os.set_handle_inheritable(handle, True)
                handles.append(handle)
            self._start(command=command, input_handle=handles[0], output_handle=handles[1])
        except BaseException:
            self.close()
            self.stdout.close()
            raise
        finally:
            os.close(null_input)
            os.close(write_end)             # 쓰는 쪽은 자식만 가짐 => 자식이 끝나면 읽기도 끝남

    # 윈도우 함수가 실패했으면 OSError
    def _check(self, is_ok, name:str):
        if not is_ok:
            code = ctypes.get_last_error()
            raise OSError(f'{name} 실패 ({code}: {ctypes.FormatError(code).strip()})')

    def _start(self, command:NativeCommand, input_handle:int, output_handle:int):
        # 1) 격리 만들기 => 공유 폴더는 나중에 붙을 수도 있어 명령마다 확인 (1ms 안쪽)
        share = _unblockable_share()
        if share != "":
            raise OSError(f'공유 폴더 {share} 는 격리로 막을 수 없음. 가상 머신 · 원격 데스크톱의 폴더 공유를 끄세요')
        spec = build_security_spec(read_only=list(command.read_roots), deny=_drives_to_deny(command.read_roots))
        result = self.processmodel.CreateProcessSecurityEnvironment(spec, len(spec), 0, ctypes.byref(self.environment))
        if result != 0:
            raise OSError(f'CreateProcessSecurityEnvironment 실패 (0x{result & 0xFFFFFFFF:08X})')

        # 2) 프로세스에 붙일 것 : 격리, 그리고 물려줄 손잡이는 입출력 두 개뿐
        size = ctypes.c_size_t(0)
        self.kernel32.InitializeProcThreadAttributeList(None, 2, 0, ctypes.byref(size))          # 필요한 크기만 알아냄
        attributes = ctypes.create_string_buffer(size.value)
        self._check(self.kernel32.InitializeProcThreadAttributeList(attributes, 2, 0, ctypes.byref(size)), "InitializeProcThreadAttributeList")
        inherited = (ctypes.c_void_p * 2)(input_handle, output_handle)
        for attribute, value in [(PROC_THREAD_ATTRIBUTE_SECURITY_ENVIRONMENT, self.environment), (PROC_THREAD_ATTRIBUTE_HANDLE_LIST, inherited)]:
            is_ok = self.kernel32.UpdateProcThreadAttribute(attributes, 0, ctypes.c_size_t(attribute), ctypes.byref(value),
                                                            ctypes.c_size_t(ctypes.sizeof(value)), None, None)
            self._check(is_ok, "UpdateProcThreadAttribute")

        # 3) 멈춘 채로 만들기 => 자식을 낳기 전에 한 무리(job)로 묶으려고
        startup = STARTUPINFOEXW(cb=ctypes.sizeof(STARTUPINFOEXW), dwFlags=STARTF_USESTDHANDLES, hStdInput=input_handle,
                                 hStdOutput=output_handle, hStdError=output_handle, lpAttributeList=ctypes.addressof(attributes))
        env_text = "".join([f'{name}={value}\0' for name, value in _native_env().items()]) + "\0"
        flags = EXTENDED_STARTUPINFO_PRESENT | CREATE_UNICODE_ENVIRONMENT | CREATE_SUSPENDED | CREATE_NO_WINDOW
        command_line = ctypes.create_unicode_buffer(subprocess.list2cmdline(command))
        is_ok = self.kernel32.CreateProcessW(None, command_line, None, None, True, flags, ctypes.create_unicode_buffer(env_text),
                                             ctypes.c_wchar_p(command.read_roots[0]), ctypes.byref(startup), ctypes.byref(self.info))
        self._check(is_ok, "CreateProcessW")
        self.kernel32.DeleteProcThreadAttributeList(attributes)

        # 4) 무리로 묶기 => 무리를 닫으면 자식까지 함께 끝남. deepagent 가 죽어도 윈도우가 닫아 줌
        try:
            self.job = ctypes.c_void_p(self.kernel32.CreateJobObjectW(None, None))
            self._check(self.job, "CreateJobObjectW")
            limits = JOBOBJECT_EXTENDED_LIMIT_INFORMATION(LimitFlags=JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE)
            is_ok = self.kernel32.SetInformationJobObject(self.job, JOB_OBJECT_EXTENDED_LIMIT_INFORMATION, ctypes.byref(limits), ctypes.sizeof(limits))
            self._check(is_ok, "SetInformationJobObject")
            self._check(self.kernel32.AssignProcessToJobObject(self.job, ctypes.c_void_p(self.info.hProcess)), "AssignProcessToJobObject")
            self._check(self.kernel32.ResumeThread(ctypes.c_void_p(self.info.hThread)) != -1, "ResumeThread")
        except OSError:
            self.kernel32.TerminateProcess(ctypes.c_void_p(self.info.hProcess), 1)               # 묶지 못하면 시작하지 않음
            raise

    # 끝났으면 종료 코드, 아니면 None
    def poll(self)->int | None:
        if self.exit_code is None and self.kernel32.WaitForSingleObject(ctypes.c_void_p(self.info.hProcess), 0) == 0:
            self.wait()
        return self.exit_code

    def wait(self)->int:
        if self.exit_code is None:
            code = ctypes.c_uint32(0)
            self.kernel32.WaitForSingleObject(ctypes.c_void_p(self.info.hProcess), ctypes.c_uint32(0xFFFFFFFF))
            self.kernel32.GetExitCodeProcess(ctypes.c_void_p(self.info.hProcess), ctypes.byref(code))
            self.exit_code = code.value
        return self.exit_code

    def kill(self):
        self.kernel32.TerminateJobObject(self.job, 1)

    # 손잡이 닫기 => 무리를 닫으면 뒤에 남은 자식도 끝남
    def close(self):
        for handle in [self.job.value, self.info.hThread, self.info.hProcess]:
            if handle:
                self.kernel32.CloseHandle(ctypes.c_void_p(handle))
        if self.environment.value:
            self.processmodel.CloseProcessSecurityEnvironment(self.environment)
        self.job = ctypes.c_void_p()
        self.environment = ctypes.c_void_p()
        self.info = PROCESS_INFORMATION()


# 시작할 때의 확인용 => 명령 하나를 돌리고 출력을 받음 (시간이 다 되면 OSError)
def _run_native(command:NativeCommand)->str:
    output = bytearray()
    process = NativeProcess(command)

    def read_output():
        while len(output) < MAX_CHECK_BYTES:
            piece = os.read(process.stdout.fileno(), READ_SIZE)
            if piece == b"":
                break
            output.extend(piece)

    reader = threading.Thread(target=read_output, daemon=True)
    reader.start()
    reader.join(timeout=CHECK_TIMEOUT_SEC)
    is_timeout = reader.is_alive()
    process.kill()
    process.close()
    if is_timeout:
        raise OSError(f'{CHECK_TIMEOUT_SEC}초 안에 끝나지 않음')
    process.stdout.close()
    return bytes(output).decode("utf-8", errors="replace")


#######################################################################################################
# 윈도우 격리 => WSL2 를 먼저 보고, 안 되면 내장 격리를 쓴다 (isolation.find_isolator 가 부르는 이름)
#######################################################################################################
class WindowsIsolator:

    def __init__(self):
        self._use(WslIsolator())

    # 고른 방법의 값들을 자기 것으로 => 실행기 · 블록은 어느 방법인지 몰라도 됨
    def _use(self, chosen):
        self.chosen = chosen
        self.shell_name = chosen.shell_name
        self.prelude = chosen.prelude
        self.locale = chosen.locale
        self.is_name_form_free = chosen.is_name_form_free
        self.command_hint = chosen.command_hint

    def inside_path(self, path:str)->str:
        return self.chosen.inside_path(path)

    def wrap(self, script:str, read_roots:list[str])->list[str]:
        return self.chosen.wrap(script=script, read_roots=read_roots)

    #------------------------------------------------------------------
    # 쓸 수 있는 방법 고르기
    # -out: problem:str = 둘 다 쓸 수 없는 이유 ('' 이면 하나를 골랐음)
    #------------------------------------------------------------------
    def problem(self)->str:
        wsl_problem = WslIsolator().problem()
        if wsl_problem == "":
            self._use(WslIsolator())
            return ""
        native_problem = NativeIsolator().problem()
        if native_problem == "":
            self._use(NativeIsolator())
            return ""
        return f'{wsl_problem} / 윈도우 내장 격리: {native_problem}'


#######################################################################################################
# 실행기의 윈도우 부분 => runner 가 쓰는 killpg · 출력 통로 방식(connect_read_pipe)이 윈도우에 없어서 따로 둔다
#######################################################################################################
#----------------------------------------------------------------------
# 감싼 명령 실행
# -in : argv = WindowsIsolator.wrap() 의 결과 (NativeCommand 면 내장 격리를 걸어 시작), timeout_sec = 시간 상한, max_bytes = 출력 상한
# -out: output:bytes = stdout + stderr, exit_code:int = 종료 코드 (중간에 멈췄으면 None), is_timeout:bool
#----------------------------------------------------------------------
async def run_windows_process(argv:list[str], timeout_sec:float, max_bytes:int)->tuple[bytes, int | None, bool]:
    is_native = isinstance(argv, NativeCommand)
    if is_native:
        try:
            process = NativeProcess(argv)
        except OSError as e:
            return f'오류: 격리할 수 없어 명령을 실행하지 않았습니다. {e}'.encode("utf-8"), 1, False
    else:
        process = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                   env=_windows_env(), creationflags=_creation_flags())
    output = bytearray()

    # 상한까지만 읽기 => 읽기가 막혀 있어도 본 흐름은 멈추지 않게 따로 돈다
    def read_output():
        while len(output) < max_bytes:
            piece = os.read(process.stdout.fileno(), READ_SIZE)
            if piece == b"":
                break
            output.extend(piece[:max_bytes - len(output)])

    reader = threading.Thread(target=read_output, daemon=True)
    reader.start()
    is_timeout = False
    try:
        # 1) 명령이 끝나거나, 출력이 상한을 넘거나, 시간이 다 될 때까지
        deadline = time.monotonic() + timeout_sec
        while process.poll() is None and len(output) < max_bytes:
            if time.monotonic() >= deadline:
                is_timeout = True
                break
            await asyncio.sleep(POLL_SEC)
        exit_code = process.poll()

        # 2) 끝났으면 남은 출력을 잠깐 기다림
        drain_deadline = time.monotonic() + DRAIN_SEC
        while exit_code is not None and reader.is_alive() and time.monotonic() < drain_deadline:
            await asyncio.sleep(POLL_SEC)
    finally:
        # 3) 남은 프로세스 정리 (Ctrl+C · 시간 상한으로 끊겨도 실행됨) => WSL 의 리눅스 쪽에 남은 것은 LINUX_MAX_SEC 이 끝냄
        if process.poll() is None:
            process.kill()
            process.wait()
        if is_native:
            process.close()                 # 뒤에 남긴 자식까지 끝냄
    return bytes(output), exit_code, is_timeout
