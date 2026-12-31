#----------------------------------------------------------------------
# 빈 양식의 표 칸 · 고르기 칸 채우기 (DA-044 US9)
# - 빈 양식에는 표 하나에 자리가 수십 개 있다. 모델에게는 표를 칸 하나로 보이고, 쓴 표를 여기서 자리마다 나눈다
# - 고르기('☐집합 ☐온라인')는 고른 것의 네모만 ☑ 로 바꾼다
# - 비워 둔 자리는 양식에 있던 글('20  .  .  .' · '☐')로 되돌린다
# - 맞지 않는 줄 · 넘치는 줄은 조용히 버리지 않고 까닭을 돌려준다 (모델이 고쳐 다시 저장함)
#
# 호출 예시
# layout = FormLayout.load({'fields': ['후속 조치'], 'tables': {'후속 조치': {'columns': ['할 일', '담당'], 'rows': [{'label': '', 'cells': {'할 일': '표1-1-1'}}]}}}, markers=['표1-1-1'])
# layout.split(name='후속 조치', text='| 할 일 |\n|---|\n| 교재 보완 |')        # {'표1-1-1': '교재 보완'}
#----------------------------------------------------------------------
import re
from dataclasses import dataclass, field

from .md_blocks import BOLD, Table, parse_markdown
from .office_parts import ContentError

__all__ = ["FormLayout", "writable_columns"]

CHECKED = "☑"


# 견줄 때 쓰는 모양 -in : ' 할  일 ' · '**할일**' -out: '할일'
def _packed(text:str)->str:
    return re.sub(r"\s", "", BOLD.sub(r"\1", text)).lower()


# 채울 자리가 있는 열만 -in : table = {'columns': ['No', '할 일'], 'rows': […]} -out: ['할 일']
def writable_columns(table:dict)->list[str]:
    return [column for column in table["columns"] if any(column in row["cells"] for row in table["rows"])]


