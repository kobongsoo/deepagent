#----------------------------------------------------------------------
# 포트 — 블록이 바깥(모델 서버 · DB · 파서)과 이야기하는 모양
# - 실제 구현은 da_adapters 에 있고, 조립기(da_app)가 만들어 블록에 넣어 준다
#   => 서버를 바꿔도 블록 코드는 그대로다
#----------------------------------------------------------------------
from typing import Callable, Protocol

from .contracts import (DocumentText, FieldRecord, FieldSearchResult, FileIndexState, FileText, GradeNote, ImageCheck, IndexReport, MediaFile, MediaResult, MpowerFolders, MpowerListing,
                        MpowerSnapshot, ParsedDoc, ScanVerdict, SceneView, SearchHit, SearchResult, SimilarResult)

__all__ = ["FileScanner", "DocParser", "Embedder", "Reranker", "DocStore", "DocSearch", "MediaSearch", "SceneReader", "DocIndexer", "MpowerReader",
           "MpowerSource", "MpowerGate", "MpowerSaver", "GradeChecker", "FieldReader", "ExtractDesk", "FieldIndex", "FieldSearch", "ImageChecker"]


# 문서 파서 — 파일 → Markdown + 청크
class DocParser(Protocol):
    # 결과를 바꾸는 값들(파서 판 · 청킹 옵션) => 달라지면 다시 색인한다
    def fingerprint(self)->str: ...
    # 실패하면 PortError('parser', 이유)
    async def parse(self, path:str)->ParsedDoc: ...
    # 글만 뽑기. 시간이 넘으면 파싱을 실제로 끝낸다 (실패하면 PortError('parser', 이유))
    async def read_text(self, path:str, timeout_sec:float, max_ocr_pages:int)->FileText: ...


# 임베딩 — 글 → 벡터
class Embedder(Protocol):
    model_name:str
    dim:int
    async def embed(self, texts:list[str])->list[list[float]]: ...


# 리랭커 — (질의, 글) 마다 관련 점수 (texts 와 같은 순서)
class Reranker(Protocol):
    async def rerank(self, query:str, texts:list[str])->list[float]: ...


# 문서 저장소
class DocStore(Protocol):
    async def ensure_schema(self, dim:int)->None: ...
    async def list_documents(self)->dict[str, dict]: ...                # {doc_id: 문서 행}
    async def replace_document(self, document:dict, chunks:list[dict], markdown:str)->None: ...
    async def mark_failed(self, document:dict)->None: ...
    async def remove_document(self, doc_id:str)->None: ...
    async def wait_searchable(self, doc_id:str, rev:str, chunk_count:int, vector:list[float], timeout_sec:float)->bool: ...
    async def acquire_lock(self, owner:str, lease_sec:float)->bool: ...
    async def release_lock(self, owner:str)->None: ...
    async def has_chunks(self)->bool: ...
    # excluded = 뺄 문서 id. allowed = 볼 수 있는 것들. 저장소를 만들 때 정한 칸(회사 문서는 acl_groups)이 이 안에 있는 청크만 준다
    async def vector_search(self, vector:list[float], allowed:list[str], limit:int, excluded:list[str]=(), included:list[str] | None=None)->list[SearchHit]: ...
    async def text_search(self, query:str, allowed:list[str], limit:int, excluded:list[str]=(), included:list[str] | None=None)->list[SearchHit]: ...
    async def allowed_values(self)->list[str]: ...                       # 저장된 청크의 거르는 칸에 있는 값들
    async def get_document(self, doc_id:str)->dict | None: ...
    async def get_markdown(self, doc_id:str)->str: ...
    async def get_chunks(self, doc_id:str, section_id:int | None=None, page:int | None=None)->list[SearchHit]: ...


