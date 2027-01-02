#----------------------------------------------------------------------
# 웹 화면의 탭별 대화 · 진행 알림 · 승인 대기 (DA-010)
# - 탭 하나 = 메모리 대화 하나 (서버를 끄면 사라짐, 1단계)
# - 진행 알림 · 승인 요청은 탭마다 따로 이벤트 줄(asyncio.Queue)에 쌓고, 화면은 SSE 로 받아 간다
# - 에이전트는 모든 탭이 하나를 함께 쓴다 => 대화는 session_id 로 나뉘고, 모델 동시 호출은 [llm].concurrency 를 따름
# - 어느 탭의 일인지는 contextvar(CURRENT_TAB)로 안다 => 질문마다 만든 asyncio 작업 안에서만 값이 보임
#----------------------------------------------------------------------

#--------------------------------------------------------------------------------
# 호출 예시
# hub = WebHub(approval_timeout_sec=300, recorder=recorder, connection_of=lambda: '')
# notify = make_routed_notify(fallback=print)     # App(notify=notify) 로 넘김
# hub.agent = app.make_agent(approver=hub.approve)
# tab = hub.new_tab()
# hub.start_ask(tab=tab, question='숙박비 한도는?')
# event = await tab.events.get()                  # {'kind': 'tool_start', 'data': {...}}
#--------------------------------------------------------------------------------
import asyncio
import contextvars
import json
import os
import secrets
import shutil
import time
from typing import Callable

from da_core import PRIVATE_LABELS, SOFT_STOP, SoftStop, AgentResult, PortError, counts_text, current_scope, degraded_text, grade_change_lines, grade_lines, is_degraded_line, is_grade_line, is_hook_line, is_policy_line, is_provenance_line, provenance_lines

from langgraph.checkpoint.memory import InMemorySaver      # [bong][2027-01-02] DA-050

from da_worklog import wants_forget                 # [bong][2027-01-02] DA-052
from da_agent import AnswerStream                   # [bong][2026-12-23] 답변 스트리밍 (DA-019)
from da_agent.attachment import missed_notices, pick_hits          # [bong][2027-01-01] DA-010 FR-039
from da_agent.used_files import missing_file_lines                # [bong][2027-01-01] DA-010 US7
from da_agent.citation import CITATION_PATTERN      # [bong][2027-01-01] DA-010 FR-039

from ..app import is_mpower_connection_changed, next_read_connection
from ..recipe_cli import recipe_line                # [bong][2026-12-24] 레시피 고르기 (DA-013 2단계)
from da_tool_survey import REST_QUESTION, minutes_text      # [bong][2027-01-02] DA-053 US8
from da_tool_document.pptx_extras import TURN_PICTURES      # [bong][2026-12-31] DA-009 US8
from ..recipes import RecipeError, recipe_question
from ..recipes.store import is_mail_recipe, is_work_recipe        # [bong][2027-01-02] DA-050 · DA-052
from .saved_files import SavedFiles               # [bong][2027-01-01] DA-010 FR-026
from .web_form import WebFormTurn                  # [bong][2026-12-25] 화면 레시피 (DA-026 3단계)

