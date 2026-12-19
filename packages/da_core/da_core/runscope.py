#----------------------------------------------------------------------
# 질문 하나가 실행되는 동안의 공용 장부
# - 도구 · 상한 검사 · 인용 검사가 같은 장부를 본다 (하위 에이전트 포함)
# - ContextVar 라서 질문마다 따로이고, 안에서 새로 만든 asyncio 작업에도 이어진다
#----------------------------------------------------------------------
import uuid
from contextvars import ContextVar
from dataclasses import dataclass, field

from .contracts import Evidence, ToolCallRecord

__all__ = ["RunScope", "RUN_SCOPE", "current_scope"]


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

    # 도구가 돌려준 문서를 장부에 적기
    def add_evidence(self, evidence:Evidence):
        if evidence not in self.evidence:
            self.evidence.append(evidence)

    # 빠진 기능 적기 (같은 것은 한 번만)
    def add_degraded(self, names:list[str]):
        for name in names:
            if name not in self.degraded:
                self.degraded.append(name)


RUN_SCOPE:ContextVar[RunScope | None] = ContextVar("deepagent_run_scope", default=None)


# 지금 질문의 장부 (질문 밖에서 부르면 버려지는 새 장부)
def current_scope()->RunScope:
    scope = RUN_SCOPE.get()
    if scope is None:
        return RunScope()
    return scope
