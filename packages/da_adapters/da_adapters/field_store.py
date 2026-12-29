#----------------------------------------------------------------------
# 서식 문서에서 뽑아 저장한 값 (DA-035) — UNI-INDEX 색인을 쓸 때의 FieldIndex 포트
# - 두는 곳 : [store.uni].dir 의 <DB 이름>.fields.sqlite (색인 파일 옆). 처음 저장할 때 생김
# - UNI-INDEX 는 문서를 색인 · 검색하는 부품이라 업무 값(계약금액 등)은 넣지 않고 deepagent 가 따로 둠
# - 문서의 제목 · 지문 · 보기 그룹은 저장하지 않고 늘 지금 색인에서 읽음 => 권한 · 낡음 판정이 어긋나지 않게
# - MongoDB 색인이면 이 파일을 쓰지 않음 (mongo_store.py 의 fields 컬렉션)
#
# 호출 예시
# fields = SqliteFieldStore(path='…/deepagent.fields.sqlite', documents=uni_store)
# await fields.save_fields(records=[FieldRecord(…)])
# records = await fields.find_fields(fields=['계약금액'])
#----------------------------------------------------------------------
import asyncio
import json
import os
import sqlite3
from contextlib import closing

from da_core import FieldRecord, PortError

__all__ = ["SqliteFieldStore"]

TIMEOUT_SEC = 5.0                               # 다른 프로세스(터미널 · 웹)가 쓰는 동안 기다릴 시간


class SqliteFieldStore:

    #------------------------------------------------------------------
    # 클래스 초기화
    # -in : path = 값을 둘 파일, documents = list_documents() 를 가진 색인 저장소 (UniStore)
    #------------------------------------------------------------------
    def __init__(self, path:str, documents):
        assert path, f'path is empty'
        self.path = path
        self.documents = documents

    # 저장한 적이 있는지 => 없으면 읽기 · 지우기에서 파일을 만들지 않음
    def has_file(self)->bool:
        return os.path.exists(self.path)

    #------------------------------------------------------------------
    # 별도 스레드에서 한 묶음으로 실행 (도중에 실패하면 모두 되돌림)
    # -in : work = 연결을 받아 일하는 함수
    # -out: work 의 결과 (실패하면 PortError)
    #------------------------------------------------------------------
    async def _run(self, work):
        def run():
            with closing(sqlite3.connect(self.path, timeout=TIMEOUT_SEC)) as connection, connection:
                return work(connection)
        try:
            return await asyncio.to_thread(run)
        except (sqlite3.Error, OSError) as e:
            raise PortError("fields", f'저장한 값 파일을 쓸 수 없음 ({type(e).__name__}: {e})') from e

    #------------------------------------------------------------------
    # 값 저장 => 같은 문서 · 같은 칸의 앞 값은 바꿈
    #------------------------------------------------------------------
    async def save_fields(self, records:list[FieldRecord])->None:
        if len(records) == 0:
            return

        def save(connection:sqlite3.Connection):
            connection.execute("CREATE TABLE IF NOT EXISTS fields (doc_id TEXT NOT NULL, field TEXT NOT NULL, record TEXT NOT NULL)")
            connection.execute("CREATE INDEX IF NOT EXISTS fields_doc ON fields (doc_id, field)")
            connection.execute("CREATE INDEX IF NOT EXISTS fields_name ON fields (field)")
            for doc_id, field in {(record.doc_id, record.field) for record in records}:
                connection.execute("DELETE FROM fields WHERE doc_id = ? AND field = ?", (doc_id, field))
            rows = [(record.doc_id, record.field, record.model_dump_json()) for record in records]
            connection.executemany("INSERT INTO fields VALUES (?, ?, ?)", rows)

        try:
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
        except OSError as e:
            raise PortError("fields", f'저장한 값을 둘 폴더를 만들 수 없음 ({e})') from e
        await self._run(save)

    #------------------------------------------------------------------
    # 저장한 값 읽기 (저장한 차례대로)
    # -option : fields = 이 칸들만, doc_ids = 이 문서들만 (default=None → 모두)
    #------------------------------------------------------------------
    async def find_fields(self, fields:list[str] | None=None, doc_ids:list[str] | None=None)->list[FieldRecord]:
        if not self.has_file():
            return []
        wheres, values = ["1 = 1"], []
        for column, wanted in [("field", fields), ("doc_id", doc_ids)]:
            if wanted is not None:
                wheres.append(f'{column} IN (SELECT value FROM json_each(?))')     # 물음표 하나로 => 문서가 많아도 인자 수 상한에 안 걸림
                values.append(json.dumps(list(wanted)))
        rows = await self._run(lambda connection: connection.execute(f'SELECT record FROM fields WHERE {" AND ".join(wheres)} ORDER BY rowid', values).fetchall())
        try:
            return [FieldRecord.model_validate_json(record) for (record,) in rows]
        except ValueError as e:
            raise PortError("fields", "저장한 값 파일의 모양이 틀림") from e

    # 지금 색인의 문서 행 -out: {doc_id: 제목 · 지문 · 보기 그룹이 든 행} (색인에 없는 문서는 빠짐)
    async def field_documents(self, doc_ids:list[str])->dict[str, dict]:
        if len(doc_ids) == 0:
            return {}
        documents = await self.documents.list_documents()
        return {doc_id: documents[doc_id] for doc_id in doc_ids if doc_id in documents}

    # 문서 하나의 값 지우기
    async def remove_fields(self, doc_id:str)->None:
        if self.has_file():
            await self._run(lambda connection: connection.execute("DELETE FROM fields WHERE doc_id = ?", (doc_id,)))