# 문서 검색 (da_retrieve 가 구현)
class DocSearch(Protocol):
    async def search(self, query:str, top_k:int, groups:list[str], included:list[str] | None=None)->SearchResult: ...      # included = 이 문서들 안에서만 (DA-035, UNI-INDEX 는 아직 못 함)
    async def get_document(self, doc_id:str, groups:list[str], section_id:int | None=None, page:int | None=None,
                           offset:int=0, max_chars:int=8000)->DocumentText: ...
    # 파일이 색인돼 있는지 · 권한이 있는지 (path = canonical_path 결과)
    async def check_file(self, path:str, content_hash:str, groups:list[str])->FileIndexState: ...
    # [bong][2026-12-22] 조각마다 질문과 관련 있는 확률 · 조각을 같은 절로 넓히기 (안 되면 None, DA-001 T020c · T020d)
    async def judge_relevance(self, query:str, hits:list[SearchHit])->list[float] | None: ...
    async def expand_sections(self, hits:list[SearchHit], max_tokens:int, total_max_tokens:int)->list[SearchHit] | None: ...


# [bong][2026-12-24] 도면 · 사진 찾기 (UNI-INDEX 가 구현, UI-001 2단계). 실패하면 PortError
class MediaSearch(Protocol):
    async def find_media(self, query:str, top_k:int, groups:list[str])->MediaResult: ...
    async def find_similar(self, path:str, top_k:int, groups:list[str], kinds:list[str] | None=None)->SimilarResult: ...
    # [bong][2026-12-27] 색인한 원본 파일 찾기 (DA-030). 없거나 볼 수 없으면 둘 다 None => 있다는 것도 알리지 않음
    async def media_file(self, doc_id:str, groups:list[str])->MediaFile | None: ...


# [bong][2026-12-27] 동영상의 장면 몇 장을 모델에 보이고 본 내용을 글로 받기 (DA-030). 실패하면 PortError
# => 권한 · 파일이 바뀌었는지는 부르는 쪽이 먼저 확인한다
class SceneReader(Protocol):
    # around_sec = 볼 시간(초, None 이면 전체에서 고르게), hides_identity = True 면 사람의 이름이 나올 수 없는 방법으로 봄
    async def look(self, path:str, question:str, around_sec:float | None=None, hides_identity:bool=False)->SceneView: ...


# [bong][2026-12-30] 파일 안전 검사 (da_scan 이 구현, DA-039). 꺼져 있으면 None 을 줌
class FileScanner(Protocol):
    def fingerprint(self)->str: ...                                             # 결과를 바꾸는 값들
    async def scan(self, path:str, content_hash:str)->ScanVerdict: ...          # 실패해도 예외 대신 판정
    async def describe(self)->dict: ...                                         # {'engines': […], 'notices': […], 'stop': 시작하면 안 되는 까닭}


# 문서 색인 (da_index 가 구현)
class DocIndexer(Protocol):
    def scan(self, path:str)->list[str]: ...
    async def index(self, path:str, groups:list[str], force:bool=False, prune:bool=False, timeout_sec:float=0,
                    on_progress:Callable[[str], None] | None=None)->IndexReport: ...


# [bong][2026-12-19] 문서중앙화 둘러보기 · 찾기 · 읽기 (DA-005 2단계) — 모델이 읽을 글을 돌려준다
# => 커넥터 프로그램에 시킨다 (ConnectorReader). 서버에 바로 묻는 길은 없앴다 (DA-007)
class MpowerReader(Protocol):
    async def list_folder(self, folder:str="", offset:int=0)->str: ...
    async def search(self, query:str, folder:str="", in_content:bool=False)->str: ...
    async def read(self, file:str, offset:int=0)->str: ...


# [bong][2026-12-20] 문서중앙화의 내 폴더에 새 파일 저장 (커넥터의 MC-001) — 사용자가 확인 화면에서 정할 때까지 기다린다
# => 실패해도 예외 대신 모델이 읽을 글('오류: …')을 준다
class MpowerSaver(Protocol):
    async def save_new(self, folder:str, name:str, data:bytes)->str: ...
    # [bong][2027-01-01] 차트 · 그림 · 도식이 든 파일을 받는 커넥터인지 (DA-009 US17) => 없거나 False 면 예전의 단순한 파일을 보냄
    async def takes_pictures(self)->bool: ...


