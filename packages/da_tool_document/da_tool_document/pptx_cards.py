#----------------------------------------------------------------------
# 파워포인트 한 장의 부품 — 카드 · 숫자 타일 · 절차도 · 조직도 (DA-009 US12)
# - 함수마다 먼저 '들어가는지' 재 보고, 들어가면 그리는 함수를 돌려줌 (안 들어가면 None => 부르는 쪽이 다른 모양을 씀)
# - 글은 카드 도형 안에 넣음 => 받은 사람이 카드를 옮기면 글도 함께 따라감
#
# 호출 예시
# lead, items, tail = read_items(rows)
# draw = plan_cards(items, Box(48, 104, 864, 380), prefers_columns=True)
# if draw is not None:
#     draw(slide)
#----------------------------------------------------------------------
import copy
import math
import re
from dataclasses import dataclass, field, replace

from pptx.enum.shapes import MSO_CONNECTOR                  # pip install python-pptx
from pptx.oxml.ns import qn
from pptx.util import Pt

from .check_marks import CHECK_TEXT         # [bong][2027-01-01] 네 형식이 같은 규칙으로 (DA-046)
from .diagram import Diagram, boxes_per_row
from .md_blocks import parse_markdown
from .pptx_extras import Chart, find_extras
from .pptx_icons import draw_icon, pick_icon
from .pptx_shapes import DECORATION, Box, Para, Run, add_box, color_xml, paint, text_height, write_text

__all__ = ["Item", "plan_callout", "plan_cards", "plan_flow", "plan_strip", "plan_tree", "read_items", "styled_runs", "summarize_chart", "draw_tiles", "has_tiles", "TILE_HEIGHT"]

#----------------------------------------------------------------------
# 전역 변수들 선언 (길이는 pt)
#----------------------------------------------------------------------
SIZES = [(22, 18), (20, 16), (18, 15), (17, 14), (16, 13), (14, 12)]             # (제목, 설명) 글자 => 들어가는 가장 큰 것
STRIP_SIZES = [(17, 14), (16, 13), (14, 12)]
COLORS = ["accent1", "accent2", "accent3", "accent4"]                  # 카드마다 돌아가며 쓰는 색
SOFT = "6B7280"                               # 덜 중요한 글
WARN = "C2410C"                               # [확인 필요] => 받은 사람이 고칠 곳을 바로 찾게
CARD, CARD_LINE = "FFFFFF", ("E3E8F0", 0.75)
GAP = 14
MAX_CARDS = 8
MAX_LEAD_CHARS = 110
MAX_HEAD_CHARS = 24
TILE_HEIGHT = 66
CHEVRON_DEPTH = 13
NUMBER_TEXT = re.compile(r"((?:약 )?[+\-−]?\d[\d,.]*\s?(?:%p|%|억\s?원|백만\s?원|천만\s?원|만\s?원|천\s?원|원|배|건|명|개월))(?=$|[^가-힣]|(?:으로|에서|까지|부터|보다|이상|이하|이내|마다|이|을|를|은|는|의|에|로|임|와|과|가|도|씩))")
HEAD_TEXT = re.compile(r"^(.{1,18}?)\s*(?::\s+|：\s*| [–—-] )(\S.*)$")
COUNTABLE = re.compile(r"^(?:[₩$€]|원|천원|만원|십만원|백만원|천만원|억|억원|조원|달러|건|명|개|대|회|시간|분|일|매|장|부|곳|톤|kg|km|권|팀|호|세트)$")          # 더해도 뜻이 있는 단위
TITLE_UNIT = re.compile(r"단위\s*[:：]?\s*([^)\]]+)")
YEAR_NAME = re.compile(r"^\s*((?:19|20)\d{2})\s*년?(?:\s*\(?[가-힣]{1,3}\)?)?$")               # [bong][2027-01-01] '2026' · '2026년(전망)' (US18)
TIME_NAME = re.compile(r"^\s*(?:\d+\s*(?:월|분기|년|주|주차|일|차)|\d{4}|(?:상|하)반기|Q\d)")


# 카드 하나에 들어갈 글
@dataclass
class Item:
    head:str = ""                             # 굵게 보일 제목 ('' 이면 없음)
    runs:list = field(default_factory=list)   # 설명 [('글', 굵게), …]
    notes:list = field(default_factory=list)  # 아래에 딸린 줄 [_Row, …]
    marker:str = ""                           # '1.' 처럼 적은 번호 ('' 이면 아이콘)

    def text(self)->str:
        return "".join(text for text, _ in self.runs) + " " + " ".join(text for row in self.notes for text, _ in row.runs)

    def has_body(self)->bool:
        return self.text().strip() != ""


