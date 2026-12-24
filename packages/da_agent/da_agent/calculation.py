#----------------------------------------------------------------------
# 답에 적힌 계산식 확인 (DA-022)
# - 왜 : '23명 × 10,000원 = 230,000원' 의 230,000원은 규정에 없어서 인용 내용 검사가 늘 경고했음
#   => 식을 직접 계산해 보고 맞으면 그 결과는 경고에서 뺌 (2026-12-25 사용자가 정함)
# - 인정하는 조건 (하나라도 어긋나면 인정하지 않음 => 경고가 그대로 남음)
#   1) '=' 로 적은 식이고 계산이 맞음 (1원 아래 차이는 나눗셈의 버림으로 봄)
#   2) 식에 쓴 금액 · 퍼센트가 근거나 질문에 있음 (또는 앞에서 이미 확인한 계산 결과)
#      => 지어낸 금액으로 맞게 계산한 답까지 통과시키지 않으려고
#   3) 돈끼리만 더하고 뺌, 결과가 돈
# - 사람 수 · 날수가 맞는지는 보지 않음 (인용 내용 검사가 원래 보지 않는 값)
#----------------------------------------------------------------------

#--------------------------------------------------------------------------------
# 호출 예시
# from da_agent.calculation import proven_results
# proven_results(text='23명 × 10,000원 = 230,000원', known_facts=evidence_facts('1인당 10,000원'))
# => [Fact(kind='money', value=(230000,), text='230,000원')]
#--------------------------------------------------------------------------------
import re
from dataclasses import dataclass
from decimal import Decimal

from .korean_facts import MONEY, NUMBER, PERCENT, Fact, _amount, _clean, _is_amount_text, _number, is_same_fact

__all__ = ["proven_results"]


@dataclass(frozen=True)
class Token:
    kind:str                    # 'value' | 'bad'(읽지 못한 수) | '+' '-' '×' '÷' '(' ')' '='
    start:int                   # 글에서의 자리
    end:int
    number:Decimal = Decimal(0)
    money_power:int = 0         # 돈이면 1, 사람 수 · 날수 · 퍼센트는 0 => 돈 × 돈(2), 돈 + 날수를 걸러 냄
    fact:Fact | None = None     # 금액 · 퍼센트면 근거와 견줄 값


#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
MAX_FORMULA_TOKENS = 40         # 식 하나에서 볼 조각 수 => 긴 글에서 느려지지 않게
# '-' · '/' · 'x' 는 낱말 · 날짜 · 범위에도 쓰여 양쪽이 빈칸일 때만 기호로 봄
OPERATOR = re.compile(r"[×÷+−=()]|(?<=[ ])[-–/xX](?=[ ])")
SAME_OPERATOR = {"−": "-", "–": "-", "/": "÷", "x": "×", "X": "×"}
PLAIN_NUMBER = re.compile(rf"(?<!\d)(?<!\d[.,]){NUMBER}(?![\d]|[ ]?[십백천만억])")
UNREAD_NUMBER = re.compile(r"\d[\d,.]*")                        # 위에서 읽지 못하고 남은 수 ('30만명')
PER_UNIT = re.compile(r"(?<!\d)\d+[ ]?[가-힣A-Za-z]{1,3}당")     # '1인당' 의 1 은 계산에 쓰는 수가 아님
PERCENT_OF_MONEY = re.compile(rf"(?<=원)의[ ]?(?P<percent>{NUMBER}[ ]?(?:%|퍼센트))(?:인|은|는)[ ]?(?=\d)")     # '180만원의 50%인 90만원'
BRACKET = re.compile(r"\((?P<inside>[^()]*)\)")
ENDS_WITH_VALUE = re.compile(r"(?:\d[ ]?[가-힣A-Za-z]{0,3}|원|%)$")
RESULT_LABELS = ["", "총", "합계", "월", "매월", "연", "최대"]     # '=' 와 결과 사이에 있어도 되는 말. '약' 은 어림이라 넣지 않음


