#----------------------------------------------------------------------
# 워드(.docx) 양식 → 그릴 거리 (DA-044 US13)
# - 문단 · 표 · 그림 · 머리말 · 꼬리말을 읽음. 쪽은 '쪽 나누기' 표시가 있는 곳에서만 나눔 (넘치는 글은 한 쪽이 길어짐)
#
# 호출 예시
# sheets, is_cut = draw_docx(data)
#----------------------------------------------------------------------
import posixpath
import re

from .look_parts import MAX_NODES, Package, Pictures, Sheet, cell_grid, children, font_family, local, node, number_of, px
from .office_parts import ContentError

__all__ = ["draw_docx"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
TWIP = 20                                              # 1pt = 20 twip
EMU = 12700                                            # 1pt = 12,700 EMU
W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
R = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
HEX = re.compile(r"^[0-9A-Fa-f]{6}$")
ALIGNS = {"center": "center", "right": "right", "end": "right", "both": "justify", "distribute": "justify"}
HIGHLIGHTS = {"yellow": "#FFFF00", "green": "#00FF00", "cyan": "#00FFFF", "magenta": "#FF00FF", "lightGray": "#D3D3D3", "darkGray": "#A9A9A9", "red": "#FF0000", "blue": "#0000FF"}
LINES = {"double": "double", "dashed": "dashed", "dotted": "dotted", "dashSmallGap": "dashed", "dotDash": "dashed"}
SIDES = {"top": "Top", "left": "Left", "start": "Left", "bottom": "Bottom", "right": "Right", "end": "Right"}
MAX_DEPTH = 8                                          # 표 안의 표를 따라갈 깊이


def _value(element, name:str="val", default:str="")->str:
    return element.get(W + name, default) if element is not None else default


# <w:b/> · <w:b w:val="false"/> → 켜졌는지 (None = 적혀 있지 않음)
def _is_on(owner, name:str):
    found = owner.find(W + name) if owner is not None else None
    return None if found is None else _value(found, default="true") not in ("0", "false", "none", "off")


# 선 하나 → '0.5px solid #000000' ('' = 선 없음)
def _line(element)->str:
    kind = _value(element)
    if kind in ("", "nil", "none"):
        return ""
    color = _value(element, "color")
    width = max(number_of(_value(element, "sz"), 4) / 8, 0.5)
    return f'{px(width * 3 if kind == "double" else width)} {LINES.get(kind, "solid")} {"#" + color if HEX.match(color) else "#000000"}'


def _fill(owner)->str:
    shade = owner.find(W + "shd") if owner is not None else None
    color = _value(shade, "fill")
    return "#" + color if HEX.match(color) else ""


class _Word:

    def __init__(self, data:bytes):
        self.package = Package(data)
        self.pictures = Pictures()
        self.count = 0                                      # 지금까지 그린 마디 수
        self.is_cut = False
        self.styles:dict = {}
        self.defaults = [None, None]                        # 문서 기본 (글자, 문단)
        self.base_style = ""
        sheet = self.package.xml("word/styles.xml")
        for one in (sheet if sheet is not None else []):
            if local(one) == "docDefaults":
                self.defaults = [one.find(f"{W}rPrDefault/{W}rPr"), one.find(f"{W}pPrDefault/{W}pPr")]
            elif local(one) == "style":
                self.styles[_value(one, "styleId")] = one
                if _value(one, "type") == "paragraph" and _value(one, "default") in ("1", "true"):
                    self.base_style = _value(one, "styleId")
        self.levels = self._read_numbering()
        self.numbers:dict = {}                              # (목록, 단계) → 지금 번호

    # 번호 매기기 → {(목록 번호, 단계): (모양, 글)}
    def _read_numbering(self)->dict:
        root = self.package.xml("word/numbering.xml")
        kinds, levels = {}, {}
        for one in children(root, "abstractNum"):
            kinds[_value(one, "abstractNumId")] = {_value(level, "ilvl"): (_value(level.find(W + "numFmt")), _value(level.find(W + "lvlText"))) for level in children(one, "lvl")}
        for one in children(root, "num"):
            for level, shape in kinds.get(_value(one.find(W + "abstractNumId")), {}).items():
                levels[(_value(one, "numId"), level)] = shape
        return levels

    # 스타일을 물려받는 차례대로 (먼 것부터) -in : part = 'rPr' | 'pPr' | 'tblPr'
    def _style_parts(self, style_id:str, part:str)->list:
        found = []
        seen = set()
        while style_id in self.styles and style_id not in seen:
            seen.add(style_id)
            style = self.styles[style_id]
            found.insert(0, style.find(W + part))
            style_id = _value(style.find(W + "basedOn"))
        return [one for one in found if one is not None]

    # 글자 모양 -in : parts = 먼 것부터 적용할 <w:rPr> 들
    def _letter_style(self, parts:list)->dict:
        shown:dict = {}
        for part in parts:
            if part is None:
                continue
            size = _value(part.find(W + "sz"))
            if size != "":
                shown["fontSize"] = px(number_of(size, 20) / 2)
            color = _value(part.find(W + "color"))
            if color != "":
                shown["color"] = "#" + color if HEX.match(color) else "#000000"
            fonts = part.find(W + "rFonts")
            name = _value(fonts, "eastAsia") or _value(fonts, "ascii")
            if name != "":
                shown["fontFamily"] = font_family(name)
            for tag, css, on, off in [("b", "fontWeight", "700", "400"), ("i", "fontStyle", "italic", "normal"), ("u", "textDecoration", "underline", "none"), ("strike", "textDecoration", "line-through", "")]:
                is_on = _is_on(part, tag)
                if is_on is not None and (is_on or off != ""):
                    shown[css] = on if is_on else off
            spacing = _value(part.find(W + "spacing"))
            if spacing != "":
                shown["letterSpacing"] = px(number_of(spacing) / TWIP)
            mark = HIGHLIGHTS.get(_value(part.find(W + "highlight")), "") or _fill(part)
            if mark != "":
                shown["backgroundColor"] = mark
        return shown

    # 문단 모양 (앞에서 정한 것 위에 덮어씀)
    def _paragraph_style(self, parts:list)->dict:
        shown:dict = {"textAlign": "left", "marginTop": "0px", "marginBottom": "0px", "lineHeight": "1.3"}
        for part in parts:
            if part is None:
                continue
            align = part.find(W + "jc")
            if align is not None:
                shown["textAlign"] = ALIGNS.get(_value(align), "left")
            gap = part.find(W + "spacing")
            if gap is not None:
                for name, css in [("before", "marginTop"), ("after", "marginBottom")]:
                    if _value(gap, name) != "":
                        shown[css] = px(number_of(_value(gap, name)) / TWIP)
                if _value(gap, "line") != "":
                    line = number_of(_value(gap, "line"), 240)
                    is_ratio = _value(gap, "lineRule", "auto") == "auto"
                    shown["lineHeight"] = f"{line / 240 * 1.3:.2f}" if is_ratio else px(line / TWIP)
            indent = part.find(W + "ind")
            if indent is not None:
                left = number_of(_value(indent, "left") or _value(indent, "start")) / TWIP
                first = (number_of(_value(indent, "firstLine")) - number_of(_value(indent, "hanging"))) / TWIP
                shown["paddingLeft"], shown["textIndent"] = px(max(left, 0)), px(first)
            lines = part.find(W + "pBdr")
            for side in (lines if lines is not None else []):
                if local(side) in SIDES:
                    shown["border" + SIDES[local(side)]] = _line(side)
            if _fill(part) != "":
                shown["backgroundColor"] = _fill(part)
        return shown

    # 목록 표시 ('1. ' · '• ')
    def _list_mark(self, parts:list)->str:
        found = None
        for part in parts:
            one = part.find(W + "numPr") if part is not None else None
            found = one if one is not None else found
        if found is None:
            return ""
        key = (_value(found.find(W + "numId")), _value(found.find(W + "ilvl")) or "0")
        if key not in self.levels:
            return ""
        kind, text = self.levels[key]
        if kind == "bullet":
            return (text if text in "•◦▪-·○●□■※" and text != "" else "•") + " "
        self.numbers[key] = self.numbers.get(key, 0) + 1
        for other in [one for one in self.numbers if one[0] == key[0] and number_of(one[1]) > number_of(key[1])]:
            del self.numbers[other]                         # 위 단계가 넘어가면 아래 단계는 처음부터
        number = self.numbers[key]
        shown = "가나다라마바사아자차카타파하"[(number - 1) % 14] if kind == "ganada" else str(number)
        return re.sub(r"%\d", shown, text) + " "

    #------------------------------------------------------------------
    # 문단 하나 -out: (마디, 쪽 나누기가 들었는지)
    #------------------------------------------------------------------
    def paragraph(self, element, relations:dict, depth:int)->tuple[dict, bool]:
        own = element.find(W + "pPr")
        style_id = _value(own.find(W + "pStyle") if own is not None else None) or self.base_style
        parts = [self.defaults[1], *self._style_parts(style_id, "pPr"), own]
        letters = [self.defaults[0], *self._style_parts(style_id, "rPr")]
        shown = {**self._letter_style(letters), **self._paragraph_style(parts)}
        nodes:list = []
        mark = self._list_mark(parts)
        if mark != "":
            nodes.append(node("span", text=mark))
        has_break = own is not None and _is_on(own, "pageBreakBefore") is True
        for run in element.iter(W + "r"):
            owner = next(run.iterancestors(W + "p"))
            if owner is not element:                        # 글상자 안의 문단은 거기서 그림
                continue
            marks = run.find(W + "rPr")
            run_style = self._letter_style([*self._style_parts(_value(marks.find(W + "rStyle") if marks is not None else None), "rPr"), marks])
            text = ""
            for part in run:
                name = local(part)
                if name == "t":
                    text += part.text or ""
                elif name == "tab":
                    text += "\u2003"
                elif name == "noBreakHyphen":
                    text += "-"
                elif name in ("br", "cr"):
                    if _value(part, "type") == "page":
                        has_break = True
                    else:
                        text += "\n"
                elif name in ("drawing", "pict", "AlternateContent", "object"):
                    if text != "":
                        nodes.append(node("span", run_style, text=text))
                        text = ""
                    nodes += self.drawing(part, relations, depth)
            if text != "":
                nodes.append(node("span", run_style, text=text))
        if len(nodes) == 0:                                 # 빈 줄도 높이가 있음 => 문단 끝 글자 크기로
            shown.update({name: value for name, value in self._letter_style([own.find(W + "rPr") if own is not None else None]).items() if name == "fontSize"})
            nodes.append(node("span", text="\u200b"))
        self.count += len(nodes) + 1
        return node("div", shown, nodes=nodes), has_break

    # 그림 · 글상자
    def drawing(self, element, relations:dict, depth:int)->list:
        if local(element) == "AlternateContent":            # 같은 것이 새 모양 · 옛 모양 두 벌 => 하나만
            element = next((one for one in element if local(one) == "Choice"), element)
        size = next((one for one in element.iter() if local(one) == "extent"), None)
        width = number_of(size.get("cx")) / EMU if size is not None else 0
        height = number_of(size.get("cy")) / EMU if size is not None else 0
        inside = next(element.iter(W + "txbxContent"), None)
        if inside is not None:
            box = {"display": "inline-block", "verticalAlign": "top", "border": "0.5px solid #9CA3AF", "padding": "3px", "textIndent": "0px", "width": px(width) if width else ""}
            return [node("div", box, nodes=self.blocks(inside, relations, depth + 1)[0])]
        picture = next((one for one in element.iter() if local(one) in ("blip", "imagedata")), None)
        if picture is None:
            return []
        target = relations.get(picture.get(R + "embed") or picture.get(R + "id") or "", "")
        return [self.pictures.draw(self.package.read(target), {"width": px(width) if width else "", "height": px(height) if height else "", "maxWidth": "100%"})]

    #------------------------------------------------------------------
    # 표 하나
    #------------------------------------------------------------------
    def table(self, element, relations:dict, depth:int)->dict:
        own = element.find(W + "tblPr")
        sources = [*self._style_parts(_value(own.find(W + "tblStyle") if own is not None else None), "tblPr"), own]
        edges, pads = {}, {"Top": 0.0, "Left": 5.4, "Bottom": 0.0, "Right": 5.4}
        align, indent = "", 0.0
        for part in sources:
            if part is None:
                continue
            for line in children(part.find(W + "tblBorders"), "top", "left", "start", "bottom", "right", "end", "insideH", "insideV"):
                edges[local(line)] = _line(line)
            for pad in children(part.find(W + "tblCellMar"), *SIDES):
                pads[SIDES[local(pad)]] = number_of(_value(pad, "w")) / TWIP
            align = _value(part.find(W + "jc")) or align
            indent = number_of(_value(part.find(W + "tblInd"), "w")) / TWIP or indent
        grid = [number_of(_value(one, "w")) / TWIP for one in children(element.find(W + "tblGrid"), "gridCol")]

        # 1) 칸의 자리와 합친 수 => 아래로 합친 칸(vMerge)은 맨 위 칸이 차지
        rows, owners, sizes = [], {}, []
        for row in children(element, "tr"):
            cells, column = [], int(number_of(_value(row.find(f"{W}trPr/{W}gridBefore"))))
            for cell in self._cells_of(row):
                marks = cell.find(W + "tcPr")
                span = max(int(number_of(_value(marks.find(W + "gridSpan") if marks is not None else None), 1)), 1)
                merge = marks.find(W + "vMerge") if marks is not None else None
                is_hidden = merge is not None and _value(merge, default="continue") != "restart"
                if is_hidden and column in owners:
                    owners[column]["height"] += 1
                else:
                    owners[column] = {"cell": cell, "marks": marks, "column": column, "span": span, "height": 1}
                    cells.append(owners[column])
                sizes.append((column, span, number_of(_value(marks.find(W + "tcW") if marks is not None else None, "w")) / TWIP))
                column += span
            rows.append((row, cells))
        count = max([column + span for column, span, _ in sizes], default=1)
        if len(grid) < count or sum(grid) < 20:
            grid = cell_grid(sizes, count)

        # 2) 그리기
        made = []
        for index, (row, cells) in enumerate(rows):
            if self.is_full():
                break
            height = number_of(_value(row.find(f"{W}trPr/{W}trHeight"))) / TWIP
            shown_cells = [self._cell(one, index=index, last=len(rows), count=count, grid=grid, edges=edges, pads=pads, relations=relations, depth=depth) for one in cells]
            made.append(node("tr", {"height": px(height) if height else ""}, nodes=shown_cells))
        side = {"center": {"marginLeft": "auto", "marginRight": "auto"}, "right": {"marginLeft": "auto"}}.get(align, {"marginLeft": px(indent) if indent else ""})
        columns = [node("col", {"width": px(width)}) for width in grid[:count]]
        return node("table", {"width": px(sum(grid[:count])), **side}, nodes=[*columns, *made])

    # 입력 칸(sdt)으로 싸인 칸도 꺼냄
    def _cells_of(self, row)->list:
        found = []
        for one in row:
            if local(one) == "tc":
                found.append(one)
            elif local(one) == "sdt":
                found += children(one.find(W + "sdtContent"), "tc")
        return found

    def _cell(self, place:dict, index:int, last:int, count:int, grid:list, edges:dict, pads:dict, relations:dict, depth:int)->dict:
        marks, column = place["marks"], place["column"]
        is_end, is_bottom = column + place["span"] >= count, index + place["height"] >= last
        shown = {"borderTop": edges.get("top" if index == 0 else "insideH", ""), "borderBottom": edges.get("bottom" if is_bottom else "insideH", ""),
                 "borderLeft": edges.get("left" if column == 0 else "insideV", ""), "borderRight": edges.get("right" if is_end else "insideV", "")}
        pad = dict(pads)
        align = "top"
        if marks is not None:
            for line in children(marks.find(W + "tcBorders"), *SIDES):
                shown["border" + SIDES[local(line)]] = _line(line)
            for one in children(marks.find(W + "tcMar"), *SIDES):
                pad[SIDES[local(one)]] = number_of(_value(one, "w")) / TWIP
            align = {"center": "middle", "bottom": "bottom"}.get(_value(marks.find(W + "vAlign")), "top")
            shown["backgroundColor"] = _fill(marks)
        shown.update({"verticalAlign": align, "padding": " ".join(px(pad[side]) for side in ["Top", "Right", "Bottom", "Left"])})
        self.count += 1
        return node("td", shown, nodes=self.blocks(place["cell"], relations, depth + 1)[0], colSpan=place["span"], rowSpan=place["height"])

    def is_full(self)->bool:
        if self.count > MAX_NODES:
            self.is_cut = True
        return self.is_cut

    #------------------------------------------------------------------
    # 문단 · 표가 늘어선 곳 -out: (마디들, 쪽이 나뉘는 자리들)
    #------------------------------------------------------------------
    def blocks(self, owner, relations:dict, depth:int=0)->tuple[list, list]:
        nodes, breaks = [], []
        if depth > MAX_DEPTH:
            return nodes, breaks
        for one in owner:
            if self.is_full():
                break
            name = local(one)
            if name == "p":
                shown, has_break = self.paragraph(one, relations, depth)
                if has_break:
                    breaks.append(len(nodes) + (0 if one.find(f"{W}pPr/{W}pageBreakBefore") is not None else 1))
                nodes.append(shown)
            elif name == "tbl":
                nodes.append(self.table(one, relations, depth))
            elif name == "sdt" and one.find(W + "sdtContent") is not None:
                more, more_breaks = self.blocks(one.find(W + "sdtContent"), relations, depth + 1)
                breaks += [len(nodes) + place for place in more_breaks]
                nodes += more
        return nodes, breaks

    # 그 파일이 가리키는 것들 {'rId1': 'word/media/image1.png'} (바깥 주소는 뺌)
    def relations(self, name:str)->dict:
        folder, file_name = posixpath.split(name)
        root = self.package.xml(f"{folder}/_rels/{file_name}.rels")
        return {one.get("Id", ""): posixpath.normpath(posixpath.join(folder, one.get("Target", ""))) if not one.get("Target", "").startswith("/") else one.get("Target")[1:]
                for one in (root if root is not None else []) if one.get("TargetMode") != "External"}

    # 머리말 · 꼬리말 (첫 쪽 것이 있으면 그것, 없으면 기본)
    def edge(self, section, name:str, relations:dict)->list:
        found = {_value(one, "type", "default"): one.get(R + "id", "") for one in children(section, name)}
        target = relations.get(found.get("first" if _is_on(section, "titlePg") else "default", "") or found.get("default", ""), "")
        root = self.package.xml(target) if target != "" else None
        return [] if root is None else self.blocks(root, self.relations(target))[0]


#----------------------------------------------------------------------
# 워드 파일 → 쪽들
# -in : data = .docx 내용
# -out: ([Sheet, …], 길어서 앞부분만인지)
#----------------------------------------------------------------------
def draw_docx(data:bytes)->tuple[list, bool]:
    word = _Word(data)
    root = word.package.xml("word/document.xml")
    body = root.find(W + "body") if root is not None else None
    if body is None:
        raise ContentError("워드 본문을 찾을 수 없습니다")
    relations = word.relations("word/document.xml")
    section = next((one for one in root.iter(W + "sectPr")), None)               # 여러 구역이면 첫 구역의 종이
    size = section.find(W + "pgSz") if section is not None else None
    edge = section.find(W + "pgMar") if section is not None else None
    width, height = number_of(_value(size, "w"), 11906) / TWIP, number_of(_value(size, "h"), 16838) / TWIP
    pad = [abs(number_of(_value(edge, side), 1440)) / TWIP for side in ["top", "right", "bottom", "left"]]
    nodes, breaks = word.blocks(body, relations)
    head, foot = (word.edge(section, "headerReference", relations), word.edge(section, "footerReference", relations)) if section is not None else ([], [])

    sheets = []
    for start, end in zip([0, *breaks], [*breaks, len(nodes)]):
        if start == end:
            continue
        sheet = Sheet(width=width, height=height, style={"padding": " ".join(px(one) for one in pad)})
        if len(head) > 0:
            sheet.nodes.append(node("div", {"position": "absolute", "left": px(pad[3]), "right": px(pad[1]), "top": px(number_of(_value(edge, "header"), 720) / TWIP)}, nodes=head))
        sheet.nodes += nodes[start:end]
        if len(foot) > 0:
            sheet.nodes.append(node("div", {"position": "absolute", "left": px(pad[3]), "right": px(pad[1]), "bottom": px(number_of(_value(edge, "footer"), 720) / TWIP)}, nodes=foot))
        sheets.append(sheet)
    return sheets, word.is_cut
