#----------------------------------------------------------------------
# 채팅에서 레시피를 쓸 때 템플릿 붙이기 (DA-044 US8) — /api/recipe-template
# - 올리기 · 등록 템플릿 · 색인된 문서에서 고름. 읽고 양식으로 바꾸는 일은 [레시피] 탭의 RecipeDesk 를 그대로 씀
# - 고른 템플릿에는 번호표(key)를 붙임 => 다른 창에서 바꾼 템플릿이 모르게 쓰이지 않게
#
# 호출 예시
# desk = RunTemplates(config=config, parser=parser, store=store, groups=['all'], model_slots=slots)
# outline, folder = desk.take(key)                       # 실행이 끝나면 folder 를 지움
#----------------------------------------------------------------------
import asyncio
import os
import secrets
import shutil
import tempfile
from dataclasses import replace
from urllib.parse import unquote

from starlette.requests import ClientDisconnect, Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

from da_core import PortError
from da_tool_document.form_look import LOOK_EXTENSIONS, draw_form          # [bong][2027-01-01] 양식 미리보기 (DA-044 US13)
from da_tool_document.office_parts import ContentError

from ..recipes import RecipeError, find_recipe
from ..recipes.maker.template import list_templates, named_form_path, outline_from_design
from ..recipes.maker.blank_form import read_blank_form
from ..recipes.maker.form_maker import FORM_SOURCES
from ..recipes.run_template import can_use_template, check_template_file, find_form, find_templates
from ..recipes.match import QuickEmbedder, RecipeMatcher
from ..recipes.named_template import NamedTemplate, TemplateFinder, is_asking_template          # [bong][2027-01-01] 말로 부른 템플릿 (DA-044 US14)
from .recipe_desk import FILE_NAME_HEADER, RecipeDesk, guarded, read_fields

__all__ = ["RunTemplates", "run_template_routes"]

PREVIEW_CHARS = 1500                          # 물을 때 보여 줄 구성의 글자 수
PREVIEW_TIMEOUT_SEC = 20
# [bong][2027-01-01] 템플릿으로 쓸 수 없는 까닭을 쉬운 말로 (DA-010 FR-037) => 레시피를 만드는 화면의 말('항목' · '[직접 적기]')은 채팅에 맞지 않음
# (원래 글의 일부, 화면에 보일 글)
PLAIN_REASONS = [
    ("항목을 찾지 못했습니다", "이 파일에서 제목이나 빈칸을 찾지 못해 어디에 내용을 넣을지 알 수 없습니다"),
    ("같은 이름이 두 번", "이 파일의 제목이나 빈칸 이름이 비었거나 겹쳐서 어디에 내용을 넣을지 알 수 없습니다"),
    ("이름 · 금액 · 날짜가 들어", "이 파일의 제목에 이름 · 금액 · 날짜가 들어 있거나 제목이 너무 길어 양식으로 쓸 수 없습니다"),
]


# 템플릿을 읽다 실패하면 까닭을 쉬운 말로 바꿔 냄 -in : work = 읽는 코루틴 (표에 없는 까닭은 원래 오류 그대로)
async def _in_plain_words(work):
    try:
        await work
    except RecipeError as e:
        for part, plain in PLAIN_REASONS:
            if part in str(e):
                raise RecipeError(plain) from None
        # '파워포인트 양식으로 쓸 수 없습니다: 암호가 …' => 팝업 제목에 같은 말이 있어 까닭만 남김
        _, mark, detail = str(e).partition("양식으로 쓸 수 없습니다: ")
        if mark != "":
            raise RecipeError(detail) from None
        raise


