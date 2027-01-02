#----------------------------------------------------------------------
# 양식 목록과 칸 글 나누기 (DA-009 US4 · US5)
# - 설정 [tools.create.templates."공문"] 에 등록한 한글(.hwpx) · 워드(.docx) 양식을 읽어 둔다
# - 못 쓰는 양식은 그것만 끄고 까닭을 남긴다 (다른 양식과 저장은 그대로 됨)
# - 모델은 칸마다 '## 칸이름' 줄을 쓰고 그 아래에 글을 쓴다
#   => 승인 화면에서 사람이 그대로 읽을 수 있고, 저장 전 등급 검사(DA-015)도 같은 글을 본다 (JSON 은 줄바꿈이 \n 으로 보여 읽기 어려움)
#
# 호출 예시
# store = TemplateStore(settings={'공문': {'file': '/…/공문.hwpx', 'required': ['제목', '본문']}})
# store.names()                                       # ['공문']
# filled = store.fill(name='공문', text='## 제목\n교육 안내\n## 본문\n1. 일시')
# filled.data, filled.empty_fields                    # (bytes, ['수신'])
#----------------------------------------------------------------------
import os
import re
from dataclasses import dataclass, field

from da_core import ConfigError, is_hidden_character, nfc

from .docx_template import DocxTemplate                              # [bong][2026-12-31] 워드 양식 (DA-044)
from .form_layout import FormLayout                                   # [bong][2026-12-31] DA-044 US9
from .hwpx_template import HwpxTemplate
from .md_blocks import BOLD, HEADING, LIST_ITEM, MAX_LIST_LEVEL, Table, parse_markdown
from .office_parts import LIST_BULLETS, ContentError

