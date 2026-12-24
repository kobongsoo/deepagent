#----------------------------------------------------------------------
# 한국어 글에서 금액 · 날짜 · 퍼센트 뽑기 (DA-022)
# - 왜 : 답에 적힌 값이 인용한 근거에 정말 있는지 모델 없이 견주려고, 표기가 달라도 같은 값이면 같은 모양으로 맞춤
#   '100,000원' = '10만 원' = '십만원' → ('money', (100000,))
# - 답에서는 값이 분명한 것만 뽑고(extract_facts), 근거에서는 값일 수도 있는 것까지 넉넉히 모음(evidence_facts)
#   => 근거를 좁게 보면 맞는 답에 경고가 붙어, 경고 전체를 믿지 않게 됨
#----------------------------------------------------------------------

#--------------------------------------------------------------------------------
# 호출 예시
# from da_agent.korean_facts import extract_facts, evidence_facts, is_same_fact
# extract_facts('1박 12만원')                    # [Fact(kind='money', value=(120000,), text='12만원')]
# evidence_facts('(단위: 천원) | 서울 | 100 |')   # 100원이 아니라 100,000원도 후보에 듦
#--------------------------------------------------------------------------------
import re
import unicodedata
from dataclasses import dataclass
from decimal import Decimal

__all__ = ["Fact", "extract_facts", "evidence_facts", "is_same_fact"]


@dataclass(frozen=True)
class Fact:
    kind:str            # 'money' | 'date' | 'percent'
    value:tuple         # 금액 (120000,) · 날짜 (2026, 3, 1) — 연도가 없으면 (None, 3, 1) · 비율 (Decimal('3.5'),)
    text:str            # 글에 적힌 그대로 '12만원'


#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
DIGITS = {"일": 1, "이": 2, "삼": 3, "사": 4, "오": 5, "육": 6, "칠": 7, "팔": 8, "구": 9}
SMALL_UNITS = {"십": 10, "백": 100, "천": 1000}
BIG_UNITS = {"만": 10 ** 4, "억": 10 ** 8, "조": 10 ** 12}
MONEY_UNITS = {"원": 1, "천원": 10 ** 3, "만원": 10 ** 4, "십만원": 10 ** 5, "백만원": 10 ** 6, "천만원": 10 ** 7, "억원": 10 ** 8}

NUMBER = r"(?:\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?)"
# 만 아래 묶음 : '2천5백' · '1,200' · '이천오백' · '천' (비어 있을 수도 있음 => '만원' 의 앞)
PART = rf"(?:(?:(?:{NUMBER}|[일이삼사오육칠팔구])[ ]?)?[십백천][ ]?)*(?:{NUMBER}|[일이삼사오육칠팔구])?"
AMOUNT = rf"(?:{PART}[ ]?조[ ]?)?(?:{PART}[ ]?억[ ]?)?(?:{PART}[ ]?만[ ]?)?{PART}"
# 시작 자리 : 숫자는 다른 수의 가운데가 아닌 곳, 한글 수는 낱말의 가운데가 아닌 곳 ('회사원' · '수백만원' 을 빼려고, '일금' 뒤는 됨)
START = r"(?:(?<!\d)(?<!\d[.,])(?=\d)|(?<![가-힣\d])(?<!\d[ ,.])(?=[일이삼사오육칠팔구십백천만억])|(?<=일금)(?=[일이삼사오육칠팔구십백천]))"
RANGE = r"[ ]?(?:[~∼〜–—-]|에서|내지)[ ]?"
# '원' 뒤에 이어지면 돈이 아닌 낱말 ('원칙' · '원본' …)
WON = r"[ ]?원(?!칙|본|안|장|고|문|서|리|소|격|료|점|천|자|예|주)"
MONEY = re.compile(rf"{START}(?:(?P<low>{AMOUNT}){RANGE})?(?P<high>{AMOUNT}){WON}")

