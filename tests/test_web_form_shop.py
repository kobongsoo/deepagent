#----------------------------------------------------------------------
# 쇼핑 레시피 시험 (DA-028) — 지어낸 쇼핑몰과 실제 브라우저, 가짜 읽기. 모델 서버 없이 돈다
# - 브라우저가 없으면 브라우저 시험은 건너뜀. 실제 쇼핑몰에는 접속하지 않음
#----------------------------------------------------------------------
import functools
import importlib.util
import os

import pytest

from da_adapters import JsonlRecorder, read_runs
from da_app import web_form_cli
from da_app.history import format_run
from da_app.config import DEFAULT_CONFIG_PATH, load_config
from da_app.recipes import find_recipe
from da_app.shop_choice import ShopChooser, without_tail
from da_app.web_form_cli import check_web_recipe, run_web_recipe
from da_web_form import (BrowserNotReady, FormValue, fill_url, PlaywrightBrowser, RecipeFileError, ShopItem, find_item_link, forbidden_reason, has_price, is_blocked_name,
                         is_same_name, parse_web_recipe)
from web_form_kit import browser_path

SHOP_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "eval_fixtures", "web_form", "shop.py")
_spec = importlib.util.spec_from_file_location("fake_shop", SHOP_FILE)
fake_shop = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(fake_shop)
PRODUCTS = fake_shop.PRODUCTS

NAME = "쇼핑시험"
SKILL = f"---\nname: {NAME}\ndescription: 상품을 찾아 장바구니에 담음\nallowed-tools: fill_web_form\n---\n상품을 찾아 견주고 고른 것을 담는다. 결제는 사람이 한다.\n"
STEPS = """version: 1
start: http://LOGIN/
sites: [LOGIN, SHOP]
login: {site: LOGIN, id_field: 아이디, password_field: 비밀번호, button: 로그인, done_site: SHOP}
values:
  상품: {kind: text, max: 50}
steps:
  - login
  - fill: {label: 검색어, value: "{상품}"}
  - click: {name: 검색}
  - choose
  - cart: {name: 장바구니 담기, done: 장바구니에 담았습니다}
  - hand_over: [장바구니에서 확인하고 직접 결제하세요]
"""


def parse(steps:str):
    return parse_web_recipe(name=NAME, data=steps.replace("LOGIN", "127.0.0.1:1").replace("SHOP", "127.0.0.1:2").encode(), skill_data=b"x")


#----------------------------------------------------------------------
# 1. 막을 곳 · 단계표 · 상품 찾기 (브라우저 없이)
#----------------------------------------------------------------------
def test_forbidden_sites():
    for site in ["coupang.com", "www.coupang.com", "login.coupang.com:443", "WWW.COUPANG.COM."]:
        assert "비교" in forbidden_reason(site)
    for site in ["notcoupang.com", "coupang.com.example.kr", "127.0.0.1:1"]:
        assert forbidden_reason(site) == ""


@pytest.mark.parametrize("name", ["바로구매", "바로 구매", "구매하기", "주문하기", "결제하기", "Buy Now", "Checkout"])
def test_buying_is_blocked(name):
    assert is_blocked_name(name)
    with pytest.raises(RecipeFileError, match="누를 수 없습니다"):
        parse(STEPS.replace("name: 장바구니 담기", f"name: {name}"))


@pytest.mark.parametrize("before, after", [("  - choose\n", ""), ("  - choose\n", "  - choose\n  - choose\n"), ("  - choose\n", "  - choose\n  - click: {name: 닫기}\n"),
                                           (", done: 장바구니에 담았습니다", "")])
def test_wrong_shop_steps(before, after):
    assert [step.kind for step in parse(STEPS).steps][-3:] == ["choose", "cart", "hand_over"]
    with pytest.raises(RecipeFileError):
        parse(STEPS.replace(before, after))


