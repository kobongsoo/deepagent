#----------------------------------------------------------------------
# Markdown 글 → 파워포인트 파일 (.pptx) (DA-009 v4)
# - 설치 : uv pip install --python .venv/bin/python python-pptx
# - 첫 큰 제목은 표지, 그다음 단계의 제목 하나가 슬라이드 한 장. 더 깊은 제목은 슬라이드 안의 굵은 줄
# - 한 장에 넘치면 글자를 줄여 보고, 그래도 넘치면 '제목 (2)' 로 이어 감 => 승인 화면에서 본 글이 빠지거나 화면 밖으로 나가지 않게
# - '[차트: 막대] 제목' + 표는 고칠 수 있는 차트로, '![설명](파일이름)' 은 그림으로 (US7 · US8, 읽기는 pptx_extras.py)
# - 양식 파일을 받으면 그 표지 · 본문 장을 복사해 내용만 새로 씀 (US9, 고르기 · 복사는 pptx_design.py)
# - 한 줄짜리 항목이 이어지면(교육명 · 일시 · 장소 …) 한 장의 표로 모음 => 한 줄뿐인 슬라이드가 줄줄이 생기지 않게
#
# 호출 예시
# data = markdown_to_pptx(text="# 신입사원 교육\n2026-12-31\n\n## 교육 내용\n- 문서 등록\n- 검색")
#----------------------------------------------------------------------
import copy
import datetime
import functools
import io
import math
import re
import unicodedata
from dataclasses import dataclass, field

from lxml import etree
from pptx import Presentation                       # pip install python-pptx
from pptx.chart.data import CategoryChartData
from pptx.dml.color import RGBColor
from pptx.enum.chart import XL_CHART_TYPE, XL_LABEL_POSITION, XL_LEGEND_POSITION, XL_MARKER_STYLE, XL_TICK_LABEL_POSITION
from pptx.enum.text import MSO_ANCHOR
from pptx.opc.constants import RELATIONSHIP_TYPE
from pptx.oxml.ns import qn
from pptx.util import Emu, Pt

from .check_marks import mark_pptx_runs       # [bong][2027-01-01] DA-046
from .md_blocks import Heading, ListItem, Table, parse_markdown, split_bold
from .office_parts import xml_text
from .diagram import Diagram
from .pptx_diagram import diagram_height, draw_diagram
from .pptx_extras import AI_MADE_TEXT, Chart, Picture, PictureFinder, find_extras, load_picture

__all__ = ["markdown_to_pptx"]

#----------------------------------------------------------------------
# 전역 변수들 선언 (길이는 모두 pt)
#----------------------------------------------------------------------
KOREAN_FONT = "맑은 고딕"
SLIDE_WIDTH, SLIDE_HEIGHT = 960, 540          # 16:9
LEFT = 48
BODY_WIDTH = SLIDE_WIDTH - LEFT * 2
TITLE_TOP, TITLE_HEIGHT = 24, 60
BODY_TOP = 104
BODY_HEIGHT = 390                             # 아래는 쪽 번호 자리
GAP = 12                                      # 글과 표 사이
TEXT_SIZES = [20, 18, 16]                     # 이 차례로 줄여 보고, 16 으로도 넘치면 다음 장으로
TABLE_SIZES = [18, 16, 14, 12]                # 12 로도 넘치면 줄 단위로 다음 장에
TITLE_SIZES = [28, 24, 20, 16]
LINE_HEIGHT = 1.25                            # 글자 크기에 대한 줄 높이
SPACE_AFTER = 6                               # 문단 사이
INDENT = 20                                   # 목록 한 단계의 들여쓰기
SAFE_WIDTH = 0.94                             # 글자 폭 어림이 조금 틀려도 넘치지 않게 남기는 몫
CELL_PADDING = 8
ROUND_OFF = 0.01                              # 소수 계산의 끝자리 차이로 '안 들어감' 이 되풀이되지 않게
MIN_COLUMN = 60
MAX_COVER_CHARS = 120                         # 표지 부제로 넣을 글의 길이
MAX_SHORT_CHARS = 40                          # '한 줄짜리 항목' 의 길이
CHART_SIZE = 14                               # 차트 안의 글자
CAPTION_HEIGHT = 26                           # 그림 아래 설명 줄
# 차트 색 => 색을 구분하기 어려운 사람도 이웃한 색이 갈라져 보이는 차례. 순서를 바꾸지 말 것
CHART_COLORS = ["257DE0", "F47230", "00B894", "F2A600", "EE7FAC", "008A17", "6A4CE2", "EC4647"]
INK, SOFT_INK, GRID = RGBColor(0x19, 0x19, 0x19), RGBColor(0x66, 0x66, 0x66), RGBColor(0xDD, 0xDD, 0xDD)
WHITE = RGBColor(0xFF, 0xFF, 0xFF)
NAVY, GRAY, PALE = RGBColor(0x1F, 0x3A, 0x5F), RGBColor(0x59, 0x63, 0x70), RGBColor(0xEE, 0xF2, 0xF7)