#----------------------------------------------------------------------
# 계산이 아닌 괄호 풀기
#   '1,600원(지난달 평균)' → '1,600원'          값 뒤의 괄호는 덧붙인 설명
#   '냄비(5만원)'          → '냄비 5만원'        낱말 뒤의 괄호는 그 값
#   '(230만원 − 50만원)'   → 그대로              안에 식이 있음
#----------------------------------------------------------------------
def _open_brackets(line:str)->str:
    parts:list = []
    last_end:int = 0
    for match in BRACKET.finditer(line):
        inside = match["inside"]
        before = line[last_end:match.start()]
        parts.append(before)
        last_end = match.end()
        if OPERATOR.search(inside):
            parts.append(match.group())
        elif ENDS_WITH_VALUE.search(before.rstrip()):
            parts.append(" ")
        else:
            parts.append(f' {inside} ')
    parts.append(line[last_end:])
    return "".join(parts)


#----------------------------------------------------------------------
# 한 줄을 수와 기호로 나누기 => 그 밖의 말은 버림
# -in : line = '23명 × 10,000원 = 230,000원' -out: tokens:list[Token] (글에 나온 순서)
#----------------------------------------------------------------------
def _tokens(line:str)->list[Token]:
    tokens:list = []
    left = line                                                 # 읽은 자리는 빈칸으로 지움 => 한 수를 두 번 읽지 않게

    # 1) 금액
    for match in MONEY.finditer(line):
        if not _is_amount_text(match["high"]):
            continue
        amount = _amount(match["high"])
        fact = Fact(kind="money", value=(int(amount),), text=match.group().strip())
        is_range = match["low"] is not None and _is_amount_text(match["low"])
        kind = "bad" if is_range else "value"                   # '5~7만원' 은 어느 값인지 모름
        tokens.append(Token(kind=kind, start=match.start(), end=match.end(), number=amount, money_power=1, fact=fact))
        left = left[:match.start()] + " " * len(match.group()) + left[match.end():]

    # 2) 퍼센트
    for match in PERCENT.finditer(left):
        percent = _number(match["high"])
        fact = Fact(kind="percent", value=(percent,), text=match.group())
        kind = "value" if match["low"] is None else "bad"
        tokens.append(Token(kind=kind, start=match.start(), end=match.end(), number=percent / 100, fact=fact))
    left = PERCENT.sub(lambda match: " " * len(match.group()), left)

    # 3) 그 밖의 수 (사람 수 · 날수 …)
    for match in PLAIN_NUMBER.finditer(left):
        tokens.append(Token(kind="value", start=match.start(), end=match.end(), number=_number(match.group())))
    left = PLAIN_NUMBER.sub(lambda match: " " * len(match.group()), left)
    for match in UNREAD_NUMBER.finditer(left):
        tokens.append(Token(kind="bad", start=match.start(), end=match.end()))

    # 4) 기호
    for match in OPERATOR.finditer(line):
        sign = SAME_OPERATOR.get(match.group(), match.group())
        tokens.append(Token(kind=sign, start=match.start(), end=match.end()))
    return sorted(tokens, key=lambda token: token.start)


#----------------------------------------------------------------------
# 식 계산 => 곱하기 · 나누기를 먼저, 괄호 안을 먼저. 식이 아니면 ValueError
# -in : tokens = [23, ×, 10,000원]
# -out: (number:Decimal = 230000, money_power:int = 1)
#----------------------------------------------------------------------
class _Formula:
    def __init__(self, tokens:list[Token]):
        self.tokens = tokens
        self.position = 0                                       # 다음에 읽을 자리

    def _next_kind(self)->str:
        if self.position >= len(self.tokens):
            return ""
        return self.tokens[self.position].kind

    def calculate(self)->tuple[Decimal, int]:
        result = self._sum()
        if self.position != len(self.tokens):                   # 끝까지 읽지 못함 = 수가 나란히 있음
            raise ValueError("식이 아님")
        return result

    def _sum(self)->tuple[Decimal, int]:
        number, power = self._product()
        while self._next_kind() in ["+", "-"]:
            sign = self._next_kind()
            self.position += 1
            other, other_power = self._product()
            if power != other_power:
                raise ValueError("돈과 돈이 아닌 것을 더함")
            number = number + other if sign == "+" else number - other
        return number, power

    def _product(self)->tuple[Decimal, int]:
        number, power = self._value()
        while self._next_kind() in ["×", "÷"]:
            sign = self._next_kind()
            self.position += 1
            other, other_power = self._value()
            if sign == "×":
                number, power = number * other, power + other_power
            elif other == 0:
                raise ValueError("0 으로 나눔")
            else:
                number, power = number / other, power - other_power
        return number, power

    def _value(self)->tuple[Decimal, int]:
        kind = self._next_kind()
        if kind == "value":
            token = self.tokens[self.position]
            self.position += 1
            return token.number, token.money_power
        if kind == "(":
            self.position += 1
            result = self._sum()
            if self._next_kind() != ")":
                raise ValueError("괄호가 닫히지 않음")
            self.position += 1
            return result
        raise ValueError("수가 있어야 할 자리")


