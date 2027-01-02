#----------------------------------------------------------------------
# 질문 하나가 실행되는 동안의 공용 장부
# - 도구 · 상한 검사 · 인용 검사가 같은 장부를 본다 (하위 에이전트 포함)
# - ContextVar 라서 질문마다 따로이고, 안에서 새로 만든 asyncio 작업에도 이어진다
#----------------------------------------------------------------------
import asyncio
import json
import os
import uuid
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Callable

from .contracts import Evidence, GradeNote, ProvenanceNote, SearchHit, ToolCallRecord
from .hooks import HookResult

__all__ = ["ACTIVE_AGENT", "RunScope", "RUN_SCOPE", "current_scope", "file_stamp", "approval_key", "VOLUME_LINE_START"]

VOLUME_LINE_START = "[열람 확인] "              # [bong][2026-12-29] 문서를 많이 열 때 묻는 카드 · 알림의 머리말 (DA-036)


@dataclass
class RunScope:
    run_id:str = field(default_factory=lambda: uuid.uuid4().hex[:12])       # [bong][2026-12-19] 이 질문의 번호 (DA-006)
    evidence:list[Evidence] = field(default_factory=list)           # 도구가 돌려준 문서들 => 인용 검사 기준
    tool_calls:list[ToolCallRecord] = field(default_factory=list)
    degraded:list[str] = field(default_factory=list)                # 빠진 기능
    degraded_told:int = 0                                           # [bong][2026-12-25] 그중 화면에 알린 수
    model_calls:int = 0
    tool_call_count:int = 0
    tokens_in:int = 0
    tokens_out:int = 0
    limit_reason:str = ""                                           # 상한에 걸렸으면 이유
    has_source:bool = False                     # [bong][2027-01-01] 문서에 적을 자료가 있다고 확인했는지 (DA-009 US15)
    held_save:object = None                     # [bong][2027-01-01] 표지 그림을 만드는 동안 미뤄 둔 저장 (모델 응답) => 그림 다음에 이어서 함 (DA-009 US16)
    cover_asks:int = 0                          # [bong][2027-01-01] 표지 그림을 부탁한 횟수 (DA-009 US16)
    is_answer_without_tool:bool = False         # [bong][2026-12-23] 레시피인데 되돌려도 도구를 쓰지 않고 답함 (DA-013)
    excluded_sec:float = 0.0                                        # 시간 상한에서 뺄 시간 (긴 색인)
    long_running:int = 0                                            # 지금 돌고 있는 '시간 상한 밖' 도구 수

    # [bong][2026-12-19] 질문 하나에서 읽은 문서중앙화 파일 번호 => 읽을 파일 수 상한용 (DA-005 FR-021)
    mpower_files:set[str] = field(default_factory=set)

    # [bong][2026-12-27] 질문 하나에서 동영상의 장면을 본 횟수 => 볼 수 있는 횟수 상한용 (DA-030 FR-011)
    video_looks:int = 0

    # [bong][2026-12-22] 사용자 질문 그대로도 검색하기 (DA-001 T020d)
    # => 모델이 지은 검색어만 쓰면 질문의 낱말이 빠져 필요한 조항을 놓치는 일이 있음
    question:str = ""                                               # 지금 질문 글
    question_searched:bool = False                                  # 이 질문에서 이미 질문 그대로 찾았는지 (첫 검색에서 한 번만)

    # [bong][2026-12-22] 이번 질문에서 찾은 조각 글 => 답 전용 단계가 근거로 씀 (DA-001 T020h)
    hits:list[SearchHit] = field(default_factory=list)

    # [bong][2026-12-31] 이 질문에 붙인 파일의 조각들 (DA-010 US4) => 답 전용 단계가 색인에서 찾은 것보다 앞에 놓음
    attached_hits:list[SearchHit] = field(default_factory=list)
    attachments:list = field(default_factory=list)                 # 붙인 파일들 (da_agent 의 Attachment). [bong][2027-01-01] 여럿 (US6)
    files_only:bool = False                     # [bong][2027-01-01] 붙인 파일에서만 찾음 (US6)

    # [bong][2026-12-25] 답 전용 단계가 실제로 본 근거 (같은 절로 넓힌 글) => 그 답을 썼을 때만 채움. 비어 있으면 hits 가 답의 근거 (DA-022)
    answer_hits:list[SearchHit] = field(default_factory=list)
    cited_hits:list[SearchHit] = field(default_factory=list)      # [bong][2027-01-01] 답 전용 단계의 표지가 가리킨 조각들 (DA-010 FR-024)

    # [bong][2026-12-22] 쓰다가 끊은 답을 마저 쓰는 함수 (DA-001 T020j) => None 이면 끊은 답이 없음
    finish_draft:Callable | None = None

    # [bong][2027-01-01] 이 질문에서 저장한 파일 [{'path', 'text', 'stamp'}] => 웹 답 아래의 [열기] · [미리보기] (DA-010 FR-026)
    saved_files:list[dict] = field(default_factory=list)
    format_notices:dict = field(default_factory=dict)         # [bong][2027-01-02] 형식을 바꿔 저장할 때의 알림 {"자료.json": "저장형식(.json)을 …"} (DA-009 US19)

    is_extension_returned:bool = False          # [bong][2027-01-02] 확장자를 빠뜨린 저장을 돌려보냈는지 => 질문 하나에 한 번만 (DA-009 US19)

    audio_count:int = 0                                             # [bong][2027-01-02] 이 질문에서 만들기 시작한 음성 수 (DA-049)
    audio_refused:list[str] = field(default_factory=list)           # [bong][2027-01-02] 부탁한 길이와 달라 돌려보낸 음성 대본 => 두 번까지만 (DA-049)
    source_texts:dict[str, tuple] = field(default_factory=dict)     # [bong][2027-01-02] 음성으로 읽을 자료 {번호: (이름, 글 전체, 까닭)} => 승인 · 등급 검사 · 만들기가 같은 글을 봄 (DA-049)
    image_count:int = 0                                             # [bong][2027-01-01] 이 질문에서 그리기 시작한 그림 수 (DA-045 FR-012)

    # [bong][2026-12-23] 이 질문에 넣을 사용자 지침 (없으면 '', DA-016)
    memory_text:str = ""

    #==============================================================
    # [bong][2026-12-23] 답변 스트리밍 (DA-019)
    #==============================================================
    answer_stream:object | None = None                              # 만들어지는 답을 받을 곳 (None 이면 흘리지 않음)
    search_check:asyncio.Task | None = None                         # 앞당겨 부른 '문서를 찾아볼 질문인지' 판정 => 답을 고를 때 그대로 씀

    #==============================================================
    # [bong][2026-12-28] 서식 문서 항목 추출 (DA-031)
    #==============================================================
    session_id:str = ""                                             # 이 질문이 속한 대화 => 다음 질문의 '방금 뽑은 표 저장' 이 다른 대화의 표를 쓰지 않게
    shows_tables:bool = False                                       # True = 답 아래에 표를 그대로 붙여 주는 실행 (에이전트). MCP 는 False
    answer_tables:dict[str, str] = field(default_factory=dict)      # 답 아래에 그대로 붙일 표 {무엇을 뽑았는지: 표 글} => 모델이 값을 다시 쓰지 않게
    table_hits:list[SearchHit] = field(default_factory=list)        # [bong][2027-01-02] 프로그램이 붙이는 표에 적은 근거의 글 => 근거를 누르면 보임 (DA-053 FR-008)
    surveys:dict[str, object] = field(default_factory=dict)         # [bong][2027-01-02] 시작을 묻기 전에 정해 둔 훑기 {인자의 열쇠: Survey} (DA-053)
    extraction_note:dict = field(default_factory=dict)              # 방금 끝난 추출의 칸 이름 · 개수 => 가드가 꺼내 기록

    #==============================================================
    # [bong][2026-12-29] 대량 열람 확인 (DA-036)
    #==============================================================
    volume_decision:str = ""                                        # '' | 'approved' | 'rejected' => 질문 하나에 한 번만 물음
    volume_pending:set[str] = field(default_factory=set)            # 열기로 했지만 아직 집계에 적지 않은 문서의 지문
    # 도구 호출 번호 → 'ask'(물어야 함) | 'pass'(문턱 안이라 묻지 않음) | 'decided'(이미 물은 뒤의 호출) => 멈췄다 이어 돌 때 같은 답이 나오게
    # => 한 번에 부른 다섯 문서 중 뒤의 둘을 거절해도, 문턱 안의 앞 셋('pass')은 열림
    volume_checked:dict[str, str] = field(default_factory=dict)
    volume_notes:dict[str, dict] = field(default_factory=dict)      # 도구 이름 + 인자 → 열람 확인 판정

    #==============================================================
    # [bong][2026-12-29] 조건을 붙인 검색 (DA-035)
    #==============================================================
    filtered_doc_ids:list[str] | None = None                        # 조건에 맞아 검색한 문서들 (None = 조건을 붙인 검색이 없었음, [] = 맞는 문서가 없었음)
    has_open_search:bool = False                                    # 조건 없는 검색도 했는지 => 했으면 답 전용 단계를 좁히지 않음
    filter_values:dict[str, str] = field(default_factory=dict)      # 문서 → '계약기간: 2026. 1. 1. ~ 2027. 6. 30.' => 근거 글에 붙여 답이 조건을 알게

    #==============================================================
    # [bong][2026-12-30] 도구 호출 훅 (DA-037) => 판정은 호출마다 한 번만. 멈췄다 이어 돌 때 같은 답이 나오게
    #==============================================================
    hook_results:dict[str, HookResult] = field(default_factory=dict)        # 호출 번호 + 도구 이름 + 인자 → 판정
    hook_asks:dict[str, HookResult] = field(default_factory=dict)           # 도구 이름 + 인자 → 물어보라고 한 판정 (승인을 물을 때 까닭을 꺼냄)

    # [bong][2026-12-31] 접어 둔 근거의 원문 보관소 (da_agent 의 BookmarkStore, 접은 것이 없으면 None, DA-041) => 질문이 끝나면 함께 사라짐
    bookmarks:object | None = None

    # [bong][2026-12-31] 자료원별 조사 (da_agent 의 Branch 목록 · Adoption, 비교하지 않았으면 [] · None, DA-043)
    branches:list = field(default_factory=list)
    adoption:object | None = None

    # [bong][2026-12-31] 읽기 도구가 돌려준 글 (레시피 시험 때만 모음, None 이면 모으지 않음, DA-044)
    # => hits 에는 파일에서 바로 연 글(read_document)이 없어, 결과물의 값이 근거에 있는지 볼 수 없음
    tool_texts:list[str] | None = None

    # 추출 도구가 남긴 개수 (없으면 {}, 한 번 꺼내면 지움)
    def take_extraction(self)->dict:
        note = self.extraction_note
        self.extraction_note = {}
        return note

    # 찾은 조각 적기 (같은 조각 · 같은 본문은 한 번만)
    def add_hits(self, hits:list[SearchHit]):
        for hit in hits:
            is_known = False
            for known in self.hits:
                is_same_body = hit.body_hash != "" and hit.body_hash == known.body_hash
                if hit.chunk_id == known.chunk_id or is_same_body:
                    is_known = True
            if not is_known:
                self.hits.append(hit)

    # 도구가 돌려준 문서를 장부에 적기
    def add_evidence(self, evidence:Evidence):
        if evidence not in self.evidence:
            self.evidence.append(evidence)

    # [bong][2026-12-21] 허락한 호출 => 도구가 실제로 돌 때(guard) 찾아 '승인' 으로 적음 (DA-008)
    # => 승인을 묻는 곳에는 도구 호출 번호가 없어 '도구 이름 + 인자' 를 열쇠로 쓰고, 같은 호출이 두 번이면 차례로 꺼냄
    approved_calls:dict[str, int] = field(default_factory=dict)

    # [bong][2026-12-23] 승인을 물을 때 본 등급도 같은 열쇠로 둠 => 도구가 돌 때 꺼내 기록 (DA-015)
    approved_grades:dict[str, list[GradeNote]] = field(default_factory=dict)

    # [bong][2026-12-25] 승인을 물을 때 본 출처도 같은 열쇠로 (DA-023)
    approved_provenances:dict[str, list[ProvenanceNote]] = field(default_factory=dict)

    # [bong][2027-01-01] 원래 인자의 열쇠 → 사용자가 승인한 가린 인자 (DA-048)
    masked_args:dict[str, list[dict]] = field(default_factory=dict)

    def note_approved(self, name:str, args:dict, grade:GradeNote | None=None, provenance:ProvenanceNote | None=None):
        key = approval_key(name=name, args=args)
        self.approved_calls[key] = self.approved_calls.get(key, 0) + 1
        if grade is not None:
            self.approved_grades.setdefault(key, []).append(grade)
        if provenance is not None:
            self.approved_provenances.setdefault(key, []).append(provenance)

    # [bong][2027-01-01] 사용자가 승인한 가린 인자 => 가드가 도구를 부르기 직전에 꺼내 바꿈 (없으면 None, 한 번 꺼내면 지움, DA-048)
    def note_masked(self, name:str, args:dict, masked_args:dict):
        self.masked_args.setdefault(approval_key(name=name, args=args), []).append(masked_args)

    def take_masked(self, name:str, args:dict)->dict | None:
        rows = self.masked_args.get(approval_key(name=name, args=args), [])
        return rows.pop(0) if len(rows) > 0 else None

    # [bong][2026-12-25] 승인을 물을 때 본 출처 (없으면 None, 한 번 꺼내면 지움, DA-023)
    def take_provenance(self, name:str, args:dict)->ProvenanceNote | None:
        notes = self.approved_provenances.get(approval_key(name=name, args=args), [])
        return notes.pop(0) if len(notes) > 0 else None

    # [bong][2026-12-23] 등급을 확인하는 도구가 본 등급 => 도구가 끝난 뒤 가드가 꺼내 기록 (DA-018)
    def note_grade(self, name:str, args:dict, grade:GradeNote):
        self.approved_grades.setdefault(approval_key(name=name, args=args), []).append(grade)

    # 승인을 물을 때 본 등급 (없으면 None, 한 번 꺼내면 지움)
    def take_grade(self, name:str, args:dict)->GradeNote | None:
        grades = self.approved_grades.get(approval_key(name=name, args=args), [])
        return grades.pop(0) if len(grades) > 0 else None

    # 이 호출이 허락받은 것이면 'approved' (한 번 꺼내면 줄어듦), 아니면 'none'
    def take_approval(self, name:str, args:dict)->str:
        key = approval_key(name=name, args=args)
        count = self.approved_calls.get(key, 0)
        if count == 0:
            return "none"
        self.approved_calls[key] = count - 1
        return "approved"

    # 빠진 기능 적기 (같은 것은 한 번만)
    def add_degraded(self, names:list[str]):
        for name in names:
            if name not in self.degraded:
                self.degraded.append(name)


    # [bong][2027-01-02] 부탁한 형식으로 저장하지 못할 때 화면에 띄울 글 (DA-009 US19) -in : file_name = 도구가 받은 이름 '자료.json', text = '' 이면 지움
    def note_format_change(self, file_name:str, text:str):
        self.format_notices.pop(file_name, None)
        if text != "":
            self.format_notices[file_name] = text

    # [bong][2027-01-01] 저장한 파일 적기 (DA-010 FR-026) -in : text = 저장한 글 (양식을 채운 파일이라 글과 모양이 다르면 '')
    # [bong][2027-01-01] -option : picture = 만든 그림이면 다시 그릴 때 쓸 값 {'description', 'prompt_en', 'shape'} (DA-045 US3)
    # [bong][2027-01-02] -option : audio = 만든 음성이면 {'seconds': 165.2} (DA-049 US4)
    def add_saved_file(self, path:str, text:str, picture:dict | None=None, audio:dict | None=None):
        try:
            stamp = file_stamp(path)
        except OSError:                             # 저장하자마자 사라짐 => 열 수 없으므로 적지 않음
            return
        file = {"path": path, "text": text, "stamp": stamp}
        if picture is not None:
            file["picture"] = picture
        if audio is not None:
            file["audio"] = audio
        self.saved_files.append(file)

    # [bong][2026-12-25] 아직 알리지 않은 빠진 기능 (꺼내면 알린 것으로 침)
    def take_new_degraded(self)->list[str]:
        names = self.degraded[self.degraded_told:]
        self.degraded_told = len(self.degraded)
        return names


# [bong][2027-01-01] 파일이 저장한 뒤 바뀌었는지 볼 값 (DA-010 FR-026) -out: [고친 시각(ns), 크기]
def file_stamp(path:str)->list[int]:
    state = os.stat(path)
    return [state.st_mtime_ns, state.st_size]


# [bong][2026-12-21] 도구 이름 + 인자 → 열쇠 글 (DA-008)
def approval_key(name:str, args:dict)->str:
    return name + json.dumps(args, sort_keys=True, ensure_ascii=False, default=str)


RUN_SCOPE:ContextVar[RunScope | None] = ContextVar("deepagent_run_scope", default=None)
# [bong][2026-12-31] 지금 도구를 부르는 쪽 'main' | 'branch:mpower' => 함께 도는 가지마다 값이 다름. 문서중앙화 열람 기록에 적음 (DA-043 FR-010)
ACTIVE_AGENT:ContextVar[str] = ContextVar("active_agent", default="main")


# 지금 질문의 장부 (질문 밖에서 부르면 버려지는 새 장부)
def current_scope()->RunScope:
    scope = RUN_SCOPE.get()
    if scope is None:
        return RunScope()
    return scope
