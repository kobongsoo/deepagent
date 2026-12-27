#----------------------------------------------------------------------
# 쇼핑 레시피의 고르기 (DA-028) — 검색 결과 그림을 읽어 견주고, 후보 3개를 보여 번호로 고르게 함
# - 화면 레시피 블록(da_web_form)과 상품 비교 블록(da_compare)은 서로를 모른다. 여기서 잇는다
# - 그림은 메모리에만 두고, 상품 이름과 가격은 기록에 남기지 않는다
#
# 호출 예시
# chooser = ShopChooser(config=config, read_line=input, show=print)
# item = chooser(picture)                               # 그림(PNG 내용) → ShopItem | None(담지 않음)
#----------------------------------------------------------------------
import re
import time

from da_compare import CompareError, ListReader, ReadStopped, Product, compare_prices, compare_products, find_amount, open_image
from da_web_form import ShopItem, StepStopped

from .compare_setup import compare_settings, rank_options
from .mpower_setup import is_internal_address

__all__ = ["ShopChooser", "shop_model_reason"]

MAX_PRICE_ITEMS = 30                    # [bong][2026-12-27] 가격만 견줄 때 읽을 상품 수 => 56개를 다 읽으니 93초 걸려 멈춘 것처럼 보였음
TELL_EVERY = 10                         # 이만큼 읽을 때마다 알림
MAX_TRIES = 3                           # 번호를 잘못 적었을 때 다시 묻는 횟수


# 그림을 보낼 수 있는 모델인지 -out: 안 되는 까닭 ('' 이면 됨)
def shop_model_reason(config:dict)->str:
    is_inside = is_internal_address(url=config["llm"]["base_url"], internal_hosts=config.get("mpower", {}).get("internal_hosts", []))
    return "" if is_inside else "생성 모델이 이 컴퓨터나 사내에 있지 않아 쇼핑 레시피를 쓸 수 없습니다 (쇼핑 화면의 그림이 밖으로 나갑니다)"


# [bong][2026-12-27] 모델이 이름 뒤에 가격 · 시간까지 이어 적은 것을 뗌 ('아이패드 8세대, 125000원, 3시간 전' → '아이패드 8세대')
# => 그 상품의 가격과 똑같은 수부터 뒤만 뗌. 남겨 두면 숫자가 달라 화면에서 상품을 찾지 못함
def without_tail(name:str, price:int | None)->str:
    if price is None:
        return name
    return re.sub(rf"(?<=\S)\s*,\s*(?:{price}|{price:,})(?:원)?(?:\s*,.*)?$", "", name)


class ShopChooser:

    # -in : read_line = 한 줄 받는 함수, show = 글 보이는 함수
    # -option : by_price = True 면 가격만으로 (평점이 없는 곳), has_cart = False 면 고른 상품의 화면만 엶 [bong][2026-12-27]
    # -option : check_stop = 멈춰야 하면 KeyboardInterrupt 를 냄, reader = 시험에서 바꿔 넣음
    def __init__(self, config:dict, read_line, show, check_stop=None, reader=None, by_price:bool=False, has_cart:bool=True):
        self.config = config
        self.read_line = read_line
        self.show = show
        self.check_stop = check_stop or (lambda: None)
        self.reader = reader
        self.by_price = by_price
        self.has_cart = has_cart
        self.query = ""                                 # 찾는 말. 값을 정한 뒤 부르는 쪽이 넣음 (가격만 견줄 때 씀)
        self.rank_options = rank_options(compare_settings(config))
        self.read_sec = 0.0                             # 읽고 견주는 데 걸린 시간
        self.calls = 0                                  # 모델을 부른 수

    def __call__(self, picture:bytes)->ShopItem | None:
        products = self._read(picture)
        if self.by_price:
            result = compare_prices(products=products, query=self.query)
        else:
            result = compare_products(products=products, **self.rank_options)
        if len(products) == 0:
            raise StepStopped("상품 목록을 찾지 못했습니다. 검색 결과가 없거나 다른 화면일 수 있습니다")
        if len(result.picks) == 0:
            raise StepStopped(f'상품 {len(products)}개를 읽었지만 견줄 수 있는 것이 없습니다 ({"광고 · 부속품이거나 가격이 안 보임" if self.by_price else "용량 · 평점 · 리뷰 수가 안 보임"})')
        self.show(f'상품 {len(products)}개 가운데 {result.compared}개를 견줬습니다 ({self.read_sec:.0f}초)')
        for number, pick in enumerate(result.picks, start=1):
            product = products[pick.no]
            ad_text = " · 광고" if product.is_ad else ""
            self.show(f'  {number}. [{pick.kind}] {product.name} — {product.price:,}원{ad_text}\n     {pick.reason}')
        for note in result.notes:
            self.show(f'  {note}')
        number = self._ask_number(len(result.picks))
        if number == 0:
            return None
        chosen = products[result.picks[number - 1].no]
        return ShopItem(name=chosen.name, price=chosen.price)

    def _read(self, picture:bytes)->list[Product]:
        products:list = []

        def add(values:dict):
            if self.by_price:                           # [bong][2026-12-27]
                values = {**values, "name": without_tail(name=values["name"], price=values["price"])}
            product = Product(no=len(products), image=1, order=len(products) + 1, **values)
            product.amount = find_amount(product.name)
            products.append(product)
            if len(products) % TELL_EVERY == 0:         # [bong][2026-12-27]
                self.show(f'  {len(products)}개 읽음 ({time.monotonic() - started:.0f}초)')

        def should_stop()->bool:                        # 멈춤은 KeyboardInterrupt 로 올라감
            self.check_stop()
            return self.by_price and len(products) >= MAX_PRICE_ITEMS

        self.show("  검색 결과를 읽는 중입니다 " + (f'(앞의 {MAX_PRICE_ITEMS}개, 1분쯤)' if self.by_price else "(상품 20개에 30초쯤)"))
        started = time.monotonic()
        reader = self.reader
        if reader is None:
            llm = self.config["llm"]
            reader = ListReader(base_url=llm["base_url"], model=llm["model"], api_key=llm.get("api_key", ""), timeout_sec=max(llm.get("timeout_sec", 120), 120))
        try:
            self.calls += 1
            _, is_full = reader.read(image=open_image(picture), on_product=add, should_stop=should_stop)
            if not is_full:
                self.show("  [주의] 검색 결과를 끝까지 읽지 못했습니다. 읽은 상품만 견줍니다")
        except ReadStopped:                             # [bong][2026-12-27] 넉넉히 읽음
            self.show(f'  앞의 {len(products)}개만 견줍니다')
        except CompareError as e:
            raise StepStopped(str(e)) from None
        finally:
            if self.reader is None:
                reader.close()
        self.read_sec = time.monotonic() - started
        return products

    # 번호 받기 -out: 0(담지 않음) ~ count. 입력을 닫거나 시간이 지나도 0
    def _ask_number(self, count:int)->int:
        if self.has_cart:
            self.show('번호를 고르면 그 상품 1개를 장바구니에 담습니다. 담지 않으려면 0 (결제는 하지 않습니다)')
        else:
            self.show('번호를 고르면 그 상품의 화면을 엽니다. 그만두려면 0 (담거나 결제하지 않습니다)')
        for _ in range(MAX_TRIES):
            try:
                answer = self.read_line("번호: ").strip()
            except EOFError:
                return 0
            if answer.isascii() and answer.isdigit() and int(answer) <= count:
                return int(answer)
            self.show(f'0 ~ {count} 가운데 하나를 적어 주세요')
        return 0