class RunTemplates:

    # -in : store = 색인 저장소 (list_documents), groups = 보기 범위 ['all']
    def __init__(self, config:dict, parser, store, groups:list, model_slots=None, embedder=None):
        self.config = config
        quick = None if embedder is None else QuickEmbedder(embedder)           # [bong][2027-01-01] 서버가 끊겨도 오래 멈추지 않게 (US14)
        self.matcher = RecipeMatcher(config=config, embedder=quick)          # [bong][2026-12-31] 질문과 비슷한 레시피 (US11)
        self.finder = TemplateFinder(config=config, embedder=quick)          # [bong][2027-01-01] 말로 부른 템플릿 · 추천 (US14 · US16)
        self.store = store
        self.groups = groups
        # 템플릿을 고르는 일은 레시피 만들기를 켜지 않아도 됨 => 고르는 부분에만 켠 설정 사본을 줌 (만들기 탭은 그대로 숨음)
        recipes = config.get("recipes", {})
        own_config = {**config, "recipes": {**recipes, "make": {**recipes.get("make", {}), "enabled": True}}}
        self.picker = RecipeDesk(config=own_config, recorder=None, parser=parser, model_slots=model_slots)       # 템플릿 고르는 부분만 씀
        self.picker.reads_blank_forms = True            # 표로 된 빈 양식도 칸을 찾아 채움 (US9)
        self.key = ""

    def snapshot(self)->dict:
        self.picker.drop_old()
        outline = self.picker.outline
        settings = self.picker.settings
        if not settings["enabled"]:
            return {"enabled": False}
        shown = None
        if outline is not None and self.key != "":
            shown = {"key": self.key, "name": outline.name, "keeps_form": outline.kind == "form", "items": outline.names(), "kept_lines": self.picker.kept_lines,
                     "design": {name: outline.layout[name] for name in ["body", "bodies", "text"]} if outline.kind == "design" else None}      # [bong][2026-12-31] DA-009 US9
        return {"enabled": True, "template": shown, "extensions": self.picker.template_extensions(), "max_mb": settings["template_max_mb"]}

    async def _documents(self)->dict:
        try:
            return await self.store.list_documents()
        except PortError:                               # 색인에 붙지 못하면 후보가 없는 것으로 (레시피는 그대로 쓸 수 있음)
            return {}

    # 레시피와 맞는 후보 (자기 양식이 있는 레시피에는 묻지 않음)
    async def suggest(self, recipe_name:str, text:str="")->list[dict]:
        self.picker.check_on()
        recipe = find_recipe(config=self.config, name=recipe_name)
        if not can_use_template(recipe) or recipe.form_path != "":
            return []
        documents = await self._documents()
        return await asyncio.to_thread(find_templates, config=self.config, recipe=recipe, documents=documents, groups=self.groups, text=text)

    # [bong][2027-01-01] '노보엠시스 템플릿으로' 처럼 말로 부른 템플릿 (US14) => 하나로 정해지면 화면이 묻지 않고 씀
    async def named(self, recipe_name:str, text:str)->NamedTemplate:
        recipe = find_recipe(config=self.config, name=recipe_name)
        if not can_use_template(recipe) or recipe.form_path != "":
            return NamedTemplate()
        return await self.finder.find(text)

    # [bong][2027-01-01] 부르지 않았을 때 물을 후보 (US16) => 목록(index.md)을 보고 어울리는 차례로
    async def offered(self, recipe_name:str, text:str)->list[dict]:
        rows = await self.suggest(recipe_name, text=text)
        recipe = find_recipe(config=self.config, name=recipe_name)
        if not can_use_template(recipe) or recipe.form_path != "":
            return []
        if len(rows) > 0 and not rows[0].get("is_design", False):
            return rows                                 # 문서 이름이 맞는 양식
        fitting = await self.finder.recommend(text)
        if len(rows) > 0:                               # 파워포인트 디자인은 주제가 달라도 됨
            return [row for row in fitting if row.get("is_design", False)] or rows
        return [row for row in fitting if row["is_fit"] and not row.get("is_design", False)]

    # [bong][2026-12-31] 색인된 문서 · 양식 폴더의 id → 경로 (볼 수 없거나 없어졌으면 RecipeError, US10)
    async def _path_of(self, template_id:str)->str:
        path = ""
        if template_id.startswith("file:"):
            path = await asyncio.to_thread(find_form, config=self.config, template_id=template_id)
        else:
            document = (await self._documents()).get(template_id[4:])
            if document is not None and any(group in self.groups for group in document.get("acl_groups") or []):
                path = str(document.get("path") or "")
        if path == "" or not os.path.isfile(path):
            raise RecipeError("그 문서를 찾을 수 없습니다. 다른 템플릿을 골라 주세요")
        check_template_file(path)                       # [bong][2027-01-01] 색인된 PDF 의 번호를 직접 보내도 막음 (DA-010 FR-036)
        return path

    #------------------------------------------------------------------
    # [bong][2026-12-31] 쓸지 물을 때 보여 줄 구성 (US10) => 고른 것으로 바꾸지 않고 읽기만 함
    # -out: {'text': 양식의 앞부분(Markdown 표), 'items': 채울 칸 이름들} (읽지 못하면 비어 있음)
    #------------------------------------------------------------------
    async def preview(self, template_id:str)->dict:
        self.picker.check_on()
        if not template_id.startswith(("doc:", "file:")):
            return {"text": "", "items": []}
        path = await self._path_of(template_id)
        if os.path.splitext(path)[1].lower() == ".pptx":        # [bong][2026-12-31] 어느 장을 쓸지 (DA-009 US9)
            design = await asyncio.to_thread(outline_from_design, path=path, source="path", name=os.path.basename(path))
            kept = design.layout["kept_lines"]
            return {"text": design.layout["text"] + (f'\n\n그대로 남는 글: {" / ".join(kept)}' if len(kept) > 0 else ""), "items": []}

        def read_items()->list:
            if os.path.splitext(path)[1].lower() not in FORM_SOURCES:
                return []
            with open(path, "rb") as f:
                form = read_blank_form(data=f.read(), extension=os.path.splitext(path)[1].lower())
            return [] if form is None else form.fields
        try:
            items = await asyncio.to_thread(read_items)
            text = (await self.picker.parser.read_text(path, timeout_sec=PREVIEW_TIMEOUT_SEC, max_ocr_pages=1)).text.strip()
        except (PortError, OSError) as e:
            raise RecipeError(f'미리보기를 읽지 못했습니다 ({getattr(e, "message", "") or e})') from None
        if len(text) > PREVIEW_CHARS:                   # 표 줄 가운데서 끊기지 않게 줄 끝까지만
            text = text[:PREVIEW_CHARS].rpartition("\n")[0] + "\n…"
        return {"text": text, "items": items}

    #------------------------------------------------------------------
    # [bong][2027-01-01] 양식의 생김새 (US13) => 오른쪽 칸에 그릴 거리. 읽기만 하고 고른 것은 바꾸지 않음
    # -in : template_id = 'file:…' · 'doc:…' · 'registered:공문' · 'mine:주간보고', key = 올려서 쓰기로 한 템플릿의 번호표 (둘 가운데 하나)
    # -out: {'name', 'pages': […], 'is_cut', 'text': 그릴 수 없을 때 보일 글, 'note'}
    #------------------------------------------------------------------
    async def look(self, template_id:str="", key:str="")->dict:
        self.picker.check_on()
        path, body, name, items, is_made = "", 0, "", [], False
        if key != "":
            outline = self.picker.outline
            if key != self.key or outline is None:
                raise RecipeError("붙인 템플릿이 바뀌었거나 지워졌습니다. 다시 골라 주세요")
            name, items = outline.name, outline.names()
            if outline.kind in ["form", "design"]:
                path = outline.form_path
                body = outline.layout["body"] if outline.kind == "design" else 0
                is_made = path == self.picker.made_path          # 올린 문서를 칸 표시가 든 사본으로 바꾼 것
        elif template_id.startswith(("doc:", "file:")):
            path = await self._path_of(template_id)
            name = os.path.basename(path)
        else:
            rows = await asyncio.to_thread(list_templates, self.config)
            if template_id not in [row["id"] for row in rows]:
                raise RecipeError("템플릿이 없습니다. 다시 골라 주세요")
            name = template_id.partition(":")[2]
            path = await asyncio.to_thread(named_form_path, config=self.config, template_id=template_id)
        answer = {"name": name, "pages": [], "is_cut": False, "text": "", "note": ""}

        # 1) 그릴 수 있는 형식
        if os.path.splitext(path)[1].lower() in LOOK_EXTENSIONS:
            try:
                answer.update(await asyncio.to_thread(draw_form, path=path, body=body, is_made=is_made))
                if is_made:
                    answer["note"] = "내용을 새로 쓸 칸은 비워서 보입니다"
            except ContentError as e:
                answer["note"] = str(e)
            return answer

        # 2) 그 밖 => 글만
        if path == "":
            answer["note"] = "서식 없이 항목 구성만 쓰는 템플릿입니다"
            answer["text"] = "\n".join(f"- {item}" for item in items)
            return answer
        answer["note"] = f"{os.path.splitext(path)[1]} 형식은 모양을 그릴 수 없어 글만 보입니다"
        if template_id.startswith(("doc:", "file:")):
            answer["text"] = (await self.preview(template_id))["text"]
        return answer

    # 고르기 -in : template_id = 'mine:출장보고' | 'registered:공문' | 'doc:d_…' | 'file:…' (경로는 받지 않음)
    async def choose(self, template_id:str):
        self.key = ""
        if template_id.startswith(("doc:", "file:")):
            path = await self._path_of(template_id)
            await _in_plain_words(self.picker.choose_file(path=path))
        else:
            await self.picker.choose_named(template_id)
        await self._confirm()

    async def upload(self, chunks, name:str, size_hint:int):
        check_template_file(name)                       # [bong][2027-01-01] 먼저 정한 템플릿을 지우기 전에 봄 (DA-010 FR-036)
        self.key = ""
        await _in_plain_words(self.picker.upload(chunks=chunks, name=name, size_hint=size_hint))          # [bong][2027-01-01] 팝업에 보일 말로 (DA-010 FR-037)
        await self._confirm()

    # [bong][2026-12-31] 파워포인트 양식의 본문 장 바꾸기 (DA-009 US9) => 번호표도 새로
    async def choose_body(self, body:int):
        self.key = ""
        await self.picker.choose_body(body)
        self.key = "t_" + secrets.token_hex(6)

    async def _confirm(self):
        await _in_plain_words(self.picker.confirm_template())
        self.key = "t_" + secrets.token_hex(6)

    def drop(self):
        self.key = ""
        self.picker.drop_template()

    #------------------------------------------------------------------
    # 이번 실행에 쓰려고 꺼내기 => 양식 파일은 따로 복사해 줌 (도는 동안 다른 템플릿을 골라도 바뀌지 않게)
    # -out: (outline, folder) — folder 는 실행이 끝난 뒤 지울 임시 폴더
    #------------------------------------------------------------------
    def take(self, key:str)->tuple:
        self.picker.check_on()
        outline = self.picker.outline
        if key == "" or key != self.key or outline is None:
            raise RecipeError("붙인 템플릿이 바뀌었거나 지워졌습니다. 다시 골라 주세요")
        folder = tempfile.mkdtemp(prefix="deepagent-run-template-")
        if outline.kind in ["form", "design"]:
            path = os.path.join(folder, "양식" + outline.extension())
            try:
                shutil.copyfile(outline.form_path, path)
            except OSError as e:
                shutil.rmtree(folder, ignore_errors=True)
                raise RecipeError(f'양식 파일을 열 수 없습니다 ({e.strerror})') from None
            outline = replace(outline, form_path=path)
        return outline, folder

    async def aclose(self):
        await self.picker.aclose()


