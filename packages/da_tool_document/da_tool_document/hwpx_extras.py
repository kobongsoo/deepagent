#----------------------------------------------------------------------
# 한글(.hwpx)에 차트 · 그림 · 도식 넣기 (DA-009 US10)
# - hwpx_file.py 는 커넥터에 그대로 복사해 쓰는 파일이라 고치지 않고, 여기서 이어받아 더한다
# - 차트 : 한글 차트(hp:chart)로 넣고, 바로 아래에 숫자 표도 둔다
#   => 차트를 못 그리는 옛 한글이나 다른 프로그램에서도 숫자가 보이게
# - 도식 : 칸에 색을 넣은 표
# - 구조 출처 : 한글이 만든 차트 · 그림이 든 hwpx 를 풀어 봄 (2027-01-01)
#
# 호출 예시
# data = rich_to_hwpx(text="[도식: 흐름] 절차\n1. 신청\n2. 승인", finder=PictureFinder(pictures={}, folders=[]))
#----------------------------------------------------------------------
import re

from lxml import etree

from . import hwpx_file as base
from .check_marks import HwpxCheckChars, mark_hwpx_file, mark_hwpx_runs       # [bong][2027-01-01] DA-046
from .diagram import Diagram, document_grid
from .md_blocks import Heading, Table, parse_markdown
from .office_parts import make_zip, xml_text
from .pptx_extras import AI_MADE_TEXT, Chart, Picture, PictureFinder, find_extras, load_picture

