#----------------------------------------------------------------------
# 인용 검사 — 답에 적힌 doc_id 가 실제 도구 결과에 있었는지 코드로 확인
# - 모델을 다시 부르지 않는다. 문서가 실재하는지만 보고, 내용이 맞는지까지는 보장하지 않는다
#----------------------------------------------------------------------
import re

from da_core import Evidence

__all__ = ["check_citations"]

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