DATE_FULL = re.compile(r"(?<![\d.\-/제])(?P<year>\d{4}|\d{2})[ ]?(?:년|[.\-/])[ ]?(?P<month>\d{1,2})[ ]?(?:월|[.\-/])[ ]?(?P<day>\d{1,2})(?!\d|[.\-/]\d|[ ]?호)(?:[ ]?일)?")
DATE_SHORT = re.compile(r"(?<!\d)(?P<month>\d{1,2})[ ]?월[ ]?(?P<day>\d{1,2})[ ]?일")
PERCENT = re.compile(rf"(?<!\d)(?<!\d[.,])(?:(?P<low>{NUMBER}){RANGE})?(?P<high>{NUMBER})[ ]?(?:%|퍼센트|프로(?![가-힣]))")
PERCENT_OF = re.compile(rf"(?<!\d)(?<!\d[.,])(?P<whole>100|1,?000|10,?000|백|천|만)[ ]?분의[ ]?(?P<part>{NUMBER})")
PERCENT_TENTH = re.compile(r"(?<!\d)(?<!\d\.)(?P<tenth>\d)[ ]?할(?!인|당|부|증|지|애|것|수)")
WHOLE = {"백": 100, "천": 1000, "만": 10000}

# 값이 아닌 번호들 => 뽑기 전에 빈칸으로 지움 ('제3조 5만원' 이 '3조 5만원' 이 되지 않게)
ARTICLE = re.compile(r"제[ ]?\d+[ ]?(?:조|항|호|장|절|관|편|차)(?:의[ ]?\d+)?|\d+[ ]?조(?:의[ ]?\d+)?(?=[ ]?(?:제?[ ]?\d+[ ]?항|\())|제[ ]?\d+(?=[ ]?원)")
SPLIT_UNIT = re.compile(r"(?<=[십백천만억])[ ]?\n+[ ]?(?=[십백천만억]*[ ]?원)")
UNIT_HEADER = re.compile(r"[(（\[]?[ ]?단위[ ]?[:：]?[ ]?(?P<unit>[십백천만억]*원|%)[^)\]\n]{0,10}[)）\]]?")
UNIT_COLUMN = re.compile(r"\([ ]?(?P<unit>[십백천만억]*원|%)(?:[ ]?/[^)\n]{0,10})?[ ]?\)")
BARE_NUMBER = re.compile(rf"(?<!\d)(?<!\d[.,]){NUMBER}(?!\d)")
BARE_MAN = re.compile(rf"(?<!\d)(?<!\d[.,])(?P<number>{NUMBER})[ ]?만(?![가-힣])")
# 앞에 연도가 있으면 연월일이라 빼놓음 (연도가 다른 날짜까지 맞다고 하지 않게)
BARE_DATE = re.compile(r"(?<!\d)(?<!\d[.,/])(?<!\d[.,/] )(?P<month>\d{1,2})[ ]?[./][ ]?(?P<day>\d{1,2})(?=\.|[ ]?[(~]|[ ]?부터|[ ]?까지)")
BARE_DAY = re.compile(r"(?<!\d)(?P<year>\d{4})(?P<month>\d{2})(?P<day>\d{2})(?!\d)")


# 전각 숫자 · 기호를 반각으로. '①' 은 숫자로 바꾸지 않음
FULL_WIDTH = {code: code - 0xFEE0 for code in range(0xFF01, 0xFF5F)}


def _clean(text:str)->str:
    joined = unicodedata.normalize("NFC", text)                 # 맥 파일의 풀어쓴 한글
    joined = joined.translate(FULL_WIDTH).replace("\u00a0", " ").replace("*", "")      # '**12만**원'
    joined = re.sub(r"[ \t]{2,}", " ", joined)                  # PDF 에서 온 '천  만원'
    joined = SPLIT_UNIT.sub("", joined)                         # PDF 에서 줄이 갈린 '천 (줄바꿈) 만원'
    return ARTICLE.sub(lambda match: " " * len(match.group()) if "원" not in match.group() else match.group(), joined)


