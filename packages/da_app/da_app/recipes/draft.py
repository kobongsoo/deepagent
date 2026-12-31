#----------------------------------------------------------------------
# 방금 한 일을 레시피로 저장 (DA-013 US3) — chat 의 /recipe save 이름
# - 실제로 부른 도구와 질문으로 초안을 만든다. 답 · 문서 글은 넣지 않는다
#----------------------------------------------------------------------
import os

import yaml                                             # pip install pyyaml

from ..memory_file import find_secret_lines
from .index_file import update_index
from .store import MAX_EXAMPLE_CHARS, RECIPE_FILE_NAME, RecipeError, check_recipe_name, list_recipes, parse_recipe, recipe_settings

__all__ = ["make_draft", "save_draft"]

DESCRIPTION_CHARS = 80


#----------------------------------------------------------------------
# 초안 만들기
# -in : name = '숙박비확인', question = 방금 질문, tool_calls = 방금 실행의 ToolCallRecord 들
# -out: text:str = SKILL.md 글 (만들 수 없으면 RecipeError)
#----------------------------------------------------------------------
def make_draft(config:dict, name:str, question:str, tool_calls:list)->str:
    # 1) 이름 · 도구
    clean_name = check_recipe_name(name)
    if any(recipe.name.lower() == clean_name.lower() for recipe in list_recipes(config)):       # 맥 · 윈도우는 대소문자를 가리지 않음
        raise RecipeError(f'같은 이름의 레시피가 있습니다: {clean_name} — 다른 이름으로 저장하세요')
    tool_names = list(dict.fromkeys(call.name for call in tool_calls if call.ok))               # 실패 · 거절한 것은 뺌
    if len(tool_names) == 0:
        raise RecipeError("방금 질문에서 쓴 도구가 없어 레시피로 만들 것이 없습니다")
    if len(find_secret_lines(question.split("\n"))) > 0:
        raise RecipeError("질문에 비밀값처럼 보이는 글이 있어 저장하지 않습니다")

    # 2) 글 만들기 => 다시 읽어 보아 레시피로 읽히는 것만 돌려줌
    one_line = " ".join(question.split())
    description = one_line if len(one_line) <= DESCRIPTION_CHARS else one_line[:DESCRIPTION_CHARS] + "…"
    values = {"name": clean_name, "description": description}
    if len(one_line) <= MAX_EXAMPLE_CHARS:              # [bong][2026-12-31] 방금 한 질문이 곧 부르는 말 (DA-044 US12)
        values["examples"] = one_line.replace(",", " ")
    head = yaml.safe_dump({**values, "allowed-tools": ", ".join(tool_names)},
                          allow_unicode=True, sort_keys=False, width=1000)
    text = f'---\n{head}---\n1. {question.strip()}\n'
    parse_recipe(name=clean_name, data=text.encode("utf-8"), path="")
    return text


#----------------------------------------------------------------------
# 사용자 레시피 폴더(dirs 의 마지막)에 새 파일로 저장 (있으면 RecipeError) -out: path
#----------------------------------------------------------------------
def save_draft(config:dict, name:str, text:str)->str:
    folders = recipe_settings(config)["dirs"]
    if len(folders) == 0:
        raise RecipeError("[recipes].dirs 가 비어 있어 저장할 곳이 없습니다")
    folder = os.path.join(folders[-1], check_recipe_name(name))
    path = os.path.join(folder, RECIPE_FILE_NAME)
    try:
        os.makedirs(folder, mode=0o700, exist_ok=True)
        descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)         # 덮어쓰지 않음
        with os.fdopen(descriptor, "w", encoding="utf-8") as f:
            f.write(text)
    except FileExistsError:
        raise RecipeError(f'같은 이름의 파일이 있어 저장하지 않았습니다: {path}') from None
    except OSError as e:
        raise RecipeError(f'저장하지 못했습니다: {path} ({e.strerror})') from None
    update_index(config=config)                         # [bong][2026-12-31] 목록 파일도 맞춤 (DA-044 US12)
    return path
