#----------------------------------------------------------------------
# 워드(.docx) 양식의 {{칸}} 채우기 (DA-044 US3)
# - 한글 양식(hwpx_template.py)과 같은 규칙 : 양식에 {{제목}} 처럼 적어 둔 자리만 바꾸고 나머지는 원본 그대로 둔다
# - 본문 · 표 · 글상자 · 머리말 · 꼬리말 · 각주에 있는 칸을 모두 채운다
# - 워드는 글 한 줄을 여러 조각(w:r)으로 나눠 저장한다. '{{제' + '목}}' 처럼 쪼개진 칸도 문단 안에서 이어 붙여 찾는다
# - python-docx 로 열어 다시 저장하지 않는다 => 글상자 · 머리말의 칸을 놓치고, 칸 밖의 내용도 바뀔 수 있어서
# - 출처 : ECMA-376 (WordprocessingML)
#
# 호출 예시
# template = DocxTemplate(data=open('보고서.docx', 'rb').read())
# template.fields                                   # ['제목', '기간', '결과'] — 본문에 나온 순서, 그다음 머리말 · 꼬리말
# data = template.fill(values={'제목': '부산 출장', '결과': '첫째\n둘째'})        # bytes
# template.notices                                  # ['메모가 남아 있습니다 …'] — 넣을 때 사용자에게 알릴 것
#----------------------------------------------------------------------
import html
import io
import re
import zipfile
from dataclasses import dataclass, field

from .check_marks import marked_word_properties, split_checks       # [bong][2027-01-01] DA-046
from .office_parts import ContentError, xml_text
from .template_parts import CHARACTER, MARKER, TAG, TAG_NAME, apply_edits, copy_info, field_name

