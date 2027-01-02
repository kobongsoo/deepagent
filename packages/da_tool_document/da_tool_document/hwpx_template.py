#----------------------------------------------------------------------
# 한글(.hwpx) 양식의 {{칸}} 채우기 (DA-009 US4)
# - 표준 라이브러리만 쓴다 (hwpx_file.py 와 같은 규칙)
# - 양식 안에 {{수신}} · {{제목}} 처럼 적어 둔 자리만 바꾸고, 나머지 글 · 표 · 글꼴 · 그림은 원본 그대로 둔다
#   => XML 을 풀었다 다시 쓰지 않고, 원래 글에서 바꿀 자리만 잘라 넣는다 (다시 쓰면 띄어쓰기 · 이름공간이 바뀜)
# - 한글은 글 한 줄을 여러 조각(run)으로 나눠 저장한다. '{{제' + '목}}' 처럼 쪼개진 칸도 문단 안에서 이어 붙여 찾는다
# - 출처 : KS X 6101 (OWPML), 한글이 만든 공개 결재문서 103개의 XML 모양 (2026-12-25 확인)
#
# 호출 예시
# template = HwpxTemplate(data=open('공문.hwpx', 'rb').read())
# template.fields                                   # ['수신', '제목', '본문', '붙임'] — 문서에 나온 순서
# data = template.fill(values={'수신': '인사팀장', '제목': '교육 안내', '본문': '1. 일시\n2. 장소'})     # bytes
#----------------------------------------------------------------------
import html
import io
import re
import zipfile
from dataclasses import dataclass, field

from .check_marks import HwpxCheckChars, split_checks       # [bong][2027-01-01] DA-046
from .office_parts import ContentError, xml_text
# [bong][2026-12-31] 워드 양식과 함께 쓰는 부품은 옮김 (DA-044)
from .template_parts import CHARACTER, MARKER, TAG, TAG_NAME, apply_edits, copy_info, field_name

