#----------------------------------------------------------------------
# 파워포인트에 도식 그리기 (DA-009 US10)
# - 상자와 화살표를 도형으로 넣는다 => 받은 사람이 글을 고치고 상자를 옮길 수 있음
# - 상자들을 잇는 선은 상자에 붙여 두어, 상자를 옮기면 따라온다
#
# 호출 예시
# height = diagram_height(diagram, width=864)
# draw_diagram(slide, diagram, left=48, top=104, width=864, height=height, color=NAVY)
#----------------------------------------------------------------------
from pptx.enum.shapes import MSO_CONNECTOR, MSO_SHAPE       # pip install python-pptx
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.util import Pt

from .diagram import Diagram, boxes_per_row

__all__ = ["diagram_height", "draw_diagram"]

#----------------------------------------------------------------------
# 전역 변수들 선언 (길이는 pt)
#----------------------------------------------------------------------
SIZES = [18, 16, 14, 12, 10]                  # 상자 글자 => 들어가는 가장 큰 것
MAX_IN_ROW = 5
ARROW_WIDTH, ARROW_HEIGHT = 22, 20
SIDE_GAP = 36                                 # 흐름의 상자 사이 (화살표 자리)
TREE_GAP = 16                                 # 계층의 상자 사이
ROW_GAP = 30                                  # 줄 사이 (잇는 선 자리)
TITLE_HEIGHT = 30
PADDING = 8
MIN_BOX_HEIGHT = 56


# 상자 하나에 필요한 높이 => 설명은 제목보다 두 단계 작게
def _box_height(box, size:int, width:float)->float:
    from .pptx_file import LINE_HEIGHT, _line_count         # 서로 불러 쓰므로 여기서
    inner = width - PADDING * 2
    height = _line_count(text=box.text, size=size, width=inner) * size * LINE_HEIGHT
    for note in box.notes:
        height += _line_count(text=note, size=max(size - 3, 9), width=inner) * max(size - 3, 9) * LINE_HEIGHT
    return max(height + PADDING * 2, MIN_BOX_HEIGHT)


#----------------------------------------------------------------------
# 글자 크기를 정했을 때의 배치
# -out: {'box_width', 'rows': [[Box, …], …], 'heights': [줄 높이, …], 'root_height', 'total'}
#----------------------------------------------------------------------
def _plan(diagram:Diagram, width:float, size:int)->dict:
    gap = SIDE_GAP if diagram.kind == "흐름" else TREE_GAP
    per_row = boxes_per_row(count=len(diagram.boxes), most=MAX_IN_ROW)
    box_width = min((width - gap * (per_row - 1)) / per_row, 300)
    rows = [diagram.boxes[start:start + per_row] for start in range(0, len(diagram.boxes), per_row)]
    heights = [max(_box_height(box=box, size=size, width=box_width) for box in row) for row in rows]
    root_height = _box_height(box=diagram.root, size=size, width=width * 0.4) if diagram.root is not None else 0
    total = sum(heights) + ROW_GAP * (len(rows) - 1) + (TITLE_HEIGHT if diagram.title != "" else 0)
    if diagram.root is not None:
        total += root_height + ROW_GAP
    return {"gap": gap, "per_row": per_row, "box_width": box_width, "rows": rows, "heights": heights, "root_height": root_height, "total": total}


# 놓고 싶은 높이 (가장 큰 글자로)
def diagram_height(diagram:Diagram, width:float)->float:
    return _plan(diagram=diagram, width=width, size=SIZES[0])["total"]


