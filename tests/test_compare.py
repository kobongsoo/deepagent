#----------------------------------------------------------------------
# 상품 비교의 읽기 · 용량 · 확인 · 순위 시험 (DA-027 US1 · US2) — 모델 서버 없이 돈다
#----------------------------------------------------------------------
import io
import json

import httpx
import pytest
from PIL import Image

from da_compare import (CompareError, ListReader, Product, ReadStopped, compare_prices, compare_products, find_amount, open_image, read_line, unit_label)


# 상품 하나 만들기 (용량은 이름에서)
def product(no, name="사과, 1kg", price=10000, rating=4.5, reviews=100, image=1, **values):
    item = Product(no=no, image=image, order=no + 1, name=name, price=price, rating=rating, reviews=reviews, **values)
    item.amount = find_amount(name)
    return item


def kinds(result)->dict:
    return {pick.kind: pick.no for pick in result.picks}


#----------------------------------------------------------------------
# 1. 용량
#----------------------------------------------------------------------
@pytest.mark.parametrize("name, value, base", [
    ("부사 사과, 2.5kg x 2개", 5000, "g"), ("생수 500mL, 20개", 10000, "ml"), ("6개 x 500ml 콜라", 3000, "ml"), ("샴푸 1,000ml", 1000, "ml"),
    ("휴지 30m x 30롤", 30, "롤"), ("물티슈 100매, 10팩", 1000, "매"), ("햇반 210g*24개", 5040, "g"), ("200g x 5개 (1kg)", 1000, "g"),
    ("사과 5kg, 20개 내외", 5000, "g"), ("사과 5kg (20개 내외)", 5000, "g"), ("2kg내외 사과", 2000, "g"), ("사과 1.5kg(7~9과)", 1500, "g"),
    ("스틱 커피 100개입", 100, "개"),
])
def test_amount_found(name, value, base):
    amount = find_amount(name)
    assert (amount.value, amount.base) == (value, base)


@pytest.mark.parametrize("name", ["맛있는 사과", "1+1 세제 2L", "2~3kg 사과", "사과 4-5kg", "사과 3kg/5kg 중 선택", "냉장고 300L급", "0kg 사과", ""])
def test_amount_unsure_is_none(name):
    assert find_amount(name) is None


#----------------------------------------------------------------------
# 2. 답 한 줄 읽기
#----------------------------------------------------------------------
def test_read_line_all_fields_and_comma_split():
    good = "name=늘봄 생수, 2L x 6개 | price=3000 | list=4,500 | unit=25 | ship=0 | rate=4.5 | n=1,234 | ad=Y | cut=N"
    values = read_line(good)
    assert values == {"name": "늘봄 생수, 2L x 6개", "price": 3000, "list_price": 4500, "unit_price": 25, "delivery": 0, "rating": 4.5, "reviews": 1234,
                      "is_ad": True, "is_cut": False}
    assert read_line(good.replace(" | ", ", ")) == values                       # 구분 글자를 쉼표로 적어도


# 모델이 이름 끝에 가격을 붙여 적는 일이 있음 (DA-028 에서 재다가 찾음)
def test_read_line_takes_price_off_the_name():
    line = "name={name} | price=12700 | list=14000 | unit=- | ship=- | rate=- | n=- | ad=N | cut=N"
    for name in ["사과, 5kg, 12700원", "사과, 5kg, 14,000원 12,700원", "사과, 5kg"]:
        assert read_line(line.format(name=name))["name"] == "사과, 5kg"
    for name in ["사과, 5kg, 9900원", "12700원"]:                                # 다른 금액이거나 이름이 가격뿐
        assert read_line(line.format(name=name))["name"] == name


def test_read_line_drops_values_out_of_range():
    values = read_line("name=가 | price=-5 | list=약 만원 | unit=- | ship=무료 | rate=48 | n=0 | ad=N | cut=N")
    assert [values[key] for key in ["price", "list_price", "unit_price", "delivery", "rating", "reviews"]] == [None] * 6
    for line in ["", "표입니다", "price=3000 | n=3", "name= | price=3", "name=이름만"]:
        assert read_line(line) is None


#----------------------------------------------------------------------
# 3. 모델에 묻기 (가짜 서버)
#----------------------------------------------------------------------
LINE = "name=사과 {no}, 1kg | price=1000 | list=- | unit=- | ship=- | rate=4.2 | n=31 | ad=N | cut=N"


