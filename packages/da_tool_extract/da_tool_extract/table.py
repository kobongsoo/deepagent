#----------------------------------------------------------------------
# 추출 결과 → 화면에 보일 표 · 엑셀에 넣을 표 (DA-031)
# - 두 표는 같은 결과에서 바로 만든다. 모델이 다시 쓰지 않으므로 화면과 파일의 값이 같다
#----------------------------------------------------------------------
import re

from da_core import DocExtraction, ExtractionTable, FieldSchema, FieldValue

__all__ = ["screen_table", "sheet_markdown", "count_line", "field_names", "place_text"]

STATUS_NAMES = {"ok": "맞음", "check": "확인 필요", "missing": "찾지 못함"}
CHECK_MARK = "⚠"                                # 화면 표에서 확인이 필요한 값 앞에 붙임


# 표의 칸에 넣을 수 있는 글로 => '|' 와 줄바꿈이 표를 깨지 않게, '**' 가 굵게로 읽혀 사라지지 않게
def _cell(text:str)->str:
    one_line = re.sub(r"\s+", " ", text).strip()
    return one_line.replace("**", "∗∗").replace("|", "\\|")


# 칸 이름들 '계약금액 · 담당자'
def field_names(schema:FieldSchema)->str:
    return " · ".join(field.name for field in schema.fields)


# 근거 자리 -out: '3쪽 · 제2장 대금 > 제3조 (계약금액)' ('' 이면 알 수 없음)
def place_text(value:FieldValue)->str:
    parts:list = []
    if value.page_from is not None:
        page = f'{value.page_from}쪽'
        if value.page_to is not None and value.page_to != value.page_from:
            page = f'{value.page_from}~{value.page_to}쪽'
        parts.append(page)
    if len(value.path) > 0:
        parts.append(" > ".join(value.path))
    if len(parts) == 0 and value.chunk_no is not None:          # 쪽도 절도 모르는 문서 => 파싱 보기(deepagent parse)의 청크 번호
        parts.append(f'청크 {value.chunk_no}')
    return " · ".join(parts)


# 확인 칸 -out: '계약금액: 원문에서 찾지 못함 / 담당자: 값이 2개' (알릴 것이 없으면 '')
def _notes(doc:DocExtraction)->str:
    notes:list = []
    for value in doc.values:
        if value.note != "":
            notes.append(f'{value.field}: {value.note}')
    return " / ".join(notes + doc.warnings)


# 개수 한 줄 '문서 5건 · 맞음 12 · 확인 필요 2 · 찾지 못함 1'
def count_line(table:ExtractionTable)->str:
    counts = table.counts()
    line = f'문서 {len(table.docs)}건 · 맞음 {counts["ok"]} · 확인 필요 {counts["check"]} · 찾지 못함 {counts["missing"]}'
    if counts["failed"] > 0:
        line += f' · 읽기 실패 {counts["failed"]}건'
    return line


# 표 한 줄
def _row(cells:list[str])->str:
    return "| " + " | ".join(cells) + " |"


#----------------------------------------------------------------------
# 화면에 보일 글 => 값 표 + 근거 목록
# -out: text:str (Markdown)
#----------------------------------------------------------------------
def screen_table(table:ExtractionTable)->str:
    schema = table.field_schema
    title = f'칸 목록 "{schema.name}"' if schema.name != "" else "말씀하신 칸"
    lines = [f'**뽑은 표** — {title}: {field_names(schema)}', count_line(table), ""]
    # 1) 값 표
    lines.append(_row(["문서"] + [_cell(field.name) for field in schema.fields] + ["확인할 것"]))
    lines.append(_row(["---"] * (len(schema.fields) + 2)))
    for doc in table.docs:
        cells = [_cell(doc.title)]
        if doc.failed:
            cells += ["읽기 실패"] * len(schema.fields)
        for value in doc.values:
            if value.status == "missing":
                cells.append("(찾지 못함)")
            elif value.status == "check":
                cells.append(f'{CHECK_MARK} {_cell(value.value)}')
            else:
                cells.append(_cell(value.value))
        lines.append(_row(cells + [_cell(_notes(doc))]))

    # 2) 근거
    places:list = []
    for doc in table.docs:
        parts:list = []
        for value in doc.values:
            place = place_text(value)
            if value.status != "missing" and place != "":
                parts.append(f'{value.field}: {place}')
        if len(parts) > 0:
            places.append(_cell(f'- {doc.title} — {" / ".join(parts)}'))
    if len(places) > 0:
        lines += ["", "근거 자리:"] + places
    if table.counts()["check"] > 0:
        lines += ["", f'{CHECK_MARK} 표시는 원문에서 그대로 찾지 못한 값입니다. 문서를 열어 확인하세요.']
    return "\n".join(lines)


#----------------------------------------------------------------------
# 엑셀에 넣을 표 => 값은 화면 표와 같은 글, 상태 · 근거는 옆 열에 따로 (값 칸에 표시를 섞지 않음)
# -out: text:str (Markdown 표 하나)
#----------------------------------------------------------------------
def sheet_markdown(table:ExtractionTable)->str:
    schema = table.field_schema
    header = ["문서"] + [_cell(field.name) for field in schema.fields]
    for field in schema.fields:
        header += [f'{_cell(field.name)} 상태', f'{_cell(field.name)} 근거']
    header += ["확인할 것", "파일"]
    lines = [_row(header), _row(["---"] * len(header))]
    for doc in table.docs:
        values:list = []
        details:list = []
        if doc.failed:
            values = [""] * len(schema.fields)
            details = ["읽기 실패", ""] * len(schema.fields)
        for value in doc.values:
            values.append(_cell(value.value))
            details += [STATUS_NAMES[value.status], _cell(place_text(value))]
        lines.append(_row([_cell(doc.title)] + values + details + [_cell(_notes(doc)), _cell(doc.source)]))
    return "\n".join(lines) + "\n"
