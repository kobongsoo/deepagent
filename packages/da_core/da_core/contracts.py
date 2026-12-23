#----------------------------------------------------------------------
# 블록 사이에 오가는 자료 모양(계약)
# - 블록은 서로의 코드를 import 하지 않고 이 모양만 안다
#----------------------------------------------------------------------
from typing import Literal

from pydantic import BaseModel, Field      # pip install pydantic

__all__ = ["RUN_SCHEMA_VERSION", "APPROVAL_VALUES", "ParsedChunk", "ParsedDoc", "FileText", "FileIndexState", "SearchHit", "SearchResult", "DocumentText", "Evidence",
           "IndexFailure", "IndexReport", "MpowerState",
           "MpowerIndexFile", "MpowerListing", "MpowerFolders", "MpowerSnapshot", "ToolSpec", "BlockInfo", "ToolCallRecord", "AgentResult"]


#######################################################################################################
# 파서 결과
#######################################################################################################
class ParsedChunk(BaseModel):
    no:int                              # 문서 안 순번 (0부터)
    section_id:int | None = None        # 같은 절 = 같은 값
    path:list[str] = []                 # 절 경로 ['제5장 휴가', '제32조 (연차)']
    page_from:int | None = None         # 시작 쪽 (PDF 만 있음)
    page_to:int | None = None           # 끝 쪽
    tokens:int = 0                      # 토큰 수
    text:str                            # 청크 글 ([문서 > 절] 머리 줄 포함)
    body_hash:str = ""                  # 본문 지문 => 같은 본문 합치기용


class ParsedDoc(BaseModel):
    title:str                           # 문서 제목
    format:str = ""                     # 'pdf' | 'docx' …
    markdown:str = ""                   # 문서 전체 Markdown
    chunks:list[ParsedChunk] = []
    warnings:list[str] = []


# [bong][2026-12-19] 파일에서 글만 뽑은 결과 (청크 없음)
class FileText(BaseModel):
    text:str = ""                       # 문서 전체 Markdown
    warnings:list[str] = []             # 파서 경고 ['OCR 부분 10/37쪽 (상한)']


# [bong][2026-12-19] 파일이 색인돼 있는지 · 지금 보기 범위로 볼 수 있는지
class FileIndexState(BaseModel):
    state:Literal["none", "same", "changed", "forbidden", "error"] = "none"     # none = 색인한 적 없음
    doc_id:str = ""                     # same · changed 일 때만
    error:str | None = None


#######################################################################################################
# 검색 · 원문
#######################################################################################################
class SearchHit(BaseModel):
    chunk_id:str                        # 'd_…:3'
    doc_id:str
    title:str = ""
    path:list[str] = []
    section_id:int | None = None
    page_from:int | None = None
    page_to:int | None = None
    text:str = ""
    body_hash:str = ""
    score:float = 0.0                   # 리랭커 점수 (리랭커가 빠지면 합친 순위 점수)
    tokens:int = 0                      # [bong][2026-12-22] 조각의 토큰 수 (0=모름) => 같은 절로 넓힐 때 상한 계산 (DA-001 T020d)
    folder_key:str = ""                 # [bong][2026-12-19] 문서중앙화 문서만 : 권한을 다시 물을 때 쓰는 폴더 · 파일 (DA-006)
    file_id:str = ""


class SearchResult(BaseModel):
    status:Literal["ok", "degraded", "empty_index", "error"] = "ok"
    error:str | None = None
    degraded:list[str] = []             # 빠진 기능 ['embed', 'rerank']
    hits:list[SearchHit] = []
    timings_ms:dict[str, float] = {}


class DocumentText(BaseModel):
    state:Literal["ok", "not_found", "forbidden", "error"] = "ok"
    error:str | None = None
    doc_id:str
    title:str = ""
    section_path:str = ""
    page:int | None = None
    text:str = ""                       # 이번에 돌려주는 부분
    total_chars:int = 0                 # 전체 글자 수
    next_offset:int | None = None       # 더 있으면 다음 시작 위치, 끝이면 None