@dataclass
class FormLayout:
    fields:list = field(default_factory=list)            # 모델에 보일 칸 이름 (비었으면 양식의 칸 그대로)
    defaults:dict = field(default_factory=dict)          # 자리 → 비웠을 때의 글
    choices:dict = field(default_factory=dict)           # 칸 → {고를 말: 네모의 자리}
    tables:dict = field(default_factory=dict)            # 칸 → {'columns': […], 'rows': [{'label', 'cells': {열: 자리}}]}

    #------------------------------------------------------------------
    # -in : value = 양식 설정의 layout, markers = 양식에 있는 칸 표시들
    # -out: FormLayout (양식에 없는 자리를 가리키면 ContentError)
    #------------------------------------------------------------------
    @classmethod
    def load(cls, value:dict, markers:list)->"FormLayout":
        layout = cls(**value)
        used = [name for name in layout.fields if not layout.is_special(name)] + list(layout.defaults)
        used += [marker for options in layout.choices.values() for marker in options.values()]
        used += [marker for table in layout.tables.values() for row in table["rows"] for marker in row["cells"].values()]
        missing = [marker for marker in used if marker not in markers]
        if len(missing) > 0:
            raise ContentError(f'양식에 없는 자리입니다: {", ".join(missing[:5])}')
        return layout

    def is_special(self, name:str)->bool:
        return name in self.tables or name in self.choices

    # 칸 이름 뒤에 붙일 말
    def label(self, name:str)->str:
        if name in self.tables:
            return "(표)"
        return "(고르기)" if name in self.choices else ""

    # 칸 하나의 글 → 자리마다의 글 (적지 않았으면 {})
    def split(self, name:str, text:str)->dict:
        if text.strip() == "":
            return {}
        return self._split_table(name=name, text=text) if name in self.tables else self._split_choice(name=name, text=text)

    #------------------------------------------------------------------
    # -in : text = '집합' | '☑ 집합, 온라인' -out: {'고르기1-1': '☑', '고르기1-2': '☑'}
    #------------------------------------------------------------------
    def _split_choice(self, name:str, text:str)->dict:
        options = self.choices[name]
        by_packed = {_packed(option): marker for option, marker in options.items()}
        values:dict = {}
        for line in text.split("\n"):
            if "☐" in line and "☑" in line:                          # 양식 모양 그대로 적음 '☑집합 ☐온라인' => 고른 것만
                line = ",".join(re.findall(r"☑\s*([^☐☑]+)", line))
            line = re.sub(r"^\s*[-*•]\s+", "", line)
            pieces = [line] if _packed(line.replace("☑", "")) in by_packed else re.split(r"[,/、☑]", line)
            for piece in pieces:
                packed = _packed(piece.replace("☑", ""))
                if packed == "":
                    continue
                if packed not in by_packed:
                    raise ContentError(f"'{name}' 칸에는 {', '.join(options)} 가운데서만 쓸 수 있습니다: {piece.strip()} — 맞는 것이 없으면 '## {name}' 줄까지 빼세요.")
                values[by_packed[packed]] = CHECKED
        return values

    #------------------------------------------------------------------
    # -in : text = '| 할 일 | 담당 |\n|---|---|\n| 교재 보완 | 교육팀 |' -out: {'표1-1-2': '교재 보완', '표1-1-3': '교육팀'}
    #------------------------------------------------------------------
    def _split_table(self, name:str, text:str)->dict:
        table = self.tables[name]
        head_hint = " | ".join(writable_columns(table))
        blocks = parse_markdown(text=text)
        if len(blocks) != 1 or not isinstance(blocks[0], Table) or len(blocks[0].rows) < 2:
            raise ContentError(f"'{name}' 칸은 표 하나로 쓰세요. 머리줄: | {head_hint} |")

        # 1) 머리줄 맞추기
        by_packed = {_packed(column): column for column in table["columns"]}
        columns:list = []
        for title in blocks[0].rows[0]:
            if _packed(title) not in by_packed:
                raise ContentError(f"'{name}' 표에 없는 열입니다: {title} — 쓸 수 있는 열: {head_hint}")
            columns.append(by_packed[_packed(title)])

        # 2) 줄 맞추기 => 줄 이름이 있는 양식('부가세' · '합계')은 이름으로, 아니면 차례로
        by_label = {_packed(row["label"]): row for row in table["rows"] if row["label"] != ""}
        free_rows = [row for row in table["rows"] if row["label"] == ""]
        values:dict = {}
        for cells in blocks[0].rows[1:]:
            written = {column: BOLD.sub(r"\1", cell).strip() for column, cell in zip(columns, cells)}
            if all(value == "" for value in written.values()):
                continue
            first = _packed(written.get(table["columns"][0], ""))
            if first in by_label:
                row = by_label[first]
            elif len(free_rows) > 0:
                row = free_rows.pop(0)
            elif len(by_label) == len(table["rows"]):
                raise ContentError(f"'{name}' 표의 첫 칸({table['columns'][0]})은 {', '.join(row['label'] for row in table['rows'])} 가운데서 쓰세요.")
            else:
                raise ContentError(f"'{name}' 표는 {len(table['rows'])}줄까지 쓸 수 있습니다. 줄을 합치거나 줄이세요.")
            for column, value in written.items():
                if value != "" and column in row["cells"]:           # 번호 · 네모처럼 양식에 이미 있는 칸은 그대로 둠
                    values[row["cells"][column]] = value
        return values

    # 비운 자리는 원래 글로 -in : values = {'교육명': '보안 교육', '교육 일시': ''} -out: 모든 자리의 글
    def with_defaults(self, values:dict, markers:list)->dict:
        if len(self.fields) == 0:
            return values
        full:dict = {}
        for marker in markers:
            value = values.get(marker, "")
            full[marker] = value if value.strip() != "" else self.defaults.get(marker, "")
        return full
