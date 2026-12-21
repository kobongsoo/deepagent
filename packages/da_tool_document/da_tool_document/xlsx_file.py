#----------------------------------------------------------------------
# Markdown 글 → 엑셀(.xlsx) 파일 내용
# - 표준 라이브러리만 쓴다 => 커넥터(mpower-connector)에 이 파일을 그대로 복사해 쓰기 때문 (DA-009 · MC-008)
#   (openpyxl 은 쓰지 않음 — 커넥터 설치본에 새 꾸러미를 넣지 않으려고)
# - 시트 하나에 위에서 아래로 넣는다 (DA-009 spec-v3 US2)
#   표(|)     → 칸 격자, 제목 줄은 굵게
#   제목(#)   → A열에 굵게
#   문단      → A열에 줄마다 한 칸
#   목록      → A열에 '• ' · '3. ' 표시를 붙여 한 칸 (단계마다 앞에 빈칸 두 개)
#   => 표 밖의 글도 빠뜨리지 않아 승인 화면에서 본 글이 파일에 모두 있다
# - **굵게** 표시는 빼고 글만 넣는다. 줄 전체가 굵게이면 그 칸을 굵게 (칸 안 일부만 굵게는 하지 않음)
# - 숫자처럼 생긴 칸은 숫자로 넣어 합계를 낼 수 있게 한다. 보이는 모양은 적힌 글과 똑같게 숫자 서식을 붙인다
#   => '010…' · '2026-12-21' · '12%' · 15자리 넘는 숫자 · '12.50' 처럼 숫자로 바꾸면 보이는 글이 달라지는 것은 글자
# - 수식은 만들지 않는다. '=' · '+' · '-' · '@' 로 시작하는 칸도 글자(공유 문자열)로 넣어 계산되지 않는다
#   => 모델이 쓴 글(문서에 숨은 지시 포함)이 수식 · 외부 호출이 되지 않게
# - 출처 : ECMA-376 (Office Open XML) Part 1 — SpreadsheetML
#          https://learn.microsoft.com/en-us/office/open-xml/spreadsheet/structure-of-a-spreadsheetml-document
#
# 호출 예시
# data = markdown_to_xlsx(text="| 항목 | 금액 |\n|---|---|\n| 교통비 | 59,800 |")     # bytes
#----------------------------------------------------------------------
import re

from .md_blocks import Heading, ListItem, Paragraph, Table, parse_markdown, split_bold
from .office_parts import LIST_BULLETS, ContentError, make_zip, xml_attribute, xml_text

