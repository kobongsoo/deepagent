#----------------------------------------------------------------------
# 작업 장부 파일 (DA-052) — deepagent 로 한 일을 본인만 읽는 sqlite 파일 하나에
# - 적는 것 : 시각 · 종류 · 부탁한 말(가린 뒤 200자) · 상태 · 결과 파일 경로 · 남은 [확인 필요] 수 · 레시피 · 쓴 도구 이름의 차례 (FR-002)
# - 답 · 문서 내용 · 메일 내용 · 화면에 넣은 값은 칸이 없다 (FR-003)
# - 감사 기록(DA-008)과 다른 파일이다. 켜기 전에는 파일도 만들지 않는다
# - 지운 글이 파일에 남지 않게 secure_delete 를 켜고, 모두 지울 때는 파일을 다시 씀 (SC-005)
#--------------------------------------------------------------------------------
# 호출 예시
# store = WorkStore('~/.deepagent/worklog.sqlite');  store.turn_on(now)
# work_id = store.add(WorkDraft(kind='문서', state='rejected', request='출장 계획서 만들어줘'), now=now)
# store.find(now=now, days=7, state='open');  store.close(work_id, by='user', now=now);  store.clear()
#--------------------------------------------------------------------------------
import contextlib
import json
import os
import sqlite3
from dataclasses import dataclass, field
from datetime import datetime, timedelta

