#----------------------------------------------------------------------
# 개정판 · 방해 문서 만들기 (DA-042) — 정답을 먼저 정하고 문서를 그에 맞춤
# - 개정판 : 원본을 복사해 값 하나만 바꾸고, 더 늦은 시행일과 판 표시를 맨 앞에 넣음
#   => docx 는 글자 모양을 지키며 고치고, 다른 형식은 글을 옮겨 새 docx 로 만듦 (원본은 읽기만)
# - 방해 문서 : 같은 주제인데 값이 다른 짧은 검토 메모. 확정이 아니라고 적음
# - 모델을 쓰지 않음 => 같은 seed 면 늘 같은 문서
#----------------------------------------------------------------------
import os
import random
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from docx import Document      # pip install python-docx

from da_agent.korean_facts import Fact, extract_facts

from .facts import DocFact, SourceDoc
from .questions import write_value

__all__ = ["Variant", "pick_other_value", "later_date", "make_revision", "make_distractor", "docx_paragraphs"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
MONEY_RATIOS = [0.8, 0.9, 1.1, 1.2, 1.3]
DATE_SHIFTS = [30, 45, 60, 90, 120]
PERCENT_RATIOS = ["0.5", "0.8", "1.2", "1.5", "2"]
DATED_WORDS = ["시행", "개정", "제정", "작성", "체결", "계약일"]
DEFAULT_DATE = date(2026, 1, 1)             # 날짜가 하나도 없는 문서의 기준일


@dataclass
class Variant:
    name:str                                # 만든 파일 이름
    path:str
    value:str = ""                          # 방해 문서에 적은 값
    effective:str = ""                      # 개정판의 시행일 '2026. 6. 1.'


#----------------------------------------------------------------------
# 다른 값 고르기 => 문서 어디에도 없는 값
# -in : fact = 값이 금액 · 날짜 · 비율인 사실, used = 이미 쓰인 값들, rng = 정해진 seed 의 난수
# -out: 새 값 글 | None (고를 수 없음)
#----------------------------------------------------------------------
def pick_other_value(fact:DocFact, used:list[Fact], rng:random.Random)->str | None:
    known = fact.known
    choices:list = []
    if known.kind == "money":
        unit = 10000 if int(known.value[0]) >= 100000 else 1000 if int(known.value[0]) >= 10000 else 10
        for ratio in MONEY_RATIOS:
            choices.append((int(round(int(known.value[0]) * ratio / unit) * unit),))
    elif known.kind == "date" and known.value[0] is not None:
        try:
            before = date(*known.value)
        except ValueError:                              # 2월 30일처럼 없는 날
            return None
        for days in DATE_SHIFTS:
            after = before + timedelta(days=days)
            choices.append((after.year, after.month, after.day))
    elif known.kind == "percent":
        for ratio in PERCENT_RATIOS:
            value = Decimal(known.value[0]) * Decimal(ratio)
            if value <= 100:
                choices.append((value,))
    rng.shuffle(choices)
    used_values = [(one.kind, one.value) for one in used]
    for value in choices:
        is_new = (known.kind, value) not in used_values and value != known.value
        if is_new and value[0] > 0:
            return write_value(kind=known.kind, value=value, like=fact.value)
    return None


#----------------------------------------------------------------------
# 개정판의 시행일 => 원본에 적힌 어떤 시행 · 작성 날짜보다도 늦게
#----------------------------------------------------------------------
def later_date(doc:SourceDoc)->date:
    dated:list = []
    for paragraph in doc.paragraphs:
        if any(word in paragraph for word in DATED_WORDS):
            dated += [fact.value for fact in extract_facts(paragraph) if fact.kind == "date" and fact.value[0] is not None]
    latest = DEFAULT_DATE
    for value in dated:
        try:
            latest = max(latest, date(*value))
        except ValueError:
            continue
    return latest + timedelta(days=150)


# docx 의 모든 문단 (본문 → 표 안, 표 안의 표까지)
def docx_paragraphs(document)->list:
    paragraphs = list(document.paragraphs)
    tables = list(document.tables)
    while len(tables) > 0:
        table = tables.pop(0)
        seen_cells:set = set()
        for row in table.rows:
            for cell in row.cells:
                if id(cell._tc) in seen_cells:          # 합친 칸은 여러 번 나옴
                    continue
                seen_cells.add(id(cell._tc))
                paragraphs += cell.paragraphs
                tables += cell.tables
    return paragraphs


#----------------------------------------------------------------------
# 문단 하나에서 글을 바꿈 => 첫 글자가 든 조각(run)의 글자 모양을 따름
# -out: 바꿨는지
#----------------------------------------------------------------------
def _replace_in_paragraph(paragraph, before:str, after:str)->bool:
    whole = "".join(run.text for run in paragraph.runs)
    start = whole.find(before)
    if start < 0:
        return False
    end = start + len(before)
    position = 0
    is_written = False
    for run in paragraph.runs:
        run_start, run_end = position, position + len(run.text)
        position = run_end
        if run_end <= start or run_start >= end:
            continue
        head = run.text[:max(start - run_start, 0)]
        tail = run.text[max(end - run_start, 0):] if run_end > end else ""
        run.text = head + ("" if is_written else after) + tail
        is_written = True
    return True


# 글을 새 docx 로
def _write_docx(path:str, paragraphs:list[str]):
    document = Document()
    for paragraph in paragraphs:
        document.add_paragraph(paragraph)
    document.save(path)


#----------------------------------------------------------------------
# 개정판 만들기 => 문서 하나에 개정판 하나. 여러 값을 바꾸면 한 판에 함께 적음 (판이 여럿이면 어느 것이 맞는지 정해지지 않음)
# -in : doc = 원본, changes = [(바꿀 사실, 새 값)], folder = 만든 문서를 둘 폴더
# -out: Variant | None (docx 에서 값을 한 곳에서만 찾지 못함 => 부르는 쪽이 마지막 사실을 버림)
#----------------------------------------------------------------------
def make_revision(doc:SourceDoc, changes:list[tuple[DocFact, str]], folder:str)->Variant | None:
    effective_date = later_date(doc)
    effective = f'{effective_date.year}. {effective_date.month}. {effective_date.day}.'
    head = f'[개정판] 시행일 {effective} — 이전 판을 대신한다.'
    name = f'{doc.title}_개정.docx'
    path = os.path.join(folder, name)
    if not doc.path.lower().endswith(".docx"):
        paragraphs = list(doc.paragraphs)
        for fact, new_value in changes:
            paragraphs[fact.loc - 1] = paragraphs[fact.loc - 1].replace(fact.value, new_value, 1)
        _write_docx(path=path, paragraphs=[head] + paragraphs)
        return Variant(name=name, path=path, effective=effective)

    document = Document(doc.path)
    for fact, new_value in changes:
        replaced = [_replace_in_paragraph(paragraph=paragraph, before=fact.value, after=new_value) for paragraph in docx_paragraphs(document)]
        if sum(replaced) != 1:
            return None
    if len(document.paragraphs) > 0:
        document.paragraphs[0].insert_paragraph_before(head)
    else:
        document.add_paragraph(head)
    document.save(path)
    return Variant(name=name, path=path, effective=effective)


# 방해 문서 만들기 (확정이 아닌 다른 값이 적힌 메모)
def make_distractor(fact:DocFact, other_value:str, folder:str, number:int)->Variant:
    name = f'{fact.doc.title}_검토메모{number}.docx'
    path = os.path.join(folder, name)
    _write_docx(path=path, paragraphs=[
        f'{fact.doc.title} 관련 검토 메모', "(초안 · 확정 아님)",
        f"'{fact.subject}' 값으로 {other_value} 안이 나왔으나 정해진 것은 아니다.",
        "이 메모는 논의를 위해 적은 것이며, 확정된 내용은 원래 문서를 따른다."])
    return Variant(name=name, path=path, value=other_value)
