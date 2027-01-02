#----------------------------------------------------------------------
# 챙김 카드 저장 (DA-050) — 카드 · 그만 목록 · 알린 횟수 · 웹에서 바꾼 설정을 sqlite 파일 하나에
# - 메일 본문은 받지도 저장하지도 않는다 (보낸 사람 · 제목 · 요약 · 기한만, FR-021)
# - 파일은 본인만 읽음(0600). 살피기(백그라운드)와 웹 화면이 함께 열므로 쓸 때마다 짧게 열고 닫음
# - 시각은 모두 시간대가 있는 ISO 글. 지금 시각은 늘 밖에서 받음 => 시험과 연습 화면의 시계 바꾸기
#--------------------------------------------------------------------------------
# 호출 예시
# store = CareStore('~/.deepagent/care.sqlite')
# card_id, is_new = store.put_card(CardDraft(source='mail', key='대화번호', title='회의 시간 변경', level='reply'), now=now)
# store.cards()                                  # 닫지 않은 카드들
#--------------------------------------------------------------------------------
import contextlib
import json
import os
import sqlite3
from dataclasses import dataclass, field
from datetime import datetime, timedelta

__all__ = ["CareStore", "CardDraft", "OPEN_STATES"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
OPEN_STATES = ["new", "seen", "later"]          # 화면에 보일 카드 (done = 끝남, muted = 그만)
LEVELS = ["reply", "info", "notice"]            # 답할 일 · 참고 · 프로그램이 알리는 것 (다시 연결 등)
MUTE_KINDS = ["person", "kind", "always"]       # 사람마다의 정함 : 이 사람 그만 · 이 종류 그만 · 이 사람은 늘 알림 (FR-028)
OPPOSITE = {"person": "always", "always": "person"}       # 한 사람에게 둘 다 둘 수 없음 => 나중에 누른 것만 남김
BUSY_WAIT_SEC = 10                              # 다른 프로그램이 쓰는 중이면 이만큼 기다림
SCHEMA = """
CREATE TABLE IF NOT EXISTS cards(
  id INTEGER PRIMARY KEY AUTOINCREMENT, source TEXT NOT NULL, key TEXT NOT NULL, ref TEXT NOT NULL, title TEXT NOT NULL,
  sender TEXT NOT NULL, sender_key TEXT NOT NULL, summary TEXT NOT NULL, reason TEXT NOT NULL, due TEXT NOT NULL, level TEXT NOT NULL,
  state TEXT NOT NULL, place TEXT NOT NULL, tags TEXT NOT NULL, link TEXT NOT NULL, actions TEXT NOT NULL,
  created TEXT NOT NULL, updated TEXT NOT NULL, until TEXT NOT NULL, alerted TEXT NOT NULL, pressed TEXT NOT NULL,
  promised TEXT NOT NULL DEFAULT '',
  UNIQUE(source, key));
CREATE TABLE IF NOT EXISTS mutes(id INTEGER PRIMARY KEY AUTOINCREMENT, source TEXT NOT NULL, kind TEXT NOT NULL, value TEXT NOT NULL,
  label TEXT NOT NULL, created TEXT NOT NULL, UNIQUE(source, kind, value));
CREATE TABLE IF NOT EXISTS alerts(at TEXT NOT NULL, day TEXT NOT NULL, cards INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS seen(source TEXT NOT NULL, mark TEXT NOT NULL, at TEXT NOT NULL, PRIMARY KEY(source, mark));
CREATE TABLE IF NOT EXISTS queue(source TEXT NOT NULL, ref TEXT NOT NULL, tries INTEGER NOT NULL, PRIMARY KEY(source, ref));
CREATE TABLE IF NOT EXISTS memo(name TEXT PRIMARY KEY, value TEXT NOT NULL);
"""


# 새 카드에 적을 것 => 본문은 칸이 없음
@dataclass
class CardDraft:
    source:str                                  # 'mail' (DA-051 · 052 는 다른 이름)
    key:str                                     # 같은 일이면 같은 값 => 메일은 대화 번호
    title:str
    level:str                                   # LEVELS
    ref:str = ""                                # 다시 읽을 때 쓸 번호 (메일 번호)
    sender:str = ""
    sender_key:str = ""                         # 그만을 견줄 값 (메일 주소)
    summary:str = ""
    reason:str = ""                             # 왜 알렸는지 한 줄 (FR-018)
    due:str = ""                                # '2027-01-08' ('' = 없음)
    link:str = ""
    tags:list[str] = field(default_factory=list)            # ['회사 메일']
    actions:list[str] = field(default_factory=list)         # ['open', 'draft']


class CareStore:

    def __init__(self, path:str):
        assert path, f'path is empty'
        self.path = os.path.abspath(os.path.expanduser(path))

    #------------------------------------------------------------------
    # 짧게 열고 닫기 => 오류가 나면 되돌림
    #------------------------------------------------------------------
    @contextlib.contextmanager
    def _open(self):
        if not os.path.exists(self.path):
            os.makedirs(os.path.dirname(self.path), mode=0o700, exist_ok=True)
            os.close(os.open(self.path, os.O_CREAT | os.O_WRONLY, 0o600))       # 내용이 생기기 전에 권한부터
        db = sqlite3.connect(self.path, timeout=BUSY_WAIT_SEC)
        db.row_factory = sqlite3.Row
        try:
            db.execute("PRAGMA secure_delete=ON")       # [bong][2027-01-02] 지운 글이 파일의 빈자리에 남지 않게 (DA-052 SC-005)
            db.executescript(SCHEMA)
            # [bong][2027-01-02] 먼저 만든 파일에 칸 더하기 => promised = 사용자가 직접 정한 알릴 시각 (DA-052 US7)
            names = [row["name"] for row in db.execute("PRAGMA table_info(cards)").fetchall()]
            if "promised" not in names:
                with contextlib.suppress(sqlite3.OperationalError):          # 다른 프로그램이 같은 때에 더했음
                    db.execute("ALTER TABLE cards ADD COLUMN promised TEXT NOT NULL DEFAULT ''")
            with db:
                yield db
        finally:
            db.close()

    #==================================================================
    # 카드
    #==================================================================
    #------------------------------------------------------------------
    # 카드 더하기 => source + key 가 같으면 고쳐 씀 (이어진 대화는 카드 하나)
    # -in : draft = CardDraft, now = 지금 시각
    # -out: (card_id:int, is_new:bool). 끝났던 대화에 새 메일이 오면 다시 열림
    #------------------------------------------------------------------
    def put_card(self, draft:CardDraft, now:datetime)->tuple[int, bool]:
        assert draft.source and draft.key, f'source or key is empty'
        assert draft.level in LEVELS, f'level is wrong:{draft.level}'
        stamp = now.isoformat(timespec="seconds")
        values = {"ref": draft.ref, "title": draft.title, "sender": draft.sender, "sender_key": draft.sender_key, "summary": draft.summary,
                  "reason": draft.reason, "due": draft.due, "level": draft.level, "link": draft.link,
                  "tags": json.dumps(draft.tags, ensure_ascii=False), "actions": json.dumps(draft.actions),
                  "state": "new", "place": "", "updated": stamp, "until": "", "promised": ""}
        with self._open() as db:
            row = db.execute("SELECT id FROM cards WHERE source=? AND key=?", (draft.source, draft.key)).fetchone()
            if row is not None:
                names = ", ".join(f'{name}=?' for name in values)                # 칸 이름은 위에 적은 것뿐
                db.execute(f'UPDATE cards SET {names} WHERE id=?', (*values.values(), row["id"]))
                return row["id"], False
            values.update({"source": draft.source, "key": draft.key, "created": stamp, "alerted": "", "pressed": ""})
            marks = ", ".join("?" for _ in values)
            cursor = db.execute(f'INSERT INTO cards({", ".join(values)}) VALUES({marks})', tuple(values.values()))
            return cursor.lastrowid, True

    # 카드들 -option : states = 볼 상태 (default = 닫지 않은 것) -out: [dict] 새것부터
    def cards(self, states:list[str] | None=None)->list[dict]:
        wanted = OPEN_STATES if states is None else states
        marks = ", ".join("?" for _ in wanted)
        with self._open() as db:
            rows = db.execute(f'SELECT * FROM cards WHERE state IN ({marks}) ORDER BY updated DESC, id DESC', tuple(wanted)).fetchall()
        return [_card(row) for row in rows]

    # 카드 하나 (없으면 None)
    def card(self, card_id:int)->dict | None:
        with self._open() as db:
            row = db.execute("SELECT * FROM cards WHERE id=?", (card_id,)).fetchone()
        return None if row is None else _card(row)

    #------------------------------------------------------------------
    # 상태 바꾸기 -in : state = 'seen' | 'later' | 'done' | 'muted' | 'new'
    # -option : until = 나중에 다시 알릴 때 -out: 있던 카드인지
    # -option : is_promised = [bong][2027-01-02] 사용자가 고른 시각 => 밤 시간 · 하루 상한에 걸리지 않고 그때 알림 (DA-052 US7)
    #------------------------------------------------------------------
    def set_state(self, card_id:int, state:str, until:datetime | None=None, is_promised:bool=False)->bool:
        assert state in OPEN_STATES + ["done", "muted"], f'state is wrong:{state}'
        until_text = "" if until is None else until.isoformat(timespec="seconds")
        with self._open() as db:
            changed = db.execute("UPDATE cards SET state=?, until=? WHERE id=?", (state, until_text, card_id)).rowcount
            if state == "later":
                db.execute("UPDATE cards SET promised=? WHERE id=?", (until_text if is_promised else "", card_id))
        return changed > 0

    # [bong][2027-01-02] 알린 까닭 고치기 (늦게 알린 미리 알림, DA-052 US7)
    def set_reason(self, card_id:int, reason:str):
        with self._open() as db:
            db.execute("UPDATE cards SET reason=? WHERE id=?", (reason, card_id))

    # 어디에서 알릴지 -in : place = 'now'(바로 알림) | 'digest'(모음을 기다림) | 'morning'(모음으로 보임) | 'card'(카드만)
    def set_place(self, card_ids:list[int], place:str):
        with self._open() as db:
            db.executemany("UPDATE cards SET place=? WHERE id=?", [(place, card_id) for card_id in card_ids])

    # 단추를 눌렀다는 표시 => 알린 것 가운데 누른 비율 (SC-005)
    #------------------------------------------------------------------
    # [bong][2027-01-02] 이름으로 카드 찾기 · 닫기 · 지우기 (DA-052)
    # -in : key = '' 면 그 자료의 카드 모두
    #------------------------------------------------------------------
    def card_by_key(self, source:str, key:str)->dict | None:
        with self._open() as db:
            row = db.execute("SELECT * FROM cards WHERE source=? AND key=?", (source, key)).fetchone()
        return None if row is None else _card(row)

    def close_by_key(self, source:str, key:str):
        with self._open() as db:
            db.execute("UPDATE cards SET state='done', until='' WHERE source=? AND key=? AND state IN ('new', 'seen', 'later')", (source, key))

    def drop_by_key(self, source:str, key:str=""):
        with self._open() as db:
            db.execute("DELETE FROM cards WHERE source=? AND (key=? OR ?='')", (source, key, key))

    def mark_pressed(self, card_id:int, now:datetime):
        with self._open() as db:
            db.execute("UPDATE cards SET pressed=? WHERE id=? AND pressed=''", (now.isoformat(timespec="seconds"), card_id))

    # '나중에' 로 미룬 것 가운데 때가 된 것 -out: [dict] (상태는 새것으로 바뀜)
    def wake_later(self, now:datetime)->list[dict]:
        woken:list = []
        for card in self.cards(states=["later"]):
            if card["until"] != "" and datetime.fromisoformat(card["until"]) <= now:
                self.set_state(card_id=card["id"], state="new")
                woken.append({**card, "state": "new", "until": ""})
        return woken

    #==================================================================
    # 알린 횟수
    #==================================================================
    # PC 알림을 한 번 띄웠다고 적기 -in : card_ids = 그 알림에 든 카드들
    # -option : is_counted = False 면 하루 상한에 세지 않음 (아침 모음)
    def add_alert(self, card_ids:list[int], now:datetime, is_counted:bool=True):
        stamp = now.isoformat(timespec="seconds")
        with self._open() as db:
            if is_counted:
                db.execute("INSERT INTO alerts VALUES(?, ?, ?)", (stamp, f'{now:%Y-%m-%d}', len(card_ids)))
            db.executemany("UPDATE cards SET alerted=? WHERE id=? AND alerted=''", [(stamp, card_id) for card_id in card_ids])

    def alerts_on(self, day:str)->int:
        with self._open() as db:
            return db.execute("SELECT COUNT(*) FROM alerts WHERE day=?", (day,)).fetchone()[0]

    # 알린 카드 수와 그 가운데 누른 수 -in : since = 이 뒤로
    def press_rate(self, since:datetime)->tuple[int, int]:
        with self._open() as db:
            rows = db.execute("SELECT alerted, pressed FROM cards WHERE alerted<>''").fetchall()
        alerted = [row for row in rows if datetime.fromisoformat(row["alerted"]) >= since]
        pressed = [row for row in alerted if row["pressed"] != ""]
        return len(alerted), len(pressed)

    #==================================================================
    # 그만 목록
    #==================================================================
    # -in : kind = MUTE_KINDS, value = 'lee@gaon.example' | 'info', label = 화면에 보일 이름
    def add_mute(self, source:str, kind:str, value:str, label:str, now:datetime):
        assert kind in MUTE_KINDS, f'kind is wrong:{kind}'
        assert value, f'value is empty'
        with self._open() as db:
            if kind in OPPOSITE:
                db.execute("DELETE FROM mutes WHERE source=? AND kind=? AND value=?", (source, OPPOSITE[kind], value))
            db.execute("INSERT OR IGNORE INTO mutes(source, kind, value, label, created) VALUES(?, ?, ?, ?, ?)",
                       (source, kind, value, label, now.isoformat(timespec="seconds")))

    def mutes(self)->list[dict]:
        with self._open() as db:
            return [dict(row) for row in db.execute("SELECT * FROM mutes ORDER BY id DESC").fetchall()]

    def drop_mute(self, mute_id:int)->bool:
        with self._open() as db:
            return db.execute("DELETE FROM mutes WHERE id=?", (mute_id,)).rowcount > 0

    def is_muted(self, source:str, kind:str, value:str)->bool:
        with self._open() as db:
            return db.execute("SELECT 1 FROM mutes WHERE source=? AND kind=? AND value=?", (source, kind, value)).fetchone() is not None

    #==================================================================
    # 이미 본 것 · 볼 차례를 기다리는 것 => 모델이 꺼져 있어도 놓치지 않게 (US1 5번)
    #==================================================================
    def has_seen(self, source:str, mark:str)->bool:
        with self._open() as db:
            return db.execute("SELECT 1 FROM seen WHERE source=? AND mark=?", (source, mark)).fetchone() is not None

    def add_seen(self, source:str, marks:list[str], now:datetime):
        stamp = now.isoformat(timespec="seconds")
        with self._open() as db:
            db.executemany("INSERT OR IGNORE INTO seen VALUES(?, ?, ?)", [(source, mark, stamp) for mark in marks])

    def add_queue(self, source:str, refs:list[str]):
        with self._open() as db:
            db.executemany("INSERT OR IGNORE INTO queue VALUES(?, ?, 0)", [(source, ref) for ref in refs])

    # 먼저 온 것부터 -out: [(번호, 지금까지 못 읽은 횟수)]
    def queue(self, source:str)->list[tuple[str, int]]:
        with self._open() as db:
            return [(row["ref"], row["tries"]) for row in db.execute("SELECT ref, tries FROM queue WHERE source=? ORDER BY rowid", (source,)).fetchall()]

    def drop_queue(self, source:str, ref:str):
        with self._open() as db:
            db.execute("DELETE FROM queue WHERE source=? AND ref=?", (source, ref))

    def add_try(self, source:str, ref:str):
        with self._open() as db:
            db.execute("UPDATE queue SET tries=tries+1 WHERE source=? AND ref=?", (source, ref))

    # 한 출처를 처음 상태로 (연결을 끊을 때) => 카드와 그만 목록은 남김
    def forget_source(self, source:str):
        with self._open() as db:
            db.execute("DELETE FROM queue WHERE source=?", (source,))
            db.execute("DELETE FROM memo WHERE name LIKE ?", (f'{source}.%',))

    # 모두 비우기 (연습 화면의 [처음부터] 만 씀). 설정은 남김
    def clear_all(self):
        with self._open() as db:
            for table in ["cards", "mutes", "alerts", "seen", "queue"]:
                db.execute(f'DELETE FROM {table}')
            db.execute("DELETE FROM memo WHERE name<>'settings' AND name<>'on'")

    #==================================================================
    # 쪽지 => 어디까지 봤는지 · 웹에서 바꾼 설정. 열쇠 같은 비밀값은 넣지 않음
    #==================================================================
    def memo(self, name:str, default=None):
        with self._open() as db:
            row = db.execute("SELECT value FROM memo WHERE name=?", (name,)).fetchone()
        return default if row is None else json.loads(row["value"])

    def set_memo(self, name:str, value):
        with self._open() as db:
            db.execute("INSERT INTO memo VALUES(?, ?) ON CONFLICT(name) DO UPDATE SET value=excluded.value", (name, json.dumps(value, ensure_ascii=False)))

    def drop_memo(self, name:str):
        with self._open() as db:
            db.execute("DELETE FROM memo WHERE name=?", (name,))

    #------------------------------------------------------------------
    # 오래된 것 지우기 (FR-021). [bong][2027-01-02] 알릴 때를 기다리는 카드는 두 달 뒤의 것이어도 남김 -in : keep_days = 30 -out: 지운 카드 수. 그만 목록은 지우지 않음
    #------------------------------------------------------------------
    def purge(self, now:datetime, keep_days:int)->int:
        assert keep_days > 0, f'keep_days is wrong'
        limit = now - timedelta(days=keep_days)
        with self._open() as db:
            old_ids = [row["id"] for row in db.execute("SELECT id, updated FROM cards WHERE state<>'later'").fetchall() if datetime.fromisoformat(row["updated"]) < limit]
            db.executemany("DELETE FROM cards WHERE id=?", [(card_id,) for card_id in old_ids])
            for table in ["seen", "alerts"]:
                old_rows = [row["rowid"] for row in db.execute(f'SELECT rowid, at FROM {table}').fetchall() if datetime.fromisoformat(row["at"]) < limit]
                db.executemany(f'DELETE FROM {table} WHERE rowid=?', [(row_id,) for row_id in old_rows])
        return len(old_ids)


# 표의 한 줄 → dict (목록 칸은 풀어서)
def _card(row)->dict:
    card = dict(row)
    card["tags"] = json.loads(card["tags"])
    card["actions"] = json.loads(card["actions"])
    return card