def test_same_item():
    assert is_same_name("늘봄 부시 사과, 1.5kg", "늘봄 부사 사과 1.5kg") and not is_same_name("늘봄 부사 사과, 1.5kg", "늘봄 부사 사과, 2.5kg")
    assert has_price("무료배송 12,730원", 12730) and not has_price("112,730원", 12730) and not has_price("12,730,000원", 12730)
    link = {"href": "http://a/1", "lines": ["늘봄 부사 사과, 3kg"], "near": "늘봄 부사 사과, 3kg 9,900원"}
    item = ShopItem(name="늘봄 부시 사과, 3kg", price=9900)
    assert find_item_link([link, dict(link)], item) == ("http://a/1", "늘봄 부사 사과, 3kg", 1)                # 그림 · 글 링크가 같은 주소
    assert find_item_link([link, {**link, "href": "http://a/2"}], item)[::2] == ("", 2)                      # 어느 것인지 모름
    assert find_item_link([{**link, "near": "8,900원"}], item)[2] == 0
    # 이름을 많이 틀리게 읽어도 가격 · 숫자가 같은 것이 하나뿐이면 찾음. 둘이거나 숫자가 다르거나 아예 다른 이름이면 못 찾음
    apple = {"href": "http://a/1", "lines": ["두레 홍로 사과, 5kg"], "near": "52,660원"}
    wrong = ShopItem(name="두레hong로 사과, 5kg", price=52660)
    assert find_item_link([apple], wrong)[0] == "http://a/1"
    assert find_item_link([apple, {**apple, "href": "http://a/2", "lines": ["두레 황로 사과, 5kg"]}], wrong)[::2] == ("", 2)
    assert find_item_link([{**apple, "lines": ["두레 홍로 사과, 3kg"]}], wrong)[2] == 0 and find_item_link([{**apple, "lines": ["무라벨 생수 묶음, 5kg"]}], wrong)[2] == 0


#----------------------------------------------------------------------
# 2. 끝까지 (실제 브라우저)
#----------------------------------------------------------------------
# 화면을 그대로 읽은 것처럼 상품을 넘김 (이름 한 글자는 일부러 틀리게)
class FakeListReader:
    def __init__(self, shop):
        self.shop = shop

    def read(self, image, on_product, should_stop):
        assert image.width > 1000 and not should_stop()
        if self.shop.variant in ["robot", "empty"]:
            return 0, True
        for name, price, before, rating, reviews, is_ad in self.shop.products():
            on_product({"name": name.replace("부사", "부시"), "price": price, "list_price": before, "rating": rating, "reviews": reviews, "is_ad": is_ad})
        return 12, True


class FakeFinder:
    calls = 1

    def find(self, text, rules):
        return {"상품": "사과"} if "사과" in text else {}

    def close(self):
        pass


