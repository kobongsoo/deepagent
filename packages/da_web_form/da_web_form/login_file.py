#----------------------------------------------------------------------
# 로그인.yaml 읽기 (DA-026 FR-005 · 008 · 009)
#   id: user01
#   password: 비밀번호를 그대로 (따옴표 없이)
# - 비밀번호에는 # · : · ! 같은 글자가 흔하고 YAML 은 이것을 다른 뜻으로 읽는다
#   => 이 파일만은 YAML 로 읽지 않고, 'password:' 뒤의 글을 줄 끝까지 그대로 쓴다
# - 쓸 수 없는 까닭은 돌려주기만 한다. 그때는 사람이 로그인한다
#
# 호출 예시
# secret, reason = read_login(folder='~/deepagent/레시피/휴가신청전자결제', read_roots=['~/Documents/문서'])
#----------------------------------------------------------------------
import os
import re
import stat
import sys

from .types import LoginSecret

__all__ = ["LOGIN_FILE_NAME", "read_login", "has_login_file"]

LOGIN_FILE_NAME = "로그인.yaml"
MAX_FILE_BYTES = 4096
ENV_PREFIX = "env:"
LINE = re.compile(r"(id|password)[ \t]*:(.*)")


def has_login_file(folder:str)->bool:
    return os.path.lexists(os.path.join(folder, LOGIN_FILE_NAME))


# path 가 folder 안에 있는지 (링크를 푼 실제 위치로)
def _is_inside(path:str, folder:str)->bool:
    real_path = os.path.normcase(os.path.realpath(path))
    real_folder = os.path.normcase(os.path.realpath(os.path.expanduser(folder)))
    try:
        return os.path.commonpath([real_path, real_folder]) == real_folder
    except ValueError:                                  # 윈도우에서 드라이브가 다름
        return False


#----------------------------------------------------------------------
# 파일을 써도 되는지
# -in : path = 파일, info = 연 파일의 상태, read_roots = 모델이 읽을 수 있는 폴더들, home · shared_folder = 사용자 폴더 · 저장소 폴더
# -out: reason:str = 쓰면 안 되는 까닭 ('' 이면 됨)
#----------------------------------------------------------------------
def _refuse_reason(path:str, info:os.stat_result, read_roots:list[str], home:str, shared_folder:str)->str:
    if not _is_inside(path=path, folder=home):
        return "내 사용자 폴더 밖에 있습니다"
    if shared_folder != "" and _is_inside(path=path, folder=shared_folder):
        return "deepagent 프로그램 폴더 안에 있습니다. 내 레시피 폴더(~/deepagent/레시피)에 두세요"
    for root in read_roots:
        if _is_inside(path=path, folder=root):
            return f'모델이 읽을 수 있는 폴더({root}) 안에 있습니다'
    if sys.platform != "win32":
        if info.st_uid != os.getuid():
            return "내가 만든 파일이 아닙니다"
        if stat.S_IMODE(info.st_mode) & 0o077 != 0:
            return f"다른 사용자도 읽을 수 있습니다. 터미널에서 고치세요: chmod 600 '{path}'"
    return ""


# 'abc' · "abc" 처럼 감쌌으면 벗김
def _unquote(text:str)->str:
    is_quoted = len(text) >= 2 and text[0] == text[-1] and text[0] in "'\""
    return text[1:-1] if is_quoted else text


#----------------------------------------------------------------------
# 파일의 글 → (아이디, 비밀번호, 까닭). 까닭에는 줄 번호만 적고 글은 적지 않음
#----------------------------------------------------------------------
def _parse(text:str)->tuple[str, str, str]:
    found:dict = {}
    for number, line in enumerate(text.splitlines(), start=1):
        if line.strip() == "" or line.lstrip().startswith("#"):
            continue
        matched = LINE.fullmatch(line.strip())
        if matched is None or matched.group(1) in found:
            return "", "", f'{number}번째 줄을 읽을 수 없습니다. "id: 아이디"와 "password: 비밀번호" 두 줄만 적으세요'
        value = _unquote(matched.group(2).strip())
        if value.startswith(ENV_PREFIX):
            env_name = value[len(ENV_PREFIX):]
            value = os.environ.get(env_name, "")
            if value == "":
                return "", "", f'{matched.group(1)} 에 적은 환경변수가 없습니다'
        found[matched.group(1)] = value
    return found.get("id", ""), found.get("password", ""), ""


#----------------------------------------------------------------------
# 저장된 로그인 읽기
# -in : folder = 레시피 폴더, read_roots = 모델이 읽을 수 있는 폴더들
# -option : home = 사용자 폴더, shared_folder = 저장소 폴더 (여기 있으면 쓰지 않음)
# -out: (secret:LoginSecret | None, reason:str) => 파일이 없거나 비었으면 (None, ''), 쓸 수 없으면 (None, 까닭)
#----------------------------------------------------------------------
def read_login(folder:str, read_roots:list[str], home:str="~", shared_folder:str="")->tuple[LoginSecret | None, str]:
    path = os.path.join(folder, LOGIN_FILE_NAME)
    if not os.path.lexists(path):
        return None, ""
    if os.path.islink(path) or not os.path.isfile(path):
        return None, "보통 파일이 아닙니다 (바로가기 · 링크는 쓰지 않음)"
    try:
        with open(path, "rb") as f:
            reason = _refuse_reason(path=path, info=os.fstat(f.fileno()), read_roots=read_roots, home=home, shared_folder=shared_folder)
            if reason != "":
                return None, reason
            data = f.read(MAX_FILE_BYTES + 1)
        if len(data) > MAX_FILE_BYTES:
            return None, "파일이 너무 큽니다"
        user_id, password, reason = _parse(data.decode("utf-8-sig"))
    except OSError as e:
        return None, f'열 수 없습니다 ({e.strerror})'
    except UnicodeDecodeError:
        return None, "UTF-8 글이 아닙니다"
    if reason != "":
        return None, reason
    if user_id == "" and password == "":
        return None, ""
    if user_id == "":
        return None, "id 가 비어 있습니다"
    return LoginSecret(id=user_id, password=password), ""
