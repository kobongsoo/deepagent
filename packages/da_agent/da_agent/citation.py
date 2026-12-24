#----------------------------------------------------------------------
# 인용 검사 — 답에 적힌 doc_id 가 실제 도구 결과에 있었는지 코드로 확인
# - 모델을 다시 부르지 않는다. 문서가 실재하는지만 보고, 내용이 맞는지까지는 보장하지 않는다
# - [bong][2026-12-25] 금액 · 날짜 · 퍼센트는 인용한 근거 글에 있는지까지 본다 (check_citation_content, DA-022)
#----------------------------------------------------------------------
import re

from da_core import Evidence, SearchHit

from .calculation import proven_results                                     # [bong][2026-12-25] 맞는 계산은 경고에서 뺌
from .korean_facts import evidence_facts, extract_facts, is_same_fact       # [bong][2026-12-25] DA-022
from .revise import NOT_FOUND_WORDS

__all__ = ["check_citations", "check_citation_content"]

# 'd_' 로 시작하는 값 (잘못 베낀 것도 잡으려고 넉넉하게)
# [bong][2026-12-19] 파일에서 바로 읽은 문서의 'f_' 추가 => 'f_name' 같은 코드 글은 빼려고 16진수 8자리 이상만
# [bong][2026-12-19] 문서중앙화 파일의 'm_' 추가 (DA-005 FR-018)
CITATION_PATTERN = re.compile(r"\bd_[0-9a-zA-Z]+|\b[fm]_[0-9a-fA-F]{8,}")


#----------------------------------------------------------------------
# -in : answer = '숙박비는 … [d_7e3dd15d5f2cfa40]'
# -in : known = 이 대화에서 도구가 돌려준 근거들
# -out: (cited:list[Evidence] = 인용한 문서의 근거, bad:list[str] = 도구 결과에 없던 id,
#        citation_ok:bool|None = 인용이 없으면 None)
#----------------------------------------------------------------------
def check_citations(answer:str, known:list[Evidence])->tuple:
    cited_ids:list = []
    for cited_id in CITATION_PATTERN.findall(answer):
        if cited_id not in cited_ids:
            cited_ids.append(cited_id)

    known_ids = set(evidence.doc_id for evidence in known)      # 실제로 본 문서 id
    cited:list = []
    bad:list = []
    for cited_id in cited_ids:
        if cited_id not in known_ids:
            bad.append(cited_id)
            continue
        for evidence in known:
            if evidence.doc_id == cited_id:
                cited.append(evidence)

    citation_ok = None
    if len(cited_ids) > 0:
        citation_ok = len(bad) == 0
    return cited, bad, citation_ok


#==============================================================
# [bong][2026-12-25] 인용 내용 검사 (DA-022)
#==============================================================
# 근거 번호 묶음 '[d_…, d_…]' => 값을 뽑기 전에 지움 (번호 속 숫자가 값으로 보이지 않게)
CITATION_GROUP = re.compile(r"\[[^\[\]\n]*(?:\bd_[0-9a-zA-Z]+|\b[fm]_[0-9a-fA-F]{8,})[^\[\]\n]*\]")
# 문장 끝 : 글자 · 괄호 · % 뒤의 마침표만 (숫자 뒤 마침표는 '2026. 3. 1.' 일 수 있음). 바로 뒤가 근거 번호면 그 번호까지 한 문장
SENTENCE_END = re.compile(r"(?<=[가-힣A-Za-z)\]%][.!?])[ \t]+(?!\[)")