__all__ = ["TemplateStore", "FilledTemplate", "TEMPLATE_KINDS", "open_template"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
TEMPLATE_KINDS = {".hwpx": HwpxTemplate, ".docx": DocxTemplate}      # [bong][2026-12-31] 양식으로 쓸 수 있는 형식 → 읽는 것 (DA-044)
SETTING_KEYS = ["file", "required"]                                 # 양식 하나에 적을 수 있는 값
LAYOUT_KEY = "layout"                                               # [bong][2026-12-31] 프로그램이 넣는 값 (빈 양식의 표 · 고르기, DA-044 US9)
TITLE_FIELD = "제목"                                                # [bong][2027-01-01] 맨 위 제목 줄을 넣을 칸
FIELD_HINT = "칸마다 '## 칸이름' 줄을 쓰고 그 아래에 그 칸의 글을 쓰세요."

# 내용 없이 자리만 채운 말 => '미지정' · '(담당자명 기입)' · '○○○' (실제 모델이 모르는 칸에 이렇게 넣고는 "비워 두었다"고 답했다)
# - '없음' · '미정' 은 넣지 않음 => 사용자가 정말 그렇게 적으라고 할 수 있는 말
PLACEHOLDER = re.compile(r"미지정|미기입|[(\[<][^()\[\]<>]*(기입|입력)[^()\[\]<>]*[)\]>]|^[○〇◯OX_.\s]{2,}$")


# 양식 하나
@dataclass
class _Entry:
    template:HwpxTemplate | DocxTemplate
    extension:str                                                   # [bong][2026-12-31] '.hwpx' | '.docx' => 채운 파일도 같은 형식 (DA-044)
    required:list = field(default_factory=list)                     # 꼭 채워야 하는 칸
    layout:FormLayout = field(default_factory=FormLayout)            # [bong][2026-12-31] 표 · 고르기 칸 (DA-044 US9)

    # 모델이 보고 쓰는 칸들 (표는 칸 하나)
    def fields(self)->list:
        return self.layout.fields if len(self.layout.fields) > 0 else self.template.fields


# 채운 결과
@dataclass
class FilledTemplate:
    data:bytes                                                      # 저장할 파일 내용
    filled_fields:list = field(default_factory=list)                # 글을 넣은 칸
    empty_fields:list = field(default_factory=list)                 # 비워 둔 칸 (필수가 아닌 것)


#######################################################################################################
# 칸 글 나누기
#######################################################################################################
#----------------------------------------------------------------------
# [bong][2027-01-01] 첫 칸 앞의 문서 제목 한 줄 떼기 (DA-009)
# => 레시피가 "맨 위에 문서 제목을 쓴다" 고 시켜서 모델이 '# 제목' 을 적는데, 그 줄 때문에 저장이 통째로 거절됐음
# => '제목' 칸이 있는 양식에서, 제목 한 줄 바로 다음이 칸 이름일 때만 뗌. 아니면 그대로 두어 split_fields 가 거절함 (글이 조용히 사라지지 않게)
# -in : text = '# 교육 안내\n\n## 수신\n인사팀장', fields = ['수신', '제목', '본문']
# -out: (title:str = '교육 안내' 또는 '', rest:str = 나머지 글)
#----------------------------------------------------------------------
def take_title(text:str, fields:list)->tuple[str, str]:
    if TITLE_FIELD not in fields:
        return "", text
    lines = text.split("\n")
    written = [number for number, line in enumerate(lines) if line.strip() != ""]         # 빈 줄이 아닌 줄들
    if len(written) < 2:
        return "", text
    title = HEADING.match(lines[written[0]].rstrip())
    first_field = HEADING.match(lines[written[1]].rstrip())
    if title is None or first_field is None:
        return "", text

    title_text = nfc(title.group(2).strip())
    is_field_next = nfc(first_field.group(2).strip()) in fields
    is_above_field = len(title.group(1)) <= len(first_field.group(1))
    if title_text in fields or not is_field_next or not is_above_field:
        return "", text
    return title_text, "\n".join(lines[written[0] + 1:])


#----------------------------------------------------------------------
# 모델이 쓴 글 → 칸마다 글
# -in : text = '## 수신\n인사팀장\n## 본문\n1. 일시\n### 준비물\n- 노트북', fields = ['수신', '제목', '본문']
# -out: texts:dict = {'수신': '인사팀장', '본문': '1. 일시\n### 준비물\n- 노트북'}
#       칸 밖의 글 · 없는 칸 · 두 번 나온 칸은 ContentError => 글이 조용히 사라지거나 엉뚱한 칸에 들어가지 않게
#----------------------------------------------------------------------
def split_fields(text:str, fields:list)->dict:
    lines_by_field:dict = {}
    current:str = ""                                                # 지금 쓰고 있는 칸
    field_level:int = 0                                             # 칸 이름 줄의 # 개수 (첫 칸에서 정함)
    has_title:bool = False                                          # 맨 앞의 문서 제목을 이미 뺐는지
    for line in text.split("\n"):
        heading = HEADING.match(line.rstrip())
        name:str = ""
        level:int = 0
        if heading is not None:
            level = len(heading.group(1))
            name = nfc(heading.group(2).strip())

        # 1) 새 칸의 시작
        is_field_line = name in fields and (field_level == 0 or level == field_level)
        if is_field_line:
            if name in lines_by_field:
                raise ContentError(f"'{name}' 칸이 두 번 나옵니다. 한 번만 쓰세요.")
            field_level = level
            current = name
            lines_by_field[current] = []
            continue

        # 2) 칸 이름과 같은 크기의 제목인데 양식에 없는 이름
        is_unknown_field = name != "" and field_level > 0 and level <= field_level
        if is_unknown_field:
            raise ContentError(f"양식에 없는 칸입니다: {name} — 쓸 수 있는 칸: {', '.join(fields)}. 칸 안의 소제목은 # 을 하나 더 붙이세요.")

        # 3) 칸 안의 글
        if current != "":
            lines_by_field[current].append(line)
        elif level == 1 and not has_title:
            has_title = True                                        # [bong][2027-01-01] 맨 앞의 '# 영업전략회의 회의록' 한 줄은 문서 제목이라 뺌 (DA-047) => 제목은 양식에 있고, 돌려보내면 글 전체를 다시 쓰느라 1분이 더 걸렸음
        elif line.strip() != "":
            # [bong][2027-01-01] 걸린 줄을 보임 => 어느 줄인지 몰라 모델이 같은 글을 그대로 다시 보냈음
            raise ContentError(f"어느 칸에 넣을지 모르는 글이 있습니다: '{line.strip()[:40]}' — 첫 칸보다 앞에 있는 이 글을 빼거나 알맞은 칸 아래로 "
                               f"옮기세요. {FIELD_HINT} 쓸 수 있는 칸: {', '.join(fields)}")

    texts:dict = {}
    for name, lines in lines_by_field.items():
        texts[name] = "\n".join(lines).strip("\n")
    return texts


#----------------------------------------------------------------------
# 칸 하나의 Markdown → 양식에 넣을 보통 글 => 글자 모양은 양식을 따르므로 표시만 정리
# -in : text = '### 준비물\n- **노트북**\n  - 충전기'
# -out: text:str = '준비물\n• 노트북\n  ◦ 충전기' (표가 있으면 ContentError)
#----------------------------------------------------------------------
def plain_field_text(name:str, text:str)->str:
    has_table = any(isinstance(block, Table) for block in parse_markdown(text=text))
    if has_table:
        raise ContentError(f"'{name}' 칸에 표를 넣을 수 없습니다. 표를 목록으로 풀어 쓰세요.")

    lines:list = []
    indents:list = []                                               # 열려 있는 목록 단계의 들여쓰기 [0, 2]
    is_code:bool = False
    for line in text.split("\n"):
        line = line.rstrip()
        # 1) 코드 묶음은 글자 그대로
        is_fence = line.lstrip().startswith("```")
        if is_fence:
            is_code = not is_code
        if is_fence or is_code:
            lines.append(line)
            continue

        # 2) 제목은 # 만 뺌, 목록은 한글 저장과 같은 표시(• ◦ ▪)로
        heading = HEADING.match(line)
        item = LIST_ITEM.match(line)
        if heading is not None:
            line = heading.group(2)
            indents = []
        elif item is not None:
            indent = len(item.group(1).expandtabs(4))
            while len(indents) > 0 and indent < indents[-1]:
                indents.pop()
            if len(indents) == 0 or indent > indents[-1]:
                indents.append(indent)
            list_level = min(len(indents), MAX_LIST_LEVEL) - 1
            marker = item.group(2)
            if not marker.endswith("."):                            # 번호는 적힌 그대로
                marker = LIST_BULLETS[list_level]
            line = "  " * list_level + f'{marker} {item.group(3)}'
        elif line != "" and not line.startswith((" ", "\t")):
            indents = []                                            # 목록이 끝남

        # 3) 굵게 표시(**)만 뺌
        lines.append(BOLD.sub(r"\1", line))
    return "\n".join(lines)


#----------------------------------------------------------------------
# 내용 없이 자리만 채운 칸인지 => 한 줄짜리만 봄 (본문 속의 '(날짜 기입)' 은 사용자가 승인 화면에서 보고 정함)
# -in : name = '담당자', value = '가나연구원 담당자'
# -out: True ('담당자' 처럼 칸 이름으로만 끝나는 글도 내용이 없는 것으로 봄)
#----------------------------------------------------------------------
def is_placeholder(name:str, value:str)->bool:
    value = value.strip()
    if value == "" or "\n" in value or len(value) > 30:
        return False
    ends_with_name = value.endswith(name) and len(value) <= len(name) + 15
    return ends_with_name or PLACEHOLDER.search(value) is not None


#######################################################################################################
# 양식 목록
#######################################################################################################
#----------------------------------------------------------------------
# [bong][2026-12-31] 양식 파일 하나 열기 (DA-044)
# -in : path = '/…/공문.hwpx' | '/…/보고서.docx'
# -out: HwpxTemplate | DocxTemplate (둘 다 fields · fill(values) 가 있음. 못 쓰는 파일이면 ContentError)
#----------------------------------------------------------------------
def open_template(path:str):
    kind = TEMPLATE_KINDS.get(os.path.splitext(path)[1].lower())
    if kind is None:
        raise ContentError(f'{" · ".join(TEMPLATE_KINDS)} 파일만 양식으로 쓸 수 있습니다: {nfc(os.path.basename(path))}')
    try:
        with open(path, "rb") as f:
            data = f.read()
    except OSError as e:
        raise ContentError(f'파일을 열 수 없습니다: {nfc(path)} ({e.strerror})') from e
    if data == b"":
        raise ContentError("파일이 비어 있습니다.")
    return kind(data=data)


class TemplateStore:

    #------------------------------------------------------------------
    # -in : settings = {'공문': {'file': '/…/공문.hwpx', 'required': ['제목']}} (없으면 {})
    # -out: problems = ["'보고서' 양식을 쓸 수 없음 — …"] (못 쓰는 양식마다 한 줄)
    #------------------------------------------------------------------
    def __init__(self, settings:dict):
        if not isinstance(settings, dict):
            raise ConfigError('[tools.create].templates 는 [tools.create.templates."공문"] 처럼 절로 적어야 함')
        self.entries:dict = {}                                      # 이름 → _Entry
        self.problems:list = []
        for raw_name, setting in settings.items():
            name = nfc(raw_name.strip())
            try:
                self.entries[name] = self._load(name=name, setting=setting)
            except ContentError as e:
                self.problems.append(f"'{name}' 양식을 쓸 수 없음 — {e}")

    # 양식 하나 읽기 (못 쓰면 ContentError)
    def _load(self, name:str, setting)->_Entry:
        # 1) 설정 값 검사
        if name == "" or any(is_hidden_character(character) or character in "\n\t" for character in name):
            raise ContentError("양식 이름에 쓸 수 없는 글자가 있습니다.")
        if not isinstance(setting, dict) or not isinstance(setting.get("file"), str) or setting["file"].strip() == "":
            raise ContentError('file 에 양식 파일의 경로를 적어야 합니다.')
        unknown_keys = [key for key in setting if key not in SETTING_KEYS + [LAYOUT_KEY]]          # 오타를 알려 주려고
        if len(unknown_keys) > 0:
            raise ContentError(f'모르는 설정 값: {", ".join(unknown_keys)} (쓸 수 있는 값: {", ".join(SETTING_KEYS)})')
        required = setting.get("required", [])
        if not isinstance(required, list) or any(not isinstance(item, str) for item in required):
            raise ContentError('required 는 ["제목", "본문"] 처럼 적어야 합니다.')

        # 2) 파일 읽기
        path = os.path.expanduser(setting["file"].strip())
        template = open_template(path)
        extension = os.path.splitext(path)[1].lower()

        # 3) 필수 칸이 양식에 있는지
        entry = _Entry(template=template, extension=extension, layout=FormLayout.load(setting.get(LAYOUT_KEY, {}), markers=template.fields))
        entry.required = [nfc(item.strip()) for item in required]
        missing = [item for item in entry.required if item not in entry.fields()]
        if len(missing) > 0:
            raise ContentError(f'required 의 칸이 양식에 없습니다: {", ".join(missing)} (양식의 칸: {", ".join(entry.fields())})')
        return entry

    def names(self)->list:
        return list(self.entries.keys())

    # [bong][2026-12-31] 양식의 형식 -out: '.hwpx' | '.docx' (없는 양식이면 '', DA-044)
    def extension(self, name:str)->str:
        entry = self.entries.get(nfc(name.strip()))
        return "" if entry is None else entry.extension

    # [bong][2026-12-31] 등록된 양식들의 형식 -out: ['.hwpx', '.docx'] (겹치지 않게)
    def extensions(self)->list:
        return sorted({entry.extension for entry in self.entries.values()}, reverse=True)

    #------------------------------------------------------------------
    # 양식마다 한 줄 설명 => 도구 설명과 deepagent tools 가 함께 씀
    # -out: lines:list = ['공문 — 칸: 수신, 제목(필수), 본문(필수), 붙임']
    #------------------------------------------------------------------
    def lines(self)->list:
        lines:list = []
        for name, entry in self.entries.items():
            labels:list = []
            for field_name in entry.fields():
                if field_name in entry.required:
                    labels.append(f'{field_name}(필수)')
                else:
                    labels.append(field_name + entry.layout.label(field_name))
            kind = " (워드 .docx)" if entry.extension == ".docx" else ""       # 한글 양식의 줄은 예전 그대로 => 도구 설명이 바뀌지 않게
            lines.append(f'{name}{kind} — 칸: {", ".join(labels)}')
        return lines

    #------------------------------------------------------------------
    # 양식 채우기
    # -in : name = '공문', text = '## 제목\n교육 안내\n## 본문\n…'
    # -out: FilledTemplate (없는 양식 · 빈 필수 칸 등은 ContentError, 넣을 수 없는 글자는 ValueError)
    #------------------------------------------------------------------
    def fill(self, name:str, text:str)->FilledTemplate:
        entry = self.entries.get(nfc(name.strip()))
        if entry is None:
            raise ContentError(f"'{name}' 양식이 없습니다. 쓸 수 있는 양식: {', '.join(self.names())}")

        # 1) 칸마다 나눔
        title, text = take_title(text=text, fields=entry.fields())                 # [bong][2027-01-01] 맨 위 '# 제목' 한 줄
        texts = split_fields(text=text, fields=entry.fields())
        if title != "" and texts.get(TITLE_FIELD, "").strip() == "":
            texts[TITLE_FIELD] = title                              # 제목 칸이 비었으면 거기에 넣음
        values:dict = {}
        filled_fields:list = []
        empty_fields:list = []
        for field_name in entry.fields():
            # [bong][2026-12-31] 표 · 고르기 칸은 여러 자리로 나눠 넣음 (DA-044 US9)
            if entry.layout.is_special(field_name):
                parts = entry.layout.split(name=field_name, text=texts.get(field_name, ""))
                values.update(parts)
                (filled_fields if len(parts) > 0 else empty_fields).append(field_name)
                continue
            value = plain_field_text(name=field_name, text=texts.get(field_name, ""))
            if is_placeholder(name=field_name, value=value):
                raise ContentError(f"'{field_name}' 칸에 내용 없이 자리만 채운 말이 있습니다: {value.strip()} — 사용자가 알려 준 내용이 없으면 "
                                   f"'## {field_name}' 줄까지 빼고 다시 저장하세요. 꼭 필요한 칸이면 사용자에게 물어보세요.")
            values[field_name] = value
            if value.strip() == "":
                empty_fields.append(field_name)
            else:
                filled_fields.append(field_name)

        # 2) 필수 칸 검사
        missing = [field_name for field_name in empty_fields if field_name in entry.required]
        if len(missing) > 0:
            raise ContentError(f'{", ".join(missing)} 칸이 비어 있습니다. 꼭 채워야 하는 칸입니다. 모르는 내용이면 지어내지 말고 사용자에게 물어보세요.')
        if len(filled_fields) == 0:
            raise ContentError("채운 칸이 하나도 없습니다.")
        values = entry.layout.with_defaults(values=values, markers=entry.template.fields)            # 비운 자리는 양식의 원래 글로
        return FilledTemplate(data=entry.template.fill(values=values), filled_fields=filled_fields, empty_fields=empty_fields)
