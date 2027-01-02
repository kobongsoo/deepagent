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
from collections import Counter

from da_core import SearchHit

from .citation import CITATION_GROUP, CITATION_PATTERN, _split_units

__all__ = ["cited_pieces", "marked_hits", "nearest_pieces"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
MAX_PIECES_PER_DOC = 4              # 문서 하나에서 보일 조각 수
MAX_PIECE_CHARS = 4000              # 조각 하나의 글자 수
MAX_NEAR_PIECES = 3                 # [bong][2027-01-01] 문장 하나를 눌렀을 때 보일 조각 수 (FR-039)
NEAR_RATIO = 0.8                    # 가장 가까운 조각 점수의 이만큼은 되어야 함께 보임
CLOSE_RATIO = 0.5                   # 문장의 글자가 이만큼은 조각에 있어야 '맞는 조각' 으로 봄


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
            pieces.append(_to_piece(hit))
    return pieces


# [bong][2027-01-01] 조각 → 화면에 보일 값
def _to_piece(hit:SearchHit)->dict:
    # 조각 머리의 '[문서 이름 > 절]' 줄은 화면에 따로 나오므로 뺌
    lines = [line for line in hit.text.split("\n") if not (line.startswith(f'[{hit.title}') and line.rstrip().endswith("]"))]
    text = re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()
    return {"doc_id": hit.doc_id, "section_path": " > ".join(hit.path), "page": hit.page_from, "text": text[:MAX_PIECE_CHARS]}


#----------------------------------------------------------------------
# [bong][2027-01-01] 누른 문장과 가까운 조각들 (DA-010 FR-039) => 저장할 글의 번호는 문서까지만 가리켜, 글자를 견주어 고름
# - 여러 조각에 흔한 글자('교육', 'AI')는 적게, 드문 글자('1,073억')는 크게 셈
# -in : near = '시장은 2021년 1,073억 달러에서 …' (번호 앞의 문장), doc_id = 'f_…', found = 이번 질문에서 찾은 조각들
# -out: (pieces:list[dict], is_close:bool) = 가까운 차례의 조각들, 첫 조각이 문장과 충분히 겹치는지 (겹치는 것이 없으면 ([], False))
#----------------------------------------------------------------------
def nearest_pieces(near:str, doc_id:str, found:list[SearchHit])->tuple[list[dict], bool]:
    # 1) 이 문서의 조각들 (같은 글은 하나로)
    candidates = list({hit.text: hit for hit in found if hit.doc_id == doc_id}.values())
    pairs_of = [_pairs(hit.text) for hit in candidates]
    counts = Counter(pair for pairs in pairs_of for pair in pairs)      # 글자 묶음마다 몇 조각에 있는지
    wanted = _pairs(CITATION_GROUP.sub("", near))
    # 2) 겹치는 글자로 점수 매기기
    scored:list = []
    for hit, pairs in zip(candidates, pairs_of):
        shared = wanted & pairs
        if len(shared) > 0:
            scored.append((sum(1 / counts[pair] for pair in shared), len(shared), hit))
    if len(scored) == 0:
        return [], False
    # 3) 가장 가까운 것과, 점수가 비슷한 것
    scored.sort(key=lambda row: row[0], reverse=True)
    best_score, best_shared, _ = scored[0]
    pieces = [_to_piece(hit) for score, _, hit in scored[:MAX_NEAR_PIECES] if score >= best_score * NEAR_RATIO]
    return pieces, best_shared >= len(wanted) * CLOSE_RATIO
