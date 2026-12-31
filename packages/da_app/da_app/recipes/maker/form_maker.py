#----------------------------------------------------------------------
# 비슷한 한글 · 워드 문서를 서식 그대로 쓰는 양식으로 바꾸기 (DA-044 US4)
# - 칸이 되는 것 : ① 항목 제목 아래의 본문 ② '작성자: 홍길동' 의 값 ③ '이름 | 값' 표의 값 칸
# - 나머지는 그대로 남는다 => 칸이 될 글과 남을 글을 모두 보이고, 사용자가 줄마다 바꿀 수 있다 (FR-046)
# - 확실하지 않으면 바꾸지 않는다 (본문 속 그림 · 줄 수가 달라지는 표 · 겹친 제목) => 항목 구성만 쓰라고 알림
# - 모델은 쓰지 않는다. 옛 글은 이 컴퓨터의 화면에만 보인다
#
# 호출 예시
# plan = plan_form(data=data, extension='.docx', names=['목적', '결과'])
# plan.rows()                                             # [{'number': 1, 'state': 'blank', 'name': '목적', 'text': '…'}, …]
# new_data, fields = make_form(plan=plan, picks={7: '작성일'})
#----------------------------------------------------------------------
import re
from dataclasses import dataclass, field

from da_agent.korean_facts import extract_facts
from da_core import nfc
from da_tool_document.form_source import FormSource
from da_tool_document.office_parts import ContentError

from ..store import RecipeError
from .criteria import MAX_HEADING_CHARS, bare_heading
from .template import PERSON_TITLE, SIGN_LINE