# answers = 물을 때마다 하나씩 쓸 (글, 끝난 까닭)
def fake_reader(*answers):
    left = list(answers)
    asked:list = []
    def handle(request:httpx.Request):
        asked.append(json.loads(request.content))
        text, finish = left.pop(0)
        events:list = []
        for start in range(0, len(text), 7):                                   # 줄 중간에서 끊어 보냄
            events.append({"choices": [{"delta": {"content": text[start:start + 7]}, "finish_reason": None}]})
        events.append({"choices": [{"delta": {}, "finish_reason": finish}]})
        body = "".join(f'data: {json.dumps(event)}\n\n' for event in events) + "data: [DONE]\n\n"
        return httpx.Response(200, text=body)
    reader = ListReader(base_url="http://127.0.0.1:1/v1", model="m", transport=httpx.MockTransport(handle))
    return reader, asked


PICTURE = Image.new("RGB", (200, 200), "white")


def test_reader_gives_each_product_and_asks_without_thinking():
    reader, asked = fake_reader((LINE.format(no=1) + "\n" + LINE.format(no=2), "stop"))
    found:list = []
    assert reader.read(image=PICTURE, on_product=found.append, should_stop=lambda: False) == (2, True)
    assert [item["name"] for item in found] == ["사과 1, 1kg", "사과 2, 1kg"]
    assert asked[0]["temperature"] == 0 and asked[0]["chat_template_kwargs"] == {"enable_thinking": False}


def test_reader_retries_once_and_accepts_nothing():
    reader, asked = fake_reader(("모르겠습니다", "stop"), (LINE.format(no=1), "stop"))
    assert reader.read(image=PICTURE, on_product=lambda item: None, should_stop=lambda: False) == (1, True) and len(asked) == 2
    reader, asked = fake_reader(("없음", "stop"))                               # 목록이 아니라고 하면 다시 묻지 않음
    assert reader.read(image=PICTURE, on_product=lambda item: None, should_stop=lambda: False) == (0, True) and len(asked) == 1


# 칸 이름을 빠뜨리면 첫 줄에서 멈추고, 틀린 줄을 보여 주며 다시 물음
def test_reader_asks_again_with_the_wrong_line():
    reader, asked = fake_reader(("name=사과 1, 1kg, 45900원, 39800원, 4.6\nname=사과 2, 1kg, 9900원, 4.1\n", "stop"), (LINE.format(no=1), "stop"))
    found:list = []
    assert reader.read(image=PICTURE, on_product=found.append, should_stop=lambda: False) == (1, True) and [item["price"] for item in found] == [1000]
    assert asked[1]["messages"][-2] == {"role": "assistant", "content": "name=사과 1, 1kg, 45900원, 39800원, 4.6"} and "price=" in asked[1]["messages"][-1]["content"]


# 줄을 바꾸지 않고 이어 적음 · 몇 개 적다가 모양이 틀어짐 => 다시 묻고, 이미 넘긴 상품은 두 번 넘기지 않음
def test_reader_one_long_line_and_going_wrong_midway():
    keyed = [LINE.format(no=no) for no in range(1, 4)]
    reader, asked = fake_reader((", ".join(keyed), "stop"))
    found:list = []
    assert reader.read(image=PICTURE, on_product=found.append, should_stop=lambda: False) == (3, True) and len(asked) == 1
    assert [item["name"] for item in found] == ["사과 1, 1kg", "사과 2, 1kg", "사과 3, 1kg"]
    reader, asked = fake_reader((keyed[0] + "\nname=사과 2, 1kg, 1000원, ad=N, name=사과 3", "stop"), ("\n".join(keyed), "stop"))
    found.clear()
    assert reader.read(image=PICTURE, on_product=found.append, should_stop=lambda: False) == (3, True) and len(asked) == 2
    assert [item["name"] for item in found] == ["사과 1, 1kg", "사과 2, 1kg", "사과 3, 1kg"]
    reader, asked = fake_reader(*[(keyed[0] + "\nname=사과 2, 1000원", "stop")] * 3)       # 끝까지 틀리면 다 읽지 못했다고 알림
    assert reader.read(image=PICTURE, on_product=lambda item: None, should_stop=lambda: False) == (1, False) and len(asked) == 3


def test_reader_drops_cut_last_line():
    reader, _ = fake_reader((LINE.format(no=1) + "\nname=사과 2, 1kg | price=10", "length"))
    found:list = []
    assert reader.read(image=PICTURE, on_product=found.append, should_stop=lambda: False) == (1, False) and len(found) == 1


