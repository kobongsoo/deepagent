#----------------------------------------------------------------------
# 저장 전 등급 검사 결과를 화면 글로 (DA-015) — 터미널 승인 카드와 진행 알림이 같은 글을 쓴다
#
# 호출 예시
# for line in grade_lines(note): print(line)
# => '예상 등급: S (확률 0.82) — 근거: 협력사 단가   [2,140자 모두 검사, 0.8초]'
#----------------------------------------------------------------------
from .contracts import GradeNote

__all__ = ["grade_change_lines", "grade_lines", "is_grade_line"]

GRADE_START = "예상 등급: "
WARNING_START = "주의: "
AUTO_TEXT = " — 공개(O) 등급이라 묻지 않고 진행합니다"
GRADE_WARNING = WARNING_START + "{grade} 등급으로 보입니다. 저장할 곳이 맞는지 확인하세요."


#----------------------------------------------------------------------
# -in : note = GradeNote
# -out: lines:list = 화면에 낼 줄들 (1줄, 경고할 등급이면 2줄)
#----------------------------------------------------------------------
def grade_lines(note:GradeNote)->list[str]:
    if note.grade == "skipped":
        return [f'{GRADE_START}검사 안 함 ({note.reason})']
    if note.grade == "unknown":
        return [f'{GRADE_START}확인 못 함 ({note.reason}) — 직접 판단해 주세요']

    # 1) 등급 · 근거 낱말
    line = f'{GRADE_START}{note.grade} (확률 {note.confidence:.2f})'
    if len(note.keywords) > 0:
        line += f' — 근거: {" · ".join(note.keywords)}'

    # 2) 얼마나 봤는지 => 다 못 봤으면 꼭 알림 (뒤쪽에 더 높은 등급의 내용이 있을 수 있음)
    seconds_text = f'{note.elapsed_ms / 1000:.1f}초'
    if note.is_partial():
        reason_text = f', {note.reason}' if note.reason != "" else ""
        line += f'   [전체 {note.total_chars:,}자 중 {note.checked_chars:,}자만 검사 — 나머지는 확인 안 됨{reason_text}, {seconds_text}]'
    else:
        line += f'   [{note.total_chars:,}자 모두 검사, {seconds_text}]'

    if note.auto_approved:                              # [bong][2027-01-01] DA-045 US7 => 등급 줄은 웹 · --quiet 에서도 늘 보이므로 여기에 붙임
        line += AUTO_TEXT
    lines = [line]
    if note.warn:
        lines.append(GRADE_WARNING.format(grade=note.grade))
    return lines


#----------------------------------------------------------------------
# 진행 알림 가운데 등급 줄인지 => 승인 카드가 없는 도구(문서중앙화 저장)의 등급은 알림으로만 나오므로, 숨기지 않으려고 가려냄
# -in : text = '       예상 등급: C (확률 0.91) …'  → -out: True
#----------------------------------------------------------------------
def is_grade_line(text:str)->bool:
    stripped = text.strip()
    is_warning = stripped.startswith(WARNING_START) and stripped.endswith(GRADE_WARNING.split("{grade}")[1])
    return stripped.startswith(GRADE_START) or is_warning


#----------------------------------------------------------------------
# [bong][2027-01-01] 개인정보를 가린 앞뒤 등급을 화면 글로 (DA-048 FR-006)
# => 가려도 그대로인 까닭을 단정하지 않음 : 등급 서버는 어느 문장 때문인지 알려 주지 않음
# -in : before = 'S', after = GradeNote (가린 글의 등급)
# -out: lines:list = ['S → O', '개인정보를 가리니 …', '예상 등급: O (확률 0.97) …']
#----------------------------------------------------------------------
GRADE_ORDER = {"O": 0, "S": 1, "C": 2}


def grade_change_lines(before:str, after:GradeNote)->list[str]:
    names = {"unknown": "확인 못 함", "skipped": "검사 안 함"}
    change = f'{names.get(before, before)} → {names.get(after.grade, after.grade)}'
    still_text = "가린 값이 아니라 글의 내용(영업비밀 · 징계 · 명단 등) 때문일 수 있으니 저장할 곳을 확인하세요."
    if after.grade not in GRADE_ORDER:
        text = "가린 글의 등급은 확인하지 못했습니다. 직접 판단해 주세요."
    elif after.grade == "O":
        text = "개인정보를 가린 글은 공개 등급으로 보입니다."
        if after.is_partial():
            text = "개인정보를 가린 글의 앞부분은 공개 등급으로 보입니다. 나머지는 검사하지 않았습니다."
    elif before not in GRADE_ORDER:
        text = f'개인정보를 가려도 {after.grade} 등급입니다. {still_text}'
    elif GRADE_ORDER[after.grade] < GRADE_ORDER[before]:
        text = f'등급이 낮아졌지만 아직 {after.grade} 등급입니다. {still_text}'
    elif after.grade == before:
        text = f'개인정보를 가려도 {after.grade} 등급 그대로입니다. {still_text}'
    else:
        text = f'가린 글이 오히려 {after.grade} 등급으로 나왔습니다. 저장할 곳을 확인하세요.'
    return [change, text, grade_lines(after)[0]]
