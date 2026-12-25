#----------------------------------------------------------------------
# 상품 이름에서 용량 뽑기 (FR-008) — 모델의 셈을 믿지 않고 프로그램이 한다
# - 확실하지 않으면 None => '용량을 모름' 으로 빠지고, 사용자가 표에서 적을 수 있다
#
# 호출 예시
# find_amount('해담 부사 사과, 2.5kg x 2개')     # Amount(value=5000, base='g', text='2.5kg x 2개')
# find_amount('물티슈 100매, 10팩')              # Amount(value=1000, base='매', …)
# find_amount('사과 3kg/5kg 중 선택')            # None
#----------------------------------------------------------------------
import re

from .types import Amount

__all__ = ["find_amount", "unit_size", "unit_label"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
MEASURES = {"kg": (1000, "g"), "g": (1, "g"), "l": (1000, "ml"), "ml": (1, "ml"), "리터": (1000, "ml"), "킬로": (1000, "g")}
COUNTS = "개입|개|매입|매|롤|봉지|봉|팩|포기|포대|포|캔|병|입|박스|세트|알|구|장|정|캡슐|스틱|티백"
SAME_COUNTS = {"개입": "개", "입": "개", "매입": "매", "장": "매", "봉지": "봉", "포대": "포"}
NUMBER = r"\d+(?:\.\d+)?"
MEASURE = re.compile(rf"({NUMBER})\s*(kg|ml|리터|킬로|g|l)(?![a-z])(?!(?!내외|안팎|전후|이상)[가-힣])", re.IGNORECASE)
COUNT = re.compile(rf"(\d+)\s*({COUNTS})(?![가-힣])")
# 뒤에 이어지는 곱하기 : ' x 2개' · '×2' · ', 20개'. '20개 내외' 는 들어 있는 수를 알려 줄 뿐이라 곱하지 않음
AFTER = re.compile(rf"\s*(?:[x×*]\s*(\d+)\s*(?:{COUNTS})?|,\s*(\d+)\s*(?:{COUNTS}))(?![\d.]|\s*(?:kg|ml|g|l)\b|\s*(?:내외|전후|이상|안팎))", re.IGNORECASE)
BEFORE = re.compile(rf"(\d+)\s*(?:{COUNTS})?\s*[x×*]\s*$", re.IGNORECASE)      # 앞에 오는 곱하기 : '6개 x 500ml'
# 하나로 정할 수 없는 이름 : '1+1' · '2~3kg' · '3kg/5kg'
UNSURE = re.compile(rf"\d\s*\+\s*\d|\d\s*(?:kg|g|ml|l)?\s*[~∼-]\s*{NUMBER}\s*(?:kg|g|ml|l)(?![a-z])", re.IGNORECASE)
UNIT_SIZES = {"g": 100, "ml": 100, "매": 10}              # 견줄 때의 단위 (그 밖은 1개)


# 견줄 단위의 크기 -예 : 'g' → 100
def unit_size(base:str)->int:
    return UNIT_SIZES.get(base, 1)


# 화면에 보일 글 -예 : 'g' → '100g당'
def unit_label(base:str)->str:
    return f'{unit_size(base)}{base}당'


#----------------------------------------------------------------------
# 찾은 자리 뒤 · 앞의 곱하기를 모두 곱함
# -out: (float = 곱한 값, int = 시작 자리, int = 끝 자리)
#----------------------------------------------------------------------
def _multiply(name:str, value:float, start:int, end:int)->tuple[float, int, int]:
    while True:
        found = AFTER.match(name, end)
        if found is None:
            break
        value *= int(found.group(1) or found.group(2))
        end = found.end()
    found = BEFORE.search(name[:start])
    if found is not None:
        value *= int(found.group(1))
        start = found.start()
    return value, start, end


#----------------------------------------------------------------------
# 이름에서 용량 뽑기
# -in : name = '늘봄 생수, 500ml x 20개'
# -out: Amount | None = 없거나 하나로 정할 수 없음
#----------------------------------------------------------------------
def find_amount(name:str)->Amount | None:
    name = re.sub(r"(?<=\d),(?=\d{3}(?!\d))", "", name)   # '1,000ml' → '1000ml'
    if UNSURE.search(name) is not None:
        return None

    # 1) 무게 · 부피
    totals:list = []
    for found in MEASURE.finditer(name):
        times, base = MEASURES[found.group(2).lower()]
        value, start, end = _multiply(name=name, value=float(found.group(1)) * times, start=found.start(), end=found.end())
        totals.append(Amount(value=value, base=base, text=name[start:end].strip(" ,")))
    # 2) 무게 · 부피가 없을 때만 개수
    if len(totals) == 0:
        end_before = -1
        for found in COUNT.finditer(name):
            if found.start() < end_before:                # 앞 것의 곱하기에 이미 들어감
                continue
            value, start, end = _multiply(name=name, value=float(found.group(1)), start=found.start(), end=found.end())
            base = SAME_COUNTS.get(found.group(2), found.group(2))
            totals.append(Amount(value=value, base=base, text=name[start:end].strip(" ,")))
            end_before = end

    # 3) 여러 번 적혔으면 모두 같은 양일 때만 ('200g x 5개 (1kg)')
    if len(totals) == 0 or totals[0].value <= 0:
        return None
    for other in totals[1:]:
        if other.base != totals[0].base or abs(other.value - totals[0].value) > 0.01:
            return None
    return totals[0]
