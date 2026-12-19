#----------------------------------------------------------------------
# 사용자가 글에서 직접 말한 경로 찾기 — 승인 없이 색인해도 되는 범위를 코드로 정한다
# - 모델의 판단을 믿지 않는다 => 문서 안의 글이 엉뚱한 폴더를 색인하게 만들 수 있기 때문
# - '/docs/규정집을 인덱싱해줘' 처럼 조사가 붙거나 경로에 빈칸이 있어도 찾는다
#   => 글자 자리마다 "여기까지가 실제로 있는 경로인가" 를 디스크에서 확인해 가장 긴 것을 고른다
#----------------------------------------------------------------------
import os
import re

from da_core import canonical_path, find_existing_path, is_same_or_under

__all__ = ["find_user_paths", "is_path_from_user"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
QUOTES = "\"'`“”‘’"
OPENING = " \t([{<" + QUOTES                       # 경로가 시작될 수 있는 자리의 바로 앞 글자
CLOSING = " \t)]}>,;:!?" + QUOTES                   # 경로가 끝날 수 있는 자리의 바로 뒤 글자
MAX_PATH_CHARS = 500                                # 이보다 긴 경로는 찾지 않음

# 경로 바로 뒤에 붙는 조사 · 낱말 ('/docs/규정을', '/docs/규정폴더')
PARTICLES = re.compile(r"(을|를|은|는|이|가|에|의|로|으로|와|과|랑|도|만|안|내|속|폴더|디렉|파일|문서|경로)")


#----------------------------------------------------------------------
# text[end:] 바로 앞에서 경로가 끝났다고 볼 수 있는지
# -in : text = '/docs/a 인덱싱', end = 7
#----------------------------------------------------------------------
def _is_path_end(text:str, end:int)->bool:
    if end >= len(text):
        return True
    next_char = text[end]
    if next_char in CLOSING:
        return True
    if next_char == ".":                            # 문장 끝 마침표 (확장자의 점은 아님)
        return end + 1 >= len(text) or text[end + 1] in CLOSING
    if text[end - 1] in ["/", os.sep]:                        # '/docs/없는파일' 에서 '/docs/' 만 고르지 않게
        return False
    return PARTICLES.match(text, end) is not None


# 자동 승인에 쓸 수 없는 너무 넓은 자리 (최상위 · 홈 폴더 · 그 위)
def _is_too_broad(path:str)->bool:
    home = canonical_path(os.path.expanduser("~"))
    is_top = os.path.dirname(path) == path                  # '/' · 'D:\\' 처럼 더 위가 없는 곳
    return is_same_or_under(path=home, parent=path) or is_top


#----------------------------------------------------------------------
# 글에서 실제로 있는 경로 모두 찾기
# -in : text = '~/규정 모음 폴더를 인덱싱해줘'
# -option : base_dir = 상대경로 기준 폴더 (default=None → 지금 폴더)
# -out: paths:list = ['/Users/me/규정 모음'] (canonical_path 모양)
#----------------------------------------------------------------------
def find_user_paths(text:str, base_dir:str | None=None)->list[str]:
    paths:list = []
    for line in text.splitlines():
        start = 0
        while start < len(line):
            is_start = (start == 0 or line[start - 1] in OPENING) and line[start] not in OPENING
            if not is_start:
                start += 1
                continue

            # 이 자리에서 시작하는 경로 중 실제로 있는 가장 긴 것 (긴 쪽부터)
            found_end = -1
            last_end = min(len(line), start + MAX_PATH_CHARS)
            for end in range(last_end, start, -1):
                if not _is_path_end(text=line, end=end):
                    continue
                piece = line[start:end]
                is_dots_only = piece.strip("./") == "" and piece not in [".", "./"]     # '...' · '/' 같은 것
                if is_dots_only or piece != piece.rstrip():
                    continue
                found_path = find_existing_path(piece, base_dir=base_dir)
                if found_path is not None:
                    paths.append(canonical_path(found_path))
                    found_end = end
                    break
            if found_end > start:
                start = found_end                   # 찾은 경로 뒤부터 이어서
            else:
                start += 1
    return paths


#----------------------------------------------------------------------
# 이 경로를 사용자가 직접 말했는지 (말한 폴더의 아래도 포함)
# -in : path = canonical_path 결과, user_texts = 사용자가 쓴 글들
#----------------------------------------------------------------------
def is_path_from_user(path:str, user_texts:list[str], base_dir:str | None=None)->bool:
    for text in user_texts:
        for user_path in find_user_paths(text=text, base_dir=base_dir):
            if _is_too_broad(user_path):
                continue
            if is_same_or_under(path=path, parent=user_path):
                return True
    return False
