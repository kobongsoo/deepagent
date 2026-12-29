#----------------------------------------------------------------------
# MongoDB 저장소 — DocStore 포트 구현
# - 설치 : pip install pymongo
# - 서버 : MongoDB Atlas Local ($vectorSearch · $search 가 있어야 함)
# - 컬렉션
#     documents : 문서마다 한 줄 (지문 · 상태 · ACL)
#     chunks    : 청크 글 + 벡터
#     texts     : 문서 전체 Markdown (원문 열기용)
#     locks     : 색인이 동시에 돌지 않게 하는 잠금
#     fields    : 서식 문서에서 뽑아 저장한 값 (DA-035, 처음 저장할 때 생김)
# - 검색 인덱스 : chunks_vec (벡터) · chunks_text (한국어 전문)
#----------------------------------------------------------------------
import asyncio
import time
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from pymongo import AsyncMongoClient
from pymongo.errors import DuplicateKeyError, OperationFailure, PyMongoError
from pymongo.operations import SearchIndexModel

from da_core import FieldRecord, PortError, SearchHit

__all__ = ["MongoDocStore", "is_local_mongo", "opens_without_login"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
VECTOR_INDEX = "chunks_vec"
TEXT_INDEX = "chunks_text"
KOREAN_ANALYZER = "lucene.korean"           # 한국어 형태소 분석기 (nori)
LOCK_ID = "index"                           # 잠금 문서 id
MAX_MARKDOWN_BYTES = 12 * 1024 * 1024       # MongoDB 문서 하나 상한이 16MB => 넘는 Markdown 은 저장 안 함 (청크로 대신)
INDEX_READY_TIMEOUT = 180                   # 검색 인덱스가 준비될 때까지 기다리는 최대 시간(초)


# pymongo 오류 → PortError (서버 구성 설명이 길게 붙으므로 앞부분만)
def _mongo_error(error:Exception)->PortError:
    short_text = str(error).split(" (configured timeouts")[0][:300]
    return PortError("mongo", f'{type(error).__name__}: {short_text}')


#----------------------------------------------------------------------
# [bong][2026-12-19] 이 컴퓨터 안의 DB 인지 (DA-006 FR-019) => 다른 컴퓨터면 디스크가 암호화됐는지 볼 수 없다
# -in : uri = 'mongodb://사용자:비밀번호@127.0.0.1:27018/?directConnection=true'
#----------------------------------------------------------------------
def is_local_mongo(uri:str)->bool:
    parts = urlsplit(uri)
    if parts.scheme != "mongodb":                       # 'mongodb+srv' 는 밖의 서버
        return False
    hosts = parts.netloc.rsplit("@", 1)[-1].split(",")
    for host in hosts:
        name = "::1" if host.startswith("[::1]") else host.split(":")[0].lower()
        if name not in ["localhost", "127.0.0.1", "::1"]:
            return False
    return True


#----------------------------------------------------------------------
# [bong][2026-12-19] 아이디 · 비밀번호 없이도 열리는 DB 인지 (DA-006 FR-019)
# => 설정에 비밀번호가 있어도 DB 가 확인하지 않을 수 있으므로, 빼고 접속해 본다
# -out: True = 로그인 없이 열림 (DB 가 답하지 않으면 PortError)
#----------------------------------------------------------------------
async def opens_without_login(uri:str)->bool:
    parts = urlsplit(uri)
    options = [(name, value) for name, value in parse_qsl(parts.query) if not name.lower().startswith("auth")]
    bare_uri = urlunsplit((parts.scheme, parts.netloc.rsplit("@", 1)[-1], "/", urlencode(options), ""))
    client = AsyncMongoClient(bare_uri, serverSelectionTimeoutMS=5000)
    try:
        await client.admin.command("listDatabases", nameOnly=True)
        return True
    except OperationFailure as e:
        if e.code in [13, 18]:                          # 13 = 로그인이 필요함, 18 = 로그인 실패
            return False
        raise _mongo_error(e) from e
    except PyMongoError as e:
        raise _mongo_error(e) from e
    finally:
        await client.close()


class MongoDocStore:

    #------------------------------------------------------------------
    # 클래스 초기화
    # -in : uri = 'mongodb://127.0.0.1:27017/?directConnection=true', db = 'deepagent'
    # -option : num_candidates = 벡터 검색이 훑는 후보 수 (default=300, 클수록 정확하고 느림)
    # -option : allow_field = 검색할 때 거를 청크의 칸 (default='acl_groups')     [bong][2026-12-19]
    #           => 문서중앙화 색인은 권한을 저장하지 않으므로 'folder_key'(폴더 ID)로 거른다 (DA-006)
    #------------------------------------------------------------------
    def __init__(self, uri:str, db:str, num_candidates:int=300, allow_field:str="acl_groups"):
        self.client = AsyncMongoClient(uri, serverSelectionTimeoutMS=5000)
        self.db = self.client[db]
        self.db_name = db
        self.num_candidates = num_candidates
        self.allow_field = allow_field

    async def aclose(self):
        await self.client.close()

    # 서버가 살아 있는지 (안 되면 PortError)
    async def ping(self):
        try:
            await self.client.admin.command("ping")
        except PyMongoError as e:
            raise _mongo_error(e) from e

    #==================================================================
    # 1부. 준비
    #==================================================================

    #------------------------------------------------------------------
    # 컬렉션 · 인덱스 만들기 (있으면 그대로)
    # -in : dim = 1024 (벡터 차원)
    #------------------------------------------------------------------
    async def ensure_schema(self, dim:int)->None:
        try:
            existing = await self.db.list_collection_names()
            for name in ["documents", "chunks", "texts", "locks"]:
                if name not in existing:
                    await self.db.create_collection(name)
            await self.db["chunks"].create_index([("doc_id", 1), ("no", 1)])
            await self._ensure_search_indexes(dim=dim)
        except PyMongoError as e:
            raise _mongo_error(e) from e

    async def _ensure_search_indexes(self, dim:int):
        indexes = await self._search_indexes()
        models:list = []
        if VECTOR_INDEX not in indexes:
            definition = {"fields": [
                {"type": "vector", "path": "embedding", "numDimensions": dim, "similarity": "cosine"},
                {"type": "filter", "path": self.allow_field},       # 볼 수 있는 범위는 검색 안에서 거른다
                {"type": "filter", "path": "doc_id"},
                {"type": "filter", "path": "rev"},              # 어느 색인 실행에서 넣었는지 => 반영 확인용
            ]}
            models.append(SearchIndexModel(definition=definition, name=VECTOR_INDEX, type="vectorSearch"))
        if TEXT_INDEX not in indexes:
            definition = {"mappings": {"dynamic": False, "fields": {
                "text": {"type": "string", "analyzer": KOREAN_ANALYZER},
                "doc_title": {"type": "string", "analyzer": KOREAN_ANALYZER},
                self.allow_field: {"type": "token"},
                "doc_id": {"type": "token"},
                "rev": {"type": "token"},
            }}}
            models.append(SearchIndexModel(definition=definition, name=TEXT_INDEX, type="search"))
        if len(models) > 0:
            await self.db["chunks"].create_search_indexes(models)

        # 둘 다 검색할 수 있게 될 때까지 기다림
        deadline = time.monotonic() + INDEX_READY_TIMEOUT
        while time.monotonic() < deadline:
            indexes = await self._search_indexes()
            vector_ready = indexes.get(VECTOR_INDEX, False)
            text_ready = indexes.get(TEXT_INDEX, False)
            if vector_ready and text_ready:
                return
            await asyncio.sleep(1)
        raise PortError("mongo", f'검색 인덱스가 {INDEX_READY_TIMEOUT}초 안에 준비되지 않음')

    # 검색 인덱스 이름 → 쓸 수 있는지
    async def _search_indexes(self)->dict:
        ready_by_name:dict = {}
        cursor = await self.db["chunks"].list_search_indexes()
        async for row in cursor:
            ready_by_name[row["name"]] = bool(row.get("queryable"))
        return ready_by_name

    #==================================================================
    # 2부. 색인 잠금 => 같은 DB 의 색인은 한 번에 하나만
    #==================================================================

    #------------------------------------------------------------------
    # 잠금 얻기 · 늘리기 (같은 owner 가 다시 부르면 기한만 늘어남)
    # -in : owner = 이번 실행 id, lease_sec = 기한(초) => 프로그램이 죽어도 기한이 지나면 풀린다
    # -out: ok:bool = False 면 다른 색인이 돌고 있음
    #------------------------------------------------------------------
    async def acquire_lock(self, owner:str, lease_sec:float)->bool:
        now = datetime.now(timezone.utc)
        usable = {"_id": LOCK_ID, "$or": [{"owner": owner}, {"expires_at": {"$lt": now}}]}
        new_value = {"$set": {"owner": owner, "expires_at": now + timedelta(seconds=lease_sec)}}
        try:
            await self.db["locks"].update_one(usable, new_value, upsert=True)
            return True
        except DuplicateKeyError:           # 남이 잡은 잠금이 있어 새로 못 넣음
            return False
        except PyMongoError as e:
            raise _mongo_error(e) from e

    async def release_lock(self, owner:str)->None:
        try:
            await self.db["locks"].delete_one({"_id": LOCK_ID, "owner": owner})
        except PyMongoError:
            pass                            # 못 지워도 기한이 지나면 풀린다

    #==================================================================
    # 3부. 쓰기
    #==================================================================

    async def list_documents(self)->dict[str, dict]:
        rows:dict = {}
        try:
            async for row in self.db["documents"].find({}):
                rows[row["_id"]] = row
        except PyMongoError as e:
            raise _mongo_error(e) from e
        return rows

    #------------------------------------------------------------------
    # 문서 하나 통째로 바꾸기 => 트랜잭션이라 중간에 실패하면 예전 색인이 그대로 남는다
    # -in : document = documents 행 (_id = doc_id), chunks = chunks 행 목록, markdown = 문서 전체 글
    #------------------------------------------------------------------
    async def replace_document(self, document:dict, chunks:list[dict], markdown:str)->None:
        doc_id = document["_id"]
        has_small_markdown = len(markdown.encode("utf-8")) <= MAX_MARKDOWN_BYTES

        async def write_all(session):
            await self.db["chunks"].delete_many({"doc_id": doc_id}, session=session)
            await self.db["texts"].delete_many({"_id": doc_id}, session=session)
            await self.db["chunks"].insert_many(chunks, session=session)
            if markdown and has_small_markdown:
                await self.db["texts"].insert_one({"_id": doc_id, "markdown": markdown}, session=session)
            await self.db["documents"].replace_one({"_id": doc_id}, document, upsert=True, session=session)

        try:
            async with self.client.start_session() as session:
                await session.with_transaction(write_all)
        except PyMongoError as e:
            raise _mongo_error(e) from e

    # 실패한 문서 적기 => 예전에 잘 들어간 청크가 있으면 그대로 두고 상태 · 이유만 바꾼다
    async def mark_failed(self, document:dict)->None:
        fields = dict(document)
        doc_id = fields.pop("_id")
        try:
            await self.db["documents"].update_one({"_id": doc_id}, {"$set": fields}, upsert=True)
        except PyMongoError as e:
            raise _mongo_error(e) from e

    async def remove_document(self, doc_id:str)->None:
        try:
            await self.db["chunks"].delete_many({"doc_id": doc_id})
            await self.db["texts"].delete_one({"_id": doc_id})
            await self.db["fields"].delete_many({"doc_id": doc_id})     # [bong][2026-12-29] 저장한 추출 값도 함께 (DA-035 FR-014)
            await self.db["documents"].delete_one({"_id": doc_id})
        except PyMongoError as e:
            raise _mongo_error(e) from e

    #------------------------------------------------------------------
    # 새 청크가 벡터 · 전문 검색에 모두 나올 때까지 기다림
    # => 검색 인덱스는 저장 뒤 조금 늦게 따라온다. 저장 순서대로 반영되므로 마지막 문서만 확인하면 된다
    # -in : doc_id · rev · chunk_count = 마지막에 넣은 문서, vector = 그 문서 청크 벡터 하나
    # -out: ok:bool = 시간 안에 확인됐는지
    #------------------------------------------------------------------
    async def wait_searchable(self, doc_id:str, rev:str, chunk_count:int, vector:list[float],
                              timeout_sec:float)->bool:
        text_stage = {"$search": {"index": TEXT_INDEX, "compound": {"filter": [
            {"equals": {"path": "doc_id", "value": doc_id}}, {"equals": {"path": "rev", "value": rev}}]}}}
        vector_stage = {"$vectorSearch": {"index": VECTOR_INDEX, "path": "embedding", "queryVector": vector,
                                          "exact": True, "limit": max(chunk_count, 1),
                                          "filter": {"$and": [{"doc_id": doc_id}, {"rev": rev}]}}}
        deadline = time.monotonic() + timeout_sec
        while time.monotonic() < deadline:
            text_count = await self._count(text_stage)
            vector_count = await self._count(vector_stage)
            if text_count >= chunk_count and vector_count >= chunk_count:
                return True
            await asyncio.sleep(0.5)
        return False

    async def _count(self, stage:dict)->int:
        try:
            cursor = await self.db["chunks"].aggregate([stage, {"$count": "count"}])
            async for row in cursor:
                return row["count"]
        except PyMongoError as e:
            raise _mongo_error(e) from e
        return 0

    #==================================================================
    # 4부. 읽기
    #==================================================================

    async def has_chunks(self)->bool:
        try:
            return await self.db["chunks"].find_one({}, {"_id": 1}) is not None
        except PyMongoError as e:
            raise _mongo_error(e) from e

    #------------------------------------------------------------------
    # 벡터 검색 (뜻이 비슷한 청크)
    # -in : vector = 질의 벡터, allowed = ['all'], limit = 30
    #------------------------------------------------------------------
    async def vector_search(self, vector:list[float], allowed:list[str], limit:int, excluded:list[str]=(),
                            included:list[str] | None=None)->list[SearchHit]:
        if included is not None and len(included) == 0:     # [bong][2026-12-29] 조건에 맞는 문서가 없음 (DA-035)
            return []
        if len(allowed) == 0:           # [bong][2026-12-19] 볼 수 있는 것이 없음 => 빈 목록으로 거르면 MongoDB 가 오류를 냄
            return []
        condition:dict = {self.allow_field: {"$in": allowed}}
        if len(excluded) > 0:           # [bong][2026-12-19] 뺄 문서 (DA-006 FR-008)
            condition = {"$and": [condition, {"doc_id": {"$nin": list(excluded)}}]}
        if included is not None:        # [bong][2026-12-29] 이 문서들 안에서만 (DA-035)
            condition = {"$and": [condition, {"doc_id": {"$in": list(included)}}]}
        stage = {"$vectorSearch": {"index": VECTOR_INDEX, "path": "embedding", "queryVector": vector,
                                   "numCandidates": max(self.num_candidates, limit), "limit": limit,
                                   "filter": condition}}
        return await self._search(stage=stage, limit=limit, score_name="vectorSearchScore")

    #------------------------------------------------------------------
    # 전문 검색 (같은 낱말이 있는 청크, 한국어 형태소)
    #------------------------------------------------------------------
    async def text_search(self, query:str, allowed:list[str], limit:int, excluded:list[str]=(),
                            included:list[str] | None=None)->list[SearchHit]:
        if included is not None and len(included) == 0:     # [bong][2026-12-29] 조건에 맞는 문서가 없음 (DA-035)
            return []
        if len(allowed) == 0:           # [bong][2026-12-19] 볼 수 있는 것이 없음 => 빈 목록으로 거르면 MongoDB 가 오류를 냄
            return []
        stage = {"$search": {"index": TEXT_INDEX, "compound": {
            "must": [{"text": {"query": query, "path": ["text", "doc_title"]}}],
            "filter": [{"in": {"path": self.allow_field, "value": allowed}}]}}}
        if len(excluded) > 0:
            stage["$search"]["compound"]["mustNot"] = [{"in": {"path": "doc_id", "value": list(excluded)}}]
        if included is not None:        # [bong][2026-12-29] DA-035
            stage["$search"]["compound"]["filter"].append({"in": {"path": "doc_id", "value": list(included)}})
        return await self._search(stage=stage, limit=limit, score_name="searchScore")

    async def _search(self, stage:dict, limit:int, score_name:str)->list[SearchHit]:
        pipeline = [stage, {"$limit": limit}, {"$set": {"score": {"$meta": score_name}}}, {"$unset": "embedding"}]
        hits:list = []
        try:
            cursor = await self.db["chunks"].aggregate(pipeline)
            async for row in cursor:
                hits.append(_row_to_hit(row))
        except PyMongoError as e:
            raise _mongo_error(e) from e
        return hits

    # [bong][2026-12-19] 거르는 칸에 들어 있는 값들 => 색인한 폴더를 아는 데 쓴다 (DA-006)
    async def allowed_values(self)->list[str]:
        try:
            return await self.db["chunks"].distinct(self.allow_field)
        except PyMongoError as e:
            raise _mongo_error(e) from e

    async def get_document(self, doc_id:str)->dict | None:
        try:
            return await self.db["documents"].find_one({"_id": doc_id})
        except PyMongoError as e:
            raise _mongo_error(e) from e

    # 문서 전체 Markdown (없으면 '')
    async def get_markdown(self, doc_id:str)->str:
        try:
            row = await self.db["texts"].find_one({"_id": doc_id})
        except PyMongoError as e:
            raise _mongo_error(e) from e
        if row is None:
            return ""
        return row["markdown"]

    #------------------------------------------------------------------
    # 문서의 청크를 번호순으로
    # -option : section_id = 그 절만, page = 그 쪽에 걸친 것만
    #------------------------------------------------------------------
    async def get_chunks(self, doc_id:str, section_id:int | None=None, page:int | None=None)->list[SearchHit]:
        condition:dict = {"doc_id": doc_id}
        if section_id is not None:
            condition["section_id"] = section_id
        if page is not None:
            condition["page_from"] = {"$ne": None, "$lte": page}
            condition["page_to"] = {"$ne": None, "$gte": page}
        hits:list = []
        try:
            async for row in self.db["chunks"].find(condition, {"embedding": 0}).sort("no", 1):
                hits.append(_row_to_hit(row))
        except PyMongoError as e:
            raise _mongo_error(e) from e
        return hits


    #==================================================================
    # [bong][2026-12-29] 5부. 서식 문서에서 뽑아 저장한 값 (FieldIndex 포트, DA-035)
    # => documents 행에 넣지 않음 : 다시 색인하면 그 행을 통째로 바꿔 값이 사라짐
    #==================================================================

    #------------------------------------------------------------------
    # 값 저장 => 같은 문서 · 같은 칸의 앞 값은 지우고 새로 넣음. 한 묶음이라 중간에 실패하면 앞 값이 그대로 남음
    #------------------------------------------------------------------
    async def save_fields(self, records:list[FieldRecord])->None:
        rows:list = []
        pairs:dict = {}                         # (문서, 칸) → 넣은 값 수
        for record in records:
            number = pairs.get((record.doc_id, record.field), 0)
            pairs[(record.doc_id, record.field)] = number + 1
            row = record.model_dump()
            row["schema"] = row.pop("schema_name")
            rows.append({"_id": f'{record.doc_id}:{record.schema_name}:{record.field}:{number}', **row})
        if len(rows) == 0:
            return

        async def write_all(session):
            for doc_id, field in pairs:
                await self.db["fields"].delete_many({"doc_id": doc_id, "field": field}, session=session)
            await self.db["fields"].insert_many(rows, session=session)

        try:
            await self.db["fields"].create_index([("doc_id", 1), ("field", 1)])       # 있으면 그대로. 컬렉션도 이때 생김
            await self.db["fields"].create_index([("field", 1)])
            async with self.client.start_session() as session:
                await session.with_transaction(write_all)
        except PyMongoError as e:
            raise _mongo_error(e) from e

    #------------------------------------------------------------------
    # 저장한 값 읽기 => 조건 견주기는 FieldFinder 가 함 (모르는 값 · 낡은 값도 세어 알려야 해서 DB 에서 미리 거르지 않음)
    # -option : fields = 이 칸들만, doc_ids = 이 문서들만 (default=None → 모두)
    #------------------------------------------------------------------
    async def find_fields(self, fields:list[str] | None=None, doc_ids:list[str] | None=None)->list[FieldRecord]:
        condition:dict = {}
        if fields is not None:
            condition["field"] = {"$in": list(fields)}
        if doc_ids is not None:
            condition["doc_id"] = {"$in": list(doc_ids)}
        records:list = []
        try:
            async for row in self.db["fields"].find(condition):
                row.pop("_id")
                records.append(FieldRecord(schema_name=row.pop("schema", ""), **row))
        except PyMongoError as e:
            raise _mongo_error(e) from e
        return records

    # 문서 행에서 권한 · 지문 · 제목만 (없는 문서는 빠짐)
    async def field_documents(self, doc_ids:list[str])->dict[str, dict]:
        rows:dict = {}
        try:
            async for row in self.db["documents"].find({"_id": {"$in": list(doc_ids)}}, {"title": 1, "content_hash": 1, "acl_groups": 1}):
                rows[row["_id"]] = row
        except PyMongoError as e:
            raise _mongo_error(e) from e
        return rows

    async def remove_fields(self, doc_id:str)->None:
        try:
            await self.db["fields"].delete_many({"doc_id": doc_id})
        except PyMongoError as e:
            raise _mongo_error(e) from e


#----------------------------------------------------------------------
# chunks 행 → SearchHit
#----------------------------------------------------------------------
def _row_to_hit(row:dict)->SearchHit:
    return SearchHit(chunk_id=row["_id"], doc_id=row["doc_id"], title=row.get("doc_title", ""),
                     path=row.get("path") or [], section_id=row.get("section_id"), page_from=row.get("page_from"),
                     page_to=row.get("page_to"), text=row.get("text", ""), body_hash=row.get("body_hash", ""),
                     score=float(row.get("score") or 0.0), folder_key=row.get("folder_key", ""),
                     file_id=row.get("file_id", ""), tokens=int(row.get("tokens") or 0))
