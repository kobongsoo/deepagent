#----------------------------------------------------------------------
# 권한 진단 — deepagent acl check <ID> … (DA-033)
# - "왜 이 문서가 보이나 · 안 보이나" 를 한 화면에 : 색인 여부 · 문서 그룹 · 관리서버의 지금 판정 · 확인 시각 · 걸린 시간
# - 읽기만 한다. 모델을 부르지 않고, 색인 · 권한 · 연결을 바꾸지 않는다
# - 판정은 실제 검색 · 열기와 같은 길로 한다 : 로컬은 da_retrieve.can_view, 문서중앙화는 커넥터의 index_check
# - 거부됐거나 확인하지 못한 문서의 이름 · 폴더는 어디에도 내지 않는다 (DA-006 FR-007)
#
# 호출 예시
# settings = acl_check_settings(config)
# ids = clean_ids(['d_70f5…', 'F2026…'], max_ids=settings['max_ids'])
# rows = await check_ids(app=app, ids=ids, view_groups=['all'], is_mpower_blocked=False)
# print('\n'.join(format_row(row, slow_sec=2.0) for row in rows))
#----------------------------------------------------------------------
import re
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime

from da_core import ConfigError, MpowerError, PortError, remove_hidden_characters
from da_retrieve import can_view

__all__ = ["AclCheckRow", "AclIdError", "acl_check_settings", "clean_ids", "check_ids", "format_row", "rows_as_json"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
LOCAL_ID = re.compile(r"d_[0-9a-f]{16}")                    # 로컬 색인 문서
MPOWER_ID = re.compile(r"m_[0-9a-f]{16}")                   # 문서중앙화 색인 문서
FILE_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_\-]{0,127}")   # 문서중앙화 파일 ID (영문 · 숫자)
OUR_PREFIXES = ("d_", "m_", "f_")                           # deepagent 가 붙이는 번호 => 이 모양인데 틀렸으면 파일 ID 로 보지 않음
SETTING_RANGES = {"max_ids": (1, 500), "slow_sec": (0.1, 60)}
ZERO_NOTE = "검색 · 열기에서는 이 문서를 0건으로 다룹니다"
WRONG_ANSWER_ERRORS = (KeyError, TypeError, ValueError)     # 커넥터가 약속과 다른 모양으로 답했을 때 나는 오류들
# 확인하지 못한 까닭 → 화면 글
UNKNOWN_TEXTS = {"not_connected": "문서중앙화에 연결 안 됨. --connect 를 붙이면 브라우저에서 허락받은 뒤 확인합니다",
                 "not_approved": "색인을 허락받지 않은 연결. --connect 로 다시 연결하며 '색인도 허락' 칸을 고르세요",
                 "policy": "관리자 정책으로 꺼짐", "session": "연결의 기한이 지남", "index_db": "문서중앙화 색인 DB 가 답하지 않음",
                 "network": "network, 관리서버와 통신하지 못함", "wrong_answer": "커넥터의 답을 알아볼 수 없음"}


# ID 를 잘못 적음 => 종료 코드 1
class AclIdError(Exception):
    pass


# 문서 하나의 판정
@dataclass
class AclCheckRow:
    id:str                                              # 넣은 ID 그대로
    kind:str = "none"                                   # 'local' | 'mpower' | 'none' (색인에 없음)
    status:str = ""                                     # 색인 상태 'ok' | 'failed' (허용된 문서와 로컬 문서만)
    chunks:int = 0                                      # 청크 수 (위와 같음)
    title:str = ""                                      # 허용일 때만
    groups:list = field(default_factory=list)           # 로컬: 문서 그룹
    view_groups:list = field(default_factory=list)      # 로컬: 보기 범위
    verdict:str = "not_indexed"                         # 'allowed' | 'denied' | 'unknown' | 'not_indexed'
    error_code:str = ""                                 # unknown 일 때 까닭 (not_connected · network · policy …)
    checked_at:str = ""                                 # 확인한 시각 (이 컴퓨터 시간대, 초까지)
    latency_sec:float | None = None                     # 관리서버에 묻는 데 걸린 시간 (묻지 않았으면 None)


#----------------------------------------------------------------------
# 설정 [acl_check] 읽기
# -out: {'enabled': True, 'max_ids': 50, 'slow_sec': 2.0} (값이 틀렸으면 ConfigError)
#----------------------------------------------------------------------
def acl_check_settings(config:dict)->dict:
    settings = {"enabled": True, "max_ids": 50, "slow_sec": 2.0, **config.get("acl_check", {})}
    if not isinstance(settings["enabled"], bool):
        raise ConfigError(f'[acl_check].enabled 는 true · false 여야 함:{settings["enabled"]!r}')
    for key, (low, high) in SETTING_RANGES.items():
        value = settings[key]
        is_number = isinstance(value, int if key == "max_ids" else (int, float)) and not isinstance(value, bool)
        if not is_number or not low <= value <= high:
            raise ConfigError(f'[acl_check].{key} 는 {low} ~ {high} 여야 함:{value!r}')
    return settings


