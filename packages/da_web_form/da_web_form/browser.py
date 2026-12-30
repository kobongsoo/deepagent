#----------------------------------------------------------------------
# 브라우저 다루기 (DA-026) — playwright 를 부르는 것은 이 파일뿐
# - 설치 : uv pip install playwright==1.66.0   (브라우저는 내려받지 않고 설치된 Edge · 크롬을 씀)
# - 찾은 것이 화면에 정확히 하나일 때만 누르거나 채운다 (FR-015). 억지로 누르기(force)는 쓰지 않는다
# - 화면 그림 · 동영상 · 통신 기록을 만들지 않고, 화면의 글도 밖으로 돌려주지 않는다 (FR-022 · 023)
# - 도구의 오류 글에는 넣으려던 비밀번호가 그대로 섞인다 (T003 에서 확인) => 종류만 옮긴다 (FR-008)
#
# 호출 예시
# browser = PlaywrightBrowser(browser_path='auto', window=(1600, 1000), step_timeout_sec=15)
# browser.start('https://…'); browser.fill(Target(by='row', text='휴가사유'), '가사'); browser.release(); browser.wait_closed()
#----------------------------------------------------------------------
import contextlib
import os
import re
import shutil
import tempfile
import time

from .blocked import find_blocked_word
from .shop import ShopItem, find_item_link, has_price, is_same_name       # [bong][2026-12-25] DA-028
from .types import BlockedName, BrowserClosed, LoginRule, LoginSecret, StepStopped, Target, WebFormError, is_safe_url, site_of

__all__ = ["PlaywrightBrowser", "BrowserNotReady", "can_leak_to_log"]

REFUSED_STATUS = (401, 403, 429, 503)      # [bong][2026-12-25] 사이트가 접속을 거절하거나 미룬 응답 (DA-028)

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
CHANNELS = ("msedge", "chrome")         # auto 일 때 찾는 순서
TEMP_NAMES = ("TMPDIR", "TEMP", "TMP")    # 임시 폴더를 정하는 환경변수 (맥 · 리눅스, 윈도우)
POLL_MS = 200                           # 화면을 다시 보는 간격
MANY_WAIT_SEC = 2                       # 둘 이상 보이면 이만큼만 더 기다려 봄 (그리는 중일 수 있어)
# 글을 넣는 칸만 (체크 상자 · 파일 · 비밀번호 칸은 세지 않음)
TEXT_BOXES = ", ".join(['textarea:visible'] + ['input:visible' + "".join(f':not([type={kind}])' for kind in
                       ["hidden", "checkbox", "radio", "button", "submit", "reset", "image", "file", "password"])])
READ_NAMES = "e => [e.innerText, e.textContent, e.value, e.title, e.getAttribute('aria-label'), e.getAttribute('alt')].filter(x => typeof x === 'string')"
READ_OPTIONS = "e => [...e.options].map(option => option.text.trim())"
# [bong][2026-12-25] 상품 링크들 (DA-028) => 링크의 글과, 링크를 감싸며 가격이 적힌 가장 작은 상자의 글
MAX_LIST_HEIGHT = 5000                  # 검색 결과를 찍을 높이 (너무 길면 읽는 데 오래 걸림)
READ_LINKS = """() => [...document.querySelectorAll('a[href]')].filter(a => a.getClientRects().length > 0).slice(0, 2000).map(a => {
  const lines = a.innerText.split('\\n').concat([a.title, a.getAttribute('aria-label') || ''], [...a.querySelectorAll('img')].map(i => i.alt));
  let box = a;
  for (let step = 0; step < 5 && box.parentElement && !/\\d\\s*원/.test(box.innerText); step++) box = box.parentElement;
  return {href: a.href, lines: lines.map(x => x.trim()).filter(x => x), near: box.innerText.slice(0, 1000)};
})"""
# 담기 단추를 감싸며 가격이 적힌 가장 작은 상자의 글 (취소선이 그어진 값은 뺌)
READ_NEAR_BUTTON = """e => {
  const plain = box => [...box.querySelectorAll('*')].filter(x => x.getClientRects().length > 0).flatMap(x => {
    for (let up = x; up && up !== box.parentElement; up = up.parentElement) if (getComputedStyle(up).textDecorationLine.includes('line-through')) return [];
    return [...x.childNodes].filter(n => n.nodeType === 3).map(n => n.textContent);
  }).join(' ');
  let box = e;
  while (box.parentElement && !/\\d\\s*원/.test(plain(box))) box = box.parentElement;
  return plain(box);
}"""
READ_SELECTED = "e => e.selectedOptions.length === 1 ? e.selectedOptions[0].text.trim() : ''"


