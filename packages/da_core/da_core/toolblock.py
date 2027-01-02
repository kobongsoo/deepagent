#----------------------------------------------------------------------
# 도구 블록 규격 — 기능 하나(RAG · 색인 · 요약 · 초안 · 이미지 검색)가 지켜야 할 모양
# - 새 기능 = 이 규격을 지킨 패키지 하나 + config.toml 의 [tools.이름] 한 절
#----------------------------------------------------------------------
#--------------------------------------------------------------------------------
# 호출 예시 (새 블록 만들기)
# class EchoToolBlock(ToolBlock):
#     def info(self): return BlockInfo(name="echo", tools=[ToolSpec(name="echo")])
#     def build_tools(self, context): return [echo_tool]
#--------------------------------------------------------------------------------
from dataclasses import dataclass, field
from typing import Any, Callable

from .contracts import BlockInfo

__all__ = ["BlockContext", "ToolBlock"]


# 알림을 받을 곳이 없을 때 쓰는 빈 함수
def _ignore_notice(text:str)->None:
    return None


#######################################################################################################
# 블록에 넣어 주는 것들
#######################################################################################################
@dataclass
class BlockContext:
    settings:dict                                   # [tools.이름] 절
    ports:dict[str, Any]                            # {'doc_search': …, 'doc_indexer': …}
    groups:list[str]                                # 검색할 때의 ACL 그룹 (모델은 바꿀 수 없음)
    index_groups:list[str] = field(default_factory=lambda: ["all"])     # 색인할 문서에 붙일 그룹
    notify:Callable[[str], None] = _ignore_notice   # 진행 상황 알림 (CLI 는 stderr 로)


#######################################################################################################
# 도구 블록 바탕
#######################################################################################################
class ToolBlock:

    #------------------------------------------------------------------
    # [bong][2026-12-27] 설정 미리 받기 (DA-030) => info() 보다 먼저 불림. 설정에 따라 도구 수가 달라지는 블록만 씀
    # -in : settings = [tools.이름] 절
    #------------------------------------------------------------------
    def configure(self, settings:dict):
        return

    # 블록 이름 · 필요한 포트 · 도구 목록
    def info(self)->BlockInfo:
        raise NotImplementedError

    #------------------------------------------------------------------
    # 모델에 넘길 도구 만들기
    # -in : context = BlockContext
    # -out: tools:list = LangChain 도구 목록 (이름이 info().tools 와 같아야 함)
    #------------------------------------------------------------------
    def build_tools(self, context:BlockContext)->list:
        raise NotImplementedError

    #------------------------------------------------------------------
    # [bong][2026-12-22] 답 전용 단계에 넘길 근거 조각 (DA-001 T020h) => 문서 검색 블록만 만든다
    # -in : scope = 이 질문의 장부 (hits = 도구가 찾은 조각), query = 사용자 질문
    # -out: hits:list[SearchHit] | None (None = 이 블록은 문서 검색이 아님)
    #------------------------------------------------------------------
    async def answer_hits(self, scope, query:str)->list | None:
        return None

    # [bong][2026-12-25] deepagent tools 에서 도구 설명 아래에 더 보일 줄들 (등록한 양식 등, DA-009 US5)
    def detail_lines(self)->list[str]:
        return []

    # [bong][2026-12-25] 블록은 켜졌지만 일부를 못 쓰는 까닭들 => deepagent doctor · tools 가 알림
    def problems(self)->list[str]:
        return []

    # 시스템 프롬프트에 더할 사용 규칙 ('- …' 줄들)
    def prompt_rules(self)->str:
        return ""

    #------------------------------------------------------------------
    # [bong][2026-12-29] 이 호출이 여는 문서를 가리키는 글 (DA-036) => 하루에 연 문서 수를 셀 때 같은 문서인지 봄. 지문으로만 남음
    # -in : tool_name = 'read_document', args = {'path': '휴가.hwp'}
    # -out: key:str = 실제 경로 · 문서 번호 ('' 이면 열 문서가 없음)
    #------------------------------------------------------------------
    def document_key(self, tool_name:str, args:dict)->str:
        return ""

    #------------------------------------------------------------------
    # [bong][2027-01-02] 승인을 묻기 전에 미리 할 일 (DA-049) => approval_reason 은 기다릴 수 없는 함수라, 문서를 읽어 오는 일은 여기서 함
    # -out: 등급을 볼 글 (None 이면 지금처럼 review_arg 인자의 글). 여기서 예외를 내면 안 됨
    #------------------------------------------------------------------
    async def prepare_call(self, tool_name:str, args:dict)->str | None:
        return None

    # [bong][2027-01-02] 가린 글로 실행할 때 쓸 인자 (DA-048) => 자료 번호만 받은 도구는 가져온 글을 인자에 담아야 가릴 수 있음
    # -in : text = prepare_call 이 돌려준 글 (None 이면 가져온 글이 없음) -out: args:dict
    def text_args(self, args:dict, text:str | None)->dict:
        return args

    #------------------------------------------------------------------
    # 실행 전에 사용자 승인이 필요한지 => write · external 도구에만 물어본다
    # -in : tool_name = 'index_documents', args = {'path': '/…'}
    # -in : user_texts = 이번 대화에서 사용자가 직접 쓴 글들
    # -out: reason:str = 승인받아야 하는 이유 ('' 이면 바로 실행). 바탕은 늘 승인
    #------------------------------------------------------------------
    def approval_reason(self, tool_name:str, args:dict, user_texts:list[str])->str:
        return "데이터를 바꾸는 작업입니다"
