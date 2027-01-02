#----------------------------------------------------------------------
# 파워포인트 양식의 디자인으로 만들기 (DA-009 US9)
# - 양식의 표지 · 본문 · 마무리 장을 골라, 본문 장을 필요한 만큼 복사하고 내용만 새로 씀
# - 회사 양식은 '제목 자리' 표시 없이 보통 글 상자로만 된 것이 많음 => 자리와 글자 크기로 제목 · 내용 자리를 짐작하고, 화면에 보여 확인받음
# - 남기는 것 : 배경 · 로고 · 줄 · 색 상자, 여러 장에 되풀이되는 짧은 글(회사 이름 등). 지우는 것 : 그 밖의 견본 글 · 그림 · 표 · 메모 · 링크
#
# 호출 예시
# design = open_design(path='/…/회사양식.pptx')             # design.cover, design.body, design.closing = 1, 3, 9
# data = markdown_to_pptx(text=text, design=design)
#----------------------------------------------------------------------
import copy
import datetime
import io
import os
import re
import zipfile
from collections import Counter
from dataclasses import dataclass, field

from lxml import etree
from pptx import Presentation                       # pip install python-pptx
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE_TYPE
from pptx.opc.constants import RELATIONSHIP_TYPE
from pptx.oxml.ns import qn
from pptx.util import Pt

from .office_parts import ContentError
from .pptx_cover import find_picture_place         # [bong][2027-01-01] 표지의 그림 자리 (US14)
from .pptx_deck import DeckWriter, _Area
from .pptx_extras import Picture
from .pptx_file import LINE_HEIGHT, SPACE_AFTER, _line_count, _Piece, _Row, _Space
from .pptx_prose import split_sentences
from .pptx_palette import ColorReader, contrast, is_dark, make_palette, repaint
from .pptx_shapes import DRAWING, Box, Para, Run, color_xml, text_height, write_text

