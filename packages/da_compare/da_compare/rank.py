#----------------------------------------------------------------------
# 순위와 후보 3개 (FR-011 ~ 015) — 숫자로만 계산한다. 모델을 부르지 않으며 같은 표에서는 늘 같은 결과가 나온다
#
# 호출 예시
# result = compare_products(products=products, min_reviews=10)
# result.picks[0].kind, result.picks[0].no, result.picks[0].reason
#----------------------------------------------------------------------
import re
import statistics
from collections import Counter

from .amount import unit_label, unit_size
from .checks import find_outliers, list_price_warning, mark_duplicates, match_unit_prices
from .types import CompareResult, Pick, Product

__all__ = ["compare_products", "compare_prices", "CHECK_REASONS"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
PRIOR_REVIEWS = 50                      # 평점을 목록 평균 쪽으로 당기는 힘 (리뷰가 50개면 평균과 반반)
NOT_MATCHING = "확인 필요: 적힌 단위 가격과 맞지 않음"
OUTLIER = "확인 필요: 다른 상품보다 5배 넘게 비싸거나 쌈"
CHECK_REASONS = (NOT_MATCHING, OUTLIER)  # 사용자가 [값이 맞음]을 누르면 풀리는 까닭

# [bong][2026-12-27] 이름에 있으면 본품이 아닌 것으로 봄 (compare_prices 만 씀)
SIDE_WORDS = ("케이스", "커버", "필름", "거치대", "파우치", "충전기", "키보드", "스트랩", "대여", "렌탈", "삽니다", "구합니다", "매입")


# 배송비까지 더한 값 (모르면 상품 값만)
def _total(product:Product)->int:
    return product.price + (product.delivery or 0)


# 견주기 전에 뺄 까닭 (없으면 '')
def _early_reason(product:Product)->str:
    if product.is_removed:
        return "직접 뺌"
    if product.duplicate_of is not None:
        return "앞 그림과 겹침"
    if product.price is None:
        return "가격을 못 읽음"
    if product.is_cut and "price" not in product.edited:
        return "화면 끝에서 잘림"
    return ""


#----------------------------------------------------------------------
# 견줄 단위 정하기 => 가장 많은 단위. 절반도 안 되면 '' (상품 값 그대로 견줌)
#----------------------------------------------------------------------
def _choose_base(products:list[Product])->str:
    counts = Counter(product.amount.base for product in products if product.amount is not None)
    if len(counts) == 0:
        return ""
    base, count = counts.most_common(1)[0]
    return base if count * 2 >= len(products) else ""


#----------------------------------------------------------------------
# 상품 견주기
# -in : products = 읽은 상품 모두 (duplicate_of 를 여기서 다시 적음), min_reviews = 이보다 적으면 후보에서 뺌
# -option : price_weight = 종합 추천에서 가격 순위의 비중 (0 = 평점만 ~ 1 = 가격만), skip_ads = True 면 광고 상품을 후보에서 뺌
# -out: CompareResult
#----------------------------------------------------------------------
def compare_products(products:list[Product], min_reviews:int, price_weight:float=0.5, skip_ads:bool=False)->CompareResult:
    result = CompareResult()
    mark_duplicates(products)

    # 1) 값이 없거나 겹친 것 빼기
    left:list = []
    for product in products:
        reason = _early_reason(product)
        if reason == "" and skip_ads and product.is_ad:
            reason = "광고"
        if reason != "":
            result.excluded[product.no] = reason
            continue
        warning = list_price_warning(product)
        if warning != "":
            result.warnings[product.no] = warning
        left.append(product)
    if len(left) == 0:
        return result

    # 2) 같은 단위로 맞추기
    base = _choose_base(left)
    same_unit:list = []
    if base == "":
        result.notes.append("용량을 알 수 없는 상품이 많아 상품 값 그대로 견줬습니다")
        same_unit = left
        costs = {product.no: float(_total(product)) for product in left}
        plain_costs = {product.no: float(product.price) for product in left}
    else:
        result.unit_text = unit_label(base)
        for product in left:
            if product.amount is None:
                result.excluded[product.no] = "용량을 모름"
            elif product.amount.base != base:
                result.excluded[product.no] = f'단위가 다름 ({unit_label(product.amount.base)})'
            else:
                same_unit.append(product)
        costs = {product.no: _total(product) / product.amount.value * unit_size(base) for product in same_unit}
        plain_costs = {product.no: product.price / product.amount.value * unit_size(base) for product in same_unit}
    result.unit_costs = costs

    # 3) 이상한 값 빼기 (사용자가 가격을 고쳤거나 맞다고 한 것은 믿음). 튀는 값은 배송비를 뺀 값으로 봄
    # 화면의 단위 가격과 맞은 상품은 이미 두 번 확인된 것이라 튀는 값이어도 믿음
    mismatches, matched = match_unit_prices(same_unit)
    outliers = find_outliers(plain_costs) - matched
    usable:list = []
    for product in same_unit:
        is_trusted = product.is_confirmed or "price" in product.edited
        if not is_trusted and base != "" and product.no in mismatches:
            result.excluded[product.no] = NOT_MATCHING
        elif not is_trusted and base != "" and product.no in outliers:
            result.excluded[product.no] = OUTLIER
        elif product.rating is None or product.reviews is None:
            result.excluded[product.no] = "평점이나 리뷰 수가 없음"
        elif product.reviews < min_reviews:
            result.excluded[product.no] = f'리뷰 {min_reviews}개 미만'
        else:
            usable.append(product)
    result.compared = len(usable)
    if len(usable) == 0:
        return result

    result.picks = _pick(products=usable, costs=costs, unit_text=result.unit_text, price_weight=price_weight)
    if any(product.delivery is None for product in usable):
        result.notes.append("배송비가 안 보인 상품은 상품 값만으로 견줬습니다")
    return result


#----------------------------------------------------------------------
# [bong][2026-12-27] 가격만으로 견주기 => 중고 거래처럼 평점 · 리뷰 수가 없는 곳 (DA-028 FR-012). 싼 것부터 셋
# - 실제 중고나라에서 광고 · 케이스 · 대여가 가장 싼 것으로 뽑혀 (2026-12-27) => 광고는 늘 빼고, 찾는 말과 가까운 이름만 견줌
# -in : products = 읽은 상품 모두, query = 찾는 말 '아이패드 8세대'
# -out: CompareResult
#----------------------------------------------------------------------
def compare_prices(products:list[Product], query:str="")->CompareResult:
    result = CompareResult()
    mark_duplicates(products)

    # 1) 견줄 수 없는 것 빼기
    left:list = []
    for product in products:
        reason = _early_reason(product)
        if reason == "" and product.is_ad:
            reason = "광고"
        if reason == "" and _is_side_item(name=product.name, query=query):
            reason = "부속품이나 대여 · 삽니다 글로 보임"
        if reason != "":
            result.excluded[product.no] = reason
            continue
        left.append(product)

    # 2) 찾는 말과 가장 가까운 것들만 남김
    usable = _closest(products=left, query=query)
    for product in left:
        if product not in usable:
            result.excluded[product.no] = "찾는 말과 이름이 다름"
    result.compared = len(usable)

    # 3) 싼 것부터 셋
    usable.sort(key=lambda product: (_total(product), product.no))
    for rank, product in enumerate(usable[:3], start=1):
        kind = "가장 싼 것" if rank == 1 else f'{rank}번째로 싼 것'
        result.picks.append(Pick(kind=kind, no=product.no, reason=f'가격 {len(usable)}개 가운데 {rank}번째로 쌈'))
    result.notes.append("평점 없이 가격만 견줬습니다. 싼 것은 부속품 · 고장품이거나 미끼 값일 수 있으니 상품 화면을 꼭 보세요")
    return result


# '아이패드 8세대 케이스' → True, '아이패드 8세대 + 케이스' → False (덤으로 주는 것). 찾는 말에 든 낱말은 봐줌
def _is_side_item(name:str, query:str)->bool:
    main_part = name.partition("+")[0]
    return any(word in main_part and word not in query for word in SIDE_WORDS)


# 찾는 말이 그대로 든 것 → 없으면 낱말이 모두 든 것 → 그것도 없으면 전부
def _closest(products:list[Product], query:str)->list[Product]:
    phrase = _plain(query)
    words = [_plain(word) for word in query.split()]
    same_phrase = [product for product in products if phrase in _plain(product.name)]
    if len(same_phrase) > 0:
        return same_phrase
    all_words = [product for product in products if all(word in _plain(product.name) for word in words)]
    return all_words if len(all_words) > 0 else list(products)


def _plain(text:str)->str:
    return re.sub(r"[\W_]+", "", text).lower()


#----------------------------------------------------------------------
# 후보 3개 고르기 => 이미 나온 상품이면 다음 순위
# -in : costs = {번호: 단위 가격}, unit_text = '100g당' | ''
#----------------------------------------------------------------------
def _pick(products:list[Product], costs:dict, unit_text:str, price_weight:float)->list[Pick]:
    # 1) 평점을 목록 평균 쪽으로 당김 => 리뷰가 적을수록 많이 당겨짐
    average = statistics.mean(product.rating for product in products)
    fair:dict = {}
    for product in products:
        fair[product.no] = (product.rating * product.reviews + average * PRIOR_REVIEWS) / (product.reviews + PRIOR_REVIEWS)

    # 2) 가격 순위 · 평점 순위 (같은 값이면 같은 순위)
    price_ranks:dict = {}; rating_ranks:dict = {}
    for product in products:
        price_ranks[product.no] = 1 + sum(cost < costs[product.no] for no, cost in costs.items() if no in fair)
        rating_ranks[product.no] = 1 + sum(other > fair[product.no] for other in fair.values())

    # 3) 세 가지 차례. 마지막 번호는 값이 모두 같을 때도 차례가 흔들리지 않게
    orders = [("종합 추천", sorted(products, key=lambda product: (price_weight * price_ranks[product.no] + (1 - price_weight) * rating_ranks[product.no], costs[product.no], product.no))),
              ("가장 싼 것", sorted(products, key=lambda product: (costs[product.no], -fair[product.no], product.no))),
              ("평이 좋은 것", sorted(products, key=lambda product: (-fair[product.no], costs[product.no], product.no)))]
    picks:list = []
    chosen:set = set()
    price_name = f'{unit_text} 가격' if unit_text != "" else "가격"
    for kind, order in orders:
        if order[0].no in chosen:                       # 가장 싼 것이 이미 종합 추천이면 '그다음으로 싼 것'
            kind = "그다음으로 " + kind.removeprefix("가장 ")
        for product in order:
            if product.no in chosen:
                continue
            chosen.add(product.no)
            reason = (f'{price_name} {len(products)}개 가운데 {price_ranks[product.no]}번째로 쌈 · 평점 {rating_ranks[product.no]}번째'
                      f' (리뷰 {product.reviews:,}개를 감안한 평점 {fair[product.no]:.2f})')
            picks.append(Pick(kind=kind, no=product.no, reason=reason))
            break
    return picks
