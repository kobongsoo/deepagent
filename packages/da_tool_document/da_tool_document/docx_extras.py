#----------------------------------------------------------------------
# 워드(.docx)에 차트 · 그림 · 도식 넣기 (DA-009 US10)
# - 차트 : 파워포인트에 넣는 것과 똑같은 차트를 만들어 워드 안으로 옮김 => 모양이 같고, [데이터 편집] 으로 숫자를 고칠 수 있음
# - 도식 : 칸에 색을 넣은 표 => 글을 고칠 수 있음
# - 차트 · 그림 · 도식이 없는 글은 docx_file.py 만 쓴 것과 같은 파일이 됨
#
# 호출 예시
# data = rich_to_docx(text="# 매출\n[차트: 막대] 월별\n| 월 | 매출 |\n|---|---|\n| 1월 | 120 |", finder=PictureFinder(pictures={}, folders=[]))
#----------------------------------------------------------------------
import io

from docx.enum.table import WD_TABLE_ALIGNMENT, WD_CELL_VERTICAL_ALIGNMENT       # pip install python-docx
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.opc.constants import RELATIONSHIP_TYPE
from docx.opc.packuri import PackURI
from docx.opc.part import Part
from docx.oxml import parse_xml
from docx.oxml.ns import qn
from docx.shared import Emu, Pt, RGBColor
from lxml import etree

from .check_marks import mark_docx_runs       # [bong][2027-01-01] DA-046
from .diagram import Diagram, document_grid
from .docx_file import _DocxWriter
from .md_blocks import parse_markdown
from .pptx_extras import AI_MADE_TEXT, Chart, Picture, PictureFinder, find_extras, load_picture