#######################################################################################################
# 글 나누기
#######################################################################################################
# '**상담**: 요구를 듣는다' → 제목 '상담' 과 설명
def _split_head(runs:list)->tuple[str, list]:
    plain = "".join(text for text, _ in runs)
    if len(runs) > 0 and runs[0][1] and len(runs[0][0]) <= MAX_HEAD_CHARS:             # 굵게 쓴 첫 낱말
        rest = "".join(text for text, _ in runs[1:])
        is_split = rest == "" or runs[0][0].rstrip()[-1:] in [":", "："] or re.match(r"\s*(?:[:：]|[–—-] )", rest) is not None
        if is_split:
            left = [(re.sub(r"^\s*(?:[:：]|[–—-] )?\s*", "", runs[1][0]), runs[1][1])] + runs[2:] if len(runs) > 1 else []
            return runs[0][0].strip().rstrip(":：").strip(), [run for run in left if run[0] != ""]
    matched = HEAD_TEXT.match(plain)
    if matched is not None and len(runs) == 1:
        return matched.group(1).strip(), [(matched.group(2), False)]
    return "", runs


#----------------------------------------------------------------------
# 글 묶음 → 핵심 문장 · 카드들 · 맺는 말
# -in : rows = [_Row, …]
# -out: (lead:_Row | None, items:list[Item], tail:list[_Row]). 차례를 바꾸지 않고는 나눌 수 없으면 None
#----------------------------------------------------------------------
def read_items(rows:list):
    lead, items, tail = None, [], []
    in_group = False                                        # '### 작은 제목' 아래인지
    base = min((row.level for row in rows if row.level >= 0), default=0)
    for row in rows:
        plain = "".join(text for text, _ in row.runs).strip()
        if plain == "":
            continue
        if row.is_heading:
            if len(tail) > 0:
                return None
            items.append(Item(head=plain))
            in_group = True
        elif in_group:
            items[-1].notes.append(row)
        elif row.level < 0:
            if lead is None and len(items) == 0 and len(tail) == 0 and len(plain) <= MAX_LEAD_CHARS:
                lead = row
            else:
                tail.append(row)
        elif len(tail) > 0:
            return None
        elif row.marker != "" and row.level == base or len(items) == 0:
            head, runs = _split_head(row.runs)
            items.append(Item(head=head, runs=runs, marker="" if row.marker == "•" else row.marker))
        else:
            items[-1].notes.append(row)
    if len(items) == 0 and len(tail) > 0:                   # 문단만 이어진 장
        items, tail = [Item(runs=row.runs) for row in tail], []
    return lead, items, tail


#----------------------------------------------------------------------
# 글 조각마다 모양 정하기 => 굵은 말 · 숫자는 강조색, [확인 필요] 는 주황 기울임
# -in : runs = [('3월 매출은 ', False), ('1,500만원', True)]
#----------------------------------------------------------------------
def styled_runs(runs:list, size:float, color:str, accent:str, is_italic:bool=False)->list[Run]:
    result:list = []
    for text, is_bold in runs:
        for part in CHECK_TEXT.split(text):
            if CHECK_TEXT.fullmatch(part) is not None:
                result.append(Run(part, size, WARN, is_bold=True, is_italic=True))
                continue
            for piece in NUMBER_TEXT.split(part):
                is_number = NUMBER_TEXT.fullmatch(piece) is not None
                if piece != "":
                    result.append(Run(piece, size, accent if is_number or is_bold else color, is_bold=is_bold or is_number, is_italic=is_italic))
    return result


