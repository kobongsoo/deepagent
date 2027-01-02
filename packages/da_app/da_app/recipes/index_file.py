#----------------------------------------------------------------------
# 레시피 목록 파일 (DA-044 US12) — 맨 뒤 레시피 폴더의 index.md
# - 모든 레시피 폴더의 SKILL.md 를 모아 프로그램이 만듦 => 사람이 한눈에 보는 용도. 찾기는 늘 SKILL.md 를 바로 읽으므로 어긋날 일이 없음
# - 내용이 달라졌을 때만 다시 씀. 사람이 만든 index.md(첫머리 표시가 없는 것)는 건드리지 않음
# - 쓸 수 없는 폴더(관리자가 잠근 것)면 조용히 넘어감 => 목록 파일 때문에 레시피를 못 쓰게 되지 않게
#
# 호출 예시
# update_index(config=config)             # '…/레시피/index.md' (쓰지 않았으면 '')
#----------------------------------------------------------------------
import os
import tempfile

from .store import Recipe, list_recipes, recipe_settings

__all__ = ["INDEX_FILE_NAME", "index_text", "update_index"]

INDEX_FILE_NAME = "index.md"
MARK = "<!-- deepagent 가 만든 목록입니다. 고쳐도 다시 만들어지니, 각 레시피의 SKILL.md 를 고치세요 -->"


# 표 한 칸에 넣을 글 => 줄바꿈 · 세로줄이 표를 깨지 않게
def _cell(text:str)->str:
    return " ".join(text.split()).replace("|", "\\|")


def _kind(recipe:Recipe)->str:
    if recipe.is_app_recipe:
        return "프로그램 다루기"
    if recipe.is_web_form:
        return "웹 화면 채우기"
    if "create_document" in recipe.allowed_tools:
        return "문서 만들기"
    if "create_image" in recipe.allowed_tools:          # [bong][2027-01-01] DA-045
        return "그림 만들기"
    if "create_audio" in recipe.allowed_tools:          # [bong][2027-01-02] DA-049
        return "음성 만들기"
    return "찾아서 답하기"


# -out: index.md 에 쓸 글
def index_text(recipes:list[Recipe])->str:
    lines = [MARK, "# 레시피 목록", "", "부르는 말은 레시피 폴더의 `SKILL.md` 머리말 `examples` 에 적는다. 채팅에서 비슷하게 말하면 그 레시피를 찾아 쓴다.", "",
             "| 레시피 | 하는 일 | 종류 | 부르는 말 |", "|---|---|---|---|"]
    for recipe in recipes:
        description = recipe.description if recipe.error == "" else f"쓸 수 없음: {recipe.error}"
        kind = _kind(recipe) if recipe.error == "" else ""
        lines.append(f"| {_cell(recipe.name)} | {_cell(description)} | {kind} | {_cell(', '.join(recipe.examples))} |")
    return "\n".join(lines) + "\n"


#----------------------------------------------------------------------
# 목록 파일 맞추기
# -option : recipes = 이미 읽은 레시피들 (None 이면 여기서 읽음)
# -out: 새로 쓴 파일의 경로 (그대로거나 쓰지 못했으면 '')
#----------------------------------------------------------------------
def update_index(config:dict, recipes:list[Recipe] | None=None)->str:
    folders = recipe_settings(config)["dirs"]
    if len(folders) == 0 or not os.path.isdir(folders[-1]):
        return ""
    text = index_text(list_recipes(config) if recipes is None else recipes)
    path = os.path.join(folders[-1], INDEX_FILE_NAME)
    temp_path = ""
    try:
        if os.path.lexists(path):
            if os.path.islink(path) or not os.path.isfile(path):
                return ""
            with open(path, encoding="utf-8") as f:
                old_text = f.read()
            if old_text == text or not old_text.startswith("<!-- deepagent 가 만든 목록"):
                return ""
        # 다 쓴 뒤 바꿔 넣음 => 읽는 쪽이 반쯤 쓴 파일을 보지 않게
        handle, temp_path = tempfile.mkstemp(dir=folders[-1], prefix=".index-", suffix=".md")
        with os.fdopen(handle, "w", encoding="utf-8") as f:
            f.write(text)
        os.chmod(temp_path, 0o644)
        os.replace(temp_path, path)
        return path
    except (OSError, UnicodeDecodeError):
        if temp_path != "" and os.path.exists(temp_path):
            os.remove(temp_path)
        return ""
