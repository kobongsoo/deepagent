#----------------------------------------------------------------------
# 뽑은 값 → 견줄 수 있는 값 (DA-035 FR-005) — 금액은 원 단위 정수, 날짜는 '2026-03-01', 기간은 시작 · 끝
# - 모델을 쓰지 않음. 금액 · 날짜를 읽는 규칙은 답의 값 검사(DA-022)와 같은 것을 조립기가 넣어 줌
# - 확실하지 않으면 None => 틀린 값으로 문서를 찾는 것보다 '확인하지 못함' 으로 알리는 편이 나음
#----------------------------------------------------------------------
#--------------------------------------------------------------------------------
# 호출 예시
# normalize(value='1억 2천만원', kind='money', facts=desk)                     # Normalized(number=120000000)
# normalize(value='2026. 1. 1. ~ 2027. 6. 30.', kind='period', facts=desk)     # Normalized(date_from='2026-01-01', date_to='2027-06-30')
#--------------------------------------------------------------------------------
import re
import unicodedata
from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

__all__ = ["Normalized", "has_other_unit", "tidy_money", "normalize", "normalize_money", "normalize_date", "normalize_period"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
WON_SIGN = re.compile(r"[₩￦\\]\s*(\d[\d,]*)(?!\s*[십백천만억]*\s*원)")            # '₩48,000,000' → '48,000,000원'
FOREIGN = re.compile(r"USD|EUR|JPY|CNY|RMB|GBP|[$€¥£]|달러|유로|위안|파운드|\d[\d,.십백천만억 ]*(?:엔|불)(?![가-힣])", re.IGNORECASE)
NEGATIVE = re.compile(r"[-−–△▲]\s*[₩￦]?\s*\d[\d,.]*\s*[십백천만억]*\s*원|\(\s*[-−△▲]")
# 딱 그 금액이 아닌 말 : '1억원 이내' · '약 1억원' · '월 500만원' · '1인당 5만원'
NOT_EXACT = re.compile(r"이상|이하|이내|미만|초과|한도|최대|최소|내외|정도|상당|단위|(?<![가-힣])(?:약|월|매월|연|매년|시간|건|매)\s*[\d일이삼사오육칠팔구십백천]|(?<![가-힣])일\s*\d|\d*\s*[인건개식]당|당\s*[\d₩]|[/／]\s*[월년일건인식개]")
# [bong][2026-12-29] '원' 없이 숫자만 적힌 금액 : '38,500,000' · '38500000' · '38499999.999999999'(엑셀 수식의 끝자리). 네 자리부터 => 수량 · 번호를 금액으로 읽지 않게
BARE_NUMBER = re.compile(r"(?P<whole>\d{1,3}(?:,\d{3})+|\d{4,})(?P<fraction>\.\d+)?")
MAX_ROUNDING = 0.01                             # 정수와 이만큼까지 다르면 엑셀 계산의 끝자리로 봄 (원)
# 문서의 금액이 원 단위가 아닐 수 있다는 표시 : '(단위: 천원)' · '금액(백만원)' · 외화. '단위 : EA' 같은 수량 단위는 걸리지 않음
OTHER_UNIT = re.compile(r"단\s*위[^\n]{0,8}?[천만억]\s*원|단\s*위\s*[:：]?\s*(?:천|만|십만|백만|천만|억|K)(?![가-힣A-Za-z])|[(\[]\s*(?:천|만|십만|백만|천만|억)\s*원\s*[)\]]"
                        r"|(?:천|만|억)\s*원\s*단\s*위(?!\s*(?:이하|미만)?\s*(?:에서|는|은)?\s*(?:절사|절삭|버림|반올림|올림))"
                        r"|(?<![A-Z])(?:USD|EUR|JPY|CNY|RMB|GBP)(?![A-Z])|[$€¥£]|달러|유로화|위안화|엔화", re.IGNORECASE)
SHORT_YEAR = re.compile(r"(?<![\d'’])\d{2}\s*[/-]\s*\d{1,2}\s*[/-]\s*\d{1,2}(?!\d)")       # '03/04/26' => 해가 앞인지 뒤인지 모름
PLAIN_DAY = re.compile(r"\d{8}")
# 연도를 줄여 쓴 끝 날짜 : '2026. 1. 1. ~ 12. 31.'
SHORT_END = re.compile(r"[~∼〜–—-]\s*(?P<month>\d{1,2})\s*(?:월|[.])\s*(?P<day>\d{1,2})\s*(?:일|[.])?\s*(?:까지)?\s*$|부터\s*(?P<month2>\d{1,2})\s*(?:월|[.])\s*(?P<day2>\d{1,2})\s*(?:일|[.])?\s*까지\s*$")
STARTS_ONLY = re.compile(r"부터|이후|[~∼〜]\s*$")                                 # '2026. 10. 1.부터 12개월' => 시작만 앎
ENDS_ONLY = re.compile(r"까지|^\s*[~∼〜]")


@dataclass(frozen=True)
class Normalized:
    number:int | None = None                    # 금액 (원)
    date_from:str | None = None                 # 날짜 · 기간의 시작 (날짜 칸이면 끝과 같음)
    date_to:str | None = None


#----------------------------------------------------------------------
# [bong][2026-12-29] 문서에 천원 단위나 외화 표시가 있는지 => 있으면 '원' 없는 숫자를 원으로 읽지 않음
# -in : texts = ['(단위: 천원)\n합계 48,000', …] -out: bool = True
#----------------------------------------------------------------------
def has_other_unit(texts:list[str])->bool:
    for text in texts:
        if OTHER_UNIT.search(unicodedata.normalize("NFKC", text)) is not None:
            return True
    return False


# [bong][2026-12-29] '원' 없는 숫자 → 정수 -in : text = '38499999.999999999' -out: number:int | None = 38500000 (정수로 볼 수 없으면 None)
def _bare_number(text:str)->int | None:
    match = BARE_NUMBER.fullmatch(text.strip())
    if match is None:
        return None
    number = Decimal(match["whole"].replace(",", "") + (match["fraction"] or ""))
    nearest = number.to_integral_value(rounding=ROUND_HALF_UP)
    if abs(number - nearest) > Decimal(str(MAX_ROUNDING)):
        return None
    return int(nearest)


# [bong][2026-12-29] 엑셀 끝자리가 붙은 금액을 사람이 읽는 모양으로 -in : '38499999.999999999' -out: '38,500,000' (다른 글은 그대로)
def tidy_money(value:str)->str:
    if "." not in value:
        return value
    number = _bare_number(unicodedata.normalize("NFKC", value))
    return value if number is None else f'{number:,}'


#----------------------------------------------------------------------
# 금액 -in : value = '금 일억이천만원정(₩120,000,000)' -out: number:int | None = 120000000
# -option : is_won = True 면 '원' 이 없는 수('120,000')도 원으로 읽음 (default=False). 문서에 다른 단위가 없을 때만 True (has_other_unit)
# => 금액이 하나로 정해질 때만. 외화 · 범위 · '이내' · '월 …' 은 None
#----------------------------------------------------------------------
def normalize_money(value:str, facts, is_won:bool=False)->int | None:
    text = unicodedata.normalize("NFKC", value)
    if is_won:                                  # [bong][2026-12-29] 견적서 표에는 '원' 이 거의 없음
        number = _bare_number(text)
        if number is not None:
            return number
    is_unclear = FOREIGN.search(text) is not None or NEGATIVE.search(text) is not None or NOT_EXACT.search(text) is not None
    if is_unclear:
        return None
    numbers:set = set()
    for fact in facts.value_facts(WON_SIGN.sub(r"\1원", text)):
        if fact.kind == "money":
            numbers.add(fact.value[0])
    if len(numbers) != 1:                       # 같은 금액을 두 번 적은 것(한글 + 숫자)은 하나로 셈
        return None
    return numbers.pop()


# 연 · 월 · 일 → '2026-03-01' (없는 날이면 None)
def _iso(year:int | None, month:int, day:int)->str | None:
    if year is None:
        return None
    try:
        return date(year, month, day).isoformat()
    except ValueError:                          # 2월 30일
        return None


#----------------------------------------------------------------------
# 글 속의 연월일을 적힌 차례로 -out: ['2026-01-01', '2026-12-31'] | None (없는 날 · 모호한 날이 하나라도 있으면)
#----------------------------------------------------------------------
def _full_dates(text:str, facts)->list[str] | None:
    if SHORT_YEAR.search(text) is not None:
        return None
    dates:list = []
    for fact in facts.value_facts(text):
        if fact.kind != "date" or fact.value[0] is None:
            continue
        iso = _iso(*fact.value)
        if iso is None:
            return None
        dates.append(iso)
    return dates


#----------------------------------------------------------------------
# 날짜 -in : value = '2026. 3. 1.' -out: '2026-03-01' | None (연도 없음 · 날짜 여럿 · 없는 날)
#----------------------------------------------------------------------
def normalize_date(value:str, facts)->str | None:
    text = unicodedata.normalize("NFKC", value).strip()
    if PLAIN_DAY.fullmatch(text) is not None:
        return _iso(int(text[:4]), int(text[4:6]), int(text[6:])) if 1900 <= int(text[:4]) < 2100 else None
    dates = _full_dates(text=text, facts=facts)
    if dates is None or len(set(dates)) != 1:
        return None
    return dates[0]


#----------------------------------------------------------------------
# 기간 -in : value = '2026. 1. 1. ~ 2027. 6. 30.'
# -out: (date_from, date_to). 한쪽만 알면 다른 쪽은 None. '12개월' 처럼 셈해야 하는 끝은 정하지 않음
#----------------------------------------------------------------------
def normalize_period(value:str, facts)->tuple[str | None, str | None]:
    text = unicodedata.normalize("NFKC", value).strip()
    dates = _full_dates(text=text, facts=facts)
    if dates is None or len(dates) not in [1, 2]:
        return None, None
    # 1) 시작 · 끝이 모두 연월일
    if len(dates) == 2:
        return (dates[0], dates[1]) if dates[0] <= dates[1] else (None, None)
    # 2) 끝의 연도를 줄여 씀 => 시작과 같은 해. 앞날이 되면 다음 해인지 알 수 없어 정하지 않음
    match = SHORT_END.search(text)
    if match is not None:
        end = _iso(int(dates[0][:4]), int(match["month"] or match["month2"]), int(match["day"] or match["day2"]))
        return (dates[0], end) if end is not None and end >= dates[0] else (None, None)
    # 3) 한쪽만 적힘
    is_start = STARTS_ONLY.search(text) is not None
    is_end = ENDS_ONLY.search(text) is not None
    if is_start and not is_end:
        return dates[0], None
    if is_end and not is_start:
        return None, dates[0]
    return None, None


#----------------------------------------------------------------------
# 칸 종류에 맞춰 바꾸기 (사람 · 글 칸은 조건으로 찾지 않으므로 늘 빈 값)
#----------------------------------------------------------------------
def normalize(value:str, kind:str, facts, is_won:bool=False)->Normalized:
    if kind == "money":
        return Normalized(number=normalize_money(value=value, facts=facts, is_won=is_won))
    if kind == "date":
        day = normalize_date(value=value, facts=facts)
        return Normalized(date_from=day, date_to=day)
    if kind == "period":
        date_from, date_to = normalize_period(value=value, facts=facts)
        return Normalized(date_from=date_from, date_to=date_to)
    return Normalized()