# 내용을 놓을 자리 (양식마다 다름)
@dataclass
class _Space:
    left:float = LEFT
    top:float = BODY_TOP
    width:float = BODY_WIDTH
    height:float = BODY_HEIGHT


# 화면의 글 한 문단 (목록 항목 · 문단의 한 줄 · 작은 제목)
@dataclass
class _Row:
    runs:list                                 # [('마감은 ', False), ('금요일', True)]
    level:int = -1                            # 목록 단계 0 ~ 2 (-1 이면 목록이 아님)
    marker:str = ""                           # '•' · '3.' ('' 이면 표시 없음 => 이어지는 줄)
    is_heading:bool = False

    def indent(self)->int:
        return (self.level + 1) * INDENT if self.level >= 0 else 0


# 슬라이드 한 장이 될 단락 : 제목 + (글 묶음 | 표) 들
@dataclass
class _Section:
    title:str
    parts:list = field(default_factory=list)  # [[_Row, …] | Table | Chart | Picture, …]


# 한 장에 놓을 것 하나
@dataclass
class _Piece:
    content:object                            # [_Row, …] · 표의 줄들 [['이름', '부서'], …] · Chart · (Picture, PictureData)
    kind:str                                  # 'text' · 'table' · 'chart' · 'picture'
    size:int                                  # 글자 크기
    height:float
    widths:list = field(default_factory=list) # 표의 칸 너비


#######################################################################################################
# 크기 어림 => 파워포인트를 띄우지 않으므로 글자 폭으로 줄 수를 셈
#######################################################################################################
# 글자 하나의 폭 (글자 크기를 1 로)
@functools.lru_cache(maxsize=4096)
def _letter_width(letter:str)->float:
    if unicodedata.combining(letter):
        return 0.0
    if unicodedata.east_asian_width(letter) in "WFA":
        return 1.0
    return 0.62 if letter.isupper() or letter in "@%&mwMW" else 0.55


def _text_width(text:str, size:float)->float:
    return sum(_letter_width(letter) for letter in text) * size


# 너비 안에 들어갈 줄 수 (낱말이 통째로 넘어가는 것까지 어림)
def _line_count(text:str, size:float, width:float)->int:
    room = max(width * SAFE_WIDTH, size)
    lines, used = 1, 0.0
    for word in re.findall(r"\S+\s*|\s+", text):
        word_width = _text_width(word, size)
        if used + _text_width(word.rstrip(), size) <= room:
            used += word_width
            continue
        if used > 0:
            lines += 1
        extra = max(math.ceil(_text_width(word.rstrip(), size) / room) - 1, 0)       # 한 줄보다 긴 낱말
        lines += extra
        used = word_width - extra * room
    return lines


def _plain(runs:list)->str:
    return "".join(text for text, _ in runs)


def _row_height(row:_Row, size:int, width:float)->float:
    lines = _line_count(text=_plain(row.runs), size=size, width=width - row.indent())
    return lines * size * LINE_HEIGHT + SPACE_AFTER


# 표의 칸 너비 => 글이 긴 칸을 넓게 (한 칸이 모두 차지하지는 않게)
def _column_widths(rows:list, width:float)->list[float]:
    wanted = [min(max(_text_width(row[index].replace("**", ""), 1) for row in rows), 40) + 2 for index in range(len(rows[0]))]
    smallest = min(MIN_COLUMN, width / len(wanted))
    spare = width - smallest * len(wanted)
    return [smallest + spare * one / sum(wanted) for one in wanted]


def _cells_height(cells:list, widths:list, size:int)->float:
    lines = max(_line_count(text=cell.replace("**", ""), size=size, width=width - CELL_PADDING * 2) for cell, width in zip(cells, widths))
    return lines * size * LINE_HEIGHT + CELL_PADDING


#######################################################################################################
# 글 → 단락들
#######################################################################################################
# 블록 하나 → 화면의 줄들
def _rows_of(block)->list[_Row]:
    if isinstance(block, Heading):
        return [_Row(runs=[(_plain(split_bold(block.text)), True)], is_heading=True)]
    level = block.level if isinstance(block, ListItem) else -1
    rows:list = []
    for index, line in enumerate(block.lines):
        marker = ""
        if level >= 0 and index == 0:
            marker = block.marker if block.is_numbered() else "•"
        runs = [(line.text, False)] if line.is_code else split_bold(line.text)
        rows.append(_Row(runs=runs, level=level, marker=marker))
    return rows


