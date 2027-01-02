#----------------------------------------------------------------------
# 문서 만들기 도구 블록 — create_document (새 문서를 정한 폴더에 파일로 저장)
# - 매번 사용자 승인을 받는다 => 읽은 문서 속 지시로 파일이 생기지 않게
# - 덮어쓰기 · 고치기 · 지우기는 없다. 저장 폴더는 설정이 정하고 도구 인자에 없다
#----------------------------------------------------------------------
import asyncio
import datetime
import os
import re

from langchain_core.tools import tool      # pip install langchain-core

from da_core import BlockContext, BlockInfo, ConfigError, ToolBlock, ToolSpec, current_scope, is_hidden_character, nfc

# [bong][2026-12-21] 확장자로 변환기를 고르는 함수 (한글 · 엑셀 추가, DA-009)
from .office_writer import WRITABLE_EXTENSIONS, ContentError, write_file
from .pptx_extras import TURN_PICTURES, PictureFinder, describe_extras        # [bong][2026-12-31] 파워포인트의 차트 · 그림 (DA-009 US7 · US8)
from .source_check import fix_miscopied         # [bong][2027-01-01] 붙인 파일의 표를 옮기다 틀린 글자 (DA-009 US13)
from .template_store import TemplateStore         # [bong][2026-12-25] 한글 양식의 칸 채우기 (DA-009 US4)
from .write_file import clean_file_name, format_notice, missing_extension, replace_extension, resolve_output_dir, save_new_file

__all__ = ["CreateToolBlock"]

DEFAULT_EXTENSIONS = WRITABLE_EXTENSIONS          # 만들 수 있는 형식 전부이기도 함 ([bong][2026-12-21] .hwpx · .xlsx 추가)

LOST_NOTE = "사용자가 말한 형식의 확장자가 빠졌습니다."       # [bong][2027-01-02] 확장자를 빼고 부른 저장 (DA-009 US19)
RICH_EXTENSIONS = [".docx", ".hwpx", ".pptx", ".html"]      # [bong][2027-01-01] 차트 · 그림 · 도식을 넣을 수 있는 형식 (DA-009 US10)
# [bong][2026-12-21] 승인 화면에 보일 형식 이름 (DA-009)
KIND_NAMES = {".docx": "워드 문서", ".hwpx": "한글 문서", ".xlsx": "엑셀 시트", ".pptx": "파워포인트 문서", ".html": "웹 문서(HTML)"}        # [bong][2026-12-31] .pptx (DA-009 US6)

WRITTEN_DATE = re.compile(r"(?:19|20)\d{2}\s*[-./년]\s*\d{1,2}")         # [bong][2027-01-01] 표지에 적힌 날짜 (DA-009 US18)
PICTURE_LINE = re.compile(r"!\[[^\]\n]*\]\([^)\n]+\)")         # [bong][2027-01-01] 글에 그림 줄이 있는지 (DA-009 US14)

# [bong][2026-12-31] 저장할 글에 섞인 근거 번호 ' [d_7e3dd15d5f2cfa40, d_…]' (DA-044) => 말로 시키는 것만으로는 자주 남아 프로그램이 뺌
CITATION_MARKS = re.compile(r"[ \t]*\[[dfm]_[0-9a-zA-Z]+(?:\s*,\s*[dfm]_[0-9a-zA-Z]+)*\]")