# [bong][2026-12-19] 문서중앙화에서 색인할 파일 받기 (DA-006) — 색인을 허락받은 연결만 된다
# => 실패하면 MpowerError. 그 폴더 · 파일만의 문제면 code 가 'refused', 나머지는 서버 · 연결 문제
class MpowerSource(Protocol):
    async def index_list(self, folder:str)->MpowerListing: ...
    async def index_snapshot(self, folders:list[str])->MpowerSnapshot: ...          # 고른 폴더들의 지금 모습
    async def index_file(self, folder_key:str, file_id:str)->bytes: ...


# [bong][2026-12-19] 지금의 권한을 서버에 묻기 (DA-006) — 실패하면 MpowerError, 그때는 찾은 글을 모두 버려야 한다
class MpowerGate(Protocol):
    async def index_folders(self, folder:str="")->MpowerFolders: ...
    async def index_check(self, files:list[tuple[str, str]])->list[tuple[str, str]]: ...       # (폴더, 파일) 중 읽어도 되는 것


# [bong][2026-12-23] 저장할 글의 보안 등급 미리 보기 (DA-015) — 실패해도 예외 대신 grade='unknown'
class GradeChecker(Protocol):
    async def check(self, text:str, client_ref:str="")->GradeNote: ...


# [bong][2026-12-28] 문서 조각에서 칸의 값을 JSON 으로 받기 (DA-031). 실패하면 PortError, JSON 이 두 번 깨지면 {}가 아니라 PortError
class FieldReader(Protocol):
    # chunks = ['[1] …', …], schema = 받을 JSON 의 모양(JSON Schema), rules = 지시문 -out: {'계약금액': [{'value': …, 'chunk': 1}]}
    async def read(self, chunks:list[str], schema:dict, rules:str, timeout_sec:float)->dict: ...


# [bong][2026-12-28] 추출 블록이 쓰는 파일 · 저장 · 값 견주기 (DA-031)
# => 다른 블록에 이미 있는 규칙(읽기 폴더 · 덮어쓰기 없음 · 금액 표기)을 조립기가 묶어 줌. 블록끼리 서로 import 하지 않게
class ExtractDesk(Protocol):
    def find_files(self, target:str)->tuple[list[str], str]: ...                # (읽어도 되는 파일들, 못 찾은 까닭)
    def content_hash(self, path:str)->str: ...
    def check_name(self, file_name:str)->tuple[str, str, str]: ...              # (저장할 이름, 전체 경로, 거부 이유)
    def save_table(self, name:str, markdown:str)->str: ...                      # 저장한 경로 (같은 이름이 있으면 FileExistsError)
    def value_facts(self, text:str)->list: ...                                  # 뽑은 값 속의 금액 · 날짜 · 퍼센트
    def source_facts(self, text:str)->list: ...                                 # 원문 속의 것 (넉넉히)
    def is_same_fact(self, a, b)->bool: ...


# [bong][2026-12-29] 추출 값 저장소 (DA-035) => 권한 · 낡음은 FieldFinder 가 문서 행으로 판정
class FieldIndex(Protocol):
    async def save_fields(self, records:list[FieldRecord])->None: ...                   # 같은 문서 · 같은 칸의 앞 값은 바꿈
    async def find_fields(self, fields:list[str] | None=None, doc_ids:list[str] | None=None)->list[FieldRecord]: ...
    async def field_documents(self, doc_ids:list[str])->dict[str, dict]: ...            # {doc_id: title · content_hash · acl_groups}
    async def remove_fields(self, doc_id:str)->None: ...


# 조건으로 문서 찾기 (추출 블록이 만들고 검색 블록도 함께 씀)
class FieldSearch(Protocol):
    async def find(self, filters:str, groups:list[str])->FieldSearchResult: ...


# [bong][2027-01-01] 다 그린 그림 살펴보기 (DA-045 US5) — 실패해도 예외 대신 reason 에 까닭
class ImageChecker(Protocol):
    async def check(self, data:bytes, description:str)->ImageCheck: ...