__all__ = ["chart_parts", "rich_to_docx"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
CHART_TYPE = "application/vnd.openxmlformats-officedocument.drawingml.chart+xml"
SHEET_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
CHART_HEIGHT_RATE = 0.55                      # 너비에 대한 차트 높이
CHART_TEXT_RATE = 0.7                         # 파워포인트 글자(14)를 문서 글자(10)로
MAX_PICTURE_HEIGHT = Pt(300)                  # 그림 하나가 한 쪽을 다 차지하지 않게
SMALL_SIZE = Pt(9)                            # 그림 설명 · 상자 안 설명
CELL_FILLS = {"head": "1F3A5F", "box": "EEF2F7"}
LINE_COLOR = "1F3A5F"


#----------------------------------------------------------------------
# 차트 → 차트 XML 과 딸린 엑셀 (워드 · 한글이 함께 씀)
# -in : chart = Chart
# -out: (root = 차트 XML 나무, workbook:bytes = 숫자가 든 엑셀)
#----------------------------------------------------------------------
def chart_parts(chart:Chart)->tuple:
    from .pptx_file import _PptxWriter                      # python-pptx 는 차트가 있을 때만 불러옴

    writer = _PptxWriter(finder=PictureFinder(pictures={}, folders=[]))
    slide = writer.show.slides.add_slide(writer.show.slide_layouts[6])
    writer._add_chart(slide, chart=chart, top=0, height=300)
    part = slide.shapes[-1].chart.part
    root = etree.fromstring(etree.tostring(part._element))
    for element in root.iter():                             # 글자 크기를 문서에 맞게
        if element.get("sz") is not None and element.get("sz").isdigit():
            element.set("sz", str(round(int(element.get("sz")) * CHART_TEXT_RATE / 50) * 50))
    return root, part.chart_workbook.xlsx_part.blob


class _RichWriter(_DocxWriter):

    # -in : finder = PictureFinder (넣어도 되는 그림 찾기)
    def __init__(self, finder:PictureFinder):
        super().__init__()
        self.finder = finder
        self.chart_count:int = 0
        section = self.document.sections[0]
        self.width = section.page_width - section.left_margin - section.right_margin

    # 가운데에 놓은 작은 글 (그림 설명 · 도식 제목)
    def _add_center(self, text:str, is_title:bool=False):
        paragraph = self.document.add_paragraph()
        paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
        run = paragraph.add_run(text)
        run.bold = is_title
        if is_title:
            paragraph.paragraph_format.keep_with_next = True
            paragraph.paragraph_format.space_after = Pt(4)
        else:
            run.font.size = SMALL_SIZE

    #------------------------------------------------------------------
    # 차트 => 워드 파일 안에 차트 조각과 엑셀 조각을 더하고 이어 줌
    #------------------------------------------------------------------
    def _add_chart(self, chart:Chart):
        self.chart_count += 1
        root, workbook = chart_parts(chart)
        document_part = self.document.part
        package = document_part.package
        chart_part = Part(PackURI(f'/word/charts/chart{self.chart_count}.xml'), CHART_TYPE, b"", package)
        sheet_part = Part(PackURI(f'/word/embeddings/Microsoft_Excel_Sheet{self.chart_count}.xlsx'), SHEET_TYPE, workbook, package)
        root.find(qn("c:externalData")).set(qn("r:id"), chart_part.relate_to(sheet_part, RELATIONSHIP_TYPE.PACKAGE))
        chart_part._blob = etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True)
        link_id = document_part.relate_to(chart_part, RELATIONSHIP_TYPE.CHART)

        height = int(self.width * CHART_HEIGHT_RATE)
        inline = parse_xml(
            '<w:drawing xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
            'xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing" '
            'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
            'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
            f'<wp:inline distT="0" distB="0" distL="0" distR="0"><wp:extent cx="{int(self.width)}" cy="{height}"/>'
            f'<wp:docPr id="{document_part.next_id}" name="차트 {self.chart_count}"/><wp:cNvGraphicFramePr/>'
            '<a:graphic><a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/chart">'
            f'<c:chart xmlns:c="http://schemas.openxmlformats.org/drawingml/2006/chart" r:id="{link_id}"/>'
            '</a:graphicData></a:graphic></wp:inline></w:drawing>')
        inline.find(".//" + qn("wp:docPr")).set("descr", f'차트: {chart.title or chart.kind}')
        self.document.add_paragraph().add_run()._r.append(inline)

    # 그림 => 비율 그대로 가운데에. 작은 그림은 두 배까지만 키움 (흐려짐)
    def _add_picture(self, picture:Picture):
        data = load_picture(self.finder.find(picture.name))
        width = min(int(self.width), int(Pt(data.width * 0.75 * 2)))
        if width * data.height / data.width > MAX_PICTURE_HEIGHT:
            width = int(MAX_PICTURE_HEIGHT * data.width / data.height)
        paragraph = self.document.add_paragraph()
        paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
        paragraph.paragraph_format.keep_with_next = picture.description != ""
        shape = paragraph.add_run().add_picture(io.BytesIO(data.data), width=Emu(width))
        alt_text = picture.description or picture.name
        if data.is_ai_made:                                 # 넣을 때 파일 정보가 지워지므로 그림 설명 칸에 표시 (DA-045 FR-018)
            alt_text = f'{AI_MADE_TEXT} — {alt_text}'
        shape._inline.docPr.set("name", f'그림: {picture.name}')
        shape._inline.docPr.set("descr", alt_text)
        if picture.description != "":
            self._add_center(picture.description)

    #------------------------------------------------------------------
    # 도식 => 테두리 없는 표에 상자 칸만 색과 선을 넣음
    #------------------------------------------------------------------
    def _add_diagram(self, diagram:Diagram):
        if diagram.title != "":
            self._add_center(diagram.title, is_title=True)
        rows, weights = document_grid(diagram)
        table = self.document.add_table(rows=len(rows), cols=len(weights))
        table.alignment = WD_TABLE_ALIGNMENT.CENTER
        table.autofit = False
        widths = [Emu(int(self.width * weight / sum(weights))) for weight in weights]
        for column, width in zip(table.columns, widths):
            column.width = width
        for row_index, row in enumerate(rows):
            shown = table.rows[row_index]
            shown._tr.get_or_add_trPr().append(parse_xml('<w:cantSplit xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"/>'))
            place = 0
            for cell in row:
                target = shown.cells[place]
                if cell.span > 1:
                    target = target.merge(shown.cells[place + cell.span - 1])
                target.width = Emu(sum(widths[place:place + cell.span]))
                self._fill_cell(target, cell=cell, keeps_next=row_index < len(rows) - 1)
                place += cell.span
        self.document.add_paragraph()                       # 다음 표와 붙지 않게

    def _fill_cell(self, target, cell, keeps_next:bool):
        target.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.CENTER
        if cell.style in CELL_FILLS:
            names = "".join(f'<w:{side} w:val="single" w:sz="8" w:space="0" w:color="{LINE_COLOR}"/>' for side in ["top", "left", "bottom", "right"])
            space = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
            settings = target._tc.get_or_add_tcPr()
            before = settings.find(qn("w:vAlign"))          # 차례가 정해져 있음 : 테두리 → 바탕색 → 세로 맞춤
            before.addprevious(parse_xml(f'<w:tcBorders {space}>{names}</w:tcBorders>'))
            before.addprevious(parse_xml(f'<w:shd {space} w:val="clear" w:color="auto" w:fill="{CELL_FILLS[cell.style]}"/>'))
        for index, text in enumerate([cell.text] + cell.notes):
            paragraph = target.paragraphs[0] if index == 0 else target.add_paragraph()
            paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
            is_box = cell.style in CELL_FILLS
            paragraph.paragraph_format.space_before = Pt(4 if is_box and index == 0 else 0)
            paragraph.paragraph_format.space_after = Pt(4 if is_box and index == len(cell.notes) else 0)
            paragraph.paragraph_format.keep_with_next = keeps_next          # 도식이 두 쪽으로 갈라지지 않게
            run = paragraph.add_run(text)
            run.bold = index == 0 and is_box
            if index > 0:
                run.font.size = SMALL_SIZE
            if cell.style == "head":
                run.font.color.rgb = RGBColor(0xFF, 0xFF, 0xFF)
            elif cell.style == "arrow":
                run.font.color.rgb = RGBColor.from_string(LINE_COLOR)

    # [덮어씀] 차트 · 그림 · 도식은 여기서, 나머지는 원래 방식으로
    def write_blocks(self, blocks:list):
        for block in blocks:
            if isinstance(block, Chart):
                self._add_chart(block)
            elif isinstance(block, Picture):
                self._add_picture(block)
            elif isinstance(block, Diagram):
                self._add_diagram(block)
            else:
                self.write_block(block)


#----------------------------------------------------------------------
# Markdown 글 → 워드 파일 내용 (차트 · 그림 · 도식까지)
# -in : text = Markdown 글, finder = PictureFinder
# -out: data:bytes (넣을 수 없는 글자면 ValueError, 틀린 차트 · 없는 그림이면 ContentError)
#----------------------------------------------------------------------
def rich_to_docx(text:str, finder:PictureFinder)->bytes:
    writer = _RichWriter(finder=finder)
    writer.write_blocks(find_extras(parse_markdown(text=text)))
    mark_docx_runs(writer.document.element.body)            # [bong][2027-01-01] [확인 필요] 를 눈에 띄게 (DA-046)
    buffer = io.BytesIO()
    writer.document.save(buffer)
    return buffer.getvalue()
