#----------------------------------------------------------------------
# 새 파일 저장 — 이름 검사, 정한 폴더 바로 아래에만, 덮어쓰지 않고
#----------------------------------------------------------------------
import contextlib
import os
import re

from da_core import ConfigError, canonical_path, is_hidden_character, is_same_or_under, nfc

__all__ = ["clean_file_name", "resolve_output_dir", "save_new_file"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
MAX_NAME_BYTES = 255                                # 파일 이름 길이 상한 (한글은 한 글자에 3바이트)
FORBIDDEN_CHARACTERS = set("/\\:*?\"<>|")           # 폴더 구분 글자와 윈도우에서 쓸 수 없는 글자
WINDOWS_RESERVED = re.compile(r"^(con|prn|aux|nul|com[0-9]|lpt[0-9])(\.|$)", re.IGNORECASE)


#----------------------------------------------------------------------
# [bong][2026-12-31] 이름 끝에 확장자와 똑같은 말이 한 번 더 붙었으면 뺌 (DA-044)
# => 양식 이름(교육결과보고서.hwpx)을 본 모델이 문서 종류 자리에 형식까지 적는 일이 있음. 다른 형식의 말('hwpx_안내.docx')은 그대로 둠
# -in : name = '제품_교육_hwpx.hwpx' -out: '제품_교육.hwpx'
#----------------------------------------------------------------------
def _without_kind_tail(name:str)->str:
    stem, extension = os.path.splitext(name)
    shorter = re.sub(rf"(?:[\s_.\-]+{re.escape(extension[1:])})+$", "", stem, flags=re.IGNORECASE)
    if shorter == "":
        return name
    return shorter + extension


#----------------------------------------------------------------------
# 모델이 준 파일 이름 검사
# -in : file_name = '안내문', extensions = ['.md', '.txt']
# -out: (name:str = '안내문.md', error:str = '' 또는 거부 이유)
#----------------------------------------------------------------------
def clean_file_name(file_name:str, extensions:list[str])->tuple[str, str]:
    name = nfc(file_name.strip())
    if name == "":
        return "", "파일 이름이 비어 있습니다."

    # 1) 글자 검사
    if "/" in name or "\\" in name:
        return "", "파일 이름에 폴더를 넣을 수 없습니다. 이름만 넣으세요."
    has_bad_character = any(character in FORBIDDEN_CHARACTERS or is_hidden_character(character) or character in "\n\t"
                            for character in name)
    if has_bad_character:
        return "", "파일 이름에 쓸 수 없는 글자가 있습니다."
    if name.startswith(".") or name.endswith("."):
        return "", "파일 이름은 점으로 시작하거나 끝날 수 없습니다."
    if WINDOWS_RESERVED.match(name):
        return "", "윈도우에서 쓸 수 없는 파일 이름입니다."

    # 2) 확장자 => '1.2 안내' 처럼 점이 든 이름도 있어, 확장자로 보이는 것(영문 · 숫자 1~5자)만 확장자로 본다
    extension = os.path.splitext(name)[1].lower()
    looks_like_extension = re.fullmatch(r"\.[a-z0-9]{1,5}", extension) is not None
    if not looks_like_extension:
        name += extensions[0]
    elif extension not in extensions:
        return "", f'{" · ".join(extensions)} 로만 저장할 수 있습니다.'
    name = _without_kind_tail(name)                 # [bong][2026-12-31] '교육_hwpx.hwpx' → '교육.hwpx'

    # 3) 길이
    if len(name.encode("utf-8")) > MAX_NAME_BYTES:
        return "", "파일 이름이 너무 깁니다."
    return name, ""


#----------------------------------------------------------------------
# 설정의 output_dir → 실제 경로
# -in : output_dir = '~/Documents/deepagent' (아직 없어도 됨)
# -out: path:str (잘못된 값이면 ConfigError)
#----------------------------------------------------------------------
def resolve_output_dir(output_dir)->str:
    if not isinstance(output_dir, str) or output_dir.strip() == "":
        raise ConfigError('[tools.create].output_dir 에 저장할 폴더를 적어야 함 (예: "~/Documents/deepagent")')
    expanded = os.path.expanduser(output_dir.strip())
    if not os.path.isabs(expanded):
        raise ConfigError(f'[tools.create].output_dir 는 절대경로나 ~ 로 적어야 함:{output_dir!r}')
    try:
        real_path = os.path.realpath(expanded)
    except OSError as e:                                # [bong][2026-12-23] 끊긴 네트워크 폴더 (윈도우)
        raise ConfigError(f'[tools.create].output_dir 를 열 수 없음:{output_dir!r} ({e.strerror})') from e
    home = canonical_path(os.path.expanduser("~"))
    path = canonical_path(real_path)
    is_top = os.path.dirname(path) == path
    if is_top or is_same_or_under(path=home, parent=path):
        raise ConfigError(f'[tools.create].output_dir 가 너무 넓음:{output_dir!r} (홈 안의 특정 폴더를 적으세요)')
    if os.path.exists(real_path) and not os.path.isdir(real_path):
        raise ConfigError(f'[tools.create].output_dir 가 폴더가 아님:{output_dir!r}')
    return real_path


#----------------------------------------------------------------------
# 새 파일로 저장 => 같은 이름이 있으면 FileExistsError (확인과 저장 사이에 생긴 파일도 지킴)
# [bong][2026-12-19] 워드 파일도 저장하도록 글 대신 파일 내용(bytes)을 받음
# -in : output_dir = resolve_output_dir 결과, name = clean_file_name 결과, data = 저장할 파일 내용
# -out: path:str = 저장한 경로 (실패하면 OSError, 만들다 만 파일은 지움)
#----------------------------------------------------------------------
def save_new_file(output_dir:str, name:str, data:bytes)->str:
    # 1) 폴더 준비 => 그사이 다른 곳을 가리키는 링크로 바뀌었으면 저장하지 않음
    os.makedirs(output_dir, exist_ok=True)
    if os.path.realpath(output_dir) != output_dir:
        raise OSError(0, "저장 폴더가 다른 곳을 가리키는 링크로 바뀜")

    # 2) '없을 때만 만들기' 로 열기
    path = os.path.join(output_dir, name)
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    flags |= getattr(os, "O_BINARY", 0)             # 윈도우에서 줄바꿈이 멋대로 바뀌지 않게 (다른 곳에는 없는 값)
    file_descriptor = os.open(path, flags, 0o644)

    # 3) 쓰기 => 실패하면 만들다 만 파일을 지움
    try:
        with os.fdopen(file_descriptor, "wb") as f:
            f.write(data)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(path)
        raise
    return path
