#----------------------------------------------------------------------
# 뽑은 값을 견줄 수 있는 값으로 바꾸기 시험 (DA-035 SC-004) — 문항은 eval_fixtures/field_normalize.json
#----------------------------------------------------------------------
import json
import os

import pytest

from da_agent import korean_facts
from da_tool_extract.normalize import Normalized, normalize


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
