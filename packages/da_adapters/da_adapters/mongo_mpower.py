#----------------------------------------------------------------------
# 문서중앙화 색인 저장소 — 회사 문서 저장소에 '고른 폴더' 기록과 위치 고치기 · 지우기를 더한 것 (DA-006)
# - 사용자마다 DB 가 따로다. 권한 값이나 '권한이 없어졌다'는 표시는 어디에도 두지 않는다 (FR-002 · 020)
# - folders : 사용자가 색인하겠다고 고른 폴더 {_id: '0:N2026…', folder_path, added_at, synced_at}
#----------------------------------------------------------------------
import re

from pymongo import AsyncMongoClient       # pip install pymongo
from pymongo.errors import PyMongoError

from .mongo_store import MongoDocStore, _mongo_error

__all__ = ["MongoMpowerStore", "drop_mpower_databases", "find_mpower_databases"]


#----------------------------------------------------------------------
# 이 컴퓨터에 있는 문서중앙화 색인 DB 들 (모든 사용자)
# -in : prefix = 'deepagent_mpower' => 뒤에 '_' 와 사용자 값 16자가 붙은 이름만 (다른 DB 가 섞이지 않게)
#----------------------------------------------------------------------
async def find_mpower_databases(uri:str, prefix:str)->list[str]:
    assert prefix, f'prefix is empty'
    client = AsyncMongoClient(uri, serverSelectionTimeoutMS=3000)
    try:
        names = await client.list_database_names()
    except PyMongoError as e:
        raise _mongo_error(e) from e
    finally:
        await client.close()
    pattern = re.compile(re.escape(prefix) + r"_[0-9a-f]{16}")
    return sorted(name for name in names if pattern.fullmatch(name) is not None)


# 위의 DB 들을 통째로 지우기 => 지운 이름들
async def drop_mpower_databases(uri:str, prefix:str)->list[str]:
    names = await find_mpower_databases(uri=uri, prefix=prefix)
    client = AsyncMongoClient(uri, serverSelectionTimeoutMS=3000)
    try:
        for name in names:
            await client.drop_database(name)
    except PyMongoError as e:
        raise _mongo_error(e) from e
    finally:
        await client.close()
    return names


class MongoMpowerStore(MongoDocStore):

    # -in : uri · db · num_candidates = MongoDocStore 와 같음. 검색은 폴더 ID 로 거른다
    def __init__(self, uri:str, db:str, num_candidates:int=300):
        super().__init__(uri=uri, db=db, num_candidates=num_candidates, allow_field="folder_key")

    # 고른 폴더들 {'0:N2026…': {'folder_path', 'added_at', 'synced_at'}}
    async def list_folders(self)->dict[str, dict]:
        rows:dict = {}
        try:
            async for row in self.db["folders"].find({}):
                rows[row["_id"]] = row
        except PyMongoError as e:
            raise _mongo_error(e) from e
        return rows

    # 고른 폴더 적기 · 고치기 (fields = 바꿀 칸만)
    async def save_folder(self, folder_key:str, fields:dict)->None:
        try:
            await self.db["folders"].update_one({"_id": folder_key}, {"$set": fields}, upsert=True)
        except PyMongoError as e:
            raise _mongo_error(e) from e

    async def remove_folder(self, folder_key:str)->None:
        try:
            await self.db["folders"].delete_one({"_id": folder_key})
        except PyMongoError as e:
            raise _mongo_error(e) from e

    #------------------------------------------------------------------
    # 위치만 고치기 => 글과 벡터는 그대로 둔다 (다시 받거나 벡터를 만들지 않음)
    # -in : fields = {'folder_key', 'folder_path', 'roots'}
    #------------------------------------------------------------------
    async def update_location(self, doc_id:str, fields:dict)->None:
        async def write_all(session):
            await self.db["documents"].update_one({"_id": doc_id}, {"$set": fields}, session=session)
            if "folder_key" in fields:
                await self.db["chunks"].update_many({"doc_id": doc_id}, {"$set": {"folder_key": fields["folder_key"]}}, session=session)
        try:
            async with self.client.start_session() as session:
                await session.with_transaction(write_all)
        except PyMongoError as e:
            raise _mongo_error(e) from e
