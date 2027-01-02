#----------------------------------------------------------------------
# 레시피 명령 (DA-013) — deepagent recipe list · show, chat 의 /recipe list · save (서버 · DB 에 붙지 않음)
# - recipe run 은 에이전트가 필요해 cli.py 의 Commands 가 한다
#----------------------------------------------------------------------
import json
import sys

from da_app_recipe import AppRecipeFileError            # [bong][2026-12-25] DA-029
from da_core import remove_hidden_characters
from da_web_form import RecipeFileError

from .app_recipe_cli import app_recipe_lines
from .recipes import RecipeError, find_recipe, list_recipes, make_draft, save_draft
from .recipes.index_file import update_index
from .recipes.store import write_tools
from .web_form_cli import web_recipe_lines

__all__ = ["run_recipe_files", "format_recipes", "recipe_line", "save_last_as_recipe", "EXIT_RECIPE"]

EXIT_RECIPE = 2                         # 레시피나 도구가 잘못돼 시작하지 않음


# 목록 글
def format_recipes(config:dict)->str:
    recipes = list_recipes(config)
    if len(recipes) == 0:
        return "레시피가 없습니다. 폴더: " + " · ".join(config.get("recipes", {}).get("dirs", []))
    lines:list = []
    for recipe in recipes:
        if recipe.error != "":
            lines.append(f'{recipe.name}  읽지 못함: {recipe.error}\n    파일: {recipe.path}')
            continue
        writes = write_tools(config=config, recipe=recipe)
        write_text = f' · 저장함: {", ".join(writes)}' if len(writes) > 0 else " · 읽기만"
        if recipe.is_web_form:                          # [bong][2026-12-25] DA-026
            write_text = " · 웹 화면을 채움 (올리지 않음, 사람이 시작할 때만)"
        if recipe.is_app_recipe:                        # [bong][2026-12-25] DA-029
            write_text = " · 컴퓨터 프로그램을 다룸 (보내지 않음, 사람이 터미널에서 시작할 때만)"
        lines.append(f'{recipe.name}  {recipe.description}\n    도구: {", ".join(recipe.allowed_tools)}{write_text}')
        if len(recipe.examples) > 0:                    # [bong][2026-12-31] DA-044 US12
            lines.append(f'    부르는 말: {", ".join(recipe.examples)}')
        if not recipe.is_web_form and not recipe.is_app_recipe:       # [bong][2026-12-31] 시험 상태 (DA-044 FR-022)
            lines.append(f'    시험: {recipe.test_state}')
        for notice in recipe.notices:
            lines.append(f'    주의: {notice}')
        if recipe.has_login:                            # [bong][2026-12-25] DA-026
            lines.append("    주의: 저장된 계정 있음 — 이 폴더를 나눠 줄 때 로그인.yaml 을 빼세요")
    return "\n".join(lines)


# 실행하기 전에 보일 줄 => 어느 파일의 어느 판인지까지 (남이 둔 파일을 모르고 돌리지 않게)
def recipe_line(recipe)->str:
    extra = f' (있으면: {" · ".join(recipe.optional_tools)})' if len(recipe.optional_tools) > 0 else ""      # [bong][2027-01-01] DA-045 US6
    return f'레시피 {recipe.name} — 쓸 수 있는 도구: {" · ".join(recipe.allowed_tools)}{extra}\n  파일: {recipe.path} (지문 {recipe.sha})'


#----------------------------------------------------------------------
# recipe list · show
# -in : args.recipe_command = 'list' | 'show', args.name = 이름 (show)
# -out: 종료 코드 (0 정상 · 2 레시피가 없거나 깨짐)
#----------------------------------------------------------------------
def run_recipe_files(config:dict, args)->int:
    try:
        if args.recipe_command == "list":
            update_index(config=config)                 # [bong][2026-12-31] 목록 파일도 맞춤 (DA-044 US12)
            if args.json:
                rows = [{"name": recipe.name, "description": recipe.description, "allowed_tools": recipe.allowed_tools, "path": recipe.path,
                         "sha": recipe.sha, "examples": recipe.examples, "error": recipe.error, "test": recipe.test_state} for recipe in list_recipes(config)]
                print(json.dumps(rows, ensure_ascii=False, indent=2))
            else:
                print(format_recipes(config))
            return 0
        recipe = find_recipe(config=config, name=args.name)
        with open(recipe.path, encoding="utf-8-sig") as f:
            print(remove_hidden_characters(f.read()), end="")
        if recipe.is_web_form:                          # [bong][2026-12-25] 단계도 보임. 로그인.yaml 은 읽지 않음 (DA-026)
            print("\n" + "\n".join(web_recipe_lines(recipe)))
        if recipe.is_app_recipe:                        # [bong][2026-12-25] DA-029
            print("\n" + "\n".join(app_recipe_lines(recipe)))
        return 0
    except (RecipeError, RecipeFileError, AppRecipeFileError, OSError) as e:
        print(f'[error]{e}', file=sys.stderr)
        return EXIT_RECIPE


#----------------------------------------------------------------------
# 방금 질문을 레시피로 저장 => 초안을 보이고 허락받은 뒤에만
# -in : last = (질문, 도구 호출들) | None (아직 질문하지 않음), read_yes = y/n 묻는 함수
#----------------------------------------------------------------------
def save_last_as_recipe(config:dict, name:str, last:tuple | None, read_yes):
    if last is None:
        raise RecipeError("먼저 질문을 하나 한 뒤에 저장하세요 (레시피로 실행한 것은 다시 저장하지 않습니다)")
    question, tool_calls = last
    text = make_draft(config=config, name=name, question=question, tool_calls=tool_calls)
    print("── 레시피 초안 ──", file=sys.stderr)
    print(remove_hidden_characters(text), end="", file=sys.stderr)
    print("──────────", file=sys.stderr)
    if not read_yes("  이대로 저장할까요? [y/N] "):
        print("저장하지 않았습니다", file=sys.stderr)
        return
    path = save_draft(config=config, name=name, text=text)
    print(f'저장했습니다: {path}\n단계를 고치려면 이 파일을 편집기로 여세요.', file=sys.stderr)