# 글로 적힌 수 → Decimal ('1,200' → 1200)
def _number(text:str)->Decimal:
    return Decimal(text.replace(",", ""))


#----------------------------------------------------------------------
# 금액 글 → 수 -in : text = '1억 2,000만' | '이천만' | '100천' -out: value:Decimal (0 이면 금액이 아님)
#----------------------------------------------------------------------
def _amount(text:str)->Decimal:
    total, group, current = Decimal(0), Decimal(0), None        # 전체 · 만 아래 묶음 · 방금 읽은 수
    for token in re.findall(rf"{NUMBER}|[가-힣]", text):
        if token in DIGITS:
            current = Decimal(DIGITS[token])
        elif token in SMALL_UNITS:
            group += (Decimal(1) if current is None else current) * SMALL_UNITS[token]
            current = None
        elif token in BIG_UNITS:
            group += Decimal(0) if current is None else current
            total += (Decimal(1) if group == 0 else group) * BIG_UNITS[token]
            group, current = Decimal(0), None
        else:
            current = _number(token)
    return total + group + (Decimal(0) if current is None else current)


# 돈으로 볼 글인지 => 숫자가 있거나 십 · 백 · 천 · 만이 있어야 함 ('사원' · '조원' · '억원' 을 빼려고)
def _is_amount_text(text:str)->bool:
    return re.search(r"[\d십백천만]", text) is not None


# 금액 뽑기
def _money(text:str)->list[Fact]:
    facts:list = []
    for match in MONEY.finditer(text):
        high_text, low_text = match["high"], match["low"] or ""
        if not _is_amount_text(high_text):
            continue
        # 범위의 앞 값 : '5만~7만원' · '5~7만원' (단위가 뒤에만 있으면 뒤의 단위를 씀)
        if _is_amount_text(low_text):
            low = _amount(low_text)
            last_unit = re.search(r"[십백천만억]+[ ]?$", high_text)
            has_own_unit = re.search(r"[십백천만억,]", low_text) is not None
            if last_unit is not None and not has_own_unit:
                low = low * _amount(last_unit.group().strip())
            facts.append(Fact(kind="money", value=(int(low),), text=f'{low_text.strip()}'))
        high = _amount(high_text)
        if high > 0:
            facts.append(Fact(kind="money", value=(int(high),), text=text[match.start("high"):match.end()].strip()))
    return facts


# 날짜 하나 만들기 → 달 · 날이 있을 수 없는 값이면 None
def _date(year:str | None, month:str, day:str, text:str)->Fact | None:
    is_valid = 1 <= int(month) <= 12 and 1 <= int(day) <= 31
    if not is_valid:
        return None
    full_year = None
    if year is not None:
        full_year = int(year)
        if len(year) == 2:                                      # '26.3.1.' → 2026, '98.3.1.' → 1998
            full_year += 2000 if full_year < 70 else 1900
        if not 1900 <= full_year < 2100:
            return None
    return Fact(kind="date", value=(full_year, int(month), int(day)), text=text.strip())


# 날짜 뽑기 => 연월일을 먼저 찾고, 그 자리를 지운 뒤 월일을 찾음 (한 날짜를 두 번 세지 않게)
def _dates(text:str)->list[Fact]:
    facts:list = []
    left = text
    for match in DATE_FULL.finditer(text):
        fact = _date(year=match["year"], month=match["month"], day=match["day"], text=match.group())
        if fact is not None:
            facts.append(fact)
            left = left[:match.start()] + " " * len(match.group()) + left[match.end():]
    for match in DATE_SHORT.finditer(left):
        fact = _date(year=None, month=match["month"], day=match["day"], text=match.group())
        if fact is not None:
            facts.append(fact)
    return facts


