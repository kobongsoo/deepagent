#----------------------------------------------------------------------
# 경로 다루기 — 사용자가 말한 경로를 실제 파일로, 같은 파일은 늘 같은 글자로
# - 한글 파일 이름은 NFC(완성형) · NFD(자모 분리) 두 모양이 있어 둘 다 찾아본다
# - macOS 는 대소문자가 달라도 같은 파일이라, 디스크에 적힌 실제 이름으로 맞춘다
#----------------------------------------------------------------------
import hashlib
import ntpath
import os
import sys
import unicodedata

from .errors import ConfigError

__all__ = ["nfc", "find_existing_path", "canonical_path", "is_same_or_under", "resolve_read_roots", "make_doc_id",
           "make_file_id", "name_key", "is_network_path", "network_place"]


# 글자를 완성형(NFC)으로
def nfc(text:str)->str:
    return unicodedata.normalize("NFC", text)


# [bong][2026-12-19] 이름 비교용 글자 (한글 정규화 · 대소문자 · 빈칸 차이를 없앰)
def name_key(name:str)->str:
    return "".join(nfc(name).casefold().split())


#----------------------------------------------------------------------
# [bong][2026-12-23] 윈도우의 네트워크 주소(\\서버\공유 · //서버/공유 · \\?\UNC\…)인지 => 디스크를 건드리지 않고 글자로만 봄
# => 이런 주소는 '있는지' 묻기만 해도 윈도우가 그 서버에 로그인 정보를 보낸다. 허용한 곳인지 먼저 확인하고 열어야 한다
# -option : platform = sys.platform 값 (default=지금 OS). 맥 · 리눅스는 늘 False
#----------------------------------------------------------------------
def is_network_path(path_text:str, platform:str="")->bool:
    if (platform or sys.platform) != "win32":
        return False
    cleaned = path_text.strip().strip("\"'`“”‘’").strip()
    return cleaned.replace("/", "\\").startswith("\\\\")


# [bong][2026-12-23] 네트워크 주소의 서버 · 공유 이름 ('//Srv/문서/a.md' → '\\srv\문서')
def network_place(path_text:str)->str:
    cleaned = nfc(path_text.strip().strip("\"'`“”‘’").strip()).replace("/", "\\")
    return ntpath.splitdrive(ntpath.normpath(cleaned))[0].casefold()


#----------------------------------------------------------------------
# 사용자가 적은 경로 → 실제로 있는 경로
# => 비슷한 이름을 추측하지 않는다. 따옴표 · '~' · 상대경로 · 한글 정규화 차이만 맞춘다
# -in : path_text = '"~/규정 모음"' | 'docs/a.pdf'
# -option : base_dir = 상대경로 기준 폴더 (default=None → 지금 폴더)
# -out: path:str|None = '/Users/me/규정 모음' (없으면 None)
#----------------------------------------------------------------------
def find_existing_path(path_text:str, base_dir:str|None=None)->str|None:
    cleaned = path_text.strip().strip("\"'`“”‘’")
    if cleaned == "" or "\x00" in cleaned:
        return None
    if base_dir is None:
        base_dir = os.getcwd()

    expanded = os.path.expanduser(cleaned)                  # '~/…' → '/Users/me/…'
    absolute = os.path.join(base_dir, expanded)             # 절대경로면 그대로 남는다

    # 적힌 그대로 → 완성형 → 자모 분리 순서로 찾아봄
    candidates:list = [absolute, nfc(absolute), unicodedata.normalize("NFD", absolute)]
    for candidate in candidates:
        if os.path.exists(candidate):
            return os.path.normpath(candidate)
    return None


#----------------------------------------------------------------------
# 같은 파일이면 늘 같은 글자가 되는 경로 => doc_id 와 비교에 쓴다
# -in : path = 실제로 있는 경로
# -out: canonical:str = 링크를 풀고, 실제 대소문자로, NFC 로 맞춘 절대경로
#----------------------------------------------------------------------
def canonical_path(path:str)->str:
    try:
        real = os.path.realpath(path)
    except OSError:                         # [bong][2026-12-23] 윈도우에서 연결이 끊긴 네트워크 폴더 => 글자로만 정리
        real = os.path.abspath(path)
    if sys.platform == "darwin":
        real = _disk_case_path(real)
    return nfc(real)


