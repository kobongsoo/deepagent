#----------------------------------------------------------------------
# 웹 화면에서 레시피 고르기 (DA-013 2단계) — 목록 보이기 · 고른 레시피로 돌릴 에이전트 만들기
# - 레시피는 부를 때마다 파일에서 다시 읽는다 => 화면을 켜 둔 채 고친 레시피도 바로 쓰임
# - 도구 제한 · 승인은 터미널의 recipe run 과 같다 (저장은 [승인] 버튼을 눌러야 함)
#
# 호출 예시
# hub.recipes = WebRecipes(config=config, make_agent=lambda recipe: app.make_agent(recipe=recipe, …))
# recipe, agent = hub.recipes.open('규정근거확인')         # 없거나 못 쓰면 RecipeError
#----------------------------------------------------------------------
from ..care_flags import is_research_ready           # [bong][2027-01-02] DA-051
from ..app_recipe_cli import app_recipe_reason       # [bong][2026-12-27] 프로그램 레시피 (DA-029)
from ..recipes import RecipeError, check_tools, find_recipe, list_recipes
from ..recipes.index_file import update_index
from ..recipes.run_template import can_use_template, with_template          # [bong][2026-12-31] 쓸 때 붙이는 템플릿 (DA-044 US8)
from ..recipes.store import write_tools
from ..web_form_cli import check_web_recipe, is_shop_recipe        # [bong][2026-12-25] 화면 레시피 (DA-026 3단계)

__all__ = ["WebRecipes"]


class WebRecipes:

    # -in : config = 설정, make_agent = Recipe → DocAgent (대화 · 승인은 웹의 에이전트와 함께 씀)
    def __init__(self, config:dict, make_agent):
        self.config = config
        self.make_agent = make_agent

    #------------------------------------------------------------------
    # 화면에 보일 목록 => 못 쓰는 것도 까닭과 함께 (고를 수는 없게)
    # -out: [{'name', 'description', 'tools', 'writes', 'error'}]
    #------------------------------------------------------------------
    def rows(self)->list[dict]:
        rows:list = []
        recipes = list_recipes(self.config)
        update_index(config=self.config, recipes=recipes)       # [bong][2026-12-31] 손으로 더한 레시피도 목록 파일에 (DA-044 US12)
        for recipe in recipes:
            error = recipe.error
            writes:list = []
            if error == "" and recipe.is_web_form:      # [bong][2026-12-25] 에이전트가 아니라 따로 돎
                error = check_web_recipe(config=self.config, recipe=recipe)
            elif error == "" and recipe.is_research:    # [bong][2027-01-02] 화면의 [예약] 에서 돎 (DA-051)
                error = "" if is_research_ready(self.config) else "조사 보고가 꺼져 있습니다 ([research].enabled)"
            elif error == "" and recipe.is_app_recipe:  # [bong][2026-12-27] DA-029
                error = app_recipe_reason(config=self.config, recipe=recipe)
            elif error == "":
                try:
                    check_tools(config=self.config, recipe=recipe)
                    writes = write_tools(config=self.config, recipe=recipe)
                except RecipeError as e:
                    error = str(e)
            rows.append({"name": recipe.name, "description": recipe.description, "tools": recipe.allowed_tools, "writes": writes, "error": error,
                         "is_web_form": recipe.is_web_form, "is_shop": recipe.is_web_form and is_shop_recipe(recipe), "has_login": recipe.has_login,
                         "is_app_recipe": recipe.is_app_recipe, "is_research": recipe.is_research,
                         "can_template": error == "" and can_use_template(recipe), "has_form": recipe.form_path != ""})      # [bong][2026-12-31] DA-044 US8
        return rows

    # 이름으로 열기 -out: (recipe, agent) (화면 · 프로그램 레시피는 agent 가 None => 부르는 쪽이 따로 돌림)
    # [bong][2026-12-31] -option : outline = 이번에만 붙일 템플릿의 구성 (DA-044 US8)
    def open(self, name:str, outline=None)->tuple:
        recipe = find_recipe(config=self.config, name=name)
        if recipe.is_web_form:                          # [bong][2026-12-25] DA-026 3단계
            error = check_web_recipe(config=self.config, recipe=recipe)
            if error != "":
                raise RecipeError(error)
            return recipe, None
        if recipe.is_app_recipe:                        # [bong][2026-12-27] DA-029
            error = app_recipe_reason(config=self.config, recipe=recipe)
            if error != "":
                raise RecipeError(error)
            return recipe, None
        check_tools(config=self.config, recipe=recipe)
        if outline is not None:
            recipe = with_template(recipe=recipe, outline=outline)
        return recipe, self.make_agent(recipe)
