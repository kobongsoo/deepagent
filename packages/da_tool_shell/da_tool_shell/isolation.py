#----------------------------------------------------------------------
# 격리 — 모델이 쓴 명령이 읽기만 할 수 있게 운영체제가 막도록 한다
# - macOS  : sandbox-exec (운영체제에 들어 있어 설치할 것 없음)
# - 리눅스 : bubblewrap (apt install bubblewrap) · 윈도우 : WSL2 안에서 리눅스용을 씀 (isolation_windows.py)
#   => 다른 운영체제는 ISOLATORS 에 같은 모양의 클래스를 더하면 된다
# - 주의 : 격리할 수 없으면 명령을 실행하지 않는다. '격리 없이 실행' 하는 길은 만들지 않는다
#----------------------------------------------------------------------
import os
import subprocess
import sys
import tempfile
import unicodedata

__all__ = ["MacIsolator", "LinuxIsolator", "find_isolator"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
SANDBOX_EXEC = "/usr/bin/sandbox-exec"
BWRAP = "/usr/bin/bwrap"
WSL_INTEROP_FILES = ["/proc/sys/fs/binfmt_misc/WSLInterop", "/proc/sys/fs/binfmt_misc/WSLInterop-late"]     # WSL 에서 .exe 실행이 켜져 있으면 생김
SHELL = "/bin/bash"
CHECK_TIMEOUT_SEC = 10

# 모두 막고(deny default) 명령이 도는 데 필요한 것만 연다 => 빠뜨린 길(클립보드 · 다른 앱 조종)이 남지 않게
MAC_BASE_RULES = """(version 1)
(deny default)
(allow process-fork)
(allow signal (target same-sandbox))
(allow sysctl-read)
(allow process-exec (subpath "/bin") (subpath "/usr/bin") (subpath "/usr/sbin"))
(allow file-read* (subpath "/bin") (subpath "/usr/bin") (subpath "/usr/sbin") (subpath "/usr/lib")
    (subpath "/usr/share") (subpath "/System/Library") (subpath "/System/Volumes/Preboot/Cryptexes")
    (subpath "/private/var/db/dyld") (subpath "/private/var/db/timezone") (literal "/private/etc/localtime")
    (literal "/dev/null") (literal "/dev/zero") (literal "/dev/random") (literal "/dev/urandom"))
(allow file-read* (literal "/"))
(allow file-read-metadata (literal "/var") (literal "/etc") (literal "/tmp") (literal "/private")
    (literal "/private/var") (literal "/private/var/db") (literal "/private/etc"))
(allow file-write-data (literal "/dev/null"))
"""

# 리눅스 : 격리 안에 읽기 전용으로 보여 줄 시스템 폴더 · 파일 (없으면 건너뜀). 적지 않은 것은 아예 보이지 않는다
LINUX_SYSTEM_PATHS = ["/usr/bin", "/usr/sbin", "/usr/lib", "/usr/lib32", "/usr/lib64", "/usr/libexec", "/usr/share",
                      "/etc/alternatives", "/etc/ld.so.cache"]
LINUX_TOP_FOLDERS = ["/bin", "/sbin", "/lib", "/lib32", "/lib64"]      # 요즘 배포판에서는 /usr 아래로 가는 링크

# macOS 는 한글 파일 이름이 자모로 쪼개져(NFD) 저장된 것이 섞여 있어 find -name "*한글*" 이 못 찾는다
# => find 의 이름 조건을 두 모양(NFC · NFD)으로 늘리고, 결과는 완성형(NFC)으로 돌려준다
MAC_PRELUDE = r'''
__nfc() { /usr/bin/iconv -c -f UTF-8-MAC -t UTF-8; }
find() {
  local args=() option="" item other
  for item in "$@"; do
    if [ -n "$option" ]; then
      other=$(printf '%s' "$item" | /usr/bin/iconv -f UTF-8 -t UTF-8-MAC)
      if [ "$other" != "$item" ]; then args+=("(" "$option" "$item" -o "$option" "$other" ")")
      else args+=("$option" "$item"); fi
      option=""
    else
      case "$item" in
        -name|-iname|-path|-ipath) option="$item" ;;
        *) args+=("$item") ;;
      esac
    fi
  done
  if [ -n "$option" ]; then args+=("$option"); fi
  /usr/bin/find "${args[@]}" | __nfc
  return "${PIPESTATUS[0]}"
}
ls() { /bin/ls "$@" | __nfc; return "${PIPESTATUS[0]}"; }
'''


#----------------------------------------------------------------------
# 경로를 sandbox 규칙 안의 글자로 (따옴표 · 역슬래시가 규칙을 깨지 않게)
#----------------------------------------------------------------------
def _quote(path:str)->str:
    escaped = path.replace("\\", "\\\\").replace('"', '\\"')
    return f'"{escaped}"'


# 한글 경로의 완성형(NFC) · 자모 분리(NFD) 두 모양
def _both_forms(path:str)->list[str]:
    forms = [unicodedata.normalize("NFC", path)]
    decomposed = unicodedata.normalize("NFD", path)
    if decomposed not in forms:
        forms.append(decomposed)
    return forms


# 명령 안에서 쓸 경로 => macOS · 리눅스는 그대로 (윈도우만 다름)
class SamePath:
    shell_name = "bash"                     # 모델이 쓸 명령 종류 (윈도우 내장 격리만 PowerShell)

    def inside_path(self, path:str)->str:
        return path


#######################################################################################################
# macOS 격리
#######################################################################################################
class MacIsolator(SamePath):
    prelude = MAC_PRELUDE                   # 명령 앞에 붙일 글
    locale = "en_US.UTF-8"
    is_name_form_free = True                # 이름이 NFC 든 NFD 든 같은 파일로 열림
    command_hint = "macOS 의 find · ls · du · stat · sort · wc 등"

    #------------------------------------------------------------------
    # 명령을 격리로 감싸기
    # -in : script = bash 명령 글, read_roots = 읽어도 되는 폴더의 실제 경로 목록
    # -out: argv:list = ['/usr/bin/sandbox-exec', '-p', 규칙, '/bin/bash', …]
    #------------------------------------------------------------------
    def wrap(self, script:str, read_roots:list[str])->list[str]:
        rules = MAC_BASE_RULES
        for read_root in read_roots:
            for root_form in _both_forms(read_root):
                rules += f'(allow file-read* (subpath {_quote(root_form)}))\n'
                # 위 폴더는 정보만 => 경로를 따라갈 수는 있지만 안의 목록은 못 봄
                parent = os.path.dirname(root_form)
                while parent != "/":
                    rules += f'(allow file-read-metadata (literal {_quote(parent)}))\n'
                    parent = os.path.dirname(parent)
        return [SANDBOX_EXEC, "-p", rules, SHELL, "--noprofile", "--norc", "-c", script]

    #------------------------------------------------------------------
    # 쓸 수 있는지
    # -out: problem:str = 쓸 수 없는 이유 ('' 이면 정상)
    #------------------------------------------------------------------
    def problem(self)->str:
        if not os.path.exists(SANDBOX_EXEC):
            return f'{SANDBOX_EXEC} 가 없음'
        return _check_really_blocks(self)


#######################################################################################################
# 리눅스 격리 => 허용한 폴더만 읽기 전용으로 보이는 빈 공간을 만들고 그 안에서 실행한다
# - 출처 : https://github.com/containers/bubblewrap
#######################################################################################################
class LinuxIsolator(SamePath):
    prelude = ""                            # 리눅스 명령은 감쌀 것이 없음
    locale = "C.UTF-8"                      # 배포판에 늘 있는 UTF-8 로캘
    is_name_form_free = False               # 리눅스는 NFC 와 NFD 이름을 다른 파일로 본다
    command_hint = "리눅스 GNU 의 find · ls · du · stat · sort · wc 등"

    #------------------------------------------------------------------
    # 명령을 격리로 감싸기 (-in · -out 은 MacIsolator 와 같음)
    #------------------------------------------------------------------
    def wrap(self, script:str, read_roots:list[str])->list[str]:
        # 1) 네트워크 · 프로세스 · 사용자 등을 모두 따로 떼고, 권한을 버림. deepagent 가 죽으면 같이 끝남
        argv = [BWRAP, "--unshare-all", "--die-with-parent", "--cap-drop", "ALL"]

        # 2) 명령이 도는 데 필요한 시스템 폴더 (읽기 전용)
        for path in LINUX_SYSTEM_PATHS:
            argv += ["--ro-bind-try", path, path]
        for path in LINUX_TOP_FOLDERS:
            if os.path.islink(path):
                argv += ["--symlink", os.readlink(path), path]
            else:
                argv += ["--ro-bind-try", path, path]
        argv += ["--proc", "/proc", "--dev", "/dev"]

        # 3) 읽어도 되는 폴더 (읽기 전용)
        for read_root in read_roots:
            argv += ["--ro-bind", read_root, read_root]

        # 4) 빈 공간 자체도 쓰기 금지 => 메모리에 파일을 쌓지 못하게
        argv += ["--remount-ro", "/dev", "--remount-ro", "/"]
        if len(read_roots) > 0:
            argv += ["--chdir", read_roots[0]]
        return argv + ["--", SHELL, "--noprofile", "--norc", "-c", script]

    # 쓸 수 없는 이유 ('' 이면 정상)
    def problem(self)->str:
        if not os.path.exists(BWRAP):
            return f'{BWRAP} 가 없음 — bubblewrap 을 설치하세요 (Ubuntu · Debian: sudo apt install bubblewrap)'
        # WSL 안에서 직접 돌릴 때 : 리눅스에서 실행한 윈도우 프로그램(.exe)은 격리 밖에서 돌 수 있음 => 켜져 있으면 쓰지 않음
        for interop_file in WSL_INTEROP_FILES:
            if os.path.exists(interop_file):
                return ("WSL 에서 윈도우 프로그램 실행이 켜져 있어 격리를 벗어날 수 있음 — /etc/wsl.conf 에 [interop] enabled=false 를 적고 "
                        "wsl --shutdown 으로 다시 켜세요")
        problem = _check_really_blocks(self)
        # 막혔을 때 bwrap 이 내는 말 => 'RTM_NEWADDR' 은 Ubuntu 24.04 의 AppArmor 제한에서 실제로 나온 것
        is_namespace_blocked = "namespace" in problem or "uid map" in problem or "RTM_NEWADDR" in problem
        if is_namespace_blocked:
            problem += " — 이 컴퓨터가 일반 사용자의 격리를 막고 있음. Ubuntu 24.04 이후는 bwrap 용 AppArmor 설정이 필요 (사용설명서 4.10)"
        return problem


#----------------------------------------------------------------------
# 격리가 실제로 막는지 확인 => 운영체제가 바뀌어 규칙이 안 먹으면 도구를 끄기 위해
# -in : isolator = 격리 객체
# -out: problem:str = 쓸 수 없는 이유 ('' 이면 정상)
#----------------------------------------------------------------------
def _check_really_blocks(isolator)->str:
    with tempfile.TemporaryDirectory() as folder:
        secret_path = os.path.join(os.path.realpath(folder), "secret")
        with open(secret_path, "w", encoding="utf-8") as f:
            f.write("SECRET")
        try:
            # 1) 명령은 돌아야 하고  2) 범위 밖은 읽히지 않아야 하고  3) 쓰기는 안 돼야 함
            script = f'echo READY; cat "{secret_path}"; echo CHANGED > "{secret_path}"'
            result = subprocess.run(isolator.wrap(script=script, read_roots=[]), capture_output=True, text=True,
                                    timeout=CHECK_TIMEOUT_SEC, stdin=subprocess.DEVNULL, env={})
        except (OSError, subprocess.TimeoutExpired) as e:
            return f'격리 실행 실패: {e}'
        with open(secret_path, encoding="utf-8") as f:
            is_unchanged = f.read() == "SECRET"
    if "READY" not in result.stdout:
        return f'격리 안에서 명령이 돌지 않음: {result.stderr.strip()[:200]}'
    if "SECRET" in result.stdout or not is_unchanged:
        return "격리가 읽기 · 쓰기를 막지 못함"
    return ""


# 운영체제(sys.platform) → 격리 방식
ISOLATORS:dict = {"darwin": MacIsolator, "linux": LinuxIsolator}


#----------------------------------------------------------------------
# 이 컴퓨터에서 쓸 격리 고르기
# -out: isolator = 격리 객체 (쓸 수 없으면 None), problem:str = 쓸 수 없는 이유
#----------------------------------------------------------------------
def find_isolator(platform:str=sys.platform)->tuple:
    if platform == "win32":
        from .isolation_windows import WindowsIsolator      # 저쪽이 이 파일을 import 하므로 여기서 부름
        isolator_class = WindowsIsolator
    else:
        isolator_class = ISOLATORS.get(platform)
    if isolator_class is None:
        return None, f'이 운영체제({platform})의 격리는 아직 지원하지 않음'
    isolator = isolator_class()
    problem = isolator.problem()
    if problem != "":
        return None, problem
    return isolator, ""
