#----------------------------------------------------------------------
# 문서 템플릿 받기 (DA-044 US3) — 템플릿에서 항목 이름 · 순서 · 표 머리줄만 가져온다
# - 본문 글은 어디에도 남기지 않는다. 옛 금액 · 날짜는 지문(해시)만 메모리에 둔다 => 새 초안에 섞였는지 볼 때 씀
# - {{칸}} 이 있는 한글 · 워드 문서면 뼈대가 아니라 양식(kind = 'form')이 된다
# - 항목 찾기 : ① 문서의 제목 모양 ② 번호 붙은 짧은 줄 ③ 따로 선 짧은 줄 ④ '목적: …' 줄 → 못 찾으면 사내 모델에 묻고 원문과 대조
#
# 호출 예시
# outline = await outline_from_file(parser=app.parser, path='/…/지난보고서.docx', source='upload')
# outline.names()                                         # ['목적', '일정', '결과', '비용']
#----------------------------------------------------------------------
import os
import re
from collections import Counter
from dataclasses import dataclass, field

import yaml                                             # pip install pyyaml

from da_agent.korean_facts import extract_facts
from da_core import PortError, nfc, remove_hidden_characters, resolve_read_roots
from da_tool_document.find_file import FileFinder
from da_tool_document.office_parts import ContentError
from da_tool_document.template_parts import MARKER
from da_tool_document.template_store import TEMPLATE_KINDS, open_template

from ..store import RecipeError, check_recipe_name, maker_settings
from .criteria import MAX_HEADING_CHARS, MAX_HEADINGS, bare_heading, fact_mark

