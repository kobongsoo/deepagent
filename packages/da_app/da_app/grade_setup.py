#----------------------------------------------------------------------
# 저장 전 등급 검사 준비 — 설정 [guard.classify] 를 읽어 검사기를 만든다 (DA-015)
#
# 호출 예시
# checker = make_grade_checker(config)          # 꺼져 있으면 None
#----------------------------------------------------------------------
from da_adapters import MoaiGradeChecker, UnavailableGradeChecker
from da_core import ConfigError

from .mpower_setup import is_internal_address

__all__ = ["make_grade_checker", "check_grade_server"]

GRADES = ["C", "S", "O"]
MAX_CHUNK_CHARS = 20000                 # 서버가 한 번에 받는 글자 수
DEFAULT_SECTION = {"enabled": False, "base_url": "", "api_key": "", "chunk_chars": 1500, "max_chunks": 4, "total_timeout_sec": 8.0,
                   "warn_grades": ["C"], "on_higher": "warn", "auto_approve": []}
# [bong][2027-01-01] 공개(O) 등급이면 묻지 않고 진행해도 되는 도구 (DA-045 US7)
# => 문서 저장 · 색인은 등급 말고 내용 · 대상이 맞는지도 사람이 봐야 하므로 적을 수 없음
AUTO_APPROVE_TOOLS = ["create_image"]
# doctor 가 연결을 볼 때 보내는 글 (문서 글을 쓰지 않음)
TEST_TEXT = "deepagent 가 등급 서버 연결을 확인하는 글입니다."


# 설정 절 + 빠진 키의 기본값
def _grade_section(config:dict)->dict:
    return {**DEFAULT_SECTION, **config.get("guard", {}).get("classify", {})}


def _is_number(value)->bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


#----------------------------------------------------------------------
# 검사기 만들기
# [bong][2026-12-23] -option : max_chunks · total_timeout_sec = 설정 대신 쓸 값 (이미 있는 문서는 저장할 때보다 길게 봄, DA-018)
# -out: checker | None = 꺼져 있으면 None. 주소가 비었거나 회사 밖이면 '확인 못 함'만 알리는 검사기 (FR-007)
#       값의 모양이 틀리면 ConfigError
#----------------------------------------------------------------------
def make_grade_checker(config:dict, max_chunks:int | None=None, total_timeout_sec:float | None=None):
    section = _grade_section(config)
    if max_chunks is not None:
        section["max_chunks"] = max_chunks
    if total_timeout_sec is not None:
        section["total_timeout_sec"] = total_timeout_sec
    if not isinstance(section["enabled"], bool):
        raise ConfigError(f'[guard.classify].enabled 는 true · false 여야 함:{section["enabled"]!r}')
    if not section["enabled"]:
        return None

    # 1) 값 검사
    chunk_chars, max_chunks, timeout_sec = section["chunk_chars"], section["max_chunks"], section["total_timeout_sec"]
    if type(chunk_chars) is not int or not 1 <= chunk_chars <= MAX_CHUNK_CHARS:
        raise ConfigError(f'[guard.classify].chunk_chars 는 1 ~ {MAX_CHUNK_CHARS} 의 정수여야 함:{chunk_chars!r}')
    if type(max_chunks) is not int or max_chunks < 1:
        raise ConfigError(f'[guard.classify].max_chunks 는 1 이상의 정수여야 함:{max_chunks!r}')
    if not _is_number(timeout_sec) or not 0 < timeout_sec <= 60:
        raise ConfigError(f'[guard.classify].total_timeout_sec 는 0 보다 크고 60 이하여야 함:{timeout_sec!r}')
    warn_grades = section["warn_grades"]
    if not isinstance(warn_grades, list) or any(grade not in GRADES for grade in warn_grades):
        raise ConfigError(f'[guard.classify].warn_grades 에는 {" · ".join(GRADES)} 만 적을 수 있음:{warn_grades!r}')

    auto_approve = section["auto_approve"]              # [bong][2027-01-01] DA-045 US7
    if not isinstance(auto_approve, list) or any(name not in AUTO_APPROVE_TOOLS for name in auto_approve):
        raise ConfigError(f'[guard.classify].auto_approve 에는 {" · ".join(AUTO_APPROVE_TOOLS)} 만 적을 수 있음:{auto_approve!r}')

    # 2) 주소 => 저장할 글이 그대로 가므로 회사 안이어야 함
    base_url = str(section["base_url"]).strip()
    if base_url == "":
        return UnavailableGradeChecker(reason="[guard.classify].base_url 이 비어 있음")
    if not is_internal_address(url=base_url, internal_hosts=config.get("mpower", {}).get("internal_hosts", [])):
        return UnavailableGradeChecker(reason="등급 서버 주소가 이 컴퓨터나 사내가 아니라 글을 보내지 않음")

    return MoaiGradeChecker(base_url=base_url, api_key=str(section["api_key"]), chunk_chars=chunk_chars, max_chunks=max_chunks,
                            total_timeout_sec=float(timeout_sec), warn_grades=warn_grades, auto_approve=auto_approve)


#----------------------------------------------------------------------
# doctor 한 줄 (FR-009) => 켜져 있으면 짧은 글을 실제로 판정시켜 봄 (/health 는 키를 보지 않아 틀린 키를 못 찾음)
# -in : config = 전체 설정, checker = make_grade_checker 결과
# -out: detail:str (켜져 있는데 안 되면 ConfigError)
#----------------------------------------------------------------------
async def check_grade_server(config:dict, checker)->str:
    if checker is None:
        return "꺼짐 ([guard.classify].enabled = false)"
    section = _grade_section(config)
    note = await checker.check(text=TEST_TEXT, client_ref="deepagent:doctor")
    if note.grade == "unknown":
        raise ConfigError(f'켜져 있지만 확인 못 함 — {note.reason} (저장은 되지만 승인할 때 등급이 나오지 않음)')
    detail = f'켜짐 · {section["base_url"]} · 응답 {note.elapsed_ms / 1000:.1f}초 · 앞 {section["chunk_chars"] * section["max_chunks"]:,}자까지 검사'
    if len(section["auto_approve"]) > 0:                # [bong][2027-01-01] DA-045 US7
        detail += f' · 공개(O)면 묻지 않음: {", ".join(section["auto_approve"])}'
    if section["on_higher"] != "warn":
        detail += f' · 주의: on_higher = {section["on_higher"]!r} 는 아직 없음, 경고만 함 (warn)'
    return detail
