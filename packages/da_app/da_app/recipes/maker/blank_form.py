#----------------------------------------------------------------------
# 빈 한글 · 워드 양식의 칸 찾기 (DA-044 US9)
# - 칸이 되는 것 : ① '이름 칸 | 빈칸' ② 머리줄 아래에 빈 줄이 있는 표(표 하나가 칸 하나) ③ 제목 아래의 큰 빈칸 ④ '작성자:      (인)'
#                 ⑤ '☐집합 ☐온라인' 같은 고르기 ⑥ '20  .  .  .' 처럼 자리만 있는 글
# - 결재 칸은 채우지 않는다. 채우지 않은 칸은 원래 모양으로 되돌아온다 (layout 의 defaults)
# - 빈 양식이 아니면(내용이 찬 문서) None => 부르는 쪽이 옛 글을 지우는 방법(form_maker)을 씀
# - 모델은 쓰지 않는다
#
# 호출 예시
# form = read_blank_form(data=data, extension='.hwpx')
# form.fields                                     # ['교육명', '교육 구분', '교육 내용', …]
# form.data                                       # {{칸}} 을 넣은 새 파일
# form.layout                                     # {'fields': […], 'defaults': {…}, 'choices': {…}, 'tables': {…}} (저장 도구가 씀)
#----------------------------------------------------------------------
import re
from dataclasses import dataclass, field

from da_agent.korean_facts import extract_facts
from da_core import nfc
from da_tool_document.form_source import FormSource
from da_tool_document.office_parts import ContentError

from .template import PERSON_TITLE