#----------------------------------------------------------------------
# macOS : 디스크에 적힌 실제 이름(대소문자) 얻기 ('/volumes/A' → '/Volumes/A')
# -out: path:str (열 수 없으면 받은 값 그대로)
#----------------------------------------------------------------------
def _disk_case_path(path:str)->str:
    import fcntl                            # 유닉스에만 있어 여기서 import

    try:
        # [bong][2026-12-19] O_NONBLOCK 추가 => 파이프(FIFO) 파일은 쓰는 쪽이 없으면 여기서 영원히 멈췄음
        file_descriptor = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
    except OSError:
        return path
    try:
        raw = fcntl.fcntl(file_descriptor, fcntl.F_GETPATH, bytes(1024))
        return os.fsdecode(raw.split(b"\x00", 1)[0])
    except OSError:
        return path
    finally:
        os.close(file_descriptor)


#----------------------------------------------------------------------
# path 가 parent 이거나 그 아래인지 (둘 다 canonical_path 결과)
# -in : path = '/a/b/c.pdf', parent = '/a/b'
#----------------------------------------------------------------------
def is_same_or_under(path:str, parent:str)->bool:
    if path == parent:
        return True
    return path.startswith(parent.rstrip(os.sep) + os.sep)      # 윈도우는 구분 글자가 \\


#----------------------------------------------------------------------
# [bong][2026-12-19] 설정의 read_roots → 실제 폴더 경로 (da_tool_shell 에서 옮김 : 파일 읽기 블록도 같은 규칙을 씀)
# -in : read_roots = ['/문서', '~/문서']
# -option : section = 오류 글에 적을 설정 절 (default='tools.shell')
# -out: found:list = 있는 폴더의 실제 경로, missing:list = 없는 폴더 (잘못된 값이면 ConfigError)
#----------------------------------------------------------------------
def resolve_read_roots(read_roots, section:str="tools.shell")->tuple[list[str], list[str]]:
    is_path_list = isinstance(read_roots, list) and all(isinstance(item, str) for item in read_roots)
    if not is_path_list or len(read_roots) == 0:
        raise ConfigError(f'[{section}].read_roots 에 읽어도 되는 폴더를 적어야 함 (예: ["/문서"])')

    home = canonical_path(os.path.expanduser("~"))
    found:list = []
    missing:list = []
    for item in read_roots:
        expanded = os.path.expanduser(item.strip())
        if not os.path.isabs(expanded):
            raise ConfigError(f'[{section}].read_roots 는 절대경로나 ~ 로 적어야 함:{item!r}')
        path = canonical_path(expanded)
        # 홈이나 그 위를 통째로 열면 열쇠 · 비밀번호 파일까지 보인다
        if path == "/" or is_same_or_under(path=home, parent=path):
            raise ConfigError(f'[{section}].read_roots 가 너무 넓음:{item!r} (홈 안의 특정 폴더를 적으세요)')
        if os.path.isdir(path):
            found.append(path)
            continue
        try:
            real_path = os.path.realpath(expanded)
        except OSError:                         # [bong][2026-12-23] 끊긴 네트워크 폴더 => 없는 폴더로 알림
            missing.append(item)
            continue
        if os.path.isdir(real_path):          # 리눅스에서 이름이 NFD 로 저장된 폴더 => 적힌 그대로 써야 열림
            found.append(real_path)
        else:
            missing.append(item)
    return found, missing


#----------------------------------------------------------------------
# [bong][2026-12-19] 문서 id (da_index 에서 옮김 : 검색 블록도 경로로 색인 여부를 알아야 함)
# => 같은 파일은 파일 하나로 색인하든 폴더째 하든 늘 같은 값
# -in : path = canonical_path 결과
# -out: doc_id:str = 'd_fc2895e9fcee7453'
#----------------------------------------------------------------------
def make_doc_id(path:str)->str:
    return "d_" + hashlib.sha256(path.encode("utf-8")).hexdigest()[:16]


#----------------------------------------------------------------------
# [bong][2026-12-19] 색인하지 않고 파일에서 바로 읽은 문서의 근거 번호
# -in : path = canonical_path 결과
# -out: file_id:str = 'f_fc2895e9fcee7453'
#----------------------------------------------------------------------
def make_file_id(path:str)->str:
    return "f_" + hashlib.sha256(path.encode("utf-8")).hexdigest()[:16]
