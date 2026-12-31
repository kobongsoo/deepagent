#----------------------------------------------------------------------
# 답이 실제로 본 조각 찾기 (DA-010 FR-024)
# - 왜 : 답의 근거 번호 [d_…] 는 문서까지만 가리켜, 화면이 같은 문서의 엉뚱한 조각을 보여 줬음 ('3일' 의 근거로 '부 칙' 이 열림)
# - 답 전용 단계가 쓴 답 : 모델이 붙인 표지 [E2-7f3a] 가 조각을 가리키므로 그대로 씀
# - 에이전트가 바로 쓴 답 : 표지가 없어, 번호가 붙은 문장과 글자가 가장 많이 겹치는 조각을 고름
#----------------------------------------------------------------------

#--------------------------------------------------------------------------------
# 호출 예시
# from da_agent.cited_pieces import cited_pieces, marked_hits
# hits = marked_hits(raw_text='3일이다 [E2-7f3a]', hits=hits, nonce='7f3a')
# pieces = cited_pieces(answer='3일이다 [d_…]', marked=hits, found=scope.hits)
# => [{'doc_id': 'd_…', 'section_path': '3. 숙박비', 'page': None, 'text': '…'}]
#--------------------------------------------------------------------------------
import re

from da_core import SearchHit

from .citation import CITATION_GROUP, CITATION_PATTERN, _split_units

__all__ = ["cited_pieces", "marked_hits"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
MAX_PIECES_PER_DOC = 4              # 문서 하나에서 보일 조각 수
MAX_PIECE_CHARS = 4000              # 조각 하나의 글자 수


# 모델이 쓴 글의 표지가 가리키는 조각들 (나온 순서, 겹치면 하나) => 표지 번호 = hits 의 차례 (_number_evidence)
def marked_hits(raw_text:str, hits:list[SearchHit], nonce:str)->list[SearchHit]:
    marked:list = []
    for number in re.findall(rf"\bE(\d+)-{nonce}", raw_text):
        index = int(number) - 1
        if 0 <= index < len(hits) and hits[index] not in marked:
            marked.append(hits[index])
    return marked


# 견줄 글자 두 개씩 묶음 (띄어쓰기 · 기호 빼고) '휴가 3일' → {'휴가','가3','3일'}
def _pairs(text:str)->set:
    letters = re.sub(r"[^0-9A-Za-z가-힣]", "", text)
    return {letters[index:index + 2] for index in range(len(letters) - 1)}


# 문서 하나에서, 번호가 붙은 문장마다 가장 많이 겹치는 조각
def _closest_hits(answer:str, doc_id:str, found:list[SearchHit])->list[SearchHit]:
    candidates = [hit for hit in found if hit.doc_id == doc_id]
    closest:list = []
    for unit in _split_units(answer):
        if doc_id not in unit:
            continue
        unit_pairs = _pairs(CITATION_GROUP.sub("", unit))
        best_hit, best_count = None, 0
        for hit in candidates:
            count = len(unit_pairs & _pairs(hit.text))
            if count > best_count:
                best_hit, best_count = hit, count
        if best_hit is not None and best_hit not in closest:
            closest.append(best_hit)
    return closest


#----------------------------------------------------------------------
# 답에 나온 문서마다 보여 줄 조각들
# -in : answer = 화면에 나갈 답, marked = marked_hits 결과 (없으면 []), found = 이번 질문에서 찾은 조각들
# -out: pieces:list[dict] = {'doc_id', 'section_path', 'page', 'text'} (찾은 조각이 없는 문서는 빠짐)
#----------------------------------------------------------------------
def cited_pieces(answer:str, marked:list[SearchHit], found:list[SearchHit])->list[dict]:
    pieces:list = []
    for doc_id in dict.fromkeys(CITATION_PATTERN.findall(answer)):
        if doc_id.startswith("m_"):                     # 문서중앙화 => 권한을 다시 묻지 않는 화면에 글을 넘기지 않음 (FR-006)
            continue
        hits = [hit for hit in marked if hit.doc_id == doc_id]
        if len(hits) == 0:
            hits = _closest_hits(answer=answer, doc_id=doc_id, found=found)
        for hit in hits[:MAX_PIECES_PER_DOC]:
            # 조각 머리의 '[문서 이름 > 절]' 줄은 화면에 따로 나오므로 뺌
            lines = [line for line in hit.text.split("\n") if not (line.startswith(f'[{hit.title}') and line.rstrip().endswith("]"))]
            text = re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()
            pieces.append({"doc_id": doc_id, "section_path": " > ".join(hit.path), "page": hit.page_from, "text": text[:MAX_PIECE_CHARS]})
    return pieces
