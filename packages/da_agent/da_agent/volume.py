#----------------------------------------------------------------------
# 대량 열람 · 근무 시간 밖 열람 확인 (DA-036)
# - 문서 전체를 여는 도구가 돌기 직전에 오늘 연 문서 수와 시각을 보고, 문턱을 넘으면 사용자에게 한 번 묻게 한다
# - 질문 하나에 한 번만 묻는다. 거절하면 그 질문의 남은 열람은 모두 거절
# - 모델 · 서버를 부르지 않는다. 문서 이름 · 경로는 어디에도 적지 않는다 (지문만)
#
# 호출 예시
# guard = VolumeGuard(store=VolumeStore("logs"), daily_reads=50, count_tools=["get_document"])
# note = guard.check(key="d_0123456789abcdef", scope=scope)     # None 이면 그대로 열어도 됨
#----------------------------------------------------------------------
import hashlib
import sqlite3
from datetime import datetime

from da_core import VOLUME_LINE_START, RunScope, WorkHours
from da_core.workhours import DAY_NAMES

__all__ = ["VolumeGuard", "volume_question", "VOLUME_REFUSED_TEXT"]

VOLUME_REFUSED_TEXT = "오류: 열람 확인을 받지 못해 더 읽지 않습니다. 다른 문서도 열지 말고, 지금까지 얻은 내용으로만 답하고 열람 확인을 받지 못했다고 알리세요."


# 문서 하나의 지문 (sha256 앞 16자)
def _doc_hash(key:str)->str:
    return hashlib.sha256(key.encode("utf-8")).hexdigest()[:16]


