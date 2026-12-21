#----------------------------------------------------------------------
# Markdown 글 → 한글(.hwpx) 파일 내용
# - 표준 라이브러리만 쓴다 => 커넥터(mpower-connector)에 이 파일을 그대로 복사해 쓰기 때문 (DA-009 · MC-008)
#   => 한컴이 만든 바탕 파일을 넣지 않고 XML 을 처음부터 만든다 (배포 허락 문제 없음, DA-009 v2 결정)
# - 바꾸는 것 : 제목(#) · 문단 · 목록(- * + 1.) · 표(|) · 굵게(**) — 줄 나누기 규칙은 md_blocks.py (워드와 같음)
# - 목록 표시(• · 1.)는 한글의 문단 번호 기능을 쓰지 않고 글자로 넣는다
#   => 글에 적힌 번호가 그대로 나오고, 다시 읽었을 때도 글이 원문과 같게
# - 출처 : KS X 6101 (OWPML, 개방형 워드프로세서 마크업 언어)
#          https://www.hancom.com/support/downloadCenter/hwpOwpml (한글 문서 파일 형식)
#   한글이 만든 hwpx 를 풀어 꼭 필요한 항목만 남겼다 (DA-009 plan Phase 0, 2026-12-21)
#
# 호출 예시
# data = markdown_to_hwpx(text="# 안내\n- 첫째\n- 둘째")     # bytes
#----------------------------------------------------------------------
from .md_blocks import Heading, ListItem, Paragraph, Table, parse_markdown, split_bold
from .office_parts import LIST_BULLETS, make_zip, xml_text

