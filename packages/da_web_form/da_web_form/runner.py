#----------------------------------------------------------------------
# 화면 레시피 실행 (DA-026) — 정해진 차례대로 하고, 다르면 멈추고, 끝에는 사람에게 넘긴다
# - 실패한 단계를 다시 하지 않는다 (FR-019). 로그인도 한 번만 시도한다 (FR-007)
#
# 호출 예시
# runner = WebFormRunner(browser=browser, notify=print, login_wait_sec=300)
# run = runner.run(recipe=recipe, values=values, secret=secret)      # 넘긴 뒤 바로 돌아옴. 창이 닫히기는 부르는 쪽이 기다림
#----------------------------------------------------------------------
import time

from .types import BrowserClosed, FormValue, LoginSecret, StepStopped, WebFormRun, WebRecipe
from .values import fill_text

__all__ = ["WebFormRunner"]


class WebFormRunner:

    # -in : browser = PlaywrightBrowser (또는 같은 모양의 시험용), notify = 진행 알림
    def __init__(self, browser, notify, login_wait_sec:float=300, step_timeout_sec:float=15):
        self.browser = browser
        self.notify = notify
        self.login_wait_sec = login_wait_sec
        self.step_timeout_sec = step_timeout_sec
        self.person_sec = 0.0                           # 사람이 로그인하는 데 쓴 시간

    #------------------------------------------------------------------
    # 모든 단계 하기
    # -in : values = 승인받은 값, secret = 저장된 로그인 (없으면 None → 사람이 로그인)
    # -option : run = 결과를 적을 곳 (예외가 나도 어디까지 했는지 남게)
    # -out: WebFormRun (멈춘 까닭은 message 에. 브라우저를 띄우지 못한 것만 예외로 올라감)
    #------------------------------------------------------------------
    def run(self, recipe:WebRecipe, values:dict[str, FormValue], secret:LoginSecret | None, run:WebFormRun | None=None)->WebFormRun:
        work = recipe.steps[:-1]                        # 마지막은 사람에게 넘기기
        if run is None:
            run = WebFormRun()
        run.steps_total = len(work)
        run.approved = True
        started = time.monotonic()
        shown = "첫 화면 열기"
        try:
            self.browser.start(recipe.start)
            for number, step in enumerate(work, start=1):
                shown = f'{number}단계 {step.shown()}'
                self.notify(f'[{number}/{len(work)}] {step.shown()}')
                if step.kind == "login":
                    self._login(recipe=recipe, secret=secret, run=run)
                    secret = None                       # 저장된 비밀번호는 더 들고 있지 않음
                else:
                    self._check_place(recipe)
                    self._do(step=step, values=values)
                run.steps_done = number
            shown = "채운 값 확인"
            self._check_place(recipe)
            different = self._find_different(work=work, values=values)
            self._check_place(recipe)                   # 확인하는 동안 알림창 · 새 창이 떴는지
            run.end = "done"
            if len(different) > 0:
                run.end = "different"
                run.message = f'채운 값이 화면과 다릅니다. 직접 고쳐 주세요: {", ".join(different)}'
        except KeyboardInterrupt:                       # 더 누르지 않고 멈춤
            run.end = "cancelled"
            run.message = "멈췄습니다"
        except BrowserClosed as e:
            run.end = "closed"
            run.message = str(e)
        except StepStopped as e:
            run.end = "stopped"
            run.message = f'{shown}에서 멈췄습니다. {e}'
        run.fill_sec = round(time.monotonic() - started - self.person_sec, 1)
        self.browser.release()
        return run

    # 로그인이 끝난 뒤 로그인 화면으로 돌아왔으면 풀린 것 => 다시 로그인하지 않고 멈춤
    def _check_place(self, recipe:WebRecipe):
        self.browser.check_place(recipe.sites)
        login = recipe.login
        if login is not None and self.browser.site() == login.site:
            raise StepStopped("로그인이 풀렸습니다")

    def _do(self, step, values:dict):
        if step.kind == "open":
            self.browser.open(step.value)
        elif step.kind == "click":
            self.browser.click(step.target)
        elif step.kind == "expect":
            self.browser.expect(step.target)
        elif step.kind == "fill":
            self.browser.fill(step.target, fill_text(step.value, values))
        elif step.kind == "select":
            self.browser.select(step.target, fill_text(step.value, values))

    #------------------------------------------------------------------
    # 로그인 => 저장된 것이 있으면 한 번 넣어 보고, 안 되면 사람을 기다림
    #------------------------------------------------------------------
    def _login(self, recipe:WebRecipe, secret:LoginSecret | None, run:WebFormRun):
        rule = recipe.login
        if self.browser.site() != rule.site:
            raise StepStopped(f'로그인 화면의 주소가 레시피({rule.site})와 달라 아무것도 넣지 않았습니다')
        if secret is not None:
            is_sent = self.browser.login(rule, secret)
            if is_sent and self.browser.wait_for_site(rule.done_site, self.step_timeout_sec):
                run.login = "auto"
                self.browser.forget_popups()
                return
            if is_sent:                                 # 틀렸는지, 추가 인증인지는 알 수 없음 => 다시 넣지 않음 (계정이 잠기지 않게)
                self.notify("  자동으로 로그인하지 못했습니다. 비밀번호를 다시 넣지는 않습니다")
                self.notify(f'  {self.browser.login_trouble(rule)}')          # [bong][2026-12-25] 어디서 막혔는지

        minutes = max(1, round(self.login_wait_sec / 60))
        self.notify(f'  브라우저에서 직접 로그인해 주세요 ({minutes}분 기다림)')
        run.login = "person"
        waiting_from = time.monotonic()
        is_done = self.browser.wait_for_site(rule.done_site, self.login_wait_sec)
        self.person_sec += time.monotonic() - waiting_from
        if not is_done:
            raise StepStopped("기다리는 시간 안에 로그인하지 않았습니다")
        self.browser.forget_popups()

    # 채운 칸을 모두 다시 읽어 견줌 -out: 다른 칸의 이름들
    def _find_different(self, work:list, values:dict)->list[str]:
        different:list = []
        for step in work:
            if step.kind in ("fill", "select"):
                is_same = self.browser.has_value(step.target, fill_text(step.value, values), is_select=step.kind == "select")
                if not is_same:
                    different.append(step.target.shown())
        return different
