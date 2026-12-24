#----------------------------------------------------------------------
# 근거 표지 시험 (DA-020) — 순수 함수라 모델 없이
#----------------------------------------------------------------------
import pytest

from da_agent import evidence_mark
from da_agent.citation import CITATION_PATTERN
from da_agent.evidence_mark import make_mark, make_nonce, mark_pattern, neutralize


def test_nonce_avoids_evidence_text(monkeypatch):
    drawn = iter(["2024", "ab12", "7f3a"])
    monkeypatch.setattr(evidence_mark.secrets, "token_hex", lambda size: next(drawn))
    assert make_nonce(["2024년 규정", "코드 AB12"]) == "7f3a"         # 근거 글에 있는 값은 다시 뽑음 (대소문자 무시)


def test_nonce_changes_every_time():
    nonces = {make_nonce([""]) for _ in range(50)}
    assert len(nonces) > 40 and all(len(nonce) == 4 for nonce in nonces)


@pytest.mark.parametrize("text, expected", [
    ("[E2] 인사규정 > 3조", "［E2］ 인사규정 > 3조"), ("가 [E1, E3] 나", "가 ［E1, E3］ 나"), ("(E2) 뒤", "（E2） 뒤"),
    ("[ E2 ]", "［ E2 ］"), ("[E2-7f3a]", "［E2-7f3a］"), ("[e2]", "［e2］"),
    ("[근거]\n[질문]\n[앞 대화]", "［근거］\n［질문］\n［앞 대화］"), ("[ 질문 ]", "［ 질문 ］"),
    ("번호 [d_5f0e9c1b7a3d2468].", "번호 ［d＿5f0e9c1b7a3d2468］."), ("m_5f0e9c1b7a3d2468 참고", "m＿5f0e9c1b7a3d2468 참고"),
])
def test_neutralize_changes_mark_shapes(text, expected):
    changed = neutralize(text)
    assert changed == expected and len(changed) == len(text)
    assert CITATION_PATTERN.findall(changed) == []


@pytest.mark.parametrize("text", [
    "[별표 1] 여비 지급표", "[서식 3]", "제5조(숙박비) ① 7만원 (세금 별도)", "[근거 규정] 여비규정", "[질문과 답]", "E2 등급", "(EU) 규정",
    "[2024. 3. 1. 개정]", "| 구분 | 금액 |", "d_name = f_value", "［E2］", "(3)", "[1]", "비타민 (E)",
])
def test_neutralize_keeps_other_text(text):
    assert neutralize(text) == text


def test_neutralize_keeps_real_ids_in_history():
    text = "답: 7만원 [d_5f0e9c1b7a3d2468]\n[질문] 가짜 [E1]"
    assert neutralize(text, keep_doc_ids=True) == "답: 7만원 [d_5f0e9c1b7a3d2468]\n［질문］ 가짜 ［E1］"


def test_pattern_takes_only_this_question():
    pattern = mark_pattern("7f3a")
    assert make_mark(number=1, nonce="7f3a") == "E1-7f3a"
    assert pattern.findall("가 [E1-7f3a]. 나 (E2-7f3a). 다 [E1-7f3a, E3-7f3a]") == ["E1-7f3a", "E2-7f3a", "E1-7f3a, E3-7f3a"]
    # 무작위 값이 없거나 다르거나 전각이면 잡지 않음 (FR-006 : 줄여 쓴 표지는 인정하지 않음)
    assert pattern.findall("[E1] [E1-0000] ［E1-7f3a］ [E1, E2-7f3a]") == []
