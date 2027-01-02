#----------------------------------------------------------------------
# 한글(.hwpx) 양식 → 그릴 거리 (DA-044 US13)
# - 문단 · 표 · 글상자 · 그림을 읽음. 쪽은 '쪽 나누기' 표시와 구역이 바뀌는 곳에서만 나눔 (넘치는 글은 한 쪽이 길어짐)
#
# 호출 예시
# sheets, is_cut = draw_hwpx(data)
#----------------------------------------------------------------------
import re

from .look_parts import MAX_NODES, Package, Pictures, Sheet, cell_grid, children, font_family, local, node, number_of, px
from .office_parts import ContentError

__all__ = ["draw_hwpx"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
UNIT = 100                                             # 1pt = 100 HWPUNIT
HEX = re.compile(r"^#[0-9A-Fa-f]{6}$")
ALIGNS = {"CENTER": "center", "RIGHT": "right", "JUSTIFY": "justify", "DISTRIBUTE": "justify", "DISTRIBUTE_SPACE": "justify"}
VERTICALS = {"CENTER": "middle", "BOTTOM": "bottom"}
LINES = {"DASH": "dashed", "DOT": "dotted", "DASH_DOT": "dashed", "DASH_DOT_DOT": "dashed", "LONG_DASH": "dashed", "DOUBLE_SLIM": "double", "SLIM_THICK": "double", "THICK_SLIM": "double"}
SHAPES = ["rect", "ellipse", "polygon", "curve", "arc", "line", "container"]
SPACES = {"nbSpace": "\u00a0", "fwSpace": "\u3000", "tab": "\u2003", "lineBreak": "\n", "hyphen": "-"}
MAX_DEPTH = 8
SIDES = ["top", "right", "bottom", "left"]


def _first(owner, name:str):
    return None if owner is None else next((one for one in owner.iter() if local(one) == name), None)


def _unit(element, name:str, default:float=0)->float:
    value = number_of(element.get(name), default * UNIT) if element is not None else default * UNIT
    return (value - 2 ** 32 if value >= 2 ** 31 else value) / UNIT               # 음수를 큰 수로 적은 파일이 있음


# '0.12 mm' → pt
def _millimeters(text:str)->float:
    found = re.match(r"[\d.]+", text or "")
    return number_of(found.group(0)) * 72 / 25.4 if found is not None else 0.3


def _color(value:str)->str:
    return value if HEX.match(value or "") else ""


class _Hangul:

    def __init__(self, data:bytes):
        self.package = Package(data)
        self.pictures = Pictures()
        self.count = 0
        self.is_cut = False
        head = self.package.xml("Contents/header.xml")
        if head is None:
            raise ContentError("한글 문서의 모양 정보를 찾을 수 없습니다")
        self.letters, self.paragraphs, self.fills, fonts = {}, {}, {}, {}
        for one in head.iter():
            name = local(one)
            if name == "fontface" and one.get("lang") == "HANGUL":
                fonts = {font.get("id"): font.get("face", "") for font in children(one, "font")}
        for one in head.iter():
            name = local(one)
            if name == "charPr":
                self.letters[one.get("id")] = self._letter_style(one, fonts)
            elif name == "paraPr":
                self.paragraphs[one.get("id")] = self._paragraph_style(one)
            elif name == "borderFill":
                self.fills[one.get("id")] = self._fill_style(one)
        self.files = self._read_files()

    # 그림 번호 → 압축 안의 이름
    def _read_files(self)->dict:
        root = self.package.xml("Contents/content.hpf")
        found = {}
        for one in (root.iter() if root is not None else []):
            if local(one) == "item":
                target = one.get("href", "")
                found[one.get("id", "")] = next((name for name in [target, "Contents/" + target] if name in self.package.sizes), "")
        return found

    def _letter_style(self, element, fonts:dict)->dict:
        shown = {"fontSize": px(_unit(element, "height", 10)), "color": _color(element.get("textColor")), "backgroundColor": _color(element.get("shadeColor"))}
        for one in element:
            name = local(one)
            if name == "fontRef":
                shown["fontFamily"] = font_family(fonts.get(one.get("hangul"), ""))
            elif name == "bold":
                shown["fontWeight"] = "700"
            elif name == "italic":
                shown["fontStyle"] = "italic"
            elif name == "underline" and one.get("type") not in (None, "NONE"):
                shown["textDecoration"] = "underline"
            elif name == "strikeout" and one.get("shape") not in (None, "NONE", "3D"):
                shown["textDecoration"] = "line-through"
            elif name == "spacing" and number_of(one.get("hangul")) != 0:
                shown["letterSpacing"] = f'{number_of(one.get("hangul")) / 100:g}em'
        return {name: value for name, value in shown.items() if value}

    def _paragraph_style(self, element)->dict:
        shown = {"textAlign": ALIGNS.get((_first(element, "align").get("horizontal") if _first(element, "align") is not None else ""), "left"), "lineHeight": "1.6"}
        margin = _first(element, "margin")                  # 두 벌 적혀 있으면 앞의 것이 새 단위
        for name, css in [("left", "paddingLeft"), ("right", "paddingRight"), ("prev", "marginTop"), ("next", "marginBottom"), ("intent", "textIndent")]:
            value = _unit(_first(margin, name), "value")
            if value != 0:
                shown[css] = px(value if css == "textIndent" else max(value, 0))
        if "textIndent" in shown and number_of(shown["textIndent"][:-2]) < 0:                     # 내어쓰기 => 둘째 줄부터 들어감
            shown["paddingLeft"] = px(number_of(shown.get("paddingLeft", "0px")[:-2]) - number_of(shown["textIndent"][:-2]))
        gap = _first(element, "lineSpacing")
        if gap is not None:
            value = number_of(gap.get("value"), 160)
            shown["lineHeight"] = f"{value / 100:.2f}" if gap.get("type") == "PERCENT" else px(value / UNIT)
        return shown

    def _fill_style(self, element)->dict:
        shown = {}
        for side in SIDES:
            line = next(iter(children(element, side + "Border")), None)
            if line is not None and line.get("type", "NONE") != "NONE":
                width = max(_millimeters(line.get("width")), 0.4)
                kind = LINES.get(line.get("type"), "solid")
                shown["border" + side.capitalize()] = f'{px(max(width, 2) if kind == "double" else width)} {kind} {_color(line.get("color")) or "#000000"}'
        shown["backgroundColor"], shown["backgroundImage"] = self._brush(element)
        return {name: value for name, value in shown.items() if value}

    # 칠 → (색, 번짐)
    def _brush(self, element)->tuple[str, str]:
        owner = _first(element, "fillBrush")
        plain, blend = _first(owner, "winBrush"), _first(owner, "gradation")
        if blend is not None:
            colors = [_color(one.get("value")) for one in children(blend, "color")]
            if len(colors) >= 2 and all(colors):
                return "", f'linear-gradient({180 - number_of(blend.get("angle")):g}deg, {", ".join(colors)})'
        return (_color(plain.get("faceColor")) if plain is not None else ""), ""

    def is_full(self)->bool:
        if self.count > MAX_NODES:
            self.is_cut = True
        return self.is_cut

    #------------------------------------------------------------------
    # 문단 하나 -out: 마디
    #------------------------------------------------------------------
    def paragraph(self, element, depth:int)->dict:
        nodes:list = []
        size = ""
        for run in children(element, "run"):
            shown = self.letters.get(run.get("charPrIDRef"), {})
            size = size or shown.get("fontSize", "")
            for part in run:
                name = local(part)
                if name == "t":
                    text = part.text or ""
                    for one in part:
                        text += SPACES.get(local(one), "") + (one.tail or "")
                    if text != "":
                        nodes.append(node("span", shown, text=text))
                elif name == "tbl":
                    nodes.append(self.table(part, depth))
                elif name == "pic":
                    nodes.append(self.picture(part))
                elif name in SHAPES:
                    nodes.append(self.shape(part, depth))
        style = dict(self.paragraphs.get(element.get("paraPrIDRef"), {}))
        if len(nodes) == 0:
            nodes.append(node("span", text="\u200b"))
        if size != "":                                      # 줄 높이의 바탕이 되는 글자 크기
            style["fontSize"] = size
        self.count += len(nodes) + 1
        return node("div", style, nodes=nodes)

    # 개체의 자리 => 글자처럼 놓인 것은 글 사이에, 종이 기준으로 뜬 것은 그 자리에
    def _place(self, element)->dict:
        size, place = next(iter(children(element, "sz")), None), next(iter(children(element, "pos")), None)
        shown = {"width": px(_unit(size, "width")), "height": px(_unit(size, "height"))}
        is_floating = place is not None and place.get("treatAsChar") == "0"
        if is_floating and element.get("textWrap") in ("BEHIND_TEXT", "IN_FRONT_OF_TEXT"):
            # 종이 기준인데 종이 밖이면 그리지 않는 것이 아니라 그 자리에 두고 잘리게 함
            shown.update({"position": "absolute", "top": px(_unit(place, "vertOffset")), "left": px(_unit(place, "horzOffset")), "zIndex": "-1" if element.get("textWrap") == "BEHIND_TEXT" else "1"})
        elif is_floating:
            shown.update({"display": "block", "marginLeft": "auto" if place.get("horzAlign") in ("CENTER", "RIGHT") else "", "marginRight": "auto" if place.get("horzAlign") == "CENTER" else ""})
        else:
            shown.update({"display": "inline-block", "verticalAlign": "middle"})
        return shown

    def picture(self, element)->dict:
        image = _first(element, "img")
        name = self.files.get(image.get("binaryItemIDRef", ""), "") if image is not None else ""
        return self.pictures.draw(self.package.read(name) if name else b"", {**self._place(element), "maxWidth": "100%"})

    # 글상자 · 도형
    def shape(self, element, depth:int)->dict:
        shown = {**self._place(element), "textIndent": "0px", "boxSizing": "border-box"}
        inner:list = []
        if local(element) == "container":                   # 묶은 도형 => 안의 것을 차례로
            inner = [self.shape(one, depth + 1) if local(one) in SHAPES else self.picture(one) for one in element if local(one) in [*SHAPES, "pic"] and depth < MAX_DEPTH]
            return node("div", shown, nodes=inner)
        line = next(iter(children(element, "lineShape")), None)
        if line is not None and line.get("style", "NONE") != "NONE":
            edge = f'{px(max(_unit(line, "width"), 0.4))} {LINES.get(line.get("style"), "solid")} {_color(line.get("color")) or "#000000"}'
            shown["borderTop" if local(element) == "line" else "border"] = edge
        fill = next(iter(children(element, "fillBrush")), None)
        if fill is not None:
            shown["backgroundColor"], shown["backgroundImage"] = self._brush(element)
        if local(element) == "ellipse":
            shown["borderRadius"] = "50%"
        elif number_of(element.get("ratio")) > 0:
            shown["borderRadius"] = px(_unit(next(iter(children(element, "sz")), None), "height") * number_of(element.get("ratio")) / 200)
        text = next(iter(children(element, "drawText")), None)
        if text is not None:
            pad = next(iter(children(text, "textMargin")), None)
            shown["padding"] = " ".join(px(_unit(pad, side)) for side in SIDES)
            holder = next(iter(children(text, "subList")), None)
            # 글이 상자보다 길면 상자가 늘어나게 함 (글꼴이 달라 잘리지 않게)
            shown["minHeight"] = shown.pop("height")
            is_middle = holder is not None and holder.get("vertAlign") == "CENTER"
            inner = [node("div", {"display": "flex", "flexDirection": "column", "justifyContent": "center" if is_middle else "", "minHeight": "inherit"}, nodes=self.blocks(holder, depth + 1)[0])] if holder is not None else []
            if is_middle and len(inner) > 0:
                shown["padding"] = f'0px {px(_unit(pad, "right"))} 0px {px(_unit(pad, "left"))}'
        self.count += 1
        return node("div", shown, nodes=inner)

    #------------------------------------------------------------------
    # 표 하나
    #------------------------------------------------------------------
    def table(self, element, depth:int)->dict:
        inner = next(iter(children(element, "inMargin")), None)
        rows, sizes = [], []
        for row in children(element, "tr"):
            cells = []
            for cell in children(row, "tc"):
                parts = {local(one): one for one in cell}
                column = int(number_of(parts["cellAddr"].get("colAddr"))) if "cellAddr" in parts else len(cells)
                span = max(int(number_of(parts["cellSpan"].get("colSpan"), 1)), 1) if "cellSpan" in parts else 1
                height = max(int(number_of(parts["cellSpan"].get("rowSpan"), 1)), 1) if "cellSpan" in parts else 1
                sizes.append((column, span, _unit(parts.get("cellSz"), "width")))
                cells.append((cell, parts, column, span, height))
            rows.append(cells)
        count = min(max([column + span for column, span, _ in sizes], default=1), 200)
        grid = cell_grid(sizes, count)
        made = []
        for cells in rows:
            if self.is_full():
                break
            row_height = min([_unit(parts.get("cellSz"), "height") for _, parts, _, _, height in cells if height == 1], default=0)
            shown_cells = [self._cell(cell, parts=parts, span=span, height=height, inner=inner, depth=depth) for cell, parts, _, span, height in cells]
            made.append(node("tr", {"height": px(row_height)}, nodes=shown_cells))
        place = self._place(element)
        shown = {"width": px(sum(grid)), **{name: value for name, value in place.items() if name in ("position", "top", "left", "zIndex", "marginLeft", "marginRight")}}
        if place.get("display") == "inline-block":          # 글자처럼 놓인 표 => 문단의 내어쓰기 · 가운데 맞춤을 그대로 따름
            shown.update({"display": "inline-table", "verticalAlign": "top"})
        columns = [node("col", {"width": px(width)}) for width in grid]
        return node("table", shown, nodes=[*columns, *made])

    def _cell(self, cell, parts:dict, span:int, height:int, inner, depth:int)->dict:
        holder = parts.get("subList")
        pad = parts.get("cellMargin") if cell.get("hasMargin") == "1" or inner is None else inner
        shown = {**self.fills.get(cell.get("borderFillIDRef"), {}), "verticalAlign": VERTICALS.get(holder.get("vertAlign") if holder is not None else "", "top"),
                 "padding": " ".join(px(_unit(pad, side)) for side in SIDES)}
        self.count += 1
        return node("td", shown, nodes=self.blocks(holder, depth + 1)[0] if holder is not None else [], colSpan=span, rowSpan=height)

    # 문단들 -out: (마디들, 쪽이 나뉘는 자리들)
    def blocks(self, owner, depth:int=0)->tuple[list, list]:
        nodes, breaks = [], []
        if depth > MAX_DEPTH:
            return nodes, breaks
        for one in children(owner, "p"):
            if self.is_full():
                break
            if one.get("pageBreak") == "1" and len(nodes) > 0:
                breaks.append(len(nodes))
            nodes.append(self.paragraph(one, depth))
        return nodes, breaks


#----------------------------------------------------------------------
# 한글 파일 → 쪽들
# -in : data = .hwpx 내용
# -out: ([Sheet, …], 길어서 앞부분만인지)
#----------------------------------------------------------------------
def draw_hwpx(data:bytes)->tuple[list, bool]:
    hangul = _Hangul(data)
    names = sorted([name for name in hangul.package.names() if re.match(r"^Contents/section\d+\.xml$", name)], key=lambda name: int(re.search(r"\d+", name).group(0)))
    if len(names) == 0:
        raise ContentError("한글 본문을 찾을 수 없습니다")
    sheets = []
    for name in names:
        if hangul.is_full():
            break
        root = hangul.package.xml(name)
        page = _first(root, "pagePr")
        edge = next(iter(children(page, "margin")), None)
        width, height = _unit(page, "width", 595.28), _unit(page, "height", 841.89)
        if page is not None and page.get("landscape") == "NARROWLY":             # 넓게(가로)로 적힌 종이
            width, height = max(width, height), min(width, height)
        pad = [_unit(edge, "top", 56) + _unit(edge, "header"), _unit(edge, "right", 56), _unit(edge, "bottom", 56) + _unit(edge, "footer"), _unit(edge, "left", 56)]
        nodes, breaks = hangul.blocks(root)
        for start, end in zip([0, *breaks], [*breaks, len(nodes)]):
            sheet = Sheet(width=width, height=height, style={"padding": " ".join(px(one) for one in pad)})
            sheet.nodes = nodes[start:end]
            sheets.append(sheet)
    return sheets, hangul.is_cut