# 퍼센트 뽑기 => 규정에 흔한 '100분의 50' · '9할' 도 퍼센트로
def _percents(text:str)->list[Fact]:
    facts:list = []
    for match in PERCENT.finditer(text):
        if match["low"] is not None:
            facts.append(Fact(kind="percent", value=(_number(match["low"]),), text=match["low"]))
        facts.append(Fact(kind="percent", value=(_number(match["high"]),), text=text[match.start("high"):match.end()]))
    for match in PERCENT_OF.finditer(text):
        whole = WHOLE.get(match["whole"]) or int(_number(match["whole"]))
        facts.append(Fact(kind="percent", value=(_number(match["part"]) * 100 / whole,), text=match.group()))
    for match in PERCENT_TENTH.finditer(text):
        facts.append(Fact(kind="percent", value=(Decimal(match["tenth"]) * 10,), text=match.group()))
    return facts


#----------------------------------------------------------------------
# 글에서 값 뽑기 (답에 씀 => 분명한 것만)
# -in : text = '1박 12만원, 2026. 3. 1. 부터 3.5%'
# -out: facts:list[Fact]
#----------------------------------------------------------------------
def extract_facts(text:str)->list[Fact]:
    cleaned = _clean(text)
    cleaned = UNIT_HEADER.sub(" ", cleaned)                     # '(단위: 천원)' 은 값이 아님
    cleaned = UNIT_COLUMN.sub(" ", cleaned)
    return _money(cleaned) + _dates(cleaned) + _percents(cleaned)


#----------------------------------------------------------------------
# 근거 글에서 값 뽑기 => 단위가 떨어져 있는 수도 후보에 넣음
#   1) '(단위: 천원)' · '한도(만원)' 이 있으면 표의 맨 숫자 × 단위
#   2) '100,000' 처럼 쉼표가 든 맨 숫자 · '50만' 은 원
#   3) '3.1.(토)' · '20260301' 은 날짜
# -in : text = 근거 글 -out: facts:list[Fact]
#----------------------------------------------------------------------
def evidence_facts(text:str)->list[Fact]:
    facts = extract_facts(text)
    cleaned = _clean(text)
    # 1) 머리글의 단위
    units:list = []
    for pattern in [UNIT_HEADER, UNIT_COLUMN]:
        for match in pattern.finditer(cleaned):
            if match["unit"] not in units:
                units.append(match["unit"])
    # 2) 맨 숫자
    seen:set = set()
    for match in BARE_NUMBER.finditer(cleaned):
        number_text = match.group()
        if number_text in seen:
            continue
        seen.add(number_text)
        number = _number(number_text)
        if "," in number_text:
            facts.append(Fact(kind="money", value=(int(number),), text=number_text))
        for unit in units:
            if unit == "%":
                facts.append(Fact(kind="percent", value=(number,), text=number_text))
            elif unit in MONEY_UNITS:
                facts.append(Fact(kind="money", value=(int(number * MONEY_UNITS[unit]),), text=number_text))
    for match in BARE_MAN.finditer(cleaned):
        facts.append(Fact(kind="money", value=(int(_number(match["number"]) * 10000),), text=match.group()))
    # 3) 날짜로 볼 수 있는 수
    for match in BARE_DATE.finditer(cleaned):
        facts.append(_date(year=None, month=match["month"], day=match["day"], text=match.group()))
    for match in BARE_DAY.finditer(cleaned):
        facts.append(_date(year=match["year"], month=match["month"], day=match["day"], text=match.group()))
    return [fact for fact in facts if fact is not None]


# 같은 값인지 => 날짜는 연도가 한쪽에만 있으면 월 · 일로 견줌
def is_same_fact(a:Fact, b:Fact)->bool:
    if a.kind != b.kind:
        return False
    if a.kind == "date" and (a.value[0] is None or b.value[0] is None):
        return a.value[1:] == b.value[1:]
    return a.value == b.value
