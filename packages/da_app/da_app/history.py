#----------------------------------------------------------------------
# 실행 기록 다시 보기 — deepagent history (DA-008)
# - logs/runs-YYYYMMDD.jsonl (실행) 과 logs/mpower-used-YYYYMM.jsonl (문서중앙화 열람) 을 읽기만 한다
# - 기록에 없는 글(질문 · 답 · 인자 값)은 지어내거나 다른 곳에서 가져오지 않는다 (FR-006)
# - 예전 판 줄: 판 번호가 없으면 0, 승인 칸이 없으면 '기록 없음'
#
# 호출 예시
# rows, broken = read_runs('logs')
# print(format_list(filter_runs(rows, tool='create_document')))
# row, candidates = find_run(rows, '3f2a')
# print(format_run(row, uses=read_mpower_uses('logs')[0]))
#----------------------------------------------------------------------
import json
from datetime import datetime

from da_core import ARG_NAMES, VIOLATION_NAMES, counts_text                       # [bong][2026-12-25] 인자의 화면 이름 (DA-023)

__all__ = ["run_schema", "call_approval", "find_run", "filter_runs", "format_run", "format_list", "format_candidates",
           "as_json_lines", "MIN_RUN_PREFIX", "STATUS_VALUES"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
MIN_RUN_PREFIX = 4                              # run_id 를 앞 몇 자부터 받을지
STATUS_VALUES = ["ok", "degraded", "limit", "error"]
# 승인 결정 → 화면 글
APPROVAL_TEXTS = {"none": "", "approved": "승인(사용자)", "approved_masked": "개인정보 가리고 승인", "auto_grade": "묻지 않음(공개 등급)", "rejected_user": "거절(사용자)",
                  "rejected_no_approver": "거절(승인 불가 실행)", "unknown": "승인 기록 없음"}
REJECTED_VALUES = ["rejected_user", "rejected_no_approver"]
BRANCH_NAMES = {"local": "내 PC 색인", "mpower": "문서중앙화"}       # [bong][2026-12-31] DA-043
ACL_VERDICTS = {"allowed": "허용", "denied": "거부", "unknown": "확인 못 함", "not_indexed": "색인에 없음"}      # [bong][2026-12-29] DA-033


#######################################################################################################
# 예전 판 줄도 같은 모양으로 읽기
#######################################################################################################
# 줄의 판 번호 (없으면 0)
def run_schema(row:dict)->int:
    value = row.get("schema", 0)
    if isinstance(value, int):
        return value
    return 0


# 도구 호출의 승인 결정 (칸이 없는 예전 줄은 'unknown')
def call_approval(tool_call:dict)->str:
    value = tool_call.get("approval", "unknown")
    if value in APPROVAL_TEXTS:
        return value
    return "unknown"


# [bong][2027-01-01] 개인정보 가림 (DA-048) -out: ' · 가림 전화번호 2 · 이름 1 (S → O)' (가리지 않았으면 '')
def _masked_text(call:dict)->str:
    masked = call.get("masked")
    if not isinstance(masked, dict) or not isinstance(masked.get("counts"), dict):
        return ""
    names = {"unknown": "확인 못 함", "skipped": "검사 안 함"}
    before, after = masked.get("before", "?"), call.get("grade", "?")
    return f' · 가림 {counts_text(masked["counts"])} ({names.get(before, before)} → {names.get(after, after)})'


# [bong][2026-12-23] 저장 전에 본 등급 -out: ' · 등급 S(0.82)' | ' · 등급 확인 못 함' | '' (검사하지 않은 호출, DA-015)
def _grade_text(call:dict)->str:
    grade = call.get("grade", "")
    if grade in ["C", "S", "O"]:
        confidence = call.get("grade_confidence")
        confidence_text = f'({confidence:.2f})' if isinstance(confidence, (int, float)) else ""
        return f' · 등급 {grade}{confidence_text}'
    texts = {"unknown": " · 등급 확인 못 함", "skipped": " · 등급 검사 안 함"}
    return texts.get(grade, "")


# [bong][2026-12-25] 저장할 이름 · 폴더의 출처 => 알릴 것만 (DA-023)
# -out: ' · 문서 글에서 온 파일 이름' | ' · 출처 확인 못 함(폴더)' | ''
def _provenance_text(call:dict)->str:
    origins = call.get("provenance")
    if not isinstance(origins, dict):
        return ""
    text = ""
    for origin, title in [("document", "문서 글에서 온 {names}"), ("unknown", "출처 확인 못 함({names})")]:
        names = [ARG_NAMES.get(name, name) for name, value in origins.items() if value == origin]
        if len(names) > 0:
            text += f' · {title.format(names=", ".join(names))}'
    return text


# [bong][2026-12-28] 서식 항목 추출의 개수 -out: ' · 문서 5건 · 맞음 12 · 확인 필요 2 · 찾지 못함 1' | '' (DA-031)
def _extraction_text(call:dict)->str:
    note = call.get("extraction")
    if not isinstance(note, dict) or len(note) == 0:
        return ""
    text = f' · 문서 {note.get("docs", 0)}건'
    if note.get("survey") is True:                      # [bong][2027-01-02] 문서 전체 훑기 -out: ' · 문서 120건 · 끝까지 읽음 118 · 못 읽음 2 · 찾음 7' (DA-053)
        names = [("word_docs", "낱말 있는 문서"), ("read", "끝까지 읽음"), ("partial", "일부만"), ("failed", "못 읽음"), ("unread", "읽지 않음"), ("left", "나머지"), ("found", "찾음"), ("check", "확인 필요")]
        return text + "".join(f' · {title} {note[key]}' for key, title in names if note.get(key, 0) > 0)
    #==============================================================
    # [bong][2026-12-29] 색인에 저장 · 조건으로 찾기 -out: ' · 문서 5건 · 9칸 저장 · 바꿈 2' | ' · 문서 7건 · 낡음 2 · 모름 1' (DA-035)
    #==============================================================
    if note.get("index") == "save":
        text += f' · {note.get("saved", 0)}칸 저장'
    for key, title in [("replaced", "바꿈"), ("skipped", "저장 안 함"), ("stale", "낡음"), ("unknown", "모름")]:
        if note.get(key, 0) > 0:
            text += f' · {title} {note[key]}'
    for key, title in [("ok", "맞음"), ("check", "확인 필요"), ("missing", "찾지 못함"), ("failed", "읽기 실패")]:
        if note.get(key, 0) > 0:
            text += f' · {title} {note[key]}'
    return text


#----------------------------------------------------------------------
# [bong][2026-12-29] 열람 확인 판정 (DA-036) -out: ' · 열람 51/50 허락' | ' · 근무 시간 밖(02:14) 거절' (묻지 않았으면 '')
#----------------------------------------------------------------------
def _volume_text(call:dict)->str:
    volume = call.get("volume")
    if not isinstance(volume, dict) or len(volume) == 0:
        return ""
    decisions = {"approved": "허락", "rejected_user": "거절", "rejected_no_approver": "물을 수 없어 거절"}
    decision = decisions.get(volume.get("decision"), "?")
    if volume.get("reason") == "off_hours":
        return f' · 근무 시간 밖({str(volume.get("at", ""))[11:16]}) 열람 {decision}'
    if volume.get("reason") == "count_failed":
        return f' · 열람 수 확인 못 함 {decision}'
    return f' · 열람 {volume.get("count", "?")}/{volume.get("limit", "?")} {decision}'


#----------------------------------------------------------------------
# [bong][2026-12-30] 훅 판정 (DA-037) -out: ' · 훅 dlp_check 거부' | ' · 훅 dlp_check 물음 허락' | ' · 훅 dlp_check 시간 초과' (모두 허용이면 '')
#----------------------------------------------------------------------
def _hook_text(call:dict)->str:
    hooks = call.get("hooks")
    if not isinstance(hooks, list):
        return ""
    asked = {"approved": "물음 허락", "rejected_user": "물음 거절"}.get(call_approval(call), "물을 수 없어 거부")
    titles = {"deny": "거부", "ask": asked, "error": "실패", "timeout": "시간 초과"}
    text = ""
    for hook in hooks:
        if isinstance(hook, dict) and hook.get("decision") in titles:
            text += f' · 훅 {hook.get("name", "?")} {titles[hook["decision"]]}'
            if hook.get("reason"):                      # 글 저장을 켠 기록에만 있음
                text += f'({hook["reason"]})'
    return text


# [bong][2026-12-29] 권한 진단 한 줄 -out: '권한 진단 3건 · 허용 1 · 거부 1 · 색인에 없음 1' (DA-033)
def _acl_check_text(row:dict)->str:
    verdicts = [checked.get("verdict") for checked in row.get("rows") or []]
    text = f'권한 진단 {len(verdicts)}건'
    for verdict, title in ACL_VERDICTS.items():
        if verdict in verdicts:
            text += f' · {title} {verdicts.count(verdict)}'
    return text


def _tool_calls(row:dict)->list[dict]:
    calls = row.get("tool_calls")
    if not isinstance(calls, list):
        return []
    result:list = []
    for call in calls:
        if isinstance(call, dict):
            result.append(call)
    return result


def _is_rejected(row:dict)->bool:
    for call in _tool_calls(row):
        if call_approval(call) in REJECTED_VALUES:
            return True
    return False


# '2026-12-20T14:02:11+09:00' → '12-20 14:02' (읽을 수 없으면 앞 16자)
def _short_time(text:str)->str:
    try:
        moment = datetime.fromisoformat(text)
    except (TypeError, ValueError):
        return str(text)[:16]
    return moment.strftime("%m-%d %H:%M")


# 숫자 초 → '12.4초' (없으면 '?초')
def _seconds(value)->str:
    if isinstance(value, (int, float)):
        return f'{value:.1f}초'
    return "?초"


#######################################################################################################
# 찾기 · 거르기
#######################################################################################################
#----------------------------------------------------------------------
# run_id 앞부분으로 실행 하나 찾기 (FR-003)
# -in : rows = read_runs 결과, prefix = '3f2a' (MIN_RUN_PREFIX 자 이상)
# -out: (row, candidates) — 하나면 (그 줄, []), 여럿이면 (None, 후보들), 없으면 (None, [])
#----------------------------------------------------------------------
def find_run(rows:list[dict], prefix:str)->tuple[dict | None, list[dict]]:
    prefix = prefix.strip().lower()
    assert len(prefix) >= MIN_RUN_PREFIX, f'run prefix is too short'
    matched:list = []
    for row in rows:
        run_id = str(row.get("run_id", "")).lower()
        if run_id.startswith(prefix):
            matched.append(row)
    if len(matched) == 1:
        return matched[0], []
    return None, matched


#----------------------------------------------------------------------
# 목록 거르기 (FR-004) → 새것부터
# -option : since = '2026-12-20' 이날부터, tool = 이 도구를 부른 실행만, status = 'error' 등
# -option : rejected = True 이면 거절이 있는 실행만, limit = 몇 개까지 (0 이면 모두)
#----------------------------------------------------------------------
# [bong][2026-12-21] -option : schedule = 'sch_01' 이면 그 예약의 실행만 (DA-011)
# [bong][2026-12-29] -option : volume = True 면 열람 확인이 있었던 실행만 (DA-036)
def filter_runs(rows:list[dict], since:str="", tool:str="", status:str="", rejected:bool=False, limit:int=20,
                schedule:str="", source:str="", volume:bool=False, hook:bool=False)->list[dict]:      # [bong][2026-12-23] source = 'mcp' 면 그 출처의 실행만 (DA-017)
    picked:list = []
    for row in rows:
        time_text = str(row.get("time", ""))
        is_too_old = since != "" and time_text[:10] < since
        if is_too_old:
            continue
        if tool != "":
            names = [call.get("name") for call in _tool_calls(row)]       # 이 실행이 부른 도구 이름들
            if tool not in names:
                continue
        if status != "" and row.get("status") != status:
            continue
        if rejected and not _is_rejected(row):
            continue
        if schedule != "" and row.get("schedule_id") != schedule:
            continue
        if source != "" and row.get("source") != source:
            continue
        if volume and all(_volume_text(call) == "" for call in _tool_calls(row)):
            continue
        if hook and all(_hook_text(call) == "" for call in _tool_calls(row)):      # [bong][2026-12-30] DA-037
            continue
        picked.append(row)

    # 새것부터 (같은 시각이면 파일에 쓰인 차례를 거꾸로)
    ordered = list(reversed(picked))
    ordered.sort(key=lambda row: str(row.get("time", "")), reverse=True)
    if limit > 0:
        ordered = ordered[:limit]
    return ordered


#######################################################################################################
# 화면 글
#######################################################################################################
#----------------------------------------------------------------------
# 실행 하나 → 여러 줄 글 (SC-001: 도구 순서 · 근거 · 인용 검사가 원래 줄과 같아야 함)
# -in : row = 실행 기록 한 줄, uses = read_mpower_uses 결과 (같은 run_id 만 골라 보임, FR-005)
# -out: str
#----------------------------------------------------------------------
def format_run(row:dict, uses:list[dict])->str:
    lines:list = []

    # 1) 머리 : 시각 · 상태 · 걸린 시간 · 질문 길이
    question_note = ""
    if "question" in row:
        question_note = f' · 질문: {row["question"]}'
    else:
        question_note = f' · 질문 {row.get("question_chars", "?")}자 (글은 저장 안 함)'
    lines.append(f'{_short_time(row.get("time", ""))} · {row.get("status", "?")} · {_seconds(row.get("elapsed_sec"))}{question_note}')
    schedule_text = ""
    if row.get("schedule_id"):
        schedule_text = f' · 예약 {row["schedule_id"]}'         # [bong][2026-12-21] DA-011
    recipe_text = ""
    if isinstance(row.get("recipe"), dict):
        recipe_text = f' · 레시피 {row["recipe"].get("name", "?")} {row["recipe"].get("sha", "")}'      # [bong][2026-12-23] DA-013
    source_text = ""
    if row.get("source"):
        source_text = f' · 출처 {row["source"]} {row.get("client", "")}'.rstrip()      # [bong][2026-12-23] DA-017
    policy_text = ""
    if row.get("policy_sha"):
        policy_text = f' · 관리자 정책 {str(row["policy_sha"])[:12]}'          # [bong][2026-12-23] DA-014
    memory_text = ""
    if row.get("memory_chars"):
        memory_text = f' · 사용자 지침 {row["memory_chars"]}자 {row.get("memory_hash", "")}'      # [bong][2026-12-23] DA-016
    lines.append(f'run_id {row.get("run_id", "?")} · 기록 판 {run_schema(row)}{schedule_text}{recipe_text}{source_text}{policy_text}{memory_text}')
    if row.get("error"):
        lines.append(f'오류: {row["error"]}')

    # [bong][2026-12-25] 화면 안내는 도구 · 근거가 없음 => 프로그램 · 단계 수 · 끝난 까닭만 (DA-025)
    guide = row.get("guide")
    if isinstance(guide, dict):
        lines.append(f'화면 안내 · {guide.get("app", "?")} · {guide.get("steps", "?")}단계 (조심 {guide.get("cautions", 0)}) · 끝난 까닭 {guide.get("end", "?")} · 모델 호출 {row.get("model_calls", "?")}번')
        for number, text in enumerate(guide.get("texts", []), start=1):
            lines.append(f'{number:>2} {text}')
        return "\n".join(lines)

    # [bong][2026-12-25] 화면 레시피 (DA-026)
    # [bong][2026-12-25] 프로그램 레시피 (DA-029)
    app_recipe = row.get("app_recipe")
    if isinstance(app_recipe, dict):
        lines.append(f'프로그램 레시피 · {app_recipe.get("program", "?")} · {app_recipe.get("steps_done", "?")}/{app_recipe.get("steps_total", "?")}단계 · '
                     f'끝난 까닭 {app_recipe.get("end", "?")} · 승인 {"함" if app_recipe.get("approved") else "안 함"} · 캡처 {app_recipe.get("pictures", "?")}번 · '
                     f'걸린 시간 {_seconds(app_recipe.get("run_sec"))} · 그 뒤 사람이 보냈는지는 모름')
        for name, text in app_recipe.get("values", {}).items():
            lines.append(f'   {name}: {text}')
        return "\n".join(lines)

    web_form = row.get("web_form")
    if isinstance(web_form, dict):
        login_text = {"auto": "자동", "person": "직접"}.get(web_form.get("login"), "안 함")
        # [bong][2026-12-25] 쇼핑 레시피는 담겼다는 글이 화면에 나왔는지 (DA-028)
        result_text = {"added": "장바구니에 담김", "unknown": "담겼는지 확인 못 함"}.get(web_form.get("cart"), "그 뒤 사람이 한 일은 모름")
        lines.append(f'화면 레시피 · {web_form.get("steps_done", "?")}/{web_form.get("steps_total", "?")}단계 · 끝난 까닭 {web_form.get("end", "?")} · 로그인 {login_text} · '
                     f'승인 {"함" if web_form.get("approved") else "안 함"} · 채우기 {_seconds(web_form.get("fill_sec"))} · {result_text}')
        for name, text in web_form.get("values", {}).items():
            lines.append(f'   {name}: {text}')
        return "\n".join(lines)

    # [bong][2026-12-25] 상품 비교 (DA-027)
    compare = row.get("compare")
    if isinstance(compare, dict):
        lines.append(f'상품 비교 · 그림 {compare.get("images", "?")}장 · 상품 {compare.get("products", "?")}개 · 끝난 까닭 {compare.get("end", "?")}')
        return "\n".join(lines)

    # [bong][2026-12-29] 권한 진단 (DA-033)
    if row.get("kind") == "acl_check":
        lines.append(_acl_check_text(row))
        for checked in row.get("rows") or []:
            latency = checked.get("latency_sec")
            latency_text = f' · {latency:.2f}초' if isinstance(latency, (int, float)) else ""
            code_text = f' ({checked["error_code"]})' if checked.get("error_code") else ""
            lines.append(f'   {checked.get("id", "?")}  {ACL_VERDICTS.get(checked.get("verdict"), "?")}{code_text} · 확인 {str(checked.get("checked_at", ""))[11:19]}{latency_text}')
        return "\n".join(lines)

    # 2) 도구 호출 차례 (하위 에이전트는 들여 씀)
    calls = _tool_calls(row)
    if len(calls) == 0:
        lines.append("도구를 쓰지 않음")
    for number, call in enumerate(calls, start=1):
        agent = str(call.get("agent", "main"))
        indent = "" if agent == "main" else "  "
        approval = call_approval(call)
        if approval in REJECTED_VALUES:
            mark = f'✗ {APPROVAL_TEXTS[approval]}'
        elif call.get("reason") == "not_in_recipe":     # [bong][2026-12-23] 돌지 않은 호출 (DA-013)
            mark = "✗ 레시피에 없는 도구라 실행 안 함"
        elif call.get("reason") == "repeated":          # [bong][2026-12-29] 같은 폴더를 되풀이해 뒤진 호출 (DA-002 FR-019)
            mark = "✗ 되풀이라 실행 안 함"
        elif call.get("reason") == "policy_constraint":     # [bong][2026-12-29] 정책의 인자 제약을 어긴 호출 (DA-034)
            violations = [VIOLATION_NAMES.get(violation, str(violation)) for violation in call.get("violations") or []]
            mark = f'✗ 정책으로 거부({" · ".join(violations)})'
        elif call.get("reason") == "volume_rejected":       # [bong][2026-12-29] 열람 확인을 거절한 뒤의 호출 (DA-036)
            mark = "✗ 열람 확인을 받지 못해 실행 안 함"
        elif call.get("reason") == "hook_denied":           # [bong][2026-12-30] DA-037
            mark = "✗ 훅이 거부해 실행 안 함"
        else:
            mark = "✓" if call.get("ok", True) else "✗ 실패"
            mark += f' {_seconds(call.get("elapsed_sec"))}'
            if APPROVAL_TEXTS[approval] != "":
                mark += f' · {APPROVAL_TEXTS[approval]}'
        mark += _grade_text(call)                       # [bong][2026-12-23] DA-015
        mark += _masked_text(call)                      # [bong][2027-01-01] DA-048
        mark += _provenance_text(call)                  # [bong][2026-12-25] DA-023
        mark += _hook_text(call)                        # [bong][2026-12-30] DA-037
        mark += _volume_text(call)                      # [bong][2026-12-29] DA-036
        mark += _extraction_text(call)                  # [bong][2026-12-28] DA-031
        args = call.get("args", [])
        arg_names = list(args) if isinstance(args, (list, dict)) else []       # 값은 save_text 일 때만 있음 => 이름만 보임
        arg_text = f' ({", ".join(str(name) for name in arg_names)})' if len(arg_names) > 0 else ""
        lines.append(f'{number:>2} {indent}{agent:<10} {str(call.get("name", "?")):<18} {mark}{arg_text}')

    # [bong][2026-12-31] 자료원별 조사와 고른 결과 (DA-043)
    for branch in row.get("branches") or []:
        ids = branch.get("evidence_ids") or []
        shown = " ".join(ids[:3]) + (f' 외 {len(ids) - 3}개' if len(ids) > 3 else "") if len(ids) > 0 else "없음"
        choice = "채택" if branch.get("adopted") else "채택 안 함"
        lines.append(f'   가지 {BRANCH_NAMES.get(branch.get("name"), branch.get("name", "?"))} · 근거 {shown} · 호출 {branch.get("calls", "?")} · {choice}({branch.get("reason", "?")})')

    # 3) 근거 · 인용 검사
    evidence = row.get("evidence") if isinstance(row.get("evidence"), list) else []
    if len(evidence) == 0:
        lines.append("근거 없음")
    else:
        lines.append(f'근거 {len(evidence)}개')
        for item in evidence:
            if isinstance(item, dict):
                lines.append(f'   {item.get("doc_id", "?")}  {item.get("title", "")}')
    citation = row.get("citation_ok")
    if citation is True:
        lines.append("인용 검사 통과")
    elif citation is False:
        lines.append(f'인용 검사 실패: {", ".join(row.get("bad_citations") or [])}')
    else:
        lines.append("인용 없음")
    # [bong][2026-12-25] 인용 내용 검사 => 값은 글 저장을 켠 기록에만 있음. 예전 기록에는 칸이 없음 (DA-022)
    if row.get("citation_content") is True:
        lines.append(f'인용 내용 검사 통과 (값 {row.get("content_checked", "?")}개)')
    elif row.get("citation_content") is False:
        values = row.get("content_mismatches") or []
        value_text = f': {", ".join(values)}' if len(values) > 0 else ""
        lines.append(f'인용 내용 검사: 근거에서 찾지 못한 값이 있음 (값 {row.get("content_checked", "?")}개를 견줌){value_text}')

    # 4) 모델 호출 · 토큰
    tokens = row.get("tokens") if isinstance(row.get("tokens"), dict) else {}
    lines.append(f'모델 호출 {row.get("model_calls", "?")}번 · 토큰 입력 {tokens.get("input", "?")} · 출력 {tokens.get("output", "?")}')

    # 5) 문서중앙화 열람 (같은 run_id)
    run_id = str(row.get("run_id", ""))
    for use in uses:
        if run_id == "" or use.get("run_id") != run_id:
            continue
        files = use.get("files") if isinstance(use.get("files"), list) else []
        parts:list = []
        for item in files:
            if isinstance(item, dict):
                parts.append(f'{item.get("doc_id", "?")} 폴더 \'{item.get("folder", "")}\'')
        lines.append(f'문서중앙화 {use.get("action", "?")} {len(files)}건: {" · ".join(parts)}')
    return "\n".join(lines)


#----------------------------------------------------------------------
# 목록 → 한 줄씩 (시각 · 상태 · 도구 수 · 쓴 도구 · run_id)
#----------------------------------------------------------------------
def format_list(rows:list[dict])->str:
    lines:list = []
    for row in rows:
        names:list = []
        for call in _tool_calls(row):
            name = str(call.get("name", "?"))
            approval = call_approval(call)
            if approval in REJECTED_VALUES:
                name += "✗거절"
            elif call.get("reason") == "not_in_recipe":
                name += "✗레시피밖"
            elif call.get("reason") == "repeated":      # [bong][2026-12-29] DA-002 FR-019
                name += "✗되풀이"
            elif call.get("reason") == "policy_constraint":
                name += "✗정책"
            elif call.get("reason") == "volume_rejected":
                name += "✗열람확인"
            elif call.get("reason") == "hook_denied":
                name += "✗훅"
            elif not call.get("ok", True):
                name += "✗"
            names.append(name + _hook_text(call) + _volume_text(call))
        tools_text = " · ".join(names) if len(names) > 0 else "-"
        if isinstance(row.get("guide"), dict):          # [bong][2026-12-25] DA-025
            tools_text = f'화면 안내 {row["guide"].get("app", "?")} {row["guide"].get("steps", "?")}단계 · {row["guide"].get("end", "?")}'
        if isinstance(row.get("app_recipe"), dict):     # [bong][2026-12-25] DA-029
            tools_text = f'프로그램 레시피 {row["app_recipe"].get("program", "?")} {row["app_recipe"].get("steps_done", "?")}/{row["app_recipe"].get("steps_total", "?")}단계 · {row["app_recipe"].get("end", "?")}'
        if isinstance(row.get("web_form"), dict):       # [bong][2026-12-25] DA-026
            tools_text = f'화면 레시피 {row["web_form"].get("steps_done", "?")}/{row["web_form"].get("steps_total", "?")}단계 · {row["web_form"].get("end", "?")}'
        if isinstance(row.get("compare"), dict):        # [bong][2026-12-25] DA-027
            tools_text = f'상품 비교 그림 {row["compare"].get("images", "?")}장 상품 {row["compare"].get("products", "?")}개 · {row["compare"].get("end", "?")}'
        if row.get("kind") == "acl_check":              # [bong][2026-12-29] DA-033
            tools_text = _acl_check_text(row)
        count_text = f'{len(names)}도구'
        lines.append(f'{_short_time(row.get("time", ""))}  {str(row.get("status", "?")):<8} {count_text:<5} '
                     f'{str(row.get("run_id", "?"))[:12]}  {tools_text}')
    return "\n".join(lines)


# 앞부분이 같은 실행이 여럿일 때 후보 글
def format_candidates(rows:list[dict])->str:
    lines:list = []
    for row in rows:
        lines.append(f'  {row.get("run_id", "?")}  {_short_time(row.get("time", ""))}  질문 {row.get("question_chars", "?")}자')
    return "\n".join(lines)


# --json : 줄 그대로 (FR-008)
def as_json_lines(rows:list[dict])->str:
    return "\n".join(json.dumps(row, ensure_ascii=False) for row in rows)
