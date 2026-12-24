#----------------------------------------------------------------------
# 시험용 화면 · 표시 · 시계 — 윈도우 없이 되풀이(loop)를 시험한다. 제품에서는 쓰지 않는다
#----------------------------------------------------------------------
from PIL import Image, ImageDraw

from .types import GuideError, WindowInfo, WindowState

__all__ = ["FakeClock", "FakeScreen", "FakeOverlay", "scene"]


# 화면 하나 (색이 다르면 크게 바뀐 화면)
def scene(color:str, elements:list=(), texts:list=())->dict:
    image = Image.new("RGB", (400, 300), color)
    ImageDraw.Draw(image).rectangle((10, 60, 60, 90), fill="white" if color != "white" else "gray")      # 한 색이면 막힌 화면으로 봄
    return {"image": image, "elements": list(elements), "texts": list(texts)}


# 쉬면 시간이 가고, 정해 둔 때에 일이 일어남
class FakeClock:

    def __init__(self):
        self.now = 0.0
        self.plans:list = []                            # [(때, 할 일)]

    def __call__(self)->float:
        return self.now

    def at(self, when:float, action):
        self.plans.append((when, action))

    def sleep(self, seconds:float):
        self.now += seconds
        due = [plan for plan in self.plans if plan[0] <= self.now]
        self.plans = [plan for plan in self.plans if plan[0] > self.now]
        for _, action in due:
            action()


class FakeScreen:

    def __init__(self, first:dict):
        self.window = WindowInfo(id=1, app="approval.exe", title="전자결재 - 홍길동")
        self.scenes:dict = {1: first}                   # 창 번호 → 지금 화면
        self.boxes:dict = {1: (100, 100, 500, 400)}
        self.front = 1
        self.popup = 0                                  # 고른 창이 띄운 창 번호
        self.grabs = 0
        self.is_failing = False

    def list_windows(self)->list:
        return [self.window]

    def follow(self, window:WindowInfo)->WindowInfo:
        if self.popup != 0:
            return WindowInfo(id=self.popup, app=window.app, title="팝업")
        return window

    def state(self, window:WindowInfo)->WindowState:
        if window.id not in self.scenes:
            return WindowState(is_open=False)
        return WindowState(is_open=True, is_front=self.front == window.id, box=self.boxes[window.id])

    def grab(self, window:WindowInfo):
        self.grabs += 1
        if self.is_failing or window.id not in self.scenes:
            raise GuideError("창을 찍지 못했습니다")
        return self.scenes[window.id]["image"].copy()

    def read_elements(self, window:WindowInfo)->tuple:
        now = self.scenes[window.id]
        return list(now["elements"]), list(now["texts"]), False


# 부른 것을 차례로 적음
class FakeOverlay:

    def __init__(self):
        self.log:list = []
        self.is_shown = False
        self.pressed:list = []

    def show(self, box:tuple, text:str, is_caution:bool):
        self.is_shown = True
        self.log.append(("show", box, text, is_caution))

    def hide(self):
        self.is_shown = False
        self.log.append(("hide",))

    def status(self, text:str):
        self.log.append(("status", text))

    def events(self)->list:
        pressed = self.pressed
        self.pressed = []
        return pressed

    def close(self):
        self.log.append(("close",))