def test_reader_stop_and_server_errors():
    reader, _ = fake_reader((LINE.format(no=1), "stop"))
    with pytest.raises(ReadStopped):
        reader.read(image=PICTURE, on_product=lambda item: None, should_stop=lambda: True)

    def refuse(request):
        raise httpx.ConnectError("x")
    for handler, word in [(refuse, "연결하지 못했습니다"), (lambda request: httpx.Response(500), "HTTP 500")]:
        reader = ListReader(base_url="http://127.0.0.1:1/v1", model="m", transport=httpx.MockTransport(handler))
        with pytest.raises(CompareError, match=word):
            reader.read(image=PICTURE, on_product=lambda item: None, should_stop=lambda: False)


#----------------------------------------------------------------------
# 4. 그림
#----------------------------------------------------------------------
def picture_bytes(size=(300, 200), kind="PNG", mode="RGB"):
    buffer = io.BytesIO()
    Image.new(mode, size).save(buffer, format=kind)
    return buffer.getvalue()


def test_open_image():
    for kind in ["PNG", "JPEG", "WEBP"]:
        assert open_image(picture_bytes(kind=kind)).size == (300, 200)
    assert open_image(picture_bytes(mode="RGBA")).getpixel((0, 0)) == (255, 255, 255)      # 투명한 곳은 흰색
    big = open_image(picture_bytes(size=(4000, 4000)))
    assert big.width * big.height <= 9_010_000 and big.width == big.height
    for data in [b"", b"<svg></svg>", picture_bytes()[:60], picture_bytes(kind="GIF"), picture_bytes(size=(50, 50)), picture_bytes(size=(11000, 11000), mode="1")]:
        with pytest.raises(CompareError):
            open_image(data)


#----------------------------------------------------------------------
# 5. 순위와 후보
#----------------------------------------------------------------------
def test_unit_price_beats_plain_price():
    items = [product(0, "사과, 1kg", 9000), product(1, "사과, 5kg", 25000), product(2, "사과, 2kg", 16000)]
    result = compare_products(items, min_reviews=10)
    assert result.unit_text == "100g당" and result.unit_costs == {0: 900, 1: 500, 2: 800}
    assert result.picks[0].no == 1 and result.compared == 3


def test_few_reviews_do_not_win_and_picks_do_not_repeat():
    items = [product(0, price=10000, rating=5.0, reviews=12), product(1, price=10000, rating=4.8, reviews=5000), product(2, price=7000, rating=4.0, reviews=900),
             product(3, price=15000, rating=4.1, reviews=900), product(4, price=5000, rating=5.0, reviews=3)]
    result = compare_products(items, min_reviews=10)
    assert result.excluded[4] == "리뷰 10개 미만"
    assert kinds(result)["종합 추천"] == 1 and kinds(result)["가장 싼 것"] == 2     # 리뷰 12개의 5.0 이 5,000개의 4.8 을 이기지 못함
    assert len({pick.no for pick in result.picks}) == 3


def test_fewer_than_three_and_none():
    result = compare_products([product(0), product(1, price=9000)], min_reviews=10)
    assert [pick.kind for pick in result.picks] == ["종합 추천", "그다음으로 싼 것"]
    assert compare_products([], min_reviews=10).picks == []
    assert compare_products([product(0, price=None)], min_reviews=10).excluded == {0: "가격을 못 읽음"}


def test_mixed_units_and_unknown_amount():
    items = [product(0), product(1, price=9000), product(2, price=8000), product(3, "사과, 10개"), product(4, "맛있는 사과")]
    result = compare_products(items, min_reviews=10)
    assert result.excluded[3] == f'단위가 다름 ({unit_label("개")})' and result.excluded[4] == "용량을 모름"
    # 대부분 용량이 없으면 상품 값 그대로
    items = [product(0, "헤드폰"), product(1, "헤드폰 나", price=9000), product(2, "사과, 1kg", price=8000)]
    result = compare_products(items, min_reviews=10)
    assert result.unit_text == "" and result.excluded == {} and "상품 값 그대로" in result.notes[0]


def test_delivery_is_added_and_ad_is_kept():
    items = [product(0, price=10000, delivery=3000), product(1, price=11000, delivery=0, is_ad=True), product(2, price=20000)]
    result = compare_products(items, min_reviews=10)
    assert kinds(result)["종합 추천"] == 1 and result.unit_costs[0] == 1300
    assert any("배송비" in note for note in result.notes)