#----------------------------------------------------------------------
# 도식 그리기
# -in : left · top · width · height = 놓을 자리, color = 진한 상자와 선의 색
#----------------------------------------------------------------------
def draw_diagram(slide, diagram:Diagram, left:float, top:float, width:float, height:float, color):
    from .pptx_file import INK, PALE, WHITE

    # 1) 자리에 들어가는 가장 큰 글자
    size = next((one for one in SIZES if _plan(diagram=diagram, width=width, size=one)["total"] <= height + 0.01), SIZES[-1])
    plan = _plan(diagram=diagram, width=width, size=size)

    def fill_text(shape, rows:list, ink):
        frame = shape.text_frame
        frame.word_wrap = True
        frame.vertical_anchor = MSO_ANCHOR.MIDDLE
        frame.margin_left = frame.margin_right = frame.margin_top = frame.margin_bottom = Pt(PADDING / 2)
        for index, (text, text_size, is_bold) in enumerate(rows):
            paragraph = frame.paragraphs[0] if index == 0 else frame.add_paragraph()
            paragraph.alignment = PP_ALIGN.CENTER
            run = paragraph.add_run()
            run.text = text
            run.font.size, run.font.bold, run.font.color.rgb = Pt(text_size), is_bold, ink

    def add_box(box, x:float, y:float, box_width:float, box_height:float, is_head:bool):
        shape = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Pt(x), Pt(y), Pt(box_width), Pt(box_height))
        shape.adjustments[0] = 0.08
        shape.name = f'도식: {box.text[:30]}'
        shape.shadow.inherit = False
        shape.fill.solid()
        shape.fill.fore_color.rgb = color if is_head else PALE
        shape.line.color.rgb, shape.line.width = color, Pt(1.25)
        rows = [(box.text, size, True)] + [(note, max(size - 3, 9), False) for note in box.notes]
        fill_text(shape, rows=rows, ink=WHITE if is_head else INK)
        return shape

    # 2) 제목
    if diagram.title != "":
        title = slide.shapes.add_textbox(Pt(left), Pt(top), Pt(width), Pt(TITLE_HEIGHT - 4))
        title.name = "도식 제목"
        fill_text(title, rows=[(diagram.title, 16, True)], ink=INK)
        top += TITLE_HEIGHT

    # 3) 계층의 맨 위 상자
    root = None
    if diagram.root is not None:
        root = add_box(diagram.root, x=left + width * 0.3, y=top, box_width=width * 0.4, box_height=plan["root_height"], is_head=True)
        top += plan["root_height"] + ROW_GAP

    # 4) 상자들
    for row_index, row in enumerate(plan["rows"]):
        row_height = plan["heights"][row_index]
        used = plan["box_width"] * len(row) + plan["gap"] * (len(row) - 1)
        full = plan["box_width"] * plan["per_row"] + plan["gap"] * (plan["per_row"] - 1)
        start = left + (width - (full if diagram.kind == "흐름" else used)) / 2
        for index, box in enumerate(row):
            x = start + index * (plan["box_width"] + plan["gap"])
            shape = add_box(box, x=x, y=top, box_width=plan["box_width"], box_height=row_height, is_head=False)
            if root is not None and row_index == 0:         # 맨 위 상자의 아래쪽(2) → 이 상자의 위쪽(0)
                line = slide.shapes.add_connector(MSO_CONNECTOR.ELBOW, 0, 0, 0, 0)
                line.begin_connect(root, 2)
                line.end_connect(shape, 0)
                line.line.color.rgb, line.line.width = color, Pt(1.25)
            has_next = diagram.kind == "흐름" and (index < len(row) - 1 or row_index < len(plan["rows"]) - 1)
            if has_next and index < len(row) - 1:
                arrow = slide.shapes.add_shape(MSO_SHAPE.RIGHT_ARROW, Pt(x + plan["box_width"] + (plan["gap"] - ARROW_WIDTH) / 2),
                                               Pt(top + (row_height - ARROW_HEIGHT) / 2), Pt(ARROW_WIDTH), Pt(ARROW_HEIGHT))
            elif has_next:                                  # 줄 끝 → 다음 줄의 처음으로 꺾은 선
                arrow = None
                last = shape
            else:
                arrow = None
            if arrow is not None:
                arrow.name = "도식 화살표"
                arrow.shadow.inherit = False
                arrow.fill.solid()
                arrow.fill.fore_color.rgb = color
                arrow.line.fill.background()
            if diagram.kind == "흐름" and row_index > 0 and index == 0:
                line = slide.shapes.add_connector(MSO_CONNECTOR.ELBOW, 0, 0, 0, 0)
                line.begin_connect(last, 2)
                line.end_connect(shape, 0)
                line.line.color.rgb, line.line.width = color, Pt(1.5)
                line.line._get_or_add_ln().append(_arrow_head())
        top += row_height + ROW_GAP


# 선 끝의 화살촉
def _arrow_head():
    from lxml import etree
    from pptx.oxml.ns import qn
    return etree.Element(qn("a:tailEnd"), type="triangle")