#----------------------------------------------------------------------
# 글 전체 → 표지 제목 · 부제 · 단락들
# - 맨 앞의 제목이 가장 큰 단계이고 하나뿐이면 표지. 슬라이드를 나누는 단계는 그다음으로 큰 제목
# -out: (title:str, subtitle:list[_Row], sections:list[_Section])
#----------------------------------------------------------------------
def _split_sections(text:str)->tuple[str, list, list]:
    xml_text(text)                                          # 넣을 수 없는 글자면 ValueError (python-pptx 는 '_x0001_' 로 바꿔 넣음)
    blocks = find_extras(parse_markdown(text=text))
    levels = [block.level for block in blocks if isinstance(block, Heading)]
    title = ""
    has_cover = len(blocks) > 0 and isinstance(blocks[0], Heading) and levels.count(min(levels)) == 1 and levels[0] == min(levels)
    if has_cover:
        title = _plain(split_bold(blocks[0].text))
        blocks, levels = blocks[1:], levels[1:]
    split_level = min(levels, default=0)

    # 1) 제목마다 나누기
    sections = [_Section(title=title)]
    for block in blocks:
        if isinstance(block, Heading) and block.level == split_level:
            sections.append(_Section(title=_plain(split_bold(block.text))))
            continue
        parts = sections[-1].parts
        if isinstance(block, (Table, Chart, Picture, Diagram)):
            parts.append(block)
        elif len(parts) > 0 and isinstance(parts[-1], list):
            parts[-1].extend(_rows_of(block))
        else:
            parts.append(_rows_of(block))

    # 2) 표지 아래의 짧은 글은 부제로, 길면 첫 장으로
    first = sections.pop(0)
    subtitle:list = []
    is_short = len(first.parts) == 1 and isinstance(first.parts[0], list) and len(first.parts[0]) <= 3 \
        and all(row.level < 0 and not row.is_heading for row in first.parts[0]) and sum(len(_plain(row.runs)) for row in first.parts[0]) <= MAX_COVER_CHARS
    if has_cover and is_short:
        subtitle = first.parts[0]
    elif len(first.parts) > 0:
        sections.insert(0, first)
    return title, subtitle, sections


# 한 줄짜리 항목인지 ('## 교육 장소' 아래에 짧은 한 줄)
def _is_short(section:_Section)->bool:
    is_one_text = len(section.parts) == 1 and isinstance(section.parts[0], list) and len(section.parts[0]) == 1
    return is_one_text and section.title != "" and section.parts[0][0].level < 0 and len(_plain(section.parts[0][0].runs)) <= MAX_SHORT_CHARS


# 이어진 한 줄짜리 항목 셋 이상 → 두 칸 표 한 장
def _join_short(sections:list, title:str)->list[_Section]:
    result:list = []
    waiting:list = []

    def flush():
        if len(waiting) >= 3:
            rows = [[section.title, "".join(f"**{text}**" if is_bold else text for text, is_bold in section.parts[0][0].runs)] for section in waiting]
            result.append(_Section(title=title, parts=[Table(rows=rows)]))
            result[-1].parts[0].has_header = False
        else:
            result.extend(waiting)
        waiting.clear()

    for section in sections:
        if _is_short(section):
            waiting.append(section)
            continue
        flush()
        result.append(section)
    flush()
    return result


