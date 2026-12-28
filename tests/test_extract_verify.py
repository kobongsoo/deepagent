#----------------------------------------------------------------------
# 뽑은 값의 원문 대조 시험 (DA-031 US2) — 모델 없이
#----------------------------------------------------------------------
import pytest

from da_agent import korean_facts
from da_tool_extract import has_same_letters, is_in_source


# 조립기가 주는 것과 같은 함수 묶음
class Facts:
    value_facts = staticmethod(korean_facts.extract_facts)
    source_facts = staticmethod(korean_facts.evidence_facts)
    is_same_fact = staticmethod(korean_facts.is_same_fact)


CONTRACT = "제3조 (계약금액) 계약금액은 금 사천팔백만원정(₩48,000,000)으로 한다. 계약기간은 2026. 1. 1. 부터 2026. 12. 31. 까지로 한다. 담당자: 김 민수 과장, 계약번호 2026-012"


@pytest.mark.parametrize("value, kind, source, expected", [
    ("48,000,000원", "money", CONTRACT, True), ("4,800만원", "money", CONTRACT, True), ("금 사천팔백만원정", "money", CONTRACT, True),
    ("₩48,000,000", "money", CONTRACT, True), ("48,000,000", "money", CONTRACT, True), ("금 사천팔백만원정", "money", "대금 ₩48,000,000 (부가세 별도)", True),
    ("4,500만원", "money", CONTRACT, False), ("480,000,000원", "money", CONTRACT, False), ("0원", "money", CONTRACT, False),
    ("48,000,000원", "money", "| 구분 | 금액(천원) |\n|---|---|\n| 계 | 48,000 |", True),
    ("2026. 1. 1. ~ 2026. 12. 31.", "period", CONTRACT, True), ("2026년 1월 1일부터 2026년 12월 31일까지", "period", CONTRACT, True),
    ("2026-01-01 ~ 2026-12-31", "period", CONTRACT, True), ("2026. 1. 1. ~ 2026. 11. 30.", "period", CONTRACT, False),
    ("2026. 1. 1. ~ 12. 31.", "period", "기간: 2026. 1. 1. ~ 12. 31.", True), ("2026. 1. 1. ~ 11. 30.", "period", "기간: 2026. 1. 1. ~ 12. 31.", False),
    ("착수일로부터 90일", "period", "용역기간은 착수일로부터 90일로 한다", True), ("착수일로부터 60일", "period", "용역기간은 착수일로부터 90일로 한다", False),
    ("2026. 3. 5.", "date", "시행 2026-03-05", True), ("2026. 3. 6.", "date", "시행 2026-03-05", False),
    ("김민수", "person", CONTRACT, True), ("김민석", "person", CONTRACT, False), ("김민수 과장", "person", CONTRACT, True),
    ("2026-012", "text", CONTRACT, True), ("2026-01", "text", CONTRACT, False), ("㈜가람시스템", "text", "공급자 (주) 가람 시스템", True), ("---", "text", CONTRACT, False),
    ("3026. 1. 1. ~ 2026. 12. 31.", "period", CONTRACT, False), ("2026. 10. 1.부터 12개월", "period", "2026. 10. 1.부터 12개월로 한다", True),
    ("2026. 10. 1.부터 14개월", "period", "2026. 10. 1.부터 12개월로 한다", False), ("2026. 3. 1.", "date", "시행 20260301", True), ("2026. 3. 1.", "date", "'26. 3. 1.", True),
    ("화과장", "text", "수신: 누리시청 문화과장", False)])
def test_value_in_source(value, kind, source, expected):
    assert is_in_source(value=value, kind=kind, source=source, facts=Facts) is expected


def test_letters_ignore_blanks_only():
    assert has_same_letters(value="총 무 팀", source="담당 부서는 총무팀이다")
    assert not has_same_letters(value="총무팀", source="총괄 업무팀") and not has_same_letters(value="문", source="공문")
    assert not has_same_letters(value="", source="아무 글")