__all__ = ["markdown_to_hwpx", "blocks_to_hwpx"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
# 길이 단위는 HWPUNIT (1pt = 100, 1mm ≈ 283.46)
FONT_NAME = "함초롬바탕"                      # 한글 · 한컴 뷰어에 늘 들어 있는 기본 글꼴
PAGE_WIDTH = 59528                            # A4 가로 210mm
PAGE_HEIGHT = 84188                           # A4 세로 297mm
MARGIN_LEFT_RIGHT = 8504                      # 왼쪽 · 오른쪽 여백 30mm (한글 기본값)
MARGIN_TOP = 5668                             # 위 20mm
MARGIN_BOTTOM = 4252                          # 아래 15mm
MARGIN_HEADER_FOOTER = 4252                   # 머리말 · 꼬리말 15mm
TEXT_WIDTH = PAGE_WIDTH - MARGIN_LEFT_RIGHT * 2     # 본문 너비 42520 (표 너비로 씀)
CELL_HEIGHT = 1600                            # 표 한 줄의 처음 높이 (글이 많으면 한글이 늘림)
CELL_MARGIN_SIDE = 510                        # 칸 안 왼쪽 · 오른쪽 여백 1.8mm
CELL_MARGIN_TOP_BOTTOM = 141                  # 칸 안 위 · 아래 여백 0.5mm
FIRST_TABLE_ID = 1000000001                   # 표마다 붙는 번호의 시작 (문서 안에서만 다르면 됨)

# 글자 모양 번호 (header.xml 의 charPr id) => 글자 크기는 height (1000 = 10pt)
CHAR_NORMAL = 0
CHAR_BOLD = 1
CHAR_HEADINGS = {1: 2, 2: 3, 3: 4}            # 제목 단계 → 글자 모양 (4단계 이상은 5)
CHAR_HEADING_SMALL = 5
CHAR_SIZES = [(CHAR_NORMAL, 1000, False), (CHAR_BOLD, 1000, True), (2, 1600, True), (3, 1400, True), (4, 1200, True),
              (CHAR_HEADING_SMALL, 1100, True)]          # (번호, 크기, 굵게)

# 문단 모양 번호 (header.xml 의 paraPr id)
PARA_BODY = 0                                 # 본문
PARA_HEADING = 1                              # 제목 (위 여백, 다음 문단과 같은 쪽에)
PARA_LISTS = [2, 3, 4]                        # 목록 1 ~ 3단계 (들여쓰기)
PARA_CELL = 5                                 # 표 칸 안


# 모든 XML 맨 위에 두는 이름공간 => 한글이 만든 파일과 같게 둔다 (빠지면 열 때 오류가 나는 판이 있음)
NAMESPACES = ('xmlns:ha="http://www.hancom.co.kr/hwpml/2011/app" '
              'xmlns:hp="http://www.hancom.co.kr/hwpml/2011/paragraph" '
              'xmlns:hp10="http://www.hancom.co.kr/hwpml/2016/paragraph" '
              'xmlns:hs="http://www.hancom.co.kr/hwpml/2011/section" '
              'xmlns:hc="http://www.hancom.co.kr/hwpml/2011/core" '
              'xmlns:hh="http://www.hancom.co.kr/hwpml/2011/head" '
              'xmlns:hhs="http://www.hancom.co.kr/hwpml/2011/history" '
              'xmlns:hm="http://www.hancom.co.kr/hwpml/2011/master-page" '
              'xmlns:hpf="http://www.hancom.co.kr/schema/2011/hpf" '
              'xmlns:dc="http://purl.org/dc/elements/1.1/" '
              'xmlns:opf="http://www.idpf.org/2007/opf/" '
              'xmlns:ooxmlchart="http://www.hancom.co.kr/hwpml/2016/ooxmlchart" '
              'xmlns:hwpunitchar="http://www.hancom.co.kr/hwpml/2016/HwpUnitChar" '
              'xmlns:epub="http://www.idpf.org/2007/ops" '
              'xmlns:config="urn:oasis:names:tc:opendocument:xmlns:config:1.0"')
XML_HEAD = '<?xml version="1.0" encoding="UTF-8" standalone="yes" ?>'

#----------------------------------------------------------------------
# 고정 파일들 (글과 상관없이 늘 같음)
#----------------------------------------------------------------------
MIMETYPE = b"application/hwp+zip"
VERSION_XML = (XML_HEAD + '<hv:HCFVersion xmlns:hv="http://www.hancom.co.kr/hwpml/2011/version" tagetApplication="WORDPROCESSOR" '
               'major="5" minor="1" micro="0" buildNumber="1" os="1" xmlVersion="1.4" application="deepagent" appVersion="1"/>')
CONTAINER_XML = (XML_HEAD + '<ocf:container xmlns:ocf="urn:oasis:names:tc:opendocument:xmlns:container" '
                 'xmlns:hpf="http://www.hancom.co.kr/schema/2011/hpf"><ocf:rootfiles>'
                 '<ocf:rootfile full-path="Contents/content.hpf" media-type="application/hwpml-package+xml"/>'
                 '</ocf:rootfiles></ocf:container>')
MANIFEST_XML = XML_HEAD + '<odf:manifest xmlns:odf="urn:oasis:names:tc:opendocument:xmlns:manifest:1.0"/>'
SETTINGS_XML = (XML_HEAD + '<ha:HWPApplicationSetting xmlns:ha="http://www.hancom.co.kr/hwpml/2011/app" '
                'xmlns:config="urn:oasis:names:tc:opendocument:xmlns:config:1.0">'
                '<ha:CaretPosition listIDRef="0" paraIDRef="0" pos="0"/></ha:HWPApplicationSetting>')


#######################################################################################################
# header.xml (글꼴 · 테두리 · 글자 모양 · 문단 모양 · 스타일)
#######################################################################################################
#----------------------------------------------------------------------
# 글꼴 목록 => 한글은 언어(한글 · 영문 · 한자 …)마다 글꼴 목록을 따로 가짐. 모두 같은 글꼴 하나
#----------------------------------------------------------------------
def _fontfaces_xml()->str:
    languages = ["HANGUL", "LATIN", "HANJA", "JAPANESE", "OTHER", "SYMBOL", "USER"]
    parts:list = [f'<hh:fontfaces itemCnt="{len(languages)}">']
    for language in languages:
        parts.append(f'<hh:fontface lang="{language}" fontCnt="1">'
                     f'<hh:font id="0" face="{FONT_NAME}" type="TTF" isEmbedded="0">'
                     '<hh:typeInfo familyType="FCAT_MYEONGJO" weight="6" proportion="4" contrast="0" strokeVariation="1" '
                     'armStyle="1" letterform="1" midline="1" xHeight="1"/></hh:font></hh:fontface>')
    parts.append('</hh:fontfaces>')
    return "".join(parts)


#----------------------------------------------------------------------
# 테두리 하나 => 1=쪽 테두리(없음), 2=글자 · 문단(없음), 3=표 칸(실선)
# -in : border_id = 3, border_type = 'SOLID' 또는 'NONE'
#----------------------------------------------------------------------
def _border_fill_xml(border_id:int, border_type:str)->str:
    sides:list = []
    for side in ["leftBorder", "rightBorder", "topBorder", "bottomBorder"]:
        sides.append(f'<hh:{side} type="{border_type}" width="0.12 mm" color="#000000"/>')
    return (f'<hh:borderFill id="{border_id}" threeD="0" shadow="0" centerLine="NONE" breakCellSeparateLine="0">'
            '<hh:slash type="NONE" Crooked="0" isCounter="0"/><hh:backSlash type="NONE" Crooked="0" isCounter="0"/>'
            + "".join(sides) +
            '<hh:diagonal type="SOLID" width="0.1 mm" color="#000000"/>'
            '<hc:fillBrush><hc:winBrush faceColor="none" hatchColor="#999999" alpha="0"/></hc:fillBrush></hh:borderFill>')


#----------------------------------------------------------------------
# 글자 모양 하나
# -in : char_id = 2, height = 1600 (16pt), is_bold = True
#----------------------------------------------------------------------
def _char_property_xml(char_id:int, height:int, is_bold:bool)->str:
    languages = 'hangul="{0}" latin="{0}" hanja="{0}" japanese="{0}" other="{0}" symbol="{0}" user="{0}"'
    bold = ""
    if is_bold:
        bold = '<hh:bold/>'
    return (f'<hh:charPr id="{char_id}" height="{height}" textColor="#000000" shadeColor="none" useFontSpace="0" '
            'useKerning="0" symMark="NONE" borderFillIDRef="2">'
            f'<hh:fontRef {languages.format(0)}/><hh:ratio {languages.format(100)}/>'
            f'<hh:spacing {languages.format(0)}/><hh:relSz {languages.format(100)}/><hh:offset {languages.format(0)}/>'
            + bold +
            '<hh:underline type="NONE" shape="SOLID" color="#000000"/><hh:strikeout shape="NONE" color="#000000"/>'
            '<hh:outline type="NONE"/><hh:shadow type="NONE" color="#C0C0C0" offsetX="10" offsetY="10"/></hh:charPr>')


#----------------------------------------------------------------------
# 문단 여백 · 줄 간격 => 한글은 새 단위(case)와 옛 단위(default, 값이 2배)를 둘 다 적음 (한글이 만든 파일과 같게)
# -in : left = 왼쪽 여백, indent = 첫 줄 들여쓰기(음수면 내어쓰기), before · after = 문단 위 · 아래 간격
# -in : line_spacing = 160 (줄 간격 %)
#----------------------------------------------------------------------
def _margin_xml(left:int, indent:int, before:int, after:int, line_spacing:int)->str:
    def one(scale:int)->str:
        return (f'<hh:margin><hc:intent value="{indent * scale}" unit="HWPUNIT"/><hc:left value="{left * scale}" unit="HWPUNIT"/>'
                f'<hc:right value="0" unit="HWPUNIT"/><hc:prev value="{before * scale}" unit="HWPUNIT"/>'
                f'<hc:next value="{after * scale}" unit="HWPUNIT"/></hh:margin>'
                f'<hh:lineSpacing type="PERCENT" value="{line_spacing}" unit="HWPUNIT"/>')
    return ('<hp:switch><hp:case hp:required-namespace="http://www.hancom.co.kr/hwpml/2016/HwpUnitChar">' + one(1) +
            '</hp:case><hp:default>' + one(2) + '</hp:default></hp:switch>')


#----------------------------------------------------------------------
# 문단 모양 하나
# -in : para_id = 2, align = 'JUSTIFY' · 'LEFT', keep_with_next = 제목처럼 다음 문단과 같은 쪽에 둘지
#----------------------------------------------------------------------
def _para_property_xml(para_id:int, align:str, keep_with_next:bool, left:int=0, indent:int=0, before:int=0, after:int=0,
                       line_spacing:int=160)->str:
    keep = "0"
    if keep_with_next:
        keep = "1"
    return (f'<hh:paraPr id="{para_id}" tabPrIDRef="0" condense="0" fontLineHeight="0" snapToGrid="1" '
            'suppressLineNumbers="0" checked="0">'
            f'<hh:align horizontal="{align}" vertical="BASELINE"/><hh:heading type="NONE" idRef="0" level="0"/>'
            f'<hh:breakSetting breakLatinWord="KEEP_WORD" breakNonLatinWord="KEEP_WORD" widowOrphan="0" keepWithNext="{keep}" '
            'keepLines="0" pageBreakBefore="0" lineWrap="BREAK"/><hh:autoSpacing eAsianEng="0" eAsianNum="0"/>'
            + _margin_xml(left=left, indent=indent, before=before, after=after, line_spacing=line_spacing) +
            '<hh:border borderFillIDRef="2" offsetLeft="0" offsetRight="0" offsetTop="0" offsetBottom="0" connect="0" '
            'ignoreMargin="0"/></hh:paraPr>')


#----------------------------------------------------------------------
# header.xml 전체
#----------------------------------------------------------------------
def _header_xml()->str:
    # 1) 글자 모양들
    char_parts:list = []
    for char_id, height, is_bold in CHAR_SIZES:
        char_parts.append(_char_property_xml(char_id=char_id, height=height, is_bold=is_bold))

    # 2) 문단 모양들 => 목록은 단계마다 15mm 씩 더 들여 쓰고, 둘째 줄이 표시 뒤에 맞게 내어 씀
    # 본문 문단 아래 6pt, 목록 항목 아래 2pt => 문단끼리 붙어 보이지 않게 (워드의 문단 뒤 간격과 비슷하게)
    para_parts:list = [_para_property_xml(para_id=PARA_BODY, align="JUSTIFY", keep_with_next=False, after=600),
                       _para_property_xml(para_id=PARA_HEADING, align="LEFT", keep_with_next=True, before=1000, after=400)]
    for level, para_id in enumerate(PARA_LISTS):
        para_parts.append(_para_property_xml(para_id=para_id, align="LEFT", keep_with_next=False,
                                             left=2000 + 1500 * level, indent=-1000, after=200))
    para_parts.append(_para_property_xml(para_id=PARA_CELL, align="LEFT", keep_with_next=False, line_spacing=130))

    # 3) 모두 묶음
    border_parts = [_border_fill_xml(border_id=1, border_type="NONE"), _border_fill_xml(border_id=2, border_type="NONE"),
                    _border_fill_xml(border_id=3, border_type="SOLID")]
    return (XML_HEAD + f'<hh:head {NAMESPACES} version="1.4" secCnt="1">'
            '<hh:beginNum page="1" footnote="1" endnote="1" pic="1" tbl="1" equation="1"/>'
            '<hh:refList>' + _fontfaces_xml() +
            f'<hh:borderFills itemCnt="{len(border_parts)}">' + "".join(border_parts) + '</hh:borderFills>'
            f'<hh:charProperties itemCnt="{len(char_parts)}">' + "".join(char_parts) + '</hh:charProperties>'
            '<hh:tabProperties itemCnt="1"><hh:tabPr id="0" autoTabLeft="0" autoTabRight="0"/></hh:tabProperties>'
            f'<hh:paraProperties itemCnt="{len(para_parts)}">' + "".join(para_parts) + '</hh:paraProperties>'
            '<hh:styles itemCnt="1"><hh:style id="0" type="PARA" name="바탕글" engName="Normal" paraPrIDRef="0" '
            'charPrIDRef="0" nextStyleIDRef="0" langID="1042" lockForm="0"/></hh:styles>'
            '</hh:refList>'
            '<hh:compatibleDocument targetProgram="HWP201X"><hh:layoutCompatibility/></hh:compatibleDocument>'
            '<hh:docOption><hh:linkinfo path="" pageInherit="1" footnoteInherit="0"/></hh:docOption>'
            '<hh:trackchageConfig flags="56"/></hh:head>')


#######################################################################################################
# section0.xml (본문)
#######################################################################################################
# 쪽 설정 => 본문 첫 문단의 첫 조각에 들어가야 함 (한글이 만든 파일과 같은 자리)
SECTION_PROPERTY = ('<hp:run charPrIDRef="0"><hp:secPr id="" textDirection="HORIZONTAL" spaceColumns="1134" tabStop="8000" '
                    'tabStopVal="4000" tabStopUnit="HWPUNIT" outlineShapeIDRef="0" memoShapeIDRef="0" '
                    'textVerticalWidthHead="0" masterPageCnt="0">'
                    '<hp:grid lineGrid="0" charGrid="0" wonggojiFormat="0"/>'
                    '<hp:startNum pageStartsOn="BOTH" page="0" pic="0" tbl="0" equation="0"/>'
                    '<hp:visibility hideFirstHeader="0" hideFirstFooter="0" hideFirstMasterPage="0" border="SHOW_ALL" '
                    'fill="SHOW_ALL" hideFirstPageNum="0" hideFirstEmptyLine="0" showLineNumber="0"/>'
                    '<hp:lineNumberShape restartType="0" countBy="0" distance="0" startNumber="0"/>'
                    f'<hp:pagePr landscape="WIDELY" width="{PAGE_WIDTH}" height="{PAGE_HEIGHT}" gutterType="LEFT_ONLY">'
                    f'<hp:margin header="{MARGIN_HEADER_FOOTER}" footer="{MARGIN_HEADER_FOOTER}" gutter="0" '
                    f'left="{MARGIN_LEFT_RIGHT}" right="{MARGIN_LEFT_RIGHT}" top="{MARGIN_TOP}" bottom="{MARGIN_BOTTOM}"/>'
                    '</hp:pagePr>'
                    '<hp:footNotePr><hp:autoNumFormat type="DIGIT" userChar="" prefixChar="" suffixChar=")" supscript="0"/>'
                    '<hp:noteLine length="-1" type="SOLID" width="0.12 mm" color="#000000"/>'
                    '<hp:noteSpacing betweenNotes="283" belowLine="567" aboveLine="850"/>'
                    '<hp:numbering type="CONTINUOUS" newNum="1"/><hp:placement place="EACH_COLUMN" beneathText="0"/>'
                    '</hp:footNotePr>'
                    '<hp:endNotePr><hp:autoNumFormat type="DIGIT" userChar="" prefixChar="" suffixChar=")" supscript="0"/>'
                    '<hp:noteLine length="14692344" type="SOLID" width="0.12 mm" color="#000000"/>'
                    '<hp:noteSpacing betweenNotes="0" belowLine="567" aboveLine="850"/>'
                    '<hp:numbering type="CONTINUOUS" newNum="1"/><hp:placement place="END_OF_DOCUMENT" beneathText="0"/>'
                    '</hp:endNotePr>'
                    '<hp:pageBorderFill type="BOTH" borderFillIDRef="1" textBorder="PAPER" headerInside="0" footerInside="0" '
                    'fillArea="PAPER"><hp:offset left="1417" right="1417" top="1417" bottom="1417"/></hp:pageBorderFill>'
                    '<hp:pageBorderFill type="EVEN" borderFillIDRef="1" textBorder="PAPER" headerInside="0" footerInside="0" '
                    'fillArea="PAPER"><hp:offset left="1417" right="1417" top="1417" bottom="1417"/></hp:pageBorderFill>'
                    '<hp:pageBorderFill type="ODD" borderFillIDRef="1" textBorder="PAPER" headerInside="0" footerInside="0" '
                    'fillArea="PAPER"><hp:offset left="1417" right="1417" top="1417" bottom="1417"/></hp:pageBorderFill>'
                    '</hp:secPr><hp:ctrl><hp:colPr id="" type="NEWSPAPER" layout="LEFT" colCount="1" sameSz="1" sameGap="0"/>'
                    '</hp:ctrl></hp:run>')


#----------------------------------------------------------------------
# 글 조각 하나 → <hp:run> => 탭은 한글의 탭 요소로
# -in : text = '마감은', char_id = 0
# -out: xml:str
#----------------------------------------------------------------------
def _run_xml(text:str, char_id:int)->str:
    pieces = text.split("\t")
    escaped_pieces:list = []
    for piece in pieces:
        escaped_pieces.append(xml_text(piece))
    body = "<hp:tab/>".join(escaped_pieces)
    return f'<hp:run charPrIDRef="{char_id}"><hp:t>{body}</hp:t></hp:run>'


#----------------------------------------------------------------------
# 줄 하나의 조각들 → <hp:run> 들 => **굵게** 만 굵은 글자 모양
# -in : text = '마감은 **금요일**', is_code = 코드 묶음 줄이면 True (굵게를 바꾸지 않음)
# -option : char_id = 이 줄의 기본 글자 모양, bold_char_id = 굵게 부분의 글자 모양 (제목은 둘 다 제목 모양)
#----------------------------------------------------------------------
def _line_runs(text:str, is_code:bool=False, char_id:int=CHAR_NORMAL, bold_char_id:int=CHAR_BOLD)->list:
    runs:list = []
    if is_code:
        runs.append(_run_xml(text=text, char_id=char_id))
        return runs
    for run_text, is_bold in split_bold(text):
        if is_bold:
            runs.append(_run_xml(text=run_text, char_id=bold_char_id))
        else:
            runs.append(_run_xml(text=run_text, char_id=char_id))
    return runs


#----------------------------------------------------------------------
# 문단 안의 여러 줄 → <hp:run> 들 => 둘째 줄부터는 줄바꿈 뒤에 이어 씀 (승인 화면에서 본 줄 모양 그대로)
# -in : lines = [Line('첫 줄'), Line('둘째 줄')]
# -option : first_prefix = 첫 줄 앞에 붙일 목록 표시 '• ' (default='')
#----------------------------------------------------------------------
def _lines_runs(lines:list, first_prefix:str="")->list:
    runs:list = []
    for line_index, line in enumerate(lines):
        if line_index == 0 and first_prefix != "":
            runs.append(_run_xml(text=first_prefix, char_id=CHAR_NORMAL))
        if line_index > 0:
            runs.append(f'<hp:run charPrIDRef="{CHAR_NORMAL}"><hp:t><hp:lineBreak/></hp:t></hp:run>')
        runs.extend(_line_runs(text=line.text, is_code=line.is_code))
    return runs


class _SectionWriter:

    def __init__(self):
        self.paragraphs:list = []             # [(문단 모양 번호, [run xml, ...]), ...] — 다 모은 뒤 XML 로 묶음
        self.next_table_id:int = FIRST_TABLE_ID

    #------------------------------------------------------------------
    # 표 → <hp:tbl> 을 담은 run => 줄마다 칸 수가 다르면 가장 많은 쪽에 맞춤 (남는 칸의 글을 버리지 않게)
    # -in : rows = [['이름', '부서'], ['김', '총무']] — 첫 줄은 제목 줄(굵게)
    #------------------------------------------------------------------
    def _table_run(self, rows:list)->str:
        row_count = len(rows)
        column_count = max(len(row) for row in rows)

        # 1) 칸 너비 => 본문 너비를 똑같이 나누고 남는 것은 마지막 칸에
        column_width = TEXT_WIDTH // column_count
        widths:list = []
        for column_index in range(column_count):
            widths.append(column_width)
        widths[-1] = TEXT_WIDTH - column_width * (column_count - 1)

        # 2) 줄 · 칸
        row_parts:list = []
        for row_index in range(row_count):
            row = rows[row_index]
            is_header = row_index == 0
            cell_parts:list = []
            for column_index in range(column_count):
                text = ""
                if column_index < len(row):
                    text = row[column_index]
                if is_header:                 # 제목 줄은 모두 굵게
                    runs = _line_runs(text=text, char_id=CHAR_BOLD, bold_char_id=CHAR_BOLD)
                else:
                    runs = _line_runs(text=text)
                if len(runs) == 0:            # 빈 칸도 문단 하나는 있어야 함
                    runs = [f'<hp:run charPrIDRef="{CHAR_NORMAL}"/>']
                header_flag = "0"
                if is_header:
                    header_flag = "1"
                cell_parts.append(
                    f'<hp:tc name="" header="{header_flag}" hasMargin="0" protect="0" editable="0" dirty="0" borderFillIDRef="3">'
                    '<hp:subList id="" textDirection="HORIZONTAL" lineWrap="BREAK" vertAlign="CENTER" linkListIDRef="0" '
                    'linkListNextIDRef="0" textWidth="0" textHeight="0" hasTextRef="0" hasNumRef="0">'
                    f'<hp:p id="2147483648" paraPrIDRef="{PARA_CELL}" styleIDRef="0" pageBreak="0" columnBreak="0" merged="0">'
                    + "".join(runs) +
                    '</hp:p></hp:subList>'
                    f'<hp:cellAddr colAddr="{column_index}" rowAddr="{row_index}"/><hp:cellSpan colSpan="1" rowSpan="1"/>'
                    f'<hp:cellSz width="{widths[column_index]}" height="{CELL_HEIGHT}"/>'
                    f'<hp:cellMargin left="{CELL_MARGIN_SIDE}" right="{CELL_MARGIN_SIDE}" top="{CELL_MARGIN_TOP_BOTTOM}" '
                    f'bottom="{CELL_MARGIN_TOP_BOTTOM}"/></hp:tc>')
            row_parts.append('<hp:tr>' + "".join(cell_parts) + '</hp:tr>')

        # 3) 표 => 글자처럼 문단 안에 놓음(treatAsChar), 쪽이 넘어가면 줄 단위로 나눔, 제목 줄은 쪽마다 되풀이
        table_id = self.next_table_id
        self.next_table_id += 1
        return (f'<hp:run charPrIDRef="{CHAR_NORMAL}"><hp:tbl id="{table_id}" zOrder="0" numberingType="TABLE" '
                'textWrap="TOP_AND_BOTTOM" textFlow="BOTH_SIDES" lock="0" dropcapstyle="None" pageBreak="CELL" repeatHeader="1" '
                f'rowCnt="{row_count}" colCnt="{column_count}" cellSpacing="0" borderFillIDRef="3" noAdjust="0">'
                f'<hp:sz width="{TEXT_WIDTH}" widthRelTo="ABSOLUTE" height="{CELL_HEIGHT * row_count}" heightRelTo="ABSOLUTE" protect="0"/>'
                '<hp:pos treatAsChar="1" affectLSpacing="0" flowWithText="1" allowOverlap="0" holdAnchorAndSO="0" vertRelTo="PARA" '
                'horzRelTo="PARA" vertAlign="TOP" horzAlign="LEFT" vertOffset="0" horzOffset="0"/>'
                '<hp:outMargin left="0" right="0" top="0" bottom="0"/>'
                f'<hp:inMargin left="{CELL_MARGIN_SIDE}" right="{CELL_MARGIN_SIDE}" top="{CELL_MARGIN_TOP_BOTTOM}" '
                f'bottom="{CELL_MARGIN_TOP_BOTTOM}"/>'
                + "".join(row_parts) + '</hp:tbl></hp:run>')

    #------------------------------------------------------------------
    # 블록 하나 → 문단 하나
    #------------------------------------------------------------------
    def add_block(self, block):
        #-------------------------------------------------------------------
        if isinstance(block, Heading):
            char_id = CHAR_HEADINGS.get(block.level, CHAR_HEADING_SMALL)
            runs = _line_runs(text=block.text, char_id=char_id, bold_char_id=char_id)
            self.paragraphs.append((PARA_HEADING, runs))
        #-------------------------------------------------------------------
        elif isinstance(block, Table):
            self.paragraphs.append((PARA_BODY, [self._table_run(rows=block.rows)]))
        #-------------------------------------------------------------------
        elif isinstance(block, ListItem):
            if block.is_numbered():
                prefix = f'{block.marker} '   # 글에 적힌 번호 그대로 '3. '
            else:
                prefix = f'{LIST_BULLETS[block.level]} '
            runs = _lines_runs(lines=block.lines, first_prefix=prefix)
            self.paragraphs.append((PARA_LISTS[block.level], runs))
        #-------------------------------------------------------------------
        elif isinstance(block, Paragraph):
            self.paragraphs.append((PARA_BODY, _lines_runs(lines=block.lines)))

    #------------------------------------------------------------------
    # section0.xml 전체 => 쪽 설정은 첫 문단의 맨 앞 조각에 넣음
    #------------------------------------------------------------------
    def section_xml(self)->str:
        if len(self.paragraphs) == 0:         # 글이 없어도 쪽 설정을 담을 문단 하나는 있어야 함
            self.paragraphs.append((PARA_BODY, []))
        parts:list = []
        for paragraph_index, (para_id, runs) in enumerate(self.paragraphs):
            paragraph_id = "2147483648"       # 한글이 '번호 없음'으로 쓰는 값 (첫 문단만 0)
            all_runs = runs
            if paragraph_index == 0:
                paragraph_id = "0"
                all_runs = [SECTION_PROPERTY] + runs
            if len(all_runs) == 0:            # 빈 문단도 조각 하나는 있어야 함
                all_runs = [f'<hp:run charPrIDRef="{CHAR_NORMAL}"/>']
            parts.append(f'<hp:p id="{paragraph_id}" paraPrIDRef="{para_id}" styleIDRef="0" pageBreak="0" columnBreak="0" '
                         f'merged="0">' + "".join(all_runs) + '</hp:p>')
        return XML_HEAD + f'<hs:sec {NAMESPACES}>' + "".join(parts) + '</hs:sec>'


#----------------------------------------------------------------------
# content.hpf (묶음 목록) => 제목만 넣고 만든 날짜는 넣지 않음 (같은 글이면 같은 파일이 나오게)
# -in : title = '출장 결과 보고' (첫 제목, 없으면 '')
#----------------------------------------------------------------------
def _content_hpf(title:str)->str:
    return (XML_HEAD + f'<opf:package {NAMESPACES} version="" unique-identifier="" id="">'
            f'<opf:metadata><opf:title>{xml_text(title)}</opf:title><opf:language>ko</opf:language>'
            '<opf:meta name="creator" content="text">deepagent</opf:meta></opf:metadata>'
            '<opf:manifest><opf:item id="header" href="Contents/header.xml" media-type="application/xml"/>'
            '<opf:item id="section0" href="Contents/section0.xml" media-type="application/xml"/>'
            '<opf:item id="settings" href="settings.xml" media-type="application/xml"/></opf:manifest>'
            '<opf:spine><opf:itemref idref="header" linear="yes"/><opf:itemref idref="section0" linear="yes"/></opf:spine>'
            '</opf:package>')


#----------------------------------------------------------------------
# 블록 목록 → 한글 파일 내용
# => 3단계(양식에 맞춘 초안)에서 양식을 바탕으로 쓰는 변환을 따로 더할 수 있게 블록을 받는 함수를 둠 (DA-009 FR-012)
# -in : blocks = parse_markdown(...) 결과
# -out: data:bytes = .hwpx 파일 내용 (XML 에 넣을 수 없는 글자가 있으면 ValueError)
#----------------------------------------------------------------------
def blocks_to_hwpx(blocks:list)->bytes:
    # 1) 본문
    writer = _SectionWriter()
    title:str = ""
    for block in blocks:
        writer.add_block(block)
        if title == "" and isinstance(block, Heading):
            title = block.text
    section = writer.section_xml()

    # 2) 묶기 => mimetype 이 첫 항목이고 압축하지 않아야 한글이 형식을 알아봄
    entries = [("mimetype", MIMETYPE, False),
               ("version.xml", VERSION_XML.encode("utf-8"), True),
               ("Contents/header.xml", _header_xml().encode("utf-8"), True),
               ("Contents/section0.xml", section.encode("utf-8"), True),
               ("settings.xml", SETTINGS_XML.encode("utf-8"), True),
               ("META-INF/container.xml", CONTAINER_XML.encode("utf-8"), True),
               ("META-INF/manifest.xml", MANIFEST_XML.encode("utf-8"), True),
               ("Contents/content.hpf", _content_hpf(title=title).encode("utf-8"), True)]
    return make_zip(entries=entries)


#----------------------------------------------------------------------
# Markdown 글 → 한글 파일 내용
# -in : text = '# 안내\n- 첫째'
# -out: data:bytes = .hwpx 파일 내용 (XML 에 넣을 수 없는 글자가 있으면 ValueError)
#----------------------------------------------------------------------
def markdown_to_hwpx(text:str)->bytes:
    blocks = parse_markdown(text=text)
    return blocks_to_hwpx(blocks=blocks)