# 브라우저를 띄우지 못함 (종료 코드 2)
class BrowserNotReady(WebFormError):
    pass


# playwright 의 자세한 기록이 켜져 있는지 => 켜져 있으면 비밀번호가 기록에 찍히므로 자동 로그인을 하지 않음
def can_leak_to_log()->bool:
    return any(os.environ.get(name, "") != "" for name in ["DEBUG", "PWDEBUG", "DEBUG_FILE"])


class PlaywrightBrowser:

    # -in : browser_path = 'auto' | 실행 파일의 전체 경로, window = (너비, 높이), step_timeout_sec = 한 단계를 기다리는 시간
    # -option : headless = True 면 창을 보이지 않음 (시험에서만)
    def __init__(self, browser_path:str="auto", window:tuple=(1600, 1000), step_timeout_sec:float=15, headless:bool=False):
        self.browser_path = browser_path
        self.window = window
        self.step_timeout_sec = step_timeout_sec
        self.headless = headless
        self.playwright = None
        self.browser = None
        self.context = None
        self.page = None
        self.check_stop = lambda: None                  # 멈춰야 하면 KeyboardInterrupt 를 내는 함수 (웹 화면의 [멈춤] · 서버 끄기)
        self.extra_words:tuple = ()                     # [bong][2026-12-30] 설정 risky_words (DA-038)
        self.temp_dir = ""                              # 임시 프로필이 만들어질 폴더 (끝나면 통째로 지움)
        self.has_new_window = False
        self.has_dialog = False
        self.dialog_text = ""
        self.page_status = 0                            # [bong][2026-12-25] 지금 화면의 응답 번호 (403 = 거절) (DA-028 FR-003)
        self.is_released = False                        # 사람에게 넘겼는지 => 그 뒤의 알림창은 건드리지 않음

    #------------------------------------------------------------------
    # 띄우기 · 닫기
    #------------------------------------------------------------------
    # 브라우저만 띄움 (못 띄우면 BrowserNotReady)
    def launch(self):
        from playwright.sync_api import Error, sync_playwright      # pip install playwright

        # Ctrl+C 를 받아도 도구가 브라우저를 먼저 닫지 않게 => 멈춤은 이 프로그램이 정함
        options = {"headless": self.headless, "handle_sigint": False, "chromium_sandbox": True,
                   "args": [f'--window-size={self.window[0]},{self.window[1]}']}
        try:
            self._start_driver(sync_playwright)
        except Error as e:
            self.close()
            raise BrowserNotReady(f'브라우저 도구를 시작하지 못했습니다 ({type(e).__name__})') from None
        if self.browser_path != "auto":
            choices = [{"executable_path": self.browser_path}]
        else:
            choices = [{"channel": channel} for channel in CHANNELS]
        for choice in choices:
            with contextlib.suppress(Error):
                self.browser = self.playwright.chromium.launch(**options, **choice)
                return
        self.close()
        raise BrowserNotReady("Edge 나 크롬을 띄우지 못했습니다. 다른 곳에 설치했으면 설정 [web_form].browser 에 실행 파일의 전체 경로를 적으세요")

    # 도구는 임시 프로필을 임시 폴더에 만들고, 브라우저가 죽으면 지우지 않고 남긴다 (회사 로그인 쿠키가 들어 있을 수 있음)
    # => 우리가 만든 폴더를 임시 폴더로 알려 주고 close 에서 통째로 지운다. 환경변수는 도구를 띄우는 동안만 바꿈
    def _start_driver(self, sync_playwright):
        self.temp_dir = tempfile.mkdtemp(prefix="deepagent_web_form_")
        before = {name: os.environ.get(name) for name in TEMP_NAMES}
        try:
            for name in TEMP_NAMES:
                os.environ[name] = self.temp_dir
            self.playwright = sync_playwright().start()
        finally:
            for name, value in before.items():
                if value is None:
                    os.environ.pop(name, None)
                else:
                    os.environ[name] = value

    # 새 임시 프로필로 첫 화면 열기 (평소 쓰는 브라우저의 로그인 · 프로필은 쓰지 않음, FR-024)
    def start(self, url:str):
        self.launch()
        with self._guard("화면을 열지 못했습니다"):
            size = {"width": self.window[0], "height": self.window[1]}
            shape = {"viewport": size} if self.headless else {"no_viewport": True}       # 사람이 쓸 창이라 실제 창 크기를 따름
            self.context = self.browser.new_context(accept_downloads=False, locale="ko-KR", **shape)
            self.context.set_default_timeout(self.step_timeout_sec * 1000)
            self.context.on("dialog", self._on_dialog)
            self.page = self.context.new_page()
            self.context.on("page", self._on_new_window)
            self.page.on("response", self._on_response)
        self.open(url)

    # 넘긴 뒤에는 아무것도 하지 않음 => 도구의 기본 동작(알림창을 저절로 닫음)이 사람의 [결재요청] 확인창을 취소하지 않게
    def _on_dialog(self, dialog):
        if self.is_released:
            return
        self.has_dialog = True
        self.dialog_text = dialog.message               # [bong][2026-12-25] 담겼다는 알림을 알림창으로 띄우는 곳 (DA-028)
        with contextlib.suppress(Exception):
            dialog.dismiss()

    # [bong][2026-12-25] 화면을 옮길 때마다 응답 번호를 적어 둠. 그림 · 광고 같은 딸린 요청은 보지 않음 (DA-028)
    def _on_response(self, response):
        with contextlib.suppress(Exception):
            if response.request.is_navigation_request() and response.frame == self.page.main_frame:
                self.page_status = response.status

    # 사이트가 거절했으면 멈춤 => 다시 열거나 다른 모습으로 꾸며 들어가지 않는다
    def _check_refused(self):
        if self.page_status in REFUSED_STATUS:
            raise StepStopped(f'사이트가 접속을 거절했습니다 ({self.page_status}). 다시 시도하지 말고 그 사이트의 약관을 확인하세요')

    def _on_new_window(self, _page):
        if not self.is_released:
            self.has_new_window = True

    # 사람에게 넘김 => 이 뒤로는 창이 닫혔는지만 봄 (FR-021)
    def release(self):
        self.is_released = True

    # 사용자가 창을 모두 닫을 때까지 기다림
    def wait_closed(self):
        while self.browser is not None and self.browser.is_connected() and self.context is not None and len(self.context.pages) > 0:
            self.check_stop()
            try:
                self.context.pages[0].wait_for_timeout(500)
            except IndexError:
                return
            except Exception:                           # 기다리던 창이 닫힘 => 다른 창이 남았는지 다시 봄
                if not self.browser.is_connected():
                    return

    # 모두 닫기 (임시 프로필도 지워짐). 이미 죽었어도 오류를 내지 않음
    def close(self):
        for part, action in [(self.browser, "close"), (self.playwright, "stop")]:
            if part is not None:
                with contextlib.suppress(Exception):
                    getattr(part, action)()
        self.browser = None
        self.playwright = None
        for _ in range(10):                             # 윈도우는 브라우저가 파일을 놓을 때까지 잠깐 걸림
            if self.temp_dir == "" or not os.path.exists(self.temp_dir):
                break
            shutil.rmtree(self.temp_dir, ignore_errors=True)
            time.sleep(0.1)
        self.temp_dir = ""

    #------------------------------------------------------------------
    # 오류 옮기기 => 도구의 오류 글은 버리고 우리 글만. 창이 닫힌 것은 따로
    #------------------------------------------------------------------
    # => with 안에서 새로 낸 오류에는 원래 오류가 __context__ 로 붙는다. 그래서 비밀번호를 넣는 _put 은 이것을 쓰지 않는다
    @contextlib.contextmanager
    def _guard(self, text:str):
        from playwright.sync_api import Error
        kind = ""
        try:
            yield
        except Error as e:
            kind = type(e).__name__
        if kind != "":
            raise self._make_error(text=text, kind=kind) from None

    # 도구의 오류 종류만 남긴 우리 오류
    def _make_error(self, text:str, kind:str)->WebFormError:
        if self.is_closed():
            return BrowserClosed("브라우저가 닫혔습니다")
        return StepStopped(f'{text} ({kind})')

    def is_closed(self)->bool:
        return self.browser is None or not self.browser.is_connected() or self.page is None or self.page.is_closed()

    #------------------------------------------------------------------
    # 지금 있는 곳
    #------------------------------------------------------------------
    def site(self)->str:
        if self.is_closed():
            raise BrowserClosed("브라우저가 닫혔습니다")
        return site_of(self.page.url)

    # 레시피에 적은 사이트에 있는지, 적지 않은 창이 뜨지 않았는지 (FR-017)
    def check_place(self, sites:list[str]):
        site = self.site()
        if not is_safe_url(self.page.url) or site not in sites:
            raise StepStopped(f'레시피에 없는 사이트로 옮겨졌습니다: {site}')
        if self.has_new_window:
            raise StepStopped("레시피에 없는 새 창이 열렸습니다")
        if self.has_dialog:
            raise StepStopped("알림창이 떠서 닫고 멈췄습니다")
        self._check_refused()

    # 그 사이트에 닿을 때까지 기다림 -out: 닿았으면 True
    def wait_for_site(self, site:str, seconds:float)->bool:
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            self.check_stop()
            if self.site() == site:
                with self._guard("화면이 다 열리지 않았습니다"):
                    self.page.wait_for_load_state("load")
                if self.site() == site:                 # 거쳐 가는 화면이 아니었는지
                    return True
            with self._guard("화면을 볼 수 없습니다"):
                self.page.wait_for_timeout(POLL_MS)
        return False

    # [bong][2026-12-25] 자동 로그인이 안 됐을 때 어디서 막혔는지 (화면의 글은 읽지 않고 모습만)
    def login_trouble(self, rule:LoginRule)->str:
        if self.has_dialog:
            return "로그인 단추를 누른 뒤 알림창이 떠서 닫았습니다 (이미 로그인됨 · 비밀번호 안내 등)"
        with self._guard("화면을 볼 수 없습니다"):
            number = self._by_label(self.page.main_frame, rule.password_field).count()
        if self.site() == rule.site and number > 0:
            return "로그인 화면에 그대로 있습니다. 비밀번호가 다르거나 저장된 뒤 바뀌었을 수 있으니 화면의 안내를 보세요"
        return f'다른 화면으로 넘어갔습니다 ({self.site()}). 추가 인증이나 안내 화면일 수 있습니다'

    # 로그인하는 동안 뜬 창 · 알림은 단계의 것으로 보지 않음
    def forget_popups(self):
        self.has_new_window = False
        self.has_dialog = False

    #------------------------------------------------------------------
    # 찾기 => 보이는 것이 모든 프레임을 합쳐 정확히 하나일 때만
    # -in : make = Frame → Locator, shown = 알림에 적을 이름
    # -option : count = 있어야 할 수 (표 한 칸에 입력란이 여럿일 때)
    # -out: Locator (count 개를 가리킴)
    #------------------------------------------------------------------
    def _find(self, make, shown:str, count:int=1):
        from playwright.sync_api import Error
        deadline = time.monotonic() + self.step_timeout_sec
        many_since = None
        while True:
            self.check_stop()
            found:list = []
            total = 0
            for frame in self.page.frames:
                try:
                    locator = make(frame)
                    number = locator.count()
                except Error:                           # 옮겨 가는 중인 프레임
                    if self.is_closed():
                        raise BrowserClosed("브라우저가 닫혔습니다") from None
                    continue
                if number > 0:
                    found.append(locator)
                    total += number
            if len(found) == 1 and total == count:
                return found[0]
            now = time.monotonic()
            if total > count and many_since is None:
                many_since = now
            if total <= count:
                many_since = None
            if many_since is not None and now - many_since > MANY_WAIT_SEC:
                raise StepStopped(f'{shown} 이(가) {total}개 보여 어느 것인지 모릅니다')
            if now > deadline:
                if self.has_new_window:                 # 다음 화면이 새 창에 열려서 못 찾은 것
                    raise StepStopped("레시피에 없는 새 창이 열렸습니다")
                raise StepStopped(f'{shown} 을(를) 찾지 못했습니다')
            with self._guard("화면을 볼 수 없습니다"):
                self.page.wait_for_timeout(POLL_MS)

    # 칸 자체의 이름 (라벨 · 안내 글 · 제목 속성)
    def _by_label(self, frame, text:str):
        return frame.get_by_label(text, exact=True).or_(frame.get_by_placeholder(text, exact=True)).or_(frame.get_by_title(text, exact=True)).filter(visible=True)

    # 누를 수 있는 것의 이름 (단추 · 링크 · 메뉴 · 탭)
    def _by_name(self, frame, target:Target):
        root = frame.locator("table") if target.within == "table" else frame
        found = root.get_by_role("button", name=target.text, exact=True)
        for role in ["link", "menuitem", "tab"]:
            found = found.or_(root.get_by_role(role, name=target.text, exact=True))
        return found.filter(visible=True)

    # 표에서 글이 text 와 똑같은 칸의 바로 오른쪽 칸 ('*휴가사유' 처럼 앞의 별표는 봐줌)
    def _by_row(self, frame, text:str):
        words = r"\s+".join(re.escape(word) for word in text.split())
        title = frame.locator("td, th").filter(has_text=re.compile(rf"^\s*\*?\s*{words}\s*\*?\s*$")).filter(visible=True)
        return title.locator("xpath=following-sibling::*[self::td or self::th][1]")

    # 채우거나 고를 칸 하나 -in : boxes = 칸 안에서 찾을 것 (TEXT_BOXES | 'select:visible')
    def _find_box(self, target:Target, boxes:str):
        if target.by == "label":
            return self._find(lambda frame: self._by_label(frame, target.text), shown=target.shown())
        cell = self._find(lambda frame: self._by_row(frame, target.text), shown=f"표의 '{target.text}' 칸")
        with self._guard(f'{target.shown()} 을(를) 볼 수 없습니다'):
            number = cell.locator(boxes).count()
        if number != target.of:
            raise StepStopped(f"표의 '{target.text}' 칸에 입력란이 {target.of}개여야 하는데 {number}개입니다")
        return cell.locator(boxes).nth(target.index - 1)

    #------------------------------------------------------------------
    # 단계 하나씩
    #------------------------------------------------------------------
    def open(self, url:str):
        with self._guard("화면을 열지 못했습니다"):
            self.page.goto(url, wait_until="load", timeout=self.step_timeout_sec * 2000)
        self._check_refused()

    def expect(self, target:Target):
        if target.by == "row":
            self._find(lambda frame: self._by_row(frame, target.text), shown=f"표의 '{target.text}' 칸")
        elif target.by == "label":
            self._find(lambda frame: self._by_label(frame, target.text), shown=target.shown())
        else:
            self._find(lambda frame: self._by_name(frame, target), shown=target.shown())

    # 누르기 바로 앞에서 화면에 있는 이름으로 한 번 더 막음 (FR-016)
    def click(self, target:Target):
        found = self._find(lambda frame: self._by_name(frame, target), shown=target.shown())
        with self._guard(f'{target.shown()} 을(를) 누르지 못했습니다'):
            element = found.element_handle()            # 이름을 본 바로 그것을 누름 (그 사이 다른 것으로 바뀌면 오류)
            names = element.evaluate(READ_NAMES)
            words = [find_blocked_word(name=name, extra_words=self.extra_words) for name in names]
            word = next((word for word in words if word != ""), "")      # [bong][2026-12-30] 처음 걸린 낱말 (DA-038)
            if word == "":
                element.click()
        if word != "":
            raise BlockedName(f'{target.shown()} 은(는) 누르면 안 되는 단추입니다 (규칙: {word})', word=word)

    def fill(self, target:Target, text:str):
        box = self._find_box(target, boxes=TEXT_BOXES)
        with self._guard(f'{target.shown()} 을(를) 채우지 못했습니다'):
            is_password = box.evaluate("e => e.type === 'password'")
            if not is_password:
                # [bong][2026-12-25] 마지막 글자는 글쇠로 누름 => 달력이 붙은 칸은 글쇠를 뗄 때만 날짜를 기억해, 한 번에 넣으면 칸을 떠날 때 비워짐 (실제 화면에서 확인)
                box.fill(text[:-1])
                box.press_sequentially(text[-1:])
                box.press("Tab")                        # 칸을 떠나야 날짜 칸의 달력이 닫히고 값이 정해짐
        if is_password:                                 # 비밀번호 칸은 로그인 단계에서만 (FR-018)
            raise StepStopped(f'{target.shown()} 은(는) 비밀번호 칸이라 채우지 않습니다')

    def select(self, target:Target, text:str):
        box = self._find_box(target, boxes="select:visible")
        with self._guard(f'{target.shown()} 을(를) 고르지 못했습니다'):
            options = box.evaluate(READ_OPTIONS)
            is_there = options.count(text) == 1
            if is_there:
                box.select_option(index=options.index(text))
        if not is_there:
            raise StepStopped(f"{target.shown()} 에서 '{text}' 을(를) 고를 수 없습니다")

    #------------------------------------------------------------------
    # [bong][2026-12-25] 쇼핑 (DA-028)
    #------------------------------------------------------------------
    # 검색 결과의 그림 (파일로 남기지 않음) -out: PNG 내용
    def list_picture(self)->bytes:
        with self._guard("검색 결과를 볼 수 없습니다"):
            self.page.wait_for_timeout(500)             # 검색을 누른 바로 뒤라 다음 화면으로 막 넘어가는 중일 수 있음
            with contextlib.suppress(Exception):        # 광고 등으로 통신이 끝나지 않는 화면도 있어, 기다려 보기만 함
                self.page.wait_for_load_state("networkidle", timeout=5000)
            width, height = self.page.evaluate("[document.documentElement.clientWidth, document.documentElement.scrollHeight]")
            return self.page.screenshot(full_page=True, scale="css", clip={"x": 0, "y": 0, "width": width, "height": min(height, MAX_LIST_HEIGHT)})

    # 고른 상품의 화면 열기 => 단추를 누르지 않고 링크의 주소로 (새 창으로 열리는 곳이 많음) -out: 화면에 적힌 이름
    def open_item(self, item:ShopItem, sites:list[str])->str:
        with self._guard("검색 결과를 볼 수 없습니다"):
            links = self.page.evaluate(READ_LINKS)
        href, name, count = find_item_link(links=links, item=item)
        if href == "":
            raise StepStopped("고른 상품을 화면에서 찾지 못했습니다" if count == 0 else f'고른 상품과 이름 · 가격이 같은 것이 {count}개라 어느 것인지 모릅니다')
        if not is_safe_url(href) or site_of(href) not in sites:
            raise StepStopped(f'상품의 주소가 레시피에 없는 사이트입니다: {site_of(href)}')
        self.open(href)
        return name

    # 이름 · 가격을 다시 보고 담기 단추를 한 번 누름 -out: 담겼다는 글이 나왔으면 True
    def add_to_cart(self, target:Target, item:ShopItem, done:str)->bool:
        button = self._find(lambda frame: self._by_name(frame, target), shown=target.shown())
        with self._guard("상품 화면을 볼 수 없습니다"):
            near_text = button.evaluate(READ_NEAR_BUTTON)
            lines = [line.strip() for line in self.page.evaluate("document.body.innerText").split("\n")]
            number_before = self.page.get_by_text(done).filter(visible=True).count()
        if not any(is_same_name(line, item.name) for line in lines):
            raise StepStopped("상품 화면의 이름이 고른 것과 달라 담지 않았습니다")
        if not has_price(text=near_text, price=item.price):
            raise StepStopped(f'상품 화면의 가격이 고를 때({item.price:,}원)와 달라 담지 않았습니다')
        if number_before > 0:                           # 누르기 전부터 있는 글로는 담겼는지 알 수 없음
            raise StepStopped(f"누르기 전부터 '{done}' 이(가) 보여 담겼는지 알 수 없습니다")
        self.click(target)
        deadline = time.monotonic() + self.step_timeout_sec
        while time.monotonic() < deadline:
            with self._guard("담은 뒤의 화면을 볼 수 없습니다"):
                if done in self.dialog_text or self.page.get_by_text(done).filter(visible=True).count() > 0:
                    self.forget_popups()
                    return True
                self.page.wait_for_timeout(POLL_MS)
        return False

    # 채운 값이 그대로 있는지 (FR-020) => 화면의 글은 돌려주지 않고 같은지만
    def has_value(self, target:Target, text:str, is_select:bool)->bool:
        box = self._find_box(target, boxes="select:visible" if is_select else TEXT_BOXES)
        with self._guard(f'{target.shown()} 을(를) 다시 읽지 못했습니다'):
            now_text = box.evaluate(READ_SELECTED) if is_select else box.input_value()
        return now_text.strip() == text.strip()

    #------------------------------------------------------------------
    # 저장된 로그인 넣기 (FR-006) => 한 번만 부른다
    # - 넣기 바로 앞에서 그 칸이 든 화면의 주소와 칸의 종류를 다시 본다
    # -out: 로그인 단추까지 눌렀으면 True (비밀번호가 없으면 아이디만 넣고 False)
    #------------------------------------------------------------------
    def login(self, rule:LoginRule, secret:LoginSecret)->bool:
        id_box = self._find(lambda frame: self._by_label(frame, rule.id_field), shown=f"'{rule.id_field}' 칸")
        self._put(id_box, text=secret.id, site=rule.site, kinds=("text", "email", "tel"), shown=f"'{rule.id_field}' 칸")
        if secret.password == "":
            return False
        password_box = self._find(lambda frame: self._by_label(frame, rule.password_field), shown=f"'{rule.password_field}' 칸")
        self._put(password_box, text=secret.password, site=rule.site, kinds=("password",), shown=f"'{rule.password_field}' 칸")
        self.click(Target(by="name", text=rule.button))
        return True

    def _put(self, box, text:str, site:str, kinds:tuple, shown:str):
        from playwright.sync_api import Error
        reason = ""
        kind = ""
        try:
            element = box.element_handle()              # 주소를 확인한 그 화면의 칸에만 들어가게 붙잡아 둠
            url = element.owner_frame().url
            if not is_safe_url(url) or site_of(url) != site or self.site() != site:
                reason = f'로그인 화면의 주소가 레시피({site})와 달라 아무것도 넣지 않았습니다'
            elif element.evaluate("e => e.type") not in kinds:
                reason = f'{shown}의 종류가 달라 넣지 않았습니다'
            else:
                element.fill(text)
        except Error as e:
            kind = type(e).__name__
        if kind != "":                                  # except 를 벗어난 뒤에 냄 => 비밀번호가 든 원래 오류가 붙지 않음
            raise self._make_error(text=f'{shown}을 채우지 못했습니다', kind=kind)
        if reason != "":
            raise StepStopped(reason)