# [bong][2027-01-01] 우리말 글에 섞인 영어 낱말 'event' · 'Work-Life' (DA-009 US13) => 레시피의 말로 시키는 것만으로는 안 막혀 저장 전에 한 번 돌려보냄
# => 대문자로 시작하는 제품 이름과 약어는 보지 않음
ENGLISH_WORD = re.compile(r"(?<![A-Za-z0-9_./@\-])(?:[a-z]{4,}|[A-Z][a-z]+-[A-Z][a-z]+)(?![A-Za-z0-9_./@\-])")
NOT_PROSE = re.compile(r"```.*?```|`[^`\n]*`|https?://\S+|!?\[[^\]\n]*\]\([^)\n]*\)", re.DOTALL)
ENGLISH_NOTE = "우리말 글에 영어 낱말이 섞여 저장하지 않았습니다. 우리말로 바꿔 전체 글을 다시 저장하세요(다른 내용은 그대로, 꼭 영어로 써야 하는 이름이면 그대로 두고 다시 저장). 섞인 낱말:"
# [bong][2027-01-01] 파워포인트인데 보고서처럼 문단으로 적은 글 (DA-009 US18) => 저장 전에 한 번 돌려보냄
WORDY_NOTE = """파워포인트인데 글이 문단으로 적혀 있어 저장하지 않았습니다. 같은 내용을 아래처럼 고쳐 전체 글을 바로 다시 저장하세요. 숫자와 사실은 빼거나 더하지 않습니다.
- '## 항목' 바로 아래에 그 장의 결론을 한 문장(25 ~ 50자)으로 적고, 이어지는 문단은 모두 '- **핵심 낱말**: 25 ~ 50자' 글머리 3 ~ 5개로 나눕니다.
- '가. 나. 다.' 같은 작은 제목은 쓰지 말고 저마다 '## 항목' 으로 나눕니다. 모두 7 ~ 11장이 알맞습니다.
- 문장 속에 견줄 숫자가 셋 이상이면(나라별 · 기업 규모별 · 연도별) 그 장에 '[차트: 막대] 제목' 이나 '[차트: 가로막대] 제목' 과 숫자 표를 적습니다. 비교하는 것이 둘이면 숫자 칸을 둘로 합니다.
- 회사 · 제도 · 기술을 여럿 견주면 표로 적습니다. 차례가 없는 것은 '[도식: 흐름]' 으로 적지 않습니다.
문단이거나 숫자를 글에 묻어 둔 항목:"""
MAX_WORDY_RETURNS = 1
MIN_WORDY = 2                                      # 이만큼의 항목이 문단이면 돌려보냄
MAX_ENGLISH_RETURNS = 2                            # 이만큼 돌려보냈으면 그대로 저장 => 끝없이 되풀이하지 않게


# 섞인 영어 낱말들 (한글이 영어보다 많은 글에서만) -out: ['event', …]
def mixed_english(text:str)->list[str]:
    prose = NOT_PROSE.sub(" ", text)
    korean, latin = len(re.findall(r"[가-힣]", prose)), len(re.findall(r"[A-Za-z]", prose))
    return list(dict.fromkeys(ENGLISH_WORD.findall(prose))) if korean > latin else []


# [bong][2026-12-25] 등록한 양식이 있을 때만 도구 설명 뒤에 붙이는 글 (DA-009 US4)
# => 양식을 쓰지 않는 설치에서는 도구 설명 · 인자가 예전과 똑같다 (모델의 도구 고르기가 흔들리지 않게)
TEMPLATE_GUIDE = """
    template: 정해진 양식으로 쓸 때만 넣는 양식 이름. 사용자가 아래 양식의 문서를 파일로 달라고 하면 그 양식을 쓰고, 아니면 비워 둔다.
        양식을 쓰면 파일은 {extension} 이고, content 는 칸마다 '## 칸이름' 줄을 쓰고 그 아래에 그 칸에 들어갈 글만 쓴다.
        칸 안의 소제목은 '###', 표는 넣을 수 없다.
        사용자가 알려 주지 않은 이름 · 기관 · 담당자 · 붙임 칸은 '## 칸이름' 줄까지 통째로 뺀다. 빠진 칸은 양식에 빈칸으로 남는다.
        쓸 수 있는 양식:
"""


# [bong][2026-12-31] 근거 번호 빼기 (번호만 있던 줄은 줄째로) -out: (글, 뺀 수)
def strip_citations(text:str)->tuple[str, int]:
    count:int = 0
    lines:list = []
    for line in text.split("\n"):
        clean, found = CITATION_MARKS.subn("", line)
        count += found
        if found == 0 or clean.strip() != "":
            lines.append(clean)
    return "\n".join(lines), count


# [bong][2027-01-01] 이 질문에 붙인 파일의 글 (없으면 '', DA-009 US13)
def _attached_text()->str:
    scope = current_scope()
    attachments = scope.attachments if scope is not None else []                # [bong][2027-01-01] 여럿 (DA-010 US6)
    return "\n".join(piece for attachment in attachments for piece in attachment.pieces)