#----------------------------------------------------------------------
# 답을 견줄 단위로 나누기 => 문장마다 하나, 표는 통째로 하나 (번호가 표 맨 끝이나 바로 아래 줄에만 붙으므로)
# -in : answer = '7만원이다 [d_a]. 서울은 10만원이다 [d_b].' -out: units:list[str]
#----------------------------------------------------------------------
def _split_units(answer:str)->list[str]:
    units:list = []
    table:list = []                                             # 모으는 중인 표의 줄들
    for line in answer.split("\n"):
        stripped = line.strip()
        if stripped.startswith("|"):
            table.append(stripped)
            continue
        if len(table) > 0:
            if stripped == "":                                  # 표와 번호 사이의 빈 줄
                continue
            is_only_citation = CITATION_GROUP.sub("", stripped).strip(" .") == ""
            if is_only_citation:
                table.append(stripped)
            units.append("\n".join(table))
            table = []
            if is_only_citation:
                continue
        units.extend(SENTENCE_END.split(stripped))
    if len(table) > 0:
        units.append("\n".join(table))
    return units


#----------------------------------------------------------------------
# 답의 금액 · 날짜 · 퍼센트가 인용한 근거 글에 있는지 => 있는지만 봄. 서울과 그 밖의 값을 바꿔 쓴 것은 잡지 못함
# [bong][2026-12-25] 답에 적은 계산식이 맞으면 그 결과는 근거에 없어도 경고하지 않음 (사용자가 정함)
# -in : answer = '1박 12만원입니다 [d_7e3d…]', hits = 답을 쓸 때 본 조각들 (글이 있는 것), question = 사용자 질문
# -out: (is_right:bool|None = 견준 값이 없으면 None, checked:int = 견준 값 수, mismatches:list[str] = 근거에 없는 값 ['12만원'])
#----------------------------------------------------------------------
def check_citation_content(answer:str, hits:list[SearchHit], question:str)->tuple[bool | None, int, list[str]]:
    checked:int = 0
    mismatches:list = []
    if len(answer) < 80 and any(word in answer for word in NOT_FOUND_WORDS):       # '찾지 못했습니다' 는 볼 것이 없음
        return None, 0, []

    # 1) 문서마다 근거 글 모으기 (제목 · 절 이름의 날짜도 근거)
    text_by_doc:dict = {}
    for hit in hits:
        text_by_doc[hit.doc_id] = "\n".join([text_by_doc.get(hit.doc_id, ""), hit.title, " > ".join(hit.path), hit.text])
    question_facts = evidence_facts(question)
    facts_by_doc:dict = {}                                      # 인용한 문서의 값만 뽑음 (같은 문서는 한 번)
    for doc_id in set(CITATION_PATTERN.findall(answer)):
        if doc_id in text_by_doc:
            facts_by_doc[doc_id] = evidence_facts(text_by_doc[doc_id])

    # 2) 답에 적은 계산식 가운데 맞는 것의 결과 => 식이 번호 없는 줄에 있기도 해서 답 전체에서 찾음
    cited_facts:list = []
    for facts in facts_by_doc.values():
        cited_facts.extend(facts)
    calculated = proven_results(text=CITATION_GROUP.sub(" ", answer), known_facts=question_facts + cited_facts)

    # 3) 문장마다 견주기
    for unit in _split_units(answer):
        cited_ids = set(CITATION_PATTERN.findall(unit))
        cited_with_text = [doc_id for doc_id in cited_ids if doc_id in text_by_doc]
        if len(cited_with_text) == 0:                           # 번호가 없거나, 글을 가지고 있지 않은 근거
            continue
        known_facts:list = []
        for doc_id in cited_with_text:
            known_facts.extend(facts_by_doc[doc_id])
        for fact in extract_facts(CITATION_GROUP.sub(" ", unit)):
            if any(is_same_fact(fact, asked) for asked in question_facts):      # 질문에 있던 값을 되풀이
                continue
            is_known = any(is_same_fact(fact, known) for known in known_facts)
            if not is_known and any(is_same_fact(fact, result) for result in calculated):      # 맞게 계산한 값
                continue
            is_unsure = len(cited_with_text) < len(cited_ids)   # 글이 없는 근거에 있을 수도 있음
            if not is_known and is_unsure:
                continue
            checked += 1
            if not is_known and fact.text not in mismatches:
                mismatches.append(fact.text)
    if checked == 0:
        return None, 0, []
    return len(mismatches) == 0, checked, mismatches