# 카드 하나의 글
def _item_paras(item:Item, head_size:float, body_size:float, accent:str, align:str="l")->list[Para]:
    paras:list = []
    if item.head != "":
        check = CHECK_TEXT.search(item.head) is not None
        paras.append(Para([Run(item.head, head_size, WARN if check else "tx2", is_bold=True)], after=3, align=align))
    if len(item.runs) > 0:
        is_only = item.head == ""
        size = body_size + 2 if is_only and len(item.notes) > 0 else body_size + 1 if is_only else body_size
        paras.append(Para(styled_runs(item.runs, size=size, color="tx1", accent=accent), after=4, align=align))
    for row in item.notes:
        head, runs = _split_head(row.runs)
        pieces = ([Run(head + (": " if len(runs) > 0 else ""), body_size, "tx1", is_bold=True)] if head != "" else []) + styled_runs(runs, size=body_size, color="374151", accent=accent)
        if row.marker not in ["", "•"]:
            pieces.insert(0, Run(row.marker + " ", body_size, accent, is_bold=True))
        has_bullet = row.marker == "•" and align == "l"
        paras.append(Para(pieces, after=4, align=align, has_bullet=has_bullet, indent=14 if has_bullet else 0))
    return paras


#######################################################################################################
# 카드
#######################################################################################################
# 동그라미 안의 아이콘이나 번호
def _draw_badge(slide, item_marker:str, icon:str, left:float, top:float, size:float, accent:str):
    circle = add_box(slide, "ellipse", Box(left, top, size, size), fill=(accent + "+25", accent, 45), name=f"{DECORATION}동그라미")
    if item_marker != "":
        circle.name = f"번호 {item_marker}"
        write_text(circle, [Para([Run(item_marker.rstrip("."), size * 0.42, "FFFFFF", is_bold=True)], align="ctr")], anchor="ctr")
        return
    inner = size * 0.54
    draw_icon(slide, icon, left=left + (size - inner) / 2, top=top + (size - inner) / 2, size=inner, color="FFFFFF")


# 카드마다 아이콘 이름 정하기
def _icons_of(items:list, used:set | None=None)->list[str]:
    used = set(used or [])
    names:list = []
    for item in items:
        name = pick_icon([item.head, item.text()], used=used)
        used.add(name)
        names.append(name)
    return names


