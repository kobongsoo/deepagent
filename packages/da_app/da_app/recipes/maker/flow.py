#----------------------------------------------------------------------
# 레시피 만들기의 흐름 (DA-044) — 터미널과 웹이 함께 쓴다. 상태는 이 객체 하나가 든다
#   idle → asking(물음) → writing → review(기준 확인) → testing ⇄ fixing → passed | failed | unknown → saved
# - 합격은 judge.py 의 코드가 정한다. 불합격 · 판정 못 함이면 저장할 수 없다
# - 기준 · 표본은 시험을 시작할 때 지문으로 잠그고, 시험할 때마다 그대로인지 본다
#
# 호출 예시
# maker = RecipeMaker(config=config)
# await maker.start(text='출장 결과보고 초안 쓰는 레시피 만들어줘')      # maker.questions 에 물을 것
# await maker.answer({'headings': '목적, 결과', 'topics': '부산 지사 점검, 대전 교육', 'absent': '남극 기지 방문'})
# await maker.test()                                      # maker.stage = 'passed'
# maker.save(name=maker.draft.name, sha=maker.draft.sha())
#----------------------------------------------------------------------
import asyncio
import difflib
import hashlib
import os
import time
from dataclasses import dataclass, field

from ...memory_file import find_secret_lines
from ...mpower_setup import is_internal_address
from ..store import RecipeError, check_recipe_name, check_tools, find_recipe, fit_optional_tools, list_recipes, maker_settings
from .criteria import MAKER_TOOLS, Sample, check_plan, criteria_sha, describe
from .judge import ask_opinion, judge_sample, overall
from .record import load_plan, make_result, save_plan, save_recipe, save_result
from .template import Outline, OutlineItem, clean_items, outline_from_text
from .trial import new_trial_folder, remove_old_folders, run_sample
from .write import (MAX_REQUEST_CHARS, Draft, ask_idea, change_items, check_draft, make_criteria, read_extension, read_topics,
                    repair_reasons, repair_steps, replace_fixed_lines, said_values, steps_problem, write_steps)

