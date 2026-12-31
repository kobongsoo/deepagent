#----------------------------------------------------------------------
# 칸 표시가 없는 한글 · 워드 문서의 문단을 자리와 함께 읽고, 고른 글만 {{칸}} 으로 바꾸기 (DA-044 US4)
# - 바꾸는 것은 고른 글자와 지우기로 한 문단뿐 => 나머지 XML 은 한 글자도 바뀌지 않는다
# - 옛 글이 숨어 남는 곳(미리보기 글 · 그림, 문서 속성의 제목 · 만든 사람)은 비운다
# - 무엇을 칸으로 할지는 여기서 정하지 않는다 (recipes/maker/form_maker.py)
#
# 호출 예시
# source = FormSource(data=data, extension='.docx')
# source.paragraphs[3].text                               # '부산 지사의 냉방 장비 점검'
# new_data = source.convert(blanks=[(3, 0, 14, '목적')], removed=[4, 5])
#----------------------------------------------------------------------
import html
import io
import re
import zipfile
from dataclasses import dataclass, field

from .docx_template import DocxTemplate, _word_prefix
from .hwpx_template import HwpxTemplate
from .office_parts import ContentError, xml_text
from .template_parts import CHARACTER, MARKER, TAG, TAG_NAME, apply_edits, copy_info

