#----------------------------------------------------------------------
# 고른 상품이 화면의 어느 것인지 가리기 (DA-028 FR-006 · 007) — 브라우저 없이 글만 견줌
# - 그림에서 읽은 이름은 한두 글자가 틀릴 수 있다 => 가격과 숫자는 똑같고 이름은 거의 같아야 한다
#----------------------------------------------------------------------
import difflib
import re
from dataclasses import dataclass

__all__ = ["ShopItem", "find_item_link", "has_price", "is_same_name"]

SAME_NAME = 0.8                         # 이름이 이만큼 닮아야 같은 상품
ALIKE_NAME = 0.6                        # 가격 · 숫자가 같은 상품이 화면에 하나뿐일 때의 기준 (모델이 '홍로' 를 'hong로' 로 적는 일이 있음)


# 사용자가 고른 상품
@dataclass(frozen=True)
class ShopItem:
    name:str
    price:int


def _plain(name:str)->str:
    return re.sub(r"[\W_]+", "", name).lower()


# 숫자(용량 · 개수)는 하나라도 다르면 다른 상품
def is_same_name(left:str, right:str, enough:float=SAME_NAME)->bool:
    if re.findall(r"\d+", left) != re.findall(r"\d+", right):
        return False
    return difflib.SequenceMatcher(None, _plain(left), _plain(right)).ratio() >= enough


# [bong][2026-12-27] 화면에서 '…' 로 잘린 이름 => 보이는 앞부분만 견줌. 마지막 숫자는 잘렸을 수 있음 ('25…' 는 '256' 일 수 있음)
def _is_cut_name(cut:str, full:str, enough:float)->bool:
    seen = re.sub(r"(\.{2,}|…)\s*$", "", cut)
    if seen == cut or len(_plain(seen)) < 6:            # 잘리지 않았거나 너무 짧아 가릴 수 없음
        return False
    seen_numbers = re.findall(r"\d+", seen)
    full_numbers = re.findall(r"\d+", full)[:len(seen_numbers)]
    if len(full_numbers) < len(seen_numbers) or seen_numbers[:-1] != full_numbers[:-1]:
        return False
    if len(seen_numbers) > 0 and not full_numbers[-1].startswith(seen_numbers[-1]):
        return False
    front = _plain(full)[:len(_plain(seen))]
    return difflib.SequenceMatcher(None, _plain(seen), front).ratio() >= enough


# 글에 그 가격이 그대로 있는지 ('112,730원' 속의 12,730 은 아님)
def has_price(text:str, price:int)->bool:
    return any(re.search(rf"(?<![\d,.]){shown}(?!\d|,\d)", text) is not None for shown in {f'{price:,}', str(price)})


# 가격과 숫자가 같고 이름이 enough 만큼 닮은 링크 -out: {주소: 화면에 적힌 이름} (그림 링크와 글 링크가 같은 주소인 일이 흔함)
def _links_like(links:list[dict], item:ShopItem, enough:float)->dict[str, str]:
    found:dict = {}
    for link in links:
        if not has_price(text=link["near"], price=item.price):
            continue
        for line in link["lines"]:
            if is_same_name(line, item.name, enough=enough) or _is_cut_name(cut=item.name, full=line, enough=enough):
                found.setdefault(link["href"], line)
    return found


#----------------------------------------------------------------------
# 화면의 링크 가운데 고른 상품 찾기
# -in : links = [{'href': 주소, 'lines': [링크의 글 줄들], 'near': 링크를 감싼 상자의 글}]
# -out: (주소 | '', 화면에 적힌 이름, 맞는 상품 수) => 하나로 정할 수 없으면 주소가 ''
#----------------------------------------------------------------------
def find_item_link(links:list[dict], item:ShopItem)->tuple[str, str, int]:
    found = _links_like(links=links, item=item, enough=SAME_NAME)
    if len(found) == 0:                                 # 조금 덜 닮은 것까지 => 여럿이면 아래에서 멈춤
        found = _links_like(links=links, item=item, enough=ALIKE_NAME)
    if len(found) > 1:                                  # 비슷한 것이 여럿이면 글자까지 똑같은 것이 하나일 때만
        exact = {href: name for href, name in found.items() if _plain(name) == _plain(item.name)}
        if len(exact) != 1:
            return "", "", len(found)
        found = exact
    if len(found) == 0:
        return "", "", 0
    href, name = next(iter(found.items()))
    return href, name, 1