class Shopping:
    def __init__(self, tmp_path, shop):
        self.shop = shop
        folder = tmp_path / "recipes" / NAME
        folder.mkdir(parents=True)
        (folder / "SKILL.md").write_text(SKILL, encoding="utf-8")
        self.steps_path = folder / "화면단계.yaml"
        self.steps_path.write_text(STEPS.replace("LOGIN", shop.login_site).replace("SHOP", shop.shop_site), encoding="utf-8")
        login = folder / "로그인.yaml"
        login.write_text(f"id: {fake_shop.SHOP_ID}\npassword: '{fake_shop.SHOP_PASSWORD}'\n", encoding="utf-8")
        login.chmod(0o600)
        self.config = load_config(DEFAULT_CONFIG_PATH)
        self.config["recipes"]["dirs"] = [str(tmp_path / "recipes")]
        self.config["trace"] = {"dir": str(tmp_path / "logs")}
        self.config["web_form"] = {**self.config["web_form"], "enabled": True, "allowed_sites": [shop.login_site, shop.shop_site], "browser": browser_path()}
        self.config["llm"]["base_url"] = "http://127.0.0.1:1/v1"
        self.lock_path = str(tmp_path / "lock")
        self.shown:list = []
        self.opened = 0

    def recipe(self):
        return find_recipe(config=self.config, name=NAME)

    def run(self, *answers):
        left = list(answers)

        def make_browser(settings, web_recipe):
            self.opened += 1
            browser = PlaywrightBrowser(browser_path=settings["browser"], window=(1280, 900), step_timeout_sec=3, headless=True)
            browser.wait_closed = lambda: None
            return browser

        def read_line(prompt):
            answer = left.pop(0)
            if isinstance(answer, BaseException):
                raise answer
            return answer
        # 저장된 로그인은 사용자 폴더 안의 것만 씀 => 시험 폴더를 사용자 폴더로 봄
        return run_web_recipe(config=self.config, recipe=self.recipe(), text="사과 사 줘", recorder=JsonlRecorder(folder=self.config["trace"]["dir"]), notify=self.shown.append,
                              read_line=read_line, show=self.shown.append, show_error=self.shown.append, can_ask=True, make_finder=lambda config: FakeFinder(),
                              make_browser=make_browser, lock_path=self.lock_path, make_chooser=functools.partial(ShopChooser, reader=FakeListReader(self.shop)))

    def text(self)->str:
        return "\n".join(self.shown)

    def row(self)->dict:
        return read_runs(self.config["trace"]["dir"])[0][0]


@pytest.fixture
def shopping(tmp_path, monkeypatch):
    try:
        probe = PlaywrightBrowser(browser_path=browser_path(), headless=True)
        probe.launch()
        probe.close()
    except BrowserNotReady:
        pytest.skip("브라우저가 없음")
    real_read = web_form_cli.read_login
    monkeypatch.setattr(web_form_cli, "read_login", lambda **options: real_read(**{**options, "home": str(tmp_path)}))
    with fake_shop.FakeShop() as shop:
        yield Shopping(tmp_path, shop)


def test_from_words_to_cart(shopping):
    assert shopping.run("y", "2") == 0
    text = shopping.text()
    lines = [line for line in shopping.shown if line.startswith("  2. [")]
    price = int(lines[0].split(" — ")[1].split("원")[0].replace(",", ""))
    assert [PRODUCTS[number][1] for number in shopping.shop.cart] == [price]                 # 고른 것 하나만
    assert shopping.shop.orders == 0 and shopping.shop.searched == ["사과"] and shopping.shop.login_tries == 1
    assert "장바구니에 담겼다고 화면에 나왔습니다" in text and "직접 결제하세요" in text and "부시" not in text.split("화면에 나왔습니다")[1]
    row = shopping.row()
    assert row["web_form"]["end"] == "done" and row["web_form"]["cart"] == "added" and row["web_form"]["login"] == "auto"
    assert "장바구니에 담김" in format_run(row, [])
    assert "사과" not in str(row) and str(price) not in str(row)                             # 기록에 상품 이름 · 가격이 없음


@pytest.mark.parametrize("answers", [("y", "0"), ("y", EOFError()), ("y", "9", "둘", "")])
def test_not_choosing_adds_nothing(shopping, answers):
    assert shopping.run(*answers) == 1
    assert shopping.shop.cart == [] and "아무것도 담지 않았습니다" in shopping.text() and shopping.row()["web_form"]["end"] == "cancelled"


@pytest.mark.parametrize("variant, answers, words", [
    ("price_changed", ("y", "1"), "가격이 고를 때"), ("twins", ("y", "1"), "어느 것인지 모릅니다"), ("empty", ("y",), "상품 목록을 찾지 못했습니다"),
    ("robot", ("y",), "상품 목록을 찾지 못했습니다"), ("other_site", ("y", "1"), "레시피에 없는 사이트")])
def test_different_screen_adds_nothing(shopping, variant, answers, words):
    shopping.shop.variant = variant
    assert shopping.run(*answers) == 1
    assert shopping.shop.cart == [] and shopping.shop.orders == 0 and words in shopping.text()


