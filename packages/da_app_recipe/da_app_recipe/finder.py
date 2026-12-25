#----------------------------------------------------------------------
# 화면에서 이름으로 찾기 (DA-029 FR-009) — 글자가 똑같은 것만. 비슷한 것을 고르지 않는다
#
# 호출 예시
# found = find_items(items=screen.read_items(), target=Target(by='name', text='김민지'))     # 정확히 하나일 때만 누름
#----------------------------------------------------------------------
import unicodedata

from .types import ScreenItem, Target

__all__ = ["find_items", "same_text", "PRESS_KINDS", "FIELD_KINDS"]

PRESS_KINDS = ("button", "row")
FIELD_KINDS = ("field", "choice", "secret")             # secret 도 찾기는 함 => 찾은 뒤 비밀번호 칸이라고 알리고 멈춤


# 빈칸 여럿 · 맥의 풀어 쓴 한글을 같은 모양으로
def _flat(text:str)->str:
    return " ".join(unicodedata.normalize("NFC", text).split())


def same_text(one:str, other:str)->bool:
    return _flat(one) == _flat(other)


def _has_name(item:ScreenItem, text:str)->bool:
    return any(same_text(name, text) for name in item.names)


#----------------------------------------------------------------------
# 왼쪽에 적힌 글로 칸 찾기 => 글과 같은 높이에 있고 글보다 오른쪽에 있는 칸들, 왼쪽부터
#----------------------------------------------------------------------
def _fields_beside(items:list[ScreenItem], text:str)->list[ScreenItem]:
    labels = [item for item in items if item.kind == "text" and _has_name(item, text)]
    if len(labels) != 1:                                # 같은 글이 둘이면 어느 줄인지 모름
        return []
    _, label_top, label_right, label_bottom = labels[0].box
    label_middle = (label_top + label_bottom) / 2
    fields:list = []
    for item in items:
        left, top, _, bottom = item.box
        is_same_line = top <= label_middle <= bottom
        is_right_side = left >= label_right - 2         # 테두리가 1~2점 겹치는 것은 봐줌
        if item.kind in FIELD_KINDS and is_same_line and is_right_side:
            fields.append(item)
    fields.sort(key=lambda item: item.box[0])
    return fields


#----------------------------------------------------------------------
# 찾기 -out: 맞는 것들 (부르는 쪽이 개수를 보고 정함)
#----------------------------------------------------------------------
def find_items(items:list[ScreenItem], target:Target)->list[ScreenItem]:
    assert target.by in ("name", "field", "row", "text"), f'by is wrong:{target.by}'
    if target.by == "row":
        return _fields_beside(items=items, text=target.text)
    kinds = {"name": PRESS_KINDS, "field": FIELD_KINDS, "text": ("text",)}[target.by]
    return [item for item in items if item.kind in kinds and _has_name(item, target.text)]
