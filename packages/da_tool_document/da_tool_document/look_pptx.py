#----------------------------------------------------------------------
# 파워포인트(.pptx) 양식 → 그릴 거리 (DA-044 US13)
# - 배경 · 마스터 · 레이아웃 · 장의 도형을 아래부터 차례로 그림. 글자 크기 · 색 · 자리는 틀에서 물려받은 값까지 찾음
# - 차트 · 스마트아트 · 그림자는 그리지 않음 (차트 자리는 회색 칸)
#
# 호출 예시
# sheets, is_cut = draw_pptx(data)
#----------------------------------------------------------------------
import io
import math
import re

from pptx import Presentation                      # pip install python-pptx
from pptx.oxml.ns import qn

from .look_parts import MAX_NODES, Pictures, Sheet, font_family, local, node, number_of, px
from .pptx_palette import ColorReader

__all__ = ["draw_pptx"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
EMU = 12700                                            # 1pt = 12,700 EMU
MAX_SHEETS = 20                                        # 이보다 많으면 앞의 장만
MAX_DEPTH = 8
SKIPPED_MARKS = ["dt", "ftr", "sldNum"]                # 틀(마스터)의 날짜 · 바닥글 · 쪽 번호 자리 => 장에 있을 때만 보임
TITLE_MARKS = ["title", "ctrTitle"]
# 다각형으로 그리는 도형 (가로 · 세로에 대한 %)
POLYGONS = {"triangle": [(50, 0), (100, 100), (0, 100)], "rtTriangle": [(0, 0), (100, 100), (0, 100)], "diamond": [(50, 0), (100, 50), (50, 100), (0, 50)],
            "chevron": [(0, 0), (75, 0), (100, 50), (75, 100), (0, 100), (25, 50)], "homePlate": [(0, 0), (80, 0), (100, 50), (80, 100), (0, 100)],
            "parallelogram": [(25, 0), (100, 0), (75, 100), (0, 100)], "trapezoid": [(25, 0), (75, 0), (100, 100), (0, 100)],
            "hexagon": [(25, 0), (75, 0), (100, 50), (75, 100), (25, 100), (0, 50)], "rightArrow": [(0, 25), (60, 25), (60, 0), (100, 50), (60, 100), (60, 75), (0, 75)],
            "leftArrow": [(100, 25), (40, 25), (40, 0), (0, 50), (40, 100), (40, 75), (100, 75)], "downArrow": [(25, 0), (75, 0), (75, 60), (100, 60), (50, 100), (0, 60), (25, 60)]}
LINES = {"dash": "dashed", "lgDash": "dashed", "sysDash": "dashed", "dashDot": "dashed", "dot": "dotted", "sysDot": "dotted"}
ALIGNS = {"ctr": "center", "r": "right", "just": "justify", "dist": "justify"}
ANCHORS = {"ctr": "center", "b": "flex-end"}


# 색 마디 → CSS 색 (비치는 정도까지) ('' = 모름)
def _css(reader:ColorReader, color)->str:
    shown = reader.read(color)
    if shown == "":
        return ""
    alpha = color.find(qn("a:alpha"))
    part = number_of(alpha.get("val"), 100000) / 100000 if alpha is not None else 1
    red, green, blue = [int(shown[index:index + 2], 16) for index in (0, 2, 4)]
    return f"#{shown}" if part >= 1 else f"rgba({red}, {green}, {blue}, {part:.2f})"


def _polygon(points:list)->str:
    return "polygon(" + ", ".join(f"{x:.2f}% {y:.2f}%" for x, y in points) + ")"


class _Slides:

    def __init__(self, data:bytes):
        self.show = Presentation(io.BytesIO(data))
        self.pictures = Pictures()
        self.count = 0
        self.is_cut = False

    #------------------------------------------------------------------
    # 칠 → CSS -in : owner = 칠이 바로 아래에 든 마디, part = 그림이 든 부품
    # -out: (스타일, 배경 그림 마디) — None 이면 적혀 있지 않음(물려받음)
    #------------------------------------------------------------------
    def fill(self, owner, reader:ColorReader, part)->tuple[dict, dict | None] | None:
        for one in (owner if owner is not None else []):
            name = local(one)
            if name == "noFill":
                return {}, None
            if name == "solidFill":
                return {"backgroundColor": _css(reader, one[0]) if len(one) > 0 else ""}, None
            if name == "gradFill":
                stops = [(number_of(stop.get("pos")) / 1000, _css(reader, stop[0])) for stop in one.iter(qn("a:gs")) if len(stop) > 0]
                stops = sorted([stop for stop in stops if stop[1] != ""])
                if len(stops) < 2:
                    return {"backgroundColor": stops[0][1] if stops else ""}, None
                line = one.find(qn("a:lin"))
                angle = number_of(line.get("ang")) / 60000 + 90 if line is not None else 180
                return {"backgroundImage": f'linear-gradient({angle:g}deg, {", ".join(f"{color} {place:g}%" for place, color in stops)})'}, None
            if name == "pattFill":
                front = one.find(qn("a:bgClr"))
                return {"backgroundColor": _css(reader, front[0]) if front is not None and len(front) > 0 else ""}, None
            if name == "blipFill":
                return {}, self.image(one, part, {"position": "absolute", "left": "0px", "top": "0px", "width": "100%", "height": "100%"})
        return None

    def image(self, holder, part, style:dict)->dict | None:
        blip = holder.find(qn("a:blip"))
        target = blip.get(qn("r:embed")) if blip is not None else None
        if target is None or target not in part.rels or part.rels[target].is_external:
            return None
        cut = holder.find(qn("a:srcRect"))
        crop = tuple(number_of(cut.get(side)) / 100000 if cut is not None else 0 for side in ["l", "t", "r", "b"])
        return self.pictures.draw(part.related_part(target).blob, style, crop=crop)

    # 선 → '1px solid #000000' ('' = 없음, None = 적혀 있지 않음)
    def line(self, owner, reader:ColorReader)->str | None:
        found = owner.find(qn("a:ln")) if owner is not None else None
        if found is None:
            return None
        if found.find(qn("a:noFill")) is not None:
            return ""
        fill = found.find(qn("a:solidFill"))
        color = _css(reader, fill[0]) if fill is not None and len(fill) > 0 else ""
        if color == "":
            return None
        dash = found.find(qn("a:prstDash"))
        return f'{px(max(number_of(found.get("w"), 9525) / EMU, 0.4))} {LINES.get(dash.get("val") if dash is not None else "", "solid")} {color}'

    #------------------------------------------------------------------
    # 장의 배경 => 장 → 레이아웃 → 마스터 가운데 먼저 적힌 것
    #------------------------------------------------------------------
    def background(self, slide, reader:ColorReader, sheet:Sheet):
        for owner in [slide, slide.slide_layout, slide.slide_layout.slide_master]:
            found = owner._element.find(f'{qn("p:cSld")}/{qn("p:bg")}')
            if found is None:
                continue
            own, reference = found.find(qn("p:bgPr")), found.find(qn("p:bgRef"))
            if own is not None:
                style, picture = self.fill(own, reader, owner.part) or ({}, None)
                sheet.style.update(style)
                if picture is not None:
                    sheet.nodes.append(picture)
            elif reference is not None and len(reference) > 0:
                sheet.style["backgroundColor"] = _css(reader, reference[0])
            return

    #------------------------------------------------------------------
    # 도형들 -in : scale = (x, y, 가로 배율, 세로 배율) — 묶음 안의 자리를 밖의 자리로
    # -option : is_frame = 틀(마스터 · 레이아웃)의 도형 => 글 넣는 자리는 그리지 않음
    #------------------------------------------------------------------
    def shapes(self, holder, slide, owner, reader:ColorReader, scale:tuple, is_frame:bool=False, depth:int=0)->list:
        nodes:list = []
        for shape in holder:
            if self.count > MAX_NODES:
                self.is_cut = True
            if self.is_cut or depth > MAX_DEPTH:
                break
            element = shape._element
            hidden = next(element.iter(qn("p:cNvPr")), None)
            if (is_frame and shape.is_placeholder) or (hidden is not None and hidden.get("hidden") in ("1", "true")):
                continue
            if shape.left is None or shape.width is None:
                continue
            x, y, x_ratio, y_ratio = scale
            left, top, width, height = x + shape.left * x_ratio, y + shape.top * y_ratio, shape.width * x_ratio, shape.height * y_ratio
            if element.tag == qn("p:grpSp"):
                inner = element.find(f'{qn("p:grpSpPr")}/{qn("a:xfrm")}')
                start, size = (inner.find(qn("a:chOff")), inner.find(qn("a:chExt"))) if inner is not None else (None, None)
                if start is None or size is None:
                    continue
                wide, high = width / max(number_of(size.get("cx")), 1), height / max(number_of(size.get("cy")), 1)
                nodes += self.shapes(shape.shapes, slide, owner, reader, (left - number_of(start.get("x")) * wide, top - number_of(start.get("y")) * high, wide, high), is_frame, depth + 1)
                continue
            self.count += 1
            box = {"position": "absolute", "left": px(left / EMU), "top": px(top / EMU), "width": px(width / EMU), "height": px(height / EMU)}
            turn = getattr(shape, "rotation", 0) or 0
            flip = element.find(f'.//{qn("a:xfrm")}')
            flips = ("scaleX(-1) " if flip is not None and flip.get("flipH") in ("1", "true") else "", "scaleY(-1)" if flip is not None and flip.get("flipV") in ("1", "true") else "")
            if element.tag == qn("p:graphicFrame"):
                nodes.append(self.frame(shape, box, slide, owner, reader))
            elif element.tag == qn("p:cxnSp") or self._preset(element) == "line":
                nodes.append(self.straight(element, reader, left / EMU, top / EMU, width / EMU, height / EMU, is_up=(flips[0] != "") != (flips[1] != ""), turn=turn))
            else:
                box["transform"] = f"rotate({turn:g}deg)" if turn else ""
                nodes += self.shape(shape, box, slide, owner, reader, width / EMU, height / EMU, "".join(flips).strip())
        return nodes

    def _preset(self, element)->str:
        found = element.find(f'{qn("p:spPr")}/{qn("a:prstGeom")}')
        return found.get("prst", "") if found is not None else ""

    # 곧은 선 => 기울기까지
    def straight(self, element, reader:ColorReader, left:float, top:float, width:float, height:float, is_up:bool, turn:float)->dict:
        edge = self.line(element.find(qn("p:spPr")), reader)
        if edge is None:
            color = element.find(f'{qn("p:style")}/{qn("a:lnRef")}')
            edge = f'1px solid {_css(reader, color[0]) if color is not None and len(color) > 0 else "#000000"}'
        length = math.hypot(width, height)
        angle = math.degrees(math.atan2(-height if is_up else height, width)) + turn
        return node("div", {"position": "absolute", "left": px(left + width / 2 - length / 2), "top": px(top + height / 2), "width": px(length), "height": "0px", "borderTop": edge,
                            "transform": f"rotate({angle:.2f}deg)" if abs(angle) > 0.05 else ""})

    # 모양 → CSS
    def geometry(self, element, width:float, height:float)->dict:
        own = element.find(qn("p:spPr"))
        name = self._preset(element)
        if name == "ellipse":
            return {"borderRadius": "50%"}
        if name.startswith(("round", "flowChartTerminator", "snip")):
            amount = next((number_of(one.get("fmla", "").replace("val", "").strip(), 16667) for one in own.iter(qn("a:gd"))), 50000 if name == "flowChartTerminator" else 16667) / 100000
            radius = px(min(width, height) * min(amount, 0.5))
            return {"borderRadius": f"{radius} {radius} 0px 0px" if name == "round2SameRect" else radius}
        if name in POLYGONS:
            return {"clipPath": _polygon(POLYGONS[name])}
        path = own.find(f'.//{qn("a:path")}') if own is not None else None
        if path is not None and len(own.findall(f'.//{qn("a:path")}')) == 1 and len(path.findall(qn("a:moveTo"))) == 1 and path.find(qn("a:arcTo")) is None:
            wide, high = number_of(path.get("w")), number_of(path.get("h"))
            points = self._curve(path)
            if wide > 0 and high > 0 and 3 <= len(points) <= 400:
                return {"clipPath": _polygon([(x / wide * 100, y / high * 100) for x, y in points])}
        return {}

    #------------------------------------------------------------------
    # 선으로 그린 모양(아이콘) → 화면의 'path' 마디 (자유 곡선이 아니거나 글이 들어 있으면 None)
    # -in : paint = 칠 {'backgroundColor': …}, edge = '1.9px solid #ffffff' 또는 '' · None
    # => 쓰는 글자는 M · L · C · A · Z 와 수뿐. 화면(form_look.js)도 그것만 받음
    #------------------------------------------------------------------
    def drawing(self, element, box:dict, paint:dict, edge:str | None, flips:str)->dict | None:
        paths = [] if element.find(qn("p:spPr")) is None else element.find(qn("p:spPr")).findall(f'{qn("a:custGeom")}/{qn("a:pathLst")}/{qn("a:path")}')
        has_text = any((one.text or "").strip() != "" for one in element.iter(qn("a:t")))
        if len(paths) != 1 or has_text:
            return None
        wide, high = number_of(paths[0].get("w")), number_of(paths[0].get("h"))
        steps = self._steps(paths[0])
        if wide <= 0 or high <= 0 or steps == "":
            return None
        thick, color = (edge.split(None, 2)[0], edge.split(None, 2)[2]) if edge else ("0px", "none")
        fill = "none" if paths[0].get("fill") == "none" else paint.get("backgroundColor") or "none"
        style = {**box, "overflow": "visible", "transform": f'{box.get("transform", "")} {flips}'.strip()}
        return node("path", style, d=steps, view=f"0 0 {wide:.0f} {high:.0f}", fill=fill, stroke=color, thick=thick)

    # 그리는 차례 → SVG 의 d 글 (모르는 것이 있으면 '')
    def _steps(self, path)->str:
        made, last = [], (0.0, 0.0)
        for step in path:
            found = [(number_of(one.get("x")), number_of(one.get("y"))) for one in step.iter(qn("a:pt"))]
            name = local(step)
            if name == "close":
                made.append("Z")
            elif name == "arcTo":                           # 반지름 둘 · 시작 각 · 도는 각 (1/60000 도) => 한 바퀴는 둘로 나눔
                wide, high, start, turn = [number_of(step.get(key)) for key in ("wR", "hR", "stAng", "swAng")]
                start, turn = math.radians(start / 60000), math.radians(turn / 60000)
                middle = (last[0] - wide * math.cos(start), last[1] - high * math.sin(start))
                for part in (0.5, 1):
                    last = (middle[0] + wide * math.cos(start + turn * part), middle[1] + high * math.sin(start + turn * part))
                    made.append(f"A{wide:.0f} {high:.0f} 0 0 {1 if turn > 0 else 0} {last[0]:.0f} {last[1]:.0f}")
            elif (name, len(found)) in {("moveTo", 1), ("lnTo", 1), ("cubicBezTo", 3)}:
                made.append({"moveTo": "M", "lnTo": "L", "cubicBezTo": "C"}[name] + " ".join(f"{x:.0f} {y:.0f}" for x, y in found))
                last = found[-1]
            else:
                return ""
        return "".join(made) if len(made) <= 2000 else ""

    # 자유 곡선 → 점들 (굽은 곳은 여덟 토막)
    def _curve(self, path)->list:
        points:list = []
        for step in path:
            found = [(number_of(one.get("x")), number_of(one.get("y"))) for one in step.iter(qn("a:pt"))]
            if local(step) == "cubicBezTo" and len(found) == 3 and len(points) > 0:
                start, (one, two, end) = points[-1], found
                for index in range(1, 9):
                    t = index / 8
                    points.append(tuple((1 - t) ** 3 * start[axis] + 3 * (1 - t) ** 2 * t * one[axis] + 3 * (1 - t) * t ** 2 * two[axis] + t ** 3 * end[axis] for axis in (0, 1)))
            elif len(found) > 0:
                points.append(found[-1])
        return points

    #------------------------------------------------------------------
    # 글 · 그림 · 도형 하나 -out: 마디들 (칠한 모양 + 그 위의 글)
    #------------------------------------------------------------------
    def shape(self, shape, box:dict, slide, owner, reader:ColorReader, width:float, height:float, flips:str)->list:
        element = shape._element
        chain = self._frames(shape, slide)
        geometry = self.geometry(element, width, height)
        if element.tag == qn("p:pic"):
            picture = self.image(element.find(qn("p:blipFill")), owner.part, {**box, **geometry, "transform": f'{box.get("transform", "")} {flips}'.strip()})
            return [] if picture is None else [picture]

        # 1) 칠과 선 => 적혀 있지 않으면 틀의 자리 · 도형 스타일에서
        found, edge = None, None
        for one in [element, *chain]:
            own = one.find(qn("p:spPr"))
            found = self.fill(own, reader, owner.part) if found is None else found
            edge = self.line(own, reader) if edge is None else edge
        style = element.find(qn("p:style"))
        letter = ""
        if style is not None:
            refs = {local(one): one for one in style}
            if found is None and "fillRef" in refs and refs["fillRef"].get("idx") != "0" and len(refs["fillRef"]) > 0:
                found = {"backgroundColor": _css(reader, refs["fillRef"][0])}, None
            if edge is None and "lnRef" in refs and refs["lnRef"].get("idx") != "0" and len(refs["lnRef"]) > 0:
                edge = f'1px solid {_css(reader, refs["lnRef"][0])}'
            if "fontRef" in refs and len(refs["fontRef"]) > 0:
                letter = _css(reader, refs["fontRef"][0])
        paint, picture = found or ({}, None)
        nodes:list = []
        if any(paint.values()) or picture is not None or edge:
            inside = [picture] if picture is not None else None
            drawn = self.drawing(element, box, paint, edge, flips) if picture is None and len(geometry) == 0 else None
            if drawn is not None:                           # 아이콘처럼 선으로 그린 모양 => 네모가 아니라 그 선을 그대로
                nodes.append(drawn)
                return nodes
            nodes.append(node("div", {**box, **paint, **geometry, "border": edge or "", "boxSizing": "border-box", "overflow": "hidden", "transform": f'{box.get("transform", "")} {flips}'.strip()}, nodes=inside))

        # 2) 글
        body = element.find(qn("p:txBody"))
        if body is not None and "".join(one.text or "" for one in body.iter(qn("a:t"))).strip() != "":
            nodes.append(self.text(body, [one.find(qn("p:txBody")) for one in chain], self._base_list(shape, slide), box, reader, letter))
        return nodes

    # 이 자리가 물려받는 틀의 자리들 (레이아웃 → 마스터)
    def _frames(self, shape, slide)->list:
        if not shape.is_placeholder:
            return []
        mark = shape._element.find(f'.//{qn("p:ph")}')
        number, kind = mark.get("idx", "0"), mark.get("type", "body")
        found = []
        for frame in slide.slide_layout.placeholders:
            other = frame._element.find(f'.//{qn("p:ph")}')
            if other.get("idx", "0") == number or (kind in TITLE_MARKS and other.get("type") in TITLE_MARKS):
                found.append(frame._element)
                kind = other.get("type", kind)
                break
        wanted = "title" if kind in TITLE_MARKS else kind if kind in SKIPPED_MARKS else "body"
        for frame in slide.slide_layout.slide_master.placeholders:
            if frame._element.find(f'.//{qn("p:ph")}').get("type", "body") == wanted:
                found.append(frame._element)
                break
        return found

    # 마스터가 정한 글 모양 (제목 · 본문 · 그 밖)
    def _base_list(self, shape, slide):
        styles = slide.slide_layout.slide_master._element.find(qn("p:txStyles"))
        name = "p:otherStyle"
        if shape.is_placeholder:
            kind = shape._element.find(f'.//{qn("p:ph")}').get("type", "body")
            name = "p:titleStyle" if kind in TITLE_MARKS else "p:otherStyle" if kind in SKIPPED_MARKS else "p:bodyStyle"
        return styles.find(qn(name)) if styles is not None else None

    #------------------------------------------------------------------
    # 글 상자 하나 -in : frames = 물려받는 <p:txBody> 들, base = 마스터의 글 모양, letter = 도형 스타일의 글자 색
    #------------------------------------------------------------------
    def text(self, body, frames:list, base, box:dict, reader:ColorReader, letter:str="")->dict:
        owners = [body, *[one for one in frames if one is not None]]
        settings = [one.find(qn("a:bodyPr")) for one in owners]

        def setting(name:str, default:str="")->str:
            return next((one.get(name) for one in settings if one is not None and one.get(name) is not None), default)
        pad = [number_of(setting(name), default) / EMU for name, default in [("tIns", 45720), ("rIns", 91440), ("bIns", 45720), ("lIns", 91440)]]
        fit = settings[0].find(qn("a:normAutofit")) if settings[0] is not None else None
        shrink = number_of(fit.get("fontScale"), 100000) / 100000 if fit is not None else 1
        defaults = self.show.element.find(qn("p:defaultTextStyle"))
        lists = [*[one.find(qn("a:lstStyle")) for one in owners], base, defaults]
        rows, number = [], 0
        for paragraph in body.iter(qn("a:p")):
            own = paragraph.find(qn("a:pPr"))
            level = int(number_of(own.get("lvl") if own is not None else None)) + 1
            levels = [own, *[one.find(qn(f"a:lvl{level}pPr")) for one in lists if one is not None]]
            levels = [one for one in levels if one is not None]
            number = self._row(paragraph, levels, reader, shrink, letter, rows, number)
        is_wrapped = setting("wrap", "square") != "none"
        shown = {**box, "display": "flex", "flexDirection": "column", "justifyContent": ANCHORS.get(setting("anchor"), "flex-start"), "boxSizing": "border-box",
                 "padding": " ".join(px(one) for one in pad), "whiteSpace": "pre-wrap" if is_wrapped else "pre", "writingMode": "vertical-rl" if setting("vert", "horz").startswith(("eaVert", "vert")) else ""}
        return node("div", shown, nodes=rows)

    # 문단 하나 -out: 이어지는 번호 ('1.' '2.' 처럼 번호 매긴 문단)
    def _row(self, paragraph, levels:list, reader:ColorReader, shrink:float, letter:str, rows:list, number:int)->int:
        def first(name:str)->str:
            return next((one.get(name) for one in levels if one.get(name) is not None), "")
        defaults = [one.find(qn("a:defRPr")) for one in levels]
        defaults = [one for one in defaults if one is not None]
        nodes, biggest = [], 0.0
        for run in paragraph:
            name = local(run)
            if name == "br":
                nodes.append(node("span", text="\n"))
            if name not in ("r", "fld"):
                continue
            own = run.find(qn("a:rPr"))
            shown, size = self._letter([one for one in [own, *defaults] if one is not None], reader, letter if own is None or own.find(qn("a:solidFill")) is None else "", shrink)
            biggest = max(biggest, size)
            nodes.append(node("span", shown, text=(run.findtext(qn("a:t")) or "").replace("\v", "\n")))
        if len(nodes) == 0:                                 # 빈 줄
            end = paragraph.find(qn("a:endParaRPr"))
            _, biggest = self._letter([one for one in [end, *defaults] if one is not None], reader, "", shrink)
            nodes.append(node("span", text="\u200b"))

        # 글머리표
        left, first_indent = number_of(first("marL")) / EMU, number_of(first("indent")) / EMU
        bullet = next((one for level in levels for one in level if local(one) in ("buNone", "buChar", "buAutoNum")), None)
        if bullet is not None and local(bullet) != "buNone" and nodes[0].get("text", "").strip("\u200b") != "":
            number = number + 1 if local(bullet) == "buAutoNum" else 0
            mark = f"{number}." if local(bullet) == "buAutoNum" else bullet.get("char", "•")
            mark = mark if re.match(r"[\w.•◦▪■□●○–\-※◆◇▶✓]+$", mark) else "•"          # 그림 글꼴(Wingdings)의 번호는 점으로
            nodes.insert(0, node("span", {"display": "inline-block", "minWidth": px(-first_indent) if first_indent < 0 else "", "textIndent": "0px", **{key: value for key, value in nodes[0].get("style", {}).items() if key in ("color", "fontSize")}}, text=mark))
        else:
            number = 0

        def gap(name:str)->float:                           # 줄 · 문단 사이 => 글자 크기에 대한 몫 또는 pt
            for one in levels:
                found = one.find(qn(name))
                if found is not None and len(found) > 0:
                    value = number_of(found[0].get("val"))
                    return -value / 100000 if local(found[0]) == "spcPct" else value / 100
            return -1 if name == "a:lnSpc" else 0
        line, before, after = gap("a:lnSpc"), gap("a:spcBef"), gap("a:spcAft")
        rows.append(node("div", {"textAlign": ALIGNS.get(first("algn"), ""), "paddingLeft": px(left) if left > 0 else "", "textIndent": px(first_indent) if first_indent else "", "fontSize": px(biggest),
                                 "lineHeight": f"{-line * 1.2:.2f}" if line < 0 else px(line), "marginTop": px(-before * biggest if before < 0 else before), "marginBottom": px(-after * biggest if after < 0 else after)}, nodes=nodes))
        return number

    # 글자 모양 -in : parts = 가까운 것부터 <a:rPr> · <a:defRPr> 들 -out: (스타일, 크기 pt)
    def _letter(self, parts:list, reader:ColorReader, letter:str, shrink:float)->tuple[dict, float]:
        def first(name:str)->str:
            return next((one.get(name) for one in parts if one.get(name) is not None), "")
        size = number_of(first("sz"), 1800) / 100 * shrink
        color = letter
        for one in parts:
            fill = one.find(qn("a:solidFill"))
            if color == "" and fill is not None and len(fill) > 0:
                color = _css(reader, fill[0])
        fonts = [one.find(qn(name)) for one in parts for name in ("a:ea", "a:latin")]
        face = next((one.get("typeface") for one in fonts if one is not None and one.get("typeface") and not one.get("typeface").startswith("+")), "")
        shown = {"fontSize": px(size), "color": color or "#" + reader.names.get("tx1", "000000"), "fontFamily": font_family(face), "fontWeight": "700" if first("b") in ("1", "true") else "",
                 "fontStyle": "italic" if first("i") in ("1", "true") else "", "textDecoration": "underline" if first("u") not in ("", "none") else "",
                 "letterSpacing": px(number_of(first("spc")) / 100) if first("spc") not in ("", "0") else ""}
        mark = parts[0].find(qn("a:highlight")) if len(parts) > 0 else None          # [bong][2027-01-01] 형광펜 (DA-046)
        if mark is not None and len(mark) > 0:
            shown["backgroundColor"] = _css(reader, mark[0])
        return shown, size

    #------------------------------------------------------------------
    # 표 · 차트
    #------------------------------------------------------------------
    def frame(self, shape, box:dict, slide, owner, reader:ColorReader)->dict:
        table = shape._element.find(f'.//{qn("a:tbl")}')
        if table is None:
            return node("div", {**box, "backgroundColor": "#F3F4F6", "border": "1px dashed #9CA3AF", "color": "#6B7280", "fontSize": "14px", "display": "flex", "alignItems": "center", "justifyContent": "center"}, text="차트 · 도식 자리")
        columns = [number_of(one.get("w")) / EMU for one in table.iter(qn("a:gridCol"))]
        options = table.find(qn("a:tblPr"))
        has_head = options is not None and options.get("firstRow") in ("1", "true")
        has_style = options is not None and options.find(qn("a:tableStyleId")) is not None
        made = []
        for index, row in enumerate(table.iter(qn("a:tr"))):
            cells = []
            for cell in row.findall(qn("a:tc")):
                if cell.get("hMerge") in ("1", "true") or cell.get("vMerge") in ("1", "true"):
                    continue
                own = cell.find(qn("a:tcPr"))
                paint = self.fill(own, reader, owner.part)
                is_head = has_head and index == 0
                if paint is None:                           # 표 스타일을 다 풀지 않고 기본 모양(머리 줄만 진하게)으로
                    paint = {"backgroundColor": "#" + reader.names.get("accent1", "4472C4") if is_head and has_style else ""}, None
                shown = {**paint[0], "verticalAlign": {"ctr": "middle", "b": "bottom"}.get(own.get("anchor") if own is not None else "", "top"), "padding": "3.6px 7.2px"}
                for name, css in [("a:lnL", "borderLeft"), ("a:lnR", "borderRight"), ("a:lnT", "borderTop"), ("a:lnB", "borderBottom")]:
                    edge = own.find(qn(name)) if own is not None else None
                    fill = edge.find(qn("a:solidFill")) if edge is not None else None
                    if fill is not None and len(fill) > 0:
                        shown[css] = f'{px(max(number_of(edge.get("w"), 12700) / EMU, 0.4))} solid {_css(reader, fill[0]) or "#000000"}'
                    elif edge is None:
                        shown[css] = "0.75px solid #D1D5DB" if has_style else ""
                body = cell.find(qn("a:txBody"))
                rows:list = []
                if body is not None:
                    inner = self.text(body, [], None, {}, reader, letter="#FFFFFF" if is_head and has_style and paint[0].get("backgroundColor") else "")
                    rows = inner.get("nodes", [])
                self.count += 1
                cells.append(node("td", shown, nodes=rows, colSpan=int(number_of(cell.get("gridSpan"), 1)), rowSpan=int(number_of(cell.get("rowSpan"), 1))))
            made.append(node("tr", {"height": px(number_of(row.get("h")) / EMU)}, nodes=cells))
        return node("table", {**box, "width": px(sum(columns)), "height": "", "whiteSpace": "pre-wrap"}, nodes=[*[node("col", {"width": px(one)}) for one in columns], *made])


#----------------------------------------------------------------------
# 파워포인트 파일 → 장들
# -in : data = .pptx 내용 (압축 검사는 form_look.py 가 먼저 함)
# -out: ([Sheet, …], 길어서 앞부분만인지)
#----------------------------------------------------------------------
def draw_pptx(data:bytes)->tuple[list, bool]:
    slides = _Slides(data)
    width, height = slides.show.slide_width / EMU, slides.show.slide_height / EMU
    sheets = []
    for index, slide in enumerate(slides.show.slides):
        if index >= MAX_SHEETS or slides.is_cut:
            slides.is_cut = True
            break
        layout, master = slide.slide_layout, slide.slide_layout.slide_master
        reader = ColorReader(slide)
        sheet = Sheet(width=width, height=height, is_fixed=True, style={"wordBreak": "keep-all"})       # [bong][2027-01-01] 파워포인트는 한글 낱말 중간에서 줄을 바꾸지 않음 (DA-010 FR-028)
        slides.background(slide, reader, sheet)
        shows_layout = slide._element.get("showMasterSp") not in ("0", "false")
        if shows_layout and layout._element.get("showMasterSp") not in ("0", "false"):
            sheet.nodes += slides.shapes(master.shapes, slide, master, reader, (0, 0, 1, 1), is_frame=True)
        if shows_layout:
            sheet.nodes += slides.shapes(layout.shapes, slide, layout, reader, (0, 0, 1, 1), is_frame=True)
        sheet.nodes += slides.shapes(slide.shapes, slide, slide, reader, (0, 0, 1, 1))
        sheets.append(sheet)
    return sheets, slides.is_cut