#----------------------------------------------------------------------
# 길 목록 -in : desk = RunTemplates, read_json = 요청 본문을 읽는 함수
#----------------------------------------------------------------------
def run_template_routes(desk:RunTemplates, read_json)->list[Route]:

    def shown()->JSONResponse:
        return JSONResponse(desk.snapshot())

    async def status(request:Request):
        return shown()

    async def templates(request:Request):
        desk.picker.check_on()
        return JSONResponse({"templates": list_templates(desk.config)})

    async def suggest(request:Request):
        values = await read_fields(request, read_json, {"recipe": str, "text": str}, needed=("recipe",))
        text = values.get("text", "")
        # [bong][2027-01-01] 말로 부른 것이 있으면 그것만 (US14) -out: said = 부른 이름, is_sure = 첫 번째를 묻지 않고 써도 되는지
        desk.picker.check_on()
        named = await desk.named(values["recipe"], text=text)
        if named.said != "":
            return JSONResponse({"templates": named.rows, "said": named.said, "is_sure": named.is_sure, "is_missing": named.is_missing})
        return JSONResponse({"templates": await desk.offered(values["recipe"], text=text), "said": "", "is_sure": False, "is_missing": False})

    # [bong][2026-12-31] 레시피를 고르지 않은 질문과 비슷한 레시피 (US11) -out: {'recipes': ['문서초안작성', …]}
    async def route(request:Request):
        values = await read_fields(request, read_json, {"text": str}, needed=("text",))
        if is_asking_template(values["text"]):          # [bong][2027-01-01] '발표자료 템플릿 추천해줘' (US16)
            rows = await desk.finder.recommend(values["text"])
            if len(rows) > 0:
                return JSONResponse({"recipes": [], "templates": rows})
        return JSONResponse({"recipes": [recipe.name for recipe in await desk.matcher.find(values["text"])], "templates": []})

    async def choose(request:Request):
        values = await read_fields(request, read_json, {"id": str}, needed=("id",))
        await desk.choose(values["id"])
        return shown()

    async def choose_body(request:Request):
        values = await read_fields(request, read_json, {"body": int}, needed=("body",))
        await desk.choose_body(values["body"])
        return shown()

    async def preview(request:Request):
        values = await read_fields(request, read_json, {"id": str}, needed=("id",))
        return JSONResponse(await desk.preview(values["id"]))

    # [bong][2027-01-01] 양식의 생김새 (US13) -in : {'id': 'file:…'} 또는 {'key': 't_…'}
    async def look(request:Request):
        values = await read_fields(request, read_json, {"id": str, "key": str}, needed=())
        return JSONResponse(await desk.look(template_id=values.get("id", ""), key=values.get("key", "")))

    async def upload(request:Request):
        desk.picker.check_on()
        length = request.headers.get("content-length", "")
        try:
            await desk.upload(chunks=request.stream(), name=unquote(request.headers.get(FILE_NAME_HEADER, "")), size_hint=int(length) if length.isdecimal() else 0)
        except ClientDisconnect:                        # 올리다가 끊음
            return Response(status_code=499)
        return shown()

    async def drop(request:Request):
        desk.drop()
        return shown()

    base = "/api/recipe-template"
    return [
        Route(base, guarded(status), methods=["GET"]),
        Route(base + "/templates", guarded(templates), methods=["GET"]),
        Route(base + "/suggest", guarded(suggest), methods=["POST"]),
        Route(base + "/route", guarded(route), methods=["POST"]),
        Route(base + "/preview", guarded(preview), methods=["POST"]),
        Route(base + "/look", guarded(look), methods=["POST"]),
        Route(base + "/choose", guarded(choose), methods=["POST"]),
        Route(base + "/body", guarded(choose_body), methods=["POST"]),
        Route(base + "/upload", guarded(upload), methods=["POST"]),
        Route(base + "/drop", guarded(drop), methods=["POST"]),
    ]
