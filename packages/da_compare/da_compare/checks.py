#----------------------------------------------------------------------
# 읽은 값이 서로 맞는지 · 여러 그림에 겹친 상품 (FR-002 · 009)
#----------------------------------------------------------------------
import difflib
import re
import statistics
from collections import Counter

from .amount import unit_size
from .types import Product

__all__ = ["mark_duplicates", "match_unit_prices", "find_outliers", "list_price_warning"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
UNIT_GAP = 0.05                         # 화면의 단위 가격과 이만큼 넘게 다르면 이상함
OUTLIER_TIMES = 5                       # 가운뎃값의 5배 · 5분의 1
USUAL_UNITS = (100, 1)                  # 100g당 · 100ml당 · 1개당
MIN_SAME_UNIT = 3                       # 이만큼의 상품이 함께 쓰면, 가장 많은 단위가 아니어도 실제로 쓰는 단위로 봄
MIN_FOR_OUTLIER = 4                     # 이보다 적으면 무엇이 튀는 값인지 알 수 없음
SAME_NAME = 0.8                         # 이름이 이만큼 닮으면 같은 상품 (글자를 하나둘 다르게 읽는 일이 잦음)
SAME_NAME_NO_REVIEWS = 0.92             # 리뷰 수로 확인할 수 없으면 더 엄하게
# 화면의 단위 가격이 몇 g(개) 당인지는 읽지 않으므로, 흔히 쓰는 단위 가운데 하나라도 맞으면 맞는 것으로 봄
SCREEN_UNITS = {"g": (100, 10, 1, 1000), "ml": (100, 10, 1, 1000)}
SCREEN_COUNTS = (1, 10, 100)


def _plain(name:str)->str:
    return re.sub(r"[\s,.]+", "", name).lower()


#----------------------------------------------------------------------
# 앞 그림에 나온 상품이면 duplicate_of 를 적음 => 같은 그림 안의 비슷한 상품은 서로 다른 것으로 봄
#----------------------------------------------------------------------
def mark_duplicates(products:list[Product]):
    for product in products:
        product.duplicate_of = None
    for index, product in enumerate(products):
        if product.price is None:
            continue
        for other in products[:index]:
            is_same_numbers = other.price == product.price and other.reviews == product.reviews
            is_same_amount = (other.amount is None) == (product.amount is None) and (other.amount is None or other.amount.value == product.amount.value)
            if other.image == product.image or other.duplicate_of is not None or not is_same_numbers or not is_same_amount:
                continue
            ratio = difflib.SequenceMatcher(None, _plain(other.name), _plain(product.name)).ratio()
            limit = SAME_NAME if product.reviews is not None else SAME_NAME_NO_REVIEWS
            if ratio >= limit:
                product.duplicate_of = other.no
                break


# 화면의 단위 가격이 몇 g(개) 당인지 -out: 100 · 10 … , 0 = 어느 것과도 안 맞음, None = 견줄 값이 없음
def _screen_unit(product:Product)->int | None:
    if product.unit_price is None or product.amount is None or product.price is None:
        return None
    for size in SCREEN_UNITS.get(product.amount.base, SCREEN_COUNTS):
        expected = product.price / product.amount.value * size
        if abs(expected - product.unit_price) <= max(product.unit_price * UNIT_GAP, 1):
            return size
    return 0


#----------------------------------------------------------------------
# 가격 ÷ 용량을 화면의 단위 가격과 견주기
# => 가격에서 0 이 하나 빠지면 '100g당' 대신 '1kg당' 과 맞아 버림. 그래서 이 목록에서 많이 쓰인 단위로만 맞는 것으로 봄
# -in : products = 같은 단위의 상품들
# -out: (set = 맞지 않는 상품의 번호, set = 맞는 상품의 번호). 단위 가격이 안 보이는 상품은 어느 쪽에도 없음
#----------------------------------------------------------------------
def match_unit_prices(products:list[Product])->tuple[set, set]:
    units:dict = {}
    for product in products:
        unit = _screen_unit(product)
        if unit is not None:
            units[product.no] = unit
    counts = Counter(unit for unit in units.values() if unit != 0)
    if len(counts) == 0:
        return set(units), set()
    order = list(SCREEN_UNITS["g"]) + [size for size in SCREEN_COUNTS if size not in SCREEN_UNITS["g"]]
    # 가장 많은 단위 (수가 같으면 흔한 단위). 여러 상품이 함께 쓴 다른 단위도 받아들임
    common = max(counts, key=lambda unit: (counts[unit], -order.index(unit)))
    allowed = {unit for unit, count in counts.items() if count >= MIN_SAME_UNIT}
    if counts[common] >= 2 or common in USUAL_UNITS:        # 혼자뿐인데 드문 단위와 맞으면 가격을 잘못 읽었을 수 있음
        allowed.add(common)
    matched = {no for no, unit in units.items() if unit in allowed}
    return set(units) - matched, matched


#----------------------------------------------------------------------
# 단위 가격이 혼자 튀는 상품의 번호
# -in : costs = {번호: 단위 가격}  (같은 단위끼리)
#----------------------------------------------------------------------
def find_outliers(costs:dict)->set:
    if len(costs) < MIN_FOR_OUTLIER:
        return set()
    middle = statistics.median(costs.values())
    return {no for no, cost in costs.items() if cost > middle * OUTLIER_TIMES or cost < middle / OUTLIER_TIMES}


# 할인 전 가격이 이상함 => 0단계에서 틀린 것은 가격이 아니라 할인 전 가격이었으므로 표시만 함
def list_price_warning(product:Product)->str:
    if product.list_price is not None and product.price is not None and product.list_price <= product.price:
        return "할인 전 가격을 잘못 읽은 것 같음"
    return ""