#----------------------------------------------------------------------
# '=' 바로 앞의 식 찾기 => 앞의 다른 말에 든 수('23명이므로, 23명 × …')는 빼고, 식이 되는 가장 긴 것
# -in : tokens = '=' 앞의 조각들 -out: formula:list[Token] (없으면 [])
#----------------------------------------------------------------------
def _formula_before(tokens:list[Token])->list[Token]:
    first = max(0, len(tokens) - MAX_FORMULA_TOKENS)
    for start in range(first, len(tokens)):
        is_cut = start > 0 and tokens[start - 1].kind in ["+", "-", "×", "÷"]      # 식의 가운데를 자른 것
        if is_cut:
            continue
        formula = tokens[start:]
        try:
            _Formula(formula).calculate()
        except ValueError:
            continue
        return formula
    return []


#----------------------------------------------------------------------
# 답에 적힌 식 가운데 맞는 것의 결과 금액 모으기
# -in : text = 답 글 (근거 번호는 지운 것), known_facts = 근거와 질문에 있는 값들
# -out: results:list[Fact] = 경고하지 않아도 되는 금액
#----------------------------------------------------------------------
def proven_results(text:str, known_facts:list[Fact])->list[Fact]:
    results:list = []
    lines:list = []
    for raw_line in re.split(r"[\n|]", _clean(text)):           # 표의 칸도 나눔
        lines.append(raw_line)
        # '… = 180만원의 50%인 90만원' 은 두 번 봄 : 그대로(180만원 확인) → '180만원 × 50% = 90만원' 으로 바꿔서(90만원 확인)
        if PERCENT_OF_MONEY.search(raw_line):
            lines.append(PERCENT_OF_MONEY.sub(lambda match: f' × {match["percent"]} = ', raw_line))
    for raw_line in lines:
        if "=" not in raw_line:
            continue
        # 1) 줄 다듬기
        line = re.sub(r"^\s*[-+–]\s+", "", raw_line)            # 목록의 '- ' 는 빼기가 아님
        line = _open_brackets(PER_UNIT.sub(" ", line))
        tokens = _tokens(line)

        # 2) '=' 마다 앞의 식과 뒤의 값 견주기
        previous_equal:int = -1
        for index, token in enumerate(tokens):
            if token.kind != "=":
                continue
            before = tokens[previous_equal + 1:index]
            previous_equal = index
            after = tokens[index + 1:index + 3]                 # 결과와 그다음 조각
            if len(after) == 0 or after[0].kind != "value" or after[0].money_power != 1:
                continue
            label = line[token.end:after[0].start].strip()
            is_formula_after = len(after) > 1 and after[1].kind in ["+", "-", "×", "÷"]
            if label not in RESULT_LABELS or is_formula_after:
                continue
            formula = _formula_before(before)
            if len(formula) < 3:                                # 수 하나는 식이 아님
                continue
            number, money_power = _Formula(formula).calculate()
            if money_power != 1 or abs(number - after[0].number) >= 1:
                continue
            # 3) 식에 쓴 금액 · 퍼센트가 근거 · 질문 · 앞의 결과에 있는지
            is_grounded = True
            for operand in formula:
                if operand.fact is None:
                    continue
                if not any(is_same_fact(operand.fact, known) for known in known_facts + results):
                    is_grounded = False
            if is_grounded:
                results.append(after[0].fact)
    return results
