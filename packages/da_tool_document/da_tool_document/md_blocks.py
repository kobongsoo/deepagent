#----------------------------------------------------------------------
# Markdown 글 → 블록 목록 (워드 · 한글 · 엑셀 변환이 함께 쓰는 파서)
# - 표준 라이브러리만 쓴다 => 커넥터(mpower-connector)에 이 파일을 그대로 복사해 쓰기 때문 (DA-009 · MC-008)
# - 바꾸는 것 : 제목(#) · 문단 · 목록(- * + 1.) · 표(|) · 굵게(**)
# - 그 밖의 표시(`코드`, > 인용, [링크] 등)는 글자 그대로 둔다
#   => 사용자가 승인 화면에서 본 글이 파일에서 사라지지 않게
# - 규칙은 2026-12-19 의 워드 변환(docx_file.py)을 그대로 옮긴 것이다
#   => 세 형식이 같은 규칙으로 줄을 나눠야 승인 화면의 글과 파일이 맞는다
#
# 호출 예시
# blocks = parse_markdown(text="# 안내\n- 첫째\n- 둘째")
# => [Heading(level=1, text='안내'), ListItem(level=0, marker='-', lines=[Line('첫째')]), ListItem(...)]
# runs = split_bold(text="마감은 **금요일**")      # [('마감은 ', False), ('금요일', True)]
#----------------------------------------------------------------------
import re
from dataclasses import dataclass, field