__all__ = ["rich_to_hwpx"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
CHART_SPACE = "http://schemas.openxmlformats.org/drawingml/2006/chart"
CHART_HEIGHT = int(base.TEXT_WIDTH * 0.55)
MAX_PICTURE_HEIGHT = 30000                    # 300pt
PIXEL = 75                                    # 점 하나 = 0.75pt
# 더하는 모양 번호 (hwpx_file.py 의 번호 다음부터)
FILL_HEAD, FILL_BOX, FILL_GAP = 4, 5, 6
CHAR_HEAD, CHAR_SMALL, CHAR_HEAD_SMALL, CHAR_ARROW = 6, 7, 8, 9
PARA_CENTER, PARA_CENTER_TITLE = 6, 7
NAVY, PALE = "#1F3A5F", "#EEF2F7"
CELL_STYLES = {"head": (FILL_HEAD, CHAR_HEAD, CHAR_HEAD_SMALL), "box": (FILL_BOX, base.CHAR_BOLD, CHAR_SMALL),
               "arrow": (FILL_GAP, CHAR_ARROW, CHAR_ARROW), "gap": (FILL_GAP, base.CHAR_NORMAL, base.CHAR_NORMAL)}


#######################################################################################################
# header.xml 에 모양 더하기
#######################################################################################################
# 목록 끝에 항목을 더하고 개수를 맞춤 -in : tag = 'borderFills', items = ['<hh:borderFill …>', …]
def _add_items(header:str, tag:str, items:list)->str:
    count = int(re.search(rf'<hh:{tag} itemCnt="(\d+)"', header).group(1))
    header = header.replace(f'<hh:{tag} itemCnt="{count}"', f'<hh:{tag} itemCnt="{count + len(items)}"', 1)
    return header.replace(f'</hh:{tag}>', "".join(items) + f'</hh:{tag}>', 1)


def _header_xml()->str:
    def fill(fill_id:int, color:str)->str:
        xml = base._border_fill_xml(border_id=fill_id, border_type="SOLID")
        return xml.replace('faceColor="none"', f'faceColor="{color}"').replace('width="0.12 mm" color="#000000"', f'width="0.3 mm" color="{NAVY}"')

    def char(char_id:int, height:int, is_bold:bool, color:str)->str:
        return base._char_property_xml(char_id=char_id, height=height, is_bold=is_bold).replace('textColor="#000000"', f'textColor="{color}"')

    header = base._header_xml()
    header = _add_items(header, "borderFills", [fill(FILL_HEAD, NAVY), fill(FILL_BOX, PALE), base._border_fill_xml(border_id=FILL_GAP, border_type="NONE")])
    header = _add_items(header, "charProperties", [char(CHAR_HEAD, 1000, True, "#FFFFFF"), char(CHAR_SMALL, 900, False, "#000000"),
                                                   char(CHAR_HEAD_SMALL, 900, False, "#FFFFFF"), char(CHAR_ARROW, 1000, False, NAVY)])
    return _add_items(header, "paraProperties", [
        base._para_property_xml(para_id=PARA_CENTER, align="CENTER", keep_with_next=False, line_spacing=130),
        base._para_property_xml(para_id=PARA_CENTER_TITLE, align="CENTER", keep_with_next=True, before=400, after=300)])


#######################################################################################################
# 본문
#######################################################################################################
# 글자처럼 문단 안에 놓는 자리 (표 · 그림 · 차트가 같음)
def _place_xml(width:int, height:int)->str:
    return (f'<hp:sz width="{width}" widthRelTo="ABSOLUTE" height="{height}" heightRelTo="ABSOLUTE" protect="0"/>'
            '<hp:pos treatAsChar="1" affectLSpacing="0" flowWithText="1" allowOverlap="0" holdAnchorAndSO="0" vertRelTo="PARA" '
            'horzRelTo="PARA" vertAlign="TOP" horzAlign="LEFT" vertOffset="0" horzOffset="0"/>'
            '<hp:outMargin left="0" right="0" top="0" bottom="0"/>')


class _RichWriter(base._SectionWriter):

    # -in : finder = PictureFinder (넣어도 되는 그림 찾기)
    def __init__(self, finder:PictureFinder):
        super().__init__()
        self.finder = finder
        self.files:list = []                                # 함께 묶을 파일 [(이름, 내용, 압축할지), …]
        self.items:list = []                                # content.hpf 에 적을 것
        self.chart_count:int = 0
        self.picture_count:int = 0

    def _next_id(self)->int:
        self.next_table_id += 1
        return self.next_table_id - 1

    #------------------------------------------------------------------
    # 차트 => 한글 차트는 오피스 차트와 같은 XML 을 씀. 엑셀 조각은 이을 자리가 없어 뺌 (숫자는 차트 XML 안에도 있음)
    #------------------------------------------------------------------
    def _add_chart(self, chart:Chart):
        from .docx_extras import chart_parts                # python-pptx 는 차트가 있을 때만 불러옴
        self.chart_count += 1
        root, _ = chart_parts(chart)
        for element in root.findall(f'{{{CHART_SPACE}}}externalData'):
            root.remove(element)
        name = f'Chart/chart{self.chart_count}.xml'
        self.files.append((name, etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True), True))
        drawing = ('<hp:switch><hp:case hp:required-namespace="http://www.hancom.co.kr/hwpml/2016/ooxmlchart">'
                   f'<hp:chart id="{self._next_id()}" zOrder="0" numberingType="PICTURE" textWrap="TOP_AND_BOTTOM" textFlow="BOTH_SIDES" '
                   f'lock="0" dropcapstyle="None" chartIDRef="{name}">' + _place_xml(width=base.TEXT_WIDTH, height=CHART_HEIGHT) +
                   '</hp:chart></hp:case></hp:switch>')
        self.paragraphs.append((PARA_CENTER_TITLE, [f'<hp:run charPrIDRef="{base.CHAR_NORMAL}">{drawing}</hp:run>']))
        self.add_block(Table(rows=chart.rows))

    def _add_picture(self, picture:Picture):
        data = load_picture(self.finder.find(picture.name))
        self.picture_count += 1
        kind = "jpg" if data.data[:2] == b"\xff\xd8" else "png"
        item_id = f'image{self.picture_count}'
        self.files.append((f'BinData/{item_id}.{kind}', data.data, False))
        self.items.append(f'<opf:item id="{item_id}" href="BinData/{item_id}.{kind}" media-type="image/{kind}" isEmbeded="1"/>')

        # 1) 크기 => 본문 너비 안, 작은 그림은 두 배까지만
        width = min(base.TEXT_WIDTH, data.width * PIXEL * 2)
        height = int(width * data.height / data.width)
        if height > MAX_PICTURE_HEIGHT:
            width, height = int(MAX_PICTURE_HEIGHT * data.width / data.height), MAX_PICTURE_HEIGHT
        real_width, real_height = data.width * PIXEL, data.height * PIXEL
        alt_text = picture.description or picture.name
        if data.is_ai_made:                                 # DA-045 FR-018
            alt_text = f'{AI_MADE_TEXT} — {alt_text}'

        # 2) 그림 요소
        same = 'e1="1" e2="0" e3="0" e4="0" e5="1" e6="0"'
        drawing = (f'<hp:pic id="{self._next_id()}" zOrder="0" numberingType="PICTURE" textWrap="TOP_AND_BOTTOM" textFlow="BOTH_SIDES" lock="0" '
                   'dropcapstyle="None" href="" groupLevel="0" instid="0" reverse="0"><hp:offset x="0" y="0"/>'
                   f'<hp:orgSz width="{width}" height="{height}"/><hp:curSz width="{width}" height="{height}"/>'
                   '<hp:flip horizontal="0" vertical="0"/>'
                   f'<hp:rotationInfo angle="0" centerX="{width // 2}" centerY="{height // 2}" rotateimage="1"/>'
                   f'<hp:renderingInfo><hc:transMatrix {same}/><hc:scaMatrix {same}/><hc:rotMatrix {same}/></hp:renderingInfo>'
                   f'<hp:imgRect><hc:pt0 x="0" y="0"/><hc:pt1 x="{width}" y="0"/><hc:pt2 x="{width}" y="{height}"/><hc:pt3 x="0" y="{height}"/></hp:imgRect>'
                   f'<hp:imgClip left="0" right="{real_width}" top="0" bottom="{real_height}"/><hp:inMargin left="0" right="0" top="0" bottom="0"/>'
                   f'<hp:imgDim dimwidth="{real_width}" dimheight="{real_height}"/>'
                   f'<hc:img binaryItemIDRef="{item_id}" bright="0" contrast="0" effect="REAL_PIC" alpha="0"/><hp:effects/>'
                   + _place_xml(width=width, height=height) + f'<hp:shapeComment>{xml_text(alt_text)}</hp:shapeComment></hp:pic>')
        has_note = picture.description != ""
        self.paragraphs.append((PARA_CENTER_TITLE if has_note else PARA_CENTER, [f'<hp:run charPrIDRef="{base.CHAR_NORMAL}">{drawing}</hp:run>']))
        if has_note:
            self.paragraphs.append((PARA_CENTER, [base._run_xml(text=picture.description, char_id=CHAR_SMALL)]))

    #------------------------------------------------------------------
    # 도식 => 상자 칸에만 색과 선이 있는 표
    #------------------------------------------------------------------
    def _add_diagram(self, diagram:Diagram):
        if diagram.title != "":
            self.paragraphs.append((PARA_CENTER_TITLE, [base._run_xml(text=diagram.title, char_id=base.CHAR_BOLD)]))
        rows, weights = document_grid(diagram)
        widths = [int(base.TEXT_WIDTH * weight / sum(weights)) for weight in weights]
        widths[-1] += base.TEXT_WIDTH - sum(widths)
        row_parts:list = []
        total_height = 0
        for row_index, row in enumerate(rows):
            line_count = max(1 + len(cell.notes) for cell in row)
            height = base.CELL_HEIGHT if row_index % 2 == 1 and diagram.kind != "흐름" else 1000 + 1400 * line_count
            total_height += height
            cells, place = [], 0
            for cell in row:
                cells.append(self._cell_xml(cell=cell, column=place, row=row_index, width=sum(widths[place:place + cell.span]), height=height))
                place += cell.span
            row_parts.append('<hp:tr>' + "".join(cells) + '</hp:tr>')
        table = (f'<hp:tbl id="{self._next_id()}" zOrder="0" numberingType="TABLE" textWrap="TOP_AND_BOTTOM" textFlow="BOTH_SIDES" lock="0" '
                 f'dropcapstyle="None" pageBreak="NONE" repeatHeader="0" rowCnt="{len(rows)}" colCnt="{len(widths)}" cellSpacing="0" '
                 f'borderFillIDRef="{FILL_GAP}" noAdjust="0">' + _place_xml(width=base.TEXT_WIDTH, height=total_height) +
                 f'<hp:inMargin left="{base.CELL_MARGIN_SIDE}" right="{base.CELL_MARGIN_SIDE}" top="{base.CELL_MARGIN_TOP_BOTTOM}" '
                 f'bottom="{base.CELL_MARGIN_TOP_BOTTOM}"/>' + "".join(row_parts) + '</hp:tbl>')
        self.paragraphs.append((base.PARA_BODY, [f'<hp:run charPrIDRef="{base.CHAR_NORMAL}">{table}</hp:run>']))

    def _cell_xml(self, cell, column:int, row:int, width:int, height:int)->str:
        fill_id, char_id, note_char_id = CELL_STYLES[cell.style]
        paragraphs = [base._run_xml(text=cell.text, char_id=char_id)] + [base._run_xml(text=note, char_id=note_char_id) for note in cell.notes]
        body = "".join(f'<hp:p id="2147483648" paraPrIDRef="{PARA_CENTER}" styleIDRef="0" pageBreak="0" columnBreak="0" merged="0">{run}</hp:p>' for run in paragraphs)
        return (f'<hp:tc name="" header="0" hasMargin="0" protect="0" editable="0" dirty="0" borderFillIDRef="{fill_id}">'
                '<hp:subList id="" textDirection="HORIZONTAL" lineWrap="BREAK" vertAlign="CENTER" linkListIDRef="0" linkListNextIDRef="0" '
                f'textWidth="0" textHeight="0" hasTextRef="0" hasNumRef="0">{body}</hp:subList>'
                f'<hp:cellAddr colAddr="{column}" rowAddr="{row}"/><hp:cellSpan colSpan="{cell.span}" rowSpan="1"/>'
                f'<hp:cellSz width="{width}" height="{height}"/>'
                f'<hp:cellMargin left="{base.CELL_MARGIN_SIDE}" right="{base.CELL_MARGIN_SIDE}" top="{base.CELL_MARGIN_TOP_BOTTOM}" '
                f'bottom="{base.CELL_MARGIN_TOP_BOTTOM}"/></hp:tc>')

    # [덮어씀] 차트 · 그림 · 도식은 여기서, 나머지는 원래 방식으로
    def add_block(self, block):
        if isinstance(block, Chart):
            self._add_chart(block)
        elif isinstance(block, Picture):
            self._add_picture(block)
        elif isinstance(block, Diagram):
            self._add_diagram(block)
        else:
            super().add_block(block)


