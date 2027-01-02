#----------------------------------------------------------------------
# 템플릿 목록 파일 (DA-044 US16) — 양식 폴더([recipes].form_dirs)마다 index.md 하나
# - 사람이 부르는 말 · 설명 · 어울리는 문서를 적으면, 그것을 보고 템플릿을 찾고 추천함
# - 프로그램은 새 템플릿의 줄을 더하고 '형식' 칸만 맞춤. 사람이 적은 글과 표 밖의 글은 건드리지 않음
#   => 레시피의 index.md(모두 프로그램이 씀)와 반대. 템플릿은 설명을 적어 둘 다른 자리가 없어서
# - 쓸 수 없는 폴더면 조용히 넘어가고, 있는 목록은 그대로 읽음
#
# 호출 예시
# update_template_index(folder='/…/문서템플릿', file_names=['pptx/노보엠시스템플릿.pptx'])
# notes = read_template_index('/…/문서템플릿')       # {'노보엠시스템플릿': TemplateNote(names=['노보엠시스', …], about='…', fits=['제안서', …])}
#----------------------------------------------------------------------
import os
import re
import tempfile
from dataclasses import dataclass, field

from da_core.pathutil import nfc

__all__ = ["TemplateNote", "read_template_index", "update_template_index"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
INDEX_FILE_NAME = "index.md"
MAX_INDEX_BYTES = 1_000_000
COLUMNS = ["템플릿", "형식", "부르는 말", "설명", "어울리는 문서"]
MISSING = "파일 없음"
INTRO = """# 템플릿 목록

채팅에서 "○○ 템플릿으로 만들어줘"라고 하거나 "템플릿 추천해줘"라고 하면 이 표를 보고 찾는다.

- **부르는 말 · 설명 · 어울리는 문서** 칸은 자유롭게 고친다. 프로그램이 덮어쓰지 않는다. 여러 개는 쉼표로 나눈다.
- 폴더에 템플릿 파일을 넣으면 다음에 쓸 때 줄이 저절로 더해진다. **템플릿 · 형식** 칸은 프로그램이 맞춘다.
- 파일을 지우면 형식 칸에 '파일 없음'이라고 나온다. 필요 없으면 그 줄을 지운다.
"""


@dataclass
class TemplateNote:
    names: list = field(default_factory=list)            # 부르는 말
    about: str = ""                                      # 설명
    fits: list = field(default_factory=list)             # 어울리는 문서


def _cell(text:str)->str:
    return " ".join(text.split()).replace("|", "\\|")


# 표의 한 줄 → 칸들 (표 줄이 아니거나 칸 수가 다르면 []) => 모르는 줄은 고치지도 읽지도 않음
def _cells(line:str)->list[str]:
    line = line.strip()
    if not line.startswith("|") or not line.endswith("|"):
        return []
    cells = [cell.strip().replace("\\|", "|") for cell in re.split(r"(?<!\\)\|", line[1:-1])]
    return cells if len(cells) == len(COLUMNS) else []


def _words(text:str)->list[str]:
    return [word.strip() for word in text.split(",") if word.strip() != ""]


# 목록 파일의 줄들 -out: (줄들, 표 머리 줄의 자리). 없거나 읽지 못하면 ([], -1)
def _read_lines(folder:str)->tuple[list[str], int]:
    path = os.path.join(folder, INDEX_FILE_NAME)
    try:
        if os.path.islink(path) or os.path.getsize(path) > MAX_INDEX_BYTES:
            return [], -1
        with open(path, encoding="utf-8-sig") as f:
            lines = nfc(f.read()).split("\n")
    except (OSError, UnicodeDecodeError):
        return [], -1
    for index, line in enumerate(lines):
        if _cells(line) == COLUMNS:
            return lines, index
    return lines, -1


# 표의 줄 자리 [(줄 번호, 칸들), …] (머리 줄과 구분선 다음부터 표가 끝날 때까지)
def _table_rows(lines:list[str], head:int)->list[tuple]:
    rows:list = []
    for index in range(head + 2, len(lines)):
        if not lines[index].strip().startswith("|"):
            break
        cells = _cells(lines[index])
        if len(cells) > 0:
            rows.append((index, cells))
    return rows


# -out: {'거래명세서': TemplateNote, …} (목록이 없으면 {})
def read_template_index(folder:str)->dict[str, TemplateNote]:
    lines, head = _read_lines(folder)
    if head < 0:
        return {}
    return {cells[0]: TemplateNote(names=_words(cells[2]), about=cells[3], fits=_words(cells[4])) for _, cells in _table_rows(lines, head)}


# 이름마다 형식 모으기 ['docx/공문.docx', 'hwpx/공문.hwpx'] → {'공문': {'docx', 'hwpx'}}
def _formats_by_name(file_names:list[str])->dict[str, set]:
    formats:dict = {}
    for file_name in file_names:
        stem, extension = os.path.splitext(nfc(os.path.basename(file_name)))
        formats.setdefault(" ".join(stem.split()), set()).add(extension.lower().lstrip("."))
    return formats


#----------------------------------------------------------------------
# 목록을 폴더에 맞추기 => 달라졌을 때만 씀
# -in : folder = 양식 폴더, file_names = 그 안의 템플릿 파일들 ['docx/공문.docx', 'hwpx/공문.hwpx'] (이름이 같으면 한 줄로)
# -option : other_names = 폴더에 있지만 템플릿으로 못 쓰는 파일들 ['공문.pdf'] [bong][2027-01-01] DA-010 FR-036
#           => 새 줄은 만들지 않고, 이미 적힌 줄만 '파일 없음' 으로 바뀌지 않게 지킴
# -out: 새로 쓴 파일의 경로 (그대로거나, 우리 표가 없는 사람의 index.md 거나, 쓰지 못했으면 '')
#----------------------------------------------------------------------
def update_template_index(folder:str, file_names:list[str], other_names:list[str] | None=None)->str:
    path = os.path.join(folder, INDEX_FILE_NAME)
    formats = _formats_by_name(file_names)
    other_formats = _formats_by_name(other_names if other_names is not None else [])
    is_new = not os.path.lexists(path)
    if is_new and len(formats) == 0:
        return ""
    if is_new:
        lines = (INTRO + "\n| " + " | ".join(COLUMNS) + " |\n" + "|---" * len(COLUMNS) + "|\n").split("\n")
        head = lines.index("| " + " | ".join(COLUMNS) + " |")
    else:
        lines, head = _read_lines(folder)
    if head < 0:
        return ""
    old_lines = list(lines)

    # 1) 있던 줄 : 형식 칸만 맞춤
    last = head + 1
    seen = set()
    for index, cells in _table_rows(lines, head):
        usable = formats.get(cells[0], other_formats.get(cells[0], set()))          # 쓸 수 있는 형식이 먼저, 없으면 못 쓰는 파일의 형식
        found = ", ".join(sorted(usable)) or MISSING
        seen.add(cells[0])
        if cells[1] != found:
            lines[index] = "| " + " | ".join(_cell(cell) for cell in [cells[0], found] + cells[2:]) + " |"
    while last + 1 < len(lines) and lines[last + 1].strip().startswith("|"):
        last += 1

    # 2) 새 템플릿의 줄은 표 끝에 더함
    added = [f'| {_cell(stem)} | {", ".join(sorted(formats[stem]))} |  |  |  |' for stem in sorted(formats) if stem not in seen]
    lines[last + 1:last + 1] = added
    if lines == old_lines and not is_new:
        return ""

    # 3) 다 쓴 뒤 바꿔 넣음 => 읽는 쪽이 반쯤 쓴 파일을 보지 않게
    temp_path = ""
    try:
        handle, temp_path = tempfile.mkstemp(dir=folder, prefix=".index-", suffix=".md")
        with os.fdopen(handle, "w", encoding="utf-8") as f:
            f.write("\n".join(lines))
        os.chmod(temp_path, 0o644)
        os.replace(temp_path, path)
        return path
    except OSError:
        if temp_path != "" and os.path.exists(temp_path):
            os.remove(temp_path)
        return ""