__all__ = ["Outline", "OutlineItem", "TEMPLATE_EXTENSIONS", "clean_items", "find_items", "keep_items_in_text", "list_folder", "list_templates",
           "locate_template", "named_form_path", "open_named_template", "outline_from_design", "outline_from_file", "outline_from_text", "save_my_template"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
TEMPLATE_EXTENSIONS = [".hwpx", ".docx", ".pdf", ".hwp", ".doc", ".txt", ".md"]          # 템플릿으로 받을 형식 (글 문서만)
TEXT_EXTENSIONS = [".txt", ".md"]
MY_TEMPLATE_FILE = "구성.yaml"
FORM_STEM = "양식"                             # 양식 사본의 이름 '양식.hwpx' · '양식.docx'
MAX_FOLDER_NAMES = 50
MAX_TEXT_CHARS = 200_000                      # 이보다 긴 글은 앞부분만 봄
MIN_ITEMS = 2                                 # 이보다 적게 찾으면 못 찾은 것
MAX_PLAIN_CHARS = 20                          # 따로 선 줄을 제목으로 볼 길이

MARKED_HEADING = re.compile(r"^(#{1,6})\s+(\S.*)$")
NUMBERED_LINE = re.compile(r"^(?:(\d{1,2})[.)]|([가-하])[.)]|(제\d{1,2}[장절조])|([ⅠⅡⅢⅣⅤⅥⅦⅧⅨⅩ])[.)]?|([□■○●◇◆▶※]))\s*(\S.*)$")
LABEL_LINE = re.compile(r"^([가-힣A-Za-z][가-힣A-Za-z ·/]{0,14})\s*[:：]\s*\S")
LIST_LINE = re.compile(r"^(?:[-*+•◦▪]|\d{1,2}[.)])\s")
SENTENCE_END = re.compile(r"(?:다|요|음|함|임|됨|까|오)$|[.!?,;:：]$")
SIGN_LINE = re.compile(r"\([^()]*(?:서명|직인|날인)[^()]*\)|\(\s*인\s*\)|귀하|귀중")
PERSON_TITLE = re.compile(r"[가-힣]{2,4}\s*(?:님|씨|사원|주임|대리|과장|차장|부장|팀장|이사|대표)(?:\s|$)")
DOCUMENT_NAME = re.compile(r"(?:서|보고|회의록|기록|일지|대장|공고|공문|안내문|기획안|제안)$")          # 문서 이름의 끝 '구매 요청서' · '회의록'
SPACED_TITLE = re.compile(r"^(?:\S\s){2,}\S$")               # '출 장 보 고 서' => 문서 이름


# 항목 하나
@dataclass
class OutlineItem:
    name:str
    required:bool = True
    columns:list = field(default_factory=list)          # 그 항목의 표 머리줄 ['날짜', '장소']


# 템플릿 구성
@dataclass
class Outline:
    source:str                                          # 'registered' · 'mine' · 'upload' · 'path' · 'text' · 'ai'
    kind:str = "outline"                                # 'outline' = 항목 구성만 | 'form' = 칸을 채우는 양식 | [bong][2026-12-31] 'design' = 파워포인트 양식의 디자인만 (DA-009 US9)
    items:list = field(default_factory=list)            # [OutlineItem, …] (form 이면 칸들)
    notes:list = field(default_factory=list)            # 사용자에게 알릴 것
    name:str = ""                                       # 파일 이름이나 템플릿 이름
    form_path:str = ""                                  # form 일 때 양식 파일
    marks:tuple = ()                                    # 옛 문서에 있던 금액 · 날짜 · 비율의 지문
    layout:dict = field(default_factory=dict)           # [bong][2026-12-31] 빈 양식의 표 · 고르기 · 원래 글 (blank_form, DA-044 US9)

    def names(self)->list[str]:
        return [item.name for item in self.items]

    def required_names(self)->list[str]:
        return [item.name for item in self.items if item.required]

    def extension(self)->str:
        return os.path.splitext(self.form_path)[1].lower()

    # 화면에 보일 모양 (경로 · 지문은 보내지 않음)
    def row(self)->dict:
        items = [{"name": item.name, "required": item.required, "columns": item.columns} for item in self.items]
        return {"source": self.source, "kind": self.kind, "name": self.name, "items": items, "notes": self.notes, "extension": self.extension()}


#######################################################################################################
# 항목 찾기 (코드)
#######################################################################################################
# 문서 고유의 내용이 든 제목인지 => 이름 · 금액 · 날짜는 새 초안에 가면 안 됨
def _is_own_content(name:str)->bool:
    return len(extract_facts(name)) > 0 or PERSON_TITLE.search(name) is not None or re.search(r"\d{4}|\d[\d,]{3,}", name) is not None


# 표의 머리줄 찾기 -in : lines = 항목 아래의 줄들 -out: ['날짜', '장소', '한 일'] (표가 없으면 [])
def _table_columns(lines:list[str])->list[str]:
    rows = [[cell.strip() for cell in line.strip().strip("|").split("|")] for line in lines if line.strip().startswith("|")]
    for cells in rows:
        filled = [cell for cell in cells if cell != "" and re.fullmatch(r":?-{2,}:?", cell) is None]
        if len(filled) == 0:                                        # 빈 머리줄이나 가로줄은 건너뜀
            continue
        is_header = len(filled) >= 2 and len(filled) == len(cells) and all(len(cell) <= 15 and not _is_own_content(cell) for cell in filled)
        return filled if is_header else []
    return []


# 첫 줄이 항목이 아니라 문서 이름인지 => 워드의 '제목' 모양은 항목 제목과 단계가 같게 읽힘
# -in : first = '출장 결과보고', others = 같은 단계의 나머지 제목들 ['1. 출장 목적', '2. 출장 결과']
def _is_document_name(first:str, others:list[str])->bool:
    is_only_plain = NUMBERED_LINE.match(first) is None and len(others) > 0 and all(NUMBERED_LINE.match(one) is not None for one in others)
    return is_only_plain or DOCUMENT_NAME.search(first.replace(" ", "")) is not None


# '#' 이 붙은 제목 => 문서 이름(가장 큰 제목 하나)은 빼고, 가장 큰 단계만
def _marked_lines(lines:list[str])->list[int]:
    found = [(number, len(MARKED_HEADING.match(line).group(1))) for number, line in enumerate(lines) if MARKED_HEADING.match(line)]
    if len(found) == 0:
        return []
    counts = Counter(level for _, level in found)
    levels = sorted(counts)
    if len(levels) > 1 and counts[levels[0]] == 1:
        levels = levels[1:]
    numbers = [number for number, level in found if level == levels[0]]
    names = [MARKED_HEADING.match(lines[number]).group(2).replace("**", "").strip() for number in numbers]
    is_first_line = all(line.strip() == "" for line in lines[:numbers[0]])
    if is_first_line and _is_document_name(first=names[0], others=names[1:]):
        numbers = numbers[1:]
    return numbers


# 번호가 붙은 짧은 줄 => 처음 나온 번호 모양과 같은 것만 ('1.' 과 '가.' 를 섞지 않음). 1 · 2 · 3 으로 이어질 때만
def _numbered_lines(lines:list[str])->list[int]:
    by_style:dict = {}
    for number, line in enumerate(lines):
        matched = NUMBERED_LINE.match(line.strip())
        if matched is None:
            continue
        text = matched.group(6)
        style = next(index for index in range(1, 6) if matched.group(index) is not None)
        is_title = len(text) <= MAX_HEADING_CHARS and SENTENCE_END.search(text.strip()) is None
        if is_title:
            by_style.setdefault(style, []).append((number, matched.group(1)))
    for rows in by_style.values():
        if len(rows) < MIN_ITEMS:
            continue
        values = [int(value) for _, value in rows if value is not None]
        is_in_order = values == list(range(1, len(values) + 1))     # 본문 목록이 다시 1 부터 시작하면 제목이 아님
        # 줄 사이에 내용이 없으면 목록임
        has_body = any(later - earlier > 2 for (earlier, _), (later, _) in zip(rows, rows[1:]))
        if is_in_order and has_body:
            return [number for number, _ in rows]
    return []


# 따로 선 짧은 줄 => 서식 문서는 제목 모양 없이 '출장 목적' 처럼 한 줄로만 적은 것이 많음
def _plain_lines(lines:list[str])->list[int]:
    found:list = []
    is_first = True                                                 # 첫 글줄은 문서 이름
    for number, line in enumerate(lines):
        text = line.replace("**", "").strip()
        if text == "":
            continue
        before = lines[number - 1].strip() if number > 0 else ""
        after = lines[number + 1].strip() if number + 1 < len(lines) else ""
        is_alone = before == "" and after == ""
        is_title_like = len(text) <= MAX_PLAIN_CHARS and SENTENCE_END.search(text) is None and SPACED_TITLE.match(text) is None
        is_plain = not text.startswith(("|", "(", "[", "<")) and LIST_LINE.match(text) is None and SIGN_LINE.search(text) is None
        if not is_first and is_alone and is_title_like and is_plain and re.search(r"[가-힣A-Za-z]", text):
            found.append(number)
        is_first = False
    return found


#----------------------------------------------------------------------
# 글에서 항목 찾기
# -in : text = 파서가 읽은 Markdown
# -out: (items:list[OutlineItem], notes:list[str]) (못 찾으면 [])
#----------------------------------------------------------------------
def find_items(text:str)->tuple[list, list]:
    lines = text[:MAX_TEXT_CHARS].split("\n")
    # 1) 제목 모양 → 번호 → 따로 선 줄 차례로
    for find in [_marked_lines, _numbered_lines, _plain_lines]:
        positions = find(lines)
        if len(positions) < MIN_ITEMS:
            continue
        rows:list = []
        for index, start in enumerate(positions):
            end = positions[index + 1] if index + 1 < len(positions) else len(lines)
            rows.append((bare_heading(lines[start]), _table_columns(lines[start + 1:end])))
        items, notes = clean_items(rows)
        if len(items) >= MIN_ITEMS:
            return items, notes

    # 2) '목적: …' 줄로 된 문서
    labels = [matched.group(1).strip() for matched in (LABEL_LINE.match(line.strip()) for line in lines) if matched is not None]
    if len(labels) >= MIN_ITEMS + 1:
        return clean_items([(label, []) for label in labels])
    return [], []


#----------------------------------------------------------------------
# 항목 이름 다듬기 => 옛 내용이 든 것 · 너무 긴 것 · 20개가 넘는 것을 빼고 알림
# -in : rows = [('1. 목적', ['날짜']), …]
#----------------------------------------------------------------------
def clean_items(rows:list)->tuple[list, list]:
    items:list = []; notes:list = []
    removed:int = 0
    for raw_name, columns in rows:
        name = " ".join(nfc(remove_hidden_characters(bare_heading(raw_name))).split()).rstrip(":：").strip()
        if name == "" or "{{" in name:
            continue
        if _is_own_content(name) or len(name) > MAX_HEADING_CHARS:
            removed += 1
            continue
        items.append(OutlineItem(name=name, columns=list(columns)))
    if removed > 0:
        notes.append(f'이름 · 금액 · 날짜가 들어 있거나 너무 긴 제목 {removed}개는 뺐습니다')
    if len(items) > MAX_HEADINGS:
        items = items[:MAX_HEADINGS]
        notes.append(f'항목이 많아 앞의 {MAX_HEADINGS}개만 가져왔습니다')
    doubled = [name for name, count in Counter(item.name for item in items).items() if count > 1]
    if len(doubled) > 0:
        notes.append(f'같은 이름의 항목이 있습니다. 하나를 고치거나 지워 주세요: {", ".join(doubled)}')
    return items, notes


# 모델이 낸 항목 가운데 문서에 글자 그대로 있는 것만 (빈칸 차이는 봐줌)
def keep_items_in_text(names:list, text:str)->list[str]:
    packed_text = re.sub(r"\s+", "", nfc(text))
    kept:list = []
    for name in names:
        packed = re.sub(r"\s+", "", nfc(name)) if isinstance(name, str) else ""
        if packed != "" and packed in packed_text and name.strip() not in kept:
            kept.append(name.strip())
    return kept


#######################################################################################################
# 네 가지 방법으로 받기
#######################################################################################################
# 직접 적은 글 → 구성 (줄마다 항목 하나). '일정 | 날짜 | 장소' 면 표 머리줄까지
def outline_from_text(text:str)->Outline:
    rows:list = []
    for line in text.split("\n"):
        parts = [part.strip() for part in line.strip().strip("|").split("|")]
        rows.append((parts[0], [part for part in parts[1:] if part != ""]))
    if len(rows) == 1 and "," in rows[0][0]:                    # '목적, 일정, 결과' 처럼 한 줄에 적은 것
        rows = [(name, []) for name in rows[0][0].split(",")]
    items, notes = clean_items(rows)
    if len(items) == 0:
        raise RecipeError("항목을 한 줄에 하나씩 적어 주세요 (예: 목적)")
    return Outline(source="text", items=items, notes=notes)


#----------------------------------------------------------------------
# 문서 파일 → 구성
# -in : parser = 문서 파서, path = 이미 허락된 파일, source = 'upload' · 'path' · 'registered' · 'mine'
# -option : ask_items = 코드로 못 찾았을 때 부르는 async 함수(문서 글) → ['목적', …] (None 이면 묻지 않음)
# -out: Outline (읽을 수 없거나 항목을 못 찾으면 RecipeError)
#----------------------------------------------------------------------
async def outline_from_file(parser, path:str, source:str, name:str="", ask_items=None)->Outline:
    extension = os.path.splitext(path)[1].lower()
    file_name = name if name != "" else nfc(os.path.basename(path))
    if extension not in TEMPLATE_EXTENSIONS:
        raise RecipeError(f'템플릿으로 쓸 수 없는 형식입니다: {extension or "확장자 없음"} (되는 형식: {" ".join(TEMPLATE_EXTENSIONS)})')
    # 1) 글 읽기
    try:
        if extension in TEXT_EXTENSIONS:
            with open(path, encoding="utf-8-sig") as f:
                text = f.read(MAX_TEXT_CHARS)
        else:
            parsed = await parser.read_text(path, timeout_sec=60, max_ocr_pages=0)
            text = parsed.text
    except UnicodeDecodeError:
        raise RecipeError("UTF-8 글이 아니라 읽을 수 없습니다") from None
    except PortError as e:
        raise RecipeError(f'문서를 읽지 못했습니다: {e.message}') from None
    except OSError as e:
        raise RecipeError(f'문서를 열 수 없습니다 ({e.strerror})') from None

    # 2) {{칸}} 이 있는 한글 · 워드 양식 => 파서가 머리말 · 글상자를 빠뜨릴 수 있어 양식 읽는 것으로도 봄
    if extension in TEMPLATE_KINDS:
        try:
            form = open_template(path)
            return Outline(source=source, kind="form", items=[OutlineItem(name=field_name, required=False) for field_name in form.fields],
                           notes=list(getattr(form, "notices", [])), name=file_name, form_path=path)
        except ContentError as e:
            if MARKER.search(text) is not None:                 # 칸은 있는데 못 쓰는 양식
                raise RecipeError(f'양식으로 쓸 수 없습니다: {e}') from None

    # 3) 항목 구성만
    items, notes = find_items(text)
    if len(items) == 0 and ask_items is not None and text.strip() != "":
        names = keep_items_in_text(names=await ask_items(text), text=text)
        items, notes = clean_items([(item_name, []) for item_name in names])
        if len(items) > 0:
            notes.insert(0, "문서에 제목 표시가 없어 AI 가 찾은 항목입니다. 맞는지 확인해 주세요")
    if len(items) < MIN_ITEMS:
        raise RecipeError("문서에서 항목을 찾지 못했습니다. [직접 적기]로 항목을 적어 주세요")
    marks = tuple(dict.fromkeys(fact_mark(fact) for fact in extract_facts(text[:MAX_TEXT_CHARS])))
    notes.append("항목 구성만 가져왔습니다. 문서에 있던 내용 · 글꼴 · 표 모양은 쓰지 않습니다")
    return Outline(source=source, items=items, notes=notes, name=file_name, marks=marks)


#----------------------------------------------------------------------
# [bong][2026-12-31] 파워포인트 양식 → 구성 (DA-009 US9) => 항목은 없고 디자인만. 어느 장을 쓸지는 layout 에
# -option : body = 사용자가 고른 본문 장 (default=0 → 알아서)
#----------------------------------------------------------------------
def outline_from_design(path:str, source:str, name:str, body:int=0)->Outline:
    from da_tool_document.pptx_design import open_design         # python-pptx 는 쓸 때만 불러옴
    try:
        design = open_design(path=path, body=body)
    except ContentError as e:
        raise RecipeError(f'파워포인트 양식으로 쓸 수 없습니다: {e}') from None
    layout = {"body": design.body, "bodies": design.bodies, "text": design.describe(), "kept_lines": design.kept_lines}
    return Outline(source=source, kind="design", name=name, form_path=path, layout=layout)


#----------------------------------------------------------------------
# 고를 수 있는 템플릿 목록
# -out: [{'id': 'registered:공문', 'name': '공문', 'kind': 'form'}, {'id': 'mine:주간보고', …}]
#----------------------------------------------------------------------
def list_templates(config:dict)->list[dict]:
    rows:list = []
    for name in config["tools"].get("create", {}).get("templates", {}):
        rows.append({"id": f'registered:{nfc(name.strip())}', "name": nfc(name.strip()), "kind": "form"})
    folder = maker_settings(config)["template_dir"]
    if os.path.isdir(folder):
        for entry in sorted(os.scandir(folder), key=lambda one: one.name):
            path = os.path.join(entry.path, MY_TEMPLATE_FILE)
            if entry.is_dir(follow_symlinks=False) and os.path.isfile(path):
                is_form = _my_form_path(entry.path) != ""
                rows.append({"id": f'mine:{nfc(entry.name)}', "name": nfc(entry.name), "kind": "form" if is_form else "outline"})
    return rows


# 내 템플릿 폴더의 양식 파일 ('' 이면 없음)
def _my_form_path(folder:str)->str:
    for extension in TEMPLATE_KINDS:
        path = os.path.join(folder, FORM_STEM + extension)
        if os.path.isfile(path) and not os.path.islink(path):
            return path
    return ""


# [bong][2027-01-01] 목록에 있는 템플릿의 양식 파일 ('' 이면 항목 구성뿐, DA-044 US13) -in : template_id = 'registered:공문' | 'mine:주간보고'
def named_form_path(config:dict, template_id:str)->str:
    source, _, name = template_id.partition(":")
    if source == "registered":
        for raw_name, setting in config["tools"].get("create", {}).get("templates", {}).items():
            if nfc(raw_name.strip()) == name:
                return os.path.expanduser(str(setting.get("file", "")).strip())
        return ""
    return _my_form_path(_my_folder(config=config, name=name))


# 목록에서 고른 것 열기 -in : template_id = 'registered:공문' | 'mine:주간보고'
async def open_named_template(config:dict, parser, template_id:str)->Outline:
    source, _, name = template_id.partition(":")
    if template_id not in [row["id"] for row in list_templates(config)]:
        raise RecipeError(f'템플릿이 없습니다: {name}')
    # 1) 설정에 등록된 양식
    if source == "registered":
        for raw_name, setting in config["tools"]["create"]["templates"].items():
            if nfc(raw_name.strip()) == name:
                outline = await outline_from_file(parser=parser, path=os.path.expanduser(str(setting.get("file", "")).strip()), source=source, name=name)
                for item in outline.items:
                    item.required = item.name in setting.get("required", [])
                return outline

    # 2) 내 템플릿
    folder = _my_folder(config=config, name=name)
    try:
        with open(os.path.join(folder, MY_TEMPLATE_FILE), encoding="utf-8") as f:
            data = yaml.safe_load(f)
        items = [OutlineItem(name=str(row["name"]), required=bool(row.get("required", True)), columns=[str(cell) for cell in row.get("columns", [])])
                 for row in data["items"]]
    except (OSError, yaml.YAMLError, KeyError, TypeError, AttributeError, ValueError):
        raise RecipeError(f'내 템플릿을 읽지 못했습니다: {name}') from None
    form_path = _my_form_path(folder)
    return Outline(source="mine", kind="form" if form_path != "" else "outline", items=items, name=name, form_path=form_path)


def _my_folder(config:dict, name:str)->str:
    return os.path.join(maker_settings(config)["template_dir"], check_recipe_name(name))


#----------------------------------------------------------------------
# 확인한 구성을 내 템플릿으로 저장 => 새 폴더로만 (덮어쓰지 않음) -out: 폴더 경로
#----------------------------------------------------------------------
def save_my_template(config:dict, name:str, outline:Outline)->str:
    folder = _my_folder(config=config, name=name)
    files = {MY_TEMPLATE_FILE: yaml.safe_dump({"version": 1, "items": outline.row()["items"]}, allow_unicode=True, sort_keys=False).encode("utf-8")}
    if outline.kind == "form":
        with open(outline.form_path, "rb") as f:
            files[FORM_STEM + outline.extension()] = f.read()
    write_new_folder(folder=folder, files=files)
    return folder


#----------------------------------------------------------------------
# 새 폴더에 파일들을 한꺼번에 쓰기 => 있으면 RecipeError. 하나라도 실패하면 이번에 만든 것만 되돌림
# -in : files = {'구성.yaml': b'…'}
#----------------------------------------------------------------------
def write_new_folder(folder:str, files:dict):
    written:list = []
    try:
        os.makedirs(os.path.dirname(folder), mode=0o700, exist_ok=True)
        os.mkdir(folder, mode=0o700)
    except FileExistsError:
        raise RecipeError(f'같은 이름이 있어 저장하지 않았습니다: {nfc(os.path.basename(folder))} — 다른 이름으로 저장하세요') from None
    except OSError as e:
        raise RecipeError(f'저장하지 못했습니다: {folder} ({e.strerror})') from None
    try:
        for file_name, data in files.items():
            path = os.path.join(folder, file_name)
            descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            written.append(path)
            with os.fdopen(descriptor, "wb") as f:
                f.write(data)
    except OSError as e:
        for path in written:
            os.remove(path)
        os.rmdir(folder)
        raise RecipeError(f'저장하지 못했습니다: {folder} ({e.strerror})') from None


#######################################################################################################
# 위치로 받기 => 문서 읽기가 허락된 폴더와 내 템플릿 폴더만
#######################################################################################################
def _finder(config:dict)->FileFinder:
    settings = maker_settings(config)
    roots, _ = resolve_read_roots(config["tools"].get("read", {}).get("read_roots", []), section="tools.read")
    roots = list(roots)
    if os.path.isdir(settings["template_dir"]):
        roots.append(settings["template_dir"])
    return FileFinder(read_roots=roots, extensions=TEMPLATE_EXTENSIONS, max_file_mb=settings["template_max_mb"])


#----------------------------------------------------------------------
# 적은 위치 → 파일 하나 (폴더면 그 안의 이름 목록)
# -in : path_text = '~/Documents/문서/지난보고서.docx' | '~/Documents/문서/양식'
# -out: (path:str, names:list) => 파일이면 names 가 [], 폴더면 path 는 폴더 (안 되면 RecipeError)
#----------------------------------------------------------------------
def locate_template(config:dict, path_text:str)->tuple[str, list[str]]:
    finder = _finder(config)
    folder = os.path.expanduser(path_text.strip().strip("'\""))
    if os.path.isabs(folder) and finder.is_allowed_folder(folder):
        return os.path.realpath(folder), list_folder(folder)
    located = finder.locate(path_text)
    if located.path:
        return located.path, []
    if len(located.candidates) > 1:
        raise RecipeError(f'이름이 같은 파일이 {len(located.candidates)}개입니다. 전체 경로를 적어 주세요')
    if "읽어도 되는 폴더가 아닙니다" in located.error:
        raise RecipeError("읽기가 허락된 폴더가 아니라 열지 않았습니다. 웹 화면에서는 [파일 올리기]로 넣고, 터미널에서는 허락된 폴더(read_roots)에 옮겨 주세요")
    raise RecipeError(located.error.split(" — ")[0])


# 폴더 안의 문서 이름 (하위 폴더 · 숨김 파일은 빼고 50개까지)
def list_folder(folder:str)->list[str]:
    names:list = []
    for entry in sorted(os.scandir(folder), key=lambda one: one.name):
        is_document = os.path.splitext(entry.name)[1].lower() in TEMPLATE_EXTENSIONS and not entry.name.startswith((".", "~$"))
        if is_document and entry.is_file(follow_symlinks=False):
            names.append(nfc(entry.name))
    return names[:MAX_FOLDER_NAMES]
