#----------------------------------------------------------------------
# 새 파일 만들기와 열 경로 검사 (DA-029 FR-008) — 설정에 적은 폴더 안에서만, 덮어쓰지 않고, 글 파일만
#----------------------------------------------------------------------
import os
import re
import unicodedata

from .recipe_file import put_values
from .types import AppRecipe, StepStopped

__all__ = ["check_paths", "full_path", "write_new_file"]

TEXT_ENDINGS = (".txt", ".md", ".csv")  # 열기만 해도 실행되거나 설정이 되는 파일은 만들지 않음
BAD_LETTERS = re.compile(r"[\x00-\x1f\x7f]")
MAX_FILE_NAME_BYTES = 255


# '~/메모/회의.md' → 전체 경로 (링크를 풀고 한글을 모은 모양)
def full_path(path:str)->str:
    return os.path.realpath(os.path.expanduser(unicodedata.normalize("NFC", path)))


def _is_inside(path:str, folders:list[str])->bool:
    return any(path == full_path(folder) or path.startswith(full_path(folder) + os.sep) for folder in folders)


#----------------------------------------------------------------------
# 시작 전에 경로를 모두 봄 => 확인 카드를 보이기 전에 틀린 것을 알림 (틀리면 StepStopped)
# -in : folders = 설정 [app_recipe].folders
#----------------------------------------------------------------------
def check_paths(recipe:AppRecipe, texts:dict[str, str], folders:list[str]):
    made:list = []
    for step in recipe.steps:
        for pattern in step.paths + ([step.path] if step.kind == "new_file" else []):
            shown = put_values(pattern, texts)
            path = full_path(shown)
            if BAD_LETTERS.search(shown) is not None or any(part.startswith(".") and part not in (".", "..") for part in shown.split("/")):
                raise StepStopped(f'쓸 수 없는 경로입니다 (숨김 폴더 · 특수 글자): {shown!r}')
            if not os.path.isabs(os.path.expanduser(shown)) or not _is_inside(path=path, folders=folders):
                raise StepStopped(f'허락한 폴더 밖입니다: {shown} — 설정 [app_recipe].folders 를 확인하세요')
            if step.kind == "new_file":
                _check_new(path=path, shown=shown)
                made.append(path)
            elif path not in made and not os.path.exists(path):
                raise StepStopped(f'없는 폴더나 파일입니다: {shown}')


def _check_new(path:str, shown:str):
    if os.path.splitext(path)[1].lower() not in TEXT_ENDINGS:
        raise StepStopped(f'글 파일({" · ".join(TEXT_ENDINGS)})만 만들 수 있습니다: {shown}')
    if len(os.path.basename(path).encode("utf-8")) > MAX_FILE_NAME_BYTES:
        raise StepStopped("파일 이름이 너무 깁니다")
    if os.path.lexists(path):
        raise StepStopped(f'이미 있는 파일이라 덮어쓰지 않습니다: {shown}')
    if not os.path.isdir(os.path.dirname(path)):
        raise StepStopped(f'폴더가 없습니다: {os.path.dirname(shown)}')


# 새 파일로만 적기 (그사이 같은 이름이 생겼으면 멈춤)
def write_new_file(path:str, text:str):
    try:
        with open(full_path(path), "x", encoding="utf-8") as f:
            f.write(text + "\n")
    except FileExistsError:
        raise StepStopped("그사이 같은 이름의 파일이 생겨 덮어쓰지 않았습니다") from None
    except OSError as e:
        raise StepStopped(f'파일을 만들지 못했습니다 ({e.strerror})') from None
