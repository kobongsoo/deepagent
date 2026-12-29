#----------------------------------------------------------------------
# 저장한 값으로 문서 찾기 (DA-035) — 조건 글 읽기 · 조건에 맞는 문서 고르기 · 결과 표
# - 조건 글 : '계약금액 >= 100000000; 계약기간.끝 between 2027-01-01 2027-12-31' (; 은 모두 맞아야 함)
# - 볼 수 있는 문서인지 · 값이 낡았는지는 늘 지금의 문서 행으로 봄. 저장할 때의 권한을 믿지 않음
# - 문서마다 맞음 · 아님 · 모름 셋으로 봄 => 값이 없거나 정규화하지 못해 모르는 문서는 빼되 이름을 알림 (조용히 빠뜨리지 않게)
#----------------------------------------------------------------------
#--------------------------------------------------------------------------------
# 호출 예시
# finder = FieldFinder(store=store, facts=desk)
# found = await finder.find(filters='계약금액 >= 1억', groups=['all'])       # found.error != '' 이면 조건이 틀림
#--------------------------------------------------------------------------------
import re

from da_core import FieldFilter, FieldMatch, FieldRecord, FieldSearchResult, nfc

from .normalize import normalize_date, normalize_money
from .table import _cell, _row, place_text

__all__ = ["FieldFinder", "parse_filters", "match_table"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
CONDITION = re.compile(r"^(?P<name>.+?)\s*(?P<op>>=|<=|==|=|≥|≤|(?<=\s)between(?=\s))\s*(?P<value>.+)$", re.IGNORECASE)
OPS = {">=": "gte", "≥": "gte", "<=": "lte", "≤": "lte", "=": "eq", "==": "eq", "between": "between"}
OP_TEXTS = {"gte": "이상", "lte": "이하", "eq": "과 같음"}
SIDES = {"시작": "from", "끝": "to"}
SIDE_NAMES = {"from": "시작", "to": "끝"}
RANGE_SPLIT = re.compile(r"\s*(?:~|\band\b|,(?!\d{3}))\s*|\s+", re.IGNORECASE)
MAX_CONDITIONS = 10
MAX_NAMED = 10                                  # 이름을 보일 '확인하지 못한' 문서 수
HOW_TO = "조건은 '칸 >= 값', '칸 <= 값', '칸 between 값 값' 으로 쓰고 ; 로 잇습니다. 금액은 원 단위 숫자, 날짜는 2027-01-01, 기간 칸은 '계약기간.끝' 처럼 .시작 · .끝 을 붙입니다"


#----------------------------------------------------------------------
# 조건 글을 나눔 (칸 종류는 아직 모름)
# -out: (conditions:list[(이름, 쪽, 연산, [값 글])], error:str)
#----------------------------------------------------------------------
def _split_conditions(text:str)->tuple[list, str]:
    conditions:list = []
    for part in text.split(";"):
        part = nfc(part.strip())
        if part == "":
            continue
        match = CONDITION.match(part)
        if match is None or re.search(r"[<>!=≥≤]", match["name"] + match["value"]) is not None:
            return [], f'조건을 읽을 수 없습니다: {part} — {HOW_TO}'
        name, side = match["name"].strip(), ""
        head, dot, tail = name.rpartition(".")
        if dot != "" and tail.strip() in SIDES:
            name, side = head.strip(), SIDES[tail.strip()]
        op = OPS[match["op"].lower()]
        values = [match["value"].strip()]
        if op == "between":
            values = [value for value in RANGE_SPLIT.split(values[0]) if value != ""]
            if len(values) != 2:
                return [], f'between 뒤에는 값이 둘이어야 합니다: {part}'
        conditions.append((name, side, op, values))
    if len(conditions) == 0:
        return [], f'조건이 비어 있습니다 — {HOW_TO}'
    if len(conditions) > MAX_CONDITIONS:
        return [], f'조건이 너무 많습니다 (상한 {MAX_CONDITIONS}개)'
    return conditions, ""


# 조건의 값 글 → 견줄 값 -out: int | '2027-01-01' | None
def _read_value(text:str, kind:str, facts)->int | str | None:
    if kind == "money":
        digits = text.replace(",", "").replace("_", "")
        if digits.isascii() and digits.isdigit():
            return int(digits)
        return normalize_money(value=text if text.endswith("원") else f'{text}원', facts=facts)      # '1억'
    return normalize_date(value=text, facts=facts)


#----------------------------------------------------------------------
# 조건 글 → FieldFilter 목록
# -in : kinds = {'계약금액': {'money'}, '계약기간': {'period'}} (볼 수 있는 문서에 저장된 칸)
# -out: (filters, error)
#----------------------------------------------------------------------
def parse_filters(text:str, kinds:dict[str, set], facts)->tuple[list[FieldFilter], str]:
    conditions, error = _split_conditions(text)
    if error != "":
        return [], error
    filters:list = []
    for name, side, op, values in conditions:
        # 1) 칸 이름 · 종류
        if name not in kinds:
            return [], f'저장된 칸이 아닙니다: {name}. 저장된 칸: {", ".join(sorted(kinds))}'
        usable = kinds[name] & {"money", "date", "period"}
        if len(usable) == 0:
            return [], f'"{name}" 은 글자 칸이라 조건으로 찾을 수 없습니다 (금액 · 날짜 · 기간 칸만 됨)'
        if len(usable) > 1:
            return [], f'"{name}" 은 문서마다 칸 종류가 달라 조건으로 찾을 수 없습니다'
        kind = usable.pop()
        # 2) 종류에 맞는 조건인지
        if kind == "period" and side == "":
            return [], f'"{name}" 은 기간입니다. {name}.시작 이나 {name}.끝 으로 쓰세요'
        if kind != "period" and side != "":
            return [], f'"{name}" 은 기간이 아니라 .시작 · .끝 을 쓸 수 없습니다'
        if op == "eq" and kind != "money":
            return [], f'날짜 · 기간 칸에는 = 을 쓸 수 없습니다. between 으로 범위를 쓰세요: {name}'
        # 3) 값
        read = [_read_value(text=value, kind=kind, facts=facts) for value in values]
        if None in read:
            return [], f'값을 읽을 수 없습니다: {" ".join(values)} ({name}) — {HOW_TO}'
        if op == "between" and read[0] > read[1]:
            return [], f'범위의 앞이 뒤보다 큽니다: {" ".join(values)} ({name})'
        filters.append(FieldFilter(field=name, kind=kind, side=side, op=op, values=read))
    return filters, ""


#----------------------------------------------------------------------
# 문서 하나의 값들이 조건 하나에 맞는지 => 값이 여럿이면 하나라도 맞으면 맞음
# -out: True | False | None (값이 없거나 정규화하지 못해 모름)
#----------------------------------------------------------------------
def _is_match(filter:FieldFilter, records:list[FieldRecord])->bool | None:
    has_unknown = len(records) == 0
    for record in records:
        value = record.norm_num
        if filter.kind != "money":
            value = record.norm_from if filter.side == "from" else record.norm_to
        if value is None:
            has_unknown = True
            continue
        low = filter.values[0] if filter.op != "lte" else None
        high = {"gte": None, "between": filter.values[-1]}.get(filter.op, filter.values[0])
        if (low is None or value >= low) and (high is None or value <= high):
            return True
    return None if has_unknown else False


class FieldFinder:

    # -in : store = FieldIndex 포트, facts = value_facts 를 가진 것 (AppExtractDesk)
    def __init__(self, store, facts):
        self.store = store
        self.facts = facts

    #------------------------------------------------------------------
    # 지금 볼 수 있는 문서의 저장 값만 -out: ({doc_id: [FieldRecord]}, {doc_id: 문서 행})
    #------------------------------------------------------------------
    async def _visible(self, fields:list[str] | None, groups:list[str])->tuple[dict, dict]:
        records = await self.store.find_fields(fields=fields)
        documents = await self.store.field_documents(doc_ids=sorted({record.doc_id for record in records}))
        by_doc:dict = {}
        for record in records:
            document = documents.get(record.doc_id)
            if document is not None and set(document.get("acl_groups") or []) & set(groups):       # 검색과 같은 규칙 (그룹이 비면 아무에게도 안 보임)
                by_doc.setdefault(record.doc_id, []).append(record)
        return by_doc, documents

    #------------------------------------------------------------------
    # 조건에 맞는 문서 모두 (제목 순서). 저장소가 안 되면 PortError
    # -in : filters = '계약금액 >= 100000000', groups = ['all'] (설정에서만 옴)
    # -out: FieldSearchResult
    #------------------------------------------------------------------
    async def find(self, filters:str, groups:list[str])->FieldSearchResult:
        # 1) 저장된 칸과 종류 (볼 수 있는 문서의 것만 => 못 보는 문서의 칸 이름이 새지 않게)
        conditions, error = _split_conditions(filters)
        if error != "":
            return FieldSearchResult(error=error)
        wanted = sorted({condition[0] for condition in conditions})
        by_doc, documents = await self._visible(fields=wanted, groups=groups)
        kinds = _kinds(by_doc)
        if any(name not in kinds for name in wanted):           # 없는 칸 => 알려 줄 이름을 모두 읽음
            all_by_doc, _ = await self._visible(fields=None, groups=groups)
            if len(all_by_doc) == 0:
                return FieldSearchResult(error="색인에 저장된 값이 없습니다. extract_fields 로 뽑아 save_fields_to_index 로 먼저 저장해야 합니다")
            kinds = _kinds(all_by_doc)
        parsed, error = parse_filters(text=filters, kinds=kinds, facts=self.facts)
        if error != "":
            return FieldSearchResult(error=error)

        # 2) 문서마다 견줌
        result = FieldSearchResult(filters=parsed)
        for doc_id in sorted(by_doc, key=lambda doc_id: (documents[doc_id].get("title", ""), doc_id)):
            title = documents[doc_id].get("title", "")
            current = [record for record in by_doc[doc_id] if record.content_hash == documents[doc_id].get("content_hash")]
            if len(current) < len(by_doc[doc_id]):              # 저장한 뒤 문서가 바뀜 => 옛 값으로는 맞다 · 아니다를 말할 수 없음
                result.stale_titles.append(title)
                continue
            answers = [_is_match(filter=one, records=[record for record in current if record.field == one.field]) for one in parsed]
            if False in answers:
                continue
            if None in answers:
                result.unknown_titles.append(title)
                continue
            result.matches.append(FieldMatch(doc_id=doc_id, title=title, values=current))
        return result


# 칸 이름 → 종류들
def _kinds(by_doc:dict)->dict[str, set]:
    kinds:dict = {}
    for records in by_doc.values():
        for record in records:
            kinds.setdefault(record.field, set()).add(record.kind)
    return kinds


# 조건을 사람이 읽을 글로 -out: '계약금액 100,000,000원 이상'
def _filter_text(filter:FieldFilter)->str:
    name = filter.field + (f'.{SIDE_NAMES[filter.side]}' if filter.side != "" else "")
    values = [f'{value:,}원' if isinstance(value, int) else value for value in filter.values]
    if filter.op == "between":
        return f'{name} {values[0]} ~ {values[1]}'
    return f'{name} {values[0]} {OP_TEXTS[filter.op]}'


# 빼고 알릴 것 -out: ['문서가 바뀌어 …', …]
def left_out_notes(result:FieldSearchResult)->list[str]:
    notes:list = []
    if len(result.stale_titles) > 0:
        notes.append(f'문서가 바뀌어 값이 낡은 {len(result.stale_titles)}건은 뺐습니다. 다시 뽑아 저장하세요: {_names(result.stale_titles)}')
    if len(result.unknown_titles) > 0:
        notes.append(f'저장된 값이 없거나 숫자 · 날짜로 바꾸지 못해 조건에 맞는지 모르는 {len(result.unknown_titles)}건은 뺐습니다: {_names(result.unknown_titles)}')
    return notes


def _names(titles:list[str])->str:
    more = f' 외 {len(titles) - MAX_NAMED}건' if len(titles) > MAX_NAMED else ""
    return ", ".join(titles[:MAX_NAMED]) + more


#----------------------------------------------------------------------
# 결과 표 => 값은 저장된 원래 글 그대로 (모델이 다시 쓰지 않음)
# -in : limit = 표에 보일 문서 수
#----------------------------------------------------------------------
def match_table(result:FieldSearchResult, limit:int)->str:
    # 1) 머리 : 조건 · 건수
    names:list = []
    for one in result.filters:
        if one.field not in names:
            names.append(one.field)
    lines = [f'**조건으로 찾은 문서** — {" · ".join(_filter_text(one) for one in result.filters)}', f'문서 {len(result.matches)}건', ""]
    # 2) 문서마다 한 줄
    if len(result.matches) > 0:
        lines += [_row(["문서"] + [_cell(name) for name in names] + ["근거"]), _row(["---"] * (len(names) + 2))]
    for match in result.matches[:limit]:
        cells, places = [], []
        for name in names:
            records = [record for record in match.values if record.field == name]
            cells.append(_cell(" / ".join(record.value for record in records)))
            place = place_text(records[0])
            if place != "":
                places.append(f'{name}: {place}')
        lines.append(_row([f'{_cell(match.title)} [{match.doc_id}]'] + cells + [_cell(" / ".join(places))]))
    if len(result.matches) > limit:
        lines += ["", f'(알림: {len(result.matches)}건 가운데 앞의 {limit}건만 보였습니다)']
    # 3) 뺀 것 · 규칙
    has_many = any(sum(record.field == name for record in match.values) > 1 for match in result.matches for name in names)
    if has_many:
        lines += ["", "(값이 여러 개인 칸은 하나라도 조건에 맞으면 넣었습니다)"]
    for note in left_out_notes(result):
        lines += ["", f'(알림: {note})']
    return "\n".join(lines).rstrip()