__all__ = ["markdown_to_xlsx", "blocks_to_xlsx", "cell_number"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
SHEET_NAME = "시트1"
MAX_CELL_CHARS = 32767                        # 엑셀 칸 하나에 넣을 수 있는 글자 수
MAX_NUMBER_DIGITS = 15                        # 엑셀이 정확히 담는 숫자 자릿수 (넘으면 끝자리가 0 으로 바뀜 => 글자로)
MIN_COLUMN_WIDTH = 8                          # 열 너비 (글자 수 단위)
MAX_COLUMN_WIDTH = 60
LIST_INDENT = "  "                            # 목록 단계마다 앞에 붙이는 빈칸

PLAIN_NUMBER = re.compile(r"^-?(\d+)(\.(\d+))?$")                   # '150000' · '12.5' · '-3'
COMMA_NUMBER = re.compile(r"^-?(\d{1,3}(,\d{3})+)(\.(\d+))?$")       # '150,000' · '1,234,567.89'

# 칸 모양 번호 (styles.xml 의 cellXfs 순서) => 0=보통 글, 1=굵은 글, 2 부터는 숫자 서식마다 하나씩 (실행 중에 만듦)
STYLE_TEXT = 0
STYLE_BOLD = 1
FIRST_CUSTOM_FORMAT_ID = 164                  # 사용자 숫자 서식 번호는 164 부터 (그 아래는 엑셀 내장 서식)

XML_HEAD = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
MAIN_NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
REL_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PACKAGE_REL_NS = "http://schemas.openxmlformats.org/package/2006/relationships"

#----------------------------------------------------------------------
# 고정 파일들 (글과 상관없이 늘 같음) => 수식 · 매크로 · 외부 링크 부분은 처음부터 없음
#----------------------------------------------------------------------
CONTENT_TYPES_XML = (XML_HEAD + '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                     '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                     '<Default Extension="xml" ContentType="application/xml"/>'
                     '<Override PartName="/xl/workbook.xml" '
                     'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
                     '<Override PartName="/xl/worksheets/sheet1.xml" '
                     'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
                     '<Override PartName="/xl/styles.xml" '
                     'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>'
                     '<Override PartName="/xl/sharedStrings.xml" '
                     'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sharedStrings+xml"/>'
                     '</Types>')
ROOT_RELS_XML = (XML_HEAD + f'<Relationships xmlns="{PACKAGE_REL_NS}">'
                 '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
                 'Target="xl/workbook.xml"/></Relationships>')
WORKBOOK_XML = (XML_HEAD + f'<workbook xmlns="{MAIN_NS}" xmlns:r="{REL_NS}">'
                f'<sheets><sheet name="{SHEET_NAME}" sheetId="1" r:id="rId1"/></sheets></workbook>')
WORKBOOK_RELS_XML = (XML_HEAD + f'<Relationships xmlns="{PACKAGE_REL_NS}">'
                     '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" '
                     'Target="worksheets/sheet1.xml"/>'
                     '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" '
                     'Target="styles.xml"/>'
                     '<Relationship Id="rId3" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/sharedStrings" '
                     'Target="sharedStrings.xml"/></Relationships>')


#######################################################################################################
# 숫자 판단
#######################################################################################################
#----------------------------------------------------------------------
# 칸 글이 숫자인지 => 숫자로 넣어도 보이는 글이 똑같을 때만 숫자
# -in : text = '1,234,567.89'
# -out: (value:str = 칸에 넣을 값 '1234567.89', number_format:str = 보이는 모양 '#,##0.00')
#       숫자가 아니면 ('', '')
#----------------------------------------------------------------------
def cell_number(text:str)->tuple:
    # 1) 모양 확인 => 쉼표가 있으면 세 자리마다 쉼표가 맞아야 함
    has_comma = "," in text
    if has_comma:
        match = COMMA_NUMBER.match(text)
    else:
        match = PLAIN_NUMBER.match(text)
    if match is None:
        return "", ""

    # 2) 정수 부분과 소수 부분
    integer_digits = match.group(1).replace(",", "")
    if has_comma:
        decimal_digits = match.group(4) or ""
    else:
        decimal_digits = match.group(3) or ""

    # 3) 숫자로 바꾸면 보이는 글이 달라지는 것은 글자로 둠
    has_leading_zero = len(integer_digits) > 1 and integer_digits.startswith("0")      # '007'
    has_trailing_zero = decimal_digits.endswith("0")                                   # '12.50' → 12.5 로 보임
    is_too_long = len(integer_digits.lstrip("0")) + len(decimal_digits) > MAX_NUMBER_DIGITS
    is_negative_zero = text.startswith("-") and integer_digits.strip("0") == "" and decimal_digits.strip("0") == ""   # '-0'
    if has_leading_zero or has_trailing_zero or is_too_long or is_negative_zero:
        return "", ""

    # 4) 값과 보이는 모양 => 소수 자리 수만큼 0 을 붙여 적힌 그대로 보이게
    sign = ""
    if text.startswith("-"):
        sign = "-"
    value = sign + integer_digits
    if decimal_digits != "":
        value += "." + decimal_digits
    if has_comma:
        number_format = "#,##0"
    else:
        number_format = "0"
    if decimal_digits != "":
        number_format += "." + "0" * len(decimal_digits)
    return value, number_format


#######################################################################################################
# 시트 만들기
#######################################################################################################
#----------------------------------------------------------------------
# 열 번호 → 열 이름 (0 → 'A', 25 → 'Z', 26 → 'AA')
#----------------------------------------------------------------------
def _column_name(column_index:int)->str:
    name:str = ""
    number = column_index + 1
    while number > 0:
        number, remainder = divmod(number - 1, 26)
        name = chr(ord("A") + remainder) + name
    return name


#----------------------------------------------------------------------
# 화면에 보이는 너비 (한글 · 한자 같은 넓은 글자는 2칸)
#----------------------------------------------------------------------
def _display_width(text:str)->int:
    width:int = 0
    for character in text:
        if ord(character) >= 0x1100:          # 한글 자모부터는 넓은 글자로 봄 (대략)
            width += 2
        else:
            width += 1
    return width


#----------------------------------------------------------------------
# 줄 하나의 글과 굵게 여부 => **굵게** 표시를 빼고 글만, 줄 전체가 굵게일 때만 굵게
# -in : text = '**합계**는 총무팀이 확인'
# -out: (plain:str = '합계는 총무팀이 확인', is_bold:bool = False)
#----------------------------------------------------------------------
def _plain_line(text:str)->tuple:
    runs = split_bold(text)
    plain_parts:list = []
    all_bold:bool = len(runs) > 0
    for run_text, is_bold in runs:
        plain_parts.append(run_text)
        if not is_bold:
            all_bold = False
    return "".join(plain_parts), all_bold


class _SheetWriter:

    def __init__(self):
        self.rows:list = []                   # [[칸, 칸, ...], ...] — 칸 = (글, 굵게) 또는 None(빈 칸)
        self.previous_block = None            # 바로 앞 블록 (블록 사이 빈 줄을 정할 때)

    # 줄 하나 더하기
    def _add_row(self, cells:list):
        self.rows.append(cells)

    #------------------------------------------------------------------
    # 블록 사이 빈 줄 => 맨 처음, 목록 항목끼리는 빈 줄을 넣지 않음 (한글 · 워드에서도 붙어 보임)
    #------------------------------------------------------------------
    def _add_gap(self, block):
        if self.previous_block is None:
            return
        both_list = isinstance(self.previous_block, ListItem) and isinstance(block, ListItem)
        if not both_list:
            self._add_row([])

    #------------------------------------------------------------------
    # 블록 하나 → 줄들
    #------------------------------------------------------------------
    def add_block(self, block):
        self._add_gap(block)
        #-------------------------------------------------------------------
        if isinstance(block, Heading):
            plain, _ = _plain_line(block.text)
            self._add_row([(plain, True)])
        #-------------------------------------------------------------------
        elif isinstance(block, Table):
            for row_index, row in enumerate(block.rows):
                cells:list = []
                for cell_text in row:
                    plain, is_bold = _plain_line(cell_text)
                    if row_index == 0:        # 제목 줄은 모두 굵게
                        is_bold = True
                    cells.append((plain, is_bold))
                self._add_row(cells)
        #-------------------------------------------------------------------
        elif isinstance(block, ListItem):
            indent = LIST_INDENT * block.level
            if block.is_numbered():
                prefix = f'{block.marker} '   # 글에 적힌 번호 그대로 '3. '
            else:
                prefix = f'{LIST_BULLETS[block.level]} '
            for line_index, line in enumerate(block.lines):
                plain, is_bold = self._line_text(line)
                if line_index == 0:
                    plain = indent + prefix + plain
                else:                         # 이어지는 줄은 표시 너비만큼 들여 씀
                    plain = indent + " " * len(prefix) + plain
                self._add_row([(plain, is_bold)])
        #-------------------------------------------------------------------
        elif isinstance(block, Paragraph):
            for line in block.lines:
                plain, is_bold = self._line_text(line)
                self._add_row([(plain, is_bold)])
        self.previous_block = block

    # 문단 · 목록의 줄 하나 => 코드 묶음 줄은 굵게를 바꾸지 않고 글자 그대로
    def _line_text(self, line)->tuple:
        if line.is_code:
            return line.text, False
        return _plain_line(line.text)


#----------------------------------------------------------------------
# 시트의 줄들 → sheet1.xml · sharedStrings.xml · styles.xml
# -in : rows = _SheetWriter.rows
# -out: (sheet_xml:str, shared_xml:str, styles_xml:str)
#----------------------------------------------------------------------
def _sheet_parts(rows:list)->tuple:
    shared_strings:list = []                  # 공유 문자열 목록 (같은 글은 한 번만)
    shared_index:dict = {}                    # 글 → 목록 번호
    number_styles:dict = {}                   # 숫자 서식 '#,##0.00' → 칸 모양 번호 (2 부터)
    column_widths:dict = {}                   # 열 번호 → 가장 넓은 글의 너비

    # 1) 줄 · 칸
    row_parts:list = []
    for row_index, cells in enumerate(rows):
        cell_parts:list = []
        for column_index, cell in enumerate(cells):
            if cell is None:
                continue
            text, is_bold = cell
            if text == "":                    # 빈 칸은 적지 않음
                continue
            if len(text) > MAX_CELL_CHARS:
                raise ContentError(f'엑셀 칸 하나에는 {MAX_CELL_CHARS:,}자까지만 넣을 수 있어 저장하지 않았습니다.')
            reference = f'{_column_name(column_index)}{row_index + 1}'       # 'B3'
            width = _display_width(text)
            column_widths[column_index] = max(column_widths.get(column_index, 0), width)

            # 숫자 => 굵은 제목 줄이 아닐 때만 (제목 줄의 '2026' 같은 열 이름은 글자로)
            value, number_format = "", ""
            if not is_bold:
                value, number_format = cell_number(text)
            if value != "":
                if number_format not in number_styles:
                    number_styles[number_format] = 2 + len(number_styles)
                style_id = number_styles[number_format]
                cell_parts.append(f'<c r="{reference}" s="{style_id}"><v>{value}</v></c>')
                continue

            # 글자 => 공유 문자열 (수식으로 읽히지 않음)
            if text not in shared_index:
                shared_index[text] = len(shared_strings)
                shared_strings.append(text)
            style_id = STYLE_TEXT
            if is_bold:
                style_id = STYLE_BOLD
            cell_parts.append(f'<c r="{reference}" t="s" s="{style_id}"><v>{shared_index[text]}</v></c>')
        if len(cell_parts) > 0:
            row_parts.append(f'<row r="{row_index + 1}">' + "".join(cell_parts) + '</row>')

    # 2) 열 너비 => 글 너비에 맞추되 너무 좁거나 넓지 않게
    column_parts:list = []
    for column_index in sorted(column_widths):
        width = min(max(column_widths[column_index] + 2, MIN_COLUMN_WIDTH), MAX_COLUMN_WIDTH)
        column_parts.append(f'<col min="{column_index + 1}" max="{column_index + 1}" width="{width}" customWidth="1"/>')
    columns_xml = ""
    if len(column_parts) > 0:
        columns_xml = '<cols>' + "".join(column_parts) + '</cols>'
    sheet_xml = (XML_HEAD + f'<worksheet xmlns="{MAIN_NS}" xmlns:r="{REL_NS}">' + columns_xml +
                 '<sheetData>' + "".join(row_parts) + '</sheetData></worksheet>')

    # 3) 공유 문자열 => 앞뒤 빈칸(목록 들여쓰기)이 지워지지 않게 xml:space="preserve"
    string_parts:list = []
    for text in shared_strings:
        string_parts.append(f'<si><t xml:space="preserve">{xml_text(text)}</t></si>')
    shared_xml = (XML_HEAD + f'<sst xmlns="{MAIN_NS}" count="{len(shared_strings)}" uniqueCount="{len(shared_strings)}">'
                  + "".join(string_parts) + '</sst>')

    # 4) 칸 모양 => 0=보통, 1=굵게, 2~ 숫자 서식
    format_parts:list = []
    xf_parts:list = ['<xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>',
                     '<xf numFmtId="0" fontId="1" fillId="0" borderId="0" xfId="0" applyFont="1"/>']
    for format_index, number_format in enumerate(number_styles):
        format_id = FIRST_CUSTOM_FORMAT_ID + format_index
        format_parts.append(f'<numFmt numFmtId="{format_id}" formatCode="{xml_attribute(number_format)}"/>')
        xf_parts.append(f'<xf numFmtId="{format_id}" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/>')
    formats_xml = ""
    if len(format_parts) > 0:
        formats_xml = f'<numFmts count="{len(format_parts)}">' + "".join(format_parts) + '</numFmts>'
    styles_xml = (XML_HEAD + f'<styleSheet xmlns="{MAIN_NS}">' + formats_xml +
                  '<fonts count="2"><font><sz val="11"/><name val="맑은 고딕"/><family val="2"/></font>'
                  '<font><b/><sz val="11"/><name val="맑은 고딕"/><family val="2"/></font></fonts>'
                  '<fills count="2"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill></fills>'
                  '<borders count="1"><border><left/><right/><top/><bottom/><diagonal/></border></borders>'
                  '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
                  f'<cellXfs count="{len(xf_parts)}">' + "".join(xf_parts) + '</cellXfs>'
                  '<cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles>'
                  '</styleSheet>')
    return sheet_xml, shared_xml, styles_xml


#----------------------------------------------------------------------
# 블록 목록 → 엑셀 파일 내용
# => 3단계(양식에 맞춘 초안)에서 양식을 바탕으로 쓰는 변환을 따로 더할 수 있게 블록을 받는 함수를 둠 (DA-009 FR-012)
# -in : blocks = parse_markdown(...) 결과
# -out: data:bytes = .xlsx 파일 내용 (넣을 수 없는 글자면 ValueError, 칸 글자 수를 넘으면 ContentError)
#----------------------------------------------------------------------
def blocks_to_xlsx(blocks:list)->bytes:
    # 1) 블록 → 줄들
    writer = _SheetWriter()
    for block in blocks:
        writer.add_block(block)

    # 2) 줄들 → XML
    sheet_xml, shared_xml, styles_xml = _sheet_parts(rows=writer.rows)

    # 3) 묶기 => [Content_Types].xml 이 첫 항목 (엑셀이 만든 파일과 같은 순서)
    entries = [("[Content_Types].xml", CONTENT_TYPES_XML.encode("utf-8"), True),
               ("_rels/.rels", ROOT_RELS_XML.encode("utf-8"), True),
               ("xl/workbook.xml", WORKBOOK_XML.encode("utf-8"), True),
               ("xl/_rels/workbook.xml.rels", WORKBOOK_RELS_XML.encode("utf-8"), True),
               ("xl/worksheets/sheet1.xml", sheet_xml.encode("utf-8"), True),
               ("xl/styles.xml", styles_xml.encode("utf-8"), True),
               ("xl/sharedStrings.xml", shared_xml.encode("utf-8"), True)]
    return make_zip(entries=entries)


#----------------------------------------------------------------------
# Markdown 글 → 엑셀 파일 내용
# -in : text = '| 항목 | 금액 |\n|---|---|\n| 교통비 | 59,800 |'
# -out: data:bytes = .xlsx 파일 내용
#----------------------------------------------------------------------
def markdown_to_xlsx(text:str)->bytes:
    blocks = parse_markdown(text=text)
    return blocks_to_xlsx(blocks=blocks)