class Evidence(BaseModel):
    doc_id:str
    title:str = ""
    section_path:str = ""
    page:int | None = None


#######################################################################################################
# 색인 결과
#######################################################################################################
class IndexFailure(BaseModel):
    path:str
    reason:str


class IndexReport(BaseModel):
    path:str                            # 색인한 파일 · 폴더
    total:int = 0                       # 대상 파일 수
    added:int = 0                       # 새로 넣은 문서
    updated:int = 0                     # 바뀌어 다시 넣은 문서
    skipped:int = 0                     # 안 바뀌어 건너뜀
    removed:int = 0                     # 지운 문서 (--prune)
    moved:int = 0                       # [bong][2026-12-19] 위치만 고친 문서 (문서중앙화)
    excluded:dict[str, int] = {}        # [bong][2026-12-19] 색인하지 않은 이유 → 개수 (문서중앙화)
    failed:list[IndexFailure] = []
    titles:list[str] = []               # 넣은 문서 제목 (앞 10개)
    chunks:int = 0                      # 이번에 넣은 청크 수
    searchable:bool = True              # 새 청크가 검색되는 것까지 확인했는지
    stopped:str = ""                    # 중간에 멈췄으면 그 이유
    elapsed_sec:float = 0.0


#######################################################################################################
# [bong][2026-12-19] 문서중앙화(MPower) — 커넥터 프로그램이 주는 것 (DA-006)
# => 서버와 통신하는 자료형은 커넥터 프로젝트로 옮겼다 (DA-007). 여기에는 받는 모양만 있고, 모르는 칸은 무시한다
#######################################################################################################
class MpowerState(BaseModel):
    is_connected:bool = False


# [bong][2026-12-19] 색인할 수 있는 파일 하나 (DA-006) => 권한 값은 담지 않는다 (FR-002)
class MpowerIndexFile(BaseModel):
    doc_id:str                          # 'm_…' (DA-005 의 근거 번호와 같음)
    folder_key:str                      # '0:N2026…' => 검색할 때 1번 거르기에 씀
    file_id:str                         # 'F2026…'   => 서버에 다시 확인할 때 씀
    name:str                            # '원가분석_v3.xlsx'
    folder_path:str                     # '/프로젝트/신제품 기획/재무'
    size:int = 0
    fingerprint:str = ""                # 파일 해시 · 크기 · 고친 시각 · 개인정보 상태를 합친 값


# 고른 폴더와 그 아래에서 지금 읽을 수 있는 파일들
class MpowerListing(BaseModel):
    scope:str                           # 서버 + 사용자를 가리키는 값 => 사용자마다 DB 를 나누는 데 씀
    folder_path:str
    folder_key:str = ""                 # 고른 폴더 '0:N2026…'
    files:list[MpowerIndexFile] = []
    is_cut:bool = False                 # 폴더가 너무 많아 다 받지 못했는지


#----------------------------------------------------------------------
# 색인한 폴더들의 지금 모습 => 바뀐 것을 맞출 때 쓴다 (US4)
# - opened 에는 읽을 수 없는 파일도 ID 만 들어 있다. 사라졌는지 비교하는 데만 쓰고 저장하거나 알리지 않는다
#----------------------------------------------------------------------
class MpowerSnapshot(BaseModel):
    scope:str
    is_cut:bool = False
    roots:dict[str, str] = {}               # 고른 폴더 중 지금 보이는 것 {'0:N2026…': '/프로젝트/신제품 기획'}
    roots_of:dict[str, list[str]] = {}      # 폴더 → 그 폴더가 들어 있는 고른 폴더들
    files:list[MpowerIndexFile] = []        # 지금 읽을 수 있는 파일
    opened:dict[str, list[str]] = {}        # 열리고 목록을 끝까지 받은 폴더 → 그 안의 파일 ID 전부