__all__ = ["CURRENT_TAB", "MAX_QUESTION_CHARS", "Approval", "WebHub", "WebTab", "answer_data", "make_routed_notify", "progress_kind"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
CURRENT_TAB:contextvars.ContextVar = contextvars.ContextVar("deepagent_web_tab", default=None)    # 지금 돌고 있는 질문의 탭
PICTURE_NOTE = "\n(붙인 그림: {names} — 파워포인트(.pptx)로 저장할 때 알맞은 항목 아래에 한 줄로 ![설명](파일이름) 을 적으면 들어간다. 그림의 내용은 볼 수 없으니 짐작해 설명하지 않는다.)"     # [bong][2026-12-31] DA-009 US8
MAX_QUESTION_CHARS = 4000           # 질문 글자 수 상한 (붙여 넣기 실수로 아주 긴 글이 오는 것 막기)
TOOL_START_MARK = "[도구]"           # guard 가 도구를 부를 때 내는 알림의 앞글자
TOOL_END_MARKS = [" 완료 · ", " 실패 · "]    # guard 가 도구가 끝났을 때 내는 알림 '→ search_docs 완료 · 0.8초'


#----------------------------------------------------------------------
# 진행 알림 함수 만들기 => 질문을 돌리는 중이면 그 탭으로, 아니면 원래 함수(터미널)로
# -in : fallback = 탭 밖에서 온 알림을 보낼 곳 (예: stderr 에 찍는 함수)
# -out: notify:Callable[[str], None] = App(notify=…) 에 넘길 함수
#----------------------------------------------------------------------
def make_routed_notify(fallback:Callable[[str], None])->Callable[[str], None]:
    def notify(text:str):
        tab = CURRENT_TAB.get()
        if tab is None:                                 # 서버 시작 · 블록 만들기 같은 탭 밖 알림
            fallback(text)
            return
        tab.push(kind=progress_kind(text), data={"text": text})
    return notify


#----------------------------------------------------------------------
# 알림 글 → 이벤트 종류
# -in : text = '[도구] search_docs(query=숙박비)' | '       → search_docs 완료 · 0.8초' | '폴더 목록을 확인하는 중…'
# -out: kind:str = 'tool_start' | 'tool_end' | 'grade' (저장할 글의 등급, DA-015) | 'progress'
#----------------------------------------------------------------------
def progress_kind(text:str)->str:
    if is_grade_line(text):                             # [bong][2026-12-23] 접힌 진행 목록이 아니라 바로 보이게 (DA-015)
        return "grade"
    if is_provenance_line(text):                        # [bong][2026-12-25] 이름 · 폴더의 출처 경고도 같은 자리에 (DA-023)
        return "grade"
    if is_hook_line(text):                              # [bong][2026-12-30] 훅이 거부한 호출도 승인 카드가 없어 바로 보임 (DA-037)
        return "grade"
    if is_policy_line(text):                            # [bong][2026-12-29] 정책으로 거부된 저장 (DA-034) => 승인 카드가 없어 바로 보여야 함
        return "grade"
    if is_degraded_line(text):                          # [bong][2026-12-25] 검색 서버에 연결 안 됨
        return "notice"
    stripped = text.strip()
    if stripped.startswith(TOOL_START_MARK):
        return "tool_start"
    if stripped.startswith("→"):
        for mark in TOOL_END_MARKS:
            if mark in stripped:
                return "tool_end"
    return "progress"


#----------------------------------------------------------------------
# [bong][2026-12-29] 답 아래에 그림을 붙일 문서들 (DA-024 FR-025) => 모델이 아니라 프로그램이 답의 근거 번호로 정함. 도면 · 사진인지는 desk 가 가름
# -in : tab = 대화, question = 질문, result = AgentResult
# -out: 문서 번호들 (답에 적힌 차례). 보여 달라는 말인데 번호가 없으면 바로 앞에서 근거로 쓴 것
#----------------------------------------------------------------------
SHOW_WORDS = ["보여", "화면", "미리보기", "그림", "이미지"]


# [bong][2026-12-29] -option : named = 번호 없이 이름만 적힌 문서들 [{'doc_id', 'title'}] (FR-027) => 번호가 적힌 것 뒤에
def picture_docs(tab, question:str, result:AgentResult, named:list[dict]=())->list[str]:
    if result.status == "error":
        return []
    doc_ids = [evidence.doc_id for evidence in result.evidence if evidence.doc_id.startswith("d_")]
    doc_ids.sort(key=lambda doc_id: result.answer.find(doc_id) if doc_id in result.answer else len(result.answer))
    doc_ids = list(dict.fromkeys(doc_ids + [row["doc_id"] for row in named]))
    if len(doc_ids) > 0:
        tab.last_docs = doc_ids
        return doc_ids
    wants_picture = any(word in question for word in SHOW_WORDS)
    return tab.last_docs if wants_picture and len(result.tool_calls) == 0 else []      # 새로 찾았는데 없었으면 앞의 것을 내놓지 않음


#----------------------------------------------------------------------
# [bong][2027-01-02] 낱말로 먼저 찾은 답의 [나머지도 읽기 · 약 17분] (DA-053 US8)
# -out: {'count': 256, 'time': '약 17분', 'question': '나머지도 읽어줘'} | None (읽을 나머지가 없음)
# => 한 질문에서 두 번 찾았으면 마지막 것. 이어 읽기도 마지막 것만 이어 읽음
#----------------------------------------------------------------------
def read_rest(result:AgentResult)->dict | None:
    notes = [tool_call.extraction for tool_call in result.tool_calls if tool_call.ok and tool_call.extraction.get("survey") is True]
    if len(notes) == 0 or notes[-1].get("left", 0) == 0:
        return None
    return {"count": notes[-1]["left"], "time": minutes_text(notes[-1]["left_sec"]), "question": REST_QUESTION}


#----------------------------------------------------------------------
# 답 결과 → 화면에 보낼 값 (AgentResult 일부 그대로)
# -in : result = AgentResult
# -out: data:dict = {'answer', 'evidence': [...], 'citation_ok', 'status', 'error', 'elapsed_sec', …}
#----------------------------------------------------------------------
def answer_data(result:AgentResult)->dict:
    evidence_rows:list = []
    for evidence in result.evidence:
        evidence_rows.append(evidence.model_dump())
    tool_rows:list = []
    for tool_call in result.tool_calls:
        tool_rows.append({"name": tool_call.name, "ok": tool_call.ok, "approval": tool_call.approval})
    return {"answer": result.answer, "evidence": evidence_rows, "citation_ok": result.citation_ok,
            "bad_citations": list(result.bad_citations),
            "content_mismatches": list(result.content_mismatches),      # [bong][2026-12-25] DA-022
            "status": result.status, "error": result.error or "",
            "is_connection_error": result.is_connection_error, "read_rest": read_rest(result), "degraded": [degraded_text(name) for name in result.degraded],      # [bong][2026-12-25] 이름 대신 글로
           
            # [bong][2027-01-01] DA-019 FR-011. 모델 이름이 폴더 경로면 마지막 이름만
            "first_text_sec": result.first_text_sec, "tokens_per_sec": result.tokens_per_sec, "model": os.path.basename(result.model.rstrip("/")),
            "elapsed_sec": result.elapsed_sec, "run_id": result.run_id, "tool_calls": tool_rows}


#######################################################################################################
# 승인 요청 하나
#######################################################################################################
class Approval:

    #------------------------------------------------------------------
    # -in : approval_id = 'a_…', tab = 요청한 탭, tool_name = 'create_document', reason = 승인이 필요한 이유,
    #       args = 도구 인자, timeout_sec = 버튼을 기다릴 시간
    #------------------------------------------------------------------
    def __init__(self, approval_id:str, tab, tool_name:str, reason:str, args:dict, timeout_sec:float):
        self.approval_id = approval_id
        self.tab = tab
        self.tool_name = tool_name
        self.reason = reason
        self.args = args
        self.deadline = time.monotonic() + timeout_sec                  # 이 시각까지 안 누르면 거절
        self.future:asyncio.Future = asyncio.get_running_loop().create_future()    # 결정이 들어오면 True · False · MaskedDraft
        self.mask = None                                                # [bong][2027-01-01] 가리기 제안 MaskOffer (없으면 None, DA-048)
        self.masked:dict[str, object] = {}                              # 화면에 보인 가린 초안들 (번호 → MaskedDraft)

    # 결정 넣기 (이미 정해졌으면 아무것도 안 함) -out: done:bool = 이번에 넣었으면 True
    # [bong][2027-01-01] -in : is_approved = True · False · MaskedDraft(사용자가 보고 승인한 가린 초안, DA-048)
    def decide(self, is_approved)->bool:
        if self.future.done():
            return False
        self.future.set_result(is_approved)
        return True


#######################################################################################################
# 탭 하나의 대화
#######################################################################################################
class WebTab:

    # -in : tab_id = 's_…' (화면이 주소에 넣어 부르는 값)
    def __init__(self, tab_id:str):
        self.tab_id = tab_id
        self.mail_session_id:str = ""                   # [bong][2027-01-02] 메일 레시피의 대화 id (DA-050)
        self.work_session_id:str = ""                   # [bong][2027-01-02] 장부 레시피의 대화 id (DA-052)
        self.agent_session_id:str = ""                  # 에이전트 대화 id (첫 답에서 정해짐)
        self.mail_card_id = None                        # [bong][2027-01-02] 이 대화에서 마지막으로 읽은 메일의 카드 번호
        self.read_connection:str = ""                   # 이 대화에서 문서중앙화 글을 읽은 연결 ('' 이면 안 읽음)
        self.events:asyncio.Queue = asyncio.Queue()     # 화면으로 보낼 이벤트 줄
        self.run_task:asyncio.Task | None = None        # 지금 답하는 중인 질문
        self.soft_stop = SoftStop()                     # [bong][2027-01-02] [멈춤] 을 도는 도구에만 알리는 신호 (DA-053)
        self.pending:dict[str, Approval] = {}           # 버튼을 기다리는 승인 요청
        self.pieces:dict[tuple, list] = {}              # [bong][2027-01-01] (답 번호, doc_id) → 그 답이 본 조각들 (FR-024)
        self.drafts:dict[str, dict] = {}                # [bong][2027-01-01] 승인 id → 저장할 글에 적힌 근거들 {'known', 'hits'} (FR-039)
        self.saved:list[dict] = []                      # [bong][2027-01-01] 이 탭에서 저장한 파일들 => 화면은 차례 번호로만 부름 (FR-026)
        self.evidence:dict[str, dict] = {}              # 이 탭의 답에 나온 근거 (doc_id → 값) => 근거 보기는 이 안에서만
        self.attached:dict = {}                         # [bong][2026-12-31] 이 대화에 붙인 파일들 (f_… → Attachment, DA-010 US4)
        self.last_docs:list[str] = []                   # [bong][2026-12-29] 바로 앞 답이 근거로 쓴 색인 문서들 (DA-024 FR-025)
        self.form:WebFormTurn | None = None             # [bong][2026-12-25] 지금 묻거나 채우는 화면 레시피 (DA-026)
        self.event_number = 0                           # 이벤트 번호 (화면에서 차례 확인용)
        self.work_ids:list[int] = []                    # [bong][2027-01-02] 이 대화에서 장부에 적은 일들 => '이번 대화는 기억하지 마' 때 지움 (DA-052)
        self.is_forgotten = False                       # 이 대화는 장부에 적지 않음

    # 이벤트 하나 쌓기 -in : kind = 'tool_start' 등, data = 보낼 값
    def push(self, kind:str, data:dict):
        self.event_number += 1
        self.events.put_nowait({"id": self.event_number, "kind": kind, "data": data})

    # 지금 답하는 중인지
    def is_busy(self)->bool:
        return self.run_task is not None and not self.run_task.done()


#######################################################################################################
# 탭들을 묶어 관리
#######################################################################################################
class WebHub:

    #------------------------------------------------------------------
    # 클래스 초기화
    # -in : approval_timeout_sec = 승인 버튼을 기다릴 시간 (예: 300)
    # -in : recorder = JsonlRecorder (CLI 와 같은 실행 기록, FR-005)
    # -in : connection_of = 지금 문서중앙화 연결 값을 돌려주는 함수 (없으면 '')
    #------------------------------------------------------------------
    # [bong][2026-12-23] -option : stream_answer = True 면 답을 만들어지는 대로 보냄 (default=False, DA-019)
    def __init__(self, approval_timeout_sec:float, recorder, connection_of:Callable[[], str], stream_answer:bool=False):
        assert approval_timeout_sec > 0, f'approval_timeout_sec is wrong'
        self.approval_timeout_sec = approval_timeout_sec
        self.recorder = recorder
        self.connection_of = connection_of
        self.stream_answer = stream_answer
        self.agent = None                               # DocAgent — approver=self.approve 로 만든 뒤 넣는다
        self.find_named = None                          # [bong][2026-12-29] 답 글 → 이름이 적힌 도면 · 동영상들 (MediaDesk.named_in, DA-024 FR-027). None 이면 안 찾음
        self.note_desk = None                           # [bong][2027-01-01] NoteDesk — 긴 녹음을 끝까지 읽기 (DA-047). 꺼져 있으면 None
        self.recipes = None                             # [bong][2026-12-24] WebRecipes — agent 를 만든 뒤 넣는다 (None 이면 레시피 없음, DA-013)
        self.mail_memory = InMemorySaver()              # [bong][2027-01-02] 메일 레시피의 대화 => 보통 대화와 섞지 않고 메모리에만 (DA-050 FR-013)
        self.worklog = None                             # [bong][2027-01-02] WorkLog — 한 일을 본인만 보는 장부에 (DA-052). None 이면 적지 않음
        self.on_busy = None                             # [bong][2027-01-02] 답하는 중인지 알릴 함수 (bool) — 살피기가 비켜 줌
        self.find_mail = None                           # [bong][2027-01-02] 카드 번호 → 메일을 여는 주소
        self.saved_files = SavedFiles()                 # [bong][2027-01-01] 저장한 문서 열기 · 미리보기 (FR-026). 파서는 만든 뒤 넣는다
        self.tabs:dict[str, WebTab] = {}
        self.approvals:dict[str, Approval] = {}         # 승인 id → 요청 (끝난 것은 지움)
        self.forms:list[WebFormTurn] = []               # [bong][2026-12-25] 돌고 있거나 크롬 창이 아직 열린 화면 레시피 (DA-026)
        self.closing = False                            # 서버를 끄는 중 => 화면 연결(SSE)을 바로 닫음

    # 새 탭 대화 -out: WebTab
    def new_tab(self)->WebTab:
        tab_id = "s_" + secrets.token_hex(8)
        tab = WebTab(tab_id=tab_id)
        self.tabs[tab_id] = tab
        return tab

    #------------------------------------------------------------------
    # [bong][2026-12-23] 탭 대화 버리기 (DA-019 [새 대화] 버튼) => 답하던 질문은 멈추고, 메모리에 남은 대화도 지움
    #------------------------------------------------------------------
    async def drop_tab(self, tab:WebTab):
        self.tabs.pop(tab.tab_id, None)
        if self.stop(tab):
            await asyncio.gather(tab.run_task, return_exceptions=True)      # 다 멈춘 뒤에 지워야 기록이 다시 생기지 않음
        if tab.agent_session_id != "":
            self.agent.forget(tab.agent_session_id)
        if tab.mail_session_id != "":                   # [bong][2027-01-02] DA-050
            self.mail_memory.delete_thread(tab.mail_session_id)
        if tab.work_session_id != "":
            self.mail_memory.delete_thread(tab.work_session_id)

    #------------------------------------------------------------------
    # 질문 시작 (답을 기다리지 않고 바로 돌아옴 => 결과는 이벤트로)
    # -in : tab = WebTab, question = '숙박비 한도는?'
    # [bong][2026-12-24] -option : recipe_name = '규정근거확인' 이면 이번 한 번만 그 레시피로. question 은 덧붙일 말 ('' 도 됨, DA-013)
    # -out: (run_id:str, error:str) = 시작했으면 ('r_…', ''), 못 했으면 ('', 이유)
    #------------------------------------------------------------------
    # [bong][2026-12-31] -option : files = 질문에 붙인 파일들 [Attachment] (DA-010 US4). [bong][2027-01-01] 여럿 (US6)
    # [bong][2026-12-31] -option : template = (구성, 임시 폴더) 이면 이번에만 그 템플릿으로. 폴더는 끝나면 지움 (DA-044 US8)
    # [bong][2026-12-31] -option : pictures = 붙인 그림 {'로고.png': 임시 파일 경로} (DA-009 US8)
    # [bong][2027-01-01] -option : full_question = 모델에는 이 글을 보냄. 화면 · 실행 기록에는 question 만 남음 (DA-045 [다시 그리기])
    def start_ask(self, tab:WebTab, question:str, recipe_name:str="", template:tuple | None=None, files:list | None=None, pictures:dict | None=None, full_question:str="")->tuple[str, str]:
        question = question.strip()
        if question == "" and recipe_name == "":
            return "", "질문이 비어 있습니다"
        if len(question) > MAX_QUESTION_CHARS:
            return "", f'질문이 너무 깁니다 ({MAX_QUESTION_CHARS}자까지)'
        if question.startswith("/"):                    # 문서중앙화 연결 · 색인 명령은 터미널 chat 에서만 (1단계)
            return "", "'/' 로 시작하는 명령은 터미널의 deepagent chat 에서 써 주세요"
        if tab.is_busy():
            return "", "앞 질문에 답하는 중입니다. 끝나거나 멈춘 뒤 물어 주세요"
        recipe, agent = None, self.agent
        if recipe_name != "":
            if self.recipes is None:
                return "", "이 화면에서는 레시피를 쓸 수 없습니다"
            try:
                recipe, agent = self.recipes.open(recipe_name, outline=None if template is None else template[0])
            except RecipeError as e:
                return "", str(e)
        is_agentless = recipe is not None and (recipe.is_web_form or recipe.is_app_recipe)
        if (files or pictures) and is_agentless:     # [bong][2026-12-31] 모델에 묻는 길이 아님 (DA-010 US4)
            return "", "이 레시피에는 파일을 붙일 수 없습니다"
        is_mail = recipe is not None and is_mail_recipe(recipe)           # [bong][2027-01-02] DA-050
        if is_mail and (files or pictures or template is not None):
            return "", "메일 레시피에는 파일이나 템플릿을 붙일 수 없습니다. 첨부를 뺀 뒤 다시 보내 주세요"
        if recipe is not None and is_work_recipe(recipe) and (files or pictures or template is not None):         # [bong][2027-01-02] DA-052
            return "", "한 일을 찾는 레시피에는 파일이나 템플릿을 붙일 수 없습니다. 첨부를 뺀 뒤 다시 보내 주세요"
        run_id = "r_" + secrets.token_hex(6)
        if recipe is not None and (recipe.is_web_form or recipe.is_app_recipe):   # [bong][2026-12-25] 에이전트 · 대화 저장소를 거치지 않음 (DA-026)
            tab.run_task = asyncio.create_task(self._run_web_form(tab=tab, text=question, run_id=run_id, recipe=recipe))
            return run_id, ""
        tab.run_task = asyncio.create_task(self._run(tab=tab, question=question, run_id=run_id, agent=agent, recipe=recipe, files=files, pictures=pictures, full_question=full_question))
        if self.on_busy is not None:                    # [bong][2027-01-02] DA-050
            self.on_busy(True)
            tab.run_task.add_done_callback(lambda _: self.on_busy(any(other.is_busy() for other in self.tabs.values())))
        if template is not None:
            tab.run_task.add_done_callback(lambda _: shutil.rmtree(template[1], ignore_errors=True))        # 멈춰도 지워지게
        return run_id, ""

    #------------------------------------------------------------------
    # 질문 하나 돌리기 (탭마다 따로 만든 asyncio 작업 안)
    # [bong][2026-12-24] -in : agent = 답할 에이전트, recipe = 레시피로 돌리면 Recipe (아니면 None)
    #------------------------------------------------------------------
    async def _run(self, tab:WebTab, question:str, run_id:str, agent, recipe=None, files:list | None=None, pictures:dict | None=None, full_question:str=""):
        CURRENT_TAB.set(tab)                            # 이 작업 안의 알림 · 승인은 이 탭으로 (다른 탭에는 안 보임)
        SOFT_STOP.set(tab.soft_stop)                    # [bong][2027-01-02] DA-053
        # 1) 문서중앙화 연결이 바뀌었으면 대화를 새로 (CLI chat 과 같은 규칙)
        connection = self.connection_of()
        if is_mpower_connection_changed(read_connection=tab.read_connection, connection=connection):
            self.agent.forget(tab.agent_session_id)
            tab.agent_session_id = ""
            tab.read_connection = ""
            tab.evidence.clear()
            tab.pieces.clear()
            tab.drafts.clear()
            tab.last_docs = []
            tab.push(kind="progress", data={"text": "문서중앙화 연결이 바뀌어, 읽은 글이 남지 않게 대화를 새로 시작합니다."})

        is_mail = recipe is not None and is_mail_recipe(recipe)           # [bong][2027-01-02] DA-050
        if wants_forget(question):                      # [bong][2027-01-02] '이번 대화는 기억하지 마' (DA-052 T014)
            self.forget_work(tab)
        is_work = recipe is not None and is_work_recipe(recipe)           # [bong][2027-01-02] 장부의 글도 보통 대화에 섞지 않음 (DA-052)
        own_session_id = tab.mail_session_id if is_mail else tab.work_session_id if is_work else tab.agent_session_id

        # 2) 묻기
        start:dict = {"run": run_id, "question": question}
        options:dict = {"question": question}
        used_recipe:dict = {}                           # 실행 기록에 더 적을 것
        if full_question != "":                         # [bong][2027-01-01] DA-045 US3
            options = {"question": full_question, "topic": question}
        if recipe is not None:                          # [bong][2026-12-24] 터미널의 recipe run 과 같은 말 · 같은 기록 (DA-013)
            start["recipe"] = recipe.name
            options = {"question": recipe_question(recipe=recipe, extra=question), "topic": question}
            used_recipe["recipe"] = {"name": recipe.name, "sha": recipe.sha}
            if recipe.template_name != "":              # [bong][2026-12-31] 파일 이름은 남기지 않고 붙였다는 것만 (DA-044 US8)
                used_recipe["recipe"]["template"] = "design" if len(recipe.design) > 0 else "form" if recipe.form_path != "" else "outline"
        if files:                                       # [bong][2026-12-31] DA-010 US4
            options["attachments"] = files
            tab.attached.update({attachment.file_id: attachment for attachment in files})
        # [bong][2026-12-31] 붙인 그림 => 저장 도구가 이 이름들만 찾음. 모델에는 이름만 알림 (그림 속은 보지 않음, DA-009 US8)
        TURN_PICTURES.set(dict(pictures or {}))
        if pictures:
            options.setdefault("topic", question)
            options["question"] += PICTURE_NOTE.format(names=" · ".join(pictures))
        tab.push(kind="start", data=start)
        if recipe is not None:
            template_lines = [f'템플릿: {recipe.template_name}'] if recipe.template_name != "" else []
            if files:                                   # [bong][2027-01-01] 템플릿과 함께 붙였는지 보이게 (DA-010 FR-029)
                template_lines.append(f'첨부: {", ".join(attachment.name for attachment in files)}')
            for text in [recipe_line(recipe)] + template_lines + [f'[주의] {notice}' for notice in recipe.notices]:
                tab.push(kind="progress", data={"text": text})
        if self.stream_answer:                          # [bong][2026-12-23] 'answer_delta' = 이어 쓸 글, 'answer_reset' = 보인 글 버리기 (DA-019)
            options["stream"] = AnswerStream(emit=lambda kind, text: tab.push(kind=f'answer_{kind}', data={"text": text}),
                                             on_work=lambda name, chars: tab.push(kind="writing", data={"tool": name, "chars": chars}))      # [bong][2027-01-01] FR-027
        try:
            unread = ""
            if files and self.note_desk is not None:    # [bong][2027-01-01] 긴 녹음은 묻기 전에 끝까지 읽어 둠 (DA-047)
                try:
                    options["attachments"] = await self.note_desk.prepare(files=files, question=question, has_recipe=recipe is not None,
                                                                          notify=lambda text: tab.push(kind="progress", data={"text": text}))
                except PortError as e:
                    unread = e.message
            if unread != "":                            # 반쪽만 읽고 온전한 회의록처럼 쓰지 않게 여기서 그만둠
                result = AgentResult(session_id=tab.agent_session_id, run_id=run_id, status="error", error=unread)
            else:
                result = await agent.ask(session_id=own_session_id, **options)
        except asyncio.CancelledError:                  # [멈춤] => 이 질문만 멈춤 (CLI Ctrl+C 와 같음)
            tab.read_connection = next_read_connection(read_connection=tab.read_connection, connection=connection,
                                                       tool_names=[], stopped=True)
            self._note_work(tab, lambda worklog: worklog.note_stopped(request=question, recipe=recipe))         # [bong][2027-01-02] DA-052
            tab.push(kind="stopped", data={"run": run_id, "text": "이 질문을 멈췄습니다"})
            return

        # 3) 결과 반영 · 기록 · 화면으로
        # [bong][2027-01-02] 장부 (DA-052) => 저장한 파일을 열어 [확인 필요]를 세므로 다른 스레드에서. 적지 못해도 답은 그대로 보임
        await asyncio.to_thread(self._note_work, tab, lambda worklog: worklog.note_result(request=question, result=result, recipe=recipe))
        if is_mail:                                     # [bong][2027-01-02] 메일 대화는 여기서 끝 : 근거 · 그림 · 문서중앙화와 상관없음 (DA-050)
            self._finish_mail(tab=tab, result=result, run_id=run_id, used_recipe=used_recipe)
            return
        if is_work:
            tab.work_session_id = result.session_id
        else:
            tab.agent_session_id = result.session_id
        tool_names = [tool_call.name for tool_call in result.tool_calls]      # 이번에 부른 도구 이름들
        tab.read_connection = next_read_connection(read_connection=tab.read_connection, connection=connection,
                                                   tool_names=tool_names)
        # [bong][2026-12-27] 같은 동영상을 찾기도 하고 보기도 하므로, 이번 답의 근거에서 본 시간을 모두 모음 (DA-030)
        for piece in result.cited_pieces:               # [bong][2027-01-01] 같은 문서라도 답마다 본 조각이 다름 (FR-024)
            tab.pieces.setdefault((run_id, piece["doc_id"]), []).append(piece)
        looked_by_doc:dict = {}
        for evidence in result.evidence:
            before = tab.evidence.get(evidence.doc_id, {})
            tab.evidence[evidence.doc_id] = evidence.model_dump()
            if evidence.found_ms is None and "found_ms" in before:         # [bong][2026-12-29] 시간 없는 근거가 뒤에 와도 찾은 시간은 남김 (FR-027)
                tab.evidence[evidence.doc_id]["found_ms"] = before["found_ms"]
            looked_by_doc.setdefault(evidence.doc_id, set()).update(evidence.looked_ms)
        for doc_id, looked_ms in looked_by_doc.items():
            if len(looked_ms) > 0:
                tab.evidence[doc_id]["looked_ms"] = sorted(looked_ms)
        try:
            self.recorder.write(question=question, result=result, **used_recipe)
        except OSError as e:                            # 기록을 못 남겨도 답은 보여 줌 (알리기만)
            tab.push(kind="progress", data={"text": f'[주의] 실행 기록을 남기지 못했습니다: {e}'})
        data = answer_data(result)
        data["run"] = run_id
        data["saved_files"] = self.saved_files.remember(tab=tab, saved=result.saved_files)      # [bong][2027-01-01] FR-026
        # [bong][2026-12-29] 답 아래에 붙일 미리보기 (DA-024 FR-025 · FR-027)
        named:list = []
        if self.find_named is not None and result.status != "error":
            try:
                named = await self.find_named(result.answer)
            except Exception as e:                      # 그림을 못 붙여도 답은 보여 줌
                tab.push(kind="progress", data={"text": f'[주의] 미리보기를 찾지 못했습니다: {type(e).__name__}'})
        for row in named:                               # 그림 아래의 이름을 누르면 근거 칸이 열리게
            tab.evidence.setdefault(row["doc_id"], {"doc_id": row["doc_id"], "title": row["title"], "section_path": "", "page": None})
        data["picture_docs"] = picture_docs(tab=tab, question=question, result=result, named=named)
        data["picture_times"] = {doc_id: tab.evidence.get(doc_id, {}).get("found_ms") for doc_id in data["picture_docs"]}
        if result.status == "error":
            tab.push(kind="failed", data=data)          # 'error' 는 브라우저 EventSource 의 연결 오류 이름이라 피함
        else:
            tab.push(kind="answer", data=data)

    #------------------------------------------------------------------
    # [bong][2027-01-02] 장부에 적기 (DA-052) -in : note = 장부(WorkLog)를 받아 적고 번호를 돌려주는 함수
    #------------------------------------------------------------------
    def _note_work(self, tab:WebTab, note):
        if self.worklog is None or tab.is_forgotten:
            return
        work_id = note(self.worklog)
        if work_id is not None:
            tab.work_ids.append(work_id)
        if tab.is_forgotten:                            # 적는 사이에 [기억 안 함]을 누름
            self.forget_work(tab)

    # 이번 대화는 기억하지 않기 => 이미 적은 것도 지움 -out: 장부를 쓰는 중이었는지
    def forget_work(self, tab:WebTab)->bool:
        if self.worklog is None or not self.worklog.is_on():
            return False
        is_first = not tab.is_forgotten
        tab.is_forgotten = True
        self.worklog.forget(tab.work_ids)
        tab.work_ids.clear()
        if is_first:
            tab.push(kind="progress", data={"text": "이 대화에서 한 일은 [한 일] 목록에 적지 않습니다. 이미 적은 것은 지웠습니다."})
        return True

    #------------------------------------------------------------------
    # [bong][2027-01-02] 메일 레시피의 답 (DA-050) => 글을 남기는 설정이어도 기록에는 수와 시간만
    #------------------------------------------------------------------
    def _finish_mail(self, tab:WebTab, result:AgentResult, run_id:str, used_recipe:dict):
        tab.mail_session_id = result.session_id
        try:
            self.recorder.write(question="", result=result, is_private=True, **used_recipe)
        except OSError as e:
            tab.push(kind="progress", data={"text": f'[주의] 실행 기록을 남기지 못했습니다: {e}'})
        read_ids = [tool_call.args.get("card_id") for tool_call in result.tool_calls if tool_call.name == "read_mail" and tool_call.ok]
        link = ""
        if len(read_ids) > 0 and self.find_mail is not None:
            tab.mail_card_id = read_ids[-1]
        if self.find_mail is not None and tab.mail_card_id is not None:
            link = self.find_mail(tab.mail_card_id)
        data = {**answer_data(result), "run": run_id, "saved_files": [], "picture_docs": [], "picture_times": {},
                "mail": {"recipe": used_recipe["recipe"]["name"], "link": link, "is_draft": tab.mail_card_id is not None and result.status != "error"}}
        tab.push(kind="failed" if result.status == "error" else "answer", data=data)

    #------------------------------------------------------------------
    # [bong][2026-12-27] 프로그램 레시피도 이 길로 돎 (DA-029) => 단계를 마치면 바로 끝남
    # [bong][2026-12-25] 화면 레시피 하나 돌리기 (DA-026 3단계) => 넘기면 이 차례는 끝나고, 크롬 창은 사용자가 닫을 때까지 남음
    #------------------------------------------------------------------
    async def _run_web_form(self, tab:WebTab, text:str, run_id:str, recipe):
        form = WebFormTurn(tab=tab, config=self.recipes.config, recipe=recipe, recorder=self.recorder, timeout_sec=self.approval_timeout_sec)
        form.note_work = lambda **values: self._note_work(tab, lambda worklog: worklog.note_screen(**values, source="web"))        # [bong][2027-01-02] DA-052
        self.forms = [old for old in self.forms if old.is_alive()] + [form]
        tab.form = form
        tab.push(kind="start", data={"run": run_id, "question": text, "recipe": recipe.name, "is_web_form": recipe.is_web_form, "is_app_recipe": recipe.is_app_recipe})
        form.start(text=text)
        try:
            await form.wait_turn()
        except asyncio.CancelledError:                  # [멈춤] · 새 대화 · 서버 끄기
            form.stop()
            text = "화면 레시피를 멈췄습니다. 열린 브라우저 창도 닫습니다"
            if recipe.is_app_recipe:                    # [bong][2026-12-27] 프로그램은 닫지 않음 (DA-029)
                text = "프로그램 레시피를 멈췄습니다. 프로그램은 그대로 둡니다"
            tab.push(kind="stopped", data={"run": run_id, "text": text})
        finally:
            tab.form = None

    # 화면 레시피의 물음에 답하기 -out: 'ok' | 'gone' | 'bad'
    def answer_form(self, tab:WebTab, question_id:str, answer)->str:
        if tab.form is None:
            return "gone"
        return tab.form.answer(question_id=question_id, answer=answer)

    #------------------------------------------------------------------
    # [bong][2027-01-02] [멈춤] 을 누름 (DA-053 FR-010)
    # => 문서를 훑는 중이면 훑기만 멈추고 그때까지의 결과로 답함. 한 번 더 누르면 질문을 통째로 멈춤
    #------------------------------------------------------------------
    def press_stop(self, tab:WebTab)->bool:
        if tab.is_busy() and tab.soft_stop.request():
            tab.push(kind="progress", data={"text": "[멈춤] 지금까지 찾은 것을 정리하는 중…"})
            return True
        return self.stop(tab)

    # 지금 질문 멈추기 -out: stopped:bool = 멈출 것이 있었으면 True
    def stop(self, tab:WebTab)->bool:
        if not tab.is_busy():
            return False
        tab.run_task.cancel()
        return True

    #------------------------------------------------------------------
    # 에이전트에 넘길 승인 함수 (코루틴) => 화면에 승인 카드를 띄우고 버튼을 기다림
    # -in : tool_name = 'create_document', args = 도구 인자, reason = 승인이 필요한 이유
    # -out: is_approved:bool = [승인]이면 True. 거절 · 시간 초과 · 탭 끊김 · 탭 밖 호출은 False (FR-004)
    #------------------------------------------------------------------
    # [bong][2026-12-23] -option : note = 저장할 글의 예상 등급 (GradeNote | None, DA-015)
    # [bong][2026-12-25] -option : provenance = 저장할 이름의 출처 (ProvenanceNote | None, DA-023)
    # [bong][2027-01-01] -option : mask = 개인정보 가리기 제안 (MaskOffer | None, DA-048) => 가린 글로 승인하면 True 대신 MaskedDraft 를 돌려줌
    async def approve(self, tool_name:str, args:dict, reason:str, note=None, provenance=None, mask=None):
        tab = CURRENT_TAB.get()
        if tab is None:                                 # 어느 화면에서 물을지 모름 => 거절
            return False
        approval_id = "a_" + secrets.token_hex(8)
        approval = Approval(approval_id=approval_id, tab=tab, tool_name=tool_name, reason=reason,
                            args=_plain_args(args), timeout_sec=self.approval_timeout_sec)
        self.approvals[approval_id] = approval
        draft = _draft_evidence(tab=tab, args=args)     # [bong][2027-01-01] 저장할 글의 근거 번호를 눌러 볼 수 있게 (FR-039)
        if len(draft["known"]) > 0:
            tab.drafts[approval_id] = draft
        tab.pending[approval_id] = approval
        data = {"id": approval_id, "tool": tool_name, "reason": reason, "args": approval.args,
                "timeout_sec": self.approval_timeout_sec}
        if note is not None:
            data["grade"] = {"grade": note.grade, "warn": note.warn, "lines": grade_lines(note)}
        warning_lines = provenance_lines(note=provenance, args=args)
        warning_lines += missed_notices(current_scope().attachments)        # [bong][2027-01-01] 녹음에서 읽지 못한 시간대 (DA-047 FR-013)
        warning_lines += missing_file_lines(scope=current_scope(), args=args)      # [bong][2027-01-01] 붙였는데 글에 없는 파일 (DA-010 US7)
        if len(warning_lines) > 0:                      # 알릴 것이 있을 때만 칸이 생김
            data["provenance"] = {"lines": warning_lines}
        format_notice = current_scope().format_notices.get(str(args.get("file_name") or ""), "") if tool_name == "create_document" else ""
        if format_notice != "":                         # [bong][2027-01-02] 부탁한 형식으로 저장하지 못함 => 팝업 (DA-009 US19)
            data["popup"] = {"title": "저장 형식을 바꿉니다", "text": format_notice}
        if mask is not None:                            # [bong][2027-01-01] DA-048
            approval.mask = mask
            types = [{"type": name, "label": PRIVATE_LABELS[name], "count": number,
                      "values": [{"value": value, "count": times} for value, times in mask.values.get(name, {}).items()]}      # [bong][2027-01-02] 무엇이 잡혔는지 (FR-011)
                     for name, number in mask.counts.items()]
            data["mask"] = {"types": types, "text": counts_text(mask.counts)}
        tab.push(kind="approval", data=data)
        try:
            return await asyncio.wait_for(asyncio.shield(approval.future), timeout=self.approval_timeout_sec)
        except TimeoutError:
            approval.decide(False)
            tab.push(kind="approval_closed", data={"id": approval_id, "decision": "timeout",
                                                   "text": "시간 안에 누르지 않아 거절했습니다"})
            return False
        except asyncio.CancelledError:                  # 기다리는 중에 [멈춤] => 카드를 닫고 멈춤을 그대로 올려 보냄
            approval.decide(False)
            tab.push(kind="approval_closed", data={"id": approval_id, "decision": "reject",
                                                   "text": "질문을 멈춰 거절했습니다"})
            raise
        finally:
            self.approvals.pop(approval_id, None)
            tab.pending.pop(approval_id, None)

    #------------------------------------------------------------------
    # 버튼 결정 넣기
    # -in : approval_id = 'a_…', decision = 'approve' | 'reject'
    # -out: state:str = 'ok' | 'gone'(없거나 이미 끝남) | 'bad'(decision 이 이상함)
    #------------------------------------------------------------------
    # [bong][2027-01-01] decision = 'approve_masked' 이면 mask_id 의 가린 초안으로 승인 (DA-048)
    def decide(self, approval_id:str, decision:str, mask_id:str="")->str:
        if decision not in ["approve", "approve_masked", "reject"]:
            return "bad"
        approval = self.approvals.get(approval_id)
        if approval is None:
            return "gone"
        is_approved = decision == "approve"
        if decision == "approve_masked":                # 화면이 보낸 글이 아니라 서버가 만들어 보여 준 초안만 (FR-007)
            is_approved = approval.masked.get(mask_id)
            if is_approved is None:
                return "bad"
        if not approval.decide(is_approved):
            return "gone"
        approval.tab.push(kind="approval_closed", data={"id": approval_id, "decision": decision})
        return "ok"

    #------------------------------------------------------------------
    # [bong][2027-01-01] 개인정보를 가린 초안 만들기 (DA-048) => 등급을 다시 검사하므로 잠깐 걸림
    # -in : approval_id = 'a_…', types = 가릴 종류들 ['phone'] (None 이면 모두)
    # -out: (보낼 값:dict, 상태:str = 'ok' | 'gone'(끝난 요청이거나 가릴 것이 없던 요청) | 'empty'(고른 종류로 가릴 것이 없음))
    #------------------------------------------------------------------
    async def make_masked(self, approval_id:str, types:list | None)->tuple[dict, str]:
        approval = self.approvals.get(approval_id)
        if approval is None or approval.mask is None:
            return {}, "gone"
        draft = await approval.mask.make(types=types)
        if draft is None:
            return {}, "empty"
        if approval.future.done():                      # 검사하는 사이에 거절 · 시간 초과
            return {}, "gone"
        mask_id = "m_" + secrets.token_hex(8)
        # 체크를 빨리 바꾸면 여러 개를 함께 만들고 끝나는 차례도 뒤바뀜 => 모두 두고, 화면이 보이는 것의 번호로 고름
        approval.masked[mask_id] = draft
        change, text, grade_line = grade_change_lines(before=draft.before, after=draft.after)
        return {"id": mask_id, "args": _plain_args(draft.args), "marks": draft.marks, "counts": counts_text(draft.counts),
                "before": draft.before, "after": draft.after.grade, "change": change, "text": text, "grade_line": grade_line,
                "review_arg": approval.mask.spec.review_arg}, "ok"      # [bong][2027-01-02] 저장할 글이 든 칸 (문서는 content, 음성은 script)

    # 서버를 끔 (Ctrl+C) => 답하던 질문은 멈추고, 화면 연결은 닫게 표시
    # => 열린 SSE 가 남아 있으면 uvicorn 이 끝내기를 기다리다 오류 글을 남김
    def close(self):
        self.closing = True
        for tab in self.tabs.values():
            self.stop(tab)
        for form in self.forms:                         # [bong][2026-12-25] 이미 넘긴 것도 => 크롬을 닫고 임시 프로필을 지움
            form.stop()

    # 화면 연결이 끊김 => 기다리던 승인은 거절 (FR-004)
    def on_disconnect(self, tab:WebTab):
        self._reject_pending(tab=tab, text="화면 연결이 끊겨 거절했습니다")
        if tab.form is not None:                        # [bong][2026-12-25] 묻는 중이었으면 그만둠 (DA-026)
            tab.form.on_disconnect()

    # 탭에 남은 승인 요청을 모두 거절로 닫기
    def _reject_pending(self, tab:WebTab, text:str="거절했습니다"):
        for approval_id, approval in list(tab.pending.items()):
            if approval.decide(False):
                tab.push(kind="approval_closed", data={"id": approval_id, "decision": "reject", "text": text})


#----------------------------------------------------------------------
# [bong][2027-01-01] 저장할 글에 적힌 근거 번호 가운데 이 대화에서 실제로 본 문서들 (FR-039)
# => 답이 나오기 전이라 tab.evidence 에는 아직 없음. 모델이 지어낸 번호는 여기서 빠짐
# -in : args = 도구 인자 {'content': '… [f_…]'}
# -out: {'known': {doc_id: 근거 값}, 'hits': 그 문서들에서 찾은 조각들}
#----------------------------------------------------------------------
def _draft_evidence(tab:WebTab, args:dict)->dict:
    text = "\n".join(value for value in args.values() if isinstance(value, str))
    cited = set(CITATION_PATTERN.findall(text))
    scope = current_scope()
    known = {doc_id: value for doc_id, value in tab.evidence.items() if doc_id in cited}
    for evidence in scope.evidence:
        if evidence.doc_id in cited:
            known[evidence.doc_id] = evidence.model_dump()
    hits = [hit for hit in scope.hits if hit.doc_id in known]
    # 붙인 파일은 모델에 넘긴 부분만이 아니라 전체에서 찾음 => 사용자의 파일이고, 원문에 있는 말인지 보려는 것이라
    for attachment in tab.attached.values():
        if attachment.file_id in known:
            hits += pick_hits(attachment=attachment, question="", room_chars=attachment.total_chars())
    return {"known": known, "hits": hits}


#----------------------------------------------------------------------
# 도구 인자를 화면에 보낼 수 있는 값으로 (JSON 으로 못 바꾸는 값은 글로)
#----------------------------------------------------------------------
def _plain_args(args:dict)->dict:
    plain:dict = {}
    for name, value in args.items():
        try:
            json.dumps(value)
            plain[name] = value
        except (TypeError, ValueError):
            plain[name] = str(value)
    return plain