# 거절당하면 그대로 알리고, 다시 두드리지 않음
@pytest.mark.parametrize("variant", ["refused", "refused_search"])
def test_refused_stops_at_once(shopping, variant):
    shopping.shop.variant = variant
    assert shopping.run("y") == 1
    assert "접속을 거절했습니다 (403)" in shopping.text() and shopping.shop.refused == 1 and shopping.shop.cart == []


# 로그인 단계가 없는 레시피 => 로그인하지 않고 담기까지
def test_without_login(shopping):
    lines = shopping.steps_path.read_text(encoding="utf-8").splitlines()
    kept = [line for line in lines if not line.startswith("login:") and line.strip() != "- login"]
    text = "\n".join(kept).replace(f"start: http://{shopping.shop.login_site}", f"start: http://{shopping.shop.shop_site}")
    shopping.steps_path.write_text(text, encoding="utf-8")
    assert shopping.run("y", "1") == 0
    assert len(shopping.shop.cart) == 1 and shopping.shop.orders == 0 and shopping.shop.login_tries == 0


def test_notice_missing_or_in_a_dialog(shopping):
    shopping.shop.variant = "no_notice"
    assert shopping.run("y", "1") == 1
    assert len(shopping.shop.cart) == 1 and "확인하지 못했습니다" in shopping.text() and shopping.row()["web_form"]["cart"] == "unknown"      # 한 번만 누름
    shopping.shop.variant = "alert"
    assert shopping.run("y", "1") == 0 and len(shopping.shop.cart) == 2
    shopping.shop.variant = "option"
    assert shopping.run("y", "1") == 1 and len(shopping.shop.cart) == 2


#----------------------------------------------------------------------
# 3. 시작하지 않음
#----------------------------------------------------------------------
def test_coupang_never_opens(shopping):
    steps = shopping.steps_path.read_text(encoding="utf-8").replace(shopping.shop.login_site, "login.coupang.com").replace(shopping.shop.shop_site, "www.coupang.com")
    shopping.steps_path.write_text(steps.replace("http://", "https://"), encoding="utf-8")
    shopping.config["web_form"]["allowed_sites"] = ["login.coupang.com", "www.coupang.com"]          # 허용 목록에 적어도
    assert shopping.run("y") == 1 and shopping.opened == 0 and "금지" in shopping.text()
    assert "금지" in check_web_recipe(config=shopping.config, recipe=shopping.recipe())


# [bong][2026-12-27] 장바구니 · 평점이 없는 곳 => 검색 주소로 바로 열고, 싼 것 셋을 보이고, 고른 상품의 화면까지만
def open_only(shopping):
    text = STEPS.split("login: {")[0].replace("LOGIN, ", "").replace("http://LOGIN/", "http://SHOP/")
    text += 'values:\n  상품: {kind: text, max: 50}\nsteps:\n  - open: "http://SHOP/search?q={상품}"\n  - choose: {by: price}\n  - hand_over: 직접 보세요\n'
    shopping.steps_path.write_text(text.replace("SHOP", shopping.shop.shop_site), encoding="utf-8")


def test_price_only_opens_item(shopping):
    open_only(shopping)
    assert shopping.run("y", "1") == 0
    text = shopping.text()
    cheapest = min(PRODUCTS, key=lambda product: product[1])
    assert f'{cheapest[1]:,}원' in [line for line in shopping.shown if line.startswith("  1. [가장 싼 것]")][0]
    assert shopping.shop.searched == ["사과"] and shopping.shop.cart == [] and shopping.shop.orders == 0
    assert "고른 상품의 화면을 열었습니다" in text and "상품: 사과" in text and "장바구니" not in text and shopping.row()["web_form"]["end"] == "done"


def test_price_only_not_choosing(shopping):
    open_only(shopping)
    assert shopping.run("y", "0") == 1 and "여기서 끝냅니다" in shopping.text()