__all__ = ["KINDS", "REPEAT_ANSWERS", "STATE_LABELS", "WorkDraft", "WorkStore", "open_rule", "state_text", "work_title"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
KINDS = ["문서", "그림", "음성", "화면 채우기", "쇼핑", "메신저", "찾기", "색인", "메일"]
# 일의 상태 => 화면과 답에 보이는 이름
STATE_LABELS = {"done": "끝남", "rejected": "저장 안 함", "failed": "만들다 멈춤", "stopped": "직접 멈춤", "handed": "넘김", "answered": "답만 함"}
# 되풀이하는 일에 한 답 : 아직 안 함 · 알려만 주기 · 예약함 · 아니에요
REPEAT_ANSWERS = ["", "remind", "schedule", "no"]
MADE_KINDS = ["문서", "그림", "음성"]
BUSY_WAIT_SEC = 2                               # 다른 창이 쓰는 중이면 이만큼만 기다림 => 장부 때문에 일이 늦어지지 않게
SCHEMA = """
CREATE TABLE IF NOT EXISTS works(
  id INTEGER PRIMARY KEY AUTOINCREMENT, time TEXT NOT NULL, source TEXT NOT NULL, kind TEXT NOT NULL, request TEXT NOT NULL, recipe TEXT NOT NULL,
  tools TEXT NOT NULL, state TEXT NOT NULL, files TEXT NOT NULL, open_marks INTEGER NOT NULL, run_id TEXT NOT NULL,
  told TEXT NOT NULL, closed TEXT NOT NULL, closed_by TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS same(pair TEXT PRIMARY KEY, is_same INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS repeats(
  id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT NOT NULL, recipe TEXT NOT NULL, request TEXT NOT NULL, rhythm TEXT NOT NULL, weekday INTEGER NOT NULL, day INTEGER NOT NULL,
  clock TEXT NOT NULL, dates TEXT NOT NULL, tools TEXT NOT NULL, answer TEXT NOT NULL, told TEXT NOT NULL, reminded TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS memo(name TEXT PRIMARY KEY, value TEXT NOT NULL);
"""


# 장부에 적을 한 일
@dataclass
class WorkDraft:
    kind:str                                    # KINDS
    state:str                                   # STATE_LABELS
    request:str = ""                            # 이미 가린 글 ('' = 적지 않음)
    source:str = "web"                          # 'web' | 'cli'
    recipe:str = ""
    tools:list[str] = field(default_factory=list)
    files:list[str] = field(default_factory=list)           # 결과 파일의 전체 경로 (문서중앙화에 저장한 것은 이름만)
    open_marks:int = 0                          # 저장할 때 남은 [확인 필요] 수
    run_id:str = ""


# 한 일을 부르는 이름 -in : work = 장부의 한 줄 -out: '출장계획서.docx' | '출장 계획서 만들어줘' | '문서'
def work_title(work:dict)->str:
    if len(work["files"]) > 0:
        return os.path.basename(work["files"][0])
    if work["request"] != "":
        return work["request"] if len(work["request"]) <= 60 else work["request"][:59].rstrip() + "…"
    return work["recipe"] or work["kind"]


#----------------------------------------------------------------------
# 안 끝난 일의 규칙 (plan 결정 3 의 표) => 여기에 없는 것은 안 끝난 일로 보지 않음 (FR-008)
# -out: 'marks'(확인 필요가 남음) | 'rejected'(저장 거절) | 'failed'(만들다 멈춤) | 'handed'(화면을 넘김) | 'shop'(쇼핑을 넘김) | ''
#----------------------------------------------------------------------
def open_rule(work:dict)->str:
    kind, state = work["kind"], work["state"]
    if kind == "문서" and state == "done" and work["open_marks"] > 0:
        return "marks"
    if kind == "문서" and state == "rejected":
        return "rejected"
    if kind in MADE_KINDS and state == "failed":
        return "failed"
    if state == "handed":
        return {"화면 채우기": "handed", "쇼핑": "shop"}.get(kind, "")
    return ""


# 화면과 답에 보일 상태 -out: '끝남' | '저장함 · [확인 필요] 3곳 남음' | '저장 안 함 · 마무리함'
def state_text(work:dict)->str:
    if work["closed"] != "":
        return STATE_LABELS[work["state"]] + ("" if work["state"] == "done" else " · 마무리함")
    if open_rule(work) == "marks":
        return f'저장함 · [확인 필요] {work["open_marks"]}곳 남음'
    return STATE_LABELS[work["state"]]


class WorkStore:

    def __init__(self, path:str):
        assert path, f'path is empty'
        self.path = os.path.abspath(os.path.expanduser(path))

    def exists(self)->bool:
        return os.path.isfile(self.path)

    # 짧게 열고 닫기 => 오류가 나면 되돌림
    @contextlib.contextmanager
    def _open(self):
        if not os.path.exists(self.path):
            os.makedirs(os.path.dirname(self.path), mode=0o700, exist_ok=True)
            os.close(os.open(self.path, os.O_CREAT | os.O_WRONLY, 0o600))       # 내용이 생기기 전에 권한부터
        db = sqlite3.connect(self.path, timeout=BUSY_WAIT_SEC)
        db.row_factory = sqlite3.Row
        try:
            db.execute("PRAGMA secure_delete=ON")       # 지운 자리를 0 으로 덮음
            db.executescript(SCHEMA)
            with db:
                yield db
        finally:
            db.close()

    #==================================================================
    # 허락 (FR-001) => 파일이 없으면 만들지 않고 꺼짐으로 봄
    #==================================================================
    def is_on(self)->bool:
        return self.exists() and self.memo("on") is not None

    def turn_on(self, now:datetime):
        if self.memo("on") is None:
            self.set_memo("on", now.isoformat(timespec="seconds"))

    # 끄기 => 더 적지 않음. 있던 것은 남음
    def turn_off(self):
        if self.exists():
            with self._open() as db:
                db.execute("DELETE FROM memo WHERE name='on'")

    def memo(self, name:str, default=None):
        with self._open() as db:
            row = db.execute("SELECT value FROM memo WHERE name=?", (name,)).fetchone()
        return default if row is None else json.loads(row["value"])

    def set_memo(self, name:str, value):
        with self._open() as db:
            db.execute("INSERT INTO memo VALUES(?, ?) ON CONFLICT(name) DO UPDATE SET value=excluded.value", (name, json.dumps(value, ensure_ascii=False)))

    #==================================================================
    # 한 일
    #==================================================================
    def add(self, draft:WorkDraft, now:datetime)->int:
        assert draft.kind in KINDS, f'kind is wrong:{draft.kind}'
        assert draft.state in STATE_LABELS, f'state is wrong:{draft.state}'
        row = (now.isoformat(timespec="seconds"), draft.source, draft.kind, draft.request, draft.recipe, json.dumps(draft.tools), draft.state,
               json.dumps(draft.files, ensure_ascii=False), draft.open_marks, draft.run_id, "[]", "", "")
        with self._open() as db:
            return db.execute(f'INSERT INTO works(time, source, kind, request, recipe, tools, state, files, open_marks, run_id, told, closed, closed_by) '
                              f'VALUES({", ".join("?" for _ in row)})', row).lastrowid

    def get(self, work_id:int)->dict | None:
        with self._open() as db:
            row = db.execute("SELECT * FROM works WHERE id=?", (work_id,)).fetchone()
        return None if row is None else _work(row)

    #------------------------------------------------------------------
    # 찾기 -option : days = 지난 며칠 (0 = 모두), state = 'open'(안 끝난 것) | STATE_LABELS 의 이름 | '', words = 찾을 말
    # -out: [dict] 새것부터
    #------------------------------------------------------------------
    def find(self, now:datetime, days:int=0, state:str="", words:str="")->list[dict]:
        if not self.exists():
            return []
        with self._open() as db:
            works = [_work(row) for row in db.execute("SELECT * FROM works ORDER BY time DESC, id DESC").fetchall()]
        if days > 0:                                    # 오늘까지 넣어 days 일
            first_day = (now - timedelta(days=days - 1)).date()
            works = [work for work in works if datetime.fromisoformat(work["time"]).date() >= first_day]
        if state == "open":
            works = [work for work in works if work["is_open"]]
        elif state != "":
            works = [work for work in works if work["state"] == state]
        for word in words.lower().split():
            works = [work for work in works if word in " ".join([work["request"], work["recipe"], work["kind"]] + [os.path.basename(path) for path in work["files"]]).lower()]
        return works

    # 끝났다고 적기 -in : by = 'user'(끝났어요) | 'later'(뒤에 같은 일을 끝냄) | 'file'(표시나 파일이 없어짐) | 'again'(같은 일의 새 기록이 이어받음)
    def close(self, work_id:int, by:str, now:datetime)->bool:
        with self._open() as db:
            return db.execute("UPDATE works SET closed=?, closed_by=? WHERE id=? AND closed=''", (now.isoformat(timespec="seconds"), by, work_id)).rowcount > 0

    # 알린 날 더하기 => 같은 날 여러 번 살펴도 한 번으로 셈 (FR-015)
    def mark_told(self, work_id:int, day:str):
        work = self.get(work_id)
        if work is not None and day not in work["told"]:
            with self._open() as db:
                db.execute("UPDATE works SET told=? WHERE id=?", (json.dumps(work["told"] + [day]), work_id))

    def set_open_marks(self, work_id:int, count:int):
        with self._open() as db:
            db.execute("UPDATE works SET open_marks=? WHERE id=?", (count, work_id))

    #==================================================================
    # 같은 일인지 모델이 한 답 => 글은 적지 않고 두 글의 지문만
    #==================================================================
    def same_answer(self, pair:str)->bool | None:
        with self._open() as db:
            row = db.execute("SELECT is_same FROM same WHERE pair=?", (pair,)).fetchone()
        return None if row is None else bool(row["is_same"])

    def set_same_answer(self, pair:str, is_same:bool):
        with self._open() as db:
            db.execute("INSERT OR REPLACE INTO same VALUES(?, ?)", (pair, int(is_same)))

    #==================================================================
    # 되풀이하는 일 (US3) => 찾은 것과 사용자의 답
    #==================================================================
    def repeats(self)->list[dict]:
        if not self.exists():
            return []
        with self._open() as db:
            return [_repeat(row) for row in db.execute("SELECT * FROM repeats ORDER BY id").fetchall()]

    def repeat(self, repeat_id:int)->dict | None:
        return next((row for row in self.repeats() if row["id"] == repeat_id), None)

    # 찾은 것 적기 -in : values = {'kind', 'recipe', 'request', 'rhythm', 'weekday', 'day', 'clock', 'dates', 'tools'} -option : repeat_id = 있던 줄 (답은 그대로 둠)
    def put_repeat(self, values:dict, repeat_id:int | None=None)->int:
        names = ["kind", "recipe", "request", "rhythm", "weekday", "day", "clock", "dates", "tools"]
        row = [json.dumps(values[name]) if name in ["dates", "tools"] else values[name] for name in names]
        with self._open() as db:
            if repeat_id is not None:
                db.execute(f'UPDATE repeats SET {", ".join(f"{name}=?" for name in names)} WHERE id=?', (*row, repeat_id))
                return repeat_id
            marks = ", ".join("?" for _ in names)
            return db.execute(f"INSERT INTO repeats({', '.join(names)}, answer, told, reminded) VALUES({marks}, '', '[]', '')", row).lastrowid

    def answer_repeat(self, repeat_id:int, answer:str)->bool:
        assert answer in REPEAT_ANSWERS, f'answer is wrong:{answer}'
        with self._open() as db:
            return db.execute("UPDATE repeats SET answer=? WHERE id=?", (answer, repeat_id)).rowcount > 0

    # 권한 날 더하기 -in : day = '2027-01-04'
    def mark_repeat_told(self, repeat_id:int, day:str):
        row = self.repeat(repeat_id)
        if row is not None and day not in row["told"]:
            with self._open() as db:
                db.execute("UPDATE repeats SET told=? WHERE id=?", (json.dumps(row["told"] + [day]), repeat_id))

    # 제날에 알린 날
    def mark_reminded(self, repeat_id:int, day:str):
        with self._open() as db:
            db.execute("UPDATE repeats SET reminded=? WHERE id=?", (day, repeat_id))

    def drop_repeat(self, repeat_id:int):
        with self._open() as db:
            db.execute("DELETE FROM repeats WHERE id=?", (repeat_id,))

    #==================================================================
    # 지우기
    #==================================================================
    # => 같은 글의 일이 하나도 안 남으면 그 글을 이름으로 쓰던 되풀이도 지움 (지운 글이 거기 남지 않게)
    def drop(self, work_id:int)->bool:
        with self._open() as db:
            is_dropped = db.execute("DELETE FROM works WHERE id=?", (work_id,)).rowcount > 0
            db.execute("DELETE FROM repeats WHERE NOT EXISTS (SELECT 1 FROM works WHERE works.kind=repeats.kind AND works.recipe=repeats.recipe AND works.request=repeats.request)")
            return is_dropped

    # 모두 지우기 => 켜짐은 그대로. 파일을 다시 써서 빈자리에도 남지 않게
    def clear(self):
        if not self.exists():
            return
        with self._open() as db:
            db.execute("DELETE FROM works")
            db.execute("DELETE FROM same")
            db.execute("DELETE FROM repeats")
            db.execute("DELETE FROM memo WHERE name<>'on'")
        db = sqlite3.connect(self.path, timeout=BUSY_WAIT_SEC)
        try:
            db.execute("VACUUM")
        finally:
            db.close()

    # 오래된 것 지우기 (FR-005) -out: 지운 수
    def purge(self, now:datetime, keep_days:int)->int:
        assert keep_days > 0, f'keep_days is wrong'
        limit = now - timedelta(days=keep_days)
        old_ids = [work["id"] for work in self.find(now=now) if datetime.fromisoformat(work["time"]) < limit]
        for work_id in old_ids:
            self.drop(work_id)
        return len(old_ids)


def _repeat(row)->dict:
    repeat = dict(row)
    for name in ["dates", "tools", "told"]:
        repeat[name] = json.loads(repeat[name])
    return repeat


# 표의 한 줄 → dict (목록 칸은 풀고, 안 끝난 일인지 더함)
def _work(row)->dict:
    work = dict(row)
    for name in ["tools", "files", "told"]:
        work[name] = json.loads(work[name])
    work["is_open"] = work["closed"] == "" and open_rule(work) != ""
    return work