__all__ = ["Line", "Heading", "Paragraph", "ListItem", "Table", "parse_markdown", "split_bold", "MAX_LIST_LEVEL"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
MAX_LIST_LEVEL = 3                            # 목록은 3단계까지 (더 깊으면 3단계로) — 워드 기본 목록 모양이 3단계까지 있음

HEADING = re.compile(r"^(#{1,6})\s+(\S.*)$")                        # '## 제목'
LIST_ITEM = re.compile(r"^(\s*)([-*+]|[1-9]\d{0,2}\.)\s+(\S.*)$")   # '- 항목', '1. 항목'
TABLE_RULE = re.compile(r"^\|?\s*:?-+:?\s*(\|\s*:?-+:?\s*)*\|?$")   # '|---|:--:|' 표 제목 아래 줄
BOLD = re.compile(r"\*\*(?=\S)(.+?)(?<=\S)\*\*")                    # '**굵게**'
CELL_BORDER = re.compile(r"(?<!\\)\|")                              # 칸을 나누는 '|' ('\|' 는 글자)


#######################################################################################################
# 블록 종류
#######################################################################################################
# 문단 안의 한 줄 => 앞 줄에 이어지면 같은 문단 안에서 줄만 바꾼다
@dataclass
class Line:
    text:str                                  # '첫 문단 둘째 줄'
    is_code:bool = False                      # ``` 사이의 줄이면 True => **굵게** 를 바꾸지 않고 글자 그대로


# 제목 '## 1. 개요'
@dataclass
class Heading:
    level:int                                 # 1 ~ 6 (# 의 개수)
    text:str                                  # '1. 개요'


# 보통 문단 => 줄이 여럿이면 문단 안에서 줄바꿈
@dataclass
class Paragraph:
    lines:list = field(default_factory=list)  # [Line, Line]


# 목록 항목 '- 노트북' · '2. 팀장 결재'
@dataclass
class ListItem:
    level:int                                 # 0(맨 바깥) ~ 2 => 들여쓰기로 정함
    marker:str                                # '-' · '*' · '+' 또는 '2.'
    lines:list = field(default_factory=list)  # 첫 줄은 항목 글, 나머지는 들여 써서 이어진 줄

    # 번호 목록인지 ('3.' 처럼 점으로 끝나면 번호)
    def is_numbered(self)->bool:
        return self.marker.endswith(".")

    # 적힌 번호 '3.' → 3 (글머리표면 0)
    def number(self)->int:
        if not self.is_numbered():
            return 0
        return int(self.marker[:-1])


# 표 => 줄마다 칸 수가 다를 수 있음 (만드는 쪽이 가장 긴 줄에 맞춤)
@dataclass
class Table:
    rows:list = field(default_factory=list)   # [['이름', '부서'], ['김', '총무']] — 첫 줄이 제목 줄


#######################################################################################################
# 작은 도우미
#######################################################################################################
#----------------------------------------------------------------------
# 굵게 표시 나누기 => **굵게** 만 바꾸고 나머지는 그대로
# -in : text = '마감은 **금요일** 입니다'
# -out: runs:list = [('마감은 ', False), ('금요일', True), (' 입니다', False)] — 빈 조각은 넣지 않음
#----------------------------------------------------------------------
def split_bold(text:str)->list:
    runs:list = []
    position:int = 0                          # 여기까지 나눴음
    for match in BOLD.finditer(text):
        before = text[position:match.start()]
        if before != "":
            runs.append((before, False))
        runs.append((match.group(1), True))
        position = match.end()
    rest = text[position:]
    if rest != "":
        runs.append((rest, False))
    return runs


#----------------------------------------------------------------------
# 표 한 줄 → 칸들
# -in : line = '| 이름 | 부서 |'
# -out: cells:list = ['이름', '부서']
#----------------------------------------------------------------------
def _split_row(line:str)->list:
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
def _is_table_start(lines:list, index:int)->bool:
    if "|" not in lines[index] or index + 1 >= len(lines):
        return False
    rule = lines[index + 1].strip()
    if "|" not in rule or TABLE_RULE.match(rule) is None:
        return False
    return len(_split_row(lines[index])) == len(_split_row(rule))


#######################################################################################################
# 파서
#######################################################################################################
class _Parser:

    def __init__(self):
        self.blocks:list = []                 # 만든 블록들
        self.open_block = None                # 다음 줄을 이어 붙일 블록 (Paragraph · ListItem, 없으면 None)
        self.indents:list = []                # 열려 있는 목록 단계의 들여쓰기 칸 수 [0, 2]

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
    # 블록 하나를 닫고 더함 (제목 · 표처럼 다음 줄이 이어질 수 없는 것)
    #------------------------------------------------------------------
    def _add_closed(self, block):
        self.blocks.append(block)
        self.open_block = None
        self.indents = []                     # 목록이 끝남

    #------------------------------------------------------------------
    # 보통 글 한 줄 => 앞 블록에 이어지면 같은 문단 안에서 줄만 바꿈 (승인 화면에서 본 줄 모양 그대로)
    # - 목록 항목 뒤에는 들여 쓴 줄만 그 항목에 이어진다
    #------------------------------------------------------------------
    def _add_line(self, line:str, is_code:bool=False):
        is_indented = line[:1] in [" ", "\t"]
        open_is_list = isinstance(self.open_block, ListItem)
        can_continue = self.open_block is not None and (is_indented or not open_is_list)

        if not can_continue:
            self.open_block = Paragraph()
            self.blocks.append(self.open_block)
            self.indents = []                 # 목록이 끝남
            open_is_list = False

        # 목록 항목에 이어지는 보통 줄은 앞 공백을 뺌 (들여쓰기는 이어진다는 표시일 뿐)
        if open_is_list and not is_code:
            self.open_block.lines.append(Line(text=line.strip()))
        else:
            self.open_block.lines.append(Line(text=line, is_code=is_code))

    def _add_list_item(self, indent:int, marker:str, text:str):
        level = self._list_level(indent)
        item = ListItem(level=level, marker=marker, lines=[Line(text=text)])
        self.blocks.append(item)
        self.open_block = item

    #------------------------------------------------------------------
    # 글 전체를 위에서 아래로 한 줄씩 나눔
    #------------------------------------------------------------------
    def parse(self, text:str)->list:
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

            # 2) 빈 줄 => 문단이 끝남 (목록 단계는 이어짐 — 빈 줄을 둔 목록도 한 목록)
            if line == "":
                self.open_block = None
                continue

            # 3) 표 => '|' 가 있는 줄이 이어지는 동안
            if _is_table_start(lines=lines, index=index - 1):
                rows:list = [_split_row(line)]
                index += 1                    # '|---|' 줄은 건너뜀
                while index < len(lines) and "|" in lines[index]:
                    rows.append(_split_row(lines[index]))
                    index += 1
                self._add_closed(Table(rows=rows))
                continue

            # 4) 제목
            heading = HEADING.match(line)
            if heading is not None:
                self._add_closed(Heading(level=len(heading.group(1)), text=heading.group(2)))
                continue

            # 5) 목록 · 보통 글
            item = LIST_ITEM.match(line)
            if item is not None:
                indent = len(item.group(1).expandtabs(4))
                self._add_list_item(indent=indent, marker=item.group(2), text=item.group(3))
            else:
                self._add_line(line=line)
        return self.blocks


#----------------------------------------------------------------------
# Markdown 글 → 블록 목록
# -in : text = '# 안내\n- 첫째'
# -out: blocks:list = [Heading | Paragraph | ListItem | Table, ...] — 위에서 아래 순서
#----------------------------------------------------------------------
def parse_markdown(text:str)->list:
    parser = _Parser()
    return parser.parse(text=text)