__all__ = ["BlankForm", "read_blank_form"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
MIN_FIELDS = 2                                # 이보다 적으면 빈 양식으로 보지 않음
MAX_FIELDS = 60                               # 이보다 많으면 모델이 다 채우지 못함
MAX_NAME_CHARS = 26                           # 칸 이름 길이 ('이름 12' 까지 30자 안에)
MAX_HEADING_CHARS = 30
HEADING_MARK = re.compile(r"^[\s▌■□○●◇◆▶※•\-]*(?:[①-⑳]|[ⅠⅡⅢⅣⅤⅥⅦⅧⅨⅩ][.)]?|\d{1,2}[.)]|[가-하][.)])?\s*")
CHECK_BOX = re.compile(r"[☐□]")
# 자리만 있는 글 => 숫자 0 · 연도 앞자리 · 단위 · 기호만 남는 것 ('20  .  .  .' · '일금 영원정' · '(₩ 0)' · '0 원')
EMPTY_WORDS = re.compile(r"일금|영원정|원정|년|월|일|시|분|원|명|건|개|부터|까지|%|\b20\b|\b0+\b")
EMPTY_BRACKETS = re.compile(r"\(\s{2,}\)")                         # '수량 확인 (   )'
ONLY_UNIT = re.compile(r"원|명|건|개|일|시|분|%|년월일|월일|일금원?정?|일금영원정|부터까지")
EMPTY_MARKS = re.compile(r"[\s.,:~\-/()\[\]₩\\_]+")
ONLY_DATE = re.compile(r"^\s*20\d\d\s*[-./년]\s*\d{1,2}\s*[-./월]\s*\d{1,2}\s*[일.]?\s*$")         # 양식 만든 날 => 작성일 자리
SENTENCE_END = re.compile(r"(?:다|[세어아예에지네까]요|시오)[.\s]*$|[.!?]$")
LABEL_LINE = re.compile(r"([가-힣A-Za-z][가-힣A-Za-z ·]{0,14})\s*[:：](?=\s*(?:$|\())")                      # '작성자 성명:        (인)' · '제목:'
WRITTEN_DATE = re.compile(r"^\s*(?:20)?\s*년\s*월\s*일\s*$")
SIGN_WORDS = re.compile(r"서명|날인|직인|\(\s*인\s*\)")
NUMBER_HEADS = ["번호", "순번", "no", "no."]


# 표의 칸 하나
@dataclass
class _Cell:
    row:int
    column:int
    width:int
    height:int
    style:str
    numbers:list                              # 문단 번호들
    text:str
    is_approval:bool = False                  # 결재 칸

    def is_free(self)->bool:                  # 채울 자리인지 (비었거나 자리만 있음)
        return self.text.strip() == "" or _is_empty_text(self.text) or ONLY_DATE.match(self.text) is not None

    def packed(self)->str:
        return re.sub(r"\s", "", self.text)


@dataclass
class BlankForm:
    data:bytes = b""
    fields:list = field(default_factory=list)
    layout:dict = field(default_factory=dict)


# 자리만 있는 글인지 -in : '20    .    .    .' · '일금 영원정' · ':   (경로: 모니터링)' -out: True
def _is_empty_text(text:str)->bool:
    if CHECK_BOX.search(text) is not None:                      # 고르기는 따로 다룸
        return False
    if text.strip().startswith((":", "(")) or EMPTY_BRACKETS.search(text) is not None:
        return True
    has_place = re.search(r"[\d.:~₩/]", text) is not None or ONLY_UNIT.fullmatch(re.sub(r"\s", "", text)) is not None      # '일시' · '건명' 은 이름임
    return has_place and EMPTY_MARKS.sub("", EMPTY_WORDS.sub("", text)) == ""


# 이름으로 쓸 수 있는 글인지 -in : '교육 일시' · '소속\n(부서·매장)'
def _is_label(text:str)->bool:
    packed = re.sub(r"\s", "", text)
    has_letter = re.search(r"[가-힣A-Za-z]", packed) is not None
    has_fact = len(extract_facts(text)) > 0 or PERSON_TITLE.search(text) is not None
    return has_letter and len(packed) <= MAX_NAME_CHARS and CHECK_BOX.search(text) is None and not has_fact


# 글 → 칸 이름 -in : '▌ 교육 내용' · '소속\n(부서·매장)' -out: '교육 내용' · '소속 (부서·매장)'
def _clean_name(text:str)->str:
    name = " ".join(nfc(HEADING_MARK.sub("", text, count=1)).replace("{", "").replace("}", "").split())
    if re.fullmatch(r"(?:\S )+\S", name) is not None:           # '건 의' 처럼 띄워 쓴 이름
        name = name.replace(" ", "")
    return name.rstrip(":：").strip()[:MAX_NAME_CHARS].strip()


#######################################################################################################
# 칸 찾기
#######################################################################################################
class _Finder:

    def __init__(self, source:FormSource):
        self.source = source
        self.names:list = []                                    # 보일 칸 이름 (문서 차례)
        self.blanks:list = []                                   # FormSource.convert 에 줄 것
        self.defaults:dict = {}
        self.choices:dict = {}
        self.tables:dict = {}
        self.kept:list = []
        self.removed:list = []
        self.free_count = 0                                     # 비어 있던 자리
        self.sentence_count = 0                                 # 표 밖의 문장 (많으면 계약서 같은 글)
        self.old_count = 0                                      # 옛 내용이 있던 자리
        self.heading = ""                                       # 지금 표 위의 제목
        self.heading_blank = -1                                 # 그 제목 아래의 빈 문단

    # 겹치지 않는 이름 -in : group = 묶음 이름 '받는 분' -out: '받는 분 상호' (또 나오면 '받는 분 상호 2')
    def _new_name(self, name:str, group:str="")->str:
        name = f'{group} {name}'.strip()[:MAX_NAME_CHARS]
        if name not in self.names:
            self.names.append(name)
            return name
        count = 2
        while f'{name} {count}' in self.names:
            count += 1
        self.names.append(f'{name} {count}')
        return self.names[-1]

    #------------------------------------------------------------------
    # 자리 하나를 칸으로 -in : cell_text = 그 자리의 글, marker = 칸 표시 이름
    # => 빈 문단이면 끼워 넣고, 자리만 있는 글이면 바꾸되 원래 글을 기억해 둠. 옛 내용이면 지움
    #------------------------------------------------------------------
    def _add_blank(self, numbers:list, marker:str)->bool:
        paragraphs = self.source.paragraphs
        if len(numbers) == 0 or any(paragraphs[number].blocker() != "" or "tbl" in paragraphs[number].tags for number in numbers):
            return False
        filled = [number for number in numbers if paragraphs[number].text.strip() != ""]
        if len(filled) == 0:
            first = numbers[0]
            length = len(paragraphs[first].text)
            self.blanks.append((first, 0, 0, marker) if "\n" in paragraphs[first].text or length == 0 else (first, 0, length, marker))
            if length > 0 and "\n" not in paragraphs[first].text:       # 모양을 잡으려고 둔 빈칸
                self.defaults[marker] = paragraphs[first].text
            self.free_count += 1
            return True
        text = "\n".join(paragraphs[number].text for number in filled)
        self.blanks.append((filled[0], 0, len(paragraphs[filled[0]].text), marker))
        self.removed.extend(filled[1:])
        if _is_empty_text(text) and "\n" not in text:
            self.defaults[marker] = text
        if _is_empty_text(text) or ONLY_DATE.match(text) is not None:
            self.free_count += 1
        else:
            self.old_count += 1
        return True

    def _add_field(self, label:str, numbers:list, group:str=""):
        name = _clean_name(label)
        if name == "":
            return
        if any("₩" in self.source.paragraphs[number].text for number in numbers):         # '일금 …원정' 옆의 '(₩ 0)'
            name = name[:MAX_NAME_CHARS - 4] + " (₩)"
        name = self._new_name(name=name, group=group)
        if not self._add_blank(numbers=numbers, marker=name):
            self.names.remove(name)

    # 고르기 칸 '☐집합    ☐온라인' => 네모만 바꾸고 글은 그대로 둠
    def _add_choice(self, label:str, numbers:list, group:str=""):
        found:list = []
        for number in numbers:
            text = self.source.paragraphs[number].text
            places = [matched.start() for matched in CHECK_BOX.finditer(text)]
            for index, place in enumerate(places):
                end = places[index + 1] if index + 1 < len(places) else len(text)
                option = " ".join(text[place + 1:end].split())
                if option != "":
                    found.append((number, place, text[place], option))
        name = _clean_name(label)
        if len(found) == 0 or name == "" or any(self.source.paragraphs[number].blocker() != "" for number in numbers):
            return
        name = self._new_name(name=name, group=group)
        options:dict = {}
        for number, place, box, option in found:
            marker = f'고르기{len(self.choices) + 1}-{len(options) + 1}'
            if option in options:
                continue
            options[option] = marker
            self.blanks.append((number, place, place + 1, marker))
            self.defaults[marker] = box
        self.choices[name] = options
        self.free_count += 1

    #######################################################################################################
    # 표
    #######################################################################################################
    def _read_cells(self, content:dict)->dict:
        rows:dict = {}
        for key, numbers in sorted(content.items()):
            place = self.source.cells.get(key)
            if place is None or place.is_hidden:
                continue
            text = "\n".join(self.source.paragraphs[number].text for number in numbers).strip("\n")
            rows.setdefault(key[1], []).append(_Cell(row=key[1], column=place.column, width=place.width, height=place.height, style=place.style, numbers=numbers, text=text))
        return rows

    # 결재 칸 표시 => '결재' 칸의 오른쪽과, 그 아래 도장 찍을 줄
    def _mark_approval(self, rows:dict)->bool:
        start = next((cell for cells in rows.values() for cell in cells if cell.packed() == "결재"), None)
        if start is None:
            return False
        first_row = next(row for row, cells in rows.items() if start in cells)
        last_row = first_row + max(start.height - 1, 0)
        if start.height == 1:                                   # 아래 줄이 비어 있는 동안 (두 줄까지)
            for row in [first_row + 1, first_row + 2]:
                below = [cell for cell in rows.get(row, []) if cell.column >= start.column]
                if len(below) == 0 or any(re.search(r"[가-힣A-Za-z]", cell.text) for cell in below):
                    break
                last_row = row
        for row in range(first_row, last_row + 1):
            for cell in rows.get(row, []):
                cell.is_approval = cell.column >= start.column
        return True

    # 머리줄 하나와 그 아래 빈 줄들인지 -out: 줄 번호들 (아니면 [])
    def _grid_rows(self, rows:dict, head_row:int)->list:
        head = rows[head_row]
        is_head = len(head) >= 2 and all(cell.text.strip() != "" and _is_label(cell.text) and SIGN_WORDS.search(cell.text) is None and cell.height == 1 and not cell.is_approval for cell in head)
        if not is_head:
            return []
        shape = [(cell.column, cell.width) for cell in head]
        found:list = []
        for row in sorted(row for row in rows if row > head_row):
            cells = rows[row]
            is_same = [(cell.column, cell.width) for cell in cells] == shape
            if not is_same or not any(cell.text.strip() == "" for cell in cells[1:]):
                break
            is_pairs = len(cells) % 2 == 0 and all(_is_label(cell.text) for cell in cells[0::2]) and all(cell.is_free() for cell in cells[1::2]) and len(cells) > 2
            if is_pairs:                                        # '상호 | (빈칸) | 상호 | (빈칸)'
                break
            found.append(row)
        return found

    def _add_grid(self, rows:dict, head_row:int, body_rows:list):
        head = rows[head_row]
        columns = [_clean_name(cell.text) for cell in head]
        if len(set(columns)) != len(columns) or "" in columns:
            return
        texts = [column for column in columns if column.lower() not in NUMBER_HEADS]
        name = self._take_heading() or "·".join(texts[:2])[:MAX_NAME_CHARS - 3] + " 목록"
        name = self._new_name(name=name)
        table_number = len(self.tables) + 1
        table_rows:list = []
        for row in body_rows:
            first = rows[row][0].text.strip()
            is_row_name = _is_label(first)
            markers:dict = {}
            for index, cell in enumerate(rows[row]):
                marker = f'표{table_number}-{len(table_rows) + 1}-{index + 1}'
                if cell.text.strip() == "" and self._add_blank(numbers=cell.numbers, marker=marker):
                    markers[columns[index]] = marker
            table_rows.append({"label": " ".join(first.split()) if is_row_name else "", "cells": markers})
        self.tables[name] = {"columns": columns, "rows": table_rows}

    # 표 위의 제목은 한 번만 씀
    def _take_heading(self)->str:
        heading, self.heading, self.heading_blank = self.heading, "", -1
        return _clean_name(heading)

    # 줄에서 '이름 | 빈칸' 짝 찾기
    def _add_pairs(self, rows:dict, row:int, has_approval:bool, groups:list):
        cells = [cell for cell in rows[row] if not cell.is_approval]
        styles = {cell.style for cells_in_row in rows.values() for cell in cells_in_row if not cell.is_approval and cell.text.strip() == ""}         # 값 칸의 바탕
        index:int = 0
        while index < len(cells):
            label = cells[index]
            index += 1
            is_tall_title = has_approval and label.height > 1
            if ONLY_DATE.match(label.text) is not None:         # 이름 없이 적힌 날짜 '2026-09-11 | 출장자 (서명)'
                self._add_field(label="작성일", numbers=label.numbers)
                continue
            if label.text.strip() == "" or not _is_label(label.text) or label.is_free() or is_tall_title:
                if label.text.strip() != "" and not _is_label(label.text):
                    self._keep(label.text)
                continue
            group = next((text for first, last, text in groups if first <= label.column < last), "")
            count = 0
            while index < len(cells):
                value = cells[index]
                is_choice = CHECK_BOX.search(value.text) is not None
                is_old = value.text.strip() != "" and not value.is_free() and not is_choice
                has_own_style = value.style in styles and label.style not in styles                # 이름 칸과 바탕이 다름
                if is_old and not has_own_style and _is_label(value.text):
                    break                                       # 다음 이름 칸
                if value.text.strip() == "" and count > 0:
                    break
                if is_choice:
                    self._add_choice(label=label.text, numbers=value.numbers, group=group)
                else:
                    self._add_field(label=label.text, numbers=value.numbers, group=group)
                count += 1
                index += 1

    def _keep(self, text:str):
        text = " ".join(text.split())
        has_fact = len(extract_facts(text)) > 0 or PERSON_TITLE.search(text) is not None or re.search(r"\d{4}", text) is not None
        if has_fact and SIGN_WORDS.search(text) is None:
            self.kept.append(text)

    def read_table(self, content:dict):
        rows = self._read_cells(content)
        self._read_rows(rows)
        self.heading, self.heading_blank = "", -1               # 표가 있는 제목은 아래의 빈 줄을 칸으로 쓰지 않음

    def _read_rows(self, rows:dict):
        cells = [cell for row in rows.values() for cell in row]
        has_approval = self._mark_approval(rows)
        # 1) 칸 하나짜리 표 => 위의 제목이 이름 (제목이 없으면 '본문')
        if len(cells) == 1:
            if cells[0].text.strip() == "":
                self._add_field(label=self._take_heading() or "본문", numbers=cells[0].numbers)
            else:
                self._keep(cells[0].text)
            return
        # 2) 줄마다
        groups:list = []                                        # 아래 줄들의 묶음 이름 '받는 분 | 공급자'
        used:set = set()
        for row in sorted(rows):
            if row in used:
                continue
            body_rows = self._grid_rows(rows=rows, head_row=row)
            if len(body_rows) > 0:
                self._add_grid(rows=rows, head_row=row, body_rows=body_rows)
                used.update(body_rows)
                groups = [(0, 1000, "표")]                      # 표 아래의 '합계' · '부가세' 는 위의 칸과 이름이 겹치지 않게
                continue
            is_group = len(rows[row]) >= 2 and all(cell.width > 1 and _is_label(cell.text) for cell in rows[row])
            if is_group:
                groups = [(cell.column, cell.column + cell.width, _clean_name(cell.text)) for cell in rows[row]]
                continue
            self._add_pairs(rows=rows, row=row, has_approval=has_approval, groups=groups)

    #######################################################################################################
    # 표 밖의 줄
    #######################################################################################################
    def read_line(self, number:int):
        paragraph = self.source.paragraphs[number]
        text = paragraph.text
        if "tbl" in paragraph.tags or paragraph.place != "":
            return
        if text.strip() == "":
            if self.heading != "" and self.heading_blank < 0:
                self.heading_blank = number
            return
        # 1) 제목 아래가 비어 있었음
        self.close_heading()
        # 2) '작성자 성명:         (인)' · '제목:'
        labels = list(LABEL_LINE.finditer(text))
        if len(labels) == 1 and paragraph.blocker() == "":
            name = self._new_name(_clean_name(labels[0].group(1)))
            place = labels[0].end()
            if place < len(text) and text[place] == " ":
                place += 1
            self.blanks.append((number, place, place, name))
            self.free_count += 1
            return
        # 3) '20   년   월   일'
        if (WRITTEN_DATE.match(text) is not None or ONLY_DATE.match(text) is not None) and paragraph.blocker() == "":
            self._add_field(label="작성일", numbers=[number])
            return
        # 4) 제목으로 보이는 짧은 줄
        is_heading = len(text.strip()) <= MAX_HEADING_CHARS and SENTENCE_END.search(text.strip()) is None and _is_label(HEADING_MARK.sub("", text, count=1))
        self.heading = text.strip() if is_heading else ""
        if not is_heading:
            self.sentence_count += 1
            self._keep(text)

    # 표 없이 빈 줄만 있는 제목 => 번호나 기호가 붙은 제목만 (문서 이름 아래의 빈 줄은 칸이 아님)
    def close_heading(self):
        is_numbered = self.heading != "" and HEADING_MARK.match(self.heading).group(0).strip() != ""
        if is_numbered and self.heading_blank >= 0:
            number = self.heading_blank
            self._add_field(label=self._take_heading(), numbers=[number])
        self.heading, self.heading_blank = "", -1


#----------------------------------------------------------------------
# 빈 양식 읽기
# -in : data = 파일 내용, extension = '.docx' · '.hwpx'
# -out: BlankForm | None (빈 양식이 아니거나 읽을 수 없음)
#----------------------------------------------------------------------
def read_blank_form(data:bytes, extension:str)->BlankForm | None:
    try:
        source = FormSource(data=data, extension=extension)
        if source.has_marker():
            return None
        finder = _Finder(source)
        # 1) 문서 차례로 줄과 표를 읽음 (표 안의 표는 건너뜀)
        tables:dict = {}
        for paragraph_number, paragraph in enumerate(source.paragraphs):
            if paragraph.depth == 1:
                tables.setdefault(paragraph.cell[0], {}).setdefault(paragraph.cell, []).append(paragraph_number)
        done:set = set()
        for number, paragraph in enumerate(source.paragraphs):
            if paragraph.depth == 0:
                finder.read_line(number)
            elif paragraph.depth == 1 and paragraph.place == "" and paragraph.cell[0] not in done:
                done.add(paragraph.cell[0])
                finder.read_table(tables[paragraph.cell[0]])
        finder.close_heading()

        # 2) 빈 양식인지 => 비어 있던 자리가 옛 내용이 있던 자리보다 많고, 그대로 남을 글에 이름 · 날짜 · 금액이 없어야 함
        is_blank = MIN_FIELDS <= len(finder.names) <= MAX_FIELDS and finder.free_count > finder.old_count and len(finder.kept) == 0
        is_blank = is_blank and finder.sentence_count <= len(finder.names) * 2
        if not is_blank:
            return None
        new_data = source.convert(blanks=finder.blanks, removed=finder.removed)
    except ContentError:
        return None
    layout = {"fields": finder.names, "defaults": finder.defaults, "choices": finder.choices, "tables": finder.tables}
    return BlankForm(data=new_data, fields=finder.names, layout=layout)
