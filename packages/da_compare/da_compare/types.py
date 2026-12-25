#----------------------------------------------------------------------
# 상품 비교에서 주고받는 자료 (DA-027 5장)
# - 모두 메모리에만 둔다 => 파일로 적는 함수를 만들지 않는다 (FR-003)
#----------------------------------------------------------------------
from dataclasses import dataclass, field

__all__ = ["CompareError", "Amount", "Product", "Pick", "CompareResult"]


# 읽거나 견줄 수 없음 (글은 사용자에게 그대로 보임)
class CompareError(Exception):
    pass


# 상품의 용량 -예 : '2.5kg x 2개' → value 5000, base 'g'
@dataclass(frozen=True)
class Amount:
    value: float
    base: str                           # 'g' · 'ml' 또는 세는 말 '롤' · '매' · '개'
    text: str                           # 이름에 적힌 그대로 '2.5kg x 2개'


# 상품 하나. 화면에 없던 값은 None
@dataclass
class Product:
    no: int                             # 이 비교 안의 번호 (0부터)
    image: int                          # 몇 장째 (1부터)
    order: int                          # 그 그림에서 몇 번째 (1부터)
    name: str
    price: int | None = None
    list_price: int | None = None       # 할인 전 가격
    unit_price: float | None = None     # 화면에 적힌 단위 가격 (몇 g 당인지는 모름)
    delivery: int | None = None         # 배송비. 0 = 무료배송, None = 모름
    rating: float | None = None
    reviews: int | None = None
    is_ad: bool = False
    is_cut: bool = False                # 화면 끝에서 잘림
    amount: Amount | None = None
    edited: set = field(default_factory=set)        # 사용자가 고친 칸
    is_removed: bool = False            # 사용자가 뺌
    is_confirmed: bool = False          # 사용자가 '값이 맞음'을 누름
    duplicate_of: int | None = None     # 앞 그림에 이미 나온 상품의 번호


# 후보 하나
@dataclass(frozen=True)
class Pick:
    kind: str                           # '종합 추천' · '가장 싼 것' · '평이 좋은 것'
    no: int
    reason: str


# 견준 결과
@dataclass
class CompareResult:
    unit_text: str = ""                 # '100g당'. 상품 값 그대로 견줬으면 ''
    picks: list = field(default_factory=list)           # [Pick]
    compared: int = 0                   # 견준 상품 수
    excluded: dict = field(default_factory=dict)        # 번호 → 뺀 까닭
    warnings: dict = field(default_factory=dict)        # 번호 → 표시만 하는 까닭
    unit_costs: dict = field(default_factory=dict)      # 번호 → 단위 가격 (배송비를 더한 것)
    notes: list = field(default_factory=list)           # 화면에 보일 알림