# '…' 로 잘린 이름은 앞부분으로 찾되, 숫자가 다르거나 여럿이면 열지 않음
def test_find_cut_name():
    def link(number, name):
        return {"href": f"http://a/{number}", "lines": [name], "near": f"{name} 1,280,000원"}
    item = ShopItem(name="아이패드 에어 11 m4 8세대 25…", price=1280000)
    right = link(1, "아이패드 에어 11 m4 8세대 256 스그+애플펜슬프로 미개봉")
    assert find_item_link([right, link(2, "아이패드 에어 13 m4 8세대 256 퍼플")], item)[0] == "http://a/1"
    assert find_item_link([right, link(3, "아이패드 에어 11 m4 8세대 256 퍼플")], item)[::2] == ("", 2)
    assert find_item_link([link(4, "아이패드 에어 11 m4 8세대 128 퍼플")], item)[2] == 0


def test_without_tail():
    assert without_tail("아이패드 8세대 32GB, 97000", 97000) == "아이패드 8세대 32GB"
    assert without_tail("아이패드 8세대, 125,000원, 3시간 전, 2, 125000", 125000) == "아이패드 8세대"
    assert without_tail("사과, 5kg", 26900) == "사과, 5kg" and without_tail("사과", None) == "사과"


# 값은 주소의 다른 부분으로 새지 않고, 사이트 이름에는 넣을 수 없음
def test_value_in_address():
    values = {"상품": FormValue(name="상품", text="../a?b=c#d 사과")}
    assert fill_url("https://a.kr/search/{상품}", values) == "https://a.kr/search/..%2Fa%3Fb%3Dc%23d%20%EC%82%AC%EA%B3%BC"
    for wrong in ["http://{상품}/", "http://127.0.0.1:2{상품}/", "http://127.0.0.1:2/{없음}"]:
        with pytest.raises(RecipeFileError):
            parse(STEPS.replace("  - choose", f'  - open: "{wrong}"\n  - choose'))


# [bong][2026-12-27] 위험을 알고 따로 적은 곳만 열리고, 확인 카드에 경고가 늘 나옴 (브라우저를 띄우기 전에 거절해 실제로는 접속하지 않음)
def test_coupang_opens_only_when_risk_accepted(shopping):
    steps = shopping.steps_path.read_text(encoding="utf-8").replace(shopping.shop.login_site, "login.coupang.com").replace(shopping.shop.shop_site, "www.coupang.com")
    shopping.steps_path.write_text(steps.replace("http://", "https://"), encoding="utf-8")
    form = shopping.config["web_form"]
    form["allowed_sites"] = ["login.coupang.com", "www.coupang.com"]
    form["risk_accepted_sites"] = ["www.coupang.com"]                       # 둘 가운데 하나만 적음
    assert "금지" in check_web_recipe(config=shopping.config, recipe=shopping.recipe())
    form["risk_accepted_sites"] = ["login.coupang.com", "www.coupang.com"]
    assert check_web_recipe(config=shopping.config, recipe=shopping.recipe()) == ""
    assert shopping.run("n") == 1 and shopping.opened == 0
    assert "[주의] login.coupang.com, www.coupang.com" in shopping.text() and "제한될 수 있습니다" in shopping.text()
    form["allowed_sites"] = ["login.coupang.com"]                           # 허용 목록은 그대로 따로 봄
    assert "허용하지 않은 사이트" in check_web_recipe(config=shopping.config, recipe=shopping.recipe())


# 다른 쇼핑몰의 카드에는 경고가 없음
def test_no_risk_warning_elsewhere(shopping):
    assert shopping.run("n") == 1 and "자동 접속을 금지" not in shopping.text()


def test_outside_model_never_opens(shopping):
    shopping.config["llm"]["base_url"] = "https://api.example.com/v1"
    assert shopping.run("y") == 1 and shopping.opened == 0 and "밖으로 나갑니다" in shopping.text()
