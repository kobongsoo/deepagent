#----------------------------------------------------------------------
# 파워포인트 도형 도우미 — 색 · 그라데이션 · 그림자 · 글자 (DA-009 US12)
# - 설치 : uv pip install --python .venv/bin/python python-pptx
# - 색은 되도록 테마 색(accent1 …)으로 칠함 => 받은 사람이 [디자인 > 색] 을 바꾸면 문서 전체의 색이 함께 바뀜
#
# 호출 예시
# card = add_box(slide, "roundRect", Box(48, 100, 400, 120), fill="FFFFFF", has_shadow=True, name="카드")
# write_text(card, [Para([Run("제목", 20, "tx2", is_bold=True)])], margins=(16, 12, 16, 12))
#----------------------------------------------------------------------
from dataclasses import dataclass, field

from lxml import etree
from pptx.enum.shapes import MSO_SHAPE                      # pip install python-pptx
from pptx.enum.text import MSO_ANCHOR
from pptx.oxml.ns import qn
from pptx.util import Pt

__all__ = ["DECORATION", "THEME_COLORS", "Box", "Para", "Run", "add_box", "color_xml", "paint", "text_height", "write_text"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
DRAWING = "http://schemas.openxmlformats.org/drawingml/2006/main"
DECORATION = "꾸밈: "                         # 글이 없는 도형의 이름 앞머리 (선택 창에서 내용과 구분됨)
# 문서의 색 한 벌. dk2 = 짙은 남색(제목), accent1 = 파랑(주인공), 2 = 청록, 3 = 보라, 4 = 주황
THEME_COLORS = {"dk1": "1F2937", "lt1": "FFFFFF", "dk2": "14264A", "lt2": "F3F6FB", "accent1": "2563EB", "accent2": "0D9488",
                "accent3": "6D4AE0", "accent4": "E07B0A", "accent5": "C0317A", "accent6": "475569"}
LINE_SPACE = 1.4                              # 글자 크기에 대한 줄 높이 (맑은 고딕 1.33 보다 조금 넉넉히)
BOLD_WIDER = 1.05                             # 굵은 글자는 조금 넓음
SHAPES = {"rect": MSO_SHAPE.RECTANGLE, "roundRect": MSO_SHAPE.ROUNDED_RECTANGLE, "ellipse": MSO_SHAPE.OVAL,
          "chevron": MSO_SHAPE.CHEVRON, "homePlate": MSO_SHAPE.PENTAGON, "donut": MSO_SHAPE.DONUT}


# 놓을 자리 (pt)
@dataclass
class Box:
    left:float
    top:float
    width:float
    height:float


# 같은 모양의 글 한 조각
@dataclass
class Run:
    text:str
    size:float
    color:str = "tx1"                         # 테마 색 이름이나 '6B7280'
    is_bold:bool = False
    is_italic:bool = False


# 글 한 문단
@dataclass
class Para:
    runs:list = field(default_factory=list)   # [Run, …]
    after:float = 0                           # 아래 여백
    align:str = "l"                           # 'l' · 'ctr' · 'r'
    has_bullet:bool = False
    indent:float = 0


#----------------------------------------------------------------------
# 색 이름 → XML
# -in : name = 'accent1' | '2563EB', 뒤에 '+40'(40% 밝게) · '-25'(25% 어둡게) · '@30'(30% 만 보이게)를 붙일 수 있음
# -out: '<a:schemeClr val="accent1"/>'
#----------------------------------------------------------------------
def color_xml(name:str)->str:
    name, _, alpha = name.partition("@")
    change = ""
    if "+" in name:
        name, _, amount = name.partition("+")
        change = f'<a:lumMod val="{(100 - int(amount)) * 1000}"/><a:lumOff val="{int(amount) * 1000}"/>'
    elif "-" in name:
        name, _, amount = name.partition("-")
        change = f'<a:lumMod val="{(100 - int(amount)) * 1000}"/>'
    if alpha != "":
        change += f'<a:alpha val="{int(alpha) * 1000}"/>'
    is_theme = name.startswith("accent") or name in ["tx1", "tx2", "bg1", "bg2"]
    tag = "schemeClr" if is_theme else "srgbClr"
    return f'<a:{tag} val="{name}">{change}</a:{tag}>'


# 이름 공간을 붙여 XML 조각 만들기
def _element(xml:str):
    return etree.fromstring(f'<wrap xmlns:a="{DRAWING}">{xml}</wrap>')[0]


# 칠 → XML -in : fill = '색' | ('위 색', '아래 색') | ('왼쪽 색', '오른쪽 색', 0) (셋째는 각도) | None (칠하지 않음)
def _fill_xml(fill)->str:
    if fill is None:
        return "<a:noFill/>"
    if isinstance(fill, str):
        return f"<a:solidFill>{color_xml(fill)}</a:solidFill>"
    angle = fill[2] if len(fill) > 2 else 90
    return (f'<a:gradFill rotWithShape="1"><a:gsLst><a:gs pos="0">{color_xml(fill[0])}</a:gs><a:gs pos="100000">{color_xml(fill[1])}</a:gs></a:gsLst>'
            f'<a:lin ang="{int(angle * 60000)}" scaled="0"/></a:gradFill>')


#----------------------------------------------------------------------
# 도형 칠하기 (원래 칠 · 선 · 그림자를 갈아 끼움). 차트의 막대(c:spPr)에도 씀
# -in : settings = spPr element, fill = _fill_xml 참고
# -option : line = ('색', 굵기) (default=None → 선 없음), has_shadow = 부드러운 그림자
#----------------------------------------------------------------------
def paint(settings, fill, line:tuple | None=None, has_shadow:bool=False):
    for name in ["noFill", "solidFill", "gradFill", "blipFill", "pattFill", "grpFill", "ln", "effectLst"]:
        for one in settings.findall(qn("a:" + name)):
            settings.remove(one)
    line_xml = "<a:ln><a:noFill/></a:ln>" if line is None else \
        f'<a:ln w="{int(line[1] * 12700)}" cap="rnd"><a:solidFill>{color_xml(line[0])}</a:solidFill><a:round/></a:ln>'
    shadow_xml = "<a:effectLst/>" if not has_shadow else \
        '<a:effectLst><a:outerShdw blurRad="127000" dist="38100" dir="5400000" algn="t" rotWithShape="0"><a:srgbClr val="14264A"><a:alpha val="18000"/></a:srgbClr></a:outerShdw></a:effectLst>'
    for xml in [_fill_xml(fill), line_xml, shadow_xml]:     # 차례가 정해져 있음 : 칠 → 선 → 효과
        settings.append(_element(xml))


#----------------------------------------------------------------------
# 도형 하나 더하기
# -in : kind = SHAPES 의 이름, box = 자리, name = 선택 창에 보일 이름
# -option : round_size = 모서리 둥글기 pt (roundRect), depth = 화살 깊이 pt (chevron · homePlate)
#----------------------------------------------------------------------
def add_box(slide, kind:str, box:Box, fill, name:str, line:tuple | None=None, has_shadow:bool=False, round_size:float=8, depth:float=12):
    shape = slide.shapes.add_shape(SHAPES[kind], Pt(box.left), Pt(box.top), Pt(box.width), Pt(box.height))
    shape.name = name
    smaller = min(box.width, box.height)
    if kind == "roundRect":
        shape.adjustments[0] = min(round_size / smaller, 0.5)
    elif kind in ["chevron", "homePlate"]:
        shape.adjustments[0] = min(depth / smaller, 0.5)
    style = shape._element.find(qn("p:style"))              # 테마가 정한 선 · 그림자를 쓰지 않음
    if style is not None:
        shape._element.remove(style)
    paint(shape._element.spPr, fill=fill, line=line, has_shadow=has_shadow)
    return shape


# 글이 차지할 높이 -in : width = 글 너비 (안쪽 여백은 뺀 값)
def text_height(paras:list, width:float)->float:
    from .pptx_file import _line_count                      # 서로 불러 쓰므로 여기서
    total = 0.0
    for index, para in enumerate(paras):
        size = max((run.size for run in para.runs), default=10)
        is_bold = any(run.is_bold for run in para.runs)
        text = "".join(run.text for run in para.runs)
        lines = _line_count(text=text, size=size * (BOLD_WIDER if is_bold else 1), width=width - para.indent)
        total += lines * size * LINE_SPACE
        if index < len(paras) - 1:
            total += para.after
    return total


#----------------------------------------------------------------------
# 도형에 글 넣기
# -in : paras = [Para, …], margins = 안쪽 여백 (왼쪽, 위, 오른쪽, 아래), anchor = 't' · 'ctr' · 'b'
#----------------------------------------------------------------------
def write_text(shape, paras:list, margins:tuple=(0, 0, 0, 0), anchor:str="t"):
    frame = shape.text_frame
    frame.word_wrap = True
    frame.vertical_anchor = {"t": MSO_ANCHOR.TOP, "ctr": MSO_ANCHOR.MIDDLE, "b": MSO_ANCHOR.BOTTOM}[anchor]
    frame.margin_left, frame.margin_top, frame.margin_right, frame.margin_bottom = [Pt(one) for one in margins]
    for index, para in enumerate(paras):
        paragraph = frame.paragraphs[0] if index == 0 else frame.add_paragraph()
        paragraph.space_before, paragraph.space_after = Pt(0), Pt(para.after)
        paragraph.line_spacing = 1.0
        settings = paragraph._p.get_or_add_pPr()
        settings.set("algn", para.align)
        settings.set("marL", str(Pt(para.indent)))
        settings.set("indent", str(-Pt(para.indent)) if para.has_bullet else "0")
        bullet = etree.SubElement(settings, qn("a:buChar") if para.has_bullet else qn("a:buNone"))
        if para.has_bullet:
            bullet.set("char", "•")
        for one in para.runs:
            run = paragraph.add_run()
            run.text = one.text
            run.font.size = Pt(one.size)
            run.font.bold, run.font.italic = one.is_bold, one.is_italic
            run._r.get_or_add_rPr().insert(0, _element(f"<a:solidFill>{color_xml(one.color)}</a:solidFill>"))