__all__ = ["RecipeMaker", "SampleState", "WrongStage", "check_maker_enabled"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
DRAFT_EXTENSIONS = [".docx", ".hwpx", ".pptx", ".md", ".txt"]      # 초안으로 만들 수 있는 형식 ([bong][2026-12-31] .pptx 더함, DA-009 US6)
BUSY_STAGES = ["writing", "testing", "fixing"]
DONE_STAGES = ["passed", "failed", "unknown"]
MAX_TOPIC_CHARS = 100
MAX_NOTE_CHARS = 500                          # [bong][2026-12-31] 고칠 점 한 줄의 상한 (FR-058)
DEFAULT_ITEMS = ["목적", "내용", "결과"]          # AI 가 항목을 정하지 못했을 때
SAFE_ABSENT_TOPIC = "남극 기지 방문"           # AI 가 없는 주제를 고르지 못했을 때
MAX_TRIES = 10                                # 직접 해 보기로 들고 있을 수
ROLE_LABELS = {"normal": "", "final": "마지막 확인용", "absent": "문서에 없는 주제"}


# 지금 할 수 없는 일 (다른 일을 하는 중 · 순서가 아님) => 웹에서는 409
class WrongStage(RecipeError):
    pass


# 화면에 보일 표본 하나
@dataclass
class SampleState:
    text:str
    role:str
    state:str = "wait"                        # 'wait' · 'run' · 'pass' · 'fail' · 'unknown'
    reasons:list = field(default_factory=list)
    files:list = field(default_factory=list)            # [OutputFile, …]
    answer:str = ""
    elapsed_sec:float = 0.0


# 켜져 있는지 (아니면 RecipeError)
def check_maker_enabled(config:dict):
    if not maker_settings(config)["enabled"]:
        raise RecipeError("레시피 만들기가 꺼져 있습니다 — config 의 [recipes.make].enabled = true 로 켜세요")


class RecipeMaker:

    #------------------------------------------------------------------
    # -in : config = 전체 설정
    # -option : notify = 상태가 바뀔 때마다 부르는 함수(self) (터미널의 진행 줄)
    # -option : model_slots = 채팅과 함께 쓸 모델 자리 (웹), model · run = 시험에서 바꿔 넣는 것
    #------------------------------------------------------------------
    def __init__(self, config:dict, notify=None, model_slots=None, model=None, run=run_sample, clock=time.monotonic):
        self.config = config
        self.settings = maker_settings(config)
        self.notify = notify
        self.model_slots = model_slots if model_slots is not None else asyncio.Semaphore(config["llm"].get("concurrency", 2))
        self.model = model
        self.run = run
        self.clock = clock
        self.used_at = clock()
        self._reset()

    def _reset(self):
        self.stage = "idle"
        self.doing = ""                                 # 지금 하는 일 한 줄
        self.error = ""
        self.request = ""
        self.idea = None
        self.outline:Outline | None = None
        self.is_ai_outline = False                      # AI 가 제안한 구성인지
        self.is_quick = False                           # [bong][2026-12-31] 간단히 만들기 (시험하지 않고도 저장할 수 있음)
        self.failed_sha = ""                            # 기준에 떨어진 글의 지문 => 고치기 전에는 저장할 수 없음
        self.is_untested_plan = False                   # 시험하지 않고 저장한 레시피를 처음 시험하는 중
        self.extension = ""
        self.said:tuple = ()
        self.draft:Draft | None = None
        self.criteria:list = []
        self.samples:list = []                          # [Sample, …]
        self.questions:list = []                        # [{'id', 'text', 'value'}, …]
        self.states:list = []                           # [SampleState, …]
        self.tries:list = []
        self.is_trying = False
        self.changes:list = []                          # 이번에 바뀐 줄 ['- 3. …', '+ 3. …']
        self.round = 0
        self.judged:list = []
        self.verdict = ""
        self.passed_sha = ""
        self.passed_plan = ""                           # 합격한 기준의 지문
        self.passed_form = ""                           # 합격한 양식 파일의 지문
        self.opinion = ""
        self.folder = ""
        self.saved_path = ""
        self.retest_folder = ""                         # 있는 레시피를 시험하는 중이면 그 폴더
        self.used_sec = 0.0                             # 일한 시간 (사람이 답하는 시간은 뺌)
        self.started_at = 0.0                           # 지금 일을 시작한 시각 (0 이면 쉬는 중)
        self.run_records:list = []                      # 실행 이력에 남길 것

    def _changed(self):
        self.used_at = self.clock()
        if self.notify is not None:
            self.notify(self)

    def _need(self, *stages):
        if self.stage in BUSY_STAGES or self.is_trying:
            raise WrongStage("지금 하는 일이 끝나거나 멈춘 뒤에 다시 해 주세요")
        if self.stage not in stages:
            raise WrongStage("지금은 할 수 없습니다. 화면을 새로 고쳐 주세요")

    def elapsed_sec(self)->float:
        running = self.clock() - self.started_at if self.started_at > 0 else 0.0
        return round(self.used_sec + running, 1)

    # 모델은 처음 쓸 때 만듦
    def _get_model(self):
        if self.model is None:
            from da_agent import make_chat_model
            self.model = make_chat_model(self.config["llm"])
        return self.model

    # 문서 글을 보내도 되는 모델인지 (이 컴퓨터나 사내)
    def _is_inside(self)->bool:
        return is_internal_address(url=self.config["llm"]["base_url"], internal_hosts=self.config.get("mpower", {}).get("internal_hosts", []))

    # 템플릿에서 항목을 물을 모델 => 문서 글이 나가므로 사내 모델일 때만 (FR-037)
    def get_inside_model(self):
        if not self._is_inside():
            raise RecipeError("문서에서 항목을 찾지 못했습니다. 생성 모델이 사내에 있지 않아 문서 글을 보내지 않습니다. 항목을 직접 적어 주세요")
        return self._get_model()

    #------------------------------------------------------------------
    # 일 하나 하기 => 시간을 재고, 상한을 넘거나 멈추면 정한 상태로
    # -in : work = async 함수 (끝나면 다음 단계 이름을 돌려줌), back = 멈추거나 실패하면 돌아갈 단계
    #------------------------------------------------------------------
    async def _work(self, stage:str, doing:str, back:str, work):
        self.stage, self.doing, self.error = stage, doing, ""
        self.started_at = self.clock()
        self._changed()
        left = self.settings["time_limit_sec"] - self.used_sec
        next_stage = back
        try:
            next_stage = await asyncio.wait_for(work(), timeout=max(left, 0.01))
        except asyncio.TimeoutError:
            self.error = f'시간 상한({self.settings["time_limit_sec"] // 60}분)을 넘어 멈췄습니다'
            next_stage = "unknown" if back == "review" else back
        except asyncio.CancelledError:
            self.error = "멈췄습니다. 저장한 것은 없습니다"
            raise
        except RecipeError as e:
            self.error = str(e)
        except Exception as e:                          # 모르는 오류의 글에는 문서 글이 섞일 수 있어 종류만
            self.error = f'하다가 오류가 났습니다 ({type(e).__name__}). 생성 모델 서버가 켜져 있는지 확인해 주세요'
        finally:
            self.used_sec += self.clock() - self.started_at
            self.started_at = 0.0
            if stage == "testing" and self.passed_sha != "":    # 합격한 뒤 의견을 받다 멈춘 것 => 합격은 그대로
                next_stage, self.error = "passed", ""
            elif stage == "testing" and self.verdict == "fail" and next_stage == "review":        # 고치다 멈췄으면 앞 시험의 결과가 남게
                next_stage = "failed"
            for state in self.states:                   # 돌다 만 표본
                if state.state == "run":
                    state.state = "wait"
            self.stage, self.doing = next_stage, ""
            if next_stage == "unknown" and self.verdict == "":
                self.verdict = "unknown"
            self._changed()

    #######################################################################################################
    # 1) 말하기 → 물음
    #######################################################################################################
    #------------------------------------------------------------------
    # -in : text = 하고 싶은 일, outline = 확인한 템플릿 구성 (없으면 None)
    #------------------------------------------------------------------
    async def start(self, text:str, outline:Outline | None=None):
        check_maker_enabled(self.config)
        self._need("idle", "asking", "review", "saved", *DONE_STAGES)
        request = text.strip()
        if request == "" or len(request) > MAX_REQUEST_CHARS:
            raise RecipeError(f'하고 싶은 일을 1 ~ {MAX_REQUEST_CHARS:,}자로 적어 주세요')
        if len(find_secret_lines(request.split("\n"))) > 0:
            raise RecipeError("비밀번호나 키처럼 보이는 글이 있어 시작하지 않습니다. 지우고 다시 적어 주세요")
        if outline is not None:
            self._check_outline(outline)
        self._reset()
        self.request, self.outline = request, outline
        await self._work(stage="writing", doing="물을 것을 고르는 중", back="idle", work=self._ask)

    # 구성을 그대로 쓸 수 있는지 (같은 이름이 둘이거나 비었으면 안 됨)
    def _check_outline(self, outline:Outline):
        names = outline.names()
        if len(names) == 0 or len(set(names)) != len(names) or any(name == "" for name in names):
            raise RecipeError("템플릿 항목이 비었거나 같은 이름이 두 번 있습니다. 고친 뒤 다시 하세요")
        items, _ = clean_items([(name, []) for name in names])
        if outline.kind == "outline" and [item.name for item in items] != names:
            raise RecipeError("템플릿 항목에 이름 · 금액 · 날짜가 들어 있거나 너무 깁니다. 고친 뒤 다시 하세요")

    async def _ask(self)->str:
        async with self.model_slots:
            self.idea = await ask_idea(model=self._get_model(), request=self.request, used_names=[recipe.name for recipe in list_recipes(self.config)])
        if self.idea.impossible != "" and self.outline is None:
            raise RecipeError(f'아직 만들 수 없는 일입니다: {self.idea.impossible}. 지금은 회사 문서를 찾아 새 문서로 저장하는 레시피만 만들 수 있습니다')
        makes_file = self.idea.makes_file or self.outline is not None
        self.idea.makes_file = makes_file

        # 물을 것은 코드가 고름 (3개까지)
        questions:list = []
        if not makes_file:
            questions.append({"id": "confirm", "text": "묻고 답하기만 하는 일은 레시피보다 채팅에서 그냥 물어보는 편이 더 정확합니다. 그래도 만들까요?", "value": ""})
        elif self.outline is None:
            suggestion = ", ".join(item.name for item in self.idea.items)
            questions.append({"id": "headings", "text": "초안에 꼭 들어갈 항목은? (AI가 제안한 구성입니다. 고쳐도 됩니다)", "value": suggestion})
        questions.append({"id": "topics", "text": "시험해 볼 실제 주제 2개 이상은? (회사 문서에 있는 것, 쉼표로 나눔)", "value": ""})
        questions.append({"id": "absent", "text": "회사 문서에 없는 주제 하나는? (지어내지 않는지 보려고)", "value": self.idea.absent_topic})
        self.questions = questions
        return "asking"

    #######################################################################################################
    # 1-2) 간단히 만들기 (US7) => 말 한 줄 → 단계. 시험은 해 보고 싶을 때만
    #######################################################################################################
    #------------------------------------------------------------------
    # [bong][2026-12-31] 물음 없이 단계까지 (DA-044 FR-053) => 끝나면 바로 저장할 수 있음 ('시험 안 함' 으로 남음)
    # -in : text = '출장 결과보고 초안 레시피 만들어줘', outline = 확인한 템플릿 구성 (없으면 AI 가 정함)
    #------------------------------------------------------------------
    async def quick(self, text:str, outline:Outline | None=None):
        check_maker_enabled(self.config)
        self._need("idle", "asking", "review", "saved", *DONE_STAGES)
        # 1) 값 검사 => 틀리면 만들던 것을 지우기 전에 알림
        request = " ".join(text.split())
        if request == "" or len(request) > MAX_REQUEST_CHARS:
            raise RecipeError("어떤 레시피를 만들지 적어 주세요 (예: 교육 보고서 초안 레시피 만들어줘)")
        if len(find_secret_lines([request])) > 0:
            raise RecipeError("비밀번호나 키처럼 보이는 글이 있어 시작하지 않습니다. 지우고 다시 적어 주세요")
        if outline is not None:
            self._check_outline(outline)
        extension = "" if outline is None else self._pick_extension(outline=outline, said=request)

        # 2) 구성과 단계
        self._reset()
        self.is_quick, self.request, self.outline = True, request, outline

        async def write()->str:
            await self._ask()
            if not self.idea.makes_file:
                raise RecipeError("묻고 답하기만 하는 일은 채팅에서 그냥 물어보는 편이 더 정확합니다. 그래도 레시피로 만들려면 [자세히 만들기]를 눌러 주세요")
            if self.outline is None:
                items = self.idea.items if len(self.idea.items) > 0 else [OutlineItem(name=name) for name in DEFAULT_ITEMS]
                self.outline, self.is_ai_outline = Outline(source="ai", items=items), True
                self._check_outline(self.outline)
            self.extension = extension if extension != "" else self._pick_extension(outline=self.outline, said=request)
            self.said = said_values(request)
            self.questions = []
            self.doing = "단계를 쓰는 중"
            return await self._write()
        await self._work(stage="writing", doing="어떤 항목으로 쓸지 정하는 중", back="idle", work=write)

    # 간단히 만든 것인지 (아니면 거절)
    def _need_quick(self):
        self._need("review", *DONE_STAGES)
        if not self.is_quick:
            raise WrongStage("간단히 만든 레시피에서만 할 수 있습니다. 단계 글을 고친 뒤 다시 시험해 주세요")

    #------------------------------------------------------------------
    # [bong][2026-12-31] 주제 하나로 실제 문서를 만들어 보기 (FR-055) => 없는 주제 확인은 AI 가 고른 주제로 뒤에서
    # -in : topic = '부산 지사 점검'
    #------------------------------------------------------------------
    async def try_topic(self, topic:str):
        self._need_quick()
        clean_topic = " ".join(topic.split())
        if clean_topic == "" or len(clean_topic) > MAX_TOPIC_CHARS:
            raise RecipeError(f'무엇에 대한 문서인지 1 ~ {MAX_TOPIC_CHARS}자로 적어 주세요')
        if len(find_secret_lines([clean_topic])) > 0:
            raise RecipeError("비밀번호나 키처럼 보이는 글이 있습니다. 지우고 다시 적어 주세요")
        self.samples = self._make_samples(topics=[clean_topic], absent=self._safe_absent(clean_topic))
        self.states = [SampleState(text=sample.text, role=sample.role) for sample in self.samples]
        await self.test()

    # 회사 문서에 없을 주제 (AI 가 고르지 못했거나 이번 주제와 같으면 정해 둔 것)
    def _safe_absent(self, topic:str)->str:
        absent = self.idea.absent_topic
        return SAFE_ABSENT_TOPIC if absent == "" or absent == topic else absent

    #------------------------------------------------------------------
    # [bong][2026-12-31] 고칠 점으로 단계를 고침 (FR-058) -in : note = '비용은 표로 정리'
    #------------------------------------------------------------------
    async def revise(self, note:str):
        self._need_quick()
        clean = " ".join(note.split())
        if clean == "" or len(clean) > MAX_NOTE_CHARS:
            raise RecipeError(f'고칠 점을 1 ~ {MAX_NOTE_CHARS}자로 적어 주세요')
        if len(find_secret_lines([clean])) > 0:
            raise RecipeError("비밀번호나 키처럼 보이는 글이 있습니다. 지우고 다시 적어 주세요")

        async def fix()->str:
            await self._repair([f'사용자가 이렇게 고쳐 달라고 했음: {clean}'])
            self.states, self.round, self.verdict = [], 0, ""           # 앞 글로 만든 결과물은 이 단계의 것이 아님
            return "review"
        await self._work(stage="writing", doing="고칠 점을 넣는 중", back=self.stage, work=fix)

    #######################################################################################################
    # 2) 답 → 초안과 기준
    #######################################################################################################
    #------------------------------------------------------------------
    # -in : answers = {'headings': '목적, 결과', 'topics': '부산 지사 점검, 대전 교육', 'absent': '남극 기지 방문', 'confirm': 'y'}
    #------------------------------------------------------------------
    async def answer(self, answers:dict):
        self._need("asking")
        asked = [question["id"] for question in self.questions]
        texts = {name: str(answers.get(name, "")).strip()[:MAX_REQUEST_CHARS] for name in asked}
        if len(find_secret_lines("\n".join(texts.values()).split("\n"))) > 0:
            raise RecipeError("비밀번호나 키처럼 보이는 글이 있습니다. 지우고 다시 적어 주세요")
        if "confirm" in asked and texts["confirm"].lower() not in ["y", "yes", "예", "네"]:
            self._reset()
            self.error = "만들지 않았습니다. 채팅에서 그냥 물어보세요"
            self._changed()
            return

        # 1) 항목과 형식
        outline, is_ai = self.outline, False
        if "headings" in asked:
            outline = outline_from_text(self._without_format(texts["headings"]))
            self._check_outline(outline)
            is_ai = outline.names() == [item.name for item in self.idea.items]
        samples = self._make_samples(topics=read_topics(texts["topics"]), absent=texts["absent"])
        extension = ""
        if self.idea.makes_file:
            extension = self._pick_extension(outline=outline, said=self.request + "\n" + texts.get("headings", ""))
        for question in self.questions:
            question["value"] = texts[question["id"]]

        # 2) 초안 쓰기
        self.outline, self.is_ai_outline, self.extension, self.samples = outline, is_ai, extension, samples
        self.said = said_values(self.request, texts.get("headings", ""))
        await self._work(stage="writing", doing="단계를 쓰는 중", back="asking", work=self._write)

    # '목적, 결과. 워드로' 에서 형식을 말한 부분 떼기
    def _without_format(self, text:str)->str:
        parts = [part for part in text.replace("·", ",").replace("\n", ",").split(".")]
        kept = [part for index, part in enumerate(parts) if index == 0 or read_extension(text=part, allowed=DRAFT_EXTENSIONS) == ""]
        return "\n".join(name.strip() for name in ",".join(kept).split(",") if name.strip() != "")

    def _pick_extension(self, outline:Outline | None, said:str)->str:
        allowed = self.config["tools"].get("create", {}).get("extensions", [".md"])
        wanted = read_extension(text=said, allowed=DRAFT_EXTENSIONS)
        if outline is not None and outline.kind == "form":
            if wanted != "" and wanted != outline.extension():
                raise RecipeError(f'양식이 {outline.extension()} 라서 초안도 {outline.extension()} 로만 나옵니다. {wanted} 로 바꿔 만들지 못합니다')
            wanted = outline.extension()
        if wanted != "" and wanted not in allowed:
            raise RecipeError(f'{wanted} 저장이 꺼져 있습니다 (지금 되는 형식: {" ".join(allowed)})')
        return wanted if wanted != "" else allowed[0]

    def _make_samples(self, topics:list, absent:str)->list[Sample]:
        absent_topics = [" ".join(absent.split())] if absent.strip() != "" else []
        is_single = (self.is_quick or self.is_untested_plan) and len(topics) == 1          # [bong][2026-12-31] 간단히 만들기 (FR-053)
        if len(topics) < 2 and not is_single:
            raise RecipeError("시험해 볼 실제 주제를 2개 이상 적어 주세요")
        if len(absent_topics) == 0 and self.is_quick:
            absent_topics = [self._safe_absent(topics[0])]
        if len(absent_topics) == 0:
            raise RecipeError("회사 문서에 없는 주제를 하나 적어 주세요")
        if any(len(topic) > MAX_TOPIC_CHARS for topic in topics + absent_topics):
            raise RecipeError(f'시험 주제는 {MAX_TOPIC_CHARS}자까지입니다')
        if is_single:
            return [Sample(text=topics[0], role="normal"), Sample(text=absent_topics[0], role="absent")]
        samples = [Sample(text=topic, role="normal") for topic in topics[:-1]]
        samples.append(Sample(text=absent_topics[0], role="absent"))
        samples.append(Sample(text=topics[-1], role="final"))
        if len(samples) > self.settings["max_samples"]:
            raise RecipeError(f'시험 주제는 문서에 없는 주제까지 합쳐 {self.settings["max_samples"]}개까지입니다')
        return samples

    async def _write(self)->str:
        tools = ["search_docs", "get_document"] + (["create_document"] if self.idea.makes_file else [])
        draft = Draft(name=self.idea.name, description=self.idea.description, examples=list(self.idea.examples), tools=tools, steps="…")
        check_draft(config=self.config, draft=draft)            # 도구가 꺼져 있으면 쓰기 전에 알림
        draft.steps = ""
        self.draft = draft
        async with self.model_slots:
            draft.steps = await write_steps(model=self._get_model(), request=self.request, draft=draft, outline=self.outline, extension=self.extension,
                                            on_text=self._show_steps)
        self.criteria = make_criteria(tools=tools, outline=self.outline, extension=self.extension, said=self.said)
        self.states = [SampleState(text=sample.text, role=sample.role) for sample in self.samples]
        check_draft(config=self.config, draft=draft)
        return "review"

    def _show_steps(self, text:str):
        self.draft.steps = text
        self._changed()

    #######################################################################################################
    # 3) 고치기 (시험하기 전 · 끝난 뒤)
    #######################################################################################################
    #------------------------------------------------------------------
    # -in : name · steps · tools · items · topics · absent = 고친 것만 (None 이면 그대로)
    #------------------------------------------------------------------
    def edit(self, name:str | None=None, steps:str | None=None, tools:list | None=None, items:list | None=None, topics:list | None=None,
             absent:str | None=None):
        self._need("review", *DONE_STAGES)
        if self.retest_folder != "" and any(value is not None for value in [name, steps, tools]):
            raise WrongStage("있는 레시피를 시험할 때는 레시피를 고치지 않습니다")
        # 1) 모두 맞는지 먼저 보고
        draft = Draft(name=self.draft.name if name is None else name.strip(), description=self.draft.description, examples=list(self.draft.examples),
                      tools=list(self.draft.tools if tools is None else tools), steps=self.draft.steps if steps is None else steps.strip())
        if any(tool not in self.draft.tools for tool in draft.tools):
            raise RecipeError("도구는 뺄 수만 있습니다")
        if self.retest_folder == "":
            check_draft(config=self.config, draft=draft)
        outline = self.outline
        if items is not None and outline is not None and outline.kind == "outline":
            outline = change_items(outline=outline, rows=items)
            self._check_outline(outline)
            if self.retest_folder == "":
                draft.steps = replace_fixed_lines(steps=draft.steps, old=self.outline, new=outline, extension=self.extension)
        samples = self.samples
        if topics is not None or absent is not None:
            old_topics = [sample.text for sample in self.samples if sample.role == "normal"] + [sample.text for sample in self.samples if sample.role == "final"]
            old_absent = next((sample.text for sample in self.samples if sample.role == "absent"), "")
            samples = self._make_samples(topics=read_topics("\n".join(old_topics if topics is None else topics)), absent=old_absent if absent is None else absent)
        criteria = self.criteria
        if outline is not self.outline or draft.tools != self.draft.tools:
            criteria = make_criteria(tools=draft.tools, outline=outline, extension=self.extension if "create_document" in draft.tools else "", said=self.said)

        # 2) 바꿈 => 합격한 글과 달라졌으면 저장할 수 없게 됨 (can_save 가 지문으로 봄)
        if samples is not self.samples:
            self.states = [SampleState(text=sample.text, role=sample.role) for sample in samples]
        self.draft, self.outline, self.samples, self.criteria = draft, outline, samples, criteria
        self.error = ""
        self._changed()

    #######################################################################################################
    # 4) 시험 → 고치기
    #######################################################################################################
    async def test(self):
        self._need("review", *DONE_STAGES)
        if len(self.samples) == 0:                              # [bong][2026-12-31] 간단히 만들고 아직 해 보지 않음
            raise RecipeError("무엇에 대한 문서를 만들어 볼지 주제를 적어 주세요")
        self._check_ready()
        self.round, self.verdict, self.passed_sha, self.opinion, self.changes, self.judged = 0, "", "", "", [], []
        self.used_sec = 0.0
        await self._work(stage="testing", doing="시험을 준비하는 중", back="review", work=self._test_rounds)

    def _check_ready(self):
        if self.retest_folder == "":
            check_draft(config=self.config, draft=self.draft)
            problem = steps_problem(steps=self.draft.steps, criteria=self.criteria)
            if problem != "":
                raise RecipeError(problem)
        try:
            check_plan(criteria=self.criteria, samples=self.samples, tools=self.draft.tools, max_samples=self.settings["max_samples"],
                       can_be_single=self.is_quick or self.retest_folder != "")            # 간단히 만든 레시피를 다시 시험할 때도
        except ValueError as e:
            raise RecipeError(str(e)) from None

    # 지금 초안을 돌릴 Recipe
    def _recipe(self):
        if self.retest_folder != "":
            return find_recipe(config=self.config, name=self.draft.name)
        recipe = self.draft.recipe()
        recipe.is_made = True                           # 고르지 않은 등록 양식은 보이지 않게 (저장한 뒤에도 같음)
        if self.outline is not None and self.outline.kind == "form":
            recipe.form_path, recipe.form_required = self.outline.form_path, self.outline.required_names()
        return recipe

    async def _test_rounds(self)->str:
        locked = criteria_sha(criteria=self.criteria, samples=self.samples)
        form_sha = self._form_sha()
        tools = list(self.draft.tools)
        remove_old_folders(config=self.config, keep_days=self.settings["keep_days"])
        if self.folder == "":
            self.folder = new_trial_folder(self.config)
        max_rounds = 1 if self.retest_folder != "" else self.settings["max_trials"]
        run_no = len(os.listdir(self.folder))
        while True:
            # 1) 표본 모두 돌리기
            self.round += 1
            self.stage = "testing"
            assert criteria_sha(criteria=self.criteria, samples=self.samples) == locked and self.draft.tools == tools, f'criteria changed'
            self.judged = await self._run_all(prefix=f'{run_no + self.round}', is_last=self.round >= max_rounds)
            self.verdict = overall(self.judged)
            if self.verdict == "pass" and len(self.judged) == len(self.samples):
                self.passed_sha, self.passed_plan, self.passed_form = self.draft.sha(), locked, form_sha
                await self._finish_pass()
                return "passed"
            # 2) 고칠 것이 있는지 => 마지막 확인용만 떨어졌으면 그 결과를 고치는 데 쓸 수 없으므로 여기서 끝
            reasons = repair_reasons(self.judged)
            if len(reasons) == 0 or self.round >= max_rounds:
                self._keep_result()
                self.failed_sha = self.draft.sha() if self.verdict == "fail" else ""
                return "failed" if self.verdict == "fail" else "unknown"
            # 3) 단계만 고치기
            await self._repair(reasons)

    #------------------------------------------------------------------
    # 표본을 차례로 => 앞에서 이미 떨어졌고 다시 시험할 수 있으면 마지막 확인용은 아껴 둠
    #------------------------------------------------------------------
    async def _run_all(self, prefix:str, is_last:bool)->list:
        for state in self.states:
            state.state, state.reasons, state.files, state.answer, state.elapsed_sec = "wait", [], [], "", 0.0
        recipe = self._recipe()
        judged:list = []
        for index, sample in enumerate(self.samples):
            has_failed = any(one.verdict == "fail" for one in judged)
            if sample.role == "final" and has_failed and not is_last:
                continue
            state = self.states[index]
            state.state = "run"
            self.doing = f'시험 {self.round}번째 — {sample.text}'
            self._changed()
            one = await self._run_one(recipe=recipe, sample=sample, folder=os.path.join(self.folder, f'r{prefix}s{index + 1}'))
            self._show_result(state=state, one=one)
            judged.append(one)
            self._changed()
        return judged

    async def _run_one(self, recipe, sample:Sample, folder:str):
        run = await self.run(config=self.config, recipe=recipe, sample=sample, folder=folder, notify=lambda text: None, model_slots=self.model_slots)
        self.run_records.append(run)
        return judge_sample(criteria=self.criteria, run=run)

    def _show_result(self, state:SampleState, one):
        state.state, state.reasons, state.files = one.verdict, one.reasons(), one.run.files
        state.answer, state.elapsed_sec = one.run.answer, round(one.run.elapsed_sec, 1)

    async def _repair(self, reasons:list):
        self.stage, self.doing = "fixing", "떨어진 까닭으로 단계를 고치는 중"
        self._changed()
        old = self.draft
        fixed = Draft(name=old.name, description=old.description, examples=list(old.examples), tools=list(old.tools), steps="")
        async with self.model_slots:
            fixed.steps = await repair_steps(model=self._get_model(), draft=old, outline=self.outline, extension=self.extension, reasons=reasons)
        check_draft(config=self.config, draft=fixed)            # 읽을 수 없게 고쳤으면 앞의 초안을 둔 채 멈춤
        self.changes = [line for line in difflib.ndiff(old.steps.split("\n"), fixed.steps.split("\n")) if line.startswith(("+ ", "- "))]
        self.draft = fixed

    async def _finish_pass(self):
        self._keep_result()
        # 참고 의견 => 결과물 글을 보내므로 사내 모델일 때만. 못 받아도 합격은 그대로
        # [bong][2026-12-31] 간단히 만들기는 사람이 문서를 바로 열어 보므로 의견을 기다리지 않음 (US7)
        if self.retest_folder != "" or self.is_quick or not self._is_inside():
            return
        self.doing = "참고 의견을 받는 중"
        self._changed()
        run = next(one.run for one in self.judged if one.run.sample.role == "normal")
        try:
            async with self.model_slots:
                self.opinion = await ask_opinion(model=self._get_model(), request=self.request, topic=run.sample.text, text=run.file_text() or run.answer)
        except Exception:                                       # 의견은 없어도 되는 것
            self.opinion = ""

    # 있는 레시피를 다시 시험한 것이면 결과를 그 폴더에
    def _keep_result(self):
        if self.retest_folder == "":
            return
        save_plan(folder=self.retest_folder, name=self.draft.name, criteria=self.criteria, samples=self.samples, fills_made=self.is_untested_plan)
        save_result(folder=self.retest_folder, result=self._result(recipe_sha=self._recipe().sha))

    def _result(self, recipe_sha:str)->dict:
        return make_result(recipe_sha=recipe_sha, criteria=self.criteria, samples=self.samples, model=self.config["llm"]["model"], verdict=self.verdict,
                           judged=self.judged)

    #######################################################################################################
    # 5) 직접 해 보기 · 저장 · 다시 시험 · 버리기
    #######################################################################################################
    # 내 주제로 한 번 => 참고일 뿐 합격 여부는 그대로 (FR-030)
    async def try_once(self, text:str):
        self._need("review", *DONE_STAGES)
        topic = " ".join(text.split())
        if topic == "" or len(topic) > MAX_TOPIC_CHARS:
            raise RecipeError(f'주제를 1 ~ {MAX_TOPIC_CHARS}자로 적어 주세요')
        self._check_ready()
        if self.folder == "":
            self.folder = new_trial_folder(self.config)
        state = SampleState(text=topic, role="normal", state="run")
        self.tries = (self.tries + [state])[-MAX_TRIES:]
        self.is_trying = True
        self._changed()
        try:
            one = await self._run_one(recipe=self._recipe(), sample=Sample(text=topic, role="normal"),
                                      folder=os.path.join(self.folder, f'try{len(os.listdir(self.folder)) + 1}'))
            self._show_result(state=state, one=one)
        except RecipeError as e:
            state.state, state.reasons = "unknown", [str(e)]
        except Exception as e:
            state.state, state.reasons = "unknown", [f'돌리다가 오류가 났습니다 ({type(e).__name__})']
        finally:
            if state.state == "run":                            # 멈춤
                state.state, state.reasons = "unknown", ["멈췄습니다"]
            self.is_trying = False
            self._changed()

    # 양식 파일의 지문 (양식을 쓰지 않으면 '') => 시험한 뒤 바뀐 양식을 저장하지 않게
    def _form_sha(self)->str:
        if self.outline is None or self.outline.kind != "form":
            return ""
        try:
            with open(self.outline.form_path, "rb") as f:
                return hashlib.sha256(f.read()).hexdigest()
        except OSError as e:
            raise RecipeError(f'양식 파일을 열 수 없습니다 ({e.strerror})') from None

    def can_save(self)->bool:
        if self.is_quick:                               # [bong][2026-12-31] 시험하지 않아도 됨. 떨어진 글 그대로는 안 됨 (FR-057)
            return self.stage in ["review", *DONE_STAGES] and self.draft.sha() != self.failed_sha
        return self.is_tested()

    # 지금 글이 시험에 합격한 글 그대로인지
    def is_tested(self)->bool:
        is_done = self.stage == "passed" and self.retest_folder == ""
        return is_done and self.draft.sha() == self.passed_sha and criteria_sha(criteria=self.criteria, samples=self.samples) == self.passed_plan

    #------------------------------------------------------------------
    # 등록 => 합격한 글과 지금 글이 같을 때만 (단추를 거치지 않은 요청도 여기서 막힘, FR-031)
    # -in : name = 저장할 이름, sha = 사용자가 보고 누른 글의 지문
    #------------------------------------------------------------------
    def save(self, name:str, sha:str)->str:
        self._need(*(["review", *DONE_STAGES] if self.is_quick else ["passed"]))
        if self.is_quick and self.draft.sha() == self.failed_sha:
            raise WrongStage("만들어 본 문서가 기준에 맞지 않았습니다. 고칠 점을 적어 고친 뒤 저장해 주세요")
        if sha != self.draft.sha() or not self.can_save():
            raise WrongStage("시험한 뒤 글이 바뀌었습니다. 다시 시험해 주세요")
        is_tested = self.is_tested()
        if is_tested and self._form_sha() != self.passed_form:
            raise WrongStage("시험한 뒤 양식 파일이 바뀌었습니다. 다시 시험해 주세요")
        named = Draft(name=check_recipe_name(name), description=self.draft.description, examples=list(self.draft.examples), tools=self.draft.tools, steps=self.draft.steps)
        check_draft(config=self.config, draft=named)
        form_path = self.outline.form_path if self.outline is not None and self.outline.kind == "form" else ""
        self.saved_path = save_recipe(config=self.config, draft=named, criteria=self.criteria, samples=self.samples, result=self._result(recipe_sha="") if is_tested else None,
                                      form_path=form_path)
        self.draft = named
        self.stage, self.error = "saved", ""
        self._changed()
        return self.saved_path

    #------------------------------------------------------------------
    # 있는 레시피 다시 시험하기 준비 (US5) => 기준이 남아 있으면 바로 test() 할 수 있고, 없으면 물음부터
    #------------------------------------------------------------------
    def open_saved(self, name:str):
        check_maker_enabled(self.config)
        self._need("idle", "asking", "review", "saved", *DONE_STAGES)
        recipe = find_recipe(config=self.config, name=name)
        recipe = fit_optional_tools(config=self.config, recipe=recipe, is_usable=False)      # [bong][2027-01-01] 시험은 있으면 쓰는 도구 없이 (DA-045 US6)
        if recipe.is_web_form or recipe.is_app_recipe:
            raise RecipeError(f'{recipe.name} 은(는) 화면이나 프로그램을 다루는 레시피라 아직 시험할 수 없습니다')
        check_tools(config=self.config, recipe=recipe)
        outside = [tool for tool in recipe.allowed_tools if tool not in MAKER_TOOLS]
        if len(outside) > 0:
            raise RecipeError(f'{recipe.name} 은(는) 아직 시험할 수 없는 도구를 씁니다: {", ".join(outside)}')
        folder = os.path.dirname(recipe.path)
        plan = load_plan(folder)
        self._reset()
        self.retest_folder = folder
        self.draft = Draft(name=recipe.name, description=recipe.description, examples=list(recipe.examples), tools=recipe.allowed_tools, steps=recipe.steps)
        if plan is not None and len(plan[1]) == 0:      # [bong][2026-12-31] 시험하지 않고 저장한 것 => 주제만 물음
            self.criteria, self.is_untested_plan = plan[0], True
            self.questions = [{"id": "topics", "text": "만들어 볼 실제 주제는? (회사 문서에 있는 것)", "value": ""},
                              {"id": "absent", "text": "회사 문서에 없는 주제 하나는? (지어내지 않는지 보려고)", "value": SAFE_ABSENT_TOPIC}]
            self.stage = "asking"
        elif plan is not None:
            self.criteria, self.samples = plan
            self._check_ready()
            self.states = [SampleState(text=sample.text, role=sample.role) for sample in self.samples]
            self.stage = "review"
        else:
            self.questions = [{"id": "topics", "text": "시험해 볼 실제 주제 2개 이상은? (회사 문서에 있는 것, 쉼표로 나눔)", "value": ""},
                              {"id": "absent", "text": "회사 문서에 없는 주제 하나는? (지어내지 않는지 보려고)", "value": ""}]
            if "create_document" in recipe.allowed_tools:
                self.questions.insert(0, {"id": "headings", "text": "꼭 들어가야 하는 제목은? (없으면 비워 두세요)", "value": ""})
            self.stage = "asking"
        self._changed()

    # 손으로 쓴 레시피의 기준 정하기 (모델을 부르지 않음)
    def answer_saved(self, answers:dict):
        self._need("asking")
        headings = str(answers.get("headings", "")).strip()
        outline = outline_from_text(headings) if headings != "" else None
        samples = self._make_samples(topics=read_topics(str(answers.get("topics", ""))), absent=str(answers.get("absent", "")))
        criteria = self.criteria
        if not self.is_untested_plan:
            criteria = make_criteria(tools=self.draft.tools, outline=outline, extension="", said=said_values(self.draft.description))
        self.outline, self.samples, self.criteria = outline, samples, criteria
        self._check_ready()
        self.states = [SampleState(text=sample.text, role=sample.role) for sample in samples]
        self.stage, self.error = "review", ""
        self._changed()

    def clear(self):
        if self.stage in BUSY_STAGES or self.is_trying:
            raise WrongStage("먼저 멈춰 주세요")
        self._reset()
        self._changed()

    # 결과물의 글 -in : number = files() 의 번호 (1부터) => 경로가 아니라 이번에 만든 파일의 번호만
    def output_files(self)->list:
        return [file for state in self.states + self.tries for file in state.files]

    # 화면 · 터미널이 함께 쓰는 기준 설명 줄
    def criteria_rows(self)->list[dict]:
        fixed_kinds = ["file", "citation", "grounded", "absent_topic", "finished"]
        return [{"kind": criterion.kind, "text": describe(criterion), "fixed": criterion.kind in fixed_kinds} for criterion in self.criteria]
