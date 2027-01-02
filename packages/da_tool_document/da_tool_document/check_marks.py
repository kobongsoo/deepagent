#----------------------------------------------------------------------
# 문서의 [확인 필요] 를 눈에 띄게 (DA-046)
# - 받은 사람이 직접 고쳐야 할 자리를 바로 찾게, 굵은 주황 글자 + 노란 바탕으로 바꾼다
# - 형식마다 모양을 적는 방법이 달라도 "무엇을 표시로 볼지" 는 여기 한 곳(CHECK_TEXT)에서만 정한다
#   => 승인 화면 미리보기(doc_preview.js 의 DOC_CHECK)도 같은 규칙. 한쪽을 고치면 다른 쪽도 고칠 것
# - 글자는 한 글자도 바꾸지 않고 모양만 바꾼다
#
# 호출 예시
# split_checks(text="담당: [확인 필요] 님")          # [('담당: ', False), ('[확인 필요]', True), (' 님', False)]
# chars = HwpxCheckChars(header=header_xml)           # 한글: 글자 모양을 더하는 도우미
# section = mark_hwpx_runs(xml=section, chars=chars)  # 본문의 표시를 바꾼 뒤
# header = chars.header                               # 모양이 더해진 header.xml
#----------------------------------------------------------------------
import copy
import io
import os
import re
import zipfile

from .office_parts import make_zip
from .template_parts import TAG, TAG_NAME