#----------------------------------------------------------------------
# 카드들의 자리와 안쪽 여백
# -in : kind = 'columns'(나란히 세움) · 'rows'(위에서 아래로) · 'grid'(두 줄로)
# -out: ([Box, …], margins)
#----------------------------------------------------------------------
def _places(kind:str, count:int, box:Box, is_narrow:bool=False)->tuple[list, tuple]:
    if kind == "columns":
        width = (box.width - GAP * (count - 1)) / count
        return [Box(box.left + index * (width + GAP), box.top, width, box.height) for index in range(count)], (20, 86, 16, 14)
    columns = 2 if kind == "grid" else 1
    lines = math.ceil(count / columns)
    height = min((box.height - GAP * (lines - 1)) / lines, 200 if count == 1 or box.width < 500 or is_narrow else 190 if columns == 1 and count == 2 else 150 if columns == 2 else 118)          # [bong][2027-01-01] 둘뿐이면 아래가 덜 비게 (US18)
    width = (box.width - GAP * (columns - 1)) / columns
    spare = box.height - height * lines - GAP * (lines - 1)
    first = box.top + (spare * 0.3 if count == 1 else 0)
    gap = GAP + min(spare / max(lines - 1, 1), 10) if lines > 1 else 0
    places = []
    for index in range(count):
        is_last_alone = index == count - 1 and count % columns == 1 and columns == 2
        places.append(Box(box.left + (index % columns) * (width + GAP), first + (index // columns) * (height + gap), box.width if is_last_alone else width, height))
    return places, ((82, 8, 20, 8) if width > 340 and not is_narrow else (56, 6, 10, 6))


#----------------------------------------------------------------------
# 카드 여러 장
# -in : items = [Item, …], box = 쓸 수 있는 자리
# -option : prefers_columns = 둘 다 맞으면 나란히 세운 모양으로 (default=False) => 장마다 번갈아 단조롭지 않게
# -option : is_narrow = 차트 옆처럼 한 줄로 쌓고 작은 아이콘을 씀 (default=False)
# -out: 그리는 함수 (들어가지 않으면 None)
#----------------------------------------------------------------------
def plan_cards(items:list, box:Box, prefers_columns:bool=False, used:set | None=None, is_narrow:bool=False):
    count = len(items)
    if not 1 <= count <= MAX_CARDS or box.height < 60:
        return None
    has_bodies = all(item.head != "" and item.has_body() for item in items)
    is_wide = box.width > 500 and not is_narrow
    kinds = ["rows"]
    if is_wide and count >= 5:
        kinds = ["grid", "rows"]
    elif is_wide and 2 <= count <= 4 and has_bodies:
        kinds = ["columns", "rows"] if prefers_columns else ["rows", "columns"]
    elif is_wide and count == 4:
        kinds = ["grid", "rows"]

    if (box.width - GAP * (count - 1)) / count < 190 and "rows" in kinds:                  # [bong][2027-01-01] 좁은 양식에서 세운 카드의 글이 잘게 꺾이지 않게 (DA-009 US13)
        kinds = [kind for kind in kinds if kind != "columns"]
    is_statement = count == 1 and items[0].head == "" and len(items[0].notes) == 0             # 한 문장뿐인 장은 크게
    for head_size, body_size in ([(28, 27), (25, 24)] if is_statement and is_wide else []) + SIZES:
        for kind in kinds:
            places, margins = _places(kind=kind, count=count, box=box, is_narrow=is_narrow)
            texts = [_item_paras(item, head_size=head_size, body_size=body_size, accent=COLORS[index % len(COLORS)] if is_wide else "accent1") for index, item in enumerate(items)]
            needs = [text_height(paras, place.width - margins[0] - margins[2]) + margins[1] + margins[3] for paras, place in zip(texts, places)]
            if any(need > place.height for need, place in zip(needs, places)):
                continue
            if kind == "columns":
                most = max(needs)
                if most < box.height * 0.6 and "rows" in kinds and prefers_columns and kinds[0] == "columns":
                    continue                                # 세운 카드가 반 넘게 비면 가로 카드로
                for place in places:
                    place.height = min(max(most + 16, box.height * 0.8), box.height)
            return _card_drawer(items=items, places=places, margins=margins, texts=texts, kind=kind, icons=_icons_of(items, used), is_wide=is_wide)
    return None


# 잰 카드를 그리는 함수 만들기
def _card_drawer(items:list, places:list, margins:tuple, texts:list, kind:str, icons:list, is_wide:bool):
    def draw(slide):
        for index, (item, place) in enumerate(zip(items, places)):
            accent = COLORS[index % len(COLORS)] if is_wide else "accent1"
            card = add_box(slide, "roundRect", place, fill=CARD, name=f"카드 {index + 1}", line=CARD_LINE, has_shadow=True)
            write_text(card, texts[index], margins=margins, anchor="t" if kind == "columns" else "ctr")
            if kind == "columns":
                add_box(slide, "rect", Box(place.left + 20, place.top, 44, 4), fill=accent, name=f"{DECORATION}강조선")
                _draw_badge(slide, item.marker, icons[index], left=place.left + 20, top=place.top + 22, size=50, accent=accent)
                continue
            size = 46 if margins[0] > 60 else 32
            add_box(slide, "rect", Box(place.left, place.top + 10, 4, place.height - 20), fill=accent, name=f"{DECORATION}강조선")
            _draw_badge(slide, item.marker, icons[index], left=place.left + (margins[0] - size) / 2 + 1, top=place.top + (place.height - size) / 2, size=size, accent=accent)
    return draw


#----------------------------------------------------------------------
# 차트 · 표 · 도식 아래의 낮은 카드들
# -out: (높이, 그리는 함수(slide, top)) (들어가지 않으면 None)
#----------------------------------------------------------------------
def plan_strip(items:list, left:float, width:float, most:float):
    count = len(items)
    if not 1 <= count <= MAX_CARDS:
        return None
    per_row = boxes_per_row(count=count, most=4)
    card_width = (width - GAP * (per_row - 1)) / per_row
    margins = (18, 10, 12, 10)
    for head_size, body_size in STRIP_SIZES:
        texts = [_item_paras(item, head_size=head_size, body_size=body_size, accent="accent1") for item in items]
        for item, paras in zip(items, texts):
            if item.marker != "":
                paras[0].runs.insert(0, Run(item.marker + " ", paras[0].runs[0].size, "accent1", is_bold=True))
        needs = [text_height(paras, card_width - margins[0] - margins[2]) + margins[1] + margins[3] for paras in texts]
        heights = [max(needs[start:start + per_row]) for start in range(0, count, per_row)]
        total = sum(heights) + GAP * (len(heights) - 1)
        if total <= most:
            break
    else:
        return None

    def draw(slide, top:float):
        for index, paras in enumerate(texts):
            line, column = divmod(index, per_row)
            place = Box(left + column * (card_width + GAP), top + sum(heights[:line]) + GAP * line, card_width, heights[line])
            card = add_box(slide, "roundRect", place, fill="bg2", name=f"설명 {index + 1}", round_size=5)
            write_text(card, paras, margins=margins, anchor="ctr")
            add_box(slide, "rect", Box(place.left, place.top + 8, 3.5, place.height - 16), fill=COLORS[index % len(COLORS)], name=f"{DECORATION}강조선")
    return total, draw


# 맺는 말 => 옅은 띠에 기울임 글로 -out: plan_strip 과 같음
def plan_callout(rows:list, left:float, width:float, most:float):
    for size in [16, 14, 13, 12]:
        paras = [Para(styled_runs(row.runs, size=size, color="tx2", accent="accent1", is_italic=True), after=3) for row in rows]
        height = text_height(paras, width - 72) + 20
        if height <= most:
            break
    else:
        return None
    height = max(height, 42)

    def draw(slide, top:float):
        band = add_box(slide, "roundRect", Box(left, top, width, height), fill=("accent1@14", "accent2@10", 0), name="맺는 말", round_size=6)
        write_text(band, paras, margins=(54, 8, 18, 8), anchor="ctr")
        draw_icon(slide, "bulb", left=left + 18, top=top + (height - 22) / 2, size=22, color="accent1")
    return height, draw


#######################################################################################################
# 차트에서 계산한 숫자
#######################################################################################################
def _show_number(value:float, unit:str, decimals:int)->str:
    text = f"{value:,.{decimals}f}"
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return f"{unit}{text}" if unit in ["₩", "$", "€"] else f"{text}{unit}"


#----------------------------------------------------------------------
# 차트의 표에서 합계 · 평균 · 최고 · 처음과 마지막의 차이를 계산 => 모델이 아니라 프로그램이 셈
# - 숫자 칸이 하나일 때만. 더해도 뜻이 없는 값(% · 점)은 합계를 내지 않고, 빈칸이 있으면 합계 · 평균을 내지 않음
# -in : chart = Chart (pptx_extras.py)
# -out: [(아이콘, '합계', '3,600만원', '1월 ~ 3월'), …] (낼 수 없으면 [])
#----------------------------------------------------------------------
def summarize_chart(chart)->list[tuple]:
    if len(chart.series) == 1 and len(chart.categories) == 2:
        return _compare_years(chart)                        # [bong][2027-01-01] DA-009 US18
    if len(chart.series) != 1 or len(chart.categories) < 3:
        return []
    one = chart.series[0]
    names = [name.strip() for name in chart.categories]
    if any(re.fullmatch(r"(?:합계|총계|계|소계|평균|전체|누계).*", name) is not None for name in names):
        return []                                           # 이미 합계가 섞인 표
    unit = one.unit.strip()
    found = TITLE_UNIT.search(chart.title) or TITLE_UNIT.search(one.name)
    if unit == "" and found is not None:
        unit = found.group(1).strip()
    known = [(name, value) for name, value in zip(names, one.values) if value is not None]
    if len(known) < 3:
        return []
    is_full = len(known) == len(names)
    values = [value for _, value in known]
    is_time = all(TIME_NAME.match(name) is not None for name in names)
    span = f"{names[0]} ~ {names[-1]}" if is_time else f"{len(names)}개 항목"
    can_add = is_full and COUNTABLE.match(unit.replace(" ", "")) is not None and min(values) >= 0
    best_name, best = max(known, key=lambda pair: pair[1])
    tiles:list = []
    # [bong][2027-01-01] 해마다의 값 => 합계 · 평균보다 얼마나 늘었는지가 뜻이 있음 (DA-009 US18)
    years = [YEAR_NAME.match(name) for name in names]
    if is_full and None not in years and min(values) > 0 and unit not in ["%", "%p"]:
        ends = copy.copy(chart)
        ends.categories = [names[0], names[-1]]
        ends.series = [replace(one, values=[values[0], values[-1]])]
        grown = [tile for tile in _compare_years(ends) if tile[1] != "배수"]
        if len(grown) > 0:
            return ([("medal", "최고", _show_number(best, unit, one.decimals), best_name)] if values.count(best) == 1 else []) + grown
    if can_add:
        tiles.append(("calculator", "합계", _show_number(sum(values), unit, one.decimals), span))
    if is_full and chart.kind != "원":
        tiles.append(("chart", "평균", _show_number(sum(values) / len(values), unit, max(one.decimals, 1)), span))
    if values.count(best) == 1:
        tiles.append(("medal", "최고", _show_number(best, unit, one.decimals), best_name))
    if is_time and is_full and values[0] > 0 and unit != "%" and min(values) >= 0:
        change = (values[-1] / values[0] - 1) * 100
        sign = "+" if change > 0 else ""
        tiles.append(("trend", "증감", f"{sign}{_show_number(change, '%', 1)}", f"{names[0]} 대비 {names[-1]}"))
    elif can_add and sum(values) > 0 and values.count(best) == 1:
        tiles.append(("target", "최고 비중", _show_number(best / sum(values) * 100, "%", 1), best_name))
    return tiles if len(tiles) >= 2 else []


#----------------------------------------------------------------------
# [bong][2027-01-01] 두 해만 견주는 차트 → 늘어난 비율 · 배수 · 해마다 평균 (DA-009 US18)
# => '2021년 · 2026년' 처럼 해의 이름일 때만. 두 달 · 두 지점에는 내지 않음
# -out: summarize_chart 와 같음
#----------------------------------------------------------------------
def _compare_years(chart)->list[tuple]:
    years = [YEAR_NAME.match(name.strip()) for name in chart.categories]
    first, last = chart.series[0].values
    if None in years or first is None or last is None or first <= 0 or last <= 0 or chart.series[0].unit.strip() in ["%", "%p"]:
        return []
    gap = int(years[1].group(1)) - int(years[0].group(1))
    if gap < 1:
        return []
    about = f"{chart.categories[0].strip()} 대비 {chart.categories[1].strip()}"
    change = (last / first - 1) * 100
    tiles = [("trend", "증감", f'{"+" if change > 0 else ""}{_show_number(change, "%", 1)}', about), ("chart", "배수", _show_number(last / first, "배", 1), about)]
    if gap >= 2:
        yearly = ((last / first) ** (1 / gap) - 1) * 100
        tiles.append(("calendar", "연평균 성장", f'{"+" if yearly > 0 else ""}{_show_number(yearly, "%", 1)}', f"{gap}년 동안"))
    return tiles


# 글에 숫자 타일이 나올 차트가 있는지 => 승인 화면에 알리려고
def has_tiles(text:str)->bool:
    return any(len(summarize_chart(block)) > 0 for block in find_extras(parse_markdown(text=text)) if isinstance(block, Chart))


# 숫자 타일 한 줄 (높이 TILE_HEIGHT)
def draw_tiles(slide, tiles:list, left:float, top:float, width:float):
    tile_width = (width - GAP * (len(tiles) - 1)) / len(tiles)
    room = tile_width - 66
    sizes = [next((one for one in [22, 19, 17, 15] if (len(tile[2]) <= 11 or one <= 17) and text_height([Para([Run(tile[2], one, is_bold=True)])], room) <= one * 1.5), 13) for tile in tiles]
    size = min(sizes) if min(sizes) < 17 or tile_width < 200 else 0             # [bong][2027-01-01] 좁은 타일에서도 한 줄로, 크기는 모두 같게
    for index, (icon, label, value, about) in enumerate(tiles):
        accent = COLORS[index % len(COLORS)]
        place = Box(left + index * (tile_width + GAP), top, tile_width, TILE_HEIGHT)
        card = add_box(slide, "roundRect", place, fill=CARD, name=f"계산: {label}", line=CARD_LINE, has_shadow=True)
        is_long = text_height([Para([Run(f"{label}  {about}", 12)])], room) > 18                # 좁으면 기간 · 이름을 뺌 (차트에 보임)
        about = "" if is_long else about
        write_text(card, [Para([Run(label, 12, "tx1", is_bold=True), Run(f"  {about}", 11, SOFT, is_italic=True)]), Para([Run(value, size if size > 0 else sizes[index], accent, is_bold=True)])],
                   margins=(60, 4, 6, 4), anchor="ctr")
        _draw_badge(slide, "", icon, left=place.left + 13, top=top + (TILE_HEIGHT - 36) / 2, size=36, accent=accent)


#######################################################################################################
# 절차도 · 조직도
#######################################################################################################
# (이름 글자, 설명 글자, 해 볼 아이콘 크기들) => 글자를 조금 줄이더라도 아이콘을 먼저 살림
ICON_FIRST = [(20, 16, [56, 42]), (18, 15, [56, 42]), (17, 14, [56, 42]), (16, 13, [42, 36])] + [(name, note, [0]) for name, note in [(20, 16), (18, 15), (17, 14), (16, 13), (14, 12), (12, 11)]]


# 상자의 설명 글 => 한 줄이면 가운데, 여러 줄이면 글머리로
def _note_paras(box, size:float)->list[Para]:
    is_list = len(box.notes) > 1
    paras:list = []
    for note in box.notes:
        runs = styled_runs([(note, False)], size=size, color="374151", accent="accent1")
        paras.append(Para(runs, after=4, align="l" if is_list else "ctr", has_bullet=is_list, indent=12 if is_list else 0))
    return paras


def _box_icons(boxes:list)->list[str]:
    return _icons_of([Item(head=box.text, runs=[(note, False) for note in box.notes]) for box in boxes])


#----------------------------------------------------------------------
# 절차도 => 이어지는 화살 띠 + 그 아래의 설명 카드
# -out: (높이, 그리는 함수(slide, top)) (들어가지 않으면 None)
#----------------------------------------------------------------------
def plan_flow(diagram:Diagram, left:float, width:float, most:float):
    boxes = diagram.boxes
    per_row = len(boxes) if len(boxes) <= 5 else boxes_per_row(count=len(boxes), most=4)
    lines = math.ceil(len(boxes) / per_row)
    cell = width / per_row
    line_gap = 20
    room = (most - line_gap * (lines - 1)) / lines
    has_notes = any(len(box.notes) > 0 for box in boxes)
    name_margins = (CHEVRON_DEPTH + 32, 3, CHEVRON_DEPTH + 2, 3)
    for name_size, note_size, icon_sizes in ICON_FIRST:
        names = [[Para([Run(box.text, name_size, "FFFFFF", is_bold=True)], align="ctr")] for box in boxes]
        band = max(max(text_height(paras, cell - name_margins[0] - name_margins[2]) for paras in names) + 10, 46)
        notes = [_note_paras(box, size=note_size) for box in boxes]
        text_most = max((text_height(paras, cell - 38) for paras in notes if len(paras) > 0), default=0)
        for icon_size in icon_sizes:
            card = (16 + icon_size + 10 if icon_size > 0 else 10) + (text_most + 14 if has_notes else 6)
            card = card if has_notes or icon_size > 0 else 0
            if band + 10 + card <= room:
                break
        else:
            continue
        break
    else:
        return None
    card = min(max(card + 14, 168 if lines == 1 and has_notes else 0), room - band - 10) if card > 0 else 0
    total = (band + (10 + card if card > 0 else 0)) * lines + line_gap * (lines - 1)
    icons = _box_icons(boxes)

    def draw(slide, top:float):
        for index, box in enumerate(boxes):
            line, column = divmod(index, per_row)
            x, y = left + column * cell, top + line * (total + line_gap) / lines
            # 1) 화살 띠 => 뒤로 갈수록 짙게
            darker = round(index * 40 / max(len(boxes) - 1, 1))
            fill = (f"accent1-{darker}" if darker > 0 else "accent1+12", f"accent1-{min(darker + 14, 60)}", 0)
            arrow = add_box(slide, "homePlate" if index == 0 else "chevron", Box(x, y, cell, band), fill=fill, name=f"도식: {box.text[:30]}", depth=CHEVRON_DEPTH)
            write_text(arrow, names[index], margins=name_margins if index > 0 else (38, 3, CHEVRON_DEPTH, 3), anchor="ctr")
            number = add_box(slide, "ellipse", Box(x + (CHEVRON_DEPTH + 7 if index > 0 else 10), y + (band - 24) / 2, 24, 24), fill="FFFFFF", name=f"{DECORATION}번호")
            write_text(number, [Para([Run(str(index + 1), 12, "accent1-25", is_bold=True)], align="ctr")], anchor="ctr")
            # 2) 설명 카드
            if card <= 0:
                continue
            place = Box(x + 4, y + band + 10, cell - 14, card)
            shape = add_box(slide, "roundRect", place, fill=CARD, name=f"도식 설명: {box.text[:30]}", line=CARD_LINE, has_shadow=True)
            if icon_size > 0:
                spot = Box(place.left + (place.width - icon_size) / 2, place.top + 16, icon_size, icon_size)
                add_box(slide, "ellipse", spot, fill="accent1+85", name=f"{DECORATION}동그라미")
                draw_icon(slide, icons[index], left=spot.left + icon_size * 0.23, top=spot.top + icon_size * 0.23, size=icon_size * 0.54, color="accent1-25")
            if len(notes[index]) > 0:
                write_text(shape, notes[index], margins=(12, 26 + icon_size if icon_size > 0 else 10, 12, 8), anchor="t")
    return total, draw


#----------------------------------------------------------------------
# 조직도 => 짙은 맨 위 카드 + 이어진 아래 카드들
# -out: (높이, 그리는 함수(slide, top)) (들어가지 않으면 None)
#----------------------------------------------------------------------
def plan_tree(diagram:Diagram, left:float, width:float, most:float):
    boxes = diagram.boxes
    per_row = len(boxes) if len(boxes) <= 5 else boxes_per_row(count=len(boxes), most=4)
    lines = math.ceil(len(boxes) / per_row)
    card_width = min((width - GAP * (per_row - 1)) / per_row, 300)
    root_width = 320
    branch = 38                                             # 잇는 선의 자리
    for name_size, note_size, icon_sizes in ICON_FIRST:
        root_paras = [Para([Run(diagram.root.text, name_size + 2, "FFFFFF", is_bold=True)], after=2)]
        root_paras += [Para([Run(note, max(note_size - 1, 11), "FFFFFF")], after=1) for note in diagram.root.notes]
        root_height = max(text_height(root_paras, root_width - 90) + 14, 62)
        texts = [[Para([Run(box.text, name_size, "tx2", is_bold=True)], after=5, align="ctr")] + _note_paras(box, size=note_size) for box in boxes]
        room = (most - root_height - branch - GAP * (lines - 1)) / lines
        text_most = max(text_height(paras, card_width - 32) for paras in texts)
        icon_size = next((size for size in icon_sizes if (size + 28 if size > 0 else 14) + text_most + 12 <= room), -1)
        if icon_size >= 0:
            break
    else:
        return None
    needed = (icon_size + 28 if icon_size > 0 else 14) + text_most + 12
    has_notes = any(len(box.notes) > 0 for box in boxes)
    card = min(max(needed + 12, 190 if lines == 1 and has_notes else 0), room)
    total = root_height + branch + card * lines + GAP * (lines - 1)
    icons = _box_icons(boxes)

    def draw(slide, top:float):
        place = Box(left + (width - root_width) / 2, top, root_width, root_height)
        root = add_box(slide, "roundRect", place, fill=("tx2+12", "tx2", 45), name=f"도식: {diagram.root.text[:30]}", has_shadow=True)
        write_text(root, root_paras, margins=(74, 6, 14, 6), anchor="ctr")
        add_box(slide, "ellipse", Box(place.left + 18, top + (root_height - 42) / 2, 42, 42), fill="FFFFFF@18", name=f"{DECORATION}동그라미")
        draw_icon(slide, "building" if "building" not in icons else "org", left=place.left + 28, top=top + (root_height - 22) / 2, size=22, color="FFFFFF")
        for index, box in enumerate(boxes):
            line, column = divmod(index, per_row)
            in_line = min(per_row, len(boxes) - line * per_row)
            start = left + (width - card_width * in_line - GAP * (in_line - 1)) / 2
            spot = Box(start + column * (card_width + GAP), top + root_height + branch + line * (card + GAP), card_width, card)
            accent = COLORS[index % len(COLORS)]
            shape = add_box(slide, "roundRect", spot, fill=CARD, name=f"도식: {box.text[:30]}", line=CARD_LINE, has_shadow=True)
            write_text(shape, texts[index], margins=(16, icon_size + 28 if icon_size > 0 else 14, 16, 8), anchor="t")
            add_box(slide, "rect", Box(spot.left + 8, spot.top, spot.width - 16, 4), fill=accent, name=f"{DECORATION}강조선")
            if icon_size > 0:
                _draw_badge(slide, "", icons[index], left=spot.left + (spot.width - icon_size) / 2, top=spot.top + 18, size=icon_size, accent=accent)
            if line == 0:                                   # 맨 위 카드의 아래쪽(2) → 이 카드의 위쪽(0)
                link = slide.shapes.add_connector(MSO_CONNECTOR.ELBOW, 0, 0, 0, 0)
                link.begin_connect(root, 2)
                link.end_connect(shape, 0)
                link.name = f"{DECORATION}잇는 선"
                link._element.remove(link._element.find(qn("p:style")))
                link.line.width = Pt(1.75)
                paint(link._element.spPr, fill=None, line=("94A3B8", 1.75))
    return total, draw
