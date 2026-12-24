#----------------------------------------------------------------------
# 화면 안내에서 주고받는 자료 (DA-025 5장)
# - 자리(box)는 모두 (왼쪽, 위, 오른쪽, 아래). 화면(ScreenShot) 안의 자리는 창 그림의 왼쪽 위가 (0, 0)
# - 화면은 메모리에만 둔다 => 파일로 적는 함수를 만들지 않는다 (FR-004)
#----------------------------------------------------------------------
from dataclasses import dataclass, field
from typing import Protocol

from PIL import Image                                   # pip install pillow==13.0.0

__all__ = ["GuideError", "WindowInfo", "WindowState", "ScreenElement", "ScreenText", "ScreenShot", "GuideStep", "GuideRun",
           "GuideSettings", "ScreenSource", "Overlay"]

Box = tuple[int, int, int, int]


# 안내를 시작하거나 이어 갈 수 없음 (글은 사용자에게 그대로 보임)
class GuideError(Exception):
    pass


# 열린 창 하나. title 에는 고객 이름 같은 것이 있을 수 있어 모델 · 기록에 넘기지 않는다 (FR-001a · FR-018)
@dataclass(frozen=True)
class WindowInfo:
    id: int
    app: str                        # 'approval.exe'
    title: str
    pid: int = 0


# 창의 지금 상태
@dataclass(frozen=True)
class WindowState:
    is_open: bool                   # 창이 아직 있는지
    is_front: bool = False          # 맨 앞에 있는지 (가려졌거나 최소화면 False)
    box: Box = (0, 0, 0, 0)         # 모니터에서의 자리


# 누를 수 있는 것 하나
@dataclass(frozen=True)
class ScreenElement:
    role: str                       # '단추' · '입력칸' · '메뉴' …
    name: str
    box: Box
    state: str = ""                 # '켜짐' · '비어 있음' …
    is_secret: bool = False         # 비밀번호 칸


# 누를 수 없는 글 (표의 칸 등) => 이름이 같은 단추가 어느 줄의 것인지 가리는 데 씀
@dataclass(frozen=True)
class ScreenText:
    text: str
    box: Box


@dataclass
class ScreenShot:
    image: Image.Image              # 비밀번호 칸을 가린 뒤의 창 그림
    window: WindowInfo              # 실제로 찍은 창 (고른 창이나 그 창이 띄운 팝업)
    box: Box                        # 모니터에서의 자리
    elements: list = field(default_factory=list)
    texts: list = field(default_factory=list)
    is_cut: bool = False            # 단추가 많아 앞부분만 담았는지


# 다음 할 일. action = 'point' | 'not_found' | 'done' | 'scroll' | 'tell'(단추 목록이 없어 말로만)
@dataclass(frozen=True)
class GuideStep:
    action: str
    text: str
    element: ScreenElement | None = None
    is_caution: bool = False


# 안내 하나의 결과
@dataclass
class GuideRun:
    app: str
    steps: list = field(default_factory=list)           # 표시한 GuideStep 들
    end: str = ""                                       # END_TEXTS 의 이름
    message: str = ""
    model_calls: int = 0
    seconds: list = field(default_factory=list)         # 화면이 멈춘 뒤 표시까지 걸린 시간


@dataclass(frozen=True)
class GuideSettings:
    max_steps: int = 20
    max_minutes: float = 10


# 창 보기 — 윈도우는 windows/window.py, 시험은 fake.py
class ScreenSource(Protocol):
    def list_windows(self)->list[WindowInfo]: ...
    def follow(self, window:WindowInfo)->WindowInfo: ...                 # 그 창이 띄운 팝업이 앞에 있으면 팝업을, 아니면 그대로
    def state(self, window:WindowInfo)->WindowState: ...
    def grab(self, window:WindowInfo)->Image.Image: ...                 # 그림만 (바뀌었는지 볼 때)
    def read_elements(self, window:WindowInfo)->tuple[list[ScreenElement], list[ScreenText], bool]: ...


# 표시 — 윈도우는 별도 프로세스(overlay_link.py), 시험은 fake.py
class Overlay(Protocol):
    def show(self, box:Box, text:str, is_caution:bool)->None: ...       # box = 모니터에서의 자리
    def hide(self)->None: ...
    def status(self, text:str)->None: ...
    def events(self)->list[str]: ...                                    # 그사이 누른 것 ['stop', 'again']
    def close(self)->None: ...