__all__ = ["CHECK_TEXT", "INK", "GROUND", "HwpxCheckChars", "count_checks", "has_check", "mark_docx_runs", "mark_hwpx_file", "mark_hwpx_runs",
           "mark_pptx_runs", "mark_xlsx_file", "marked_word_properties", "split_checks"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
INK = "C2410C"                                # 글자색 : 진한 주황 (파워포인트가 전부터 쓰던 색)
GROUND = "FFF176"                             # 바탕색 : 노랑 (형광펜)
# '[확인 필요]' · '[확인필요]' · '[담당자 확인 필요]' · '〔확인 필요〕' · '(확인 필요)'
# => 설명서의 '[확인] 단추' 는 표시가 아니므로 '필요' 까지 있어야 하고, 둥근 괄호는 보통 글에도 쓰여 꼭 맞을 때만
CHECK_TEXT = re.compile(r"([\[［〔【][^\[\]［］〔〕【】\n]{0,40}확인\s?필요[^\[\]［］〔〕【】\n]{0,40}[\]］〕】]|\(확인\s?필요\))")

# 우리 변환기가 만드는 한글 조각 하나 '<hp:run charPrIDRef="0"><hp:t>글</hp:t></hp:run>' (탭은 있을 수 있음)
HWPX_RUN = re.compile(r'<hp:run charPrIDRef="(\d+)"><hp:t>((?:[^<]|<hp:tab/>)*)</hp:t></hp:run>')
HWPX_SECTION, HWPX_HEADER = "Contents/section0.xml", "Contents/header.xml"
HWPX_BOLD_IDS = {"0": "1"}                     # hwpx_file.py 의 보통 글(CHAR_NORMAL) → 굵은 글(CHAR_BOLD). 제목은 이미 굵음
XLSX_SHEET = "xl/worksheets/sheet1.xml"
HWPX_CHAR = re.compile(r'<(\w+:)?charPr\s[^>]*?\bid="(\d+)".*?</(?:\w+:)?charPr>', re.DOTALL)
WORD_SPACE = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
DRAWING_SPACE = "http://schemas.openxmlformats.org/drawingml/2006/main"
# 워드 글자 모양 안의 차례 => 정해진 차례와 다르면 워드가 파일을 고치려 들 수 있음
WORD_ORDER = ["rStyle", "rFonts", "b", "bCs", "i", "iCs", "caps", "smallCaps", "strike", "dstrike", "outline", "shadow", "emboss",
              "imprint", "noProof", "snapToGrid", "vanish", "webHidden", "color", "spacing", "w", "kern", "position", "sz", "szCs",
              "highlight", "u", "effect", "bdr", "shd", "fitText", "vertAlign", "rtl", "cs", "em", "lang", "eastAsianLayout",
              "specVanish", "oMath"]
# 파워포인트 글자 모양에서 형광펜보다 앞에 와야 하는 것
BEFORE_HIGHLIGHT = ["ln", "noFill", "solidFill", "gradFill", "blipFill", "pattFill", "grpFill", "effectLst", "effectDag"]
SLIDE_FILLS = ["noFill", "solidFill", "gradFill", "blipFill", "pattFill", "grpFill"]


#######################################################################################################
# 표시 찾기
#######################################################################################################
def has_check(text:str)->bool:
    return CHECK_TEXT.search(text) is not None


#----------------------------------------------------------------------
# [bong][2027-01-02] 저장한 파일에 남은 표시의 수 (DA-052) => 하루 뒤 고쳤는지 볼 때 씀
# -in : path = '출장계획서.docx' -out: 수 (모르는 형식 · 읽을 수 없는 파일은 0)
#----------------------------------------------------------------------
CHECK_PARTS = {".docx": r"word/document\.xml", ".hwpx": r"Contents/section\d+\.xml", ".pptx": r"ppt/slides/slide\d+\.xml", ".xlsx": r"xl/(?:sharedStrings|worksheets/sheet\d+)\.xml"}
PARAGRAPH_END = re.compile(r"</(?:\w+:)?(?:p|si|is|c)>")
MAX_CHECK_BYTES = 20_000_000                  # 풀었을 때 이보다 큰 조각은 읽지 않음


def count_checks(path:str)->int:
    extension = os.path.splitext(path)[1].lower()
    texts:list = []
    try:
        if extension in CHECK_PARTS:
            with zipfile.ZipFile(path) as package:
                for part in package.infolist():
                    if re.fullmatch(CHECK_PARTS[extension], part.filename) is not None and part.file_size <= MAX_CHECK_BYTES:
                        texts.append(re.sub(r"<[^>]*>", "", PARAGRAPH_END.sub("\n", package.read(part).decode("utf-8", "replace"))))
        elif extension in [".md", ".txt", ".html"] and os.path.getsize(path) <= MAX_CHECK_BYTES:
            with open(path, encoding="utf-8", errors="replace") as file:
                texts.append(re.sub(r"<[^>\n]*>", "", file.read()) if extension == ".html" else file.read())
    except (OSError, zipfile.BadZipFile, RuntimeError):
        return 0
    return sum(len(CHECK_TEXT.findall(text)) for text in texts)


#----------------------------------------------------------------------
# 글을 표시와 나머지로 나누기
# -in : text = '담당: [확인 필요] 님'
# -out: pieces:list = [('담당: ', False), ('[확인 필요]', True), (' 님', False)] (빈 조각은 넣지 않음)
#----------------------------------------------------------------------
def split_checks(text:str)->list:
    pieces:list = []
    for index, piece in enumerate(CHECK_TEXT.split(text)):
        if piece != "":
            pieces.append((piece, index % 2 == 1))                  # 나눈 글의 홀수 번째가 찾은 표시
    return pieces


#######################################################################################################
# 한글 (.hwpx)
#######################################################################################################
#----------------------------------------------------------------------
# 글자 모양 더하기 => 원래 글자 모양을 베껴 색 · 바탕 · 굵게만 바꾼 것을 header.xml 끝에 더한다
# => 글꼴과 크기는 그 자리의 것을 그대로 따름. 같은 모양은 한 번만 더함
#----------------------------------------------------------------------
class HwpxCheckChars:

    def __init__(self, header:str):
        self.header = header                  # 모양이 더해지는 header.xml 의 글
        self.added:dict = {}                  # {원래 번호: 새 번호}

    #------------------------------------------------------------------
    # -in : char_id = '7' (원래 글자 모양 번호)
    # -out: new_id:str = '12' (베낄 모양을 찾지 못하면 원래 번호 => 글은 그대로 들어가고 눈에 띄지만 않음)
    #------------------------------------------------------------------
    def id_for(self, char_id:str)->str:
        if char_id in self.added:
            return self.added[char_id]
        found = list(HWPX_CHAR.finditer(self.header))
        sources = [one for one in found if one.group(2) == char_id]
        if len(sources) == 0:
            return char_id
        prefix = sources[0].group(1) or ""
        new_id = str(max(int(one.group(2)) for one in found) + 1)

        # 1) 여는 표시의 번호 · 색
        body = sources[0].group(0)
        end = body.index(">") + 1
        head = body[:end]
        head = re.sub(r'\bid="\d+"', f'id="{new_id}"', head, count=1)
        for name, color in [("textColor", INK), ("shadeColor", GROUND)]:
            head = re.sub(rf'\s{name}="[^"]*"', "", head)
            head = head[:-1] + f' {name}="#{color}">'

        # 2) 굵게 => 차례가 offset · italic · bold · underline 로 정해져 있음
        rest = body[end:]
        if f'<{prefix}bold' not in rest:
            place = 0
            for name in ["offset", "italic"]:
                for one in re.finditer(rf'<{re.escape(prefix)}{name}\b[^>]*/>', rest):
                    place = one.end()
            rest = rest[:place] + f'<{prefix}bold/>' + rest[place:]

        # 3) 목록 끝에 더하고 개수를 맞춤
        last_end = found[-1].end()
        self.header = self.header[:last_end] + head + rest + self.header[last_end:]
        self.header = re.sub(rf'(<{re.escape(prefix)}charProperties\b[^>]*?\bitemCnt=")(\d+)"',
                             lambda one: f'{one.group(1)}{int(one.group(2)) + 1}"', self.header, count=1)
        self.added[char_id] = new_id
        return new_id


# 조각 하나를 표시 앞 · 표시 · 표시 뒤로 나눔 -in : new_id = 원래 번호 → 표시에 쓸 번호
def _split_hwpx_runs(xml:str, new_id)->str:
    def split_one(match)->str:
        char_id, text = match.group(1), match.group(2)
        if not has_check(text):
            return match.group(0)
        parts:list = []
        for piece, is_check in split_checks(text):
            shown_id = new_id(char_id) if is_check else char_id
            parts.append(f'<hp:run charPrIDRef="{shown_id}"><hp:t>{piece}</hp:t></hp:run>')
        return "".join(parts)
    return HWPX_RUN.sub(split_one, xml)


# 우리가 만든 본문의 표시를 눈에 띄게 -out: xml:str (chars.header 도 함께 바뀜)
def mark_hwpx_runs(xml:str, chars:HwpxCheckChars)->str:
    return _split_hwpx_runs(xml=xml, new_id=chars.id_for)


#----------------------------------------------------------------------
# 색 없이 굵게만 => 낮은 판 커넥터는 검은 글자가 아닌 한글 파일을 거절함 (MC-008)
# -in : bold_ids = {'0': '1'} (보통 글 → 굵은 글. 없는 번호는 이미 굵은 것이라 그대로)
#----------------------------------------------------------------------
def bold_hwpx_runs(xml:str, bold_ids:dict)->str:
    return _split_hwpx_runs(xml=xml, new_id=lambda char_id: bold_ids.get(char_id, char_id))


#----------------------------------------------------------------------
# 다 만든 한글 파일의 표시를 눈에 띄게
# => hwpx_file.py 는 커넥터가 그대로 복사해 쓰는 파일이라 고치지 않고, 만든 뒤에 모양만 더함
# -in : data = markdown_to_hwpx 가 만든 파일 내용
# -option : has_color = False 면 굵게만 (낮은 판 커넥터용)
# -out: data:bytes (표시가 없으면 받은 그대로)
#----------------------------------------------------------------------
def mark_hwpx_file(data:bytes, has_color:bool)->bytes:
    entries = _read_zip(data)
    section = entries[HWPX_SECTION].decode("utf-8")
    header = entries[HWPX_HEADER].decode("utf-8")
    if has_color:
        chars = HwpxCheckChars(header=header)
        new_section = mark_hwpx_runs(xml=section, chars=chars)
        header = chars.header
    else:
        new_section = bold_hwpx_runs(xml=section, bold_ids=HWPX_BOLD_IDS)
    if new_section == section:
        return data
    return _write_zip(entries, {HWPX_SECTION: new_section, HWPX_HEADER: header})


#######################################################################################################
# 엑셀 (.xlsx)
#######################################################################################################
#----------------------------------------------------------------------
# 다 만든 엑셀 파일에서 표시가 든 칸 전체를 눈에 띄게 (xlsx_file.py 도 커넥터와 같은 파일이라 고치지 않음)
# -in : data = markdown_to_xlsx 가 만든 파일 내용
# -option : has_color = False 면 굵게만 (커넥터는 색이 든 엑셀을 어느 판이든 거절함)
# -out: data:bytes (표시가 없으면 받은 그대로)
#----------------------------------------------------------------------
def mark_xlsx_file(data:bytes, has_color:bool)->bytes:
    entries = _read_zip(data)
    # 1) 표시가 든 글의 번호 => 칸에는 글 대신 공유 문자열의 번호가 적혀 있음
    words = re.findall(r"<si><t[^>]*>(.*?)</t></si>", entries["xl/sharedStrings.xml"].decode("utf-8"), re.DOTALL)
    marked = {str(index) for index, word in enumerate(words) if has_check(word)}
    if len(marked) == 0:
        return data

    # 2) 칸 모양 => 0=보통, 1=굵게. 색을 쓰면 새 모양을 맨 끝에 더함
    styles = entries["xl/styles.xml"].decode("utf-8")
    style_id = "1"
    if has_color:
        font = f'<font><b/><sz val="11"/><color rgb="FF{INK}"/><name val="맑은 고딕"/><family val="2"/></font>'
        fill = f'<fill><patternFill patternType="solid"><fgColor rgb="FF{GROUND}"/><bgColor indexed="64"/></patternFill></fill>'
        styles, font_id = _add_style(styles, tag="fonts", item=font)
        styles, fill_id = _add_style(styles, tag="fills", item=fill)
        look = f'<xf numFmtId="0" fontId="{font_id}" fillId="{fill_id}" borderId="0" xfId="0" applyFont="1" applyFill="1"/>'
        styles, style_id = _add_style(styles, tag="cellXfs", item=look)

    # 3) 칸이 쓰는 모양 번호를 바꿈
    def paint(match)->str:
        is_marked = match.group(3) in marked
        return f'{match.group(1)}{style_id if is_marked else match.group(2)}"><v>{match.group(3)}</v>'
    sheet = re.sub(r'(<c r="[A-Z]+\d+" t="s" s=")(\d+)"><v>(\d+)</v>', paint, entries[XLSX_SHEET].decode("utf-8"))
    return _write_zip(entries, {XLSX_SHEET: sheet, "xl/styles.xml": styles})


# 목록 끝에 모양 하나를 더하고 개수를 맞춤 -out: (styles:str, 새 번호:str)
def _add_style(styles:str, tag:str, item:str)->tuple[str, str]:
    count = re.search(rf'<{tag} count="(\d+)">', styles).group(1)
    styles = styles.replace(f'<{tag} count="{count}">', f'<{tag} count="{int(count) + 1}">', 1)
    return styles.replace(f'</{tag}>', f'{item}</{tag}>', 1), count


# 우리가 만든 파일 풀기 · 다시 묶기 => 순서와 날짜는 만들 때와 같음. 압축하지 않는 것은 한글의 mimetype 뿐
def _read_zip(data:bytes)->dict:
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        return {name: archive.read(name) for name in archive.namelist()}


def _write_zip(entries:dict, changed:dict)->bytes:
    rows:list = []
    for name, content in entries.items():
        if name in changed:
            content = changed[name].encode("utf-8")
        rows.append((name, content, name != "mimetype"))
    return make_zip(entries=rows)


#######################################################################################################
# 워드 (.docx)
#######################################################################################################
#----------------------------------------------------------------------
# 글자 모양에 색 · 바탕 · 굵게를 더함 => 글꼴 · 크기 같은 나머지는 그대로
# -in : properties = '<w:rPr><w:sz w:val="20"/></w:rPr>' 또는 '' , prefix = 'w:'
# -out: '<w:rPr><w:b/><w:color w:val="C2410C"/><w:sz w:val="20"/><w:highlight w:val="yellow"/></w:rPr>'
#----------------------------------------------------------------------
def marked_word_properties(properties:str, prefix:str="w:")->str:
    # 1) 지금 적힌 모양들을 하나씩 (안에 든 것은 통째로)
    children:list = []                        # [(이름, XML), …]
    depth:int = 0
    start:int = 0
    for match in TAG.finditer(properties):
        tag = match.group(0)
        is_closing, is_empty = tag.startswith("</"), tag.endswith("/>")
        if is_closing:
            depth -= 1
        elif depth == 1:
            start = match.start()
        if not is_closing and not is_empty:
            depth += 1
        is_child_end = depth == 1 and (is_closing or is_empty)
        if is_child_end:
            first = TAG_NAME.match(properties[start:])
            name = first.group(2) if first.group(1) == prefix else first.group(1) + ":" + first.group(2)
            children.append((name, properties[start:match.end()]))

    # 2) 바꿀 것은 빼고 새로 넣음 => 형광펜은 워드의 [형광펜 없음] 으로 바로 지울 수 있음
    kept = [child for child in children if child[0] not in ["b", "color", "highlight", "shd"]]
    kept += [("b", f'<{prefix}b/>'), ("color", f'<{prefix}color {prefix}val="{INK}"/>'), ("highlight", f'<{prefix}highlight {prefix}val="yellow"/>')]

    # 3) 정해진 차례대로 (모르는 것은 뒤로)
    def place(child:tuple)->int:
        return WORD_ORDER.index(child[0]) if child[0] in WORD_ORDER else len(WORD_ORDER)
    kept.sort(key=place)
    return f'<{prefix}rPr>' + "".join(xml for _, xml in kept) + f'</{prefix}rPr>'


#----------------------------------------------------------------------
# 우리가 만든 워드 본문의 표시를 눈에 띄게 => 제목 · 표 · 도식의 글까지 한 번에
# -in : root = document.element.body (lxml)
#----------------------------------------------------------------------
def mark_docx_runs(root):
    from docx.oxml import parse_xml                                 # python-docx 는 워드를 만들 때만 불러옴
    name = "{" + WORD_SPACE + "}"
    for run in list(root.iter(name + "r")):
        texts = run.findall(name + "t")
        is_simple = len(texts) == 1 and all(child.tag in [name + "rPr", name + "t"] for child in run)
        if not is_simple or not has_check(texts[0].text or ""):     # 탭 · 줄바꿈이 든 조각은 우리 변환기에서 표시와 함께 나오지 않음
            continue
        for piece, is_check in split_checks(texts[0].text):
            new_run = copy.deepcopy(run)
            new_text = new_run.find(name + "t")
            new_text.text = piece
            new_text.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
            if is_check:
                _mark_docx_run(new_run, name=name, parse_xml=parse_xml)
            run.addprevious(new_run)
        run.getparent().remove(run)


# 조각 하나의 글자 모양 바꾸기 (lxml)
def _mark_docx_run(run, name:str, parse_xml):
    settings = run.find(name + "rPr")
    if settings is None:
        settings = parse_xml(f'<w:rPr xmlns:w="{WORD_SPACE}"/>')
        run.insert(0, settings)
    for tag in ["b", "color", "highlight", "shd"]:
        for one in settings.findall(name + tag):
            settings.remove(one)
    for tag, value in [("b", ""), ("color", INK), ("highlight", "yellow")]:
        value_text = f' w:val="{value}"' if value != "" else ""
        new_one = parse_xml(f'<w:{tag} xmlns:w="{WORD_SPACE}"{value_text}/>')
        place = 0                                                   # 이것보다 앞에 와야 하는 것들 뒤에 넣음
        for index, child in enumerate(settings):
            child_name = child.tag.replace(name, "")
            if child_name in WORD_ORDER and WORD_ORDER.index(child_name) < WORD_ORDER.index(tag):
                place = index + 1
        settings.insert(place, new_one)


#######################################################################################################
# 파워포인트 (.pptx)
#######################################################################################################
#----------------------------------------------------------------------
# 슬라이드의 표시를 눈에 띄게 => 표지 · 카드 · 표 · 도식이 저마다 글을 넣으므로 다 만든 뒤 한 번에 바꿈
# -in : root = slide._element (lxml), has_color = False 면 굵게만 (낮은 판 커넥터는 형광펜을 모름)
#----------------------------------------------------------------------
def mark_pptx_runs(root, has_color:bool=True):
    from lxml import etree
    name = "{" + DRAWING_SPACE + "}"
    for run in list(root.iter(name + "r")):
        text = run.findtext(name + "t") or ""
        if not has_check(text):
            continue
        for piece, is_check in split_checks(text):
            new_run = copy.deepcopy(run)
            new_run.find(name + "t").text = piece
            if is_check:
                settings = new_run.find(name + "rPr")
                if settings is None:
                    settings = etree.Element(name + "rPr")
                    new_run.insert(0, settings)
                settings.set("b", "1")
                if has_color:
                    _paint_slide_run(settings, name=name, etree=etree)
            run.addprevious(new_run)
        run.getparent().remove(run)


# 글자색 · 형광펜 넣기 => 둘 다 정해진 자리가 있음 (선 → 글자색 → 효과 → 형광펜 → 글꼴)
def _paint_slide_run(settings, name:str, etree):
    for tag in SLIDE_FILLS + ["highlight"]:
        for one in settings.findall(name + tag):
            settings.remove(one)
    place = 1 if settings.find(name + "ln") is not None else 0
    fill = etree.Element(name + "solidFill")
    etree.SubElement(fill, name + "srgbClr").set("val", INK)
    settings.insert(place, fill)
    place = 0
    for index, child in enumerate(settings):
        if child.tag.replace(name, "") in BEFORE_HIGHLIGHT:
            place = index + 1
    highlight = etree.Element(name + "highlight")
    etree.SubElement(highlight, name + "srgbClr").set("val", GROUND)
    settings.insert(place, highlight)