__all__ = ["HwpxTemplate"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
MAX_SECTION_BYTES = 20 * 1024 * 1024                                # 본문 XML 하나의 크기 상한 (압축을 푼 뒤) => 잘못 고른 큰 파일로 멈추지 않게
SECTION_NAME = re.compile(r"^Contents/section\d+\.xml$")            # 본문 파일 'Contents/section0.xml'
HEADER_NAME = "Contents/header.xml"                                 # 글자 모양 목록이 든 파일
PREVIEW_NAME = "Preview/PrvText.txt"                                # 탐색기 미리보기용 글 (없을 수도 있음)
CHAR_PROPERTY = re.compile(r'charPrIDRef="([^"]*)"')                # 조각의 글자 모양 번호
PAGE_BREAK = re.compile(r'\b(pageBreak|columnBreak)="1"')           # 문단 앞에서 쪽 · 단 나누기


# 문단 안의 글자 하나와 XML 에서의 자리
@dataclass
class _Letter:
    character:str                             # '제' ('\n' 은 줄바꿈 · 탭 자리 => 칸 이름이 그 자리를 넘지 못하게)
    start:int                                 # XML 글에서 시작 자리
    end:int                                   # 끝 자리 (이 자리는 포함하지 않음)
    char_property:str = "0"                   # 이 글자가 든 조각의 글자 모양 번호


# 문단 하나 (표 칸 안의 문단은 바깥 문단과 따로)
@dataclass
class _Paragraph:
    prefix:str                                # 'hp:'
    open_tag:str                              # '<hp:p id="0" paraPrIDRef="3" …>'
    end:int = 0                               # '</hp:p>' 바로 뒤 자리
    letters:list = field(default_factory=list)          # [_Letter, …]
    layout_spans:list = field(default_factory=list)     # 줄 위치 기억(linesegarray)의 (시작, 끝)

    def text(self)->str:
        return "".join(letter.character for letter in self.letters)


#######################################################################################################
# 본문 XML 읽기
#######################################################################################################
#----------------------------------------------------------------------
# 본문 XML → 문단 목록 => 글자마다 원래 자리를 기억한다
# -in : xml = section0.xml 의 글
# -out: paragraphs:list = [_Paragraph, …] (모양이 맞지 않는 XML 이면 ContentError)
#----------------------------------------------------------------------
def _read_paragraphs(xml:str)->list:
    if "<!" in xml:                           # 주석 · CDATA 는 한글이 쓰지 않음 => 자리를 잘못 셀 수 있어 받지 않음
        raise ContentError("본문에 읽을 수 없는 표시가 있습니다.")

    finished:list = []
    open_paragraphs:list = []                 # 열려 있는 문단들 (표 칸 안의 문단은 바깥 문단 위에 쌓임)
    open_names:list = []                      # 열려 있는 표시 이름 ['sec', 'p', 'run', 't']
    char_properties:list = []                 # 열려 있는 조각들의 글자 모양 번호
    layout_start:int = -1
    position:int = 0

    for match in TAG.finditer(xml):
        # 1) 표시 앞의 글 => <hp:t> 안의 글만 문서의 글 (수식 · 설정 값은 아님)
        is_document_text = len(open_names) > 0 and open_names[-1] == "t" and len(open_paragraphs) > 0
        if is_document_text:
            char_property = "0"
            if len(char_properties) > 0:
                char_property = char_properties[-1]
            for piece in CHARACTER.finditer(xml, position, match.start()):
                letter = _Letter(character=html.unescape(piece.group(0)), start=piece.start(), end=piece.end(), char_property=char_property)
                open_paragraphs[-1].letters.append(letter)
        position = match.end()

        # 2) 표시의 종류
        tag = match.group(0)
        name_match = TAG_NAME.match(tag)
        if name_match is None:                # '<?xml …?>'
            continue
        prefix = name_match.group(1)
        name = name_match.group(2)
        is_closing = tag.startswith("</")
        is_empty = tag.endswith("/>")

        # 3) 닫는 표시
        if is_closing:
            if len(open_names) == 0 or open_names[-1] != name:
                raise ContentError("본문의 모양이 맞지 않습니다.")
            open_names.pop()
            if name == "p":
                paragraph = open_paragraphs.pop()
                paragraph.end = match.end()
                finished.append(paragraph)
            elif name == "run":
                char_properties.pop()
            elif name == "linesegarray" and len(open_paragraphs) > 0:
                open_paragraphs[-1].layout_spans.append((layout_start, match.end()))
            continue

        # 4) 혼자 닫힌 표시 => 글 안의 줄바꿈 · 탭은 칸 이름이 넘지 못하는 자리
        if is_empty:
            is_break = name in ["lineBreak", "tab"] and len(open_names) > 0 and open_names[-1] == "t"
            if is_break and len(open_paragraphs) > 0:
                open_paragraphs[-1].letters.append(_Letter(character="\n", start=match.start(), end=match.end()))
            elif name == "linesegarray" and len(open_paragraphs) > 0:
                open_paragraphs[-1].layout_spans.append((match.start(), match.end()))
            continue

        # 5) 여는 표시
        open_names.append(name)
        if name == "p":
            open_paragraphs.append(_Paragraph(prefix=prefix, open_tag=tag))
        elif name == "run":
            property_match = CHAR_PROPERTY.search(tag)
            if property_match is None:
                char_properties.append("0")
            else:
                char_properties.append(property_match.group(1))
        elif name == "linesegarray":
            layout_start = match.start()

    if len(open_names) > 0:
        raise ContentError("본문이 중간에 끊겨 있습니다.")
    return finished


#######################################################################################################
# 칸 채우기
#######################################################################################################
#----------------------------------------------------------------------
# 한 줄을 <hp:t> 안에 넣을 모양으로 => 탭은 한글의 탭 표시로
# -in : line = '일시:\t10월 2일', prefix = 'hp:'
# -out: xml:str = '일시:<hp:tab/>10월 2일' (넣을 수 없는 글자면 ValueError)
#----------------------------------------------------------------------
def _line_xml(line:str, prefix:str)->str:
    pieces:list = []
    for piece in line.split("\t"):
        pieces.append(xml_text(piece))
    return f'<{prefix}tab/>'.join(pieces)


#----------------------------------------------------------------------
# [bong][2027-01-01] 한 줄의 [확인 필요] 만 눈에 띄는 글자 모양으로 (DA-046)
# => 표시 앞에서 조각을 닫고, 표시를 제 조각에 넣은 뒤, 원래 글자 모양의 조각을 다시 연다
# -in : line = '담당: [확인 필요]', char_property = '7', chars = HwpxCheckChars
#----------------------------------------------------------------------
def _marked_line_xml(line:str, prefix:str, char_property:str, chars:HwpxCheckChars)->str:
    parts:list = []
    for piece, is_check in split_checks(line):
        shown = _line_xml(line=piece, prefix=prefix)
        if is_check:
            close = f'</{prefix}t></{prefix}run>'
            check_id = chars.id_for(char_property)
            shown = (f'{close}<{prefix}run charPrIDRef="{check_id}"><{prefix}t>{shown}{close}'
                     f'<{prefix}run charPrIDRef="{char_property}"><{prefix}t>')
        parts.append(shown)
    return "".join(parts)


#----------------------------------------------------------------------
# 둘째 줄부터 넣을 문단들 => 칸이 있던 문단의 문단 모양 · 글자 모양을 그대로 따름
# -in : paragraph = 칸이 있던 문단, lines = ['2. 장소', ''], char_property = '7'
#----------------------------------------------------------------------
def _more_paragraphs(paragraph:_Paragraph, lines:list, char_property:str, chars:HwpxCheckChars)->str:
    prefix = paragraph.prefix
    open_tag = PAGE_BREAK.sub(r'\1="0"', paragraph.open_tag)        # 쪽 나누기는 첫 문단에만
    parts:list = []
    for line in lines:
        parts.append(f'{open_tag}<{prefix}run charPrIDRef="{char_property}"><{prefix}t>'
                     f'{_marked_line_xml(line=line, prefix=prefix, char_property=char_property, chars=chars)}'
                     f'</{prefix}t></{prefix}run></{prefix}p>')
    return "".join(parts)


#----------------------------------------------------------------------
# 문단 하나에서 바꿀 자리 찾기
# -in : values = {'제목': '교육 안내'} (없는 칸은 빈칸)
# -out: edits:list = [(시작, 끝, 새 글), …] — 칸이 없는 문단이면 []
#----------------------------------------------------------------------
def _paragraph_edits(paragraph:_Paragraph, values:dict, chars:HwpxCheckChars)->list:
    text = paragraph.text()
    matches = list(MARKER.finditer(text))
    if len(matches) == 0:
        return []

    edits:list = []
    for match in matches:
        lines = values.get(field_name(match), "").split("\n")
        letters = paragraph.letters[match.start():match.end()]
        is_alone = text.strip() == match.group(0)                   # 문단에 이 칸만 있는지

        # 1) 여러 줄일 때 => 칸만 있는 문단이면 줄마다 새 문단, 다른 글과 함께 있으면 그 자리에서 줄바꿈
        if is_alone and len(lines) > 1:
            more = _more_paragraphs(paragraph=paragraph, lines=lines[1:], char_property=letters[0].char_property, chars=chars)
            edits.append((paragraph.end, paragraph.end, more))
            lines = lines[:1]
        line_parts:list = []
        for line in lines:
            line_parts.append(_marked_line_xml(line=line, prefix=paragraph.prefix, char_property=letters[0].char_property, chars=chars))
        new_text = f'<{paragraph.prefix}lineBreak/>'.join(line_parts)

        # 2) 칸의 첫 글자 자리에 넣고, 나머지 글자('{제목}}')는 지움
        edits.append((letters[0].start, letters[0].end, new_text))
        for letter in letters[1:]:
            edits.append((letter.start, letter.end, ""))

    # 3) 이 문단의 줄 위치 기억을 지움 => 남겨 두면 한글이 예전 글 길이로 줄을 놓아 글이 겹친다 (지우면 열 때 다시 계산)
    for start, end in paragraph.layout_spans:
        edits.append((start, end, ""))
    return edits


#######################################################################################################
# 양식 파일 하나
#######################################################################################################
class HwpxTemplate:

    #------------------------------------------------------------------
    # 양식 읽기
    # -in : data = .hwpx 파일 내용
    # -out: fields = 칸 이름들 (문서에 나온 순서, 여러 번 나와도 한 번만). 못 쓰는 파일이면 ContentError
    #------------------------------------------------------------------
    def __init__(self, data:bytes):
        assert data, f'data is empty'
        self.entries:list = []                # [(ZipInfo, 내용), …] — 원본 순서 그대로
        self.sections:dict = {}               # 파일 이름 → (XML 글, [_Paragraph, …])
        self.fields:list = []

        # 1) 압축 풀기
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                for info in archive.infolist():
                    if SECTION_NAME.match(info.filename) and info.file_size > MAX_SECTION_BYTES:
                        raise ContentError("양식 파일이 너무 큽니다.")
                    self.entries.append((info, archive.read(info)))
        except (zipfile.BadZipFile, RuntimeError, NotImplementedError, EOFError, OSError) as e:
            raise ContentError("한글(.hwpx) 파일이 아니거나 깨졌습니다. (.hwp 는 한글에서 .hwpx 로 다시 저장하세요)") from e

        # 2) 본문에서 칸 찾기
        for info, content in self.entries:
            if not SECTION_NAME.match(info.filename):
                continue
            try:
                xml = content.decode("utf-8")
            except UnicodeDecodeError as e:
                raise ContentError("본문을 읽을 수 없습니다. 암호가 걸린 파일이면 암호를 풀고 다시 저장하세요.") from e
            self.sections[info.filename] = (xml, _read_paragraphs(xml))
        if len(self.sections) == 0:
            raise ContentError("한글(.hwpx) 문서의 본문이 없습니다.")
        self.fields = self._find_fields()
        if len(self.fields) == 0:
            raise ContentError("칸 표시가 없습니다. 채울 자리에 {{제목}} 처럼 적어 두세요.")

    # 칸 이름들 => 문서에서 위에 있는 것부터
    def _find_fields(self)->list:
        fields:list = []
        for xml, paragraphs in self.sections.values():
            found:list = []                   # [(자리, 이름)] — 표 칸 안의 문단이 바깥 문단보다 먼저 끝나므로 자리로 다시 세움
            for paragraph in paragraphs:
                for match in MARKER.finditer(paragraph.text()):
                    found.append((paragraph.letters[match.start()].start, field_name(match)))
            for start, name in sorted(found):
                if name != "" and name not in fields:
                    fields.append(name)
        return fields

    #------------------------------------------------------------------
    # 칸을 채운 새 파일 만들기 => 원본은 그대로
    # -in : values = {'수신': '인사팀장', '본문': '1. 일시\n2. 장소'} (주지 않은 칸은 빈칸이 됨)
    # -out: data:bytes = .hwpx 파일 내용 (넣을 수 없는 글자가 있으면 ValueError)
    #------------------------------------------------------------------
    def fill(self, values:dict)->bytes:
        # [bong][2027-01-01] 본문을 먼저 채움 => [확인 필요] 에 쓸 글자 모양이 header.xml 에 더해지는데, 파일 안에서는 header 가 앞에 있음 (DA-046)
        chars = HwpxCheckChars(header="")
        for info, content in self.entries:
            if info.filename == HEADER_NAME:
                chars = HwpxCheckChars(header=content.decode("utf-8", "replace"))
        new_sections:dict = {}
        for name, (xml, paragraphs) in self.sections.items():
            edits:list = []
            for paragraph in paragraphs:
                edits.extend(_paragraph_edits(paragraph=paragraph, values=values, chars=chars))
            new_sections[name] = apply_edits(xml=xml, edits=edits).encode("utf-8")

        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as archive:
            for info, content in self.entries:
                new_content = content
                if info.filename in new_sections:
                    new_content = new_sections[info.filename]
                elif info.filename == HEADER_NAME and len(chars.added) > 0:         # 더한 모양이 없으면 원본 그대로
                    new_content = chars.header.encode("utf-8")
                elif info.filename == PREVIEW_NAME:
                    new_content = self._preview(content=content, values=values)

                # 순서 · 날짜 · 압축 방법은 원본 그대로 (mimetype 은 맨 앞에 압축하지 않은 채 있어야 함)
                archive.writestr(copy_info(info), new_content)
        return buffer.getvalue()

    # 미리보기 글의 칸도 채움 => 탐색기 미리보기에 '{{제목}}' 이 남지 않게 (읽을 수 없는 모양이면 그대로 둠)
    def _preview(self, content:bytes, values:dict)->bytes:
        try:
            text = content.decode("utf-8")
        except UnicodeDecodeError:
            return content

        def fill_one(match)->str:
            return values.get(field_name(match), "").replace("\n", "\r\n")
        return MARKER.sub(fill_one, text).encode("utf-8")
