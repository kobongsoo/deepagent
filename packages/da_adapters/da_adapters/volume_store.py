#----------------------------------------------------------------------
# 하루에 연 문서 수 (DA-036) — [trace].dir 의 read_volume.sqlite
# - 터미널과 웹이 함께 세어야 해서 파일 하나에 둔다. 문서 이름 · 경로 대신 지문(해시)만 적는다
# - 다른 프로세스가 잠가 셀 수 없으면 sqlite3.Error 를 그대로 올린다 => 부르는 쪽이 '묻는 쪽' 으로 처리
#
# 호출 예시
# store = VolumeStore(folder="logs")
# is_counted, count = store.look(day="2026-12-29", doc_hash="0a1b…")
# store.add(day="2026-12-29", doc_hash="0a1b…", at="2026-12-29T10:00:00+09:00", run_id="ab12")
#----------------------------------------------------------------------
import os
import sqlite3
from contextlib import closing

__all__ = ["VolumeStore"]

FILE_NAME = "read_volume.sqlite"
TIMEOUT_SEC = 2.0                               # 다른 프로세스가 쓰는 동안 기다릴 시간


class VolumeStore:

    def __init__(self, folder:str):
        assert folder, f'folder is empty'
        self.path = os.path.join(folder, FILE_NAME)

    # 열기 => 부를 때마다 새로 열어 스레드 · 프로세스를 가리지 않음
    def _open(self)->sqlite3.Connection:
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        connection = sqlite3.connect(self.path, timeout=TIMEOUT_SEC)
        try:
            # WAL 로 바꾸지 않음 => 두 프로세스가 처음 함께 열 때 바꾸는 순간은 timeout 을 기다리지 않고 바로 '잠김' 이 남 (시험으로 확인)
            connection.execute("CREATE TABLE IF NOT EXISTS reads (day TEXT, doc_hash TEXT, first_at TEXT, run_id TEXT, PRIMARY KEY (day, doc_hash))")
            connection.execute("CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT)")
        except sqlite3.Error:
            connection.close()
            raise
        return connection

    # -out: (is_counted:bool = 이 문서를 오늘 이미 셌는지, count:int = 오늘 연 문서 수)
    def look(self, day:str, doc_hash:str)->tuple[bool, int]:
        with closing(self._open()) as connection:
            [count] = connection.execute("SELECT COUNT(*) FROM reads WHERE day = ?", (day,)).fetchone()
            found = connection.execute("SELECT 1 FROM reads WHERE day = ? AND doc_hash = ?", (day, doc_hash)).fetchone()
        return found is not None, count

    # 연 문서 적기 (같은 날 같은 문서는 한 줄)
    def add(self, day:str, doc_hash:str, at:str, run_id:str):
        with closing(self._open()) as connection, connection:
            connection.execute("INSERT OR IGNORE INTO meta VALUES ('created_at', ?)", (at,))
            connection.execute("INSERT OR IGNORE INTO reads VALUES (?, ?, ?, ?)", (day, doc_hash, at, run_id))

    # doctor 에 보일 것 -out: (오늘 수, 세기 시작한 시각 | ''). 파일이 없으면 만들지 않음
    def summary(self, day:str)->tuple[int, str]:
        if not os.path.exists(self.path):
            return 0, ""
        with closing(self._open()) as connection:
            [count] = connection.execute("SELECT COUNT(*) FROM reads WHERE day = ?", (day,)).fetchone()
            created = connection.execute("SELECT value FROM meta WHERE key = 'created_at'").fetchone()
        return count, created[0] if created is not None else ""
