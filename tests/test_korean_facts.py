#----------------------------------------------------------------------
# 금액 · 날짜 · 퍼센트 뽑기와 맞추기 시험 (DA-022)
# - 실행 : .venv/bin/python -m pytest -q tests/test_korean_facts.py
#----------------------------------------------------------------------
import time

import pytest

from da_agent.korean_facts import evidence_facts, extract_facts, is_same_fact

# 표기만 다른 같은 값 40쌍 (근거의 글, 답의 글) => 하나라도 다르게 보면 잘못된 경고가 됨 (SC-001)
SAME_PAIRS = [
    ("100,000원", "10만원"), ("100,000원", "10만 원"), ("100,000원", "십만원"), ("100,000원", "십만 원"),
    ("100000원", "10만원"), ("1박 8만원", "80,000원"), ("9천만원", "90,000,000원"), ("9백만원", "900만 원"),
    ("이천만원", "2,000만원"), ("삼천만원", "3천만 원"), ("천만원", "1,000만원"), ("만 천원", "11,000원"),
    ("3만5천원", "35,000원"), ("10만 5,000원", "105,000원"), ("1억 2,000만 원", "120,000,000원"), ("1.5억원", "1억 5천만원"),
    ("5억 원", "500,000,000원"), ("100천원", "10만원"), ("50백만원", "5천만원"), ("5만~8만원", "50,000원에서 80,000원"),
    ("5~8만원", "5만원 이상 8만원 이하"), ("１０만원", "10만원"), ("(단위: 천원)\n| 서울 | 100 |", "10만원"),
    ("| 구분 | 한도(만원) |\n| 부장 | 15 |", "150,000원"), ("| 서울 | 100,000 |", "10만원"),
    ("2026. 3. 1.", "2026년 3월 1일"), ("2026.03.01", "2026년 3월 1일"), ("2026-03-01", "2026. 3. 1."), ("2026/3/1", "2026년 3월 1일"),
    ("26.3.1.", "2026년 3월 1일"), ("20260301", "2026년 3월 1일"), ("2026년 3월 1일", "3월 1일"), ("매년 3월 1일", "2026년 3월 1일"),
    ("3.1.(토)", "3월 1일"),
    ("3.5%", "3.5 퍼센트"), ("３.５％", "3.5%"), ("100분의 50", "50%"), ("9할(90%)", "90퍼센트"), ("10~20%", "10%에서 20%"),
    ("1,000분의 45", "4.5%"),
]


def _values(text:str)->list:
    return [(fact.kind, fact.value) for fact in extract_facts(text)]


@pytest.mark.parametrize("source, answer", SAME_PAIRS)
def test_same_value_in_other_form(source, answer):
    facts = extract_facts(answer)
    assert len(facts) > 0
    known = evidence_facts(source)
    for fact in facts:
        assert any(is_same_fact(fact, item) for item in known), (fact, known)


def test_pairs_are_forty():
    assert len(SAME_PAIRS) == 40


# 다른 값은 같다고 하지 않음
@pytest.mark.parametrize("source, answer", [
    ("10만원", "12만원"), ("100,000원", "1,000,000원"), ("3월 1일", "3월 11일"), ("2026. 3. 1.", "2025년 3월 1일"),
    ("3.5%", "35%"), ("5만~8만원", "6만원"), ("10만원", "10%"), ("100명", "100원"), ("1박 8만원", "18만원")])
def test_other_value(source, answer):
    known = evidence_facts(source)
    for fact in extract_facts(answer):
        assert not any(is_same_fact(fact, item) for item in known)


# 금액 · 날짜 · 비율이 아닌 것
@pytest.mark.parametrize("text", [
    "제5조", "제5조 제3항", "3호 서식", "2026-12호", "제2026-12-3호", "사원 3명", "회사원", "조원 2명", "제2 원칙", "5 원장", "192.0.2.10",
    "3박 4일", "2시간", "15일 이내", "수백만원", "9할인", "프로그램 3개", "버전 1.2.3", "2026년", "구원", "(단위: 천원)", "13월 40일"])
def test_not_a_fact(text):
    assert extract_facts(text) == []


# 조항 번호에 이어진 금액은 금액만, 적힌 글은 답에 있는 그대로
def test_text_and_neighbors():
    assert [fact.text for fact in extract_facts("제3조 5만원, 2번째로 1. 7만 원을 준다")] == ["5만원", "7만 원"]
    assert _values("5만~8만원") == [("money", (50000,)), ("money", (80000,))]
    assert _values("**12만**원") == [("money", (120000,))]
    assert _values("①100만원") == [("money", (1000000,))]
    assert _values("3월 1일") == [("date", (None, 3, 1))]
    assert _values("천  만원 이하의 과태료") == [("money", (10000000,))]            # PDF 에서 빈칸 · 줄바꿈이 끼어든 글
    assert _values("천\n\n만원 이하의 과태료") == [("money", (10000000,))]
    assert _values("3만원인 경우") == [("money", (30000,))]


# 맥에서 온 풀어쓴 한글(NFD)
def test_nfd_text():
    import unicodedata
    assert _values(unicodedata.normalize("NFD", "십만원")) == [("money", (100000,))]


# 긴 근거에서도 빠름 (SC-004) => 시험을 여럿 함께 돌리면 다른 일 때문에 늦어져, 다섯 번 가운데 가장 빠른 값으로 봄
def test_speed():
    text = "제3조 숙박비는 1박 100,000원 이내로 하고 2026. 3. 1. 부터 3.5% 를 더한다. 이 만 천 백 십 일 " * 300
    seconds:list = []
    for _ in range(5):
        start_time = time.perf_counter()
        evidence_facts(text[:16000])
        seconds.append(time.perf_counter() - start_time)
    assert min(seconds) < 0.05