__all__ = ["FORM_SOURCES", "FormPlan", "make_form", "plan_form"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
FORM_SOURCES = [".docx", ".hwpx"]
MAX_ROWS = 300                                # 확인할 줄이 이보다 많으면 사람이 다 볼 수 없음
MAX_LABEL_CHARS = 15
LONG_LINE_CHARS = 25                          # 남는 줄이 이만큼 길면 옛 내용일 수 있다고 알림
LABEL = re.compile(r"^(\s*(?:[-*•○□■▪※]\s*|\d{1,2}[.)]\s*)?)([가-힣A-Za-z][가-힣A-Za-z ·/()]{0,14}?)(\s*[:：]\s*)(\S.*)$")
MORE_LABEL = re.compile(r"\s[가-힣A-Za-z ]{1,10}\s*[:：]\s*\S")
CLOSING = re.compile(r"^(?:끝\.?|이상\.?|-?\s*이\s*상\s*-?)$")
DATE_ONLY = re.compile(r"^[\s\d.\-/년월일()월화수목금토]+$")
GRID_HEADS = ["항목", "구분", "내역", "내용", "날짜", "일자", "일시", "번호", "순번", "품목", "품명", "이름", "성명", "비고", "금액", "수량", "단가"]
USE_OUTLINE = "서식까지 그대로 쓸 수 없습니다. 항목 구성만 쓰려면 [이 구성으로] 를 눌러 주세요"


# 화면의 줄 하나 = 함께 바뀌는 글
@dataclass
class FormRow:
    state:str                                 # 'heading' = 항목 제목 | 'blank' = 칸이 됨 | 'keep' = 그대로 남음
    text:str                                  # 보일 글 (칸이면 지워질 옛 글)
    paragraphs:list                           # 문단 번호들
    name:str = ""                             # 칸 이름
    start:int = 0                             # 첫 문단에서 칸이 될 글의 시작과 끝
    end:int = 0
    place:str = ""                            # '' = 본문, '표' · '머리말' · '글상자' …
    warning:str = ""                          # 남는 글을 살펴볼 까닭
    twins:list = field(default_factory=list)  # 같은 글상자가 두 벌로 저장된 문단 번호


@dataclass
class FormPlan:
    source:FormSource
    lines:list = field(default_factory=list)            # [FormRow, …]
    notes:list = field(default_factory=list)

    # 화면에 보일 모양 (number = picks 의 번호)
    def rows(self)->list[dict]:
        rows:list = []
        for number, line in enumerate(self.lines, start=1):
            row = {"number": number, "state": line.state, "text": line.text[:300], "name": line.name, "place": line.place, "warning": line.warning, "before": "", "after": ""}
            # 한 줄에서 일부만 칸이 되면 남는 앞뒤 글을 따로 ('작성자: ' · ' (인)')
            if line.state == "blank" and len(line.paragraphs) == 1:
                whole = self.source.paragraphs[line.paragraphs[0]].text
                row.update({"before": whole[:line.start].lstrip(), "text": whole[line.start:line.end][:300], "after": whole[line.end:].rstrip()})
            rows.append(row)
        return rows


# 앞뒤 빈칸을 뺀 글의 자리 -out: (시작, 끝)
def _span(text:str)->tuple[int, int]:
    return len(text) - len(text.lstrip()), len(text.rstrip())


# 그대로 남길 글에 옛 내용이 있을 만한 까닭 ('' 이면 없음)
def _why_warn(text:str)->str:
    if len(extract_facts(text)) > 0 or re.search(r"\d{4}|\d[\d,]{3,}", text) is not None:
        return "숫자나 날짜가 있습니다"
    if PERSON_TITLE.search(text) is not None:
        return "사람 이름 같은 글이 있습니다"
    if len(text) >= LONG_LINE_CHARS:
        return "긴 글입니다"
    return ""


#----------------------------------------------------------------------
# '작성자: 홍길동 (인)' 에서 값의 자리 => 서명란 표시는 남김
# -out: (name:str, start:int, end:int) | None (이름표 줄이 아니거나 한 줄에 여럿이면)
#----------------------------------------------------------------------
def _label_value(text:str)->tuple | None:
    matched = LABEL.match(text)
    if matched is None or MORE_LABEL.search(matched.group(4)) is not None:
        return None
    start, end = matched.start(4), len(text.rstrip())
    sign = SIGN_LINE.search(text, start)
    if sign is not None:
        end = len(text[:sign.start()].rstrip())
    if end <= start:
        return None
    return nfc(matched.group(2)).strip(), start, end


#######################################################################################################
# 표
#######################################################################################################
#----------------------------------------------------------------------
# 표 하나 → 줄들 -in : cells = {(줄, 칸): [문단 번호, …]}, in_section = 항목 아래의 표인지
# => '이름 | 값' 이 되풀이되는 표면 값 칸이 칸이 되고, 아니면 모두 남김 (항목 아래면 바꾸지 않음)
#----------------------------------------------------------------------
def _table_rows(source:FormSource, cells:dict, section:str)->list[FormRow]:
    texts:dict = {}
    for key, numbers in cells.items():
        texts[key] = "\n".join(source.paragraphs[number].text.strip() for number in numbers).strip()
    pairs = _label_pairs(texts)
    rows:list = []
    if len(pairs) == 0:
        filled = [text for text in texts.values() if text != ""]
        if section != "" and any(_why_warn(text) != "" for text in filled):
            raise ContentError(f"'{section}' 항목의 표는 줄 수가 문서마다 달라질 수 있어 칸을 정하지 못했습니다.")
        for key in sorted(cells):
            if texts[key] != "":
                rows.append(FormRow(state="keep", text=texts[key], paragraphs=cells[key], place="표", warning=_why_warn(texts[key])))
        return rows

    # 이름표는 남기고 값은 칸으로
    for label_key, value_key in pairs:
        rows.append(FormRow(state="keep", text=texts[label_key], paragraphs=cells[label_key], place="표"))
        if texts[value_key] == "":
            continue
        numbers = [number for number in cells[value_key] if source.paragraphs[number].text.strip() != ""]
        start, end = _span(source.paragraphs[numbers[0]].text)
        name = " ".join(texts[label_key].rstrip(":：").split())
        rows.append(FormRow(state="blank", text=texts[value_key], paragraphs=numbers, name=name, start=start, end=end, place="표"))
    return rows


# '이름 | 값' 짝 찾기 -out: [((줄, 칸), (줄, 칸)), …] (모든 줄이 그 모양일 때만)
def _label_pairs(texts:dict)->list:
    by_row:dict = {}
    for row, column in sorted(texts):
        by_row.setdefault(row, []).append((row, column))
    pairs:list = []
    for keys in by_row.values():
        if len(keys) % 2 != 0:
            return []
        for index in range(0, len(keys), 2):
            label = texts[keys[index]]
            is_label = 0 < len(label) <= MAX_LABEL_CHARS and "\n" not in label and _why_warn(label) == "" and re.search(r"[가-힣A-Za-z]", label) is not None
            if not is_label:
                return []
            pairs.append((keys[index], keys[index + 1]))
    # 첫 줄이 '항목 | 금액' 같은 머리줄이면 줄 수가 달라지는 표임
    first = [texts[key].replace(" ", "") for key in by_row[min(by_row)]]
    if len(by_row) > 1 and all(text in GRID_HEADS for text in first):
        return []
    return pairs


#######################################################################################################
# 칸 정하기
#######################################################################################################
# 문단들을 문서 차례의 덩어리로 -out: [('line', [번호]), ('table', {(줄, 칸): [번호]}), …]
def _blocks(source:FormSource)->list:
    blocks:list = []
    table_id:int = -1
    for number, paragraph in enumerate(source.paragraphs):
        if paragraph.depth == 0:
            blocks.append(("line", [number]))
            continue
        if paragraph.depth > 1:
            raise ContentError("표 안에 표가 들어 있습니다.")
        if paragraph.cell[0] != table_id:
            table_id = paragraph.cell[0]
            blocks.append(("table", {}))
        blocks[-1][1].setdefault(paragraph.cell[1:], []).append(number)
    return blocks


#----------------------------------------------------------------------
# 항목 제목의 문단 찾기 => 이름마다 본문에서 꼭 한 번
# -out: {문단 번호: 항목 이름}
#----------------------------------------------------------------------
def _find_headings(source:FormSource, names:list)->dict:
    found:dict = {}
    for name in names:
        places = [number for number, paragraph in enumerate(source.paragraphs)
                  if paragraph.depth == 0 and paragraph.place == "" and " ".join(nfc(bare_heading(paragraph.text)).split()).rstrip(":：").strip() == name]
        if len(places) > 1:
            raise ContentError(f"'{name}' 제목이 문서에 {len(places)}번 나옵니다.")
        if len(places) == 1:
            found[places[0]] = name
    return found


# 항목 하나의 본문 줄들 → 칸 하나 (글이 없으면 [])
def _section_rows(source:FormSource, name:str, numbers:list)->list[FormRow]:
    filled = [number for number in numbers if source.paragraphs[number].text.strip() != ""]
    # 글이 없는 그림도 옛 내용임
    for number in numbers:
        reason = source.paragraphs[number].blocker()
        if reason != "":
            raise ContentError(f"'{name}' 항목의 본문에 {reason} 이(가) 들어 있습니다.")
    if len(filled) == 0:
        return []
    start, end = _span(source.paragraphs[filled[0]].text)
    between = [number for number in numbers if filled[0] <= number <= filled[-1]]           # 사이의 빈 줄도 함께
    text = "\n".join(source.paragraphs[number].text.strip() for number in filled)
    return [FormRow(state="blank", text=text, paragraphs=between, name=name, start=start, end=end)]


# 항목 밖의 줄 하나 -out: FormRow | None (빈 줄)
def _outside_row(source:FormSource, number:int)->FormRow | None:
    paragraph = source.paragraphs[number]
    text = paragraph.text
    if text.strip() == "":
        return None
    label = _label_value(text) if paragraph.blocker() == "" else None
    if label is not None and len(label[0]) <= MAX_LABEL_CHARS:
        return FormRow(state="blank", text=text.strip(), paragraphs=[number], name=label[0], start=label[1], end=label[2], place=paragraph.place)
    if DATE_ONLY.match(text) is not None and len(extract_facts(text)) > 0 and paragraph.blocker() == "":
        start, end = _span(text)
        return FormRow(state="blank", text=text.strip(), paragraphs=[number], name="작성일", start=start, end=end, place=paragraph.place)
    return FormRow(state="keep", text=text.strip(), paragraphs=[number], place=paragraph.place, warning=_why_warn(text.strip()))


# 문서 끝의 날짜 · 서명 · '끝.' 은 마지막 항목의 본문이 아님 -out: 본문 줄 수
def _tail_start(source:FormSource, numbers:list)->int:
    count = len(numbers)
    while count > 0:
        text = source.paragraphs[numbers[count - 1]].text.strip()
        is_tail = text == "" or CLOSING.match(text) or DATE_ONLY.match(text) or (SIGN_LINE.search(text) and len(text) <= 40)
        if not is_tail:
            break
        count -= 1
    return count


#----------------------------------------------------------------------
# 문서 → 칸이 될 글과 남을 글
# -in : data = 파일 내용, extension = '.docx' · '.hwpx', names = 확인한 항목 이름들
# -out: FormPlan (확실히 정할 수 없으면 RecipeError)
#----------------------------------------------------------------------
def plan_form(data:bytes, extension:str, names:list)->FormPlan:
    try:
        source = FormSource(data=data, extension=extension)
        if source.has_marker():
            raise ContentError("이미 칸 표시가 있는 문서입니다.")
        lines = _plan_lines(source=source, names=names)
    except ContentError as e:
        raise RecipeError(f'{e} {USE_OUTLINE}') from None

    # 1) 이름이 겹치는 칸 => 글이 같으면 같은 칸, 다르면 번호를 붙임
    values:dict = {}
    for line in lines:
        if line.state != "blank":
            continue
        base, count = line.name[:MAX_HEADING_CHARS], 1
        value = line.text if line.place == "표" else _blank_text(source=source, line=line)
        line.name = base
        while line.name in values and values[line.name] != value:
            count += 1
            line.name = f'{base} {count}'
        values[line.name] = value
    if len(values) == 0:
        raise RecipeError(f'칸으로 바꿀 글을 찾지 못했습니다. {USE_OUTLINE}')
    if len(lines) > MAX_ROWS:
        raise RecipeError(f'확인할 줄이 {len(lines)}개라 너무 많습니다. {USE_OUTLINE}')

    # 2) 알릴 것
    missing = [name for name in names if name not in values and not any(line.state == "heading" and line.name == name for line in lines)]
    empty = [line.name for index, line in enumerate(lines) if line.state == "heading" and (index + 1 == len(lines) or lines[index + 1].state == "heading")]
    notes = ["남을 글에 옛 문서의 이름 · 날짜 · 주제가 있으면 그 줄을 눌러 칸으로 바꾸세요. 그대로 두면 새 문서에도 똑같이 나옵니다"]
    if len(missing) > 0:
        notes.append(f'제목을 찾지 못해 칸이 되지 않은 항목: {", ".join(missing)}')
    if len(empty) > 0:
        notes.append(f'아래에 글이 없어 칸이 되지 않은 항목: {", ".join(empty)}')
    return FormPlan(source=source, lines=lines, notes=notes)


# 칸으로 바뀔 옛 글
def _blank_text(source:FormSource, line:FormRow)->str:
    first = source.paragraphs[line.paragraphs[0]].text[line.start:line.end]
    return "\n".join([first] + [source.paragraphs[number].text.strip() for number in line.paragraphs[1:]])


def _plan_lines(source:FormSource, names:list)->list[FormRow]:
    headings = _find_headings(source=source, names=names)
    lines:list = []
    section, body = "", []                    # 지금 항목과 그 본문 문단들

    # 모아 둔 본문을 칸으로
    def close_section(is_last:bool):
        nonlocal body
        count = _tail_start(source=source, numbers=body) if is_last else len(body)
        lines.extend(_section_rows(source=source, name=section, numbers=body[:count]))
        for number in body[count:]:
            row = _outside_row(source=source, number=number)
            if row is not None:
                lines.append(row)
        body = []


    for kind, content in _blocks(source):
        # 1) 표
        if kind == "table":
            if section != "" and len(body) > 0:
                close_section(is_last=False)
            blocked = [source.paragraphs[number].blocker() for numbers in content.values() for number in numbers]
            if section != "" and any(reason != "" for reason in blocked):
                raise ContentError(f"'{section}' 항목의 표에 {next(reason for reason in blocked if reason)} 이(가) 들어 있습니다.")
            lines.extend(_table_rows(source=source, cells=content, section=section))

            continue
        number = content[0]
        paragraph = source.paragraphs[number]
        # 2) 항목 제목
        if number in headings:
            if section != "":
                close_section(is_last=False)
            section = headings[number]
            lines.append(FormRow(state="heading", text=paragraph.text.strip(), paragraphs=[number], name=section))
            continue
        # 3) 항목의 본문 (표를 품은 한글 문단은 표로만 봄)
        is_body = section != "" and paragraph.place == ""
        if is_body and "tbl" not in paragraph.tags:
            body.append(number)
            continue
        # 4) 그 밖의 줄 => 글상자는 워드가 두 벌로 저장하므로 하나로 보임
        row = _outside_row(source=source, number=number)
        twin = next((line for line in lines if row is not None and row.place == "글상자" and line.place == "글상자" and line.text == row.text), None)
        if twin is not None:
            twin.twins.append(number)
        elif row is not None:
            lines.append(row)
    if section != "":
        close_section(is_last=True)
    lines.sort(key=lambda line: line.paragraphs[0])                    # 문서에 놓인 차례로 (머리말 · 꼬리말은 맨 뒤)
    _check_split(lines=lines)
    return lines


# 한 항목의 본문이 표 앞뒤로 갈렸는지 => 같은 이름의 칸이 두 개면 어느 쪽에 무엇을 적을지 정할 수 없음
def _check_split(lines:list):
    section, seen = "", False
    for line in lines:
        if line.state == "heading":
            section, seen = line.name, False
        elif line.state == "blank" and line.place == "" and section != "" and line.name == section:
            if seen:
                raise ContentError(f"'{section}' 항목의 본문이 표 앞뒤로 나뉘어 있습니다.")
            seen = True


#######################################################################################################
# 바꾸기
#######################################################################################################
#----------------------------------------------------------------------
# 사용자가 확인한 대로 양식 만들기
# -in : picks = {줄 번호: 칸 이름} — 바꾼 줄만. 이름이 '' 이면 그대로 남김
# -out: (data:bytes, fields:list[str])
#----------------------------------------------------------------------
def make_form(plan:FormPlan, picks:dict)->tuple[bytes, list[str]]:
    blanks:list = []; removed:list = []; fields:list = []
    for number, line in enumerate(plan.lines, start=1):
        name, start, end = line.name if line.state == "blank" else "", line.start, line.end
        if number in picks:
            if line.state == "heading":
                raise RecipeError("항목 제목은 칸으로 바꿀 수 없습니다")
            name = " ".join(nfc(picks[number]).split())
            if name != "" and line.state == "keep":                 # 남을 줄을 통째로 칸으로
                filled = [one for one in line.paragraphs if plan.source.paragraphs[one].text.strip() != ""]
                line = FormRow(state="blank", text=line.text, paragraphs=filled, twins=line.twins)
                start, end = _span(plan.source.paragraphs[filled[0]].text)
        if name == "":
            continue
        if len(name) > MAX_HEADING_CHARS or re.search(r"[{}\n]", name) is not None:
            raise RecipeError(f'칸 이름은 {MAX_HEADING_CHARS}자까지이고 중괄호를 쓸 수 없습니다')
        for first in [line.paragraphs[0]] + line.twins:
            blanks.append((first, start, end, name))
        removed.extend(line.paragraphs[1:])
        if name not in fields:
            fields.append(name)
    if len(fields) == 0:
        raise RecipeError("칸이 하나도 없습니다")
    try:
        return plan.source.convert(blanks=blanks, removed=removed), fields
    except ContentError as e:
        raise RecipeError(f'{e} {USE_OUTLINE}') from None
