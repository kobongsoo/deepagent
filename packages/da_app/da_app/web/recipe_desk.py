#----------------------------------------------------------------------
# 웹 화면 [레시피] 탭 (DA-044) — 말하기 · 템플릿 · 초안 고치기 · 시험 · 저장
# - 흐름과 판정은 recipes/maker/flow.py (터미널과 같은 코드). 여기는 요청을 받아 넘기고 상태를 보이는 일만
# - 상태는 서버가 하나만 든다 => 화면을 새로 고쳐도 이어지고, 한 번에 하나만 돈다
# - 올린 문서는 임시 폴더에만 둔다. 서식까지 쓸 수 있는 한글 · 워드 문서가 아니면 항목을 뽑자마자,
#   그런 문서면 [이 구성으로] 나 [서식까지 그대로 쓰기] 를 고를 때 지운다 (FR-043)
# - 결과물은 번호로만 연다. 경로를 받지 않는다 (FR-029)
# - 토큰 · Host 검사는 server.py 의 GuardMiddleware 가 먼저 한다
#----------------------------------------------------------------------

#--------------------------------------------------------------------------------
# 호출 예시
# desk = RecipeDesk(config=config, recorder=recorder, parser=app.parser, model_slots=agent.model_slots)
# routes += recipe_routes(desk=desk, read_json=_read_json)
# desk.snapshot()['stage']                       # 'idle' · 'asking' · 'review' · 'testing' · 'passed' …
#--------------------------------------------------------------------------------
import asyncio
import functools
import os
import shutil
import subprocess
import sys
import tempfile
import time
from urllib.parse import unquote

from starlette.requests import ClientDisconnect, Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

from da_core import nfc

from ..recipe_make_cli import looks_like_make_request, write_history
from ..recipes import RecipeError, list_recipes
from ..recipes.maker.blank_form import read_blank_form              # [bong][2026-12-31] DA-044 US9
from ..recipes.maker.criteria import MAKER_TOOLS
from ..recipes.maker.flow import BUSY_STAGES, RecipeMaker, WrongStage, check_maker_enabled
from ..recipes.maker.form_maker import FORM_SOURCES, make_form, plan_form
from ..recipes.maker.template import (TEMPLATE_EXTENSIONS, Outline, OutlineItem, list_folder, list_templates, locate_template, open_named_template, outline_from_design, outline_from_file,
                                      outline_from_text, save_my_template)
from ..recipes.maker.write import TOOL_LABELS, ask_items, change_items, plain_steps
from ..recipes.run_template import TEMPLATE_FILE_EXTENSIONS          # [bong][2027-01-01] DA-010 FR-036
from ..recipes.store import maker_settings
from .uploads import UploadError, Uploads