class VolumeGuard:

    #------------------------------------------------------------------
    # 클래스 초기화
    # -in : store = VolumeStore (look · add), daily_reads = 하루 문턱 (0 이면 수로는 묻지 않음), count_tools = 셀 도구 이름들
    # -option : work_hours = WorkHours (default=None → 근무 시간을 보지 않음)
    # -option : allow_scheduled_off_hours = True 면 예약 실행은 근무 시간 밖이어도 됨 (하루 수는 그대로 셈)
    # -option : now = 지금 시각을 주는 함수 (시험에서 바꿔 끼움)
    #------------------------------------------------------------------
    def __init__(self, store, daily_reads:int, count_tools:list[str], work_hours:WorkHours | None=None,
                 allow_scheduled_off_hours:bool=False, now=lambda: datetime.now().astimezone()):
        self.store = store
        self.daily_reads = daily_reads
        self.count_tools = count_tools
        self.work_hours = work_hours
        self.allow_scheduled_off_hours = allow_scheduled_off_hours
        self.now = now

    #------------------------------------------------------------------
    # 이 문서를 열기 전에 물어야 하는지
    # => 모델이 한 번에 여러 문서를 부르면 아직 열지 않은 것까지 세야 하므로, 통과시킨 문서를 장부(volume_pending)에 적어 둠
    # -in : key = 문서를 가리키는 글 ('' 이면 열 문서가 없음), scope = 이 질문의 장부
    # -option : is_scheduled = 예약 실행인지
    # -out: note:dict | None = {'reason': 'daily' | 'off_hours' | 'count_failed', 'count', 'limit', 'at'} (None 이면 묻지 않음)
    #------------------------------------------------------------------
    def check(self, key:str, scope:RunScope, is_scheduled:bool=False)->dict | None:
        if key == "" or scope.volume_decision != "":
            return None
        doc_hash = _doc_hash(key)
        now = self.now()
        note:dict = {"reason": "", "count": 0, "limit": self.daily_reads, "at": now.isoformat(timespec="seconds")}

        # 1) 오늘 수 (이번 문서 · 이 질문에서 열기로 한 문서까지)
        is_known = doc_hash in scope.volume_pending
        try:
            is_counted, count = self.store.look(day=now.date().isoformat(), doc_hash=doc_hash)
            is_known = is_known or is_counted
            note["count"] = count + len(scope.volume_pending) + (0 if is_known else 1)
            if self.daily_reads > 0 and not is_known and note["count"] > self.daily_reads:
                note["reason"] = "daily"
        except (sqlite3.Error, OSError):                # 셀 수 없으면 묻는 쪽으로
            if self.daily_reads > 0:
                note["reason"] = "count_failed"

        # 2) 근무 시간
        is_exempt = is_scheduled and self.allow_scheduled_off_hours
        if self.work_hours is not None and not is_exempt and self._is_off(now):
            note["reason"] = "off_hours"

        if note["reason"] != "":
            return note
        if not is_known:
            scope.volume_pending.add(doc_hash)
        return None

    #------------------------------------------------------------------
    # [bong][2027-01-02] 문서 여럿을 한 번에 열기 전에 물어야 하는지 (DA-053 FR-015) => 장부에는 적지 않음. 읽은 뒤 finish 가 셈
    # -in : keys = 열 문서들을 가리키는 글
    # -out: note:dict | None (check 와 같음)
    #------------------------------------------------------------------
    def plan(self, keys:list[str], scope:RunScope)->dict | None:
        if scope.volume_decision != "":
            return None
        now = self.now()
        note:dict = {"reason": "", "count": 0, "limit": self.daily_reads, "at": now.isoformat(timespec="seconds")}
        try:
            new_count, count = 0, 0
            for doc_hash in {_doc_hash(key) for key in keys}:
                is_counted, count = self.store.look(day=now.date().isoformat(), doc_hash=doc_hash)
                if not is_counted and doc_hash not in scope.volume_pending:
                    new_count += 1
            note["count"] = count + len(scope.volume_pending) + new_count
            if new_count > 0 and 0 < self.daily_reads < note["count"]:
                note["reason"] = "daily"
        except (sqlite3.Error, OSError):                # 셀 수 없으면 묻는 쪽으로
            if self.daily_reads > 0:
                note["reason"] = "count_failed"
        if self.work_hours is not None and self._is_off(now):
            note["reason"] = "off_hours"
        return note if note["reason"] != "" else None

    # 휴일 표가 도는 중에 깨졌으면 묻는 쪽으로
    def _is_off(self, now:datetime)->bool:
        try:
            return self.work_hours.is_off(now)
        except ValueError:
            return True

    #------------------------------------------------------------------
    # 도구가 끝난 뒤 => 성공한 열기만 셈
    # -out: is_saved:bool (False 면 적지 못함 => 이 질문 안에서는 장부로 계속 셈)
    #------------------------------------------------------------------
    def finish(self, key:str, scope:RunScope, is_ok:bool)->bool:
        if key == "":
            return True
        doc_hash = _doc_hash(key)
        if not is_ok:
            scope.volume_pending.discard(doc_hash)
            return True
        now = self.now()                                # 자정을 걸치면 연 순간의 날짜로
        try:
            self.store.add(day=now.date().isoformat(), doc_hash=doc_hash, at=now.isoformat(timespec="seconds"), run_id=scope.run_id)
        except (sqlite3.Error, OSError):
            scope.volume_pending.add(doc_hash)
            return False
        scope.volume_pending.discard(doc_hash)
        return True


#----------------------------------------------------------------------
# 승인 카드에 보일 글
# -in : note = check 결과, title = 이번에 열 문서 이름 ('' 이면 뺌)
# -out: '[열람 확인] 오늘 열람 51건 (문턱 50건) — 계속 읽을까요? (이번 문서: 휴가 규정)'
#----------------------------------------------------------------------
def volume_question(note:dict, title:str="")->str:
    parts:list = []
    if note["reason"] == "off_hours":
        at = datetime.fromisoformat(note["at"])
        parts.append(f'근무 시간 밖 ({DAY_NAMES[at.weekday()]} {at:%H:%M}) 문서 열람')
    if note["reason"] == "count_failed":
        parts.append("오늘 연 문서 수를 확인하지 못함")
    elif note["reason"] == "daily" or 0 < note["limit"] < note["count"]:
        parts.append(f'오늘 열람 {note["count"]}건 (문턱 {note["limit"]}건)')
    title_text = f' (이번 문서: {title})' if title != "" else ""
    return f'{VOLUME_LINE_START}{" · ".join(parts)} — 계속 읽을까요?{title_text}'