#----------------------------------------------------------------------
# 넣은 ID 다듬기 => 같은 ID 는 한 번만, 대괄호는 뗌 ('[d_70f5…]' 처럼 답에서 복사한 것)
# -out: ids:list (모양이 틀렸거나 너무 많으면 AclIdError)
#----------------------------------------------------------------------
def clean_ids(texts:list[str], max_ids:int)->list[str]:
    ids:list = []
    for text in texts:
        one_id = text.strip().strip("[]")
        if _id_kind(one_id) == "":
            raise AclIdError(f'문서 번호의 모양이 아닙니다: {text!r} — 로컬 색인 문서(d_ 와 16자), 문서중앙화 색인 문서(m_ 와 16자), '
                             '문서중앙화 파일 ID(영문 · 숫자) 가운데 하나를 적어 주세요. 번호는 deepagent status 로 볼 수 있습니다')
        if one_id not in ids:
            ids.append(one_id)
    if len(ids) > max_ids:
        raise AclIdError(f'한 번에 {max_ids}개까지만 확인합니다 (넣은 것 {len(ids)}개, 설정 [acl_check].max_ids)')
    return ids


# ID 의 종류 -out: 'local' | 'mpower' | 'file' | '' (모양이 틀림)
def _id_kind(one_id:str)->str:
    if LOCAL_ID.fullmatch(one_id) is not None:
        return "local"
    if MPOWER_ID.fullmatch(one_id) is not None:
        return "mpower"
    is_our_shape = one_id.lower().startswith(OUR_PREFIXES)
    if not is_our_shape and FILE_ID.fullmatch(one_id) is not None:
        return "file"
    return ""


def _now_text()->str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


#######################################################################################################
# 판정
#######################################################################################################
#----------------------------------------------------------------------
# ID 들을 판정 => 관리서버에는 한 번만 묻는다 (FR-011)
# -in : app = App, ids = clean_ids 결과, view_groups = ['all'], is_mpower_blocked = 정책이 문서중앙화를 막았는지
# -out: rows:list[AclCheckRow] (넣은 차례대로. 파일 하나가 색인 문서 여러 개면 여러 줄)
#----------------------------------------------------------------------
async def check_ids(app, ids:list[str], view_groups:list[str], is_mpower_blocked:bool)->list[AclCheckRow]:
    local_ids = [one_id for one_id in ids if _id_kind(one_id) == "local"]
    mpower_ids = [one_id for one_id in ids if _id_kind(one_id) != "local"]
    rows_by_id:dict = {}
    if len(local_ids) > 0:
        documents = await app.store.list_documents()
        for one_id in local_ids:
            rows_by_id[one_id] = [_check_local(one_id=one_id, document=documents.get(one_id), view_groups=view_groups)]
    if len(mpower_ids) > 0:
        rows_by_id.update(await _check_mpower(app=app, ids=mpower_ids, is_blocked=is_mpower_blocked))
    rows:list = []
    for one_id in ids:
        rows += rows_by_id[one_id]
    return rows


# 로컬 문서 하나 => 검색 · 열기가 쓰는 규칙 그대로
def _check_local(one_id:str, document:dict | None, view_groups:list[str])->AclCheckRow:
    row = AclCheckRow(id=one_id, checked_at=_now_text())
    if document is None:
        return row
    row.kind = "local"
    row.status = document.get("status", "")
    row.chunks = document.get("chunks", 0) or 0
    row.groups = list(document.get("acl_groups") or [])
    row.view_groups = list(view_groups)
    is_allowed = can_view(acl_groups=row.groups, groups=view_groups)
    if not is_allowed:
        row.verdict = "denied"
    elif document.get("content_hash"):
        row.verdict = "allowed"
        row.title = document.get("title", "")
    return row                                          # 볼 수는 있지만 색인에 성공한 적이 없으면 'not_indexed' 그대로


