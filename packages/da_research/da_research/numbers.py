#----------------------------------------------------------------------
# 요약의 숫자가 원문에 있는지 보기 (DA-051 FR-013)
# - '3만 5천' = 35,000, '1.5 billion' = 15억처럼 적는 법이 달라도 같은 값이면 통과
# - 단위가 바뀌면(3 → 3만) 걸린다. 어림하거나 센 숫자("3가지")도 원문에 없으면 걸린다
#--------------------------------------------------------------------------------
# 호출 예시
# missing_numbers('관중 3만 5천 명', source='35,000 fans')          # []
# missing_numbers('관중 4만 명', source='35,000 fans')              # ['4만']
#--------------------------------------------------------------------------------
import re
from decimal import Decimal

__all__ = ["missing_numbers"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
SMALL = {"십": 10, "백": 100, "천": 1000}
LARGE = {"만": 10 ** 4, "억": 10 ** 8, "조": 10 ** 12}
ENGLISH = {"thousand": 10 ** 3, "million": 10 ** 6, "billion": 10 ** 9, "trillion": 10 ** 12, "k": 10 ** 3, "m": 10 ** 6, "mn": 10 ** 6, "b": 10 ** 9, "bn": 10 ** 9, "tn": 10 ** 12}
NUMBER = r"\d+(?:,\d{3})*(?:\.\d+)?"
PART = re.compile(rf"({NUMBER})(?:\s?([십백천])?([만억조])|([십백천])|[\s-]?(thousand|million|billion|trillion|bn|mn|tn)\b|([kKmMbB])(?![A-Za-z]))?")
DATE = re.compile(r"(?<!\d)(\d{4})[.\-/]\s?(\d{1,2})[.\-/]\s?(\d{1,2})(?!\d)")
CLOCK = re.compile(r"(?<!\d)([01]?\d|2[0-3]):([0-5]\d)")
MONTHS = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"]
WORDS = {"zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "twenty": 20,
         "thirty": 30, "forty": 40, "fifty": 50, "hundred": 100, "first": 1, "second": 2, "third": 3, "fourth": 4, "fifth": 5, "sixth": 6, "seventh": 7, "eighth": 8, "ninth": 9,
         "tenth": 10, "twice": 2, "double": 2, "triple": 3, "한": 1, "두": 2, "세": 3, "네": 4, "다섯": 5, "여섯": 6, "일곱": 7, "여덟": 8, "아홉": 9, "열": 10, "첫": 1}
WORD = re.compile(r"[A-Za-z]+|(?<![가-힣])(?:한|두|세|네|다섯|여섯|일곱|여덟|아홉|열|첫)(?=\s?(?:가지|개|명|번|째|곳|배|달|차례|편|팀|경기|건|시|살|권|대|단계|종|쪽|골|점))")


# 숫자 하나 + 단위 → (원래 수, 값, 단위의 크기)
def _value(found:re.Match)->tuple[Decimal, Decimal, int]:
    raw = Decimal(found[1].replace(",", ""))
    scale = 1
    for group in [2, 4]:
        scale *= SMALL.get(found[group] or "", 1)
    scale *= LARGE.get(found[3] or "", 1)
    scale *= ENGLISH.get((found[5] or found[6] or "").lower(), 1)
    return raw, raw * scale, scale


#----------------------------------------------------------------------
# 글 속의 수들 => '1조 2000억' 처럼 이어진 것은 합친 값으로
# -out: [(적힌 모양, 합친 값, [부분의 값들])]
#----------------------------------------------------------------------
def _read(text:str)->list[tuple[str, Decimal, list]]:
    rows:list = []
    last_end, last_scale = -1, 0
    for found in PART.finditer(text):
        raw, value, scale = _value(found)
        gap = text[last_end:found.start()] if last_end >= 0 else "-"
        is_joined = last_scale >= 10 and gap in ["", " "] and value < last_scale        # 앞이 '만 · 천' 이고 뒤가 더 작을 때
        if is_joined:
            shown, total, parts = rows[-1]
            rows[-1] = (shown + gap + found[0], total + value, parts + [raw, value])
        else:
            rows.append((found[0], value, [raw, value]))
        last_end = found.end()
        last_scale = scale if found[3] or found[2] or found[4] else 0
    return rows


# 원문에 있다고 볼 수 있는 값 모두
def _known(source:str)->set:
    known:set = set()
    for _, total, parts in _read(source):
        known.add(total)
        known.update(parts)
    for found in DATE.finditer(source):         # '2027.1.2' 는 소수로 읽히므로 따로
        known.update(Decimal(part) for part in found.groups())
    for found in CLOCK.finditer(source):        # '15:00' 을 '오후 3시' 로 적는 것
        known.add(Decimal(int(found[1]) % 12 or 12))
    for found in WORD.finditer(source):
        word = found[0].lower()
        if word in WORDS:
            known.add(Decimal(WORDS[word]))
        if word[:3] in MONTHS and (len(word) == 3 or word in ["january", "february", "march", "april", "june", "july", "august", "september", "sept", "october", "november", "december"]):
            known.add(Decimal(MONTHS.index(word[:3]) + 1))
    return known


#----------------------------------------------------------------------
# 원문에 없는 수들 (적힌 모양 그대로)
#----------------------------------------------------------------------
def missing_numbers(text:str, source:str)->list[str]:
    known = _known(source)
    return [shown.strip() for shown, total, _ in _read(text) if total not in known]