#######################################################################################################
# 단락 → 장마다 놓을 것
#######################################################################################################
# 한 장보다 긴 문단을 낱말 사이에서 나누기 (굵게는 그대로)
def _cut_row(row:_Row, size:int, height:float, width:float)->tuple[_Row, _Row]:
    text = _plain(row.runs)
    most = int(height / size * width / size * 2) + 1    # 이보다 많은 글자는 들어갈 수 없음 (아주 긴 글을 다 재지 않게)
    low, high = 1, min(len(text), most)
    while low < high:                                       # 들어가는 가장 긴 길이
        middle = (low + high + 1) // 2
        if _row_height(_Row(runs=[(text[:middle], False)], level=row.level), size, width) <= height:
            low = middle
        else:
            high = middle - 1
    space = text.rfind(" ", low // 2, low)
    cut = space + 1 if space > 0 else low
    while cut < len(text) and unicodedata.combining(text[cut]):       # 풀어 쓴 글자 가운데서 끊지 않게
        cut += 1
    first, second = [], []
    position = 0
    for part, is_bold in row.runs:
        keep = min(max(cut - position, 0), len(part))
        first.append((part[:keep], is_bold))
        second.append((part[keep:], is_bold))
        position += len(part)
    return (_Row(runs=[run for run in first if run[0] != ""], level=row.level, marker=row.marker, is_heading=row.is_heading),
            _Row(runs=[run for run in second if run[0] != ""], level=row.level, is_heading=row.is_heading))


# 한 장보다 긴 칸이 든 표 줄을 두 줄로 나누기
def _cut_cells(cells:list, widths:list, size:int, height:float)->tuple[list, list]:
    first, second = [], []
    max_lines = max(int((height - CELL_PADDING) / (size * LINE_HEIGHT)), 1)
    for cell, width in zip(cells, widths):
        cut = min(len(cell), int(max_lines * width / size * 2) + 1)       # 이보다 많은 글자는 들어갈 수 없음
        while cut > 1 and _line_count(text=cell[:cut], size=size, width=width - CELL_PADDING * 2) > max_lines:
            cut = max(int(cut * 0.9), 1)
        first.append(cell[:cut])
        second.append(cell[cut:])
    return first, second


class _Pages:

    def __init__(self, space:_Space):
        self.space = space
        self.pages:list = [[]]                              # [[_Piece, …], …]
        self.used = 0.0

    def room(self)->float:
        gap = GAP if len(self.pages[-1]) > 0 else 0
        return self.space.height - self.used - gap

    def add(self, piece:_Piece):
        self.used += piece.height + (GAP if len(self.pages[-1]) > 0 else 0)
        self.pages[-1].append(piece)

    def next(self):
        if len(self.pages[-1]) > 0:
            self.pages.append([])
            self.used = 0.0

    # 글 묶음 => 들어가는 만큼 넣고 나머지는 다음 장으로. 작은 제목만 장 끝에 남지 않게 함
    def add_text(self, rows:list, size:int):
        rows = list(rows)
        while len(rows) > 0:
            taken, height = [], 0.0
            while len(rows) > 0:
                row_height = _row_height(rows[0], size, self.space.width)
                needed = row_height
                if rows[0].is_heading and len(rows) > 1:
                    needed += min(_row_height(rows[1], size, self.space.width), self.space.height - row_height)
                if height + needed > self.room() + ROUND_OFF:
                    break
                taken.append(rows.pop(0))
                height += row_height
            if len(taken) > 0:
                self.add(_Piece(content=taken, kind="text", size=size, height=height))
            elif len(self.pages[-1]) == 0:                  # 빈 장에도 안 들어가는 긴 문단
                first, second = _cut_row(row=rows[0], size=size, height=self.room(), width=self.space.width)
                rows[0:1] = [first, second]
                continue
            if len(rows) > 0:
                self.next()

    # 표 => 줄 단위로 나누고, 이어진 장에도 머리줄을 다시 넣음
    def add_table(self, rows:list, has_header:bool):
        column_count = max(len(row) for row in rows)
        rows = [row + [""] * (column_count - len(row)) for row in rows]
        widths = _column_widths(rows, self.space.width)
        size = TABLE_SIZES[-1]
        for one in TABLE_SIZES:                             # 남은 자리에 다 들어가는 가장 큰 글자
            if sum(_cells_height(row, widths, one) for row in rows) <= self.room():
                size = one
                break
        header = rows[:1] if has_header and len(rows) > 1 else []
        header_height = sum(_cells_height(row, widths, size) for row in header)
        if header_height > self.space.height / 2:                 # 머리줄이 너무 길면 되풀이하지 않음
            header, header_height = [], 0.0
        body = rows[len(header):]
        is_first = True
        while len(body) > 0 or is_first:
            taken, height = list(header), header_height
            while len(body) > 0 and height + _cells_height(body[0], widths, size) <= self.room() + ROUND_OFF:
                height += _cells_height(body[0], widths, size)
                taken.append(body.pop(0))
            has_new = len(taken) > len(header) or len(body) == 0
            if has_new:
                self.add(_Piece(content=taken, kind="table", size=size, height=height, widths=widths))
                is_first = False
            elif len(self.pages[-1]) == 0:
                body[0:1] = list(_cut_cells(cells=body[0], widths=widths, size=size, height=self.space.height - header_height))
                continue
            if len(body) > 0 or not has_new:
                self.next()


    # 차트 · 그림 => 남은 자리에 맞추되, 너무 작아지면 다음 장으로 -in : ideal = 놓고 싶은 높이
    def add_block(self, content, kind:str, ideal:float):
        smallest = min(ideal, self.space.height * 0.45)
        if self.room() < smallest:
            self.next()
        self.add(_Piece(content=content, kind=kind, size=CHART_SIZE, height=min(ideal, self.room())))


# 그림의 높이 => 자리 너비를 넘지 않고, 작은 그림을 두 배보다 크게 늘리지 않음 (흐려짐)
def _picture_height(picture:Picture, data, space:_Space)->float:
    width = min(space.width, data.width * 0.75 * 2)
    return width * data.height / data.width + (CAPTION_HEIGHT if picture.description != "" else 0)


# 단락 하나 → 장들 => 한 장에 들어가는 가장 큰 글자로. 어느 크기로도 넘치면 가운데 크기로 나눔
# -in : load = Picture → PictureData (그림을 읽는 함수)
def _lay_out(section:_Section, space:_Space, load)->list:
    pages = None
    for size in TEXT_SIZES + [TEXT_SIZES[1]]:
        pages = _Pages(space)
        for index, part in enumerate(section.parts):
            most = space.height if index == len(section.parts) - 1 else space.height * 0.6        # 뒤에 글이 더 있으면 자리를 남김
            if isinstance(part, Table):
                pages.add_table(rows=part.rows, has_header=getattr(part, "has_header", True))
            elif isinstance(part, Chart):
                pages.add_block(content=part, kind="chart", ideal=most)
            elif isinstance(part, Diagram):                 # [bong][2027-01-01] DA-009 US10
                pages.add_block(content=part, kind="diagram", ideal=min(space.height, diagram_height(part, width=space.width)))
            elif isinstance(part, Picture):
                data = load(part)
                pages.add_block(content=(part, data), kind="picture", ideal=min(most, _picture_height(picture=part, data=data, space=space)))
            else:
                pages.add_text(rows=part, size=size)
        if len(pages.pages) == 1:
            break
    return pages.pages


#######################################################################################################
# 파워포인트 만들기
#######################################################################################################
class _PptxWriter:

    header_color = NAVY                                     # 표의 머리줄

    # -in : finder = PictureFinder (넣어도 되는 그림 찾기)
    def __init__(self, finder:PictureFinder):
        self.finder = finder
        self.loaded:dict = {}                               # {'로고.png': PictureData} => 같은 그림을 두 번 읽지 않음
        self.space = _Space()
        self._open()

    def _open(self):
        self.show = Presentation()                          # python-pptx 의 빈 틀 (4:3 · 영문 글꼴)
        self._set_design()

    def _load(self, picture:Picture):
        if picture.name not in self.loaded:
            self.loaded[picture.name] = load_picture(self.finder.find(picture.name))
        return self.loaded[picture.name]

    #------------------------------------------------------------------
    # 16:9 · 한글 글꼴 · 제목 모양을 슬라이드 마스터에 넣음 => 받은 사람이 새 장을 더해도 같은 모양
    #------------------------------------------------------------------
    def _set_design(self):
        self.show.slide_width, self.show.slide_height = Pt(SLIDE_WIDTH), Pt(SLIDE_HEIGHT)
        master = self.show.slide_master

        # 1) 글꼴 => 테마의 한글 글꼴 자리가 비어 있어 컴퓨터마다 다르게 보임
        theme = master.part.part_related_by(RELATIONSHIP_TYPE.THEME)
        root = etree.fromstring(theme.blob)
        for name in ["a:majorFont", "a:minorFont"]:
            for tag in ["a:latin", "a:ea"]:
                root.find(".//" + qn(name) + "/" + qn(tag)).set("typeface", KOREAN_FONT)
        theme._blob = etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True)

        # 2) 자리 => 4:3 자리를 가로로 늘리고, 제목 · 본문 자리는 정한 곳으로
        for owner in [master] + list(self.show.slide_layouts):
            for shape in owner.placeholders:
                if shape._element.spPr.xfrm is not None:
                    shape.left, shape.width = int(shape.left * SLIDE_WIDTH / 720), int(shape.width * SLIDE_WIDTH / 720)
        for shape in master.placeholders:
            if shape.placeholder_format.type is not None and shape.placeholder_format.idx == 0:
                self._place(shape, LEFT, TITLE_TOP, BODY_WIDTH, TITLE_HEIGHT)
            elif shape.placeholder_format.idx == 1:
                self._place(shape, LEFT, BODY_TOP, BODY_WIDTH, BODY_HEIGHT)

        # 3) 제목은 왼쪽 · 굵게 · 남색
        title_style = master._element.find(".//" + qn("p:titleStyle") + "/" + qn("a:lvl1pPr"))
        title_style.set("algn", "l")
        run_style = title_style.find(qn("a:defRPr"))
        run_style.set("sz", str(TITLE_SIZES[0] * 100))
        run_style.set("b", "1")
        for fill in run_style.findall(qn("a:solidFill")):
            run_style.remove(fill)
        fill = etree.fromstring(f'<a:solidFill xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"><a:srgbClr val="{NAVY}"/></a:solidFill>')
        run_style.insert(0, fill)

        now = datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None)
        properties = self.show.core_properties
        properties.author, properties.last_modified_by, properties.comments, properties.title = "deepagent", "deepagent", "", ""
        properties.created = properties.modified = now

    def _place(self, shape, left:float, top:float, width:float, height:float):
        shape.left, shape.top, shape.width, shape.height = Pt(left), Pt(top), Pt(width), Pt(height)

    # 문단 하나에 글 넣기
    def _fill(self, paragraph, runs:list, size:int, color=None, is_bold:bool=False):
        for text, bold in runs:
            run = paragraph.add_run()
            run.text = text
            run.font.size = Pt(size)
            if bold or is_bold:
                run.font.bold = True
            if color is not None:
                run.font.color.rgb = color

    # 글 묶음 넣기
    def _fill_rows(self, frame, rows:list, size:int):
        frame.word_wrap = True
        frame.vertical_anchor = MSO_ANCHOR.TOP
        frame.margin_left = frame.margin_right = frame.margin_top = frame.margin_bottom = 0
        for index, row in enumerate(rows):
            paragraph = frame.paragraphs[0] if index == 0 else frame.add_paragraph()
            paragraph.space_before, paragraph.space_after = Pt(0), Pt(SPACE_AFTER)
            paragraph.line_spacing = 1.0
            settings = paragraph._p.get_or_add_pPr()
            settings.set("marL", str(Pt(row.indent())))
            settings.set("indent", str(-Pt(INDENT)) if row.marker != "" else "0")
            bullet = etree.SubElement(settings, qn("a:buChar") if row.marker == "•" else qn("a:buNone"))
            if row.marker == "•":
                bullet.set("char", "•")
                runs = row.runs
            else:                                           # 번호는 적힌 그대로 보이게 글자로 넣음
                runs = ([(row.marker + "\t", False)] if row.marker != "" else []) + row.runs
            self._fill(paragraph, runs=runs, size=size, color=NAVY if row.is_heading else None)

    # 표 넣기
    def _add_table(self, slide, piece:_Piece, top:float, has_header:bool):
        rows = piece.content
        graphic = slide.shapes.add_table(len(rows), len(rows[0]), Pt(self.space.left), Pt(top), Pt(self.space.width), Pt(piece.height))
        table = graphic.table
        table.first_row, table.first_col = has_header, not has_header
        table.horz_banding = False
        for index, width in enumerate(piece.widths):
            table.columns[index].width = Pt(width)
        for row_index, cells in enumerate(rows):
            table.rows[row_index].height = Pt(_cells_height(cells, piece.widths, piece.size))
            for column_index, text in enumerate(cells):
                cell = table.cell(row_index, column_index)
                is_name = row_index == 0 if has_header else column_index == 0
                cell.margin_left = cell.margin_right = Pt(CELL_PADDING)
                cell.margin_top = cell.margin_bottom = Pt(CELL_PADDING / 2)
                cell.vertical_anchor = MSO_ANCHOR.MIDDLE
                cell.fill.solid()
                cell.fill.fore_color.rgb = self.header_color if is_name and has_header else PALE if is_name or row_index % 2 == 0 else RGBColor(255, 255, 255)
                color = RGBColor(255, 255, 255) if is_name and has_header else RGBColor(0x22, 0x22, 0x22)
                self._fill(cell.text_frame.paragraphs[0], runs=split_bold(text), size=piece.size, color=color, is_bold=is_name)

    #------------------------------------------------------------------
    # 차트 넣기 => 그림이 아니라 파워포인트 차트라 받은 사람이 [데이터 편집] 으로 숫자를 고칠 수 있음
    # - 바탕을 희게 칠함 => 어두운 양식 위에서도 축 글자가 읽히게
    #------------------------------------------------------------------
    def _add_chart(self, slide, chart:Chart, top:float, height:float):
        data = CategoryChartData()
        data.categories = chart.categories
        formats:list = []
        for one in chart.series:
            unit = one.unit.replace('"', "")
            digits = "#,##0" + ("." + "0" * one.decimals if one.decimals > 0 else "")
            is_front = unit[:1] in ["₩", "$", "€"] and unit != ""
            number_format = (f'"{unit[:1]}"' if is_front else "") + digits + (f'"{unit[1:] if is_front else unit}"' if (unit[1:] if is_front else unit) != "" else "")
            formats.append(number_format)
            data.add_series(one.name, one.values, number_format=number_format)
        kinds = {"막대": XL_CHART_TYPE.COLUMN_CLUSTERED, "가로막대": XL_CHART_TYPE.BAR_CLUSTERED, "선": XL_CHART_TYPE.LINE_MARKERS, "원": XL_CHART_TYPE.PIE}
        graphic = slide.shapes.add_chart(kinds[chart.kind], Pt(self.space.left), Pt(top), Pt(self.space.width), Pt(height), data)
        graphic.name = f'차트: {chart.title}' if chart.title != "" else "차트"
        shown = graphic.chart
        shown.font.size, shown.font.color.rgb = Pt(CHART_SIZE), SOFT_INK
        space_shape = etree.fromstring('<c:spPr xmlns:c="http://schemas.openxmlformats.org/drawingml/2006/chart" xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main">'
                                       '<a:solidFill><a:srgbClr val="FFFFFF"/></a:solidFill><a:ln><a:noFill/></a:ln></c:spPr>')
        shown._chartSpace.find(qn("c:chart")).addnext(space_shape)               # 차례가 정해져 있음 : chart 바로 뒤

        # 1) 제목 · 범례 (한 줄기면 범례 대신 제목이 말해 줌)
        title = chart.title if chart.title != "" else chart.series[0].name.strip() if len(chart.series) == 1 else ""
        shown.has_title = title != ""
        if title != "":
            self._fill(shown.chart_title.text_frame.paragraphs[0], runs=[(title, True)], size=16, color=INK)
            shown.chart_title.include_in_layout = False
        shown.has_legend = len(chart.series) > 1 or chart.kind == "원"
        if shown.has_legend:
            shown.legend.position = XL_LEGEND_POSITION.RIGHT if chart.kind == "원" else XL_LEGEND_POSITION.BOTTOM
            shown.legend.include_in_layout = False

        # 2) 색
        plot = shown.plots[0]
        if chart.kind == "원":
            for index in range(len(chart.categories)):
                point = plot.series[0].points[index]
                point.format.fill.solid()
                point.format.fill.fore_color.rgb = RGBColor.from_string(CHART_COLORS[index])
                point.format.line.color.rgb, point.format.line.width = WHITE, Pt(1.5)
        for index, one in enumerate(plot.series if chart.kind != "원" else []):
            color = RGBColor.from_string(CHART_COLORS[index])
            if chart.kind == "선":
                one.smooth = False
                one.format.line.color.rgb, one.format.line.width = color, Pt(2.25)
                one.marker.style, one.marker.size = XL_MARKER_STYLE.CIRCLE, 8
                one.marker.format.fill.solid()
                one.marker.format.fill.fore_color.rgb = color
                one.marker.format.line.color.rgb = WHITE
            else:
                one.format.fill.solid()
                one.format.fill.fore_color.rgb = color
                one.invert_if_negative = False

        # 3) 축은 옅게 · 값은 적을 때만 붙임 (많으면 겹침)
        if chart.kind != "원":
            values, names = shown.value_axis, shown.category_axis
            values.major_gridlines.format.line.color.rgb, values.major_gridlines.format.line.width = GRID, Pt(0.75)
            values.format.line.fill.background()
            values.tick_labels.number_format, values.tick_labels.number_format_is_linked = formats[0] if len(set(formats)) == 1 else "General", False
            names.format.line.color.rgb = GRID
            names.has_major_gridlines = False
            numbers = [value for one in chart.series for value in one.values if value is not None]
            if min(numbers) >= 0 and chart.kind != "선":
                values.minimum_scale = 0                                        # 막대는 0 부터 => 차이가 부풀려 보이지 않게
            if min(numbers) < 0:
                names.tick_label_position = XL_TICK_LABEL_POSITION.LOW          # 음수 막대와 이름이 겹치지 않게
            if chart.kind == "가로막대":
                names.reverse_order = True                                      # 표에 적은 차례대로 위에서 아래로
                values.tick_label_position = XL_TICK_LABEL_POSITION.HIGH
            if chart.kind != "선":
                plot.gap_width, plot.overlap = 120, -5
        point_count = len(chart.categories) * len(chart.series)
        if point_count <= 12:
            plot.has_data_labels = True
            labels = plot.data_labels
            labels.show_value = True
            labels.font.size, labels.font.color.rgb = Pt(CHART_SIZE - 2), INK
            labels.number_format = formats[0]                                   # [bong][2027-01-01] 비워 두면 규격에 어긋난 차트가 됨 (DA-009 US12)
            labels.number_format_is_linked = True
            labels.position = XL_LABEL_POSITION.ABOVE if chart.kind == "선" else XL_LABEL_POSITION.OUTSIDE_END

    # 그림 넣기 => 비율 그대로 가운데에
    def _add_picture(self, slide, picture:Picture, data, top:float, height:float):
        caption = CAPTION_HEIGHT if picture.description != "" else 0
        shown_height = height - caption
        shown_width = min(shown_height * data.width / data.height, self.space.width)
        shown_height = shown_width * data.height / data.width
        shape = slide.shapes.add_picture(io.BytesIO(data.data), Pt(self.space.left + (self.space.width - shown_width) / 2), Pt(top), Pt(shown_width), Pt(shown_height))
        shape.name = f'그림: {picture.name}'
        alt_text = picture.description or picture.name
        if data.is_ai_made:                                     # [bong][2027-01-01] 넣을 때 파일 정보가 지워지므로 여기에도 표시 (DA-045 FR-018)
            alt_text = f'{AI_MADE_TEXT} — {alt_text}'
        shape._element.nvPicPr.cNvPr.set("descr", alt_text)
        if caption > 0:
            box = self._text_shape(slide, is_first=False)
            self._place(box, self.space.left, top + shown_height + 2, self.space.width, caption - 2)
            size = CHART_SIZE if _line_count(text=picture.description, size=CHART_SIZE, width=self.space.width) == 1 else 10
            self._fill_rows(box.text_frame, rows=[_Row(runs=[(picture.description, False)])], size=size)
            box.text_frame.paragraphs[0].alignment = 2                          # 가운데

    # 제목 넣기 => 두 줄 안에 들어가게 글자를 줄임
    def _set_title(self, shape, title:str, sizes:list, height:float, color=None):
        size = sizes[-1]
        for one in sizes:
            if _line_count(text=title, size=one, width=BODY_WIDTH) * one * LINE_HEIGHT <= height:
                size = one
                break
        shape.text_frame.word_wrap = True
        shape.text_frame.margin_left = shape.text_frame.margin_right = 0
        self._fill(shape.text_frame.paragraphs[0], runs=[(title, False)], size=size, color=color)

    def add_cover(self, title:str, subtitle:list):
        slide = self.show.slides.add_slide(self.show.slide_layouts[0])
        self._place(slide.shapes.title, LEFT, 150, BODY_WIDTH, 130)
        slide.shapes.title.text_frame.vertical_anchor = MSO_ANCHOR.BOTTOM
        self._set_title(slide.shapes.title, title=title, sizes=[40, 32, 26, 20], height=124)
        under = slide.placeholders[1]
        if len(subtitle) == 0:
            under._element.getparent().remove(under._element)
            return
        self._place(under, LEFT, 296, BODY_WIDTH, 120)
        self._fill_rows(under.text_frame, rows=subtitle, size=18)
        for paragraph in under.text_frame.paragraphs:
            paragraph.alignment = 1                         # 왼쪽
            for run in paragraph.runs:
                run.font.color.rgb = GRAY

    # 내용 장의 틀 => 배경 · 제목 · 쪽 번호까지 (양식을 쓰는 쪽이 이 두 함수와 표지를 바꿈)
    def _new_page(self, title:str, has_text:bool):
        layout = self.show.slide_layouts[1 if has_text else 5]                  # 제목과 내용 | 제목만
        slide = self.show.slides.add_slide(layout)
        if title == "":
            slide.shapes.title._element.getparent().remove(slide.shapes.title._element)
        else:
            self._set_title(slide.shapes.title, title=title, sizes=TITLE_SIZES, height=TITLE_HEIGHT)
        return slide

    # 글을 넣을 상자 => 첫 글 묶음은 본문 자리에 (개요 보기 · 화면 읽기에 나옴)
    def _text_shape(self, slide, is_first:bool):
        return slide.placeholders[1] if is_first else slide.shapes.add_textbox(0, 0, 0, 0)

    def _finish_page(self, slide):
        for shape in slide.slide_layout.placeholders:                           # 쪽 번호는 저절로 따라오지 않아 틀에서 복사함
            if shape._element.find(".//" + qn("a:fld")) is not None and "sldNum" in etree.tostring(shape._element).decode("utf-8"):
                number = copy.deepcopy(shape._element)
                number.find(".//" + qn("p:cNvPr")).set("id", str(max(one.shape_id for one in slide.shapes) + 1 if len(slide.shapes) > 0 else 2))     # 같은 장에서 도형 번호가 겹치지 않게
                number.find(".//" + qn("a:fld") + "/" + qn("a:t")).text = str(len(self.show.slides))
                slide.shapes._spTree.append(number)

    # 내용 한 장
    def add_page(self, title:str, pieces:list, has_header:bool):
        slide = self._new_page(title=title, has_text=any(piece.kind == "text" for piece in pieces))
        is_first_text = True
        top = self.space.top
        for piece in pieces:
            if piece.kind == "table":
                self._add_table(slide, piece=piece, top=top, has_header=has_header)
            elif piece.kind == "chart":
                self._add_chart(slide, chart=piece.content, top=top, height=piece.height)
            elif piece.kind == "diagram":                   # [bong][2027-01-01] DA-009 US10
                draw_diagram(slide, piece.content, left=self.space.left, top=top, width=self.space.width, height=piece.height, color=self.header_color)
            elif piece.kind == "picture":
                self._add_picture(slide, picture=piece.content[0], data=piece.content[1], top=top, height=piece.height)
            else:
                shape = self._text_shape(slide, is_first=is_first_text)
                is_first_text = False
                self._place(shape, self.space.left, top, self.space.width, piece.height)
                self._fill_rows(shape.text_frame, rows=piece.content, size=piece.size)
            top += piece.height + GAP
        self._finish_page(slide)

    def write(self, text:str):
        title, subtitle, sections = _split_sections(text)
        if title != "":
            self.show.core_properties.title = title[:255]
            self.add_cover(title=title, subtitle=subtitle)
        for section in _join_short(sections=sections, title=title):
            has_header = all(getattr(part, "has_header", True) for part in section.parts)
            for index, pieces in enumerate(_lay_out(section=section, space=self.space, load=self._load)):
                self.add_page(title=section.title + (f" ({index + 1})" if index > 0 and section.title != "" else ""), pieces=pieces, has_header=has_header)