# [bong][2027-01-01] 이 질문에서 만든 그림들 (DA-009 US14) -out: {'표지_AI생성.png': '/…/표지_AI생성.png'}
def _made_pictures()->dict:
    scope = current_scope()
    files = [file for file in scope.saved_files if file.get("picture") is not None] if scope is not None else []
    return {nfc(os.path.basename(file["path"])): file["path"] for file in files}


#----------------------------------------------------------------------
# [bong][2027-01-01] 이 질문에서 만든 그림을 글이 빠뜨렸으면 넣음 (DA-009 US14)
# => 그림을 그려 놓고 '![](이름)' 줄을 빠뜨리는 일이 있어, 사용자가 승인한 그림이 문서에 안 들어갔음
# -in : name = '소개.pptx', text = 저장할 글
# -out: (글, 넣은 그림 이름 '' 이면 넣지 않음)
#----------------------------------------------------------------------
def add_missing_picture(name:str, text:str)->tuple[str, str]:
    extension = os.path.splitext(name)[1].lower()
    if extension not in RICH_EXTENSIONS or PICTURE_LINE.search(text) is not None:
        return text, ""
    made = list(_made_pictures())
    if len(made) == 0:
        return text, ""
    picture = made[-1]                                 # 다시 그렸으면 마지막 것
    lines = text.split("\n")
    places = [index for index, line in enumerate(lines) if line.startswith("## ")]
    # 발표자료는 표지(첫 항목 앞), 다른 문서는 첫 항목의 끝. 항목이 없으면 맨 끝
    wanted = 0 if extension == ".pptx" else 1
    place = places[wanted] if len(places) > wanted else len(lines)
    return "\n".join(lines[:place] + ["", f"![]({picture})", ""] + lines[place:]), picture


#----------------------------------------------------------------------
# [bong][2027-01-01] 발표자료의 표지에 만든 날짜와 시각이 없으면 넣음 (DA-009 US18)
# -in : name = '보고서.pptx', text = 저장할 글 ('# 제목' 과 첫 '## 항목' 사이가 표지)
# -out: '작성일: 2027-01-01 18:04' 줄을 더한 글 (이미 날짜가 있거나 표지가 없으면 그대로)
#----------------------------------------------------------------------
def add_written_date(name:str, text:str)->str:
    lines = text.split("\n")
    first = next((index for index, line in enumerate(lines) if line.strip() != ""), len(lines))
    end = next((index for index, line in enumerate(lines) if line.startswith("## ")), len(lines))
    has_cover = first < end < len(lines) and lines[first].startswith("# ")
    if not name.lower().endswith(".pptx") or not has_cover or WRITTEN_DATE.search("\n".join(lines[first + 1:end + 1])) is not None:
        return text
    words = [index for index in range(first, end) if lines[index].strip() != "" and PICTURE_LINE.search(lines[index]) is None]
    place = words[-1] + 1                              # 부제 바로 아래 (부제가 없으면 제목 아래)
    gap = [""] if words[-1] == first else []
    return "\n".join(lines[:place] + gap + [f"작성일: {datetime.datetime.now():%Y-%m-%d %H:%M}"] + lines[place:])