__all__ = ["FormSource", "SourceCell", "SourceParagraph"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
MAX_PART_BYTES = 20 * 1024 * 1024
MAX_TOTAL_BYTES = 200 * 1024 * 1024                    # 압축을 모두 푼 크기의 상한
TEXT_PARTS = {".docx": re.compile(r"^word/(document|header|footer|footnotes|endnotes)\d*\.xml$"),
              ".hwpx": re.compile(r"^Contents/section\d+\.xml$")}
HWPX_PREFIX = "hp:"
# 본문이 아닌 곳에 놓인 문단 → 화면에 보일 이름
PLACES = {"header": "머리말", "footer": "꼬리말", "footnotes": "각주", "endnotes": "미주", "footNote": "각주", "endNote": "미주",
          "txbxContent": "글상자", "drawText": "글상자", "sdtContent": "입력 칸"}
# 문단 안에 있으면 글만 바꿔서는 옛 내용이 남는 것 → 까닭
BLOCKERS = {"drawing": "그림", "pict": "그림", "object": "개체", "pic": "그림", "rect": "도형", "ellipse": "도형", "line": "도형", "polygon": "도형", "curve": "도형",
            "container": "도형 묶음", "ole": "개체", "chart": "차트", "video": "동영상", "equation": "수식", "oMath": "수식",
            "hyperlink": "링크", "fldChar": "자동 필드", "fldSimple": "자동 필드", "fieldBegin": "자동 필드", "txbxContent": "글상자",
            "footnoteReference": "각주", "endnoteReference": "미주", "footNote": "각주", "endNote": "미주", "commentReference": "메모"}
# 문단을 통째로 지우면 문서 모양이 바뀌는 것 => 글만 지우고 문단은 둠
SHELL_TAGS = ["sectPr", "secPr", "colPr", "bookmarkStart", "bookmarkEnd", "commentRangeStart", "commentRangeEnd", "newNum", "pageNum"]
CELL_STYLE = re.compile(r'borderFillIDRef="([^"]*)"')
ATTRIBUTE = re.compile(r'(?:\w+:)?(\w+)="([^"]*)"')
REVISION = re.compile(r"<w:(?:ins|del|moveFrom|moveTo)\b|<hp:(?:insertBegin|deleteBegin)\b")
METADATA = re.compile(r"(<(dc:title|dc:subject|dc:creator|dc:description|cp:keywords|cp:lastModifiedBy|cp:category|opf:title|Company|Manager)\b[^>]*>)[^<]*(</\2>)")
HWPX_METADATA = re.compile(r'(<opf:meta\b[^>]*name="(?:creator|subject|description|lastsaveby|keyword)"[^>]*>)[^<]*(</opf:meta>)')
THUMBNAIL_LINK = re.compile(r"<Relationship\b[^>]*metadata/thumbnail[^>]*/>")
# 1 x 1 흰 그림 => 옛 문서의 첫 쪽이 미리보기로 남지 않게
WHITE_PNG = bytes.fromhex("89504e470d0a1a0a0000000d4948445200000001000000010802000000907753de0000000c49444154789c63f8"
                          "ffff3f0005fe02fe0def46b80000000049454e44ae426082")


# [bong][2026-12-31] 표의 칸 하나 (빈 양식 읽기, DA-044 US9) => 합친 칸이 있어도 어느 줄 · 열인지 알게
@dataclass
class SourceCell:
    column:int = 0                            # 격자에서 몇 번째 열인지 (0부터)
    width:int = 1                             # 합친 열 수
    height:int = 1                            # 합친 줄 수
    style:str = ""                            # 바탕색 · 테두리 번호 => 이름 칸과 값 칸을 가르는 데 씀
    is_hidden:bool = False                    # 위 칸에 합쳐져 보이지 않는 칸 (워드)


# 글자 하나의 자리
@dataclass
class _Letter:
    character:str                             # '\n' = 줄바꿈 · 탭 자리
    start:int
    end:int


# 문단 하나
@dataclass
class SourceParagraph:
    part:str                                  # 'word/document.xml'
    start:int                                 # '<w:p' 의 자리
    end:int = 0                               # '</w:p>' 바로 뒤 자리
    letters:list = field(default_factory=list)
    place:str = ""                            # '' = 본문, 아니면 '머리말' · '글상자' …
    cell:tuple = ()                           # 표 안이면 (표 번호, 줄, 칸)
    depth:int = 0                             # 표가 몇 겹인지 (0 = 표 밖)
    tags:set = field(default_factory=set)     # 문단 안에 든 표시 이름들
    layouts:list = field(default_factory=list)          # 한글의 줄 위치 기억 (시작, 끝)
    text:str = ""

    # 글만 바꿔서는 안 되는 까닭 ('' 이면 바꿔도 됨)
    def blocker(self)->str:
        for name, reason in BLOCKERS.items():
            if name in self.tags:
                return reason
        return ""


#----------------------------------------------------------------------
# [bong][2026-12-31] 칸의 자리 · 크기 표시 읽기 (DA-044 US9)
# -in : key = (표, 줄, 칸), name = 'cellAddr' · 'cellSpan'(한글) · 'gridSpan' · 'vMerge' · 'shd'(워드), parent = 바로 바깥 표시
#----------------------------------------------------------------------
def _read_cell(cells:dict, key:tuple, name:str, tag:str, parent:str):
    cell = cells.get(key)
    if cell is None:
        return
    values = dict(ATTRIBUTE.findall(tag))
    if name == "cellAddr":
        cell.column = int(values.get("colAddr", "0"))
    elif name == "cellSpan":
        cell.width, cell.height = int(values.get("colSpan", "1")), int(values.get("rowSpan", "1"))
    elif name == "gridSpan" and parent == "tcPr":
        cell.width = int(values.get("val", "1"))
    elif name == "vMerge" and parent == "tcPr":
        cell.is_hidden = values.get("val", "continue") == "continue"
    elif name == "shd" and parent == "tcPr":
        cell.style = values.get("fill", "")


# [bong][2026-12-31] 워드는 칸의 열 번호를 적지 않음 => 앞 칸들의 너비를 더하고, 아래로 합친 줄 수를 셈
def _place_word_cells(cells:dict):
    next_column:dict = {}
    owners:dict = {}                          # (표, 열) → 아래로 합치는 칸
    for key in sorted(cells):
        cell = cells[key]
        cell.column = next_column.get(key[:2], 0)
        next_column[key[:2]] = cell.column + cell.width
        owner_key = (key[0], cell.column)
        if cell.is_hidden and owner_key in owners:
            owners[owner_key].height += 1
        else:
            owners[owner_key] = cell


#----------------------------------------------------------------------
# XML 하나 → 문단 목록 (문서에 놓인 차례)
# -in : prefix = 'w:' · 'hp:', first_table = 표 번호를 어디부터 매길지, cells = 표의 칸을 적어 넣을 곳 {(표, 줄, 칸): SourceCell}
# -out: (paragraphs:list, next_table:int) (모양이 맞지 않으면 ContentError)
#----------------------------------------------------------------------
def _scan(xml:str, part:str, prefix:str, first_table:int, cells:dict)->tuple[list, int]:
    if "<!" in xml:
        raise ContentError("본문에 읽을 수 없는 표시가 있습니다.")
    found:list = []
    open_tags:list = []                       # [(이름, 시작 자리), …]
    paragraphs:list = []                      # 열려 있는 문단들
    tables:list = []                          # 열려 있는 표들 [[번호, 줄, 칸], …]
    next_table:int = first_table
    position:int = 0
    part_place = next((place for name, place in PLACES.items() if part.startswith(f'word/{name}')), "")

    for match in TAG.finditer(xml):
        # 1) 표시 앞의 글
        if len(open_tags) > 0 and open_tags[-1][0] == "t" and len(paragraphs) > 0:
            for piece in CHARACTER.finditer(xml, position, match.start()):
                paragraphs[-1].letters.append(_Letter(character=html.unescape(piece.group(0)), start=piece.start(), end=piece.end()))
        position = match.end()
        tag = match.group(0)
        name_match = TAG_NAME.match(tag)
        if name_match is None:
            continue
        name = name_match.group(2)
        is_ours = name_match.group(1) == prefix
        full_name = name if is_ours else name_match.group(1) + ":" + name       # 그림 안의 'a:p' · 'a:t' 와 섞이지 않게

        # 2) 닫는 표시
        if tag.startswith("</"):
            if len(open_tags) == 0 or open_tags[-1][0] != full_name:
                raise ContentError("본문의 모양이 맞지 않습니다.")
            _, start = open_tags.pop()
            if full_name == "p":
                paragraph = paragraphs.pop()
                paragraph.end = match.end()
                paragraph.text = "".join(letter.character for letter in paragraph.letters)
            elif full_name == "tbl":
                tables.pop()
            elif full_name == "linesegarray" and len(paragraphs) > 0:
                paragraphs[-1].layouts.append((start, match.end()))
            continue

        # 3) 문단 안에 든 것 기억 => 바깥 문단에도 (글상자를 품은 문단을 지우지 않게)
        for paragraph in paragraphs:
            paragraph.tags.add(name)
        if tag.endswith("/>"):
            if len(tables) > 0:
                _read_cell(cells=cells, key=tuple(tables[-1]), name=full_name, tag=tag, parent=open_tags[-1][0])
            if full_name == "p":                  # [bong][2026-12-31] 글이 없어 혼자 닫힌 문단 '<w:p/>' (워드의 빈칸에 흔함)
                places = [PLACES[one] for one, _ in open_tags if one in PLACES]
                found.append(SourceParagraph(part=part, start=match.start(), end=match.end(), place=places[-1] if len(places) > 0 else part_place,
                                             cell=tuple(tables[-1]) if len(tables) > 0 else (), depth=len(tables)))
            is_space = is_ours and name in ["nbSpace", "fwSpace"] and open_tags[-1][0] == "t"           # 한글의 묶음 빈칸도 글자로
            if is_space and len(paragraphs) > 0:
                paragraphs[-1].letters.append(_Letter(character=" ", start=match.start(), end=match.end()))
            is_break = is_ours and name in ["br", "cr", "tab", "lineBreak", "noBreakHyphen", "sym"] and len(open_tags) > 0 and open_tags[-1][0] in ["r", "t"]
            if is_break and len(paragraphs) > 0:
                paragraphs[-1].letters.append(_Letter(character="\n", start=match.start(), end=match.end()))
            elif full_name == "linesegarray" and len(paragraphs) > 0:
                paragraphs[-1].layouts.append((match.start(), match.end()))
            continue

        # 4) 여는 표시
        open_tags.append((full_name, match.start()))
        if full_name == "tbl":
            tables.append([next_table, -1, -1])
            next_table += 1
        elif full_name == "tr" and len(tables) > 0:
            tables[-1][1] += 1
            tables[-1][2] = -1
        elif full_name == "tc" and len(tables) > 0:
            tables[-1][2] += 1
            style = CELL_STYLE.search(tag)
            cells[tuple(tables[-1])] = SourceCell(style=style.group(1) if style is not None else "")
        elif full_name == "p":
            places = [PLACES[one] for one, _ in open_tags if one in PLACES]
            place = places[-1] if len(places) > 0 else part_place
            paragraph = SourceParagraph(part=part, start=match.start(), place=place, cell=tuple(tables[-1]) if len(tables) > 0 else (), depth=len(tables))
            paragraphs.append(paragraph)
            found.append(paragraph)
    if len(open_tags) > 0:
        raise ContentError("본문이 중간에 끊겨 있습니다.")
    return found, next_table


#######################################################################################################
# 문서 하나
#######################################################################################################
class FormSource:

    #------------------------------------------------------------------
    # -in : data = 파일 내용, extension = '.docx' · '.hwpx'
    # -out: paragraphs = 본문 → 머리말 · 꼬리말 차례의 문단들 (바꿀 수 없는 파일이면 ContentError)
    #------------------------------------------------------------------
    def __init__(self, data:bytes, extension:str):
        assert data, f'data is empty'
        assert extension in TEXT_PARTS, f'extension is wrong'
        self.extension = extension
        self.entries:list = []
        self.xmls:dict = {}
        self.paragraphs:list = []
        self.cells:dict = {}                  # [bong][2026-12-31] (표, 줄, 칸) → SourceCell

        # 1) 압축 풀기
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                infos = archive.infolist()
                is_big = any(TEXT_PARTS[extension].match(info.filename) and info.file_size > MAX_PART_BYTES for info in infos)
                if is_big or sum(info.file_size for info in infos) > MAX_TOTAL_BYTES:
                    raise ContentError("문서가 너무 큽니다.")
                self.entries = [(info, archive.read(info)) for info in infos]
        except (zipfile.BadZipFile, RuntimeError, NotImplementedError, EOFError, OSError) as e:
            raise ContentError("문서를 열 수 없습니다. 암호가 걸렸으면 풀고 다시 저장하세요.") from e
        self._check_hidden_text()

        # 2) 문단 읽기 => 본문을 먼저
        names = [info.filename for info, _ in self.entries if TEXT_PARTS[extension].match(info.filename)]
        names.sort(key=lambda name: (not name.startswith(("word/document", "Contents/")), len(name), name))
        contents = dict((info.filename, content) for info, content in self.entries)
        next_table:int = 0
        for name in names:
            try:
                xml = contents[name].decode("utf-8")
            except UnicodeDecodeError as e:
                raise ContentError("본문을 읽을 수 없습니다.") from e
            if REVISION.search(xml) is not None:
                raise ContentError("변경 내용 추적이 남아 있습니다. 변경 내용을 모두 적용한 뒤 다시 저장하세요.")
            prefix = HWPX_PREFIX if extension == ".hwpx" else _word_prefix(xml)
            self.xmls[name] = xml
            found, next_table = _scan(xml=xml, part=name, prefix=prefix, first_table=next_table, cells=self.cells)
            self.paragraphs.extend(found)
        if len(self.paragraphs) == 0:
            raise ContentError("문서에 글이 없습니다.")
        if extension == ".docx":
            _place_word_cells(self.cells)

    # 화면에 보이지 않는 옛 글이 든 문서는 받지 않음
    def _check_hidden_text(self):
        names = [info.filename.lower() for info, _ in self.entries]
        if any(name.endswith("vbaproject.bin") or name.startswith("scripts/") and name.endswith(".js.enc") for name in names):
            raise ContentError("매크로가 든 문서는 양식으로 바꿀 수 없습니다.")
        # 메모 파일이 있어도 비어 있으면 괜찮음 (프로그램이 만든 워드 파일에 흔함)
        if any(info.filename == "word/comments.xml" and b"<w:comment " in content for info, content in self.entries):
            raise ContentError("메모가 남아 있습니다. 메모를 모두 지우고 다시 저장하세요.")
        if any("history" in name for name in names if name.startswith("contents/")):
            raise ContentError("문서 이력이 남아 있습니다. 이력을 지우고 다시 저장하세요.")

    #------------------------------------------------------------------
    # 고른 글을 칸으로 바꾼 새 파일
    # -in : blanks = [(문단 번호, 글의 시작, 끝, 칸 이름), …] ([bong][2026-12-31] 시작과 끝이 같으면 그 자리에 끼워 넣음), removed = [지울 문단 번호, …]
    # -out: data:bytes (바꾼 뒤 칸이 맞지 않으면 ContentError)
    #------------------------------------------------------------------
    def convert(self, blanks:list, removed:list)->bytes:
        edits:dict = {name: [] for name in self.xmls}
        changed:set = set()
        # 1) 칸 넣기
        for number, start, end, name in blanks:
            paragraph = self.paragraphs[number]
            assert 0 <= start <= end <= len(paragraph.letters), f'blank is wrong'
            if paragraph.blocker() != "":
                raise ContentError(f'칸이 될 글에 {paragraph.blocker()} 이(가) 들어 있습니다.')
            changed.add(number)
            if start == end:
                edits[paragraph.part].append(self._insert_edit(paragraph=paragraph, offset=start, text=xml_text("{{" + name + "}}")))
                continue
            letters = paragraph.letters[start:end]
            first = next((letter for letter in letters if letter.character != "\n"), None)      # 줄바꿈 자리는 글 조각 밖일 수 있음
            assert first is not None, f'blank is empty'
            for letter in letters:
                new_text = xml_text("{{" + name + "}}") if letter is first else ""
                edits[paragraph.part].append((letter.start, letter.end, new_text))

        # 2) 문단 지우기
        for number in removed:
            paragraph = self.paragraphs[number]
            if paragraph.blocker() != "":
                raise ContentError(f'지울 글에 {paragraph.blocker()} 이(가) 들어 있습니다.')
            if any(name in paragraph.tags for name in SHELL_TAGS):
                for letter in paragraph.letters:
                    edits[paragraph.part].append((letter.start, letter.end, ""))
                changed.add(number)
            else:
                edits[paragraph.part].append((paragraph.start, paragraph.end, ""))

        # 3) 글이 바뀐 문단의 줄 위치 기억 지우기 (남기면 한글에서 글이 겹침)
        for number in changed:
            for start, end in self.paragraphs[number].layouts:
                edits[self.paragraphs[number].part].append((start, end, ""))

        # 4) 새 파일
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as archive:
            for info, content in self.entries:
                new_content = self._clean(name=info.filename, content=content)
                if info.filename in self.xmls and len(edits[info.filename]) > 0:
                    new_content = apply_edits(xml=self.xmls[info.filename], edits=edits[info.filename]).encode("utf-8")
                if new_content is not None:
                    archive.writestr(copy_info(info), new_content)
        data = buffer.getvalue()
        self._check_result(data=data, names=[name for _, _, _, name in blanks])
        return data

    #------------------------------------------------------------------
    # [bong][2026-12-31] 글 끼워 넣기 (DA-044 US9) => 빈 문단이면 그 문단의 글자 모양을 따르는 글 조각을 찾거나 만듦
    # -in : offset = 몇 번째 글자 앞인지, text = 넣을 글 (XML 로 바꾼 것)
    # -out: (시작, 끝, 새 글)
    #------------------------------------------------------------------
    def _insert_edit(self, paragraph:SourceParagraph, offset:int, text:str)->tuple:
        if len(paragraph.letters) > 0:
            near = paragraph.letters[max(offset - 1, 0)]            # 앞 글자 (맨 앞이면 첫 글자)
            place = near.end if offset > 0 else near.start
            is_word_break = self.extension == ".docx" and near.character == "\n"           # 워드의 줄바꿈 · 탭은 글 조각 밖에 있음
            if is_word_break:
                text = f'<w:t xml:space="preserve">{text}</w:t>'
            return place, place, text
        xml = self.xmls[paragraph.part][paragraph.start:paragraph.end]
        prefix = TAG_NAME.match(xml).group(1)
        body = f'<{prefix}t>{text}</{prefix}t>'
        run_attributes = ' charPrIDRef="0"' if self.extension == ".hwpx" else ""

        # 1) 글 조각이 있음 '<t></t>' · '<t/>'
        matched = re.search(rf"<{prefix}t(\s[^>]*?)?(/?)>", xml)
        if matched is not None:
            attributes = matched.group(1) or ""
            new_text = f'<{prefix}t{attributes}>{text}' + (f'</{prefix}t>' if matched.group(2) == "/" else "")
        else:
            # 2) 글자 모양 조각만 있음 '<run …></run>' · '<run …/>'
            name = "run" if self.extension == ".hwpx" else "r"
            matched = re.search(rf"<{prefix}{name}(\s[^>]*?)?/>", xml)
            closing = re.search(rf"</{prefix}{name}>", xml)
            if matched is not None:
                new_text = f'<{prefix}{name}{matched.group(1) or ""}>{body}</{prefix}{name}>'
            elif closing is not None:
                matched, new_text = closing, body + closing.group(0)
            else:
                # 3) 아무것도 없음 => 워드는 문단 모양(pPr) 안의 글자 모양을 따름
                shape = re.search(rf"<{prefix}pPr\b.*?(<{prefix}rPr\b.*?</{prefix}rPr>).*?</{prefix}pPr>", xml, re.DOTALL)
                run = f'<{prefix}{name}{run_attributes}>{shape.group(1) if shape is not None else ""}{body}</{prefix}{name}>'
                opening = TAG.match(xml).group(0)
                if opening.endswith("/>"):
                    return paragraph.start, paragraph.end, f'{opening[:-2]}>{run}</{prefix}p>'
                is_word = self.extension == ".docx"                 # 한글의 줄 위치 기억은 글 뒤에 있어야 함
                place = paragraph.start + (xml.rindex("</") if is_word else len(opening))
                return place, place, run
        return paragraph.start + matched.start(), paragraph.start + matched.end(), new_text

    # 본문이 아닌 파일에서 옛 글 비우기 -out: 새 내용 (None 이면 파일을 뺌)
    def _clean(self, name:str, content:bytes)->bytes | None:
        if name == "Preview/PrvText.txt":
            return b""
        if name == "Preview/PrvImage.png":
            return WHITE_PNG
        if self.extension == ".docx" and re.match(r"docProps/thumbnail\.\w+$", name):
            return None
        if name in ["docProps/core.xml", "docProps/app.xml", "Contents/content.hpf", "_rels/.rels"]:
            text = content.decode("utf-8", errors="surrogateescape")
            text = HWPX_METADATA.sub(r"\1\2", METADATA.sub(r"\1\3", text))
            if name == "_rels/.rels":
                text = THUMBNAIL_LINK.sub("", text)
            return text.encode("utf-8", errors="surrogateescape")
        return content

    # 바꾼 파일을 양식 읽는 부품으로 다시 열어 칸이 그대로인지 확인
    def _check_result(self, data:bytes, names:list):
        form = DocxTemplate(data) if self.extension == ".docx" else HwpxTemplate(data)
        if sorted(form.fields) != sorted(set(names)):
            raise ContentError("바꾼 양식의 칸이 고른 것과 다릅니다.")

    # 이미 칸 표시가 있는 문서인지
    def has_marker(self)->bool:
        return any(MARKER.search(paragraph.text) is not None for paragraph in self.paragraphs)
