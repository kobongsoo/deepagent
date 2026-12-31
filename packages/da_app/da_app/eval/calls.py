#----------------------------------------------------------------------
# 재열람 · 조회/실행 세기 (DA-040)
# - 왜 : 대화를 많이 줄이면 정답률은 그대로인데 같은 문서를 다시 여는 호출만 늘 수 있다. 정답률만 보면 이 비용을 모른다
# - 재열람 = 한 문항에서 (도구, 문서, 위치) 가 모두 같은 열기를 두 번째부터 센 수. 긴 문서를 이어 읽는 것(위치가 다름)은 아니다
# - 검색어 · 파일 경로는 남기지 않는다. 경로는 지문만 (DA-008 의 원칙)
#----------------------------------------------------------------------

#--------------------------------------------------------------------------------
# 호출 예시
# rows = call_rows(tool_calls=result.tool_calls, side_effects={"get_document": "read"})
# count_requery(rows)                       # {'reopen': 2, 'lookups': 5, 'actions': 0, 'blocked': 0, 'subagent_calls': 0}
# summarize_requery([{"calls": rows}, …])   # 측정 하나의 요약 (calls 칸이 하나도 없으면 None)
#--------------------------------------------------------------------------------
import hashlib
import unicodedata

from da_core import ToolCallRecord

__all__ = ["call_rows", "count_requery", "summarize_requery", "DOC_KEY_ARGS"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
# 문서를 여는 도구 → (문서를 가리키는 인자, 위치를 가리키는 인자들). 여기에 없는 도구는 재열람으로 세지 않음
DOC_KEY_ARGS:dict = {
    "get_document": ("doc_id", ["section_id", "page", "offset"]),
    "read_document": ("path", ["offset"]),
    "mpower_read": ("file", ["offset"]),
}
PATH_TOOLS = {"read_document"}      # 인자가 파일 경로라 지문만 남길 도구
FINGERPRINT_CHARS = 12
# 돌지 않은 호출의 까닭 (ToolCallRecord.reason) => 조회 · 실행이 아니라 '막힘' 으로 셈
BLOCKED_REASONS = {"not_in_recipe", "repeated", "policy_constraint", "hook_denied", "volume_rejected"}


#----------------------------------------------------------------------
# 연 문서와 위치를 가리키는 글
# -in : name = 'get_document', args = {'doc_id': '[d_17]', 'section_id': 3}
# -out: doc_key:str = 'get_document:d_17:section_id=3' (문서를 여는 도구가 아니면 '')
#----------------------------------------------------------------------
def _doc_key(name:str, args:dict)->str:
    if name not in DOC_KEY_ARGS:
        return ""
    doc_arg, place_args = DOC_KEY_ARGS[name]
    document = unicodedata.normalize("NFC", str(args.get(doc_arg) or "")).strip()
    if name in PATH_TOOLS:
        document = document.strip("'\"")                    # 모델이 따옴표째 넣는 경우
    else:
        document = document.strip("[]")
    if document == "":
        return ""
    if name in PATH_TOOLS:
        document = hashlib.sha256(document.encode()).hexdigest()[:FINGERPRINT_CHARS]
    parts = [name, document]
    for place_arg in place_args:
        value = args.get(place_arg)
        if value not in [None, "", 0, "0"]:                 # 비움 · 0 은 처음부터 => 적지 않은 것과 같음
            parts.append(f'{place_arg}={value}')
    return ":".join(parts)


#----------------------------------------------------------------------
# 도구 호출 기록 → 결과 파일에 남길 줄들
# -in : tool_calls = AgentResult.tool_calls, side_effects = {도구 이름: 'read' | 'write' | 'external'}
# -out: [{'name', 'agent', 'ok', 'approval', 'kind': 'read' | 'write' | '', 'blocked', 'doc_key'}]
#----------------------------------------------------------------------
def call_rows(tool_calls:list[ToolCallRecord], side_effects:dict[str, str])->list[dict]:
    rows:list = []
    for record in tool_calls:
        side_effect = side_effects.get(record.name, "")
        kind = side_effect
        if side_effect == "external":                       # 바깥에 저장하는 것도 '실행'
            kind = "write"
        is_blocked = record.approval.startswith("rejected") or record.reason in BLOCKED_REASONS
        rows.append({"name": record.name, "agent": record.agent, "ok": record.ok, "approval": record.approval, "kind": kind,
                     "blocked": is_blocked, "doc_key": _doc_key(name=record.name, args=record.args)})
    return rows


#----------------------------------------------------------------------
# 문항 하나 세기
# => 실패한 열기는 '연 것' 이 아니므로, 그 뒤에 다시 여는 것은 첫 열람
#----------------------------------------------------------------------
def count_requery(calls:list[dict])->dict:
    counts = {"reopen": 0, "lookups": 0, "actions": 0, "blocked": 0, "subagent_calls": 0}
    opened:set = set()                                      # 이 문항에서 이미 연 (도구, 문서, 위치)
    for call in calls:
        if call["agent"] != "main":
            counts["subagent_calls"] += 1
        if call["blocked"]:
            counts["blocked"] += 1
            continue
        if call["kind"] == "read":
            counts["lookups"] += 1
        elif call["kind"] == "write":
            counts["actions"] += 1
        if call["doc_key"] == "" or not call["ok"]:
            continue
        if call["doc_key"] in opened:
            counts["reopen"] += 1
        opened.add(call["doc_key"])
    return counts


#----------------------------------------------------------------------
# 측정 하나 요약
# -in : rows = 문항 목록 (calls 칸이 있는 것만 셈)
# -out: dict | None = calls 칸이 하나도 없음 (예전 결과 · 한 번 호출 측정)
#----------------------------------------------------------------------
def summarize_requery(rows:list[dict])->dict | None:
    counted = [count_requery(row["calls"]) for row in rows if "calls" in row]
    if len(counted) == 0:
        return None

    def total(name:str)->int:
        return sum(counts[name] for counts in counted)
    reopens = [counts["reopen"] for counts in counted]
    return {"items": len(counted), "reopen_total": sum(reopens), "reopen_mean": round(sum(reopens) / len(counted), 2), "reopen_max": max(reopens),
            "reopen_items": sum(1 for reopen in reopens if reopen > 0), "lookups": total("lookups"), "actions": total("actions"),
            "blocked": total("blocked"), "subagent_calls": total("subagent_calls")}