#----------------------------------------------------------------------
# 문서중앙화 문서들 => 색인 기록에서 (폴더, 파일)을 찾아 관리서버에 한 번에 물음
# -out: {id: [AclCheckRow, …]}
#----------------------------------------------------------------------
async def _check_mpower(app, ids:list[str], is_blocked:bool)->dict[str, list[AclCheckRow]]:
    def all_unknown(code:str)->dict:
        return {one_id: [AclCheckRow(id=one_id, kind="mpower", verdict="unknown", error_code=code, checked_at=_now_text())] for one_id in ids}

    # 1) 물을 수 있는 상태인지 => 허용 화면은 여기서 열지 않음 (FR-009)
    if is_blocked:
        return all_unknown("policy")
    if not app.mpower.link.has_key():
        return all_unknown("not_connected")
    if not app.mpower.link.can_index():
        return all_unknown("not_approved")

    # 2) 지금 로그인한 사람의 색인에서 찾기
    try:
        documents = await app.my_mpower_documents()
    except MpowerError as e:
        return all_unknown(e.code)
    except PortError:
        return all_unknown("index_db")
    except WRONG_ANSWER_ERRORS:
        return all_unknown("wrong_answer")
    found_by_id = {one_id: _find_documents(one_id=one_id, documents=documents) for one_id in ids}
    files:list = []
    for found in found_by_id.values():
        for document in found:
            pair = (document["folder_key"], document["file_id"])
            if pair not in files:
                files.append(pair)

    # 3) 관리서버에 한 번에 묻기
    alive:list = []
    error_code:str = ""
    latency_sec:float | None = None
    checked_at = _now_text()
    if len(files) > 0:
        start_time = time.monotonic()
        try:
            alive = await app.mpower.index_check(files)
        except MpowerError as e:
            error_code = e.code
        except WRONG_ANSWER_ERRORS:                     # 모양이 틀린 답 => 거부로 보이지 않게 '확인 못 함'
            error_code = "wrong_answer"
        latency_sec = round(time.monotonic() - start_time, 2)

    # 4) 줄 만들기
    rows_by_id:dict = {}
    for one_id, found in found_by_id.items():
        rows:list = []
        for document in found:
            row = AclCheckRow(id=one_id, kind="mpower", verdict="denied", checked_at=checked_at, latency_sec=latency_sec)
            is_alive = (document["folder_key"], document["file_id"]) in alive
            if error_code != "":
                row.verdict, row.error_code = "unknown", error_code
            elif is_alive:                              # 허용일 때만 이름 · 색인 상태를 채움
                row.verdict = "allowed"
                row.title = document.get("name") or document.get("title", "")
                row.status = document.get("status", "")
                row.chunks = document.get("chunks", 0) or 0
            rows.append(row)
        if len(rows) == 0:
            rows.append(AclCheckRow(id=one_id, checked_at=checked_at))
        rows_by_id[one_id] = rows
    return rows_by_id


# 색인 문서 번호나 파일 ID 로 색인 기록 찾기
def _find_documents(one_id:str, documents:dict[str, dict])->list[dict]:
    if _id_kind(one_id) == "mpower":
        return [documents[one_id]] if one_id in documents else []
    return [document for document in documents.values() if document.get("file_id") == one_id]


#######################################################################################################
# 보이기
#######################################################################################################
#----------------------------------------------------------------------
# 판정 한 줄
# -in : slow_sec = 관리서버가 이보다 늦게 답했으면 '[느림]' 을 붙임
#----------------------------------------------------------------------
def format_row(row:AclCheckRow, slow_sec:float)->str:
    if row.kind == "none":
        text = "색인에 없음"
        if _id_kind(row.id) == "file":
            text += " (색인 전 — 관리서버 판정은 chat 의 '/mpower index \"폴더\"' 뒤에 볼 수 있음)"
        return f'[{row.id}] {text}'
    title_text = f' · 「{remove_hidden_characters(row.title)}」' if row.title != "" else ""
    chunk_text = f' · 청크 {row.chunks}' if row.verdict == "allowed" else ""
    status_text = " · 마지막 색인은 실패" if row.status == "failed" else ""

    # 1) 로컬
    if row.kind == "local":
        groups_text = ",".join(row.groups) if len(row.groups) > 0 else "없음"
        verdicts = {"allowed": "보임", "denied": "안 보임 (겹치는 그룹 없음)", "not_indexed": "안 보임 (색인에 성공한 적이 없어 찾을 글이 없음)"}
        verdict_text = verdicts[row.verdict]
        if len(row.groups) == 0:
            verdict_text = "안 보임 (문서에 그룹이 없음)"
        return (f'[{row.id}] 로컬 색인{chunk_text}{status_text} · 문서 그룹 {groups_text} · 보기 범위 {",".join(row.view_groups)} · '
                f'판정: {verdict_text}{title_text}')

    # 2) 문서중앙화
    time_text = ""
    if row.latency_sec is not None:
        slow_text = " [느림]" if row.latency_sec > slow_sec else ""
        time_text = f' · 확인 {row.checked_at[11:19]} · {row.latency_sec:.2f}초{slow_text}'
    if row.verdict == "unknown":
        reason = UNKNOWN_TEXTS.get(row.error_code, row.error_code)
        return f'[{row.id}] 문서중앙화 · 관리서버 판정: 확인 못 함 ({reason}){time_text} — {ZERO_NOTE}'
    verdict_text = "허용" if row.verdict == "allowed" else "거부 (이유는 관리서버가 알려 주지 않음)"
    return f'[{row.id}] 문서중앙화 색인{chunk_text}{status_text} · 관리서버 판정: {verdict_text}{time_text}{title_text}'


def rows_as_json(rows:list[AclCheckRow])->dict:
    return {"checked_at": _now_text(), "rows": [asdict(row) for row in rows]}