__all__ = ["DesignWriter", "PptxDesign", "open_design"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
MAX_FILE_BYTES = 50 * 1024 * 1024
MAX_TOTAL_BYTES = 300 * 1024 * 1024           # 압축을 모두 푼 크기의 상한
MAX_XML_BYTES = 20 * 1024 * 1024
MAX_SLIDES = 100
EMU = 12700                                   # 1pt
DEFAULT_SIZE = 18                             # 글자 크기를 적지 않은 글 상자의 크기
HEADER_PART = 0.28                            # 제목은 화면 위쪽 이만큼 안에 있음
PANEL_PART = 0.35                             # 화면의 이만큼을 덮으면 내용이 아니라 바탕
MIN_REGION = (0.5, 0.42)                      # 내용 자리의 최소 너비 · 높이 (화면에 대한 비율)
PANEL_WIDTH = 0.75                            # 이보다 좁은 상자는 바탕이 아니라 내용 칸
INSET = 14                                    # 바탕 상자 안쪽으로 띄우는 길이
MAX_KEPT_CHARS = 40
MAX_KEPT_SIZE = 16
CONTENTS_WORDS = re.compile(r"목\s*차|contents?\b|\bindex\b|agenda|目录|순\s*서", re.IGNORECASE)
CLOSING_WORDS = re.compile(r"감사\s*합니다|감사\s*드립니다|than\w*\s*you|\bthanks?\b|q\s*&\s*a|질의\s*응답|谢谢|感谢", re.IGNORECASE)
PAGE_NUMBER = re.compile(r"^\W*\d{1,3}(?:\s*/\s*\d{1,3})?\W*$")
SAMPLE_WORDS = re.compile(r"○○|OOO|XXX|입력|클릭|기재|예시|제목|텍스트|로고|logo|title|text|sample|lorem|输入|YYYY", re.IGNORECASE)
GUIDE_COLOR = "0000FF"                          # 안내 글에 흔히 쓰는 순수한 파랑
GUIDE_WORDS = re.compile(r"^\s*※|작성\s*요령|기재|입력")                 # 안내 글은 눈에 띄는 색이라 본으로 쓰지 않음
SECTION_NUMBER = re.compile(r"^(?:section|part|chapter|step)?\W*\d{1,2}\W*$", re.IGNORECASE)
RISKY_PARTS = re.compile(r"vbaproject|activex|/ctrlprops/", re.IGNORECASE)
CHINESE = re.compile(r"[\u4e00-\u9fff]")
CLOSING_TEXT = "감사합니다"
TITLE_PLACE = "제목 자리"                       # 글 없는 본문 장에 만들어 넣는 제목 상자의 이름
SMALL_TITLE = 24                              # 표지 제목이 이보다 작으면 키움 (견본 글이 본문만 한 양식이 있음)
WIDE_TITLE = 0.56                             # [bong][2027-01-01] 표지 제목이 차지할 수 있는 오른쪽 끝 (화면 너비에 대한 비율, US18)
COVER_SIZES = [32, 30, 28, 26, 24, 22, 20, 18, 16, 14, 12]
GROUND_TEXTS = ["핵심 문장", "도식 제목", "그림 설명", "내용", "부제"]         # 카드 밖(양식의 바탕 위)에 바로 놓는 글
RELATION = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"


# 화면에서의 자리 (pt)
@dataclass
class _Box:
    left:float
    top:float
    width:float
    height:float

    def right(self)->float:
        return self.left + self.width

    def bottom(self)->float:
        return self.top + self.height

    # 이 상자가 다른 자리와 겹치는 몫 (0 ~ 1)
    def inside(self, other)->float:
        width = min(self.right(), other.right()) - max(self.left, other.left)
        height = min(self.bottom(), other.bottom()) - max(self.top, other.top)
        if self.width < 1 or self.height < 1:               # 줄(선)은 가운데 점으로 봄
            x, y = self.left + self.width / 2, self.top + self.height / 2
            return 1.0 if other.left <= x <= other.right() and other.top <= y <= other.bottom() else 0.0
        return max(width, 0) * max(height, 0) / (self.width * self.height)


# 글이 든 상자 하나 (묶음 안에 있어도 화면에서의 자리로)
@dataclass
class _Text:
    element:object
    box:_Box
    text:str
    size:float
    is_title_mark:bool                        # 파워포인트의 '제목 자리' 인지
    is_number:bool                            # 쪽 번호인지
    in_group:bool


# 한 장을 본문으로 쓸 때의 생김새
@dataclass
class _Page:
    title:_Text
    region:_Box                               # 내용을 놓을 자리
    title_box:_Box
    style:object                              # 글 상자의 본 (견본 글 상자의 element, 없으면 None)
    removed:list = field(default_factory=list)
    kept_texts:list = field(default_factory=list)


# [bong][2027-01-01] 표지의 글을 어디에 얼마나 크게 쓸지 (DA-009 US14)
@dataclass
class _CoverPlan:
    size:float                                # 제목의 글자 크기
    under:object                              # 부제로 쓸 견본 글 (_Text, 없으면 None)
    head_box:_Box | None = None               # 제목 상자를 옮길 자리 (None 이면 그대로)
    under_box:_Box | None = None
    under_size:float = 14
    color:str = ""                            # 글자색 ('' 이면 견본 글의 색)
    taken:list = field(default_factory=list)  # 그림이 가리면 안 되는 자리들


@dataclass
class PptxDesign:
    data:bytes
    name:str
    slide_count:int
    body:int                                  # 본문으로 쓸 장 (1부터)
    cover:int = 0                             # 0 이면 표지 없음 => 본문 장에 제목을 씀
    closing:int = 0                           # '감사합니다' 장. 0 이면 없음
    bodies:list = field(default_factory=list) # 본문으로 고를 수 있는 장들
    kept_lines:list = field(default_factory=list)          # 그대로 남는 글

    def describe(self)->str:
        cover = f'{self.cover}번 장을 표지' if self.cover > 0 else "표지 없음(본문 장에 제목을 씀)"
        closing = f' · {self.closing}번 장을 마무리 장' if self.closing > 0 else ""
        return f'{cover} · {self.body}번 장을 본문{closing}으로 씀'


#######################################################################################################
# 읽기
#######################################################################################################
def _squeeze(text:str)->str:
    return re.sub(r"\s+", "", text).lower()


# 도형의 자리 => 적혀 있지 않으면(틀에서 물려받는 자리) 틀에서 찾음. 묶음 안이면 묶음의 배율로 바꿈
def _box_of(shape, scale:tuple)->_Box | None:
    if shape.left is None or shape.width is None:
        return None
    x, y, x_ratio, y_ratio = scale
    return _Box((x + shape.left * x_ratio) / EMU, (y + shape.top * y_ratio) / EMU, shape.width * x_ratio / EMU, shape.height * y_ratio / EMU)


# 글 상자의 가장 큰 글자 크기
def _size_of(shape)->float:
    sizes = [int(one.get("sz")) / 100 for one in shape._element.iter(qn("a:rPr"), qn("a:defRPr")) if one.get("sz") is not None]
    if len(sizes) > 0:
        return max(sizes)
    if shape.is_placeholder and "TITLE" in str(shape.placeholder_format.type):
        return 32
    return DEFAULT_SIZE


# 글자로 적힌 쪽 번호('- 1 -') → 진짜 쪽 번호 -in : number = 이 장의 번호
def _number_to_field(element, number:int):
    for run in list(element.iter(qn("a:r"))):
        shown = run.findtext(qn("a:t")) or ""
        found = re.search(r"\d+", shown)
        if found is None:
            continue
        parts = [("a:r", shown[:found.start()]), ("a:fld", str(number)), ("a:r", shown[found.end():])]
        for tag, words in parts:
            if words == "":
                continue
            one = etree.Element(qn(tag))
            if tag == "a:fld":
                one.set("id", "{B6F15528-21DE-4FAA-801E-634DDDAF4B2B}")        # 파워포인트가 쪽 번호에 쓰는 값
                one.set("type", "slidenum")
            style = run.find(qn("a:rPr"))
            if style is not None:
                one.append(copy.deepcopy(style))
            etree.SubElement(one, qn("a:t")).text = words
            run.addprevious(one)
        run.getparent().remove(run)
        return


# 도형 → 글 상자들 (묶음 안까지)
def _texts_in(shape, scale:tuple=(0, 0, 1, 1), in_group:bool=False)->list[_Text]:
    box = _box_of(shape, scale)
    if box is None:
        return []
    group = shape._element.find(qn("p:grpSpPr") + "/" + qn("a:xfrm")) if shape.shape_type == 6 else None
    if shape.shape_type == 6:
        x, y, x_ratio, y_ratio = scale
        inner = (x + shape.left * x_ratio, y + shape.top * y_ratio, x_ratio, y_ratio)
        child_start, child_size = (group.find(qn("a:chOff")), group.find(qn("a:chExt"))) if group is not None else (None, None)
        if child_start is not None and child_size is not None and int(child_size.get("cx")) > 0 and int(child_size.get("cy")) > 0:
            wide, tall = x_ratio * shape.width / int(child_size.get("cx")), y_ratio * shape.height / int(child_size.get("cy"))
            inner = (inner[0] - int(child_start.get("x")) * wide, inner[1] - int(child_start.get("y")) * tall, wide, tall)
        return [text for one in shape.shapes for text in _texts_in(one, scale=inner, in_group=True)]
    if not shape.has_text_frame or shape.text_frame.text.strip() == "":
        return []
    text = shape.text_frame.text.strip()
    kind = str(shape.placeholder_format.type) if shape.is_placeholder else ""
    has_number_field = any(one.get("type") == "slidenum" for one in shape._element.iter(qn("a:fld")))
    return [_Text(element=shape._element, box=box, text=text, size=_size_of(shape), is_title_mark="TITLE" in kind and "SUBTITLE" not in kind,
                  is_number=has_number_field or (PAGE_NUMBER.match(text) is not None and box.top > 0), in_group=in_group)]


# 색이 칠해진 상자인지
def _has_fill(element)->bool:
    settings = element.find(qn("p:spPr"))
    if settings is None:
        return False
    if any(settings.find(qn(name)) is not None for name in ["a:solidFill", "a:gradFill", "a:blipFill", "a:pattFill"]):
        return True
    reference = element.find(qn("p:style") + "/" + qn("a:fillRef"))
    return settings.find(qn("a:noFill")) is None and reference is not None and reference.get("idx") != "0"


# 그림 칠이 가리키는 파일 내용 (없으면 None)
def _blob_of(element, owner)->bytes | None:
    mark = next(iter(element.iter(qn("a:blip"))), None)
    key = mark.get(qn("r:embed")) if mark is not None else None
    if key is None or key not in owner.part.rels or owner.part.rels[key].is_external:
        return None
    return owner.part.rels[key].target_part.blob


# 어떤 자리의 바탕색 => 맨 위에 보이는 것부터 (장의 넓은 상자 → 틀의 그림 → 배경)
# -in : region = 볼 자리, skipped = 지울 것이라 보지 않을 element 들
# [bong][2027-01-01] 제목 자리 · 마무리 장에서도 쓰려고 DesignWriter 밖으로 옮김 (DA-009 US14)
def _ground_color(slide, region:_Box, skipped:list)->str:
    reader = ColorReader(slide)
    layout = slide.slide_layout
    owners = [slide, layout, layout.slide_master]
    for owner in owners:
        for shape in reversed(list(owner.shapes)):
            box = _box_of(shape, (0, 0, 1, 1))
            is_gone = owner is slide and any(shape._element is one for one in skipped)
            if box is None or is_gone or box.width < 1 or box.height < 1 or region.inside(box) < 0.7:
                continue
            if shape._element.tag == qn("p:pic"):
                part = ((region.left - box.left) / box.width, (region.top - box.top) / box.height, (region.right() - box.left) / box.width, (region.bottom() - box.top) / box.height)
                found = [color for color, _ in reader.picture(_blob_of(shape._element, owner=owner) or b"", part=part)]
            else:
                found = reader.fills(shape._element.find(qn("p:spPr"))) if shape._element.tag == qn("p:sp") else []
            if len(found) > 0:
                return _average(found)
    for owner in owners:
        ground = owner._element.find(qn("p:cSld") + "/" + qn("p:bg"))
        if ground is None:
            continue
        settings = ground.find(qn("p:bgPr"))
        found = reader.fills(settings)
        if len(found) == 0 and settings is not None:
            found = [color for color, _ in reader.picture(_blob_of(settings, owner=owner) or b"")]
        reference = ground.find(qn("p:bgRef"))
        if reference is not None and len(reference) > 0:
            found = [color for color in [reader.read(reference[0])] if color != ""]
        if len(found) > 0:
            return _average(found)
    return "FFFFFF"


class _Reader:

    def __init__(self, data:bytes):
        self.show = Presentation(io.BytesIO(data))
        self.width, self.height = self.show.slide_width / EMU, self.show.slide_height / EMU
        self.slides = list(self.show.slides)
        for slide in self.slides[1:]:                       # [bong][2027-01-01] 줄 · 띠만 있고 글은 없는 본문 장 (DA-009 US14)
            self._add_title_place(slide)
        self.texts = [[text for shape in slide.shapes for text in _texts_in(shape)] for slide in self.slides]
        self.cover_text = ""
        counts = Counter(name for texts in self.texts for name in {_squeeze(text.text) for text in texts})
        self.repeated = {name for name, count in counts.items() if count >= max(2, len(self.slides) * 0.4)}      # 두어 장에만 있는 꼬리표는 견본 글

    #------------------------------------------------------------------
    # [bong][2027-01-01] 제목 글이 없는 본문 장에 제목 상자를 만들어 넣음 (DA-009 US14)
    # => 공개 양식은 본문 장에 줄 · 띠 · 쪽 번호만 그려 둔 것이 많아, 그대로 두면 본문으로 알아보지 못하고 목차 장을 씀
    #------------------------------------------------------------------
    def _add_title_place(self, slide):
        texts = [text for shape in slide.shapes for text in _texts_in(shape)]
        if any(not text.is_number and (text.size >= 14 or len(text.text) > MAX_KEPT_CHARS) for text in texts):
            return
        # 1) 제목이 놓일 높이 => 위쪽의 줄 위, 큰 내용 상자 위, 위쪽 띠 안. 쪽 번호만 있으면 맨 위
        shapes = [(shape, _box_of(shape, (0, 0, 1, 1))) for owner in [slide, slide.slide_layout] for shape in owner.shapes if not (owner is not slide and shape.is_placeholder)]
        line, panel, band = None, None, None
        for shape, box in shapes:
            if box is None:
                continue
            is_wide = box.width >= self.width * 0.5
            if is_wide and box.height < self.height * 0.025 and self.height * 0.07 <= box.top <= self.height * 0.25:
                line = box
            elif box.width >= self.width * 0.85 and box.height >= self.height * 0.5 and self.height * 0.08 <= box.top <= self.height * 0.25 and _has_fill(shape._element):
                panel = box
            elif box.width >= self.width * 0.9 and box.top <= self.height * 0.02 and self.height * 0.05 <= box.bottom() <= self.height * 0.25:
                band = box
        left = self.width * 0.045
        if line is not None:
            place = _Box(left=max(line.left, left), top=max(line.top - 46, 4), width=0, height=min(42, line.top - 8))
        elif panel is not None:
            place = _Box(left=max(panel.left, left), top=max(panel.top - 50, 4), width=0, height=min(44, panel.top - 8))
        elif band is not None:
            place = _Box(left=left, top=max(band.top, 0) + 2, width=0, height=band.bottom() - max(band.top, 0) - 4)
        elif any(text.is_number for text in texts):
            place = _Box(left=left, top=self.height * 0.05, width=0, height=42)
        else:
            return
        place.width = self.width - place.left * 2
        # 2) 바탕이 어두우면 흰 글자로
        ground = _ground_color(slide, region=_Box(place.left, place.top, self.width * 0.3, place.height), skipped=[])
        shape = slide.shapes.add_textbox(Pt(place.left), Pt(place.top), Pt(place.width), Pt(place.height))
        shape.name = TITLE_PLACE
        write_text(shape, [Para([Run("큰 글", min(24, round(place.height * 0.55)), "FFFFFF" if is_dark(ground) else "1F2937", is_bold=True)])], anchor="ctr")

    # 여러 장에 되풀이되는 짧은 글인지 ('○○주식회사'). 날짜 · 견본 제목 · '여기에 입력' 은 아님
    def is_kept(self, text:_Text)->bool:
        name = _squeeze(text.text)
        is_title = self.cover_text != "" and (name in self.cover_text or self.cover_text in name)
        return name in self.repeated and len(text.text) <= MAX_KEPT_CHARS and text.size <= MAX_KEPT_SIZE and not re.search(r"\d", name) \
            and SAMPLE_WORDS.search(text.text) is None and not is_title

    def has_words(self, number:int, words)->bool:
        return any(words.search(text.text) is not None for text in self.texts[number - 1])

    # 가장 큰 글 (쪽 번호 · 숫자만 있는 것은 뺌)
    def biggest(self, number:int)->_Text | None:
        texts = [text for text in self.texts[number - 1] if not text.is_number and re.search(r"[^\W\d_]", text.text) and SECTION_NUMBER.match(_squeeze(text.text)) is None]
        marked = [text for text in texts if text.is_title_mark]
        return max(marked or texts, key=lambda text: (text.size, text.box.width), default=None)

    #------------------------------------------------------------------
    # 한 장을 본문으로 쓸 수 있는지 => 위쪽에 제목이 있고 그 아래가 넓어야 함
    # -out: _Page (쓸 수 없으면 None)
    #------------------------------------------------------------------
    def read_page(self, number:int)->_Page | None:
        slide, texts = self.slides[number - 1], self.texts[number - 1]
        # 1) 제목
        heads = [text for text in texts if not text.is_number and text.box.top + text.box.height / 2 < self.height * HEADER_PART and text.box.width > self.width * 0.12
                 and text.box.height < self.height * 0.3 and re.search(r"[^\W\d_]", text.text)]
        marked = [text for text in heads if text.is_title_mark]
        title = max(marked or heads, key=lambda text: (text.size, -text.box.top), default=None)       # 같은 크기면 위에 있는 것
        if title is None or (title.size < 14 and not title.is_title_mark):
            return None

        # 2) 내용 자리 => 제목 아래부터 쪽 번호 · 바닥글 위까지
        left = min(max(title.box.left, self.width * 0.04), self.width * 0.1)
        region = _Box(left=left, top=max(title.box.bottom(), 0) + 8, width=self.width - left * 2, height=0)
        bottom = self.height * 0.94
        panel = None
        plain = []                                          # 글 없는 도형 (자리, element)
        for shape in slide.shapes:
            box = _box_of(shape, (0, 0, 1, 1))
            if box is not None and len(_texts_in(shape)) == 0:
                plain.append((box, shape._element, True))
        for owner in [slide.slide_layout, slide.slide_layout.slide_master]:
            plain += [(_box_of(shape, (0, 0, 1, 1)), shape._element, False) for shape in owner.shapes if not shape.is_placeholder and shape.left is not None]
        for box, element, is_own in plain:
            part = box.width * box.height / (self.width * self.height)
            is_box = element.tag == qn("p:sp") and _has_fill(element)
            if box.top > self.height * 0.85 and box.width > self.width * 0.3:            # 바닥의 줄 · 띠
                bottom = min(bottom, box.top - 4)
            elif box.height < self.height * 0.025 and title.box.bottom() - self.height * 0.03 <= box.top <= title.box.bottom() + self.height * 0.08:       # 제목 아래의 줄
                region.top = max(region.top, box.bottom() + 8)
            elif box.top <= self.height * 0.02 and self.height * 0.03 < box.bottom() <= self.height * 0.3 and box.width > self.width * 0.6:                 # 위쪽 띠
                region.top = max(region.top, box.bottom() + 8)
            elif is_box and PANEL_PART <= part < 0.9 and box.width >= self.width * PANEL_WIDTH and box.top > title.box.top:
                panel = box
        for text in texts:
            if text.box.top > self.height * 0.85 and (text.is_number or self.is_kept(text)):
                bottom = min(bottom, text.box.top - 2)
        if panel is not None:
            right = min(region.right(), panel.right() - INSET)
            region.left = max(region.left, panel.left + INSET)
            region.width = right - region.left
            region.top, bottom = max(region.top, panel.top + INSET), min(bottom, panel.bottom() - INSET)
        starts = [text.box.top for text in texts if text.element is not title.element and not text.in_group and text.box.top >= title.box.bottom() and text.box.inside(region) == 0
                  and text.box.width >= self.width * 0.3 and text.box.top < bottom]
        if len(starts) > 0:                                 # 견본 글이 시작하던 높이 => 배경 그림에 그려진 띠를 피함
            region.top = max(region.top, min(min(starts), title.box.bottom() + self.height * 0.1))
        region.height = bottom - region.top
        if region.width < self.width * MIN_REGION[0] or region.height < self.height * MIN_REGION[1]:
            return None

        # 3) 지울 것 · 남길 것
        page = _Page(title=title, region=region, title_box=title.box, style=None)
        covers = []                                         # 지울 도형 가운데 색이 칠해진 것의 자리
        for shape in slide.shapes:
            box = _box_of(shape, (0, 0, 1, 1))
            inner = _texts_in(shape)
            if any(text.element is title.element for text in inner):
                page.removed += [text.element for text in inner if text.element is not title.element and not self.is_kept(text)]
                continue
            if box is None or shape._element.tag == qn("p:graphicFrame"):
                page.removed.append(shape._element)
                continue
            part = box.width * box.height / (self.width * self.height)
            is_ground = part >= (0.85 if shape._element.tag == qn("p:pic") else PANEL_PART) and box.width >= self.width * PANEL_WIDTH and (len(inner) == 0 or shape._element.tag == qn("p:sp"))
            if is_ground:                                   # 바탕은 두고 글만 지움
                continue
            if any(text.is_number for text in inner) and box.top > self.height * 0.85:
                continue
            is_content = box.inside(region) >= 0.5
            if is_content or len(inner) > 0 and not all(self.is_kept(text) for text in inner):
                page.removed.append(shape._element)
                if _has_fill(shape._element):
                    covers.append(box)
            else:
                page.kept_texts += [text.text for text in inner]

        # 4) 글 상자의 본 => 색 상자 위에 있던 글은 바탕이 없어지면 안 보일 수 있어 쓰지 않음
        samples = []
        for text in texts:
            middle = _Box(left=text.box.left + text.box.width / 2, top=text.box.top + text.box.height / 2, width=0, height=0)
            is_plain = not text.in_group and text.box.inside(region) >= 0.5 and not _has_fill(text.element) and not text.is_number
            if is_plain and all(middle.inside(box) == 0 for box in covers) and len(text.text) >= 4:
                samples.append(text)
        if len(samples) > 0:
            page.style = max(samples, key=lambda text: (GUIDE_WORDS.search(text.text) is None, text.size, -text.box.top)).element
        elif panel is None and not title.in_group and not _has_fill(title.element):
            page.style = title.element                      # 제목과 같은 바탕이므로 같은 색이면 보임

        # 5) 제목의 너비 => 오른쪽에 남는 글(회사 이름)이 있으면 그 앞까지
        limit = region.right() if panel is None else max(region.right(), self.width - left)
        for text in texts:
            is_beside = text.element is not title.element and text.element not in page.removed and text.box.left > title.box.left + 40 \
                and text.box.top < title.box.bottom() and text.box.bottom() > title.box.top
            if is_beside:
                limit = min(limit, text.box.left - 8)
        page.title_box = _Box(left=title.box.left, top=title.box.top, width=max(limit - title.box.left, title.box.width if limit >= self.width * 0.9 else 60), height=title.box.height)
        if page.title_box.right() > self.width:
            page.title_box.width = self.width - page.title_box.left - 8
        return page


# 압축 안의 것 살피기 => 열기 전에 크기와 위험한 부품을 봄
def _check_package(data:bytes):
    if len(data) > MAX_FILE_BYTES:
        raise ContentError(f"양식이 너무 큽니다 ({MAX_FILE_BYTES // 1024 // 1024}MB 까지)")
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            infos = archive.infolist()
            is_big = any(info.file_size > MAX_XML_BYTES and info.filename.lower().endswith((".xml", ".rels")) for info in infos)
            if is_big or sum(info.file_size for info in infos) > MAX_TOTAL_BYTES:
                raise ContentError("양식이 너무 큽니다")
            if any(RISKY_PARTS.search(info.filename) for info in infos):
                raise ContentError("매크로나 실행 부품이 든 파일은 양식으로 쓰지 않습니다. 매크로 없는 .pptx 로 다시 저장해 주세요")
            for info in infos:
                is_design = info.filename.startswith(("ppt/slideLayouts/_rels/", "ppt/slideMasters/_rels/", "ppt/theme/_rels/"))
                if is_design and re.search(rb'<Relationship [^>]*(?:/image"[^>]*TargetMode="External"|TargetMode="External"[^>]*/image")', archive.read(info)):
                    raise ContentError("바깥 그림을 불러오는 양식이라 쓰지 않습니다. 그림을 파일 안에 넣어 다시 저장해 주세요")
    except (zipfile.BadZipFile, RuntimeError, NotImplementedError, EOFError, OSError):
        raise ContentError("파워포인트 파일을 읽을 수 없습니다. 암호가 걸렸거나 손상된 파일일 수 있습니다") from None


#----------------------------------------------------------------------
# 양식 열기 => 어느 장을 표지 · 본문 · 마무리로 쓸지 정함
# -in : path = '/…/회사양식.pptx'
# -option : body = 사용자가 고른 본문 장 번호 (default=0 → 알아서)
# -out: PptxDesign (쓸 수 없으면 ContentError)
#----------------------------------------------------------------------
def open_design(path:str, body:int=0)->PptxDesign:
    try:
        if os.path.getsize(path) > MAX_FILE_BYTES:
            raise ContentError(f"양식이 너무 큽니다 ({MAX_FILE_BYTES // 1024 // 1024}MB 까지)")
        with open(path, "rb") as f:
            data = f.read()
    except OSError as e:
        raise ContentError(f"양식 파일을 열 수 없습니다 ({e.strerror})") from None
    _check_package(data)
    try:
        reader = _Reader(data)
        return _choose(reader, data=data, name=os.path.basename(path), body=body)
    except ContentError:
        raise
    except Exception:                                       # 규격에 맞지 않는 파일은 라이브러리가 여러 오류를 냄
        raise ContentError("파워포인트 양식을 읽을 수 없습니다. 파워포인트에서 .pptx 로 다시 저장해 주세요") from None


def _choose(reader:_Reader, data:bytes, name:str, body:int)->PptxDesign:
    count = len(reader.slides)
    if count == 0 or count > MAX_SLIDES:
        raise ContentError(f"양식에는 슬라이드가 1 ~ {MAX_SLIDES}장 있어야 합니다")
    closing = count if count > 1 and reader.has_words(count, CLOSING_WORDS) else 0
    # [bong][2027-01-01] 마지막 장에 글이 하나도 없으면 꾸밈만 있는 마무리 장으로 봄 (DA-009 US14)
    if closing == 0 and count > 2 and body != count and len(reader.texts[count - 1]) == 0:
        closing = count

    # 1) 표지 후보 => 앞 두 장 가운데 목차가 아니고 글자가 가장 큰 장
    fronts = [number for number in range(1, min(count, 3)) if number != closing and not reader.has_words(number, CONTENTS_WORDS) and reader.biggest(number) is not None]
    cover = max(fronts, key=lambda number: (reader.biggest(number).size, -number), default=0)
    if cover > 0:
        reader.cover_text = _squeeze(reader.biggest(cover).text)

    # 2) 본문 후보 => 견본 글이 있고 지울 것이 적은 장이 먼저
    pages = {number: reader.read_page(number) for number in range(1, count + 1) if number != closing}
    pages = {number: page for number, page in pages.items() if page is not None}
    if len(pages) == 0:
        raise ContentError("제목이 위에 있고 그 아래가 넓게 빈 본문 장을 찾지 못해 양식으로 쓸 수 없습니다")
    chosen = body
    if body == 0:
        others = [number for number in pages if number != cover and not reader.has_words(number, CONTENTS_WORDS)] or list(pages)
        chosen = min(others, key=lambda number: (pages[number].style is None or pages[number].style is pages[number].title.element, len(pages[number].removed), number))
    if chosen not in pages:
        raise ContentError(f"{body}번 장은 본문으로 쓸 수 없습니다. 고를 수 있는 장: {', '.join(str(number) for number in pages)}")

    # 3) 표지가 본문과 같은 모양이면(조직도 세 장 등) 표지로 쓰지 않음
    if cover > 0:
        big, title = reader.biggest(cover), pages[chosen].title
        is_made_title = title.element.find(qn("p:nvSpPr") + "/" + qn("p:cNvPr")).get("name") == TITLE_PLACE       # [bong][2027-01-01] 프로그램이 만든 제목 자리와는 견주지 않음 (US14)
        is_like_body = not is_made_title and big.size <= title.size and big.box.top + big.box.height / 2 < reader.height * HEADER_PART
        if cover == chosen or is_like_body:
            cover, reader.cover_text = 0, ""
            pages[chosen] = reader.read_page(chosen)
    bodies = [number for number in pages if number != cover]
    kept = list(pages[chosen].kept_texts)
    for number in [cover, closing]:
        if number > 0:
            kept += [text.text for text in reader.texts[number - 1] if reader.is_kept(text) or number == closing and CLOSING_WORDS.search(text.text)]
    kept = [CLOSING_TEXT if CLOSING_WORDS.search(text) is not None and CHINESE.search(text) is not None else text for text in kept]
    if cover > 0 and reader.biggest(cover).size < SMALL_TITLE and reader.biggest(cover).box.top > reader.height * 0.75:       # 제목으로 바뀌는 글
        kept = [text for text in kept if _squeeze(text) != reader.cover_text or cover != closing and any(_squeeze(one.text) == reader.cover_text for one in reader.texts[closing - 1]) and closing > 0]
    kept = list(dict.fromkeys(" ".join(text.split()) for text in kept))
    return PptxDesign(data=data, name=name, slide_count=count, body=chosen, cover=cover, closing=closing, bodies=bodies, kept_lines=kept)


#######################################################################################################
# 쓰기
#######################################################################################################
# 도형에 걸린 링크 지우기
def _strip_links(root):
    for name in ["a:hlinkClick", "a:hlinkHover", "a:hlinkMouseOver"]:
        for link in list(root.iter(qn(name))):
            link.getparent().remove(link)


# 도형 지우기 (이미 묶음째 지워졌으면 그냥 넘어감)
def _remove(element):
    if element.getparent() is not None:
        element.getparent().remove(element)


# 글 상자의 글자 모양 하나 => 가장 큰 글자의 것 (기울임 · 밑줄 · 자간 · 링크는 뺌)
# -option : takes_first = True 면 첫 글의 것 (견본 글 상자에 강조색 안내 글이 섞인 것이 있음)
def _run_style(element, takes_first:bool=False):
    styles = [run.find(qn("a:rPr")) for run in element.iter(qn("a:r")) if run.find(qn("a:t")) is not None and (run.find(qn("a:t")).text or "").strip() != ""]
    styles = [style for style in styles if style is not None]
    if len(styles) == 0:
        return etree.Element(qn("a:rPr"), lang="ko-KR")
    style = copy.deepcopy(styles[0] if takes_first else max(styles, key=lambda one: int(one.get("sz", "0"))))
    for name in ["i", "u", "strike", "spc", "baseline", "dirty", "err", "altLang"]:
        style.attrib.pop(name, None)
    _strip_links(style)
    fill = style.find(qn("a:solidFill"))
    color = fill.find(qn("a:srgbClr")) if fill is not None else None
    if color is not None and color.get("val", "").upper() == GUIDE_COLOR:         # '파란 글은 지우고 쓰세요' => 양식의 기본 글자색으로
        style.remove(fill)
    style.set("lang", "ko-KR")
    return style


#----------------------------------------------------------------------
# 견본 글을 새 글로 바꾸기 => 상자 · 글꼴 · 색 · 정렬은 그대로, 자리에 들어가게 글자만 줄임
# -in : lines = ['새 제목'], width · height = 쓸 수 있는 크기 (pt)
#----------------------------------------------------------------------
def _put_text(element, lines:list, size:float, width:float, height:float):
    body = element.find(qn("p:txBody"))
    style = _run_style(element)
    first = body.find(qn("a:p"))
    settings = first.find(qn("a:pPr"))
    spacing = settings.find(qn("a:lnSpc") + "/" + qn("a:spcPct")) if settings is not None else None
    if spacing is not None and int(spacing.get("val", "100000").rstrip("%")) > 120000:          # [bong][2027-01-01] 한 줄짜리 견본의 넓은 줄 간격은 여러 줄이면 아래 글과 겹침 (US14)
        spacing.set("val", "110000")
    frame = body.find(qn("a:bodyPr"))
    for fit in ["a:normAutofit", "a:spAutoFit", "a:noAutofit"]:
        for one in frame.findall(qn(fit)):
            frame.remove(one)
    frame.set("wrap", "square")
    used = max(size, 12)
    for ratio in [1, 0.9, 0.8, 0.7, 0.6, 0.5]:
        used = max(round(size * ratio), min(size, 11))
        if sum(_line_count(text=line, size=used, width=width) for line in lines) * used * LINE_HEIGHT <= max(height, size * LINE_HEIGHT):
            break
    for paragraph in body.findall(qn("a:p")):
        body.remove(paragraph)
    for line in lines:
        paragraph = etree.SubElement(body, qn("a:p"))
        if settings is not None:
            paragraph.append(copy.deepcopy(settings))
        run = etree.SubElement(paragraph, qn("a:r"))
        shape_style = copy.deepcopy(style)
        shape_style.set("sz", str(int(used * 100)))
        run.append(shape_style)
        etree.SubElement(run, qn("a:t")).text = line


# 색들의 평균
def _average(colors:list)->str:
    rows = [[int(color[index:index + 2], 16) for index in (0, 2, 4)] for color in colors]
    return "".join(f"{round(sum(row[index] for row in rows) / len(rows)):02X}" for index in range(3))


def _set_box(element, box:_Box):
    settings = element.find(qn("p:spPr"))
    place = settings.find(qn("a:xfrm"))
    if place is None:
        place = etree.Element(qn("a:xfrm"))
        settings.insert(0, place)
    for name, values in [("a:off", {"x": box.left, "y": box.top}), ("a:ext", {"cx": box.width, "cy": box.height})]:
        one = place.find(qn(name))
        if one is None:
            one = etree.SubElement(place, qn(name))
        for key, value in values.items():
            one.set(key, str(int(value * EMU)))


# [bong][2027-01-01] 양식의 틀(배경 · 제목 · 바닥글)은 그대로 두고, 그 안의 내용은 기본 디자인(DeckWriter)의 카드 · 차트 · 도식으로 그림 (DA-009 US13)
class DesignWriter(DeckWriter):

    # -in : design = PptxDesign
    def __init__(self, finder, design:PptxDesign):
        self.design = design
        super().__init__(finder=finder)

    def _open(self):
        self.reader = _Reader(self.design.data)
        self.show = self.reader.show
        self.sources = list(self.show.slides._sldIdLst)     # 원래 장들 => 다 쓴 뒤 지움
        if self.design.cover > 0:
            self.reader.cover_text = _squeeze(self.reader.biggest(self.design.cover).text)
        self.page = self.reader.read_page(self.design.body)
        region = self.page.region
        self.space = _Space(left=region.left, top=region.top, width=region.width, height=region.height)
        self.area = _Area(left=region.left, width=region.width, lead_top=region.top, top=region.top + 4, bottom=region.top + region.height - 8)
        self.made = 0
        self.deck_title = ""
        self.recap:list = []
        self.card_pages = 0
        self.copied:list = []                               # 지금 장에 양식에서 온 도형들 => 나머지가 새로 그린 것
        self.colors, self.ground = self._read_colors()

    #------------------------------------------------------------------
    # 장 복사 => 배경 · 도형 · 그림만. 화면 전환 · 메모 · 링크 · 차트 부품은 따라오지 않음
    # -out: (새 슬라이드, {원래 도형 element: 새 element})
    #------------------------------------------------------------------
    def _copy_slide(self, number:int)->tuple:
        source = self.reader.slides[number - 1]
        slide = self.show.slides.add_slide(source.slide_layout)
        self.made += 1
        tree = slide.shapes._spTree
        for shape in list(slide.shapes):
            _remove(shape._element)
        pairs:dict = {}
        for element in source.shapes._spTree:
            if element.tag in [qn("p:nvGrpSpPr"), qn("p:grpSpPr")]:
                continue
            clone = copy.deepcopy(element)
            pairs.update(zip(element.iter(), clone.iter()))
            tree.append(clone)
        for name in ["showMasterSp"]:
            if source._element.get(name) is not None:
                slide._element.set(name, source._element.get(name))
        background = source._element.find(qn("p:cSld") + "/" + qn("p:bg"))
        if background is not None:
            slide._element.find(qn("p:cSld")).insert(0, copy.deepcopy(background))
        colors = source._element.find(qn("p:clrMapOvr"))
        if colors is not None:
            old = slide._element.find(qn("p:clrMapOvr"))
            if old is not None:
                old.getparent().replace(old, copy.deepcopy(colors))
        _strip_links(slide._element)

        # 그림만 새 장에 이어 줌. 이을 수 없는 것(영상 · 차트 · 바깥 그림)이 든 도형은 지움
        for element in list(slide._element.iter()):
            for key, value in list(element.attrib.items()):
                if not key.startswith(RELATION):
                    continue
                relation = source.part.rels[value] if value in source.part.rels else None
                if relation is not None and not relation.is_external and relation.reltype == RELATIONSHIP_TYPE.IMAGE or relation is not None and "hdphoto" in relation.reltype:
                    element.set(key, slide.part.relate_to(relation.target_part, relation.reltype))
                    continue
                owner = element
                while owner.getparent() is not None and owner.getparent() is not tree:
                    owner = owner.getparent()
                if owner.getparent() is tree:
                    _remove(owner)
                else:
                    element.attrib.pop(key)                 # 배경 등 => 이음만 끊음
        return slide, pairs

    # 장의 글마다 : 쪽 번호는 새 번호로, 남길 글은 두고, 나머지는 지움 -in : keep = 건드리지 않을 원래 element 들
    def _clean_texts(self, number:int, pairs:dict, keep:list, extra=None):
        for text in self.reader.texts[number - 1]:
            element = pairs.get(text.element)
            if element is None or element.getparent() is None or any(text.element is one for one in keep):
                continue
            if text.is_number:
                self._set_number(element)
                continue
            if self.reader.is_kept(text) or extra is not None and extra.search(text.text) is not None:
                continue
            if text.box.width * text.box.height >= self.reader.width * self.reader.height * PANEL_PART and _has_fill(text.element):
                _put_text(element, lines=[""], size=text.size, width=100, height=100)
            else:
                _remove(element)

    def _set_number(self, element):
        shown = [one for one in element.iter(qn("a:t"))]
        joined = "".join(one.text or "" for one in shown)
        changed = re.sub(r"\d+", str(self.made), joined, count=1) if re.search(r"\d", joined) else str(self.made)
        for index, one in enumerate(shown):
            one.text = changed if index == 0 else ""

    #------------------------------------------------------------------
    # 양식에 보이는 색 (DA-009 US13)
    # -out: ({'accent1': 'E60000', …}, 내용 자리의 바탕색)
    #------------------------------------------------------------------
    def _read_colors(self)->tuple:
        weights = Counter()
        whole = self.reader.width * self.reader.height
        for number in dict.fromkeys(one for one in [self.design.cover, self.design.body, self.design.closing] if one > 0):
            slide = self.reader.slides[number - 1]
            reader = ColorReader(slide)
            removed = self.page.removed if number == self.design.body else []
            for owner in [slide, slide.slide_layout, slide.slide_layout.slide_master]:
                for shape in owner.shapes:
                    box = _box_of(shape, (0, 0, 1, 1))
                    if box is None or any(shape._element is one for one in removed):
                        continue
                    part = min(box.width * box.height / whole, 1)
                    for color, share in self._colors_of(shape._element, owner=owner, reader=reader):
                        weights[color] += part * share
        body = self.reader.slides[self.design.body - 1]
        return make_palette(weights=weights, theme=ColorReader(body).names), _ground_color(body, region=self.page.region, skipped=self.page.removed)

    # 도형 하나의 색들 [(색, 몫), …] (묶음이면 안의 도형까지)
    def _colors_of(self, element, owner, reader:ColorReader)->list[tuple]:
        if element.tag == qn("p:pic"):
            blob = _blob_of(element, owner=owner)
            return reader.picture(blob) if blob is not None else []
        if element.tag == qn("p:grpSp"):
            inner = [self._colors_of(one, owner=owner, reader=reader) for one in element if one.tag in [qn("p:sp"), qn("p:pic"), qn("p:grpSp")]]
            return [(color, share / len(inner)) for rows in inner for color, share in rows]
        fills = reader.fills(element.find(qn("p:spPr")))
        return [(color, 1 / len(fills)) for color in fills]

    # 새로 그린 도형의 색을 양식의 색으로
    def _repaint_page(self, slide):
        for shape in slide.shapes:
            if any(shape._element is one for one in self.copied):
                continue
            on_ground = not shape.is_placeholder and shape.shape_type == MSO_SHAPE_TYPE.TEXT_BOX and shape.name in GROUND_TEXTS
            if on_ground and is_dark(self.ground):          # 어두운 바탕 위의 글은 하얗게
                for run in shape._element.iter(qn("a:rPr")):
                    for fill in run.findall(qn("a:solidFill")):
                        run.replace(fill, etree.fromstring(f'<a:solidFill xmlns:a="{DRAWING}">{color_xml("FFFFFF")}</a:solidFill>'))
            if shape.name == "맺는 말":                     # 비치는 띠는 바탕에 따라 안 보일 수 있어 불투명하게
                for one in list(shape._element.spPr.iter(qn("a:alpha"))):
                    one.getparent().remove(one)
                for one in shape._element.spPr.iter(qn("a:schemeClr")):
                    one.set("val", "bg2")
            repaint(shape._element, self.colors)
            if getattr(shape, "has_chart", False) and shape.has_chart:
                repaint(shape.chart._chartSpace, self.colors)

    def _text_shape(self, slide, is_first:bool):
        shape = slide.shapes.add_textbox(0, 0, 0, 0)
        shape.name = "내용"
        return shape

    def _new_page(self, title:str, has_text:bool):
        slide, pairs = self._copy_slide(self.design.body)
        head = pairs[self.page.title.element]
        for element in self.page.removed:
            _remove(pairs[element])
        self._clean_texts(number=self.design.body, pairs=pairs, keep=[self.page.title.element])
        self.copied = list(slide.shapes._spTree)
        if title == "":
            _remove(head)
            return slide
        box = self.page.title_box
        if not self.page.title.in_group:
            _set_box(head, box)
        _put_text(head, lines=[title], size=self.page.title.size, width=box.width - 14 if not self.page.title.in_group else self.page.title.box.width, height=max(box.height, self.page.title.size * LINE_HEIGHT))
        self._fix_title_color(head)
        for run in head.iter(qn("a:rPr")):
            run.set("b", "1")
        return slide

    # 견본 제목의 색이 바탕에 묻히면(흰 바탕의 연보라 등) 짙은 색으로. 색 상자 위의 제목은 두고 봄
    def _fix_title_color(self, head):
        if self.page.title.in_group or _has_fill(head) or is_dark(self.ground):
            return
        reader = ColorReader(self.reader.slides[self.design.body - 1])
        for run in head.iter(qn("a:rPr")):
            found = reader.fills(run)
            if len(found) > 0 and 1.6 < contrast(found[0], self.ground) < 4.5:            # 거의 흰 글자는 색 띠 위에 놓인 것
                old = run.find(qn("a:solidFill"))
                if old is not None:
                    run.replace(old, etree.fromstring(f'<a:solidFill xmlns:a="{DRAWING}">{color_xml(self.colors["tx2"])}</a:solidFill>'))

    # 틀에 글자로 적힌 쪽 번호들 => 그대로 두면 모든 장이 1쪽으로 보임
    def _written_numbers(self, owner)->list:
        found = []
        for shape in owner.shapes:
            is_low = not shape.is_placeholder and shape.top is not None and shape.top / EMU > self.reader.height * 0.85
            if is_low and shape.shape_type != 6 and any(text.is_number for text in _texts_in(shape)) and shape._element.find(".//" + qn("a:fld")) is None:
                found.append(shape._element)
        return found

    def _finish_page(self, slide):
        self._repaint_page(slide)
        layout = slide.slide_layout                         # 틀의 쪽 번호를 이 장으로 옮김
        shows_master = layout._element.get("showMasterSp", "1") not in ["0", "false"]
        for element in self._written_numbers(layout) + (self._written_numbers(layout.slide_master) if shows_master else []):
            element = copy.deepcopy(element)
            _number_to_field(element, number=self.made)
            slide.shapes._spTree.append(element)
        ids = set()                                         # 복사한 도형과 새 도형의 번호가 겹치지 않게
        for mark in slide._element.iter(qn("p:cNvPr")):
            number = int(mark.get("id"))
            while number in ids or number < 1:
                number = max(ids) + 1
            ids.add(number)
            mark.set("id", str(number))

    # 표지 => 표지 장이 없으면 본문 장에 제목과 부제를 씀
    # [bong][2027-01-01] -option : picture = (Picture, PictureData) 새로 만든 표지 그림 => 글을 가리지 않는 자리에 (US14)
    def add_cover(self, title:str, subtitle:list, picture:tuple | None=None):
        lines = ["".join(text for text, _ in row.runs) for row in subtitle]
        if self.design.cover == 0:
            slide = self._new_page(title=title, has_text=len(lines) > 0)
            width = self.space.width
            if picture is not None:                         # 오른쪽 절반에 그림
                width = self.space.width * 0.5
                side = Box(self.space.left + width + 16, self.space.top + 8, self.space.width - width - 16, self.space.height - 16)
                self._draw_picture(slide, picture=Picture(name=picture[0].name), data=picture[1], box=side)
            if len(lines) > 0:
                shape = self._text_shape(slide, is_first=True)
                shape.name = "부제"
                paras = [Para([Run(text, 20 if index == 0 else 15, "tx1", is_bold=is_bold) for text, is_bold in row.runs], after=8) for index, row in enumerate(subtitle)]
                self._place(shape, self.space.left, self.space.top, width, text_height(paras, width))
                write_text(shape, paras)
            self._finish_page(slide)
            return
        number = self.design.cover
        slide, pairs = self._copy_slide(number)
        for shape in self.reader.slides[number - 1].shapes:
            if shape._element.tag == qn("p:graphicFrame") and shape._element in pairs:
                _remove(pairs[shape._element])
        head = self.reader.biggest(number)

        plan = self._plan_cover(title=title, lines=lines)
        under = plan.under
        keep = [head.element] + ([under.element] if under is not None and len(lines) > 0 else [])
        self._clean_texts(number=number, pairs=pairs, keep=keep)
        self.copied = list(slide.shapes._spTree)
        if plan.head_box is not None:                       # 작은 제목 상자를 키움
            _set_box(pairs[head.element], plan.head_box)
        box = plan.head_box or head.box
        _put_text(pairs[head.element], lines=[title], size=plan.size, width=box.width - 14, height=max(box.height, plan.size * LINE_HEIGHT))
        if plan.head_box is not None:                       # 키운 제목은 굵게
            for run in pairs[head.element].iter(qn("a:rPr")):
                run.set("b", "1")
        if len(lines) > 0 and under is not None:
            if plan.under_box is not None:
                _set_box(pairs[under.element], plan.under_box)
            _put_text(pairs[under.element], lines=lines, size=under.size, width=under.box.width - 14, height=max(under.box.height, under.size * LINE_HEIGHT * len(lines)))
        elif len(lines) > 0:
            element = copy.deepcopy(pairs[head.element])
            slide.shapes._spTree.append(element)
            self.copied.append(element)
            _set_box(element, plan.under_box)
            _put_text(element, lines=lines, size=plan.under_size, width=plan.under_box.width - 14, height=plan.under_box.height)
        if plan.color != "":
            for element in [pairs[head.element]] + ([self.copied[-1]] if len(lines) > 0 else []):
                for run in element.iter(qn("a:rPr")):
                    for old in run.findall(qn("a:solidFill")):
                        run.remove(old)
                    run.insert(0, etree.fromstring(f'<a:solidFill xmlns:a="{DRAWING}">{color_xml(plan.color)}</a:solidFill>'))
                for settings in element.iter(qn("a:pPr")):
                    settings.set("algn", "ctr")
        place = self._cover_picture_place(plan, data=picture[1]) if picture is not None else None
        if place is not None:
            left, top, width, height = place
            shape = slide.shapes.add_picture(io.BytesIO(picture[1].data), Pt(left), Pt(top), Pt(width), Pt(height))
            shape.line.color.rgb, shape.line.width = RGBColor(255, 255, 255), Pt(4)
            self._name_picture(shape, picture=picture[0], data=picture[1])
        self._finish_page(slide)

    #------------------------------------------------------------------
    # [bong][2027-01-01] 표지의 글 자리 정하기 (DA-009 US14)
    # => 견본 제목이 본문만큼 작은 양식은 새 제목이 들어가며 더 작아졌음. 아래의 빈 곳까지 상자를 늘려 크게 씀
    #------------------------------------------------------------------
    def _plan_cover(self, title:str, lines:list)->_CoverPlan:
        number = self.design.cover
        head, texts = self.reader.biggest(number), self.reader.texts[number - 1]
        # 1) 부제 자리 => 제목 바로 아래의 견본 글. 없으면 제목 상자를 본떠 만듦
        unders = [text for text in texts if text.element is not head.element and not text.is_number and not self.reader.is_kept(text)
                  and head.box.top + head.box.height * 0.6 <= text.box.top <= head.box.bottom() + self.reader.height * 0.25 and text.size >= 11 and text.box.width >= self.reader.width * 0.2]
        under = min(unders, key=lambda text: text.box.top, default=None)
        plan = _CoverPlan(size=head.size, under=under)
        if self._is_foot_text(head):
            return self._plan_empty_cover(title=title, lines=lines, plan=plan)
        kept = [text.box for text in texts if text.element is not head.element and (under is None or text.element is not under.element) and self.reader.is_kept(text)]

        # 2) 작은 제목 키우기 => 아래의 남는 글 · 작은 도형에 닿지 않는 데까지
        if head.size < SMALL_TITLE and not head.in_group and not _has_fill(head.element):
            marks = [box for shape in self.reader.slides[number - 1].shapes for box in [_box_of(shape, (0, 0, 1, 1))]
                     if box is not None and box.width * box.height < self.reader.width * self.reader.height * 0.25 and all(shape._element is not text.element for text in [head, under] if text is not None)]
            below = [box.top for box in kept + marks if box.top >= head.box.bottom() - 2 and box.left < head.box.right() and box.right() > head.box.left]
            limit = min(below + [self.reader.height * 0.9]) - 10
            under_height = max(under.box.height, under.size * LINE_HEIGHT * len(lines)) if under is not None and len(lines) > 0 else 14 * LINE_HEIGHT * len(lines) + SPACE_AFTER * 2
            # [bong][2027-01-01] 좁은 견본 상자는 화면의 절반까지 넓힘 => 제목이 세 줄로 잘게 꺾이지 않게. 옆에 다른 것이 있으면 그 앞까지 (US18)
            sides = [box.left for box in kept + marks if box.left >= head.box.right() - 2 and box.top < limit and box.bottom() > head.box.top]
            right = min(sides + [self.reader.width * WIDE_TITLE]) - 10
            is_left = head.box.left < self.reader.width * 0.3 and all(one.get("algn", "l") in ["l", "just"] for one in head.element.iter(qn("a:pPr")))
            wide = max(head.box.width, right - head.box.left) if is_left else head.box.width
            room, width = limit - head.box.top - under_height - 6, wide - 14
            for size in COVER_SIZES:
                count = _line_count(text=title, size=size, width=width)
                has_long_word = any(_line_count(text=word, size=size, width=width) > 1 for word in title.split())
                if size > head.size and count <= 4 and count * size * LINE_HEIGHT <= room and not has_long_word:
                    plan.size = size
                    plan.head_box = _Box(left=head.box.left, top=head.box.top, width=wide, height=count * size * LINE_HEIGHT + 8)
                    break

        # 3) 부제 자리
        box = plan.head_box or head.box
        if under is not None and plan.head_box is not None:
            plan.under_box = _Box(left=under.box.left, top=max(under.box.top, box.bottom() + 6), width=under.box.width, height=under.box.height)
        elif under is None and len(lines) > 0:
            plan.under_size = min(max(round(plan.size * 0.5), 12), 18)
            height = plan.under_size * LINE_HEIGHT * len(lines) + SPACE_AFTER * 2
            top = box.bottom() + 6
            for shape in self.reader.slides[number - 1].shapes:                 # 제목을 두른 테두리에 부제가 걸치면 테두리 아래로
                frame = _box_of(shape, (0, 0, 1, 1))
                if frame is not None and shape._element is not head.element and box.inside(frame) > 0.8 and frame.height < self.reader.height * 0.8 and top + height > frame.bottom() - 6:
                    top = frame.bottom() + 8
            plan.under_box = _Box(left=box.left, top=min(top, self.reader.height - height - 4), width=box.width, height=height)
        plan.taken = [box] + kept + ([plan.under_box or under.box] if len(lines) > 0 else [])
        return plan

    # 표지의 글이 맨 아래의 작은 기관 이름뿐인지 => 제목 자리가 아님
    def _is_foot_text(self, head:_Text)->bool:
        return head.size < SMALL_TITLE and head.box.top > self.reader.height * 0.75 and not head.in_group

    # 글이 없는 표지 => 가운데에 제목과 부제. 가운데에 색 상자 · 동그라미가 있으면 그 안에
    def _plan_empty_cover(self, title:str, lines:list, plan:_CoverPlan)->_CoverPlan:
        slide = self.reader.slides[self.design.cover - 1]
        width, height = self.reader.width, self.reader.height
        room = _Box(left=width * 0.14, top=height * 0.26, width=width * 0.72, height=height * 0.42)
        for shape in slide.shapes:
            box = _box_of(shape, (0, 0, 1, 1))
            is_middle = box is not None and abs(box.left + box.width / 2 - width / 2) < width * 0.1 and abs(box.top + box.height / 2 - height / 2) < height * 0.12
            if is_middle and box.width >= width * 0.3 and box.height >= height * 0.35 and _has_fill(shape._element):
                room = _Box(left=box.left + box.width * 0.13, top=box.top + box.height * 0.2, width=box.width * 0.74, height=box.height * 0.6)
        under_height = plan.under_size * LINE_HEIGHT * len(lines) + SPACE_AFTER * 2 if len(lines) > 0 else 0
        for size in [36] + COVER_SIZES:
            count = _line_count(text=title, size=size, width=room.width - 14)
            if count <= 3 and count * size * LINE_HEIGHT + 8 + under_height <= room.height:
                break
        title_height = count * size * LINE_HEIGHT + 8
        top = room.top + max(room.height - title_height - under_height, 0) / 2
        plan.size, plan.under = size, None
        plan.head_box = _Box(left=room.left, top=top, width=room.width, height=title_height)
        plan.under_box = _Box(left=room.left, top=top + title_height + 4, width=room.width, height=under_height)
        plan.color = "FFFFFF" if is_dark(_ground_color(slide, region=plan.head_box, skipped=[])) else self.colors["tx2"]
        plan.taken = [_Box(left=0, top=room.top, width=width, height=room.height)]           # 가운데가 글이라 그림은 본문으로
        return plan

    # 표지 그림을 놓을 자리 -in : data = PictureData -out: (왼쪽, 위, 너비, 높이) 또는 None
    def _cover_picture_place(self, plan:_CoverPlan, data)->tuple | None:
        slide = self.reader.slides[self.design.cover - 1]
        ground = None                                       # 화면을 다 덮는 그림 => 그 안의 견본 삽화 자리를 찾음
        for owner in [slide, slide.slide_layout, slide.slide_layout.slide_master]:
            for shape in owner.shapes:
                box = _box_of(shape, (0, 0, 1, 1))
                is_whole = box is not None and box.width >= self.reader.width * 0.95 and box.height >= self.reader.height * 0.95
                if ground is None and is_whole and shape._element.tag == qn("p:pic"):
                    ground = _blob_of(shape._element, owner=owner)
        taken = [(box.left, box.top, box.right(), box.bottom()) for box in plan.taken]
        return find_picture_place(width=self.reader.width, height=self.reader.height, taken=taken, ground=ground, ratio=data.width / data.height)

    def _can_show_cover(self, title:str, subtitle:list, picture)->bool:
        if self.design.cover == 0:
            return True
        lines = ["".join(text for text, _ in row.runs) for row in subtitle]
        return self._cover_picture_place(self._plan_cover(title=title, lines=lines), data=self._load(picture)) is not None

    # 마무리 글 => 양식의 본문 장에 크게. 양식의 '감사합니다' 장은 그 뒤에 따로 붙음
    # => 맺는 말이 한두 문장뿐이면 그 아래에 장마다의 핵심 문장을 모아 보여 줌 (새로 지어낸 말은 없음)
    def _add_closing(self, title:str, rows:list):
        is_plain = all(row.level < 0 and not row.is_heading for row in rows)
        if is_plain and 3 <= len(self.recap) <= 6 and all(lead != "" for _, lead in self.recap):
            lead = _Row(runs=[run for row in rows for run in row.runs + [(" ", False)]])
            points = [_Row(runs=[(name, True), (f": {sentence}", False)], level=0, marker="•") for name, sentence in self.recap]
            # [bong][2027-01-01] 맺는 말이 두 문장이면 첫 문장은 위, 나머지는 아래 띠로 (US18)
            sentences = [_Row(runs=runs) for runs in split_sentences(lead.runs)]
            for shown in [[lead] + points, sentences[:1] + points + sentences[1:]]:
                if self._compose(title=title, visual=None, rows=shown):
                    return
        if not self._compose(title=title, visual=None, rows=rows):
            self.add_page(title=title, pieces=[_Piece(content=rows, kind="text", size=18, height=self.space.height)], has_header=True)

    def _copy_closing(self):
        number = self.design.closing
        slide, pairs = self._copy_slide(number)
        self._clean_texts(number=number, pairs=pairs, keep=[], extra=CLOSING_WORDS)
        for text in self.reader.texts[number - 1]:          # [bong][2027-01-01] 외국어 인사는 우리말로 (US14)
            element = pairs.get(text.element)
            if CLOSING_WORDS.search(text.text) is not None and CHINESE.search(text.text) is not None and element is not None and element.getparent() is not None:
                _put_text(element, lines=[CLOSING_TEXT], size=text.size, width=text.box.width, height=text.box.height)
        self.copied = list(slide.shapes._spTree)
        if not self.reader.has_words(number, CLOSING_WORDS):                    # [bong][2027-01-01] 꾸밈만 있는 마무리 장 (US14)
            self._add_closing_text(slide, source=self.reader.slides[number - 1])
        self._finish_page(slide)

    # 꾸밈 아래(없으면 가운데)에 '감사합니다'
    def _add_closing_text(self, slide, source):
        whole = self.reader.width * self.reader.height
        boxes = [box for box in [_box_of(shape, (0, 0, 1, 1)) for shape in source.shapes] if box is not None and 0 < box.width * box.height < whole * PANEL_PART]
        bottom = max((box.bottom() for box in boxes), default=0)
        height = 64
        top = bottom + 18 if 0 < bottom <= self.reader.height - height - 40 else (self.reader.height - height) / 2
        place = _Box(left=self.reader.width * 0.1, top=top, width=self.reader.width * 0.8, height=height)
        middle = _Box(left=self.reader.width * 0.35, top=top, width=self.reader.width * 0.3, height=height)
        color = "FFFFFF" if is_dark(_ground_color(source, region=middle, skipped=[])) else self.colors["tx2"]
        shape = slide.shapes.add_textbox(Pt(place.left), Pt(place.top), Pt(place.width), Pt(place.height))
        shape.name = "마무리 인사"
        write_text(shape, [Para([Run(CLOSING_TEXT, 36, color, is_bold=True)], align="ctr")], anchor="ctr")

    #------------------------------------------------------------------
    # [bong][2027-01-01] 맨 끝 장 (US14) => 양식의 마무리 장, 없으면 표지를 본떠서, 표지도 없으면 본문 장 가운데에 인사
    #------------------------------------------------------------------
    def _add_ending(self, has_closing:bool, is_deck:bool):
        if self.design.closing > 0:
            self._copy_closing()
        elif is_deck and self.design.cover > 0:
            self.add_cover(title=CLOSING_TEXT, subtitle=[])
        elif is_deck:
            slide = self._new_page(title="", has_text=False)
            shape = slide.shapes.add_textbox(Pt(self.space.left), Pt(self.space.top), Pt(self.space.width), Pt(self.space.height))
            shape.name = "마무리 인사"
            write_text(shape, [Para([Run(CLOSING_TEXT, 36, "FFFFFF" if is_dark(self.ground) else self.colors["tx2"], is_bold=True)], align="ctr")], anchor="ctr")
            self._finish_page(slide)

    def write(self, text:str):
        super().write(text)
        # 1) 원래 장 지우기 => 견본 글 · 메모 · 쓰지 않은 그림이 파일에 남지 않게
        for one in self.sources:
            self.show.part.drop_rel(one.rId)
            self.show.slides._sldIdLst.remove(one)
        # 2) 지운 장을 가리키던 목록(구역 · 재구성한 쇼)
        root = self.show.part._element
        for tag in ["{http://schemas.microsoft.com/office/powerpoint/2010/main}sectionLst", qn("p:custShowLst")]:
            for one in list(root.iter(tag)):
                owner = one.getparent()
                owner.remove(one)
                if owner.tag == qn("p:ext"):
                    owner.getparent().remove(owner)
        for one in root.findall(qn("p:extLst")):
            if len(one) == 0:
                root.remove(one)
        # 3) 틀에 걸린 링크 · 양식을 만든 사람 · 작은 그림
        for master in self.show.slide_masters:
            for owner in [master] + list(master.slide_layouts):
                _strip_links(owner._element)
                for element in self._written_numbers(owner):             # _finish_page 가 장마다 옮겨 적음
                    _remove(element)
                for key, relation in list(owner.part.rels.items()):
                    if relation.reltype == RELATIONSHIP_TYPE.HYPERLINK:
                        owner.part.rels.pop(key)
        package = self.show.part.package
        for key, relation in list(package._rels.items()):
            if relation.reltype.endswith(("/thumbnail", "/custom-properties", "/extended-properties")):
                package._rels.pop(key)
        now = datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None)
        properties = self.show.core_properties
        title = properties.title if self.made > 0 else ""
        for name in ["subject", "keywords", "comments", "category", "content_status", "identifier", "version", "language"]:
            setattr(properties, name, "")
        properties.author, properties.last_modified_by, properties.title = "deepagent", "deepagent", title
        properties.created = properties.modified = now
        properties.revision = 1