# 가격의 비중 · 광고 빼기 설정
def test_rank_settings():
    items = [product(0, price=1000, rating=3.0, reviews=900), product(1, price=2000, rating=4.0, reviews=900), product(2, price=3000, rating=4.9, reviews=900, is_ad=True)]
    assert compare_products(items, min_reviews=10, price_weight=1).picks[0].no == 0
    assert compare_products(items, min_reviews=10, price_weight=0).picks[0].no == 2
    result = compare_products(items, min_reviews=10, price_weight=0, skip_ads=True)
    assert result.picks[0].no == 1 and result.excluded == {2: "광고"}


def test_missing_rating_is_not_made_up():
    result = compare_products([product(0, rating=None), product(1, reviews=None), product(2)], min_reviews=10)
    assert set(result.excluded) == {0, 1} and result.compared == 1


def test_same_table_same_result():
    items = [product(no) for no in range(6)]                                   # 값이 모두 같아도 차례가 흔들리지 않음
    assert [pick.no for pick in compare_products(items, 10).picks] == [pick.no for pick in compare_products(items, 10).picks] == [0, 1, 2]


#----------------------------------------------------------------------
# 6. 겹침 · 확인 필요 · 고침
#----------------------------------------------------------------------
def test_duplicates_only_across_images():
    items = [product(0, "늘봄 부사 사과, 1kg"), product(1, "늘봄 부시 사과, 1kg", image=2), product(2, "늘봄 부사 사과, 1kg", image=2, reviews=101),
             product(3, "늘봄 부사 사과, 1kg")]
    result = compare_products(items, min_reviews=10)
    assert result.excluded == {1: "앞 그림과 겹침"}                              # 이름 한 글자가 달라도 같은 상품, 리뷰 수가 다르면 다른 상품


def test_unit_price_mismatch_needs_check_until_confirmed():
    wrong = product(0, price=1000, unit_price=1000)                            # 10,000원을 1,000원으로 읽음
    items = [wrong, product(1, unit_price=1000), product(2, "사과, 2kg", 18000, unit_price=900)]     # 1,000원은 '1kg당'과는 맞지만 이 목록은 100g당
    result = compare_products(items, min_reviews=10)
    assert result.excluded == {0: "확인 필요: 적힌 단위 가격과 맞지 않음"}
    wrong.is_confirmed = True
    assert compare_products(items, min_reviews=10).excluded == {}
    wrong.is_confirmed = False
    wrong.price = 10000
    assert compare_products(items, min_reviews=10).excluded == {}


def test_two_screen_units_in_one_list():
    items = [product(no, unit_price=1000) for no in range(4)] + [product(no, unit_price=100) for no in range(4, 7)]       # 100g당 4개 · 10g당 3개
    assert compare_products(items, min_reviews=10).excluded == {}
    assert set(compare_products([product(0, unit_price=777)], min_reviews=10).excluded) == {0}                             # 어느 단위와도 안 맞음


def test_outlier_needs_check_and_list_price_only_warns():
    items = [product(no, price=10000 + no) for no in range(4)] + [product(4, price=1000), product(5, price=90000)]
    items[0].list_price = 9000
    result = compare_products(items, min_reviews=10)
    assert set(result.excluded) == {4, 5} and "5배" in result.excluded[4]
    assert "할인 전" in result.warnings[0] and 0 not in result.excluded


def test_removed_and_cut():
    items = [product(0, is_removed=True), product(1, is_cut=True), product(2, is_cut=True, edited={"price"}), product(3)]
    assert compare_products(items, min_reviews=10).excluded == {0: "직접 뺌", 1: "화면 끝에서 잘림"}


# [bong][2026-12-27] 가격만 견주기 => 광고 · 부속품 · 다른 상품이 가장 싼 것으로 뽑히지 않게 (실제 중고나라에서 나온 모양)
def test_compare_prices():
    rows = [("아이패드 에어 1 2 3 케이스", 4122, True), ("[대여] 아이패드 프로 13 8세대", 29000, False), ("[가격내림] 아이패드 미니 8세대 케이스", 6000, False),
            ("아이패드 미니 8세대 512GB", 90000, False), ("아이패드 8세대 32GB 그레이", 97000, False), ("애플 아이패드8세대+애플펜슬+케이스", 155000, False), ("아이패드 8세대", 125000, False)]
    products = [Product(no=no, image=1, order=no + 1, name=name, price=price, is_ad=is_ad) for no, (name, price, is_ad) in enumerate(rows)]
    result = compare_prices(products=products, query="아이패드 8세대")
    assert [pick.no for pick in result.picks] == [4, 6, 5] and result.compared == 3
    assert compare_prices(products=products[:3], query="아이패드 케이스").picks[0].no == 2       # 케이스를 찾을 때는 빼지 않음
    assert compare_prices(products=[], query="사과").picks == []