# 지금 볼 수 있는 폴더들 (메모리에만 둔다)
class MpowerFolders(BaseModel):
    scope:str                           # 서버 + 사용자를 가리키는 값
    folders:list[str] = []              # ['0:N2026…', …]
    is_cut:bool = False


#######################################################################################################
# 도구 블록 · 실행 결과
#######################################################################################################
class ToolSpec(BaseModel):
    name:str                                                        # 도구 이름 'search_docs'
    side_effect:Literal["read", "write", "external"] = "read"       # write · external 은 승인 대상
    outside_time_budget:bool = False                                # True 면 질문 시간 상한에 넣지 않음 (긴 색인)
    for_subagents:bool = True                                       # 하위 에이전트에도 줄지


class BlockInfo(BaseModel):
    name:str                                    # 블록 이름 'rag'
    version:str = "0.1.0"
    description:str = ""
    ports:list[str] = []                        # 필요한 포트 이름 ['doc_search']
    tools:list[ToolSpec] = []


# [bong][2026-12-21] 실행 기록 한 줄의 판 => 칸을 빼거나 뜻을 바꾸면 1 올림, 판이 없는 예전 줄은 0 으로 읽음 (DA-008)
RUN_SCHEMA_VERSION = 1

# [bong][2026-12-21] 도구 호출의 승인 결정 (DA-008 FR-001)
# - none : 승인이 필요 없던 호출 / approved : 사용자가 허락 / rejected_user : 사용자가 거절
# - rejected_no_approver : 물어볼 수 없는 실행(터미널이 아님 · 예약 실행)이라 거절 / unknown : 예전 기록이라 칸이 없음 (읽을 때만)
APPROVAL_VALUES = ["none", "approved", "rejected_user", "rejected_no_approver", "unknown"]


class ToolCallRecord(BaseModel):
    name:str
    agent:str = "main"                          # 'main' | 'researcher'
    args:dict = {}
    ok:bool = True
    elapsed_sec:float = 0.0
    result_chars:int = 0
    approval:Literal["none", "approved", "rejected_user", "rejected_no_approver", "unknown"] = "none"     # [bong][2026-12-21] DA-008


class AgentResult(BaseModel):
    run_id:str = ""                             # [bong][2026-12-19] 이 질문의 번호 => 문서중앙화에서 쓴 파일 기록과 잇는 값 (DA-006)
    answer:str = ""
    status:Literal["ok", "degraded", "limit", "error"] = "ok"
    error:str | None = None
    is_connection_error:bool = False            # 생성 모델 서버에 못 붙어서 실패했는지 (CLI 종료 코드 2)
    evidence:list[Evidence] = []                # 답이 인용한 문서
    citation_ok:bool | None = None              # 인용이 모두 실제 도구 결과에 있었는지 (인용이 없으면 None)
    bad_citations:list[str] = []                # 도구 결과에 없던 인용
    evidence_seen:int = 0                       # [bong][2026-12-22] 이 질문에서 도구가 돌려준 근거 문서 수 => 근거를 받고도 인용하지 않은 답을 가리려고 (DA-012)
    degraded:list[str] = []
    tool_calls:list[ToolCallRecord] = []
    model_calls:int = 0
    tokens:dict[str, int] = Field(default_factory=lambda: {"input": 0, "output": 0})
    elapsed_sec:float = 0.0
    revised:bool = False                        # [bong][2026-12-21] 근거로 답을 고쳐 썼는지 (DA-001 T020b)
    draft_answer:str = ""                       # [bong][2026-12-21] 고치기 전 초안 (고쳐 쓰지 않았으면 '')
    route:Literal["agent", "rag", "rag_after_check"] = "agent"  # [bong][2026-12-22] 답을 쓴 곳 : 에이전트 | 답 전용 단계 | 도구 없이 답하려던 것을 찾아본 뒤 답 전용 단계 (DA-001 T020h)
    session_id:str = ""
    run_id:str = ""
