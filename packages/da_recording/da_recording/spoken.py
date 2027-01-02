#----------------------------------------------------------------------
# 말로 읽은 수를 숫자로 (DA-047) — '사천이백만 원' → '4,200만 원', '이월 십이일까지' → '2월 12일까지'
# - 왜 : 모델에 맡겼더니 '이백십오 켤레' 를 115, '이월 이십이일' 을 2월 12일로 바꿔 적었음 (2027-01-01 지어낸 회의 5개에서 3곳)
# - 뒤에 단위가 오고, 수로 읽는 법이 맞는 것만 바꿈. 헷갈리는 것('이월 점검', '이삼 명', '이 건')은 그대로 둠
#
# 호출 예시
# text = write_numbers('예산은 사천이백만 원으로')        # '예산은 4,200만 원으로'
#----------------------------------------------------------------------
import re

__all__ = ["write_numbers"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
DIGITS = {"일": 1, "이": 2, "삼": 3, "사": 4, "오": 5, "육": 6, "칠": 7, "팔": 8, "구": 9}
SMALL_UNITS = {"천": 1000, "백": 100, "십": 10}
MONTHS = {"일": 1, "이": 2, "삼": 3, "사": 4, "오": 5, "유": 6, "육": 6, "칠": 7, "팔": 8, "구": 9, "시": 10, "십": 10, "십일": 11, "십이": 12}
LETTERS = "일이삼사오육칠팔구십백천"
# 수 뒤에 오는 단위. '일' 은 마지막 글자가 단위가 되게 정규식이 알아서 물러남 ('이십일까지' = 20일, '이십일일까지' = 21일)
UNITS = "원|건|명|일|퍼센트|프로|켤레|대|개|개월|년|시간|분|번|회|차|주|장|권|부|쪽|호|층|평|미터|킬로|톤|점|위|배|곳|군데|인분|인|세"
DATE = re.compile(rf"(?<![가-힣])(십일|십이|[일이삼사오유육칠팔구시십])월\s?([{LETTERS}]{{1,4}})\s?일(?=$|[^가-힣일]|까지|부터|에|로|은|는|이|과|와|쯤|날|자|[월화수목금토일]요일)")
NUMBER = re.compile(rf"(?<![가-힣0-9])((?:[{LETTERS}]+억\s?)?(?:[{LETTERS}]+만|[{LETTERS}]+억|[{LETTERS}]*만\s?[{LETTERS}]+|[{LETTERS}]{{2,}}))(\s?)(?=(?:{UNITS}))")


# 만보다 작은 수 '사천이백' → 4200 (읽는 법이 틀리면 None)
def _small_value(text:str)->int | None:
    total, digit, last_unit = 0, 0, 10_000
    for letter in text:
        if letter in DIGITS:
            if digit != 0:                              # '이삼' 처럼 숫자가 이어짐
                return None
            digit = DIGITS[letter]
        else:
            unit = SMALL_UNITS[letter]
            if unit >= last_unit:                       # '십백' 처럼 거꾸로
                return None
            total += (digit if digit != 0 else 1) * unit
            digit, last_unit = 0, unit
    return total + digit


#----------------------------------------------------------------------
# 읽은 수 → 적는 모양 -in : '삼억 이천만' -out: '3억 2,000만' (수가 아니면 None)
#----------------------------------------------------------------------
def _written(text:str)->str | None:
    rest = re.sub(r"\s", "", text)
    parts:list = []
    for unit in ["억", "만"]:
        if unit in rest:
            head, rest = rest.split(unit, 1)
            value = 1 if head == "" else _small_value(head)
            if value is None or value == 0:
                return None
            parts.append(f'{value:,}{unit}')
    if rest != "":
        value = _small_value(rest)
        if value is None:
            return None
        parts.append(f'{value:,}')
    return " ".join(parts) if len(parts) > 0 else None


def _write_date(found:re.Match)->str:
    day = _small_value(found.group(2))
    if day is None or not 1 <= day <= 31:
        return found.group(0)
    return f'{MONTHS[found.group(1)]}월 {day}일'


def _write_number(found:re.Match)->str:
    written = _written(found.group(1))
    if written is None:
        return found.group(0)
    return written + found.group(2)


# 글 속의 읽은 수를 모두 숫자로
def write_numbers(text:str)->str:
    return NUMBER.sub(_write_number, DATE.sub(_write_date, text))
