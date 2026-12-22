#----------------------------------------------------------------------
# 질문 하나가 실행되는 동안의 공용 장부
# - 도구 · 상한 검사 · 인용 검사가 같은 장부를 본다 (하위 에이전트 포함)
# - ContextVar 라서 질문마다 따로이고, 안에서 새로 만든 asyncio 작업에도 이어진다
#----------------------------------------------------------------------
import json
import uuid
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Callable

from .contracts import Evidence, SearchHit, ToolCallRecord

__all__ = ["RunScope", "RUN_SCOPE", "current_scope", "approval_key"]


@dataclass
class RunScope:
    run_id:str = field(default_factory=lambda: uuid.uuid4().hex[:12])       # [bong][2026-12-19] 이 질문의 번호 (DA-006)
    evidence:list[Evidence] = field(default_factory=list)           # 도구가 돌려준 문서들 => 인용 검사 기준
    tool_calls:list[ToolCallRecord] = field(default_factory=list)
    degraded:list[str] = field(default_factory=list)                # 빠진 기능
    model_calls:int = 0
    tool_call_count:int = 0
    tokens_in:int = 0
    tokens_out:int = 0
    limit_reason:str = ""                                           # 상한에 걸렸으면 이유
    excluded_sec:float = 0.0                                        # 시간 상한에서 뺄 시간 (긴 색인)
    long_running:int = 0                                            # 지금 돌고 있는 '시간 상한 밖' 도구 수

    # [bong][2026-12-19] 질문 하나에서 읽은 문서중앙화 파일 번호 => 읽을 파일 수 상한용 (DA-005 FR-021)
    mpower_files:set[str] = field(default_factory=set)

    # [bong][2026-12-22] 사용자 질문 그대로도 검색하기 (DA-001 T020d)
    # => 모델이 지은 검색어만 쓰면 질문의 낱말이 빠져 필요한 조항을 놓치는 일이 있음
    question:str = ""                                               # 지금 질문 글
    question_searched:bool = False                                  # 이 질문에서 이미 질문 그대로 찾았는지 (첫 검색에서 한 번만)

    # [bong][2026-12-22] 이번 질문에서 찾은 조각 글 => 답 전용 단계가 근거로 씀 (DA-001 T020h)
    hits:list[SearchHit] = field(default_factory=list)

    # [bong][2026-12-22] 쓰다가 끊은 답을 마저 쓰는 함수 (DA-001 T020j) => None 이면 끊은 답이 없음
    finish_draft:Callable | None = None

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

    def note_approved(self, name:str, args:dict):
        key = approval_key(name=name, args=args)
        self.approved_calls[key] = self.approved_calls.get(key, 0) + 1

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


# [bong][2026-12-21] 도구 이름 + 인자 → 열쇠 글 (DA-008)
def approval_key(name:str, args:dict)->str:
    return name + json.dumps(args, sort_keys=True, ensure_ascii=False, default=str)


RUN_SCOPE:ContextVar[RunScope | None] = ContextVar("deepagent_run_scope", default=None)


# 지금 질문의 장부 (질문 밖에서 부르면 버려지는 새 장부)
def current_scope()->RunScope:
    scope = RUN_SCOPE.get()
    if scope is None:
        return RunScope()
    return scope