__all__ = ["RecipeDesk", "recipe_routes"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
KEEP_SEC = 30 * 60                      # 이만큼 쓰지 않으면 저장하지 않은 초안과 올린 문서를 지움
EXPIRE_CHECK_SEC = 20
MAX_ITEMS = 40                          # 화면에서 보내는 항목 수의 상한 (넘으면 거절)
MAX_SHOWN_CHARS = 20_000                # 결과물 글은 여기까지만 보임
FILE_NAME_HEADER = "x-file-name"        # 올리는 파일 이름 (URL 인코딩)
DESIGN_EXTENSION = ".pptx"                    # [bong][2026-12-31] 디자인으로 쓰는 양식 (DA-009 US9)
OPEN_EXTENSIONS = [".docx", ".hwpx", ".pptx", ".md", ".txt"]       # [bong][2026-12-31] 눌러서 열 수 있는 결과물 (DA-044 FR-056)
OPEN_TIMEOUT_SEC = 15


#----------------------------------------------------------------------
# [bong][2026-12-31] 이 컴퓨터의 기본 프로그램(워드 · 한글)으로 열기 => 셸을 거치지 않음
#----------------------------------------------------------------------
def open_with_app(path:str):
    if sys.platform == "win32":
        os.startfile(path)
        return
    program = "open" if sys.platform == "darwin" else "xdg-open"
    subprocess.run([program, path], check=True, timeout=OPEN_TIMEOUT_SEC, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


class RecipeDesk:

    #------------------------------------------------------------------
    # -in : config = 전체 설정, recorder = 실행 이력, parser = 문서 파서
    # -option : model_slots = 채팅과 함께 쓰는 모델 자리, maker = 시험에서 바꿔 넣는 RecipeMaker, clock = 시계(초), opener = 파일을 여는 함수
    #------------------------------------------------------------------
    def __init__(self, config:dict, recorder, parser, model_slots=None, maker=None, clock=time.monotonic, opener=open_with_app):
        self.config = config
        self.settings = maker_settings(config)
        self.recorder = recorder
        self.parser = parser
        self.clock = clock
        self.maker = maker if maker is not None else RecipeMaker(config=config, model_slots=model_slots)
        self.outline:Outline | None = None              # 고른 템플릿의 구성
        self.is_confirmed = False                       # 사용자가 [이 구성으로] 를 눌렀는지 (FR-038)
        self.upload_id = ""                             # 양식으로 쓰느라 두고 있는 올린 파일
        self.source_path = ""                           # 양식으로 바꿀 수 있는 문서 (US4, '' 이면 없음)
        self.form_plan = None                           # 칸이 될 글 · 남을 글을 확인하는 중
        self.made_path = ""                             # 바꿔 만든 양식 파일
        self.kept_lines:list = []                       # [bong][2026-12-31] 알아서 바꾼 양식에 그대로 남은 글 (FR-054)
        self.reads_blank_forms = False                  # [bong][2026-12-31] 빈 양식의 표 칸까지 찾을지 (채팅에서 붙일 때만, US9)
        self.opener = opener
        self.uploads:Uploads | None = None
        self.is_reading = False                         # 템플릿을 읽는 중
        self.task = None
        self.expire_task = None
        self.used_at = clock()
        self.note = ""

    #######################################################################################################
    # 상태
    #######################################################################################################
    def check_on(self):
        check_maker_enabled(self.config)

    def is_busy(self)->bool:
        is_running = self.task is not None and not self.task.done()
        return is_running or self.is_reading or self.maker.stage in BUSY_STAGES or self.maker.is_trying

    def _check_free(self):
        if self.is_busy():
            raise WrongStage("지금 하는 일이 끝나거나 멈춘 뒤에 다시 해 주세요")

    def _touch(self):
        self.used_at = self.clock()
        self.note = ""
        if self.expire_task is None or self.expire_task.done():
            self.expire_task = asyncio.get_running_loop().create_task(self._expire())

    # 오래 쓰지 않으면 지움 => 지울 것이 없으면 끝나고, 다시 쓰면 다시 시작
    async def _expire(self):
        while self.maker.stage != "idle" or self.outline is not None:
            await asyncio.sleep(EXPIRE_CHECK_SEC)
            self.drop_old()

    def drop_old(self):
        is_old = self.clock() - self.used_at >= KEEP_SEC
        has_something = self.maker.stage != "idle" or self.outline is not None
        if is_old and has_something and not self.is_busy():
            self.maker.clear()
            self._drop_template()
            self.note = "오래 쓰지 않아 저장하지 않은 초안을 지웠습니다"

    #------------------------------------------------------------------
    # 화면에 보일 모든 것 (꺼져 있으면 {'enabled': False} => 탭을 숨김)
    #------------------------------------------------------------------
    def snapshot(self)->dict:
        if not self.settings["enabled"]:
            return {"enabled": False}
        self.drop_old()
        maker = self.maker
        draft = None
        if maker.draft is not None:
            tools = [{"name": name, "label": TOOL_LABELS.get(name, name)} for name in maker.draft.tools]
            draft = {"name": maker.draft.name, "description": maker.draft.description, "examples": list(maker.draft.examples), "tools": tools, "steps": maker.draft.steps, "plain_steps": plain_steps(maker.draft.steps),
                     "sha": maker.draft.sha()}
        numbers = {id(file): number for number, file in enumerate(maker.output_files(), start=1)}
        topics = [sample.text for sample in maker.samples if sample.role == "normal"] + [sample.text for sample in maker.samples if sample.role == "final"]
        absent = [sample.text for sample in maker.samples if sample.role == "absent"]
        return {"enabled": True, "stage": maker.stage, "doing": maker.doing, "is_busy": self.is_busy(), "is_trying": maker.is_trying, "error": maker.error,
                "note": self.note, "elapsed_sec": maker.elapsed_sec(), "time_limit_sec": self.settings["time_limit_sec"], "request": maker.request,
                "questions": maker.questions, "draft": draft,
                "template": None if self.outline is None else {**self.outline.row(), "is_confirmed": self.is_confirmed, "can_be_form": self.source_path != ""},
                "form_plan": None if self.form_plan is None else {"rows": self.form_plan.rows(), "notes": self.form_plan.notes},
                "outline": None if maker.outline is None else {**maker.outline.row(), "is_ai": maker.is_ai_outline},
                "criteria": maker.criteria_rows(), "topics": topics, "absent": absent[0] if len(absent) > 0 else "",
                "samples": [self._sample_row(state=state, numbers=numbers) for state in maker.states],
                "tries": [self._sample_row(state=state, numbers=numbers) for state in maker.tries],
                "round": maker.round, "max_trials": self.settings["max_trials"], "changes": maker.changes, "opinion": maker.opinion,
                "folder": maker.folder, "can_save": maker.can_save(), "is_retest": maker.retest_folder != "",
                "is_quick": maker.is_quick, "is_tested": maker.draft is not None and maker.is_tested(), "kept_lines": self.kept_lines,
                "template_extensions": TEMPLATE_EXTENSIONS, "template_max_mb": self.settings["template_max_mb"]}

    def _sample_row(self, state, numbers:dict)->dict:
        files = [{"number": numbers[id(file)], "name": file.name} for file in state.files]
        return {"text": state.text, "role": state.role, "state": state.state, "reasons": state.reasons, "files": files, "answer": state.answer[:MAX_SHOWN_CHARS],
                "elapsed_sec": state.elapsed_sec}

    # 내 레시피 목록과 시험 상태 (US5) => 시험할 수 없는 것은 까닭과 함께
    def recipe_rows(self)->list[dict]:
        self.check_on()
        rows:list = []
        for recipe in list_recipes(self.config):
            reason = recipe.error
            if reason == "" and (recipe.is_web_form or recipe.is_app_recipe):
                reason = "화면이나 프로그램을 다루는 레시피는 아직 시험할 수 없습니다"
            elif reason == "" and any(tool not in MAKER_TOOLS for tool in recipe.allowed_tools):
                reason = "아직 시험할 수 없는 도구를 씁니다"
            rows.append({"name": recipe.name, "description": recipe.description, "test_state": recipe.test_state, "reason": reason})
        return rows

    #######################################################################################################
    # 템플릿 (US3) => 고르기 · 올리기 · 위치 · 직접 적기
    #######################################################################################################
    def _check_can_choose(self):
        self.check_on()
        self._check_free()
        if self.maker.stage not in ["idle", "saved"]:
            raise WrongStage("만들던 것을 버린 뒤에 템플릿을 바꿀 수 있습니다")

    def _drop_template(self):
        self._drop_source()
        if self.made_path != "" and os.path.isfile(self.made_path):
            os.remove(self.made_path)
        self.outline, self.is_confirmed, self.made_path, self.kept_lines = None, False, "", []

    # 받아 둔 원본 지우기 => 위치로 고른 문서는 사용자의 것이므로 지우지 않음
    def _drop_source(self):
        if self.upload_id != "" and self.uploads is not None:
            self.uploads.drop(self.upload_id)
        self.upload_id, self.source_path, self.form_plan = "", "", None

    def _open_uploads(self):
        if self.uploads is None:
            max_bytes = self.settings["template_max_mb"] * 1024 * 1024
            self.uploads = Uploads(folder=tempfile.mkdtemp(prefix="deepagent-template-"), max_bytes=max_bytes, total_bytes=max_bytes * 4)

    # 서식까지 쓸 수 있는 문서인지 (칸 표시가 없는 한글 · 워드)
    def _can_be_form(self, outline:Outline, path:str)->bool:
        return outline.kind == "outline" and os.path.splitext(path)[1].lower() in FORM_SOURCES

    #------------------------------------------------------------------
    # 비슷한 문서를 양식으로 (US4) => 먼저 칸이 될 글과 남을 글을 보이고(plan), 확인하면 바꿈(make)
    # -in : picks = {'3': '작성일', '5': ''} — 사용자가 바꾼 줄만 ('' = 그대로 남김)
    #------------------------------------------------------------------
    async def plan_template(self):
        self._check_can_choose()
        if self.outline is None or self.source_path == "":
            raise RecipeError("서식까지 쓰려면 칸 표시가 없는 한글(.hwpx)이나 워드(.docx) 문서를 먼저 고르거나 올려 주세요")
        path, names = self.source_path, self.outline.names()

        def read_plan():
            try:
                with open(path, "rb") as f:
                    data = f.read()
            except OSError as e:
                raise RecipeError(f'문서를 열 수 없습니다 ({e.strerror})') from None
            return plan_form(data=data, extension=os.path.splitext(path)[1].lower(), names=names)
        self.is_reading = True
        try:
            plan = await asyncio.to_thread(read_plan)
        finally:
            self.is_reading = False
        self.form_plan = plan
        self._touch()

    async def make_template(self, picks:dict):
        self._check_can_choose()
        if self.form_plan is None:
            raise RecipeError("먼저 [서식까지 그대로 쓰기] 를 눌러 칸이 될 글을 확인해 주세요")
        for number, name in picks.items():
            if not number.isdecimal() or not 1 <= int(number) <= len(self.form_plan.lines) or not isinstance(name, str):
                raise RecipeError("고른 줄의 모양이 틀렸습니다")
        data, fields = await asyncio.to_thread(make_form, plan=self.form_plan, picks={int(number): name for number, name in picks.items()})
        old = self.outline
        self._open_uploads()
        self.uploads.prepare()
        descriptor, made_path = tempfile.mkstemp(dir=self.uploads.folder, prefix="form-", suffix=os.path.splitext(self.source_path)[1].lower())
        with os.fdopen(descriptor, "wb") as f:
            f.write(data)
        # 항목이던 칸은 고른 대로, 새로 생긴 칸은 꼭 채울 칸이 아닌 것으로 시작. 옛 값의 지문은 이어 써서 시험할 때 봄 (FR-047)
        required = old.required_names()
        items = [OutlineItem(name=name, required=name in required) for name in fields]
        outline = Outline(source=old.source, kind="form", items=items, name=old.name, form_path=made_path, marks=old.marks,
                          notes=["문서를 양식으로 바꿨습니다. 올린 문서의 옛 글은 지웠습니다"] if self.upload_id != "" else ["문서의 사본을 양식으로 바꿨습니다. 원래 문서는 그대로입니다"])
        self._drop_template()
        self.outline, self.made_path = outline, made_path
        self._touch()

    # 양식으로 바꾸기를 그만두고 항목 구성으로
    def cancel_plan(self):
        self._check_can_choose()
        self.form_plan = None
        self._touch()

    def drop_template(self):
        self._check_can_choose()
        self._drop_template()

    def _set_template(self, outline:Outline):
        self._drop_template()
        self.outline = outline
        self._touch()

    async def _ask_items(self, text:str)->list:
        model = self.maker.get_inside_model()
        async with self.maker.model_slots:
            return await ask_items(model=model, text=text)

    # 목록에서 고르기 -in : template_id = 'registered:공문' | 'mine:주간보고'
    async def choose_named(self, template_id:str):
        self._check_can_choose()
        self.is_reading = True
        try:
            outline = await open_named_template(config=self.config, parser=self.parser, template_id=template_id)
        finally:
            self.is_reading = False
        self._set_template(outline)

    #------------------------------------------------------------------
    # 위치 적기 => 폴더면 그 안의 이름들, 파일이면 구성
    # -in : path_text = '~/Documents/문서/양식', name = 폴더에서 고른 파일 이름 ('' 이면 path_text 가 파일)
    # -out: {'folder': '…', 'names': […]} | {} (구성을 뽑음)
    #------------------------------------------------------------------
    async def choose_path(self, path_text:str, name:str="")->dict:
        self._check_can_choose()
        path, names = await asyncio.to_thread(locate_template, config=self.config, path_text=path_text)
        if os.path.isdir(path):
            if name == "":
                return {"folder": path, "names": names}
            if name not in names or name not in list_folder(path):
                raise RecipeError("그 폴더에 없는 문서입니다")
            path, _ = await asyncio.to_thread(locate_template, config=self.config, path_text=os.path.join(path, name))
        self._check_can_choose()
        self.is_reading = True
        try:
            outline = await outline_from_file(parser=self.parser, path=path, source="path", ask_items=self._ask_items)
        finally:
            self.is_reading = False
        self._set_template(outline)
        if self._can_be_form(outline=outline, path=path):
            self.source_path = path
        return {}

    #------------------------------------------------------------------
    # [bong][2026-12-31] 빈 양식이면 칸을 넣은 사본을 바로 만들기 (US9) => 항목을 찾는 길을 거치지 않음
    # -in : path = '/…/교육결과보고서.hwpx', source = 'upload' · 'path', name = 보일 이름
    # -out: bool (빈 양식이 아니면 False => 부르는 쪽이 예전 길로)
    #------------------------------------------------------------------
    async def _use_blank_form(self, path:str, source:str, name:str)->bool:
        extension = os.path.splitext(path)[1].lower()
        if not self.reads_blank_forms or extension not in FORM_SOURCES:
            return False

        def read_form():
            try:
                with open(path, "rb") as f:
                    return read_blank_form(data=f.read(), extension=extension)
            except OSError as e:
                raise RecipeError(f'문서를 열 수 없습니다 ({e.strerror})') from None
        form = await asyncio.to_thread(read_form)
        if form is None:
            return False
        self._open_uploads()
        self.uploads.prepare()
        descriptor, made_path = tempfile.mkstemp(dir=self.uploads.folder, prefix="form-", suffix=extension)
        with os.fdopen(descriptor, "wb") as f:
            f.write(form.data)
        items = [OutlineItem(name=field_name, required=False) for field_name in form.fields]
        self._set_template(Outline(source=source, kind="form", items=items, name=name, form_path=made_path, layout=form.layout))
        self.made_path = made_path
        return True

    # [bong][2026-12-31] 부르는 쪽이 이미 확인한 파일로 고르기 (색인된 문서, US8) => 원래 문서는 읽기만 함
    async def choose_file(self, path:str):
        self._check_can_choose()
        self.is_reading = True
        try:
            if await self._use_design(path=path, source="path", name=nfc(os.path.basename(path))):
                return
            if await self._use_blank_form(path=path, source="path", name=nfc(os.path.basename(path))):
                return
            outline = await outline_from_file(parser=self.parser, path=path, source="path", ask_items=self._ask_items)
        finally:
            self.is_reading = False
        self._set_template(outline)
        if self._can_be_form(outline=outline, path=path):
            self.source_path = path

    # 템플릿으로 읽을 수 있는 형식
    # [bong][2026-12-31] 파워포인트 양식은 채팅에서 붙일 때만 (DA-009 US9)
    # [bong][2027-01-01] 채팅의 템플릿은 pptx · hwpx · docx 만 (DA-010 FR-036). [레시피] 탭의 본보기 문서는 예전 그대로
    def template_extensions(self)->list[str]:
        if self.reads_blank_forms:
            return TEMPLATE_FILE_EXTENSIONS
        return TEMPLATE_EXTENSIONS

    #------------------------------------------------------------------
    # [bong][2026-12-31] 파워포인트면 디자인으로 고르기 (DA-009 US9) => 원래 파일은 그대로 두고 사본을 씀
    # -out: bool (파워포인트가 아니면 False)
    #------------------------------------------------------------------
    async def _use_design(self, path:str, source:str, name:str)->bool:
        if not self.reads_blank_forms or os.path.splitext(path)[1].lower() != DESIGN_EXTENSION:
            return False
        outline = await asyncio.to_thread(outline_from_design, path=path, source=source, name=name)
        self._open_uploads()
        self.uploads.prepare()
        descriptor, made_path = tempfile.mkstemp(dir=self.uploads.folder, prefix="design-", suffix=DESIGN_EXTENSION)
        os.close(descriptor)
        await asyncio.to_thread(shutil.copyfile, path, made_path)
        outline.form_path = made_path
        self._set_template(outline)
        self.made_path = made_path
        return True

    # [bong][2026-12-31] 본문으로 쓸 장 바꾸기 -in : body = 4
    async def choose_body(self, body:int):
        self._check_can_choose()
        if self.outline is None or self.outline.kind != "design":
            raise RecipeError("파워포인트 양식을 먼저 골라 주세요")
        self.outline = await asyncio.to_thread(outline_from_design, path=self.outline.form_path, source=self.outline.source, name=self.outline.name, body=body)
        self.is_confirmed, self.kept_lines = True, self.outline.layout["kept_lines"]
        self._touch()

    # 파일 올리기 -in : chunks = 바이트 조각들, name = '지난보고서.docx', size_hint = 보내는 쪽이 알린 크기
    async def upload(self, chunks, name:str, size_hint:int):
        self._check_can_choose()
        self._open_uploads()
        self.is_reading = True
        saved, outline = None, None
        try:
            saved = await self.uploads.receive(chunks=chunks, name=name, extensions=self.template_extensions(), size_hint=size_hint)
            if await self._use_design(path=saved.path, source="upload", name=saved.name):
                return
            if await self._use_blank_form(path=saved.path, source="upload", name=saved.name):
                return                                  # 올린 파일은 아래 finally 에서 지움 (사본만 씀)
            outline = await outline_from_file(parser=self.parser, path=saved.path, source="upload", name=saved.name, ask_items=self._ask_items)
        finally:
            self.is_reading = False
            # 항목만 쓰거나 읽지 못했으면 바로 지움. 양식이면 저장 · 버리기까지, 양식으로 바꿀 수 있으면 고를 때까지 둠
            is_needed = outline is not None and (outline.kind == "form" or self._can_be_form(outline=outline, path=saved.path))
            if saved is not None and not is_needed:
                self.uploads.drop(saved.file_id)
        self._set_template(outline)
        if is_needed:
            self.upload_id = saved.file_id
        if self._can_be_form(outline=outline, path=saved.path):
            self.source_path = saved.path

    #------------------------------------------------------------------
    # 직접 적기 · 고친 구성 확인
    # -in : text = 직접 적은 글 (None 이면 items), items = [{'name', 'required', 'columns'}, …]
    #------------------------------------------------------------------
    def set_outline(self, text:str | None, items:list | None):
        self._check_can_choose()
        if text is not None:
            self._set_template(outline_from_text(text))
            return
        if self.outline is None or items is None:
            raise RecipeError("먼저 템플릿을 고르거나 적어 주세요")
        changed = change_items(outline=self.outline, rows=check_items(items))
        if changed.kind == "form" and changed.names() != self.outline.names():
            raise RecipeError("양식의 칸은 더하거나 뺄 수 없습니다. 꼭 채울 칸인지만 고를 수 있습니다")
        self.maker._check_outline(changed)
        self.outline = changed
        self.is_confirmed = True
        if changed.kind == "outline":                   # 항목만 쓰기로 했으므로 원본은 필요 없음
            self._drop_source()
        self._touch()

    # 내 템플릿으로 저장
    def keep_template(self, name:str):
        self._check_free()
        self.check_on()
        if self.outline is None or not self.is_confirmed:
            raise RecipeError("먼저 [이 구성으로] 를 눌러 구성을 확인해 주세요")
        save_my_template(config=self.config, name=name, outline=self.outline)
        self._touch()

    #######################################################################################################
    # 만들기 · 시험 · 저장
    #######################################################################################################
    #------------------------------------------------------------------
    # 오래 걸리는 일을 뒤에서 => 요청이 틀렸으면(순서 · 값) 여기서 바로 오류를 냄
    # -in : work = 시작할 코루틴, source = 실행 이력에 적을 이름
    #------------------------------------------------------------------
    async def _launch(self, work, source:str=""):
        self._touch()
        self.task = asyncio.get_running_loop().create_task(self._run(work=work, source=source))
        await asyncio.sleep(0)                          # 값 검사는 첫 기다림 앞에 모두 끝남
        if self.task.done():
            self.task.result()

    async def _run(self, work, source:str):
        try:
            await work
        finally:
            self.used_at = self.clock()
            if source != "":
                write_history(maker=self.maker, recorder=self.recorder, source=source)

    async def start(self, text:str):
        self.check_on()
        self._check_free()
        if self.outline is not None and not self.is_confirmed:
            raise RecipeError("가져온 구성을 보고 [이 구성으로] 를 눌러 주세요")
        await self._launch(self.maker.start(text=text, outline=self.outline))

    #------------------------------------------------------------------
    # [bong][2026-12-31] 간단히 만들기 (US7) => 말 한 줄로 단계까지. 붙인 템플릿이 있으면 알아서 확인
    # -in : text = '교육 보고서 초안 레시피 만들어줘'
    #------------------------------------------------------------------
    async def quick(self, text:str):
        self._check_can_choose()
        if text.strip() == "":                                  # 양식으로 바꾸기 전에 먼저 알림
            raise RecipeError("어떤 레시피를 만들지 적어 주세요 (예: 교육 보고서 초안 레시피 만들어줘)")
        await self.confirm_template()
        await self._launch(self.maker.quick(text=text, outline=self.outline))

    # [bong][2026-12-31] 만든 단계로 실제 문서를 하나 만들어 보기 (FR-055)
    async def try_topic(self, topic:str, body:dict):
        self.check_on()
        self._check_free()
        self._apply(body)
        await self._launch(self.maker.try_topic(topic), source="recipe_make")

    # 사람 대신 확인 => 서식까지 쓸 수 있으면 양식으로 바꾸고, 못 바꾸는 문서면 항목 구성만
    async def confirm_template(self):
        if self.outline is None or self.is_confirmed:
            return
        if self.outline.kind == "design":               # [bong][2026-12-31] 고칠 항목이 없음 (DA-009 US9)
            self.is_confirmed, self.kept_lines = True, self.outline.layout["kept_lines"]
            return
        kept:list = []
        if self.source_path != "":
            try:
                await self.plan_template()
                kept = [row["text"] for row in self.form_plan.rows() if row["state"] == "keep"]
                await self.make_template({})
            except RecipeError:
                self.form_plan, kept = None, []
        items = [{"name": item.name, "required": item.required, "columns": item.columns} for item in self.outline.items]
        self.set_outline(text=None, items=items)
        self.kept_lines = kept

    # [bong][2026-12-31] 적은 고칠 점으로 단계 고치기 (FR-058)
    async def revise(self, note:str, body:dict):
        self.check_on()
        self._check_free()
        self._apply(body)
        await self._launch(self.maker.revise(note))

    async def answer(self, answers:dict):
        self.check_on()
        self._check_free()
        if self.maker.retest_folder != "":
            self.maker.answer_saved(answers)
            self._touch()
            return
        await self._launch(self.maker.answer(answers))

    #------------------------------------------------------------------
    # 화면에서 고친 것 넣기 => 바뀐 것만 넘김 (그대로면 합격한 상태가 남게)
    # -in : body = {'name', 'steps', 'tools', 'items', 'topics', 'absent'} 가운데 있는 것만
    #------------------------------------------------------------------
    def _apply(self, body:dict):
        maker = self.maker
        if maker.draft is None:
            raise WrongStage("먼저 초안을 만들어 주세요")
        changes:dict = {}
        now = self.snapshot()
        for key, old in [("name", maker.draft.name), ("steps", maker.draft.steps), ("tools", maker.draft.tools), ("topics", now["topics"]), ("absent", now["absent"])]:
            if key in body and body[key] != old:
                changes[key] = body[key]
        if "items" in body and maker.outline is not None and maker.outline.kind == "outline":
            items = check_items(body["items"])
            old_items = [(item.name, item.required) for item in maker.outline.items]
            if [(item["name"], item["required"]) for item in items] != old_items:
                changes["items"] = items
        if len(changes) > 0:
            maker.edit(**changes)

    async def test(self, body:dict):
        self.check_on()
        self._check_free()
        self._apply(body)
        source = "recipe_test" if self.maker.retest_folder != "" else "recipe_make"
        await self._launch(self.maker.test(), source=source)

    async def try_once(self, text:str, body:dict):
        self.check_on()
        self._check_free()
        self._apply(body)
        await self._launch(self.maker.try_once(text), source="recipe_make")

    # 등록 => [저장] 을 누른 것이 승인. 합격한 글과 다르면 RecipeMaker 가 거절
    # [bong][2026-12-31] -option : body = 화면에서 고친 것 => 간단히 만든 것은 고친 글 그대로 저장됨 (시험 안 함으로)
    def save(self, name:str, sha:str, body:dict | None=None):
        self.check_on()
        self._check_free()
        if self.maker.is_quick and self.maker.draft is not None and body and sha == self.maker.draft.sha():
            self._apply({**body, "name": self.maker.draft.name})
            sha = self.maker.draft.sha()
        self.maker.save(name=name, sha=sha)
        self._drop_template()
        self._touch()

    def retest(self, name:str):
        self.check_on()
        self._check_free()
        self.maker.open_saved(name)
        self._drop_template()
        self._touch()

    def stop(self):
        if self.task is not None and not self.task.done():
            self.task.cancel()

    # 버리기 => 도는 중이면 멈추고 나서
    async def clear(self):
        if self.task is not None and not self.task.done():
            self.task.cancel()
            await asyncio.wait([self.task], timeout=10)
        self.maker.clear()
        self._drop_template()

    def _output_file(self, number:int):
        self.check_on()
        files = self.maker.output_files()
        if not 1 <= number <= len(files):
            raise RecipeError("없는 결과물입니다")
        return files[number - 1]

    #------------------------------------------------------------------
    # [bong][2026-12-31] 결과물을 워드 · 한글에서 열기 (FR-056)
    # => 번호로만 받고, 이번 임시 폴더 안의 진짜 파일인지 · 정한 형식인지 다시 봄
    #------------------------------------------------------------------
    async def open_file(self, number:int):
        file = self._output_file(number)
        path = os.path.realpath(file.path)
        is_inside = self.maker.folder != "" and path.startswith(os.path.realpath(self.maker.folder) + os.sep)
        if not is_inside or os.path.islink(file.path) or os.path.splitext(path)[1].lower() not in OPEN_EXTENSIONS:
            raise RecipeError("열 수 없는 결과물입니다")
        if not os.path.isfile(path):
            raise RecipeError("파일이 없습니다. 다시 만들어 주세요")
        try:
            await asyncio.to_thread(self.opener, path)
        except (OSError, subprocess.SubprocessError):
            raise RecipeError(f'파일을 열 프로그램을 찾지 못했습니다. 직접 열어 주세요: {path}') from None
        self.used_at = self.clock()

    # 결과물의 글 -in : number = 1부터
    def file_text(self, number:int)->dict:
        file = self._output_file(number)
        return {"name": file.name, "text": file.text[:MAX_SHOWN_CHARS], "is_cut": len(file.text) > MAX_SHOWN_CHARS}

    # 채팅에 적은 말이 레시피를 만들어 달라는 것인지 (꺼져 있으면 늘 False)
    def is_make_request(self, text:str)->bool:
        return self.settings["enabled"] and looks_like_make_request(text)

    # 화면을 끌 때
    async def aclose(self):
        for task in [self.task, self.expire_task]:
            if task is not None and not task.done():
                task.cancel()
                await asyncio.wait([task], timeout=5)
        if self.uploads is not None:
            shutil.rmtree(self.uploads.folder, ignore_errors=True)


#----------------------------------------------------------------------
# 화면이 보낸 항목들의 모양 검사
# -in : items = [{'name': '목적', 'required': True, 'columns': []}, …] (columns 는 없어도 됨)
#----------------------------------------------------------------------
def check_items(items)->list[dict]:
    if not isinstance(items, list) or not 1 <= len(items) <= MAX_ITEMS:
        raise RecipeError(f'항목은 1 ~ {MAX_ITEMS}개여야 합니다')
    rows:list = []
    for item in items:
        if not isinstance(item, dict) or not isinstance(item.get("name"), str) or not isinstance(item.get("required", True), bool):
            raise RecipeError("항목의 모양이 틀렸습니다")
        row = {"name": " ".join(item["name"].split()), "required": item.get("required", True)}
        columns = item.get("columns")
        if columns is not None:
            if not isinstance(columns, list) or len(columns) > MAX_ITEMS or any(not isinstance(cell, str) for cell in columns):
                raise RecipeError("표 머리줄의 모양이 틀렸습니다")
            row["columns"] = columns
        rows.append(row)
    return rows


#----------------------------------------------------------------------
# 요청 값의 종류 검사 -in : kinds = {'text': str} -out: 있는 값만 (종류가 다르면 RecipeError)
#----------------------------------------------------------------------
def _pick(body:dict, kinds:dict)->dict:
    values:dict = {}
    for name, kind in kinds.items():
        if name not in body:
            continue
        value = body[name]
        is_right = isinstance(value, kind)
        if kind is list and is_right and name != "items":
            is_right = all(isinstance(one, str) for one in value)
        if not is_right:
            raise RecipeError(f'{name} 의 모양이 틀렸습니다')
        values[name] = value
    return values


# 오류를 화면에 보일 글로 바꾸기 (모든 길에 씌움)
def guarded(handler):
    @functools.wraps(handler)
    async def run(request:Request):
        try:
            return await handler(request)
        except WrongStage as e:
            return JSONResponse({"error": str(e)}, status_code=409)
        except UploadError as e:
            return JSONResponse({"error": str(e)}, status_code=e.status)
        except RecipeError as e:
            return JSONResponse({"error": str(e)}, status_code=400)
    return run


# 요청 본문에서 정한 값만 -in : kinds = {'text': str}, needed = 꼭 있어야 하는 것
async def read_fields(request:Request, read_json, kinds:dict, needed:tuple=())->dict:
    body, error = await read_json(request)
    if error:
        raise RecipeError(error)
    values = _pick(body=body, kinds=kinds)
    for name in needed:
        if name not in values:
            raise RecipeError(f'{name} 이(가) 있어야 합니다')
    return values


#----------------------------------------------------------------------
# 길 목록 만들기
# -in : desk = RecipeDesk, read_json = 요청 본문을 읽는 함수 (server.py 의 것, 64KB 상한)
#----------------------------------------------------------------------
def recipe_routes(desk:RecipeDesk, read_json)->list[Route]:
    edit_kinds = {"name": str, "steps": str, "tools": list, "items": list, "topics": list, "absent": str}

    async def fields(request:Request, kinds:dict, needed:tuple=())->dict:
        desk.check_on()
        return await read_fields(request, read_json, kinds, needed)

    def shown(status_code:int=200)->JSONResponse:
        return JSONResponse(desk.snapshot(), status_code=status_code)

    async def status(request:Request):
        return shown()

    async def templates(request:Request):
        desk.check_on()
        return JSONResponse({"templates": list_templates(desk.config)})

    async def recipes(request:Request):
        return JSONResponse({"recipes": desk.recipe_rows()})

    async def template_named(request:Request):
        values = await fields(request, {"id": str}, needed=("id",))
        await desk.choose_named(values["id"])
        return shown()

    async def template_path(request:Request):
        values = await fields(request, {"path": str, "name": str}, needed=("path",))
        listed = await desk.choose_path(path_text=values["path"], name=values.get("name", ""))
        return JSONResponse({**desk.snapshot(), **listed})

    # 본문 = 파일 그대로 (여기만 64KB 상한이 없음. 상한은 [recipes.make].template_max_mb)
    async def template_upload(request:Request):
        desk.check_on()
        length = request.headers.get("content-length", "")
        try:
            await desk.upload(chunks=request.stream(), name=unquote(request.headers.get(FILE_NAME_HEADER, "")), size_hint=int(length) if length.isdecimal() else 0)
        except ClientDisconnect:                                    # 올리다가 끊음
            return Response(status_code=499)
        return shown()

    async def template_outline(request:Request):
        values = await fields(request, {"text": str, "items": list})
        desk.set_outline(text=values.get("text"), items=values.get("items"))
        return shown()

    async def template_plan(request:Request):
        desk.check_on()
        await desk.plan_template()
        return shown()

    async def template_make(request:Request):
        values = await fields(request, {"picks": dict}, needed=("picks",))
        await desk.make_template(values["picks"])
        return shown()

    async def template_plan_cancel(request:Request):
        desk.cancel_plan()
        return shown()

    async def template_drop(request:Request):
        desk.drop_template()
        return shown()

    async def template_keep(request:Request):
        values = await fields(request, {"name": str}, needed=("name",))
        desk.keep_template(values["name"])
        return shown()

    async def start(request:Request):
        values = await fields(request, {"text": str}, needed=("text",))
        await desk.start(values["text"])
        return shown(202)

    async def quick(request:Request):
        values = await fields(request, {"text": str}, needed=("text",))
        await desk.quick(text=values["text"])
        return shown(202)

    async def revise(request:Request):
        values = await fields(request, {"note": str, **edit_kinds}, needed=("note",))
        await desk.revise(note=values.pop("note"), body=values)
        return shown(202)

    async def try_topic(request:Request):
        values = await fields(request, {"topic": str, **edit_kinds}, needed=("topic",))
        await desk.try_topic(topic=values.pop("topic"), body=values)
        return shown(202)

    async def open_file(request:Request):
        await desk.open_file(request.path_params["number"])
        return Response(status_code=204)

    async def answers(request:Request):
        values = await fields(request, {"headings": str, "topics": str, "absent": str, "confirm": str})
        await desk.answer(values)
        return shown(202)

    async def test(request:Request):
        await desk.test(await fields(request, edit_kinds))
        return shown(202)

    async def try_once(request:Request):
        values = await fields(request, {"text": str, **edit_kinds}, needed=("text",))
        text = values.pop("text")
        await desk.try_once(text=text, body=values)
        return shown(202)

    async def save(request:Request):
        values = await fields(request, {"sha": str, **edit_kinds}, needed=("name", "sha"))
        desk.save(name=values.pop("name"), sha=values.pop("sha"), body=values)
        return shown()

    async def retest(request:Request):
        values = await fields(request, {"name": str}, needed=("name",))
        desk.retest(values["name"])
        return shown()

    async def stop(request:Request):
        desk.stop()
        return Response(status_code=204)

    async def clear(request:Request):
        await desk.clear()
        return shown()

    async def file_text(request:Request):
        return JSONResponse(desk.file_text(request.path_params["number"]))

    base = "/api/recipe-maker"
    return [
        Route(base, guarded(status), methods=["GET"]),
        Route(base + "/recipes", guarded(recipes), methods=["GET"]),
        Route(base + "/templates", guarded(templates), methods=["GET"]),
        Route(base + "/template/named", guarded(template_named), methods=["POST"]),
        Route(base + "/template/path", guarded(template_path), methods=["POST"]),
        Route(base + "/template/upload", guarded(template_upload), methods=["POST"]),
        Route(base + "/template/outline", guarded(template_outline), methods=["POST"]),
        Route(base + "/template/plan", guarded(template_plan), methods=["POST"]),
        Route(base + "/template/make", guarded(template_make), methods=["POST"]),
        Route(base + "/template/plan-cancel", guarded(template_plan_cancel), methods=["POST"]),
        Route(base + "/template/drop", guarded(template_drop), methods=["POST"]),
        Route(base + "/template/keep", guarded(template_keep), methods=["POST"]),
        Route(base + "/start", guarded(start), methods=["POST"]),
        Route(base + "/quick", guarded(quick), methods=["POST"]),
        Route(base + "/revise", guarded(revise), methods=["POST"]),
        Route(base + "/try-topic", guarded(try_topic), methods=["POST"]),
        Route(base + "/files/{number:int}/open", guarded(open_file), methods=["POST"]),
        Route(base + "/answers", guarded(answers), methods=["POST"]),
        Route(base + "/test", guarded(test), methods=["POST"]),
        Route(base + "/try", guarded(try_once), methods=["POST"]),
        Route(base + "/save", guarded(save), methods=["POST"]),
        Route(base + "/retest", guarded(retest), methods=["POST"]),
        Route(base + "/stop", guarded(stop), methods=["POST"]),
        Route(base + "/clear", guarded(clear), methods=["POST"]),
        Route(base + "/files/{number:int}", guarded(file_text), methods=["GET"]),
    ]
