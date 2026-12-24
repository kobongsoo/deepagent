#----------------------------------------------------------------------
# 검색 결과 줄이기 — 모델에 넘기기 전에 질문과 먼 조각을 뺌 (DA-001 T020c)
# - 왜 : 늘 앞 5개를 넘기면 같은 문서의 옆 조항(신청서류 · 처리 절차)도 함께 넘어가
#        모델이 묻지 않은 내용을 덧붙인다 (report/정답률평가_보고서_20261221.md "3차")
# - 두 가지 (설정으로 따로 켬):
#   1) 리랭커 점수 문턱 : 1위 점수 × 비율보다 낮은 조각을 뺌 (모델 호출 없음)
#   2) 관련 판정 : 조각마다 판정 서버에 '질문과 관련 있나' 를 물어 확률이 문턱보다 낮으면 뺌
# - 둘 다 앞 순위 몇 개(min_keep)는 늘 남긴다 => 필요한 조각을 모두 잃지 않게
#----------------------------------------------------------------------
from da_core import SearchHit

__all__ = ["cut_by_rerank", "keep_by_relevance", "merge_by_turn"]


#----------------------------------------------------------------------
# 리랭커 점수 문턱
# -in : hits = 리랭커 점수 순 조각들, keep_ratio = 0.1 (1위 점수의 10% 미만이면 뺌, 0 이면 끔)
# -in : min_keep = 2 (앞에서 이만큼은 점수와 관계없이 남김)
# -out: kept:list[SearchHit]
#----------------------------------------------------------------------
def cut_by_rerank(hits:list[SearchHit], keep_ratio:float, min_keep:int)->list[SearchHit]:
    if keep_ratio <= 0 or len(hits) == 0:
        return hits
    top_score = hits[0].score
    kept:list = []
    for index, hit in enumerate(hits):
        is_front = index < min_keep                         # 앞 순위는 늘 남김
        is_close = hit.score >= top_score * keep_ratio      # 1위와 점수 차이가 크지 않음
        is_speech = hit.start_ms is not None                # [bong][2026-12-24] 받아쓴 말은 틀린 글자가 많아 리랭커 점수를 믿지 않음 (UI-001 3단계)
        if is_front or is_close or is_speech:
            kept.append(hit)
    return kept


#----------------------------------------------------------------------
# [bong][2026-12-22] 두 검색 결과를 번갈아 합치기 (DA-001 T020d)
# => 리랭커 점수는 검색어마다 크기가 달라 점수로 섞으면 한쪽이 밀린다. 그래서 순위대로 번갈아 넣음
# -in : first = 모델 검색어의 결과, second = 사용자 질문 그대로의 결과 (각각 순위순)
# -out: merged:list[SearchHit] = 같은 조각 · 같은 본문은 앞에 나온 것 하나만
#----------------------------------------------------------------------
def merge_by_turn(first:list[SearchHit], second:list[SearchHit])->list[SearchHit]:
    in_turn:list = []
    for index in range(max(len(first), len(second))):
        if index < len(first):
            in_turn.append(first[index])
        if index < len(second):
            in_turn.append(second[index])

    merged:list = []
    seen_ids:set = set()
    seen_bodies:set = set()
    for hit in in_turn:
        is_same_body = hit.body_hash != "" and hit.body_hash in seen_bodies
        if hit.chunk_id in seen_ids or is_same_body:
            continue
        seen_ids.add(hit.chunk_id)
        seen_bodies.add(hit.body_hash)
        merged.append(hit)
    return merged


#----------------------------------------------------------------------
# 관련 판정 문턱
# -in : hits = 조각들 (검색 순위 순), probs = 같은 순서의 '관련 있나' 확률, threshold = 0.2
# -in : min_keep = 1 (모두 문턱 아래여도 앞에서 이만큼은 남김, 0 이면 모두 뺄 수 있음)
# -out: kept:list[SearchHit]
#----------------------------------------------------------------------
def keep_by_relevance(hits:list[SearchHit], probs:list[float], threshold:float, min_keep:int)->list[SearchHit]:
    assert len(hits) == len(probs), f'hits and probs differ'
    kept:list = []
    for index, hit in enumerate(hits):
        is_front = index < min_keep
        is_related = probs[index] >= threshold
        if is_front or is_related:
            kept.append(hit)
    return kept