__all__ = ["DocxTemplate"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
MAX_PART_BYTES = 20 * 1024 * 1024                                   # 칸을 찾을 XML 하나의 크기 상한 (압축을 푼 뒤)
MAX_TOTAL_BYTES = 200 * 1024 * 1024                                 # 압축을 모두 푼 크기의 상한 => 압축 폭탄으로 메모리가 차지 않게
TEXT_PART = re.compile(r"^word/(document|header|footer|footnotes|endnotes)\d*\.xml$")
OLD_FILE_MARK = b"\xd0\xcf\x11\xe0"                                 # 옛 워드(.doc)나 암호를 건 파일의 첫 글자들
WORD_SPACES = ["http://schemas.openxmlformats.org/wordprocessingml/2006/main", "http://purl.oclc.org/ooxml/wordprocessingml/main"]
REVISION_NAMES = ["ins", "del", "moveFrom", "moveTo"]               # 변경 내용 추적 표시
# 새 문단에 베끼지 않을 것 => 쪽 나누기는 첫 문단에만, 예전 모양 기록은 필요 없음
DROPPED_PROPERTIES = r"<{0}pageBreakBefore\b[^>]*/>|<{0}(pPrChange|rPrChange)\b.*?</{0}\1>|<{0}(?:ins|del|moveFrom|moveTo)\b[^>]*/>"
KEEP_SPACE = ' xml:space="preserve"'                                # 없으면 워드가 글 앞뒤의 빈칸을 버림


# 문단 안의 글자 하나와 XML 에서의 자리
@dataclass
class _Letter:
    character:str                             # '\n' = 줄바꿈 · 탭 자리 => 칸 이름이 그 자리를 넘지 못하게
    start:int
    end:int
    run_properties:str = ""                   # 이 글자가 든 조각의 글자 모양 '<w:rPr>…</w:rPr>'
    text_tag:tuple = (0, 0)                   # 이 글자가 든 <w:t …> 표시의 (시작, 끝)
    is_revision:bool = False                  # 변경 내용 추적 안의 글인지


# 문단 하나 (글상자 안의 문단은 바깥 문단과 따로)
@dataclass
class _Paragraph:
    end:int = 0                               # '</w:p>' 바로 뒤 자리
    properties:str = ""                       # '<w:pPr>…</w:pPr>'
    letters:list = field(default_factory=list)
    revisions:list = field(default_factory=list)        # 변경 내용 추적 표시가 시작되는 자리들
    run_properties:str = ""                   # 지금 읽고 있는 조각의 글자 모양

    def text(self)->str:
        return "".join(letter.character for letter in self.letters)


#######################################################################################################
# 본문 읽기
#######################################################################################################
# 워드 글의 이름공간 앞말 -out: 'w:' (보통), 앞말 없이 쓰는 파일이면 ''
def _word_prefix(xml:str)->str:
    for space in WORD_SPACES:
        matched = re.search(r"""\sxmlns(?::(\w+))?=["']""" + re.escape(space) + r"""["']""", xml)
        if matched is not None:
            return "" if matched.group(1) is None else f'{matched.group(1)}:'
    raise ContentError("워드(.docx) 문서의 본문을 읽을 수 없습니다.")


#----------------------------------------------------------------------
# XML → 문단 목록 => 글자마다 원래 자리를 기억한다
# -in : xml = document.xml 의 글, prefix = 'w:'
# -out: paragraphs:list = [_Paragraph, …] (모양이 맞지 않는 XML 이면 ContentError)
#----------------------------------------------------------------------
def _read_paragraphs(xml:str, prefix:str)->list:
    if "<!" in xml:                           # 주석 · CDATA 가 있으면 자리를 잘못 셀 수 있어 받지 않음
        raise ContentError("본문에 읽을 수 없는 표시가 있습니다.")

    finished:list = []
    open_paragraphs:list = []                 # 열려 있는 문단들 (글상자 안의 문단은 바깥 문단 위에 쌓임)
    open_tags:list = []                       # 열려 있는 표시 [(이름, 시작 자리, 끝 자리), …]
    revision_depth:int = 0                    # 변경 내용 추적 안에 몇 겹 들어와 있는지
    position:int = 0

    for match in TAG.finditer(xml):
        # 1) 표시 앞의 글 => <w:t> 안의 글만 문서의 글
        is_document_text = len(open_tags) > 0 and open_tags[-1][0] == "t" and len(open_paragraphs) > 0
        if is_document_text:
            paragraph = open_paragraphs[-1]
            for piece in CHARACTER.finditer(xml, position, match.start()):
                paragraph.letters.append(_Letter(character=html.unescape(piece.group(0)), start=piece.start(), end=piece.end(),
                                                 run_properties=paragraph.run_properties, text_tag=open_tags[-1][1:],
                                                 is_revision=revision_depth > 0))
        position = match.end()

        # 2) 표시의 종류 => 워드 글의 표시가 아니면 이름 앞에 앞말을 붙여 두어 'p' · 't' 와 섞이지 않게
        tag = match.group(0)
        name_match = TAG_NAME.match(tag)
        if name_match is None:                # '<?xml …?>'
            continue
        name = name_match.group(2)
        if name_match.group(1) != prefix:
            name = name_match.group(1) + ":" + name
        is_closing = tag.startswith("</")
        is_empty = tag.endswith("/>")
        paragraph = open_paragraphs[-1] if len(open_paragraphs) > 0 else None

        # 3) 닫는 표시
        if is_closing:
            if len(open_tags) == 0 or open_tags[-1][0] != name:
                raise ContentError("본문의 모양이 맞지 않습니다.")
            _, start, _ = open_tags.pop()
            parent = open_tags[-1][0] if len(open_tags) > 0 else ""
            if name == "p":
                finished_paragraph = open_paragraphs.pop()
                finished_paragraph.end = match.end()
                finished.append(finished_paragraph)
            elif name == "pPr" and parent == "p":
                paragraph.properties = xml[start:match.end()]
            elif name == "rPr" and parent == "r" and paragraph is not None:
                paragraph.run_properties = xml[start:match.end()]
            elif name in REVISION_NAMES:
                revision_depth -= 1
            continue

        # 4) 혼자 닫힌 표시
        if is_empty:
            is_break = name in ["br", "cr", "tab", "noBreakHyphen", "sym"] and len(open_tags) > 0 and open_tags[-1][0] == "r"
            if is_break and paragraph is not None:
                paragraph.letters.append(_Letter(character="\n", start=match.start(), end=match.end()))
            continue

        # 5) 여는 표시
        open_tags.append((name, match.start(), match.end()))
        if name == "p":
            open_paragraphs.append(_Paragraph())
        elif name == "r" and paragraph is not None:
            paragraph.run_properties = ""
        elif name in REVISION_NAMES:
            revision_depth += 1
            if paragraph is not None:
                paragraph.revisions.append(match.start())

    if len(open_tags) > 0:
        raise ContentError("본문이 중간에 끊겨 있습니다.")
    return finished


#######################################################################################################
# 칸 채우기
#######################################################################################################
# 한 줄을 <w:t> 안에 넣을 모양으로 => 탭은 워드의 탭 표시로 (넣을 수 없는 글자면 ValueError)
def _line_xml(line:str, prefix:str)->str:
    pieces:list = []
    for piece in line.split("\t"):
        pieces.append(xml_text(piece))
    return f'</{prefix}t><{prefix}tab/><{prefix}t{KEEP_SPACE}>'.join(pieces)


#----------------------------------------------------------------------
# [bong][2027-01-01] 한 줄의 [확인 필요] 만 눈에 띄는 글자 모양으로 (DA-046)
# => 표시 앞에서 조각을 닫고, 표시를 제 조각에 넣은 뒤, 원래 글자 모양의 조각을 다시 연다
# -in : line = '담당: [확인 필요]', run_properties = '<w:rPr>…</w:rPr>' 또는 ''
#----------------------------------------------------------------------
def _marked_line_xml(line:str, prefix:str, run_properties:str)->str:
    parts:list = []
    for piece, is_check in split_checks(line):
        shown = _line_xml(line=piece, prefix=prefix)
        if is_check:
            close = f'</{prefix}t></{prefix}r>'
            marked = marked_word_properties(properties=run_properties, prefix=prefix)
            shown = (f'{close}<{prefix}r>{marked}<{prefix}t{KEEP_SPACE}>{shown}{close}'
                     f'<{prefix}r>{run_properties}<{prefix}t{KEEP_SPACE}>')
        parts.append(shown)
    return "".join(parts)


#----------------------------------------------------------------------
# 둘째 줄부터 넣을 문단들 => 칸이 있던 문단의 문단 모양 · 글자 모양을 그대로 따름
# -in : paragraph = 칸이 있던 문단, lines = ['2. 장소', ''], run_properties = '<w:rPr>…</w:rPr>'
#----------------------------------------------------------------------
def _more_paragraphs(paragraph:_Paragraph, lines:list, run_properties:str, prefix:str)->str:
    dropped = re.compile(DROPPED_PROPERTIES.format(re.escape(prefix)), re.DOTALL)
    paragraph_properties = dropped.sub("", paragraph.properties)
    letter_properties = dropped.sub("", run_properties)
    parts:list = []
    for line in lines:
        parts.append(f'<{prefix}p>{paragraph_properties}<{prefix}r>{letter_properties}<{prefix}t{KEEP_SPACE}>'
                     f'{_marked_line_xml(line=line, prefix=prefix, run_properties=letter_properties)}'
                     f'</{prefix}t></{prefix}r></{prefix}p>')
    return "".join(parts)


#----------------------------------------------------------------------
# 문단 하나에서 바꿀 자리 찾기
# -in : values = {'제목': '교육 안내'} (없는 칸은 빈칸)
# -out: edits:list = [(시작, 끝, 새 글), …] — 칸이 없는 문단이면 []
#----------------------------------------------------------------------
def _paragraph_edits(xml:str, paragraph:_Paragraph, values:dict, prefix:str)->list:
    text = paragraph.text()
    edits:list = []
    text_tags:set = set()                                           # 글이 바뀌는 <w:t> 표시들
    for match in MARKER.finditer(text):
        lines = values.get(field_name(match), "").split("\n")
        letters = paragraph.letters[match.start():match.end()]

        # 1) 여러 줄일 때 => 칸만 있는 문단이면 줄마다 새 문단, 아니면 그 자리에서 줄바꿈
        #    (구역을 나누는 문단을 베끼면 쪽 설정이 되풀이되므로 그때도 줄바꿈으로)
        is_alone = text.strip() == match.group(0)
        has_section = f'<{prefix}sectPr' in paragraph.properties
        if is_alone and not has_section and len(lines) > 1:
            more = _more_paragraphs(paragraph=paragraph, lines=lines[1:], run_properties=letters[0].run_properties, prefix=prefix)
            edits.append((paragraph.end, paragraph.end, more))
            lines = lines[:1]
        line_parts:list = []
        for line in lines:
            line_parts.append(_marked_line_xml(line=line, prefix=prefix, run_properties=letters[0].run_properties))
        new_text = f'</{prefix}t><{prefix}br/><{prefix}t{KEEP_SPACE}>'.join(line_parts)

        # 2) 칸의 첫 글자 자리에 넣고, 나머지 글자('{제목}}')는 지움
        edits.append((letters[0].start, letters[0].end, new_text))
        for letter in letters[1:]:
            edits.append((letter.start, letter.end, ""))
        for letter in letters:
            text_tags.add(letter.text_tag)

    # 3) 글이 바뀐 조각은 앞뒤 빈칸을 지키게 함
    for start, end in text_tags:
        if "xml:space" not in xml[start:end]:
            edits.append((end - 1, end - 1, KEEP_SPACE))
    return edits


#######################################################################################################
# 양식 파일 하나 — HwpxTemplate 과 같은 모양 (fields · fill)
#######################################################################################################
class DocxTemplate:

    #------------------------------------------------------------------
    # 양식 읽기
    # -in : data = .docx 파일 내용
    # -out: fields = 칸 이름들 (여러 번 나와도 한 번만), notices = 알릴 것. 못 쓰는 파일이면 ContentError
    #------------------------------------------------------------------
    def __init__(self, data:bytes):
        assert data, f'data is empty'
        self.entries:list = []                # [(ZipInfo, 내용), …] — 원본 순서 그대로
        self.parts:dict = {}                  # 파일 이름 → (XML 글, 앞말, [_Paragraph, …])
        self.fields:list = []
        self.notices:list = []

        # 1) 압축 풀기
        if data.startswith(OLD_FILE_MARK):
            raise ContentError("옛 워드(.doc) 파일이거나 암호가 걸려 있습니다. 워드에서 암호를 풀고 .docx 로 다시 저장하세요.")
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                infos = archive.infolist()
                is_part_big = any(TEXT_PART.match(info.filename) and info.file_size > MAX_PART_BYTES for info in infos)
                if is_part_big or sum(info.file_size for info in infos) > MAX_TOTAL_BYTES:
                    raise ContentError("양식 파일이 너무 큽니다.")
                for info in infos:
                    self.entries.append((info, archive.read(info)))
        except (zipfile.BadZipFile, RuntimeError, NotImplementedError, EOFError, OSError) as e:
            raise ContentError("워드(.docx) 파일이 아니거나 깨졌습니다.") from e
        self._check_kind()

        # 2) 칸 찾기
        for info, content in self.entries:
            if not TEXT_PART.match(info.filename):
                continue
            try:
                xml = content.decode("utf-8")
            except UnicodeDecodeError as e:
                raise ContentError("본문을 읽을 수 없습니다. 워드에서 .docx 로 다시 저장하세요.") from e
            prefix = _word_prefix(xml)
            self.parts[info.filename] = (xml, prefix, _read_paragraphs(xml=xml, prefix=prefix))
        if not any(name.startswith("word/document") for name in self.parts):
            raise ContentError("워드(.docx) 문서의 본문이 없습니다.")
        self._find_fields()
        if len(self.fields) == 0:
            raise ContentError("칸 표시가 없습니다. 채울 자리에 {{제목}} 처럼 적어 두세요.")
        self._find_notices()

    # 받지 않는 워드 파일 (매크로 · 서식 파일)
    def _check_kind(self):
        types:bytes = b""
        for info, content in self.entries:
            if info.filename.lower().endswith("vbaproject.bin"):
                raise ContentError("매크로가 든 워드 파일은 양식으로 쓸 수 없습니다. 매크로를 빼고 .docx 로 다시 저장하세요.")
            if info.filename == "[Content_Types].xml":
                types = content
        if b"macroEnabled" in types:
            raise ContentError("매크로가 든 워드 파일은 양식으로 쓸 수 없습니다. 매크로를 빼고 .docx 로 다시 저장하세요.")
        if b"wordprocessingml.template.main+xml" in types:
            raise ContentError("워드 서식 파일(.dotx)입니다. 워드에서 .docx 로 다시 저장하세요.")

    # 칸 이름들 => 본문에서 위에 있는 것부터, 그다음 머리말 · 꼬리말 · 각주
    def _find_fields(self):
        names = sorted(self.parts, key=lambda name: (not name.startswith("word/document"), name))
        for part_name in names:
            _, _, paragraphs = self.parts[part_name]
            found:list = []                   # [(자리, 이름)] — 글상자 안의 문단이 바깥 문단보다 먼저 끝나므로 자리로 다시 세움
            for paragraph in paragraphs:
                for match in MARKER.finditer(paragraph.text()):
                    letters = paragraph.letters[match.start():match.end()]
                    # 칸 자리에 변경 내용 추적이 걸려 있으면 지운 글이 새 문서에 숨어 남을 수 있음
                    has_revision_inside = any(letters[0].start < start < letters[-1].end for start in paragraph.revisions)
                    if has_revision_inside or any(letter.is_revision for letter in letters):
                        raise ContentError(f"'{field_name(match)}' 칸에 변경 내용 추적이 남아 있습니다. 워드에서 변경 내용을 모두 적용한 뒤 다시 저장하세요.")
                    found.append((letters[0].start, field_name(match)))
            for _, name in sorted(found):
                if name != "" and name not in self.fields:
                    self.fields.append(name)

    # 양식을 넣을 때 알릴 것 => 저절로 지우지는 않음
    def _find_notices(self):
        contents = {info.filename: content for info, content in self.entries}
        if "word/comments.xml" in contents:
            self.notices.append("메모가 남아 있습니다. 새로 만드는 문서에도 그대로 들어갑니다.")
        if any(len(paragraph.revisions) > 0 for _, _, paragraphs in self.parts.values() for paragraph in paragraphs):
            self.notices.append("칸 밖에 변경 내용 추적이 남아 있습니다. 새로 만드는 문서에도 그대로 들어갑니다.")
        author = re.search(rb"<(?:cp:lastModifiedBy|dc:creator)>([^<]+)<", contents.get("docProps/core.xml", b""))
        if author is not None:
            self.notices.append("문서 속성에 만든 사람이 남아 있습니다. 새로 만드는 문서에도 그대로 들어갑니다.")
        if any(name.endswith(".rels") and b'TargetMode="External"' in content and (b"/image" in content or b"attachedTemplate" in content)
               for name, content in contents.items()):
            self.notices.append("바깥 파일(그림 · 서식)에 연결된 곳이 있습니다. 다른 컴퓨터에서는 보이지 않을 수 있습니다.")

    #------------------------------------------------------------------
    # 칸을 채운 새 파일 만들기 => 원본은 그대로
    # -in : values = {'제목': '부산 출장', '결과': '첫째\n둘째'} (주지 않은 칸은 빈칸이 됨)
    # -out: data:bytes = .docx 파일 내용 (넣을 수 없는 글자가 있으면 ValueError)
    #------------------------------------------------------------------
    def fill(self, values:dict)->bytes:
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as archive:
            for info, content in self.entries:
                new_content = content
                if info.filename in self.parts:
                    xml, prefix, paragraphs = self.parts[info.filename]
                    edits:list = []
                    for paragraph in paragraphs:
                        edits.extend(_paragraph_edits(xml=xml, paragraph=paragraph, values=values, prefix=prefix))
                    if len(edits) > 0:
                        new_content = apply_edits(xml=xml, edits=edits).encode("utf-8")
                archive.writestr(copy_info(info), new_content)
        return buffer.getvalue()