#----------------------------------------------------------------------
# Markdown 글 → 한글 파일 내용 (차트 · 그림 · 도식까지)
# -in : text = Markdown 글, finder = PictureFinder
# -out: data:bytes (넣을 수 없는 글자면 ValueError, 틀린 차트 · 없는 그림이면 ContentError)
#       차트 · 그림 · 도식이 하나도 없으면 hwpx_file.py 가 만든 것과 똑같은 파일
#----------------------------------------------------------------------
def rich_to_hwpx(text:str, finder:PictureFinder)->bytes:
    blocks = find_extras(parse_markdown(text=text))
    if not any(isinstance(block, (Chart, Picture, Diagram)) for block in blocks):
        return mark_hwpx_file(base.markdown_to_hwpx(text=text), has_color=True)           # [bong][2027-01-01] [확인 필요] 에 색 (DA-046)
    writer = _RichWriter(finder=finder)
    for block in blocks:
        writer.add_block(block)
    title = next((block.text for block in blocks if isinstance(block, Heading)), "")
    content = base._content_hpf(title=title).replace('</opf:manifest>', "".join(writer.items) + '</opf:manifest>', 1)
    # [bong][2027-01-01] [확인 필요] 를 눈에 띄게 => 쓴 글자 모양이 header 에 더해짐 (DA-046)
    chars = HwpxCheckChars(header=_header_xml())
    section = mark_hwpx_runs(xml=writer.section_xml(), chars=chars)
    entries = [("mimetype", base.MIMETYPE, False),
               ("version.xml", base.VERSION_XML.encode("utf-8"), True),
               ("Contents/header.xml", chars.header.encode("utf-8"), True),
               ("Contents/section0.xml", section.encode("utf-8"), True)]
    entries += writer.files
    entries += [("settings.xml", base.SETTINGS_XML.encode("utf-8"), True),
                ("META-INF/container.xml", base.CONTAINER_XML.encode("utf-8"), True),
                ("META-INF/manifest.xml", base.MANIFEST_XML.encode("utf-8"), True),
                ("Contents/content.hpf", content.encode("utf-8"), True)]
    return make_zip(entries=entries)
