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
import re

from docx import Document                     # pip install python-docx
from docx.oxml.ns import qn
from docx.shared import Mm

__all__ = ["markdown_to_docx"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
KOREAN_FONT = "맑은 고딕"                     # 없는 컴퓨터에서는 워드가 비슷한 글꼴로 바꿔 보여 줌
MAX_LIST_LEVEL = 3                            # 워드 기본 목록 모양이 3단계까지 있음 (더 깊으면 3단계로)

HEADING = re.compile(r"^(#{1,6})\s+(\S.*)$")                        # '## 제목'
LIST_ITEM = re.compile(r"^(\s*)([-*+]|[1-9]\d{0,2}\.)\s+(\S.*)$")   # '- 항목', '1. 항목'
TABLE_RULE = re.compile(r"^\|?\s*:?-+:?\s*(\|\s*:?-+:?\s*)*\|?$")   # '|---|:--:|' 표 제목 아래 줄
BOLD = re.compile(r"\*\*(?=\S)(.+?)(?<=\S)\*\*")                    # '**굵게**'
CELL_BORDER = re.compile(r"(?<!\\)\|")                              # 칸을 나누는 '|' ('\|' 는 글자)


#----------------------------------------------------------------------
# 글을 문단에 넣기 => **굵게** 만 바꾸고 나머지는 그대로
# -in : paragraph = 워드 문단, text = '마감은 **금요일** 입니다'
#----------------------------------------------------------------------
def _add_text(paragraph, text:str):
    position:int = 0                          # 여기까지 넣었음
    for match in BOLD.finditer(text):
        before = text[position:match.start()]
        if before != "":
            paragraph.add_run(before)
        paragraph.add_run(match.group(1)).bold = True
        position = match.end()
    rest = text[position:]
    if rest != "":
        paragraph.add_run(rest)


#----------------------------------------------------------------------
# 표 한 줄 → 칸들
# -in : line = '| 이름 | 부서 |'
# -out: cells:list = ['이름', '부서']
#----------------------------------------------------------------------
def _split_row(line:str)->list[str]:
    body = line.strip()
    if body.startswith("|"):
        body = body[1:]
    if body.endswith("|") and not body.endswith("\\|"):
        body = body[:-1]
    cells:list = []
    for cell in CELL_BORDER.split(body):
        cells.append(cell.strip().replace("\\|", "|"))
    return cells


#----------------------------------------------------------------------
# 표가 시작되는 줄인지 => 지금 줄에 '|' 가 있고, 다음 줄이 칸 수가 같은 '|---|---|' 일 때
#----------------------------------------------------------------------
def _is_table_start(lines:list[str], index:int)->bool:
    if "|" not in lines[index] or index + 1 >= len(lines):
        return False
    rule = lines[index + 1].strip()
    if "|" not in rule or TABLE_RULE.match(rule) is None:
        return False
    return len(_split_row(lines[index])) == len(_split_row(rule))


class _DocxWriter:

    def __init__(self):
        self.document = Document()
        self.open_paragraph = None            # 다음 줄을 이어 붙일 문단 (없으면 None)
        self.open_is_list:bool = False        # 그 문단이 목록 항목인지
        self.indents:list[int] = []           # 열려 있는 목록 단계의 들여쓰기 칸 수 [0, 2]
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
    # 목록 항목이 몇 단계인지 (들여쓰기로 정함)
    # -in : indent = 2 (앞 공백 수)
    # -out: level:int = 0(맨 바깥) ~ 2
    #------------------------------------------------------------------
    def _list_level(self, indent:int)->int:
        while len(self.indents) > 0 and indent < self.indents[-1]:
            self.indents.pop()
        if len(self.indents) == 0 or indent > self.indents[-1]:
            self.indents.append(indent)
        return min(len(self.indents), MAX_LIST_LEVEL) - 1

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

    def _add_list_item(self, indent:int, marker:str, text:str):
        level = self._list_level(indent)
        # 더 안쪽 단계의 번호는 잊음 => 다음에 안쪽 목록이 나오면 새로 셈
        for deeper_level in range(level + 1, MAX_LIST_LEVEL):
            self.numbers.pop(deeper_level, None)

        is_numbered = marker.endswith(".")
        style_name = "List Number" if is_numbered else "List Bullet"
        if level > 0:
            style_name += f' {level + 1}'     # 'List Bullet 2'
        paragraph = self.document.add_paragraph(style=style_name)
        if is_numbered:
            self._set_number(paragraph=paragraph, level=level, number=int(marker[:-1]))
        _add_text(paragraph=paragraph, text=text)
        self.open_paragraph = paragraph
        self.open_is_list = True

    #------------------------------------------------------------------
    # 표 => 줄마다 칸 수가 다르면 가장 많은 쪽에 맞춤 (남는 칸의 글을 버리지 않게)
    # -in : rows = [['이름', '부서'], ['김', '총무']]
    #------------------------------------------------------------------
    def _add_table(self, rows:list[list[str]]):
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
    # 보통 글 한 줄 => 앞 줄에 이어지면 같은 문단 안에서 줄만 바꿈 (승인 화면에서 본 줄 모양 그대로)
    #------------------------------------------------------------------
    def _add_line(self, line:str, is_code:bool=False):
        is_indented = line[:1] in [" ", "\t"]
        can_continue = self.open_paragraph is not None and (is_indented or not self.open_is_list)
        if can_continue:
            paragraph = self.open_paragraph
            paragraph.add_run().add_break()
        else:
            paragraph = self.document.add_paragraph()
            self.indents = []                 # 목록이 끝남
            self.open_paragraph = paragraph
            self.open_is_list = False

        if is_code:
            paragraph.add_run(line)
        elif self.open_is_list:
            _add_text(paragraph=paragraph, text=line.strip())
        else:
            _add_text(paragraph=paragraph, text=line)

    #------------------------------------------------------------------
    # 글 전체를 위에서 아래로 한 줄씩 옮김
    #------------------------------------------------------------------
    def write(self, text:str):
        lines = text.split("\n")
        index:int = 0
        in_code:bool = False                  # ``` 사이인지 (안쪽의 # 이나 - 는 제목 · 목록이 아님)
        while index < len(lines):
            line = lines[index].rstrip()
            index += 1

            # 1) 코드 묶음은 ``` 까지 그대로 둠
            is_fence = line.lstrip().startswith("```")
            if is_fence or in_code:
                self._add_line(line=line, is_code=True)
                if is_fence:
                    in_code = not in_code
                continue

            # 2) 빈 줄 => 문단이 끝남
            if line == "":
                self.open_paragraph = None
                continue

            # 3) 표 => '|' 가 있는 줄이 이어지는 동안
            if _is_table_start(lines=lines, index=index - 1):
                rows:list = [_split_row(line)]
                index += 1                    # '|---|' 줄은 건너뜀
                while index < len(lines) and "|" in lines[index]:
                    rows.append(_split_row(lines[index]))
                    index += 1
                self._add_table(rows=rows)
                self.open_paragraph = None
                self.indents = []
                continue

            # 4) 제목
            heading = HEADING.match(line)
            if heading is not None:
                paragraph = self.document.add_heading(level=len(heading.group(1)))
                _add_text(paragraph=paragraph, text=heading.group(2))
                self.open_paragraph = None
                self.indents = []
                continue

            # 5) 목록 · 보통 글
            item = LIST_ITEM.match(line)
            if item is not None:
                indent = len(item.group(1).expandtabs(4))
                self._add_list_item(indent=indent, marker=item.group(2), text=item.group(3))
            else:
                self._add_line(line=line)


#----------------------------------------------------------------------
# Markdown 글 → 워드 파일 내용
# -in : text = '# 안내\n- 첫째'
# -out: data:bytes = .docx 파일 내용 (워드에 넣을 수 없는 글자가 있으면 ValueError)
#----------------------------------------------------------------------
def markdown_to_docx(text:str)->bytes:
    writer = _DocxWriter()
    writer.write(text=text)
    buffer = io.BytesIO()
    writer.document.save(buffer)
    return buffer.getvalue()
