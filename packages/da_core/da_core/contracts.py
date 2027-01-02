#----------------------------------------------------------------------
# 블록 사이에 오가는 자료 모양(계약)
# - 블록은 서로의 코드를 import 하지 않고 이 모양만 안다
#----------------------------------------------------------------------
from typing import Literal

from pydantic import BaseModel, Field, model_serializer      # pip install pydantic

__all__ = ["ScanVerdict", "ScanBlocked", "RUN_SCHEMA_VERSION", "APPROVAL_VALUES", "ParsedChunk", "ParsedDoc", "FileText", "FileIndexState", "SearchHit", "SearchResult", "MediaHit", "MediaResult", "SimilarResult", "MediaFile", "SceneView", "DocumentText", "Evidence",
           "IndexFailure", "IndexReport", "MpowerState", "time_range", "clock_text",
           "MpowerIndexFile", "MpowerListing", "MpowerFolders", "MpowerSnapshot", "GradeNote", "ProvenanceNote", "UserMemory", "ToolSpec", "BlockInfo", "ToolCallRecord", "AgentResult",
           "FieldDef", "FieldSchema", "FieldValue", "DocExtraction", "ExtractionTable",       # [bong][2026-12-28] 서식 문서 항목 추출 (DA-031)
           "FieldRecord", "FieldFilter", "FieldMatch", "FieldSearchResult",       # [bong][2026-12-29] 색인에 저장한 추출 값 (DA-035)
           "ImageCheck"]                          # [bong][2027-01-01] 다 그린 그림 살펴보기 (DA-045)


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
#----------------------------------------------------------------------
# [bong][2026-12-24] 음성 · 동영상의 시간을 글로 (UI-001 3단계)
# -in : start_ms = 200000, end_ms = 230000
# -out: text:str = '3분 20초 ~ 3분 50초' (시간이 없으면 '')
#----------------------------------------------------------------------
def time_range(start_ms:int | None, end_ms:int | None)->str:
    if start_ms is None:
        return ""

    def spell(value_ms:int)->str:
        minutes, seconds = divmod(value_ms // 1000, 60)
        hours, minutes = divmod(minutes, 60)
        if hours > 0:
            return f'{hours}시간 {minutes}분 {seconds}초'
        return f'{minutes}분 {seconds}초'

    if end_ms is None:
        return spell(start_ms)
    return f'{spell(start_ms)} ~ {spell(end_ms)}'


#----------------------------------------------------------------------
# [bong][2026-12-27] 시간을 재생기와 같은 짧은 모양으로 (DA-030)
# -in : value_ms = 125000 -out: '2:05' (한 시간이 넘으면 '1:02:05')
#----------------------------------------------------------------------
def clock_text(value_ms:int)->str:
    minutes, seconds = divmod(value_ms // 1000, 60)
    hours, minutes = divmod(minutes, 60)
    if hours > 0:
        return f'{hours}:{minutes:02d}:{seconds:02d}'
    return f'{minutes}:{seconds:02d}'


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
    start_ms:int | None = None          # [bong][2026-12-24] 음성 · 동영상이면 그 말 · 화면이 나오는 시간 (UI-001 3단계)
    end_ms:int | None = None
    folder_key:str = ""                 # [bong][2026-12-19] 문서중앙화 문서만 : 권한을 다시 물을 때 쓰는 폴더 · 파일 (DA-006)
    file_id:str = ""


class SearchResult(BaseModel):
    status:Literal["ok", "degraded", "empty_index", "error"] = "ok"
    error:str | None = None
    degraded:list[str] = []             # 빠진 기능 ['embed', 'rerank']
    hits:list[SearchHit] = []
    timings_ms:dict[str, float] = {}


# [bong][2026-12-24] 찾은 도면 · 사진 하나 (UI-001 2단계)
class MediaHit(BaseModel):
    doc_id:str
    title:str = ""
    path:str = ""                       # 원본 파일 경로
    kind:str = ""                       # 'cad' | 'cad3d' | 'image' | 'video'
    format:str = ""                     # 'dxf' | 'jpeg' …
    page:int | None = None              # 여러 장짜리 그림에서 몇째 장인지
    start_ms:int | None = None          # [bong][2026-12-24] 동영상 장면이 나오는 시간 (UI-001 3단계)
    end_ms:int | None = None
    score:float = 0.0                   # 비슷한 정도 (-1 ~ 1). 맞을 확률이 아님


# [bong][2026-12-24] 도면 · 사진 찾기 결과. hits = 적힌 글자로 찾은 것, media_hits = 생김새로 찾은 것
class MediaResult(BaseModel):
    degraded:list[str] = []
    hits:list[SearchHit] = []
    media_hits:list[MediaHit] = []
    model_hits:list[MediaHit] = []      # [bong][2026-12-24] 생김새로 찾은 3D 캐드 (UI-001 4단계, 도면 · 사진과 따로)


# [bong][2026-12-24] 파일로 비슷한 것을 찾은 결과
class SimilarResult(BaseModel):
    status:Literal["ok", "degraded", "no_media"] = "ok"
    degraded:list[str] = []
    hits:list[MediaHit] = []
    model_hits:list[MediaHit] = []      # [bong][2026-12-24] 3D 캐드 (UI-001 4단계)


# [bong][2026-12-27] 색인한 원본 파일 하나 (DA-030) => 볼 수 있는 문서일 때만 만들어짐
class MediaFile(BaseModel):
    doc_id:str
    title:str = ""
    path:str                            # 원본 파일 경로 (모델에는 알리지 않음)
    kind:str = ""                       # 'video' | 'audio' | 'image' …
    content_hash:str = ""               # 색인할 때의 파일 지문 (sha256). 비었으면 견줄 수 없음


# [bong][2026-12-27] 동영상의 장면 몇 장을 보고 온 결과 (DA-030) => 그림은 들어 있지 않음 (FR-010)
class SceneView(BaseModel):
    looked_ms:list[int] = []            # 모델에 보인 장면의 시간들
    skipped:int = 0                     # 앞 장면과 거의 같아 보내지 않은 수
    duration_ms:int = 0                 # 동영상 길이
    text:str = ""                       # 본 내용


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
    looked_ms:list[int] = []            # [bong][2026-12-27] 동영상에서 모델이 본 장면의 시간들 (DA-030, 없으면 기록 · JSON 에 칸 없음)
    found_ms:int | None = None          # [bong][2026-12-29] 동영상 · 녹음에서 찾은 자리의 시간 (DA-024 FR-027, 없으면 칸 없음)

    @model_serializer(mode="wrap")
    def _hide_empty_looks(self, handler):
        row = handler(self)
        if len(self.looked_ms) == 0:
            row.pop("looked_ms", None)
        if self.found_ms is None:
            row.pop("found_ms", None)
        return row


#######################################################################################################
# 색인 결과
#######################################################################################################
class IndexFailure(BaseModel):
    path:str
    reason:str


#----------------------------------------------------------------------
# [bong][2026-12-30] 파일 안전 검사 (DA-039) => 문서 글 · 매크로 코드 · 경로는 담지 않음
#----------------------------------------------------------------------
SCAN_ERRORS = {"timeout": "시간 상한 초과", "too_big": "크기 상한 초과", "clamd_missing": "백신을 찾지 못함", "worker_died": "검사 프로그램이 멈춤"}


class ScanVerdict(BaseModel):
    result:str = "clean"                # clean(깨끗함) · blocked(건너뜀) · warned(알리고 그대로)
    kind:str = ""                       # macro_found · encrypted · malware · pdf_encrypted · scan_error
    engine:str = ""                     # 판정을 낸 엔진 macro · encrypted · clamav
    engine_version:str = ""
    codes:list[str] = []                # 근거 ['vba_storage'] | ['autoexec', 'write'] | 시그니처 이름
    format:str = ""                     # 내용으로 본 형식 ole · zip · pdf · other
    elapsed_ms:int = 0

    # 화면에 보일 까닭
    def reason(self)->str:
        code = self.codes[0] if len(self.codes) > 0 else ""
        texts = {"macro_found": "매크로 발견", "encrypted": "암호 걸린 파일", "malware": f'백신: {code}', "pdf_encrypted": "PDF 암호 표시",
                 "scan_error": f'검사 실패: {SCAN_ERRORS.get(code, f"파일 구조를 읽지 못함({code})")}'}
        return texts.get(self.kind, self.kind)


# 색인하지 않고 건너뛴 파일 하나 (보고에만 쓰므로 경로가 있음)
class ScanBlocked(BaseModel):
    path:str
    kind:str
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
    blocked:list[ScanBlocked] = []      # [bong][2026-12-30] 안전 검사에 걸려 건너뛴 파일 (DA-039)
    notices:list[str] = []              # [bong][2026-12-30] 알릴 것 (백신을 찾지 못함 · 지우기를 하지 않음)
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
# [bong][2026-12-23] 저장 전 등급 검사 한 번의 결과 (DA-015)
class GradeNote(BaseModel):
    grade:Literal["C", "S", "O", "unknown", "skipped"]      # unknown : 확인 못 함 / skipped : 검사할 글이 없음
    confidence:float = 0.0
    keywords:list[str] = []                     # 근거 낱말 (기록에는 save_text 일 때만)
    checked_chars:int = 0                       # 실제로 판정한 글자 수
    total_chars:int = 0
    chunks_sent:int = 0
    elapsed_ms:int = 0
    reason:str = ""                             # 확인 못 했거나 일부만 본 이유
    warn:bool = False                           # 경고할 등급인지 (설정 warn_grades)
    auto_approved:bool = False                  # [bong][2027-01-01] 이 등급을 보고 사용자에게 묻지 않고 진행했는지 (DA-045 US7)
    masked:dict = {}                            # [bong][2027-01-01] 개인정보를 가리고 승인했으면 {'counts': {'phone': 2}, 'before': 'S'} (DA-048)

    # 등급은 나왔지만 글을 다 보지 못했는지
    def is_partial(self)->bool:
        return self.grade in ["C", "S", "O"] and self.checked_chars < self.total_chars


#----------------------------------------------------------------------
# [bong][2026-12-25] 저장할 이름 · 폴더가 어디서 온 말인지 (DA-023)
# - user : 사용자가 한 말에 있음 / document : 사용자 말에 없고 읽은 문서 글에 있음 / model : 모델이 지음 / unknown : 확인 못 함
#----------------------------------------------------------------------
class ProvenanceNote(BaseModel):
    origins:dict[str, Literal["user", "document", "model", "unknown"]] = {}      # {'file_name': 'document'}

    # 경고할 칸 이름들 (문서 글에서 온 것)
    def tainted(self)->list[str]:
        return [name for name, origin in self.origins.items() if origin == "document"]


class ToolSpec(BaseModel):
    name:str                                                        # 도구 이름 'search_docs'
    side_effect:Literal["read", "write", "external"] = "read"       # write · external 은 승인 대상
    outside_time_budget:bool = False                                # True 면 질문 시간 상한에 넣지 않음 (긴 색인)
    for_subagents:bool = True                                       # 하위 에이전트에도 줄지
    review_arg:str = ""                                             # [bong][2026-12-23] 저장하기 전에 등급을 검사할 글이 든 인자 이름 ('' 이면 검사 안 함, DA-015)
    auto_args:list[str] = []                                        # [bong][2027-01-01] 묻지 않고 진행하려면 review_arg 와 함께 등급을 봐야 하는 인자들 (DA-045 US7). 비면 늘 사용자에게 물음
    may_ask:bool = False                                            # [bong][2027-01-02] 읽기 도구지만 오래 걸리면 시작하기 전에 물음 => 물을 까닭은 블록의 approval_reason 이 정함 (DA-053)
    guarded_args:list[str] = []                                     # [bong][2026-12-25] 어디서 온 말인지 볼 인자 이름들 ['file_name', 'folder'] (DA-023)


class BlockInfo(BaseModel):
    name:str                                    # 블록 이름 'rag'
    version:str = "0.1.0"
    description:str = ""
    ports:list[str] = []                        # 필요한 포트 이름 ['doc_search']
    optional_ports:list[str] = []               # [bong][2026-12-30] 있으면 쓰는 포트 ['file_scanner'] (DA-039)
    tools:list[ToolSpec] = []


# [bong][2026-12-21] 실행 기록 한 줄의 판 => 칸을 빼거나 뜻을 바꾸면 1 올림, 판이 없는 예전 줄은 0 으로 읽음 (DA-008)
RUN_SCHEMA_VERSION = 1

# [bong][2026-12-21] 도구 호출의 승인 결정 (DA-008 FR-001)
# - none : 승인이 필요 없던 호출 / approved : 사용자가 허락 / rejected_user : 사용자가 거절
# - rejected_no_approver : 물어볼 수 없는 실행(터미널이 아님 · 예약 실행)이라 거절 / unknown : 예전 기록이라 칸이 없음 (읽을 때만)
# - [bong][2027-01-01] auto_grade : 공개(O) 등급이라 사용자에게 묻지 않고 진행 (DA-045 US7)
# - [bong][2027-01-01] approved_masked : 사용자가 개인정보를 가린 글로 허락 (DA-048)
APPROVAL_VALUES = ["none", "approved", "approved_masked", "auto_grade", "rejected_user", "rejected_no_approver", "unknown"]


class ToolCallRecord(BaseModel):
    name:str
    agent:str = "main"                          # 'main' | 'researcher' | 'branch:mpower' (DA-043)
    args:dict = {}
    ok:bool = True
    elapsed_sec:float = 0.0
    result_chars:int = 0
    result_count:int = 0                        # [bong][2026-12-28] 결과 수 — 파싱 보기의 청크 수 (DA-032, 0 이면 기록에 칸 없음)
    approval:Literal["none", "approved", "approved_masked", "auto_grade", "rejected_user", "rejected_no_approver", "unknown"] = "none"     # [bong][2026-12-21] DA-008
    # [bong][2026-12-23] 저장 전 등급 검사 (DA-015) => 검사하지 않은 호출이면 아래 네 칸은 기록에 나오지 않음
    grade:str = ""                              # 'C' | 'S' | 'O' | 'unknown' | 'skipped'
    grade_confidence:float = 0.0
    grade_checked_chars:int = 0
    grade_keywords:list[str] = []               # [trace].save_text = true 일 때만 기록
    reason:str = ""                             # [bong][2026-12-23] 'not_in_recipe' = 레시피에 없는 도구라 실행하지 않음 (DA-013, 없으면 기록에 칸 없음), 'repeated' = 되풀이한 bash (DA-002 FR-019)
                                                # [bong][2026-12-29] 'policy_constraint' = 관리자 정책의 인자 제약을 어겨 실행하지 않음 (DA-034)
                                                # [bong][2026-12-30] 'hook_denied' = 관리자가 정한 검사 프로그램이 거부함 (DA-037)
    hooks:list[dict] = []                       # [bong][2026-12-30] 훅의 판정 [{'name', 'decision', 'exit_code', 'elapsed_ms', 'reason'}] (DA-037, 훅이 돌지 않았으면 기록에 칸 없음)
    volume:dict = {}                            # [bong][2026-12-29] 열람 확인 {'reason': 'daily', 'count': 51, 'limit': 50, 'at': …, 'decision': 'approved'} (DA-036, 묻지 않았으면 기록에 칸 없음)
    violations:list[str] = []                   # [bong][2026-12-29] 어긴 제약 이름 ['extensions'] (DA-034, 없으면 기록에 칸 없음)
    extraction:dict = {}                        # [bong][2026-12-28] 서식 항목 추출의 칸 이름 · 문서 수 · 결과 개수만 (DA-031, 다른 도구면 기록에 칸 없음. 뽑은 값은 여기에 넣지 않음)
    masked:dict = {}                            # [bong][2027-01-01] 개인정보 가림 {'counts': {'phone': 2}, 'before': 'S'} (DA-048, 가리지 않았으면 기록에 칸 없음. 원래 값은 남기지 않음)
    provenance:dict[str, str] = {}              # [bong][2026-12-25] 칸 이름 → 출처 {'file_name': 'document'} (DA-023, 검사하지 않았으면 기록에 칸 없음. 값은 남기지 않음)

    # 검사 결과 옮겨 적기 (None 이면 그대로)
    def set_grade(self, note:GradeNote | None):
        if note is None:
            return
        self.grade = note.grade
        self.grade_confidence = round(note.confidence, 4)
        self.grade_checked_chars = note.checked_chars
        self.grade_keywords = list(note.keywords)
        if note.auto_approved:                  # [bong][2027-01-01] 사용자가 허락한 것으로 남지 않게 (DA-045 US7)
            self.approval = "auto_grade"
        if len(note.masked) > 0:                # [bong][2027-01-01] DA-048
            self.approval = "approved_masked"
            self.masked = dict(note.masked)

    @model_serializer(mode="wrap")
    def _hide_empty_grade(self, handler):
        row = handler(self)
        if self.grade == "":
            for name in ["grade", "grade_confidence", "grade_checked_chars", "grade_keywords"]:
                row.pop(name, None)
        if self.reason == "":
            row.pop("reason", None)
        if len(self.volume) == 0:               # [bong][2026-12-29] DA-036
            row.pop("volume", None)
        if len(self.hooks) == 0:                # [bong][2026-12-30] DA-037
            row.pop("hooks", None)
        if len(self.violations) == 0:           # [bong][2026-12-29] DA-034
            row.pop("violations", None)
        if len(self.provenance) == 0:           # [bong][2026-12-25] DA-023
            row.pop("provenance", None)
        if len(self.masked) == 0:               # [bong][2027-01-01] DA-048
            row.pop("masked", None)
        if self.result_count == 0:              # [bong][2026-12-28] DA-032
            row.pop("result_count", None)
        if len(self.extraction) == 0:           # [bong][2026-12-28] DA-031
            row.pop("extraction", None)
        return row


# [bong][2026-12-23] 사용자가 직접 적어 둔 지침 (DA-016)
class UserMemory(BaseModel):
    text:str = ""                               # 지시문에 넣을 글 ('' 이면 넣지 않음)
    digest:str = ""                             # 글의 지문 앞 12자 => 어느 판의 지침으로 답했는지
    dropped_lines:list[int] = []                # 비밀값처럼 보여 뺀 줄 번호
    notices:list[str] = []                      # 사용자에게 알릴 것 (잘림 · 못 읽음 · 뺀 줄)


class AgentResult(BaseModel):
    run_id:str = ""                             # [bong][2026-12-19] 이 질문의 번호 => 문서중앙화에서 쓴 파일 기록과 잇는 값 (DA-006)
    answer:str = ""
    status:Literal["ok", "degraded", "limit", "error"] = "ok"
    error:str | None = None
    is_connection_error:bool = False            # 생성 모델 서버에 못 붙어서 실패했는지 (CLI 종료 코드 2)
    evidence:list[Evidence] = []                # 답이 인용한 문서
    citation_ok:bool | None = None              # 인용이 모두 실제 도구 결과에 있었는지 (인용이 없으면 None)
    bad_citations:list[str] = []                # 도구 결과에 없던 인용
    # [bong][2026-12-25] 인용한 근거 글에 답의 금액 · 날짜 · 퍼센트가 있는지 (DA-022, citation_ok 와 따로 봄)
    citation_content:bool | None = None         # True = 모두 있음, False = 없는 값이 있음, None = 확인 안 함 (볼 값이나 근거 글이 없음)
    content_checked:int = 0                     # 견준 값 수
    content_mismatches:list[str] = []           # 근거에 없던 값 ['12만원'] (답에 적힌 글 => 기록에는 save_text 일 때만)
    evidence_seen:int = 0                       # [bong][2026-12-22] 이 질문에서 도구가 돌려준 근거 문서 수 => 근거를 받고도 인용하지 않은 답을 가리려고 (DA-012)
    degraded:list[str] = []
    tool_calls:list[ToolCallRecord] = []
    model_calls:int = 0
    tokens:dict[str, int] = Field(default_factory=lambda: {"input": 0, "output": 0})
    elapsed_sec:float = 0.0
    # [bong][2027-01-01] 화면에만 보이는 값 (답을 흘려 보낼 때만, 기록 · JSON 에는 넣지 않음, DA-019 FR-011)
    first_text_sec:float | None = Field(default=None, exclude=True)      # 최종 답의 첫 글자가 보이기까지 (TTFS, 검색 시간 포함)
    tokens_per_sec:float | None = Field(default=None, exclude=True)      # 최종 답을 쓴 속도 (TPS)
    cited_pieces:list[dict] = Field(default=[], exclude=True)            # [bong][2027-01-01] 답이 본 조각들 => 웹의 근거 칸 (DA-010 FR-024)
    saved_files:list[dict] = Field(default=[], exclude=True)             # [bong][2027-01-01] 이 질문에서 저장한 파일들 => 웹의 [열기] · [미리보기] (DA-010 FR-026)
    model:str = Field(default="", exclude=True)                          # 최종 답을 쓴 모델 (서버가 알려 준 이름)
    revised:bool = False                        # [bong][2026-12-21] 근거로 답을 고쳐 썼는지 (DA-001 T020b)
    draft_answer:str = ""                       # [bong][2026-12-21] 고치기 전 초안 (고쳐 쓰지 않았으면 '')
    route:Literal["agent", "rag", "rag_after_check"] = "agent"  # [bong][2026-12-22] 답을 쓴 곳 : 에이전트 | 답 전용 단계 | 도구 없이 답하려던 것을 찾아본 뒤 답 전용 단계 (DA-001 T020h)
    session_id:str = ""
    run_id:str = ""
    memory_chars:int = 0                        # [bong][2026-12-23] 지시문에 넣은 사용자 지침의 글자 수 · 지문 (DA-016)
    memory_hash:str = ""
    bookmark:dict[str, int] = {}                # [bong][2026-12-31] 접은 근거 {'folded': 3, 'folded_chars': 18200, 'loads': 1} (접지 않았으면 칸 없음, DA-041)
    branches:list[dict] = []                    # [bong][2026-12-31] 자료원별 조사 [{'name', 'status', 'calls', 'evidence_ids', 'adopted', 'reason', 'basis', 'summary'}] (비교하지 않았으면 칸 없음, DA-043)

    tool_texts:list[str] = Field(default_factory=list, exclude=True, repr=False)        # [bong][2026-12-31] 읽기 도구가 돌려준 글 (레시피 시험 때만). 기록 · JSON 에는 나가지 않음 (DA-044)

    # 쓰지 않은 기능의 칸은 결과 · 기록에 만들지 않음
    @model_serializer(mode="wrap")
    def _hide_unused(self, handler):
        row = handler(self)
        if len(self.bookmark) == 0:
            row.pop("bookmark", None)
        if len(self.branches) == 0:
            row.pop("branches", None)
        return row


#######################################################################################################
# [bong][2026-12-28] 서식 문서 항목 추출 (DA-031)
#######################################################################################################
# 뽑을 칸 하나
class FieldDef(BaseModel):
    name:str                                    # '계약금액'
    description:str = ""                        # '부가세를 뺀 금액' (모델에 함께 줌)
    aliases:list[str] = []                      # 문서에서 달리 부르는 이름 ['계약대금', '용역대금']
    kind:Literal["money", "date", "period", "person", "text"] = "text"      # 원문 대조 방법을 정함
    required:bool = False                       # True 면 찾지 못했을 때 확인 칸에 알림
    multiple:bool = False                       # True 면 값 여러 개를 모두 적음


# 칸 목록 (파일에서 읽었거나 사용자가 말로 준 것)
class FieldSchema(BaseModel):
    name:str                                    # '계약서' ('' 이면 말로 준 임시 목록)
    description:str = ""
    fields:list[FieldDef]


# 뽑은 값 하나와 근거
class FieldValue(BaseModel):
    field:str                                   # 칸 이름
    value:str = ""                              # 문서에 적힌 글
    status:Literal["ok", "check", "missing"] = "missing"        # 맞음(원문에 있음) · 확인 필요(원문에서 찾지 못함) · 찾지 못함
    doc_title:str = ""
    page_from:int | None = None                 # 쪽은 PDF 만 있음
    page_to:int | None = None
    path:list[str] = []                         # 절 경로 ['제2장 대금', '제3조 (계약금액)']
    chunk_no:int | None = None                  # 근거 조각 번호
    note:str = ""                               # '원문에서 찾지 못함' · '값이 2개'
    parts:list[str] = []                        # [bong][2026-12-29] 값 여러 개를 모두 적는 칸(multiple)의 값 하나하나 (DA-035)


# 문서 하나의 결과
class DocExtraction(BaseModel):
    source:str                                  # 파일 경로 또는 'd_…'
    title:str
    values:list[FieldValue] = []
    warnings:list[str] = []                     # 'OCR 부분 10/37쪽 (상한)' · 읽기 실패 까닭
    failed:bool = False                         # True 면 이 문서는 읽지 못함
    # [bong][2026-12-29] 색인에 저장할 때 씀 (DA-035). 색인의 글과 뽑은 글이 같을 때만 doc_id 가 있음
    doc_id:str = ""
    content_hash:str = ""
    is_won:bool = False                         # [bong][2026-12-29] True 면 '원' 없는 숫자를 원으로 읽음 (문서에 천원 단위 · 외화 표시가 없음)


# 한 번 뽑은 결과 전체 (칸 이름은 pydantic 의 schema 와 겹치지 않게 field_schema)
class ExtractionTable(BaseModel):
    field_schema:FieldSchema
    docs:list[DocExtraction] = []

    # 결과 개수 -out: {'ok': 12, 'check': 2, 'missing': 1, 'failed': 0}
    def counts(self)->dict[str, int]:
        result = {"ok": 0, "check": 0, "missing": 0, "failed": 0}
        for doc in self.docs:
            if doc.failed:
                result["failed"] += 1
                continue
            for value in doc.values:
                result[value.status] += 1
        return result


#######################################################################################################
# [bong][2026-12-29] 색인에 저장한 추출 값 · 조건으로 찾기 (DA-035)
#######################################################################################################
# 저장한 값 하나
class FieldRecord(BaseModel):
    doc_id:str                                  # 'd_3fa…'
    content_hash:str                            # 저장할 때의 문서 지문 => 지금 문서와 다르면 낡은 값
    schema_name:str = ""                        # 칸 목록 이름 ('' 이면 말로 준 칸)
    field:str                                   # '계약금액'
    kind:str                                    # money · date · period · person · text
    value:str                                   # 문서에 적힌 글 '1억 2천만원'
    norm_num:int | None = None                  # 금액 (원)
    norm_from:str | None = None                 # 날짜 · 기간의 시작 '2026-01-01'
    norm_to:str | None = None
    chunk_no:int | None = None                  # 근거 자리
    page_from:int | None = None
    page_to:int | None = None
    path:list[str] = []
    acl_groups:list[str] = []                   # 저장할 때의 보기 그룹 (기록용. 찾을 때는 지금 문서 행의 것을 봄)
    saved_at:str = ""


# 조건 하나 => 조건 글을 읽은 결과
class FieldFilter(BaseModel):
    field:str
    kind:Literal["money", "date", "period"]
    side:Literal["", "from", "to"] = ""         # 기간의 어느 쪽
    op:Literal["eq", "gte", "lte", "between"]
    values:list[int | str]                      # 금액(원) 또는 '2027-01-01'. between 이면 둘


# 조건에 맞는 문서 하나
class FieldMatch(BaseModel):
    doc_id:str
    title:str
    values:list[FieldRecord] = []               # 조건에 쓰인 칸의 값


class FieldSearchResult(BaseModel):
    error:str = ""                              # 조건이 틀린 까닭 ('' 이면 찾음)
    filters:list[FieldFilter] = []
    matches:list[FieldMatch] = []
    stale_titles:list[str] = []                 # 저장한 뒤 문서가 바뀌어 뺀 것
    unknown_titles:list[str] = []               # 값이 없거나 정규화하지 못해 모르는 것


#######################################################################################################
# [bong][2027-01-01] 다 그린 그림을 살펴본 결과 (DA-045 US5) => 알리는 데만 쓰고, 저절로 지우거나 다시 그리지 않음
#######################################################################################################
class ImageCheck(BaseModel):
    seen:str = ""                               # 모델이 본 것
    has_text:bool | None = None                 # 글자처럼 보이는 것이 있는지 (None = 못 봄)
    fits:bool | None = None                     # 부탁한 그림과 맞는지 (None = 못 봄)
    reason:str = ""                             # 못 본 까닭 ('' 이면 봤음)
