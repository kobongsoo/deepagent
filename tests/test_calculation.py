#----------------------------------------------------------------------
# 답에 적힌 계산식 확인 시험 — 맞는 계산의 결과만 경고에서 뺌 (DA-022)
# - 실행 : .venv/bin/python -m pytest -q tests/test_calculation.py
#----------------------------------------------------------------------
import pytest

from da_agent.calculation import proven_results
from da_agent.citation import check_citation_content
from da_agent.korean_facts import evidence_facts
from da_core import SearchHit

A = "d_00000000000000a1"


# 증명된 결과 금액들 -in : known = 근거 · 질문에 있는 값을 적은 글
def _results(text:str, known:str)->list[int]:
    return [fact.value[0] for fact in proven_results(text=text, known_facts=evidence_facts(known))]


# 실제 모델이 쓴 모양들
@pytest.mark.parametrize("text, known, expected", [
    ("신고 인원이 23명이므로, 23명 × 10,000원 = **230,000원(23만 원)** 이 나옵니다", "1인당 10,000원", [230000]),
    ("230만원 − 50만원 = 180만원의 50%인 **90만원**을 받습니다", "230만원 50만원 50%", [1800000, 900000]),
    ("- 계산: (230만원 − 50만원) × 50% = **90만원**", "230만원 50만원 50%", [900000]),
    ("- **매월 원금 공제액 = 30,000,000원 ÷ 60개월 = 500,000원**", "3천만원", [500000]),
    ("5개 × 1,600원(지난달 평균 단가) = 8,000원\n월: 8,000원 × 22일(평균 일수) = **176,000원**", "1,600원", [8000, 176000]),
    ("**차액 = 120만원 − 50만원 = 70만원**", "120만원 50만원", [700000]),
    ("120만 원 − 장학금 50만 원 = **70만 원**이 기준입니다", "120만원 50만원", [700000]),
    ("3일 기준 합계는 **20,000원 × 3일 + 20,000원 × 3일 = 120,000원**입니다", "20,000원", [120000]),
    ("냄비(5만원) + 빨래 건조대(3만원) + 청소용품(4만원) = **12만원**으로", "5만원 3만원 4만원", [120000]),
    ("노트북(1,800,000원) + 가방(150,000원) = 1,950,000원", "180만원 15만원", [1950000]),
    ("23명 × 1인당 10,000원 = 총 230,000원", "10,000원", [230000]),
    ("합계(5만원 + 3만원 = 8만원)", "5만원 3만원", [80000]),
    ("100,000원 ÷ 3명 = 33,333원", "100,000원", [33333]),                      # 원 아래는 버림
    ("2 × (3만원 + 1만원) - 1만원 = 7만원", "3만원 1만원", [70000]),
])
def test_right_calculation(text, known, expected):
    assert _results(text=text, known=known) == expected


# 증명되지 않는 것 => 경고가 그대로 남아야 함
@pytest.mark.parametrize("text, known", [
    ("23명 × 10,000원 = 240,000원", "10,000원"),                               # 계산이 틀림
    ("23명 × 12,000원 = 276,000원", "10,000원"),                               # 계산은 맞지만 식의 금액이 근거에 없음
    ("100만원 × 30% = 30만원", "100만원 50%"),                                  # 식의 퍼센트가 근거에 없음
    ("5만원 + 3일 = 50,003원", "5만원"),                                       # 돈과 날수를 더함
    ("5만원 × 2만원 = 1,000,000,000원", "5만원 2만원"),                         # 돈 × 돈
    ("30만명 + 5만원 + 3만원 = 8만원", "5만원 3만원"),                           # 읽지 못한 수를 빼고 계산하지 않음
    ("5~8만원 + 5만원 + 3만원 = 8만원", "5만원 8만원 3만원"),                     # 범위
    ("5만원 + 5~8만원 = 13만원", "5만원 8만원"),
    ("5만원짜리 30만개 + 3만원 = 8만원", "5만원 3만원"),                         # 사이의 읽지 못한 수를 건너뛰지 않음
    ("5만원 + 3만원 = 8만원 × 2일", "5만원 3만원"),                              # 등호 뒤가 결과가 아니라 식
    ("5만원 + 3만원 = 약 8만원", "5만원 3만원"),                                 # 어림한 값
    ("한도 = 12만원", "5만원"),                                                # 식이 없음
    ("5만원 = 5만원", "5만원"),
    ("10만원 ÷ 0명 = 10만원", "10만원"),
    ("합계: 12만원", "5만원 3만원 4만원"),
    ("(5만원 + 3만원 = 8만원 × (", "3만원"),
])
def test_not_proven(text, known):
    assert _results(text=text, known=known) == []


def _check(answer:str, text:str, question:str="지원금 얼마야?"):
    return check_citation_content(answer=answer, hits=[SearchHit(chunk_id="1", doc_id=A, title="규정", text=text)], question=question)


# 맞는 계산은 경고하지 않고, 뒤에서 되풀이한 값도 경고하지 않음. 식의 금액은 전처럼 근거와 견줌
def test_warning_removed():
    answer = f'23명 × 10,000원 = 230,000원입니다 [{A}].\n따라서 23만 원을 받습니다 [{A}].'
    assert _check(answer, "1인당 10,000원") == (True, 1, [])


# 식이 번호 없는 줄에 있어도 됨
def test_formula_without_citation():
    answer = f'- 30,000,000원 ÷ 60개월 = 500,000원\n매월 50만 원씩 공제됩니다 [{A}].'
    assert _check(answer, "한도 3천만원")[2] == []


def test_warning_kept():
    assert _check(f'23명 × 10,000원 = 240,000원입니다 [{A}].', "1인당 10,000원") == (False, 2, ["240,000원"])
    assert _check(f'23명 × 12,000원 = 276,000원입니다 [{A}].', "1인당 10,000원")[2] == ["12,000원", "276,000원"]


# 인용하지 않은 문서의 금액으로 한 계산은 인정하지 않음
def test_operand_only_in_uncited_document():
    hits = [SearchHit(chunk_id="1", doc_id=A, title="규정", text="1인당 10,000원"), SearchHit(chunk_id="2", doc_id="d_00000000000000b2", title="옛 규정", text="1인당 12,000원")]
    result = check_citation_content(answer=f'23명 × 12,000원 = 276,000원 [{A}].', hits=hits, question="얼마야?")
    assert result[2] == ["12,000원", "276,000원"]


# 긴 글에서도 금방 끝남
def test_long_text():
    assert _results(text="1만원 + " * 3000 + "1만원 = 5만원", known="1만원") == []


# 괄호가 아주 많아도 오류 없이 끝남 (식에서 볼 조각 수를 정해 둠)
def test_many_brackets():
    assert _results(text="(" * 3000 + "1만원 + 2만원 = 3만원", known="1만원 2만원") == [30000]
