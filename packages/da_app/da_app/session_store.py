#----------------------------------------------------------------------
# 이름 붙인 대화 저장소 (DA-001 US3 · T016) — chat · ask --session 이름
# - 대화 기록(모델에 보낸 메시지)은 langgraph 의 SQLite 저장기가 같은 파일에 씀
# - 이 파일은 대화마다 근거 장부 · 문서중앙화 글을 읽었는지 · 질문 수를 따로 적음
#   => 다음에 열 때 앞 답의 근거를 다시 인용해도 인용 검사를 통과하게
# - 문서중앙화 글을 읽은 대화는 다시 열 때 이어가지 않고 새로 시작 (DA-006 2.5 — 연결이 끝나면 그 글을 버림)
# - 파일에는 질문 · 답 · 문서 글이 그대로 들어가므로 본인만 읽게(0600) 만들고, sessions rm 으로 지울 수 있게 함
#----------------------------------------------------------------------

#--------------------------------------------------------------------------------
# 호출 예시
# store = SessionStore(path='logs/sessions.sqlite')
# await store.open()                       # store.saver 를 App.make_agent(checkpointer=…) 에 넘김
# meta = await store.load('출장')          # 없으면 None
# await store.save('출장', evidence=[...], mpower_read=False)
# await store.close()
# rows = list_sessions('logs/sessions.sqlite'); remove_session('logs/sessions.sqlite', '출장')
#--------------------------------------------------------------------------------
import json
import os
import re
import sqlite3
from datetime import datetime

from da_core import ConfigError