#----------------------------------------------------------------------
# Markdown 글 → 파워포인트 파일 내용
# -in : text = '# 안내\n## 일정\n- 첫째'
# -option : finder = 넣어도 되는 그림 찾기 (default=None → 그림을 넣을 수 없고 단순한 모양)
# -option : design = PptxDesign (default=None → 기본 모양, pptx_design.py)
# -out: data:bytes = .pptx 파일 내용 (넣을 수 없는 글자면 ValueError, 틀린 차트 · 없는 그림이면 ContentError)
#----------------------------------------------------------------------
def markdown_to_pptx(text:str, finder:PictureFinder | None=None, design=None)->bytes:
    is_plain = finder is None                               # [bong][2027-01-01] 낮은 판 커넥터로 보내는 저장 (DA-009 US12 · US17)
    if finder is None:
        finder = PictureFinder(pictures={}, folders=[])
    if design is not None:
        from .pptx_design import DesignWriter               # 서로 불러 쓰므로 여기서
        writer = DesignWriter(finder=finder, design=design)
    elif is_plain:                                          # [bong][2027-01-01] 커넥터는 색 바탕 위의 흰 글 · 겹친 글을 '숨긴 글' 로 보고 거절함 => 예전의 단순한 모양
        writer = _PptxWriter(finder=finder)
    else:
        from .pptx_deck import DeckWriter                   # [bong][2027-01-01] 새 기본 디자인 (DA-009 US12)
        writer = DeckWriter(finder=finder)
    writer.write(text=text)
    for slide in writer.show.slides:                        # [bong][2027-01-01] [확인 필요] 를 눈에 띄게, 낮은 판 커넥터로 갈 것은 굵게만 (DA-046)
        mark_pptx_runs(slide._element, has_color=not is_plain)
    buffer = io.BytesIO()
    writer.show.save(buffer)
    return buffer.getvalue()