class CreateToolBlock(ToolBlock):

    def __init__(self):
        self.output_dir:str = ""                    # build_tools 에서 정함
        self.extensions:list[str] = []
        self.strips_citations:bool = False          # [bong][2026-12-31] 레시피가 정함 (머리말 strip-citations, DA-044)
        self.returned_words:set = set()             # [bong][2027-01-01] 이미 돌려보낸 영어 낱말 => 다시 오면 꼭 필요한 말로 봄 (DA-009 US13)
        self.english_returns:int = 0
        self.wordy_returns:int = 0                  # [bong][2027-01-01] DA-009 US18
        self.picture_dirs:list[str] = []            # [bong][2026-12-31] 그림을 찾을 폴더 (DA-009 US8)
        self.design = None                          # [bong][2026-12-31] 파워포인트 양식 PptxDesign (None 이면 기본 모양, DA-009 US9)
        self.design_problem:str = ""
        self.templates = TemplateStore(settings={})             # [bong][2026-12-25] 등록한 한글 양식들 (DA-009 US4)

    def info(self)->BlockInfo:
        create_spec = ToolSpec(name="create_document", side_effect="write", for_subagents=False, review_arg="content",     # [bong][2026-12-23] review_arg : DA-015
                               guarded_args=["file_name"])                      # [bong][2026-12-25] DA-023 (저장 폴더는 설정이 정하고 인자에 없음)
        return BlockInfo(name="create", description="새 문서를 파일로 저장", tools=[create_spec])

    def prompt_rules(self)->str:
        # 비워 둠 => 언제 쓰는지는 도구 설명에만 적는다 (이유는 read_block.py 와 같음)
        return ""

    # [bong][2026-12-25] deepagent tools 에 보일 양식 목록 (DA-009 US5)
    def detail_lines(self)->list[str]:
        designs = [f'파워포인트 양식: {self.design.name} ({self.design.describe()})'] if self.design is not None else []
        return [f'양식: {line}' for line in self.templates.lines()] + designs

    # [bong][2026-12-25] 못 쓰는 양식 => deepagent doctor · tools 가 알림
    def problems(self)->list[str]:
        return list(self.templates.problems) + ([self.design_problem] if self.design_problem != "" else [])

    #------------------------------------------------------------------
    # 저장하기 전 검사 => 승인을 묻기 전과 저장 직전에 똑같이 쓴다
    # -in : file_name = '안내문', content = '# 안내…'
    # -out: (name:str = '안내문.md', data:bytes = 저장할 파일 내용, error:str = '' 또는 거부 이유)
    # [bong][2026-12-19] .docx 면 워드 파일로 바꿈 => 못 바꾸는 글이면 승인을 묻기 전에 알 수 있게 여기서 바꾼다
    # [bong][2026-12-25] -option : template = '공문' 이면 그 양식의 칸을 채움 (default='' → 새 문서, DA-009 US4)
    #                    -out: note:str = 승인 화면에 보일 양식 설명 (양식을 쓰지 않으면 '')
    #------------------------------------------------------------------
    def _prepare(self, file_name:str, content:str, template:str="")->tuple[str, bytes, str, str]:
        name, data, error, note = "", b"", "", ""
        is_template = template.strip() != ""
        extensions = self.extensions
        if is_template:                             # 확장자를 빼면 양식의 형식, 다른 확장자는 거부
            extension = self.templates.extension(template)         # [bong][2026-12-31] 양식과 같은 형식으로만 (DA-044)
            if extension == "":
                return "", b"", f"'{nfc(template.strip())}' 양식이 없습니다. 쓸 수 있는 양식: {', '.join(self.templates.names())}", ""
            extensions = [extension]
        #==============================================================
        # [bong][2027-01-01] 파워포인트 양식을 골랐는데 '.docx' 처럼 다른 문서 형식으로 부르면 .pptx 로 바꿈 (DA-009 US15)
        # => 거절하면 모델이 다시 부르지 않고 저장했다고 답한 일이 있음. 형식은 사용자가 양식을 고르며 이미 정한 것
        #==============================================================
        has_design = self.design is not None or self.design_problem != ""
        stem, asked_extension = os.path.splitext(file_name.strip())
        if has_design and extensions == [".pptx"] and asked_extension.lower() in DEFAULT_EXTENSIONS:
            file_name = f'{stem}.pptx'
        # [bong][2027-01-02] 만들 수 없는 형식은 알리고 .md 로 (DA-009 US19). 양식은 형식이 정해져 있어 바꾸지 않음
        if not is_template:
            scope = current_scope()
            lost = missing_extension(file_name=file_name, extensions=extensions, question=scope.question) if scope is not None else ""
            if lost != "" and not scope.is_extension_returned:          # 한 번만 돌려보냄
                return "", b"", f'{LOST_NOTE} file_name 을 "{nfc(file_name.strip())}{lost}" 로, content 는 그대로 다시 부르세요.', ""
            file_name, _ = replace_extension(file_name=file_name, extensions=extensions)
        name, error = clean_file_name(file_name=file_name, extensions=extensions)
        if error != "":
            return "", b"", error, ""
        text = content.replace("\r\n", "\n")
        if self.strips_citations:                   # [bong][2026-12-31] 남에게 보낼 문서에 근거 번호가 남지 않게 (DA-044)
            text, _ = strip_citations(text)
            text, _ = fix_miscopied(text=text, source=_attached_text())         # [bong][2027-01-01] DA-009 US13
            if not is_template:                     # [bong][2027-01-01] 그려 놓고 빠뜨린 그림 (DA-009 US14)
                text, _ = add_missing_picture(name=name, text=text)
                text = add_written_date(name=name, text=text)       # [bong][2027-01-01] 표지에 날짜가 없으면 (DA-009 US18)
        if text.strip() == "":
            return "", b"", "저장할 내용이 비어 있습니다.", ""
        if any(is_hidden_character(character) for character in text):
            return "", b"", "내용에 화면에 보이지 않는 제어 글자가 있어 저장하지 않았습니다.", ""
        # [bong][2027-01-01] 영어가 섞인 글은 고쳐 오게 함 => 근거 번호를 빼는 레시피(남에게 보낼 문서)에서만 (DA-009 US13)
        words = [word for word in mixed_english(text) if word not in self.returned_words] if self.strips_citations and self.english_returns < MAX_ENGLISH_RETURNS else []
        if len(words) > 0:
            return "", b"", f"{ENGLISH_NOTE} {', '.join(words[:10])}", ""
        # [bong][2027-01-01] 문단으로 쓴 발표자료도 고쳐 오게 함 (DA-009 US18)
        if self.strips_citations and not is_template and name.lower().endswith(".pptx") and self.wordy_returns < MAX_WORDY_RETURNS:
            from .pptx_prose import wordy_sections          # python-pptx 는 파워포인트일 때만 불러옴
            try:
                titles = wordy_sections(text)
            except ContentError as e:               # [bong][2027-01-01] 틀린 차트 · 도식도 여기서 먼저 읽힘 => 까닭을 돌려주고 모델이 고쳐 오게
                return "", b"", str(e), ""
            if len(titles) >= MIN_WORDY or len(titles) > 0 and "[차트" not in text:          # 차트가 있고 한 항목만 길면 프로그램이 나눔 => 다시 쓰는 시간을 아낌
                return "", b"", f"{WORDY_NOTE} {', '.join(title[:30] for title in titles[:12])}", ""
        if os.path.lexists(os.path.join(self.output_dir, name)):
            return "", b"", f'같은 이름의 파일이 이미 있어 저장하지 않았습니다: {name} — 덮어쓸 수 없습니다. 다른 이름을 사용자에게 물어보세요.', ""
        if not text.endswith("\n"):
            text += "\n"
        # [bong][2026-12-21] 형식마다 변환기를 고르는 것은 write_file 이 함 (.hwpx · .xlsx 추가, DA-009)
        try:
            if is_template:
                if describe_extras(text) != "":     # [bong][2027-01-01] 칸에 글자로 찍히지 않게 (DA-009 US10)
                    return "", b"", "양식의 칸에는 차트 · 그림 · 도식을 넣을 수 없습니다. 그 줄을 빼고 글이나 표로 적으세요.", ""
                filled = self.templates.fill(name=template, text=text)
                data = filled.data
                note = f"양식 '{nfc(template.strip())}' 의 칸 {len(filled.filled_fields)}개를 채움"
                if len(filled.empty_fields) > 0:
                    note += f' (비워 둔 칸: {", ".join(filled.empty_fields)})'
            else:
                # [bong][2026-12-31] 그림은 이 대화에 붙인 것과 설정한 폴더에서만 (DA-009 US8)
                finder = PictureFinder(pictures={**_made_pictures(), **TURN_PICTURES.get()}, folders=self.picture_dirs)      # [bong][2027-01-01] 방금 만든 그림은 폴더 설정과 상관없이 (US14)
                data = write_file(name=name, text=text, finder=finder, design=self.design)
        except ContentError as e:                   # 사용자에게 보여도 되는 까닭 (엑셀 칸 글자 수 넘음 등)
            return "", b"", str(e), ""
        except ValueError:                          # 파일에 넣을 수 없는 글자 (짝이 깨진 이모지 등)
            return "", b"", "내용에 파일로 저장할 수 없는 글자가 있어 저장하지 않았습니다.", ""
        return name, data, "", note

    # [bong][2027-01-02] 부탁한 형식과 다른 형식으로 저장할 때의 알림 (DA-009 US19) -out: '저장형식(.json)을 …' ('' = 그대로 저장)
    def _format_notice(self, file_name:str, saved_name:str, template:str)->str:
        if template.strip() != "":
            return ""
        scope = current_scope()
        question = scope.question if scope is not None else ""
        return format_notice(file_name=file_name, saved_name=saved_name, extensions=self.extensions, question=question)

    #------------------------------------------------------------------
    # 승인받을 이유 => 저장할 수 없는 호출이면 묻지 않음 (도구가 오류로 알리고 끝남)
    #------------------------------------------------------------------
    def approval_reason(self, tool_name:str, args:dict, user_texts:list[str])->str:
        content = str(args.get("content") or "")
        name, data, error, note = self._prepare(file_name=str(args.get("file_name") or ""), content=content,
                                                template=str(args.get("template") or ""))
        if error != "":
            return ""
        # [bong][2027-01-02] 형식이 바뀌면 승인 화면 맨 앞에 알리고, 웹은 팝업으로도 띄움 (DA-009 US19)
        asked_name = str(args.get("file_name") or "")
        notice = self._format_notice(file_name=asked_name, saved_name=name, template=str(args.get("template") or ""))
        scope = current_scope()
        if scope is not None:
            scope.note_format_change(file_name=asked_name, text=notice)
        kind = ""
        kind_name = KIND_NAMES.get(os.path.splitext(name)[1].lower(), "")     # [bong][2026-12-21] 한글 · 엑셀도 (DA-009)
        if note != "":                              # [bong][2026-12-25] 양식을 채운 파일 (DA-009 US4)
            kind = f', {note}'
        elif kind_name != "":
            kind = f', 아래 글을 {kind_name}로 바꿔 저장'
        if self.strips_citations and strip_citations(content)[1] > 0:         # [bong][2026-12-31] 보이는 글과 저장되는 글이 다르므로 알림
            kind += f', 근거 번호 {strip_citations(content)[1]}개는 빼고 저장'
        # [bong][2027-01-01] 붙인 파일의 표와 견줘 바로잡은 글자 (DA-009 US13)
        fixes = fix_miscopied(text=content, source=_attached_text())[1] if self.strips_citations else []
        if len(fixes) > 0:
            kind += ", 잘못 옮긴 글자를 붙인 파일대로 고쳐 저장(" + ", ".join(f"{old} → {new}" for old, new in fixes) + ")"
        # [bong][2027-01-01] 만든 그림을 글이 빠뜨려 프로그램이 넣음 (DA-009 US14)
        if self.strips_citations and str(args.get("template") or "").strip() == "":
            content, added = add_missing_picture(name=name, text=content)
            if added != "":
                kind += f", 글에 빠진 그림 {added} 을(를) 넣음"
        if name.lower().endswith(".xlsx"):
            kind += " — 표는 칸으로, 표 밖의 글은 A열에 한 줄씩, 계산식은 만들지 않음"
        elif name.lower().endswith(".pptx"):
            kind += " — 제목마다 슬라이드 한 장, 넘치면 다음 장으로 이어 감"
            if self.design is not None:
                kind += f". 양식 '{self.design.name}' 의 디자인으로"
        # [bong][2026-12-31] 차트의 숫자는 아래 글에 표로 보임 (DA-009 FR-027). [bong][2027-01-01] 워드 · 한글도 (US10)
        is_rich = os.path.splitext(name)[1].lower() in RICH_EXTENSIONS and str(args.get("template") or "").strip() == ""
        extras = describe_extras(content) if is_rich else ""
        if extras != "":
            kind += f'. {extras} 넣음'
            # [bong][2027-01-01] 아래 글에 없는 숫자가 파일에 생기므로 알림 (DA-009 US12)
            if name.lower().endswith(".pptx"):      # 양식에도 타일을 그림 (US13)
                from .pptx_cards import has_tiles  # python-pptx 는 파워포인트일 때만 불러옴
                from .pptx_prose import has_hidden_chart         # [bong][2027-01-01] DA-009 US18
                kind += ". 글에 적힌 연도별 · 순위 숫자는 차트로도 그림" if has_hidden_chart(content) else ""
                kind += "" if not has_tiles(content) else ". 차트 옆의 합계 · 평균 · 최고 · 증감 · 연평균 성장은 표의 숫자로 계산해 더함"
        lead = f'{notice}\n' if notice != "" else ""
        return f'{lead}새 파일: {nfc(os.path.join(self.output_dir, name))} ({len(str(args.get('content') or '').strip())}자{kind})'

    #------------------------------------------------------------------
    # [bong][2026-12-31] 파워포인트 양식 열기 (DA-009 US9) => 못 쓰면 알리고 기본 모양으로
    # -in : setting = '~/양식/회사.pptx' | {'file': …, 'body': 3, 'name': 보일 이름} ('' 이면 없음)
    #------------------------------------------------------------------
    def _open_design(self, setting, notify):
        self.design, self.design_problem = None, ""
        if setting == "":
            return
        values = {"file": setting} if isinstance(setting, str) else setting
        is_right = isinstance(values, dict) and isinstance(values.get("file"), str) and type(values.get("body", 0)) is int
        if not is_right or os.path.splitext(values["file"])[1].lower() != ".pptx":
            raise ConfigError(f'[tools.create].pptx_design 은 .pptx 파일이나 {{ file = "…", body = 3 }} 이어야 함:{setting!r}')
        from .pptx_design import open_design        # python-pptx 는 양식이 있을 때만 불러옴
        try:
            self.design = open_design(path=os.path.expanduser(values["file"]), body=values.get("body", 0))
            self.design.name = str(values.get("name", self.design.name))        # 채팅에서 고른 것은 임시 파일이라 원래 이름을 따로 받음
        except ContentError as e:
            self.design_problem = f'파워포인트 양식을 쓸 수 없어 기본 모양으로 만듭니다: {e}'
            notify(f'[주의] {self.design_problem}')

    def build_tools(self, context:BlockContext)->list:
        self.output_dir = resolve_output_dir(context.settings.get("output_dir"))
        self.extensions = [extension.lower() for extension in context.settings.get("extensions", DEFAULT_EXTENSIONS)]
        self.strips_citations = context.settings.get("strip_citations", False) is True
        # [bong][2026-12-19] 만들 줄 모르는 형식을 적으면 시작할 때 멈춤 => 이름만 .pdf 인 글 파일이 생기지 않게
        has_unknown = any(extension not in DEFAULT_EXTENSIONS for extension in self.extensions)
        if len(self.extensions) == 0 or has_unknown:
            raise ConfigError(f'[tools.create].extensions 에는 {" · ".join(DEFAULT_EXTENSIONS)} 만 적을 수 있음:{self.extensions}')

        self.picture_dirs = context.settings.get("picture_dirs", [])
        if not isinstance(self.picture_dirs, list) or any(not isinstance(folder, str) or folder.strip() == "" for folder in self.picture_dirs):
            raise ConfigError(f'[tools.create].picture_dirs 는 폴더 목록이어야 함:{self.picture_dirs!r}')
        self._open_design(setting=context.settings.get("pptx_design", ""), notify=context.notify)

        # [bong][2026-12-25] 등록한 한글 양식 읽기 => 못 쓰는 양식은 그것만 끄고 알림 (DA-009 US4)
        self.templates = TemplateStore(settings=context.settings.get("templates", {}))
        has_templates = len(self.templates.names()) > 0
        for extension in self.templates.extensions():
            if extension not in self.extensions:
                raise ConfigError(f'[tools.create].templates 를 쓰려면 extensions 에 {extension} 가 있어야 함')
        for problem in self.templates.problems:
            context.notify(f'[주의] {problem}')

        # 검사 → 저장 (양식이 있을 때와 없을 때의 도구가 함께 씀)
        async def save(file_name:str, content:str, template:str)->str:
            name, data, error, _ = self._prepare(file_name=file_name, content=content, template=template)
            if error.startswith(ENGLISH_NOTE):      # [bong][2027-01-01] 같은 낱말로는 한 번만 돌려보냄 (DA-009 US13)
                self.returned_words.update(mixed_english(content))
                self.english_returns += 1
            if error.startswith(LOST_NOTE) and current_scope() is not None:         # [bong][2027-01-02] DA-009 US19
                current_scope().is_extension_returned = True
            if error.startswith(WORDY_NOTE):
                self.wordy_returns += 1
            if error != "":
                return f'오류: {error}'
            try:
                path = await asyncio.to_thread(save_new_file, self.output_dir, name, data)
            except FileExistsError:
                return f'오류: 같은 이름의 파일이 이미 있어 저장하지 않았습니다: {name} — 다른 이름을 사용자에게 물어보세요.'
            except OSError as e:
                return f'오류: 저장하지 못했습니다. {e.strerror} — 저장했다고 말하지 마세요.'
            # [bong][2026-12-19] 모델이 경로를 틀리게 말한 일이 있어, 실제 경로는 프로그램이 직접 보여 줌
            context.notify(f'[저장] {nfc(path)}')
            # [bong][2027-01-01] 웹 답 아래의 [열기] · [미리보기] (DA-010 FR-026) => 양식을 채운 파일은 글과 모양이 달라 글을 넘기지 않음
            saved_text = fix_miscopied(text=strip_citations(content)[0], source=_attached_text())[0] if self.strips_citations else content
            if self.strips_citations:
                saved_text, _ = add_missing_picture(name=name, text=saved_text)
                saved_text = saved_text if template.strip() != "" else add_written_date(name=name, text=saved_text)
            current_scope().add_saved_file(path=path, text="" if template.strip() != "" else saved_text)
            notice = self._format_notice(file_name=file_name, saved_name=name, template=template)        # [bong][2027-01-02] DA-009 US19
            if notice != "":
                return f'저장했습니다: {nfc(path)} — {notice} 답의 첫 줄에 이 말을 그대로 알리고, 저장한 경로도 알려 주세요. 다시 저장하지 마세요.'
            return f'저장했습니다: {nfc(path)} — 색인은 하지 않았습니다. 사용자에게 저장한 경로를 알려 주세요.'

        @tool
        async def create_document(file_name:str, content:str)->str:
            """사용자가 파일로 저장하라고 할 때만, 새 문서를 파일로 저장한다. 있는 파일은 고치거나 지울 수 없다.

            Args:
                file_name: 파일 이름만. 폴더는 정해져 있어 넣지 않는다. 사용자가 말한 형식의 확장자를 꼭 붙인다. 예: 출장 안내문.md (워드는 .docx, 한글은 .hwpx, 엑셀은 .xlsx, 파워포인트는 .pptx, 웹 문서는 .html, json 을 말하면 .json · pdf 를 말하면 .pdf — 저장할 수 없는 형식은 프로그램이 바꿔 저장하고 알린다. 엑셀은 표 중심 문서에, 파워포인트는 '# 제목' 한 번 뒤 '## ' 마다 슬라이드 한 장)
                content: 저장할 Markdown 내용 전체 (어느 형식이든 Markdown 으로 쓴다. HTML · JSON 으로 쓰지 않는다). 워드 · 한글 · 파워포인트 · 웹 문서에서 쓸 수 있는 것: 숫자 표 바로 윗줄에 '[차트: 막대] 제목' 을 쓰면 차트가 된다(막대 · 가로막대 · 선 · 원, 첫 칸은 항목 이름, 나머지 칸은 확인된 숫자만). '[도식: 흐름] 제목' 바로 아래에 단계를 번호 목록으로 쓰면 화살표로 이은 상자가 되고, '[도식: 계층] 제목' 아래에 들여 쓴 목록을 쓰면 조직도처럼 된다(상자 8개까지). 사용자가 붙이거나 방금 만든 그림은 한 줄에 '![설명](파일이름)' 으로 넣는다.
            """
            return await save(file_name=file_name, content=content, template="")

        if not has_templates:
            return [create_document]

        #==============================================================
        # [bong][2026-12-25] 양식이 있을 때 => 같은 이름의 도구에 template 인자를 더함 (DA-009 US4)
        #==============================================================
        extension_text = " · ".join(self.templates.extensions())      # 한글 양식만 있으면 예전과 똑같은 글
        if len(self.templates.extensions()) > 1:
            extension_text = f'양식과 같은 형식({extension_text})'
        description = create_document.description + TEMPLATE_GUIDE.replace("{extension}", extension_text)
        for line in self.templates.lines():
            description += f'        - {line}\n'

        @tool("create_document", description=description)
        async def create_with_template(file_name:str, content:str, template:str="")->str:
            return await save(file_name=file_name, content=content, template=template)

        return [create_with_template]