__all__ = ["SessionStore", "check_session_name", "list_sessions", "remove_session", "resume_session", "save_session",
           "thread_id_of"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
NAME_PATTERN = re.compile(r"^[0-9A-Za-z가-힣_.-]{1,40}$")     # 대화 이름: 한글 · 영문 · 숫자 · _ . - 1~40자
THREAD_PREFIX = "named:"                                       # 이름 붙인 대화의 thread_id 앞글자 (임시 대화 uuid 와 섞이지 않게)
META_TABLE = "deepagent_sessions"                              # 이 파일이 따로 쓰는 표
CREATE_META = (f'CREATE TABLE IF NOT EXISTS {META_TABLE} ('
               'name TEXT PRIMARY KEY, created TEXT, updated TEXT, turns INTEGER, '
               'evidence_json TEXT, mpower_read INTEGER)')


#----------------------------------------------------------------------
# 대화 이름 검사
# -in : name = '출장-2026'
# -out: name:str (앞뒤 빈칸 뗀 값, 맞지 않으면 ConfigError)
#----------------------------------------------------------------------
def check_session_name(name:str)->str:
    clean_name = name.strip()
    if not NAME_PATTERN.match(clean_name):
        raise ConfigError(f'대화 이름은 한글 · 영문 · 숫자 · _ . - 로 1~40자여야 합니다: {name!r}')
    return clean_name


# 대화 이름 → langgraph thread_id
def thread_id_of(name:str)->str:
    return THREAD_PREFIX + name


# 지금 시각 (초까지, 이 PC 시간대)
def _now_text()->str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


#----------------------------------------------------------------------
# 저장 파일을 본인만 읽게 => SQLite 가 따로 만드는 -wal · -shm 파일까지
#----------------------------------------------------------------------
def _tighten(path:str):
    for suffix in ["", "-wal", "-shm", "-journal"]:
        file_path = path + suffix
        if os.path.exists(file_path):
            os.chmod(file_path, 0o600)


# 파일이 없으면 본인만 읽는 빈 파일로 먼저 만듦 (SQLite 가 0644 로 만들기 전에)
def _create_private(path:str):
    folder = os.path.dirname(path)
    if folder:
        os.makedirs(folder, exist_ok=True)
    if not os.path.exists(path):
        file_handle = os.open(path, os.O_CREAT | os.O_WRONLY, 0o600)
        os.close(file_handle)


#######################################################################################################
# 대화 저장소 (실행 중에 쓰는 비동기판)
#######################################################################################################
class SessionStore:

    # -in : path = 'logs/sessions.sqlite' (설정 [session].db_path)
    def __init__(self, path:str):
        assert path, f'path is empty'
        self.path = path
        self.connection = None              # aiosqlite 연결
        self.saver = None                   # langgraph AsyncSqliteSaver (에이전트의 checkpointer)

    #------------------------------------------------------------------
    # 열기 => 저장기 · 표 준비
    #------------------------------------------------------------------
    async def open(self):
        import aiosqlite                                        # langgraph-checkpoint-sqlite 와 같이 깔림
        from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver

        _create_private(self.path)
        self.connection = await aiosqlite.connect(self.path)
        self.saver = AsyncSqliteSaver(self.connection)
        await self.saver.setup()
        await self.connection.execute(CREATE_META)
        await self.connection.commit()
        _tighten(self.path)

    async def close(self):
        if self.connection is not None:
            await self.connection.close()
            self.connection = None
        _tighten(self.path)

    #------------------------------------------------------------------
    # 대화 하나의 정보 읽기
    # -in : name = '출장'
    # -out: meta:dict | None = {'turns': 3, 'evidence': [...], 'mpower_read': False, 'created', 'updated'}
    #------------------------------------------------------------------
    async def load(self, name:str)->dict | None:
        cursor = await self.connection.execute(
            f'SELECT created, updated, turns, evidence_json, mpower_read FROM {META_TABLE} WHERE name = ?', (name,))
        row = await cursor.fetchone()
        await cursor.close()
        if row is None:
            return None
        return {"created": row[0], "updated": row[1], "turns": int(row[2] or 0),
                "evidence": json.loads(row[3] or "[]"), "mpower_read": bool(row[4])}

    #------------------------------------------------------------------
    # 질문 하나가 끝난 뒤 적기
    # -in : name = '출장', evidence = 지금까지 본 근거(dict 목록), mpower_read = 문서중앙화 글을 읽었는지
    # -option : add_turn = True 면 질문 수 +1
    #------------------------------------------------------------------
    async def save(self, name:str, evidence:list, mpower_read:bool, add_turn:bool=True):
        now = _now_text()
        evidence_json = json.dumps(evidence, ensure_ascii=False)
        turn_step = 1 if add_turn else 0
        # 있으면 고치고 없으면 새로 (SQL 값은 ? 로만 넣음)
        await self.connection.execute(
            f'INSERT INTO {META_TABLE} (name, created, updated, turns, evidence_json, mpower_read) VALUES (?, ?, ?, ?, ?, ?) '
            f'ON CONFLICT(name) DO UPDATE SET updated = excluded.updated, turns = {META_TABLE}.turns + ?, '
            'evidence_json = excluded.evidence_json, mpower_read = excluded.mpower_read',
            (name, now, now, turn_step, evidence_json, int(mpower_read), turn_step))
        await self.connection.commit()
        _tighten(self.path)

    #------------------------------------------------------------------
    # 대화를 비움 (기록 · 정보 모두) => 같은 이름으로 새로 시작할 때
    #------------------------------------------------------------------
    async def clear(self, name:str):
        await self.saver.adelete_thread(thread_id_of(name))
        await self.connection.execute(f'DELETE FROM {META_TABLE} WHERE name = ?', (name,))
        await self.connection.commit()


#----------------------------------------------------------------------
# 이어갈 대화 준비
# -in : agent = DocAgent(checkpointer=store.saver), store = 연 SessionStore, name = '출장'
# -out: (session_id:str, message:str) = thread_id 와 알림 글 ('new' 이면 처음 만드는 대화)
# => 문서중앙화 글을 읽은 대화는 이어가지 않고 비움 (연결이 끝난 뒤 그 글이 남지 않게, DA-006 2.5)
#----------------------------------------------------------------------
async def resume_session(agent, store:SessionStore, name:str)->tuple[str, str]:
    from da_core import Evidence

    session_id = thread_id_of(name)
    meta = await store.load(name)
    #-------------------------------------------------------------------
    if meta is None:                                    # 처음 => 혹시 남은 기록(정보 없이 기록만)도 비우고 시작
        await agent.aforget(session_id)
        return session_id, "new"
    #-------------------------------------------------------------------
    if meta["mpower_read"]:
        await agent.aforget(session_id)
        await store.clear(name)
        return session_id, f'대화 {name}: 문서중앙화 글이 들어 있어 이어가지 않고 새로 시작합니다.'
    #-------------------------------------------------------------------
    # 앞 답들의 근거를 다시 장부에 => 앞에서 본 문서를 다시 인용해도 인용 검사를 통과
    known:list = []
    for row in meta["evidence"]:
        known.append(Evidence(**row))
    agent.evidence_by_session[session_id] = known
    last_time = meta["updated"][:16].replace("T", " ")
    return session_id, f'대화를 이어갑니다: {name} (앞 질문 {meta["turns"]}개, 마지막 {last_time})'


#----------------------------------------------------------------------
# 질문 하나가 끝난 뒤 적기
# -in : agent · store · name · session_id = 위와 같음, mpower_read = 이 대화에서 문서중앙화 글을 읽었는지
# -option : add_turn = 질문 수를 늘릴지 (멈춘 질문은 False)
#----------------------------------------------------------------------
async def save_session(agent, store:SessionStore, name:str, session_id:str, mpower_read:bool, add_turn:bool=True):
    evidence_rows:list = []
    for evidence in agent.evidence_by_session.get(session_id, []):
        evidence_rows.append(evidence.model_dump())
    await store.save(name=name, evidence=evidence_rows, mpower_read=mpower_read, add_turn=add_turn)


#----------------------------------------------------------------------
# 저장된 대화 목록 (서버 · DB 없이, sessions 명령)
# -in : path = 'logs/sessions.sqlite'
# -out: rows:list[dict] = [{'name', 'turns', 'updated', 'mpower_read'}], 새로 고친 것부터 (파일이 없으면 [])
#----------------------------------------------------------------------
def list_sessions(path:str)->list[dict]:
    if not os.path.exists(path):
        return []
    rows:list = []
    connection = sqlite3.connect(path)
    try:
        has_table = connection.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (META_TABLE,)).fetchone()
        if has_table is None:
            return []
        for name, turns, updated, mpower_read in connection.execute(
                f'SELECT name, turns, updated, mpower_read FROM {META_TABLE} ORDER BY updated DESC'):
            rows.append({"name": name, "turns": int(turns or 0), "updated": updated, "mpower_read": bool(mpower_read)})
    finally:
        connection.close()
    return rows


#----------------------------------------------------------------------
# 대화 하나 지우기 (기록 · 정보 모두)
# -in : path = 'logs/sessions.sqlite', name = '출장'
# -out: removed:bool = 있어서 지웠으면 True
#----------------------------------------------------------------------
def remove_session(path:str, name:str)->bool:
    from langgraph.checkpoint.sqlite import SqliteSaver

    names = [row["name"] for row in list_sessions(path)]
    if name not in names:
        return False
    connection = sqlite3.connect(path, check_same_thread=False)
    try:
        saver = SqliteSaver(connection)
        saver.delete_thread(thread_id_of(name))
        connection.execute(f'DELETE FROM {META_TABLE} WHERE name = ?', (name,))
        connection.commit()
        connection.execute("VACUUM")                    # 지운 글이 파일 빈 곳에 남지 않게
    finally:
        connection.close()
    _tighten(path)
    return True
