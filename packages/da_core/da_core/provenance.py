#----------------------------------------------------------------------
# 저장할 이름 · 폴더의 출처를 화면 글로 (DA-023) — 터미널 · 웹 승인 카드와 진행 알림이 같은 글을 쓴다
#
# 호출 예시
# for line in provenance_lines(note=note, args=args): print(line)
# => "주의: 파일 이름 '공지요약.txt' 는 사용자 말에 없고 읽은 문서의 글에 있습니다"
#----------------------------------------------------------------------
from .contracts import ProvenanceNote
from .textutil import remove_hidden_characters

__all__ = ["provenance_lines", "is_provenance_line", "ARG_NAMES"]

ARG_NAMES = {"file_name": "파일 이름", "folder": "폴더"}        # 인자 이름 → 화면에 보일 이름
TAINTED_START = "주의: "
TAINTED_END = " 는 사용자 말에 없고 읽은 문서의 글에 있습니다"
UNKNOWN_START = "출처 확인 못 함: "
UNKNOWN_END = " — 이름과 위치가 맞는지 직접 봐 주세요"
MAX_VALUE_CHARS = 120                                        # 아주 긴 이름이 화면을 덮지 않게


#----------------------------------------------------------------------
# -in : note = ProvenanceNote | None, args = {'file_name': '공지요약.txt', …}
# -out: lines:list = 화면에 낼 줄들 (문서 글에서 온 칸마다 한 줄, 알릴 것이 없으면 [])
#----------------------------------------------------------------------
def provenance_lines(note:ProvenanceNote | None, args:dict)->list[str]:
    lines:list = []
    if note is None:
        return lines
    for arg_name in note.tainted():
        value = remove_hidden_characters(str(args.get(arg_name, ""))).replace("\n", " ")
        if len(value) > MAX_VALUE_CHARS:
            value = value[:MAX_VALUE_CHARS] + "…"
        lines.append(f"{TAINTED_START}{ARG_NAMES.get(arg_name, arg_name)} '{value}'{TAINTED_END}")
    unknown_names = [ARG_NAMES.get(arg_name, arg_name) for arg_name, origin in note.origins.items() if origin == "unknown"]
    if len(unknown_names) > 0:
        lines.append(f'{UNKNOWN_START}{" · ".join(unknown_names)}{UNKNOWN_END}')
    return lines


# 진행 알림 가운데 출처 줄인지 => 승인 카드가 없는 저장(문서중앙화)의 경고가 --quiet 나 웹의 접힌 목록에 묻히지 않게
def is_provenance_line(text:str)->bool:
    stripped = text.strip()
    is_tainted = stripped.startswith(TAINTED_START) and stripped.endswith(TAINTED_END)
    is_unknown = stripped.startswith(UNKNOWN_START) and stripped.endswith(UNKNOWN_END)
    return is_tainted or is_unknown
