#----------------------------------------------------------------------
# 인용 내용 검사 시험 — 답의 값이 인용한 근거 글에 있는지 (DA-022)
# - 실행 : .venv/bin/python -m pytest -q tests/test_citation_content.py
#----------------------------------------------------------------------
from da_agent.citation import check_citation_content
from da_core import SearchHit

A, B = "d_00000000000000a1", "d_00000000000000b2"


def _hit(doc_id:str, text:str, title:str="여비규정")->SearchHit:
    return SearchHit(chunk_id=f'{doc_id}:0', doc_id=doc_id, title=title, text=text)


def _check(answer:str, hits:list, question:str="숙박비 한도는?"):
    return check_citation_content(answer=answer, hits=hits, question=question)


# 근거에 없는 값
def test_mismatch():
    assert _check(f'1박 12만원입니다 [{A}].', [_hit(A, "1박 10만원")]) == (False, 1, ["12만원"])


def test_same_value():
    for text in ["10만 원", "십만원", "100,000원"]:
        assert _check(f'1박 {text}입니다 [{A}].', [_hit(A, "1박 100,000원")]) == (True, 1, [])


# 질문에 있던 값은 보지 않음
def test_value_in_question():
    answer = f'15만원은 한도 10만원을 넘습니다 [{A}].'
    assert _check(answer, [_hit(A, "1박 10만원")], question="15만원 써도 돼?") == (True, 1, [])


# 인용하지 않은 다른 근거에만 있음
def test_value_in_other_document():
    hits = [_hit(A, "1박 10만원"), _hit(B, "1박 12만원")]
    assert _check(f'1박 12만원입니다 [{A}].', hits) == (False, 1, ["12만원"])
    assert _check(f'1박 12만원입니다 [{A}] [{B}].', hits) == (True, 1, [])
    assert _check(f'1박 12만원입니다 [{A}, {B}].', hits) == (True, 1, [])


# 같은 문서의 조각이 여럿이면 어느 조각에 있어도 됨, 제목의 값도 근거
def test_many_hits_of_one_document():
    hits = [_hit(A, "1박 10만원"), _hit(A, "식비 2만원", title="여비규정(2026.3.1.)")]
    assert _check(f'식비는 2만원이고 2026년 3월 1일부터입니다 [{A}].', hits) == (True, 2, [])


# 번호는 앞 문장에 붙음. 마침표 뒤에 온 번호도 앞 문장 것. 날짜의 마침표는 문장 끝이 아님
def test_sentences():
    hits = [_hit(A, "그 밖은 7만원"), _hit(B, "서울은 10만원, 2026. 3. 1. 시행")]
    assert _check(f'7만원이다 [{A}]. 단, 서울은 10만원이다 [{B}].', hits) == (True, 2, [])
    assert _check(f'7만원이다. [{A}] 단, 서울은 10만원이다. [{B}]', hits) == (True, 2, [])
    assert _check(f'서울은 7만원이다 [{B}]. 그 밖은 10만원이다 [{A}].', hits) == (False, 2, ["7만원", "10만원"])
    assert _check(f'2026. 3. 1. 부터 10만원이다 [{B}].', hits) == (True, 2, [])


# 번호가 없는 문장은 보지 않음
def test_uncited_sentence():
    assert _check(f'대략 99만원입니다.\n1박 10만원입니다 [{A}].', [_hit(A, "1박 10만원")]) == (True, 1, [])
    assert _check("1박 99만원입니다.", [_hit(A, "1박 10만원")]) == (None, 0, [])


# 표는 통째로, 번호가 표 바로 아래 줄에 있어도 표의 번호
def test_table():
    table = "| 지역 | 한도 |\n|---|---|\n| 서울 | 10만원 |\n| 그 밖 | 9만원 |"
    hits = [_hit(A, "서울 10만원 그 밖 7만원")]
    assert _check(f'{table}\n[{A}]', hits) == (False, 2, ["9만원"])
    assert _check(f'{table}\n\n[{A}]', hits) == (False, 2, ["9만원"])
    assert _check(table.replace("9만원 |", f'7만원 [{A}] |'), hits) == (True, 2, [])


# 근거 글이 없으면 확인 안 함 => 글이 없는 문서를 함께 달았고 있는 쪽에 값이 없으면 그것도 세지 않음
def test_no_text():
    assert _check(f'1박 12만원입니다 [{A}].', []) == (None, 0, [])
    assert _check("1박 12만원입니다 [f_0123456789abcdef].", [_hit(A, "1박 10만원")]) == (None, 0, [])
    assert _check(f'1박 12만원입니다 [{A}] [f_0123456789abcdef].', [_hit(A, "1박 10만원")]) == (None, 0, [])
    assert _check(f'1박 10만원입니다 [{A}] [f_0123456789abcdef].', [_hit(A, "1박 10만원")]) == (True, 1, [])


# 볼 값이 없는 답 · 찾지 못한 답
def test_nothing_to_check():
    assert _check(f'팀장이 승인합니다 [{A}].', [_hit(A, "팀장 승인")]) == (None, 0, [])
    assert _check(f'12만원은 문서에서 찾지 못했습니다 [{A}].', [_hit(A, "팀장 승인")]) == (None, 0, [])


# 같은 값을 여러 번 틀려도 목록에는 한 번. 문서 번호 속 숫자는 값이 아님
def test_repeated_mismatch():
    answer = f'- 12만원 [{A}]\n- 12만원 [{A}]'
    assert _check(answer, [_hit(A, "10만원")]) == (False, 2, ["12만원"])
