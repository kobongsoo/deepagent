#----------------------------------------------------------------------
# 붙인 파일의 표를 옮기다 틀린 글자 바로잡기 (DA-009 US13)
# - 작은 모델이 '고희(칠순)' 를 '고흐(칠순)' 로 옮기는 일이 되풀이되어, 저장하기 전에 원문의 표와 견줌
# - 원문 그 줄의 다른 칸(둘 이상)이 모두 똑같고, 한 칸만 글자 하나가 다를 때만 고침 => '상반기' 를 '하반기' 로 새로 쓴 줄은 건드리지 않음
# - 원문의 한 칸에 숫자가 둘인데('1,000,000 500,000') 하나만 옮겼으면 둘 다 적음
#
# 호출 예시
# text, fixes = fix_miscopied(text='| 경사 | 부모 고흐 | 1 | 300,000 |', source='| 경사 | 부모 고희 | 1 | 300,000 |')      # fixes = [('고흐', '고희')]
#----------------------------------------------------------------------
import re

from da_core import nfc

__all__ = ["fix_miscopied"]

MIN_CELL_CHARS = 4                            # 이보다 짧은 칸은 한 글자만 달라도 다른 말일 수 있음
MIN_SAME_CELLS = 2                            # 같은 줄에서 똑같아야 하는 다른 칸의 수
EMPTY_CELLS = ["", "-"]
GLOSS = re.compile(r"([가-힣]{2,})\(([가-힣]{2,})")          # '고희(칠순'
NUMBER = re.compile(r"\d[\d,.]*[%가-힣]{0,2}")


# 표의 줄들 → [['경사', '부모 고희', '1'], …]
def _table_rows(text:str)->list[list[str]]:
    rows:list = []
    for line in text.split("\n"):
        line = line.strip()
        if line.startswith("|") and line.count("|") >= 3:
            rows.append([cell.replace("**", "").strip() for cell in line.strip("|").split("|")])
    return rows


def _squeeze(text:str)->str:
    return re.sub(r"\s+", "", text)


# 두 칸이 한글 한 글자만 다르면 (틀린 낱말, 맞는 낱말), 아니면 None
def _wrong_word(cell:str, right:str)->tuple | None:
    shown, wanted = _squeeze(cell), _squeeze(right)
    if len(shown) != len(wanted) or len(shown) < MIN_CELL_CHARS:
        return None
    places = [index for index in range(len(shown)) if shown[index] != wanted[index]]
    if len(places) != 1 or re.fullmatch(r"[가-힣]{2}", shown[places[0]] + wanted[places[0]]) is None:
        return None
    # 다른 글자가 든 낱말 (띄어쓰기는 옮긴 글의 것)
    count = -1
    for word in re.finditer(r"\S+", cell):
        for index, character in enumerate(word.group()):
            count += 1
            if count == places[0]:
                old = word.group()
                new = old[:index] + wanted[places[0]] + old[index + 1:]
                start = index
                while start > 0 and re.match(r"[가-힣]", old[start - 1]):
                    start -= 1
                end = index + 1
                while end < len(old) and re.match(r"[가-힣]", old[end]):
                    end += 1
                return (old[start:end], new[start:end]) if end - start >= 2 else None
    return None


# 원문의 칸에 든 숫자 가운데 일부만 옮긴 줄 채우기 -out: (고친 글, [('자녀 사망 1,000,000', '1,000,000 / 500,000'), …])
def _fill_dropped_numbers(text:str, source_rows:list)->tuple[str, list]:
    fixes:list = []
    lines = text.split("\n")
    for number, line in enumerate(lines):
        rows = _table_rows(line)
        if len(rows) == 0:
            continue
        cells = {_squeeze(cell) for cell in rows[0]} - set(EMPTY_CELLS)
        for source_row in source_rows:
            for index, right in enumerate(source_row):
                amounts = right.split()
                has_many = len(amounts) >= 2 and all(NUMBER.fullmatch(one) is not None for one in amounts)
                kept = [cell for cell in rows[0] if cell in amounts] if has_many else []
                wanted = {_squeeze(one) for place, one in enumerate(source_row) if place != index} - set(EMPTY_CELLS)
                if len(kept) == 1 and len(wanted) >= MIN_SAME_CELLS and wanted <= cells:            # 금액이 같은 다른 줄을 건드리지 않게 나머지 칸이 모두 같아야 함
                    full = " / ".join(amounts)
                    lines[number] = re.sub(r"(\|\s*(?:\*\*)?)" + re.escape(kept[0]) + r"((?:\*\*)?\s*\|)", lambda match: match.group(1) + full + match.group(2), line, count=1)
                    fixes.append((kept[0], full))
    return "\n".join(lines), fixes


#----------------------------------------------------------------------
# -in : text = 저장할 글, source = 붙인 파일의 글
# -out: (고친 글, [(틀린 낱말, 원문의 낱말), …])
#----------------------------------------------------------------------
def fix_miscopied(text:str, source:str)->tuple[str, list]:
    text, source = nfc(text), nfc(source)
    source_rows = _table_rows(source)
    known = _squeeze(source)
    fixes:dict = {}
    for row in _table_rows(text):
        for column, cell in enumerate(row):
            if len(_squeeze(cell)) < MIN_CELL_CHARS or _squeeze(cell) in known:
                continue
            others = {_squeeze(one) for index, one in enumerate(row) if index != column} - set(EMPTY_CELLS)
            found = set()
            for source_row in source_rows:
                for index, right in enumerate(source_row):
                    wanted = {_squeeze(one) for number, one in enumerate(source_row) if number != index} - set(EMPTY_CELLS)
                    pair = _wrong_word(cell, right) if len(wanted) >= MIN_SAME_CELLS and wanted <= others else None
                    if pair is not None:
                        found.add(pair)
            if len(found) == 1:
                old, new = found.pop()
                if old not in known:                        # 원문에도 있는 낱말이면 일부러 쓴 것일 수 있음
                    fixes[old] = new
    # 표가 아닌 글 => '고흐(칠순)' 처럼 괄호 풀이가 원문과 같은 낱말만
    glosses = [(match.group(1), match.group(2)) for match in GLOSS.finditer(source)]
    for match in GLOSS.finditer(text):
        word, gloss = match.groups()
        rights = {name[-len(word):] for name, same_gloss in glosses if same_gloss == gloss and len(name) >= len(word)}
        if word in known or len(rights) != 1:
            continue
        [right] = rights
        if sum(one != two for one, two in zip(word, right)) == 1:
            fixes[word] = right
    for old, new in fixes.items():
        text = text.replace(old, new)
    text, filled = _fill_dropped_numbers(text=text, source_rows=source_rows)
    return text, list(fixes.items()) + filled
