#----------------------------------------------------------------------
# 뽑은 값이 원문에 정말 있는지 모델 없이 견주기 (DA-031 FR-006)
# - 금액 · 날짜 · 기간 : 표기를 맞춰 같은 값인지 (48,000,000원 = 4,800만원 = 금 사천팔백만원정)
#   => 맞추는 규칙은 답의 값 검사(DA-022)와 같은 것을 조립기가 넣어 준다
# - 사람 · 글 : 빈칸 · 기호를 뺀 글자가 이어져 있는지
#----------------------------------------------------------------------
#--------------------------------------------------------------------------------
# 호출 예시
# is_in_source(value='4,800만원', kind='money', source='계약금액 48,000,000원', facts=desk)      # True
#--------------------------------------------------------------------------------
import re
import unicodedata

__all__ = ["is_in_source", "has_same_letters", "is_same_value"]

FACT_KINDS = {"money": "money", "date": "date", "period": "date"}       # 칸 종류 → 견줄 값의 종류
WON_SIGN = re.compile(r"[₩￦]\s*(\d[\d,]*)(?!\s*[십백천만억]*\s*원)")      # '₩48,000,000' → '48,000,000원'
SKIPPED = r"[\W_]*"                             # 글자 사이에 끼어도 되는 것 (빈칸 · 기호)


#----------------------------------------------------------------------
# 글자가 원문에 이어져 있는지 (빈칸 · 기호는 무시)
# -in : value = '㈜가람 시스템', source = '공급자: (주) 가람시스템'
# -out: bool. 앞뒤에 숫자가 더 붙어 있으면 다른 값으로 봄 ('2026-1' 은 '2026-12' 가 아님)
#----------------------------------------------------------------------
def has_same_letters(value:str, source:str)->bool:
    value_text = unicodedata.normalize("NFKC", value)               # '㈜' → '(주)', 전각 → 반각
    source_text = unicodedata.normalize("NFKC", source).casefold()
    letters = re.findall(r"[^\W_]", value_text.casefold())          # 글자 · 숫자만
    if len(letters) == 0:
        return False
    pattern = SKIPPED.join(re.escape(letter) for letter in letters)
    if letters[0].isdigit():
        pattern = r"(?<!\d)" + pattern
    else:                                                           # 낱말 가운데부터 맞으면 잘린 값 ('문' 은 '공문' 이 아님). 뒤는 '과장' · 조사가 붙을 수 있어 봐줌
        pattern = r"(?<![^\W\d_])" + pattern
    if letters[-1].isdigit():
        pattern += r"(?!\d)"
    return re.search(pattern, source_text) is not None


#----------------------------------------------------------------------
# 날짜 · 기간에 적힌 숫자가 모두 원문에 있는지
# => 날짜로 읽히지 않는 숫자도 견줌 : '2026. 10. 1.부터 12개월' 의 12, 있을 수 없는 해 '3026'
#----------------------------------------------------------------------
def _has_same_numbers(value:str, source:str)->bool:
    known:set = set()
    for text in re.findall(r"\d+", source):
        known.add(int(text))
        if len(text) == 2:                                          # '26. 3. 1.' 의 해
            known.add(2000 + int(text))
        if len(text) == 8:                                          # '20260301'
            known.update([int(text[:4]), int(text[4:6]), int(text[6:])])
    for text in re.findall(r"\d+", value):
        numbers = [int(text)]
        if len(text) == 8:
            numbers = [int(text[:4]), int(text[4:6]), int(text[6:])]
        if any(number not in known and number + 2000 not in known for number in numbers):
            return False
    return True


# 금액 · 날짜 뽑기 전에 '₩' 표기를 '원' 으로
def _with_won(text:str)->str:
    return WON_SIGN.sub(r"\1원", text)


#----------------------------------------------------------------------
# 뽑은 값이 원문에 있는지
# -in : value = '48,000,000원', kind = 칸의 종류, source = 근거 조각의 글
# -in : facts = 값 견주기 함수를 가진 것 (value_facts · source_facts · is_same_fact)
#----------------------------------------------------------------------
def is_in_source(value:str, kind:str, source:str, facts)->bool:
    fact_kind = FACT_KINDS.get(kind)
    if fact_kind is not None:
        # 날짜는 넉넉히 뽑음 => '2026. 1. 1. ~ 12. 31.' 의 끝 날짜(연도 없음)도 견주게
        read_facts = facts.value_facts if fact_kind == "money" else facts.source_facts
        value_facts = [fact for fact in read_facts(_with_won(value)) if fact.kind == fact_kind]
        if len(value_facts) == 0:                                   # '48,000,000' 처럼 단위가 없는 값
            value_facts = [fact for fact in facts.source_facts(value) if fact.kind == fact_kind]
        if len(value_facts) > 0:
            source_facts = facts.source_facts(_with_won(source))
            for value_fact in value_facts:                          # 기간이면 시작 · 끝이 모두 있어야 함
                if not any(facts.is_same_fact(value_fact, source_fact) for source_fact in source_facts):
                    return False
            return fact_kind == "money" or _has_same_numbers(value=value, source=source)
    return has_same_letters(value=value, source=source)             # 이름 · 글, 또는 '착수일부터 90일' 같은 기간


# 두 값이 같은 것을 달리 적었는지 ('48,000,000원' 과 '금 사천팔백만원정') => 값이 여럿인지 셀 때 씀
def is_same_value(a:str, b:str, kind:str, facts)->bool:
    is_a_in_b = is_in_source(value=a, kind=kind, source=b, facts=facts)
    is_b_in_a = is_in_source(value=b, kind=kind, source=a, facts=facts)
    return is_a_in_b or is_b_in_a
