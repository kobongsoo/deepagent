#----------------------------------------------------------------------
# 도식 읽기 — '[도식: 흐름] 제목' 줄 + 바로 아래의 목록 (DA-009 US10)
# - 흐름 : 차례가 있는 단계들을 화살표로 이음. 계층 : 맨 위 하나와 그 아래 상자들 (조직 · 구성)
# - 그림이 아니라 글이 든 상자로 만든다 => 받은 사람이 글을 고칠 수 있고, 다시 읽을 때도 글이 남음
# - 워드 · 한글은 칸에 색을 넣은 표(document_grid), 파워포인트는 도형(pptx_diagram.py)으로 그린다
#
# 호출 예시
# blocks = find_diagrams(parse_markdown(text='[도식: 흐름] 신청 절차\n1. 신청서 작성\n2. 팀장 승인'))      # [Diagram(kind='흐름', …)]
# rows, widths = document_grid(blocks[0])
#----------------------------------------------------------------------
import math
import re
from dataclasses import dataclass, field

from .md_blocks import ListItem, Paragraph
from .office_parts import ContentError

__all__ = ["DIAGRAM_KINDS", "Box", "Diagram", "GridCell", "boxes_per_row", "document_grid", "find_diagrams"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
DIAGRAM_KINDS = ["흐름", "계층"]
DIAGRAM_LINE = re.compile(r"^\s*(?:[-*+]\s+)?\[\s*도식\s*[:：]\s*([^\]]*?)\s*\]\s*(.*?)\s*$")
KIND_ALIASES = {"흐름도": "흐름", "절차": "흐름", "절차도": "흐름", "순서": "흐름", "순서도": "흐름", "단계": "흐름", "프로세스": "흐름", "flow": "흐름",
                "계층도": "계층", "조직": "계층", "조직도": "계층", "구성": "계층", "구성도": "계층", "구조": "계층", "구조도": "계층", "tree": "계층"}
HEAD_AND_NOTE = re.compile(r"^(.{1,20}?)\s*(?::|：| - | – | — )\s*(\S.*)$")       # '접수: 담당자가 확인' → 상자 제목과 설명
ARROWS = re.compile(r"\s*(?:→|⇒|➔|->|=>)\s*")
EMPTY_NOTE = re.compile(r"^\[?\s*확인\s*필요\s*\]?\.?$")               # [bong][2027-01-01] 내용 없이 자리만 채운 설명
MIN_STEPS = 2
MAX_BOXES = 8                                 # 더 많으면 글자가 작아져 읽을 수 없음
MAX_NOTES = 6                                 # 상자 하나의 설명 줄
MAX_BOX_CHARS = 60
MAX_IN_ROW = 4                                # 문서 너비에 나란히 놓을 상자 수


@dataclass
class Box:
    text:str                                  # '팀장 승인'
    notes:list = field(default_factory=list)  # 상자 안의 작은 글 ['3일 안에']


@dataclass
class Diagram:
    kind:str                                  # DIAGRAM_KINDS 중 하나
    title:str
    boxes:list = field(default_factory=list)  # 흐름이면 단계들, 계층이면 아래 상자들
    root:Box | None = None                    # 계층의 맨 위 상자


# 워드 · 한글 표의 칸 하나
@dataclass
class GridCell:
    style:str                                 # 'head'(진한 상자) · 'box'(옅은 상자) · 'arrow' · 'gap'(빈자리)
    text:str = ""
    notes:list = field(default_factory=list)
    span:int = 1                              # 가로로 합칠 칸 수


#######################################################################################################
# 읽기
#######################################################################################################
# 글 → 상자 => '접수: 담당자가 확인' 이면 제목과 설명으로 나눔
def _make_box(text:str, notes:list, shown:str)->Box:
    clean = text.replace("**", "").strip()
    matched = HEAD_AND_NOTE.match(clean)
    if matched is not None:
        clean, notes = matched.group(1).strip(), [matched.group(2).strip()] + notes
    if len(clean) > MAX_BOX_CHARS:
        raise ContentError(f"{shown}: '{clean[:20]}…' 이(가) 너무 깁니다. 상자 글은 {MAX_BOX_CHARS}자까지로 줄이고 설명은 아래에 들여 쓰세요.")
    if len(notes) > MAX_NOTES:
        raise ContentError(f"{shown}: '{clean[:20]}' 아래의 설명은 {MAX_NOTES}줄까지입니다.")
    return Box(text=clean, notes=[note.replace("**", "").strip() for note in notes])


# 목록 → 상자들 => 가장 바깥 단계가 상자, 그보다 안쪽은 그 상자의 설명 -in : items = [ListItem, …]
def _read_boxes(items:list, shown:str)->list[Box]:
    outer = min(item.level for item in items)
    found:list = []                                         # [[글, [설명, …]], …]
    for item in items:
        lines = [line.text.strip() for line in item.lines if line.text.strip() != ""]
        if item.level == outer or len(found) == 0:
            found.append([lines[0], lines[1:]])
        else:
            found[-1][1].extend(lines)
    boxes = [_make_box(text=text, notes=notes, shown=shown) for text, notes in found]
    # [bong][2027-01-01] 상자마다 [확인 필요] 뿐이면 돌려보냄 => 레시피 문구로는 막히지 않았음 (DA-009 US12)
    notes = [note for box in boxes for note in box.notes]
    if len(notes) > 1 and all(EMPTY_NOTE.match(note) for note in notes):
        raise ContentError(f"{shown}: 상자 설명이 모두 [확인 필요] 입니다. 이름에 어울리는 흔한 일을 적거나(예: 영업팀 - 고객 상담과 수주 활동) 설명 줄을 빼고 다시 저장하세요.")
    return boxes


#----------------------------------------------------------------------
# 도식 하나 읽기
# -in : kind_text = '흐름', title = '신청 절차', items = 바로 아래의 목록
# -out: Diagram (그릴 수 없으면 까닭이 든 ContentError)
#----------------------------------------------------------------------
def _read_diagram(kind_text:str, title:str, items:list)->Diagram:
    shown = f"도식 '{title or kind_text}'"
    kind = re.sub(r"\s", "", kind_text).lower()
    kind = KIND_ALIASES.get(kind, kind)
    if kind not in DIAGRAM_KINDS:
        raise ContentError(f"{shown}: 도식 종류는 {' · '.join(DIAGRAM_KINDS)} 중 하나여야 합니다.")
    if len(items) == 0:
        raise ContentError(f"{shown}: '[도식: {kind}]' 줄 바로 아래에 목록이 있어야 합니다.")

    #-------------------------------------------------------------------
    if kind == "흐름":
        boxes = _read_boxes(items=items, shown=shown)
        if not MIN_STEPS <= len(boxes) <= MAX_BOXES:
            raise ContentError(f"{shown}: 단계는 {MIN_STEPS} ~ {MAX_BOXES}개여야 합니다 (지금 {len(boxes)}개). 묶어서 줄이거나 번호 목록으로 적으세요.")
        return Diagram(kind=kind, title=title, boxes=boxes)
    #-------------------------------------------------------------------
    outer = min(item.level for item in items)
    tops = [item for item in items if item.level == outer]
    if len(tops) == 1 and items[0] is tops[0] and len(items) > 1:          # 맨 위가 하나 => 그 안쪽이 아래 상자들
        root = _make_box(text=items[0].lines[0].text, notes=[line.text for line in items[0].lines[1:]], shown=shown)
        boxes = _read_boxes(items=items[1:], shown=shown)
    elif title != "" and len(tops) > 1:                                    # 여럿이면 제목을 맨 위 상자로
        root, title = Box(text=title.replace("**", "")), ""
        boxes = _read_boxes(items=items, shown=shown)
    else:
        raise ContentError(f"{shown}: 맨 위 항목 하나를 적고 그 아래를 들여 쓴 목록이어야 합니다.")
    if len(boxes) > MAX_BOXES:
        raise ContentError(f"{shown}: 맨 위 바로 아래의 상자는 {MAX_BOXES}개까지입니다 (지금 {len(boxes)}개).")
    return Diagram(kind=kind, title=title, boxes=boxes, root=root)


# '신청 → 승인 → 지급' 한 줄로 적은 흐름 → 목록
def _items_of_arrows(block)->list:
    if not isinstance(block, Paragraph) or len(block.lines) != 1 or block.lines[0].is_code:
        return []
    names = [name for name in ARROWS.split(block.lines[0].text) if name.strip() != ""]
    if len(names) < MIN_STEPS:
        return []
    line_type = type(block.lines[0])
    return [ListItem(level=0, marker="-", lines=[line_type(name)]) for name in names]


#----------------------------------------------------------------------
# [bong][2027-01-01] 도식의 목록과 그 아래 이어 적은 설명 목록을 가름 (DA-009 US12)
# => '1. 상담 … 4. 납품' 다음의 '- 핵심: …' 까지 단계로 세면 없는 단계가 생김
# -in : kind_text = '흐름', items = [ListItem, …] (빈 줄이 있어도 이어진 목록으로 읽힘)
# -out: 도식에 쓸 항목 수
#----------------------------------------------------------------------
def _count_diagram_items(kind_text:str, items:list)->int:
    kind = re.sub(r"\s", "", kind_text).lower()
    kind = KIND_ALIASES.get(kind, kind)
    outer = min(item.level for item in items)
    tops = [index for index, item in enumerate(items) if item.level == outer]
    #-------------------------------------------------------------------
    if kind == "흐름":
        numbered = [index for index in tops if items[index].is_numbered()]
        if len(numbered) < MIN_STEPS or numbered[0] != 0:
            return len(items)
        after = [index for index in tops if index > numbered[-1]]           # 마지막 번호 뒤의 번호 없는 항목
        is_mixed = any(index < numbered[-1] for index in tops if index not in numbered)      # 번호 사이에도 있으면 단계의 설명으로 적은 것
        return len(items) if is_mixed or len(after) == 0 else after[0]
    #-------------------------------------------------------------------
    if len(tops) < 2 or tops[1] - tops[0] < 2:              # 첫 항목에 딸린 것이 없으면 모두 같은 단계의 상자
        return len(items)
    has_more = any(items[index].level > outer for index in range(tops[1], len(items)))
    return len(items) if has_more else tops[1]              # 맨 위 상자 하나 + 그 뒤의 설명 목록


#----------------------------------------------------------------------
# 도식 줄 + 목록을 Diagram 으로 바꿈 (``` 사이의 줄은 그대로)
# -in : blocks = parse_markdown 의 결과 -out: 새 블록 목록
#----------------------------------------------------------------------
def find_diagrams(blocks:list)->list:
    result:list = []
    index = 0
    while index < len(blocks):
        block = blocks[index]
        index += 1
        lines = block.lines if isinstance(block, (Paragraph, ListItem)) else []
        matches = [None if line.is_code else DIAGRAM_LINE.match(line.text) for line in lines]
        place = next((number for number, matched in enumerate(matches) if matched is not None), -1)
        if place < 0:
            result.append(block)
            continue

        # 1) 도식 줄 앞에 있던 글은 그대로 둠
        if place > 0:
            before = list(lines[:place])
            result.append(ListItem(level=block.level, marker=block.marker, lines=before) if isinstance(block, ListItem) else Paragraph(lines=before))
        # 2) 바로 아래의 목록 (같은 문단에 이어 적은 줄이면 '가 → 나' 만 받음)
        kind_text, title = matches[place].group(1), matches[place].group(2).replace("**", "")
        items:list = []
        rest = lines[place + 1:]
        if len(rest) > 0:
            items = _items_of_arrows(Paragraph(lines=list(rest)))
        elif index < len(blocks) and isinstance(blocks[index], ListItem):
            while index < len(blocks) and isinstance(blocks[index], ListItem):
                items.append(blocks[index])
                index += 1
            used = _count_diagram_items(kind_text=kind_text, items=items)       # [bong][2027-01-01] 뒤에 이어 적은 설명은 글로 남김 (DA-009 US12)
            index -= len(items) - used
            items = items[:used]
        elif index < len(blocks):
            items = _items_of_arrows(blocks[index])
            index += 1 if len(items) > 0 else 0
        result.append(_read_diagram(kind_text=kind_text, title=title, items=items))
    return result


#######################################################################################################
# 문서(워드 · 한글)에 놓기
#######################################################################################################
# 상자들을 몇 개씩 나란히 놓을지 -in : count = 6, most = 4 -out: 3
def boxes_per_row(count:int, most:int)->int:
    return math.ceil(count / math.ceil(count / most))


#----------------------------------------------------------------------
# 도식 → 표의 칸들 => 흐름은 4단계까지 가로로, 넘으면 위에서 아래로
# -out: rows = [[GridCell, …], …], widths = [10, 1.6, 10] (칸 너비의 비율)
#----------------------------------------------------------------------
def document_grid(diagram:Diagram)->tuple[list, list]:
    boxes = [GridCell(style="box", text=box.text, notes=box.notes) for box in diagram.boxes]
    #-------------------------------------------------------------------
    if diagram.kind == "흐름" and len(boxes) <= MAX_IN_ROW:
        row, widths = [boxes[0]], [10]
        for box in boxes[1:]:
            row += [GridCell(style="arrow", text="▶"), box]
            widths += [1.8, 10]
        return [row], widths
    #-------------------------------------------------------------------
    if diagram.kind == "흐름":
        rows:list = []
        for index, box in enumerate(boxes):
            if index > 0:
                rows.append([GridCell(style="gap"), GridCell(style="arrow", text="▼"), GridCell(style="gap")])
            rows.append([GridCell(style="gap"), box, GridCell(style="gap")])
        return rows, [1.5, 7, 1.5]
    #-------------------------------------------------------------------
    per_row = boxes_per_row(count=len(boxes), most=MAX_IN_ROW)
    widths = [10]
    for _ in range(per_row - 1):
        widths += [0.8, 10]
    rows = [[GridCell(style="head", text=diagram.root.text, notes=diagram.root.notes, span=len(widths))]]
    for start in range(0, len(boxes), per_row):
        line = boxes[start:start + per_row]
        line += [GridCell(style="gap")] * (per_row - len(line))
        mark = GridCell(style="arrow", text="▼") if start == 0 else GridCell(style="gap")
        marks, row = [mark], [line[0]]
        for cell in line[1:]:
            marks += [GridCell(style="gap"), mark if cell.style == "box" else GridCell(style="gap")]
            row += [GridCell(style="gap"), cell]
        rows += [marks, row]
    return rows, widths
