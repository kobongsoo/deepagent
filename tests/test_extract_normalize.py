#----------------------------------------------------------------------
# 뽑은 값을 견줄 수 있는 값으로 바꾸기 시험 (DA-035 SC-004) — 문항은 eval_fixtures/field_normalize.json
#----------------------------------------------------------------------
import json
import os

import pytest

from da_agent import korean_facts
from da_tool_extract.normalize import Normalized, has_other_unit, normalize, tidy_money


class Facts:
    value_facts = staticmethod(korean_facts.extract_facts)


with open(os.path.join(os.path.dirname(__file__), "eval_fixtures", "field_normalize.json"), encoding="utf-8") as f:
    ITEMS = json.load(f)


@pytest.mark.parametrize("kind,text,answer", ITEMS)
def test_items(kind, text, answer):
    expected = Normalized(number=answer) if kind == "money" else Normalized(*[None] + (answer or [None, None]))
    assert normalize(value=text, kind=kind, facts=Facts) == expected


# 처음 60문항을 맞춘 뒤 새로 쓴 것 => 틀린 값으로 바꾸는 일이 없는지
@pytest.mark.parametrize("kind,text", [
    ("money", "1,20,000원"), ("money", "1억원 (분할: 5천만원 x 2)"), ("money", "계약금 10% 1천만원, 잔금 9천만원"), ("money", "€2,000"), ("money", "시간당 12,000원"), ("money", "매월 50만원"),
    ("money", "연 1,200만원"), ("money", "5,000원/건"), ("money", "최대 3억원"), ("money", "10,000원 미만"), ("money", ""), ("money", "(단위: 천원) 48,000원"), ("money", "3만불"), ("money", "USD 1,000 (1,300,000원)"), ("money", "1,000달러(130만원)"),
    ("date", "26-03-01"), ("date", "2026. 13. 1."), ("date", "99999999"), ("date", ""), ("period", "2026. 1. 1. ~ 2026. 6. 30., 2027. 1. 1. ~ 2027. 6. 30."), ("period", "2026. 2. 30. ~ 2026. 5. 1."),
    ("text", "1억원"), ("person", "2026. 1. 1.")])
def test_unclear_is_none(kind, text):
    assert normalize(value=text, kind=kind, facts=Facts) == Normalized()


# [bong][2026-12-29] '원' 없는 숫자 => 문서에 다른 단위가 없을 때만(is_won) 원으로 읽음
@pytest.mark.parametrize("text,answer", [
    ("38,500,000", 38500000), ("38500000", 38500000), ("38499999.999999999", 38500000), ("38,500,000.00", 38500000), ("\\ 5,160,000", 5160000), ("３８,５００,０００", 38500000),
    ("38,500,000원", 38500000), ("1,234.5", None), ("1,20,000", None), ("12", None), ("350", None), ("-38,500,000", None), ("38,500,000 ~ 40,000,000", None), ("월 500,000", None), ("$150,000", None),
    ("010-1234-5678", None), ("2 x 500,000", None)])
def test_bare_number(text, answer):
    assert normalize(value=text, kind="money", facts=Facts, is_won=True).number == answer
    if answer is not None and "원" not in text and "\\" not in text:
        assert normalize(value=text, kind="money", facts=Facts).number is None              # 단위를 모르면 읽지 않음


@pytest.mark.parametrize("text,answer", [
    ("(단위: 천원)", True), ("단위 : 백만원", True), ("금액(천원)", True), ("[ 단 위 : 천 원 ]", True), ("단위: 천", True), ("천원 단위로 적음", True), ("USD 환율", True), ("합계 $1,000", True), ("（단위：천원）", True),
    ("USD1,000", True), ("회선 10Gbps", False), ("단위: 원", False), ("단위 : EA", False), ("단위 수량 단가", False), ("천원 단위 절사", False), ("만원 단위 이하 절사", False), ("금액(원)", False), ("일금 오천만원정", False), ("단위 : 식 / 금액 5천만원정", False)])
def test_other_unit(text, answer):
    assert has_other_unit(["앞 조각", text]) is answer


def test_tidy_money():
    assert [tidy_money(text) for text in ["38499999.999999999", "38,500,000", "1,234.5", "1.5억원"]] == ["38,500,000", "38,500,000", "1,234.5", "1.5억원"]
