#----------------------------------------------------------------------
# Markdown 글 → 워드(.docx) 파일 내용
# - 설치 : uv pip install --python .venv/bin/python python-docx==1.2.0
# - 출처 : https://python-docx.readthedocs.io/en/latest/
# - 바꾸는 것 : 제목(#) · 문단 · 목록(- * + 1.) · 표(|) · 굵게(**)
# - 그 밖의 표시(`코드`, > 인용, [링크] 등)는 글자 그대로 둔다
#   => 사용자가 승인 화면에서 본 글이 파일에서 사라지지 않게
#
# 호출 예시
# data = markdown_to_docx(text="# 안내\n- 첫째\n- 둘째")     # bytes
#----------------------------------------------------------------------
import copy
import datetime
import io

from docx import Document                     # pip install python-docx
from docx.oxml.ns import qn
from docx.shared import Mm

# [bong][2026-12-21] 공용 파서 (DA-009)
from .check_marks import mark_docx_runs       # [bong][2027-01-01] DA-046
from .md_blocks import MAX_LIST_LEVEL, Heading, ListItem, Paragraph, Table, parse_markdown, split_bold

__all__ = ["markdown_to_docx"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
KOREAN_FONT = "맑은 고딕"                     # 없는 컴퓨터에서는 워드가 비슷한 글꼴로 바꿔 보여 줌
# [bong][2026-12-21] 줄 나누기 규칙(정규식 · 표 · 목록 단계)은 md_blocks.py 로 옮김 => 한글 · 엑셀 변환과 같은 규칙을 쓰게 (DA-009)


#----------------------------------------------------------------------
# 글 조각들을 문단에 넣기 => **굵게** 만 굵게
# -in : paragraph = 워드 문단, text = '마감은 **금요일** 입니다'
#----------------------------------------------------------------------
def _add_text(paragraph, text:str):
    for run_text, is_bold in split_bold(text):
        run = paragraph.add_run(run_text)
        if is_bold:
            run.bold = True


#----------------------------------------------------------------------
# 문단 안의 줄들 넣기 => 둘째 줄부터는 줄바꿈 뒤에 이어 씀 (승인 화면에서 본 줄 모양 그대로)
# -in : paragraph = 워드 문단, lines = [Line('첫 줄'), Line('```', is_code=True)]
#----------------------------------------------------------------------
def _add_lines(paragraph, lines:list):
    for line_index, line in enumerate(lines):
        if line_index > 0:
            paragraph.add_run().add_break()
        if line.is_code:                      # 코드 묶음 안은 글자 그대로
            paragraph.add_run(line.text)
        else:
            _add_text(paragraph=paragraph, text=line.text)


class _DocxWriter:

    def __init__(self):
        self.document = Document()
        self.numbers:dict = {}                # 단계 → (워드 번호 매기기 id, 마지막 번호)
        self._set_page_and_fonts()

    #------------------------------------------------------------------
    # A4 · 한글 글꼴 · 문서 정보 => python-docx 기본값은 미국 편지지, 영문 글꼴, 2013년에 만든 문서로 되어 있음
    #------------------------------------------------------------------
    def _set_page_and_fonts(self):
        section = self.document.sections[0]
        section.page_width = Mm(210)
        section.page_height = Mm(297)

        style_names = ["Normal"] + [f'Heading {level}' for level in range(1, 7)]
        for style_name in style_names:
            fonts = self.document.styles[style_name].element.get_or_add_rPr().get_or_add_rFonts()
            fonts.attrib.clear()              # 테마 글꼴이 남아 있으면 아래 글꼴보다 먼저 쓰임
            for kind in ["w:ascii", "w:hAnsi", "w:eastAsia", "w:cs"]:
                fonts.set(qn(kind), KOREAN_FONT)

        now = datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None)
        properties = self.document.core_properties
        properties.author = "deepagent"
        properties.comments = ""
        properties.created = now
        properties.modified = now

    #------------------------------------------------------------------
    # 번호 목록의 모양을 복사해 새 목록용으로 만듦
    # => 모양을 같이 쓰면서 시작 번호만 바꾸면, 맥 미리보기 같은 곳은 그 표시를 무시하고 앞 목록에 이어 셈
    # -in : numbering = 워드의 번호 매기기 모음, shape_id = 복사할 모양 번호, start = 첫 번호
    # -out: new_shape_id:int
    #------------------------------------------------------------------
    def _copy_list_shape(self, numbering, shape_id:int, start:int)->int:
        shapes = numbering.findall(qn("w:abstractNum"))
        shape_ids = [int(shape.get(qn("w:abstractNumId"))) for shape in shapes]    # 이미 쓰는 모양 번호들
        new_shape_id = max(shape_ids) + 1
        new_shape = copy.deepcopy(shapes[shape_ids.index(shape_id)])
        new_shape.set(qn("w:abstractNumId"), str(new_shape_id))

        # 원본과 같은 목록으로 묶는 표시를 뺌
        for tag in ["w:nsid", "w:tmpl"]:
            for element in new_shape.findall(qn(tag)):
                new_shape.remove(element)
        first_level = new_shape.find(qn("w:lvl"))
        for element in first_level.findall(qn("w:pStyle")):
            first_level.remove(element)
        first_level.find(qn("w:start")).set(qn("w:val"), str(start))

        shapes[-1].addnext(new_shape)         # 모양은 모두 번호 매기기(w:num) 보다 앞에 있어야 함
        return new_shape_id

    #------------------------------------------------------------------
    # 번호 항목에 번호 붙이기 => 글에 적힌 번호 그대로 나오게
    # - 바로 앞 번호에 이어지면 같은 목록, 아니면 그 번호부터 세는 새 목록을 만든다
    #   (워드의 기본 번호 목록은 문서 전체에서 이어 세어, 두 번째 목록이 4번부터 시작함)
    #------------------------------------------------------------------
    def _set_number(self, paragraph, level:int, number:int):
        number_id, last_number = self.numbers.get(level, (0, 0))
        is_continued = number_id != 0 and number == last_number + 1
        if not is_continued:
            numbering = self.document.part.numbering_part.element
            style_number_id = paragraph.style.element.pPr.numPr.numId.val
            shape_id = numbering.num_having_numId(style_number_id).abstractNumId.val
            new_shape_id = self._copy_list_shape(numbering=numbering, shape_id=shape_id, start=number)
            new_number = numbering.add_num(new_shape_id)
            new_number.add_lvlOverride(ilvl=0).add_startOverride(number)
            number_id = new_number.numId
        number_properties = paragraph._p.get_or_add_pPr().get_or_add_numPr()
        number_properties.get_or_add_ilvl().val = 0
        number_properties.get_or_add_numId().val = number_id
        self.numbers[level] = (number_id, number)

    #------------------------------------------------------------------
    # 목록 항목 => 단계는 파서가 들여쓰기로 정해 둠
    # [bong][2026-12-21] 블록(ListItem)을 받게 바꿈 (DA-009)
    #------------------------------------------------------------------
    def _add_list_item(self, item:ListItem):
        level = item.level
        # 더 안쪽 단계의 번호는 잊음 => 다음에 안쪽 목록이 나오면 새로 셈
        for deeper_level in range(level + 1, MAX_LIST_LEVEL):
            self.numbers.pop(deeper_level, None)

        style_name = "List Number" if item.is_numbered() else "List Bullet"
        if level > 0:
            style_name += f' {level + 1}'     # 'List Bullet 2'
        paragraph = self.document.add_paragraph(style=style_name)
        if item.is_numbered():
            self._set_number(paragraph=paragraph, level=level, number=item.number())
        _add_lines(paragraph=paragraph, lines=item.lines)

    #------------------------------------------------------------------
    # 표 => 줄마다 칸 수가 다르면 가장 많은 쪽에 맞춤 (남는 칸의 글을 버리지 않게)
    # -in : rows = [['이름', '부서'], ['김', '총무']]
    #------------------------------------------------------------------
    def _add_table(self, rows:list):
        column_count = max(len(row) for row in rows)
        table = self.document.add_table(rows=len(rows), cols=column_count, style="Table Grid")
        for row_index, row in enumerate(rows):
            cells = table.rows[row_index].cells
            for column_index, text in enumerate(row):
                paragraph = cells[column_index].paragraphs[0]
                _add_text(paragraph=paragraph, text=text)
                if row_index == 0:            # 제목 줄은 굵게
                    for run in paragraph.runs:
                        run.bold = True
        self.document.add_paragraph()         # 표 두 개가 붙어 하나로 합쳐지지 않게

    #------------------------------------------------------------------
    # 글 전체를 블록 단위로 옮김
    # [bong][2026-12-21] 줄 나누기는 md_blocks.parse_markdown 이 하고 여기서는 워드 모양만 만듦 (DA-009)
    #------------------------------------------------------------------
    def write(self, text:str):
        for block in parse_markdown(text=text):
            self.write_block(block)

    # [bong][2027-01-01] 블록 하나 옮기기 => 차트 · 그림 · 도식을 넣는 docx_extras.py 도 쓰게 나눔 (DA-009 US10)
    def write_block(self, block):
        #-------------------------------------------------------------------
        if isinstance(block, Heading):
            paragraph = self.document.add_heading(level=block.level)
            _add_text(paragraph=paragraph, text=block.text)
        #-------------------------------------------------------------------
        elif isinstance(block, Table):
            self._add_table(rows=block.rows)
        #-------------------------------------------------------------------
        elif isinstance(block, ListItem):
            self._add_list_item(item=block)
        #-------------------------------------------------------------------
        elif isinstance(block, Paragraph):
            paragraph = self.document.add_paragraph()
            _add_lines(paragraph=paragraph, lines=block.lines)


#----------------------------------------------------------------------
# Markdown 글 → 워드 파일 내용
# -in : text = '# 안내\n- 첫째'
# -out: data:bytes = .docx 파일 내용 (워드에 넣을 수 없는 글자가 있으면 ValueError)
#----------------------------------------------------------------------
def markdown_to_docx(text:str)->bytes:
    writer = _DocxWriter()
    writer.write(text=text)
    mark_docx_runs(writer.document.element.body)            # [bong][2027-01-01] [확인 필요] 를 눈에 띄게 (DA-046)
    buffer = io.BytesIO()
    writer.document.save(buffer)
    return buffer.getvalue()
