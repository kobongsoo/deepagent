#----------------------------------------------------------------------
# 안내 되풀이 (plan '흐름') — 보고 · 묻고 · 표시하고 · 바뀌기를 기다림
# - 운영체제를 모른다 => 창 보기(ScreenSource) · 표시(Overlay)를 밖에서 받는다. 시험은 fake.py 로
# - 직접 누르는 기능은 없다 (FR-014)
#
# 호출 예시
# guide = GuideLoop(source=source, overlay=overlay, picker=picker, settings=GuideSettings(), notify=print)
# run = guide.run(goal='연차를 올리고 싶어', window=window)     # run.end = 'done' …
#----------------------------------------------------------------------
import threading
import time

from .changes import CURSOR_CELLS, changed_cells, inside, compare, elements_key, is_settled, shrink
from .mask import is_blocked, mask_secrets
from .types import GuideError, GuideRun, GuideSettings, GuideStep, ScreenShot, WindowInfo

__all__ = ["GuideLoop", "END_TEXTS"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
POLL_SEC = 0.5                      # 화면이 바뀌었는지 보는 간격
MODEL_POLL_SEC = 0.1                # 모델을 기다리는 동안 [그만]을 보는 간격
SETTLE_SEC = 5                      # 이만큼 지나도 멈추지 않으면 움직이는 화면으로 보고 그냥 찍음
SECRET_WAIT_SEC = 2                 # 비밀번호를 적다가 이만큼 멈추면 다 적은 것으로 봄
NOT_FOUND_WAIT_SEC = 60             # 못 찾은 뒤 화면이 그대로면 끝내기까지
MAX_SAME = 3                        # 같은 자리를 이만큼 표시했는데 그대로면 물음
MAX_STALE = 3                       # 답하는 사이 화면이 바뀐 일이 이어지면 [다시 보기]를 기다림
BLIND_TEXT = "단추 이름을 읽을 수 없는 화면이라 표시 없이 말로만 안내합니다. 비밀번호가 보이는 화면에서는 쓰지 마세요"
END_TEXTS = {"done": "끝난 것으로 보입니다", "stopped": "그만뒀습니다", "not_found": "이 화면에서 못 찾았습니다",
             "max_steps": "단계가 너무 많아 멈췄습니다", "max_minutes": "시간이 다 되어 멈췄습니다", "window_closed": "고른 창이 닫혀 멈췄습니다",
             "blocked": "이 프로그램은 화면을 볼 수 없게 막혀 있습니다", "unseen": "창을 볼 수 없어 멈췄습니다", "model_error": "모델 서버가 답하지 않아 멈췄습니다"}


# 되풀이를 끝냄 (안에서만 씀)
class _End(Exception):

    def __init__(self, name:str, detail:str=""):
        super().__init__(name)
        self.name = name
        self.detail = detail


class GuideLoop:

    # -option : notify = 단계 글을 받을 함수, clock · sleep = 시험에서 바꿔 넣음
    def __init__(self, source, overlay, picker, settings:GuideSettings, notify=None, clock=time.monotonic, sleep=time.sleep):
        self.source = source
        self.overlay = overlay
        self.picker = picker
        self.settings = settings
        self.notify = notify
        self.clock = clock
        self.sleep = sleep
        self.deadline = 0.0
        self.is_asked_again = False                     # [다시 보기]를 눌렀는지

    #------------------------------------------------------------------
    # 안내 하나 => 끝난 까닭은 결과에 담고, 표시는 어떻게 끝나든 지운다
    # -in : goal = 사용자 질문, window = 사용자가 고른 창
    #------------------------------------------------------------------
    def run(self, goal:str, window:WindowInfo)->GuideRun:
        run = GuideRun(app=window.app)
        self.deadline = self.clock() + self.settings.max_minutes * 60
        try:
            self._steps(run=run, goal=goal, window=window)
        except _End as e:
            run.end = e.name
            run.message = e.detail if e.detail != "" else END_TEXTS[e.name]
        finally:
            self.overlay.hide()
            run.model_calls = getattr(self.picker, "calls", 0)
        return run

    def _steps(self, run:GuideRun, goal:str, window:WindowInfo):
        done_texts:list = []
        last_key = None                                 # 지난번 표시한 곳과 그때의 화면
        same_count = 0
        stale_count = 0
        is_blind_told = False                           # 단추 이름을 못 읽는다고 알렸는지
        changed_at = None                               # 화면이 바뀐 때 (None 이면 창이 앞에 온 때부터 잼)
        while True:
            if len(run.steps) >= self.settings.max_steps:
                raise _End("max_steps")

            # 1) 창이 앞에 있고 화면이 멈추기를 기다려 찍음
            self._wait_front(window)
            if changed_at is None:
                changed_at = self.clock()
            shot, small = self._take(window)
            if len(shot.elements) == 0 and not is_blind_told:
                self._tell(BLIND_TEXT)
                is_blind_told = True

            # 2) 모델에 묻고, 답하는 사이 화면이 달라졌으면 버림 (낡은 자리를 짚지 않게)
            self.overlay.status("보는 중…")
            step = self._ask(goal=goal, done_texts=done_texts, shot=shot)
            if self._is_stale(window=window, shot=shot, small=small):
                stale_count += 1
                if stale_count >= MAX_STALE:
                    self.overlay.status("화면이 계속 바뀝니다. 멈추면 [다시 보기]를 누르세요")
                    self._wait_again()
                    stale_count = 0
                continue
            stale_count = 0

            # 3) 끝남
            if step.action == "done":
                self._tell(step.text)
                raise _End("done", step.text)

            # 4) 같은 자리를 되풀이하는지
            if step.action == "point":
                key = (shot.window.id, step.element.role, step.element.name, step.element.box, elements_key(shot.elements))
                same_count = same_count + 1 if key == last_key else 1
                last_key = key
                if same_count > MAX_SAME:
                    self._tell("같은 곳을 세 번 알려 드렸지만 화면이 그대로입니다. 다른 방법이 있는지 확인하고 [다시 보기]를 누르세요")
                    self._wait_change(window=window, shot=shot, small=small, step=None)
                    last_key = None
                    changed_at = self.clock()
                    continue

            # 5) 표시하고 바뀌기를 기다림
            run.steps.append(step)
            run.seconds.append(round(self.clock() - changed_at, 2))
            self._show(step=step, shot=shot)
            is_changed = self._wait_change(window=window, shot=shot, small=small, step=step)
            changed_at = self.clock()
            if is_changed and step.action in ["point", "tell"]:
                done_texts.append(step.text)

    #######################################################################################################
    # 기다리기 — 어디서 기다리든 [그만]과 시간 상한을 본다
    #######################################################################################################
    def _check(self):
        for event in self.overlay.events():
            if event == "stop":
                raise _End("stopped")
            if event == "again":
                self.is_asked_again = True
        if self.clock() > self.deadline:
            raise _End("max_minutes")

    def _pause(self, seconds:float=POLL_SEC):
        self._check()
        self.sleep(seconds)
        self._check()

    # 고른 창(이나 그 팝업)이 맨 앞에 올 때까지 => 대신 앞으로 가져오지는 않음
    def _wait_front(self, window:WindowInfo):
        is_told = False
        while True:
            self._check()
            target = self.source.follow(window)
            state = self.source.state(target)
            if not state.is_open and target.id == window.id:
                raise _End("window_closed")
            if state.is_front:
                return
            if not is_told:
                self.overlay.hide()
                self.overlay.status("안내할 창을 눌러 앞으로 가져와 주세요")
                is_told = True
            self._pause()

    def _wait_again(self):
        self.is_asked_again = False
        while not self.is_asked_again:
            self._pause()
        self.is_asked_again = False

    #------------------------------------------------------------------
    # 화면이 바뀌기를 기다림 => 바뀐 것을 알면 옛 표시부터 지운다 (FR-010)
    # -in : step = 표시한 것 (None 이면 표시 없이 기다리기만)
    # -out: bool = 화면이 바뀌었는지 (창을 옮겼거나 [다시 보기]면 False)
    #------------------------------------------------------------------
    def _wait_change(self, window:WindowInfo, shot:ScreenShot, small, step:GuideStep | None)->bool:
        self.is_asked_again = False
        started = self.clock()
        is_hidden = False
        typed_cells = 0                                 # 비밀번호 칸 안에서 달라진 칸의 최댓값 (깜박이는 커서로는 늘지 않음)
        typed_at = started                              # 그 값이 마지막으로 늘어난 때
        while True:
            self._pause()
            if self.is_asked_again:
                self.overlay.hide()
                return False
            is_waited_enough = self.clock() - started > NOT_FOUND_WAIT_SEC
            if step is not None and step.action == "not_found" and is_waited_enough:
                raise _End("not_found")

            # 1) 팝업이 뜨거나 닫힘
            target = self.source.follow(window)
            state = self.source.state(target)
            if not state.is_open and target.id == window.id:
                raise _End("window_closed")
            if target.id != shot.window.id and state.is_front:
                self.overlay.hide()
                return True

            # 2) 가려짐 · 최소화 => 숨기고 기다림. 다른 창 위에 표시하지 않음
            if not state.is_front:
                if not is_hidden:
                    self.overlay.hide()
                    self.overlay.status("안내할 창이 가려져 있습니다. 창을 누르면 이어 갑니다")
                    is_hidden = True
                continue

            # 3) 창을 옮기거나 크기를 바꿈
            if state.box != shot.box:
                self.overlay.hide()
                return False

            # 4) 그림이 바뀜. 작은 변화는 단추 목록까지 견줌 (마우스를 올린 색 · 시계로는 다시 보지 않음)
            now = self._grab(target)
            change = compare(small, shrink(now))
            is_changed = change == "large"
            if change == "small" and len(shot.elements) > 0:
                elements, _, _ = self.source.read_elements(target)
                is_changed = elements_key(elements) != elements_key(shot.elements)
                # 비밀번호 칸은 무엇이 들었는지 읽지 않으므로 목록으로는 알 수 없음 => 적다가 멈춘 것으로 봄
                is_secret_step = step is not None and step.element is not None and step.element.is_secret
                if is_secret_step and not is_changed:
                    cells = changed_cells(inside(small=small, box=step.element.box), inside(small=shrink(now), box=step.element.box))
                    if cells > typed_cells:             # 글자가 늘어남 = 아직 적는 중
                        typed_cells = cells
                        typed_at = self.clock()
                    is_filled = typed_cells > CURSOR_CELLS
                    is_changed = is_filled and self.clock() - typed_at > SECRET_WAIT_SEC
            if is_changed:
                self.overlay.hide()
                return True
            if is_hidden and step is not None:          # 다시 앞으로 왔고 화면은 그대로
                self._show(step=step, shot=shot, is_new=False)
                is_hidden = False

    #######################################################################################################
    # 보기 · 묻기 · 표시
    #######################################################################################################
    def _grab(self, target:WindowInfo):
        try:
            return self.source.grab(target)
        except GuideError as e:
            if not self.source.state(target).is_open:
                raise _End("window_closed") from None
            raise _End("unseen", str(e)) from None

    #------------------------------------------------------------------
    # 두 번 이어 같으면 멈춘 것으로 보고 찍음
    # -out: shot = 비밀번호 칸을 가린 화면, small = 견줄 때 쓸 줄인 그림
    #------------------------------------------------------------------
    def _take(self, window:WindowInfo):
        started = self.clock()
        target = self.source.follow(window)
        image = self._grab(target)
        small = shrink(image)
        while self.clock() - started < SETTLE_SEC:
            self._pause()
            target = self.source.follow(window)
            image = self._grab(target)
            before = small
            small = shrink(image)
            if is_settled(before, small):
                break
        elements, texts, is_cut = self.source.read_elements(target)
        if is_blocked(image):
            raise _End("blocked")
        masked = mask_secrets(image=image, elements=elements)
        shot = ScreenShot(image=masked, window=target, box=self.source.state(target).box, elements=elements, texts=texts, is_cut=is_cut)
        return shot, small

    # 모델을 기다리는 동안에도 [그만]을 봄 => 묻기는 다른 줄기에서
    def _ask(self, goal:str, done_texts:list[str], shot:ScreenShot)->GuideStep:
        box:dict = {}

        def work():
            try:
                box["step"] = self.picker.next_step(goal=goal, done_texts=list(done_texts), shot=shot)
            except GuideError as e:
                box["error"] = str(e)
            except Exception as e:                      # 줄기 안의 오류가 조용히 사라지지 않게. 화면 글이 섞일 수 있어 종류만
                box["error"] = f'모델에 묻지 못했습니다 ({type(e).__name__})'

        worker = threading.Thread(target=work, daemon=True)
        worker.start()
        while worker.is_alive():
            worker.join(MODEL_POLL_SEC)
            self._check()
        if "error" in box:
            raise _End("model_error", box["error"])
        return box["step"]

    def _is_stale(self, window:WindowInfo, shot:ScreenShot, small)->bool:
        target = self.source.follow(window)
        state = self.source.state(target)
        if target.id != shot.window.id or not state.is_front or state.box != shot.box:
            return True
        change = compare(small, shrink(self._grab(target)))
        if change == "small" and len(shot.elements) > 0:
            elements, _, _ = self.source.read_elements(target)
            return elements_key(elements) != elements_key(shot.elements)
        return change == "large"

    # 막대와 터미널에 글로
    def _tell(self, text:str):
        self.overlay.hide()
        self.overlay.status(text)
        if self.notify is not None:
            self.notify(text)

    def _show(self, step:GuideStep, shot:ScreenShot, is_new:bool=True):
        if step.action == "point":
            left, top, right, bottom = step.element.box
            box = (shot.box[0] + left, shot.box[1] + top, shot.box[0] + right, shot.box[1] + bottom)
            self.overlay.show(box=box, text=step.text, is_caution=step.is_caution)
            self.overlay.status("표시한 곳을 직접 눌러 주세요")
        else:
            text = step.text
            if step.action == "not_found" and not text.startswith(END_TEXTS["not_found"]):
                text = f'{END_TEXTS["not_found"]}. {text}'
            self.overlay.hide()
            self.overlay.status(text)
        if is_new and self.notify is not None:
            mark = "⚠ " if step.is_caution else ""
            self.notify(mark + (step.text if step.action == "point" else text))
