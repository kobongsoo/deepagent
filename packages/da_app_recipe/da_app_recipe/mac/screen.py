#----------------------------------------------------------------------
# 맥에서 프로그램 하나를 열고 그 창만 다루기 (DA-029) — runner 가 쓰는 화면 규격의 맥 구현
# - 단추 · 칸은 접근성(이름)으로 다룬다. 마우스는 이름 없는 곳을 누를 때만, 키보드는 전혀 쓰지 않는다 (FR-011)
# - 고른 프로그램의 창만 읽고 찍는다. 비밀번호 칸의 값은 읽지 않는다 (FR-015)
#
# 호출 예시
# screen = MacScreen(program=program, step_timeout_sec=15)
# screen.open(paths=[]); items = screen.read_items(); screen.press(items[0])
#----------------------------------------------------------------------
import os
import plistlib
import subprocess
import time

from ..finder import same_text
from ..types import AppClosed, Program, ScreenItem, ScreenNotReady, StepStopped
from . import cf

__all__ = ["MacScreen", "check_mac", "read_bundle"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
MAX_ITEMS = 4000                        # 한 창에서 읽을 것의 상한 (넘으면 다 보지 못한 것이라 멈춤)
MAX_DEPTH = 60
POLL_SEC = 0.2
FRONT_WAIT_SEC = 3.0                    # 앞으로 가져온 뒤 기다리는 시간
WINDOW_SLACK = 3                        # 창 자리를 견줄 때 봐주는 점
ITEM_NAMES = ("AXRole", "AXSubrole", "AXTitle", "AXDescription", "AXPlaceholderValue", "AXEnabled", "AXPosition", "AXSize", "AXIdentifier")
FIELD_ROLES = ("AXTextField", "AXTextArea", "AXComboBox")
BUTTON_ROLES = ("AXButton", "AXLink", "AXRadioButton", "AXTab", "AXMenuButton", "AXDisclosureTriangle")
WINDOW_BUTTONS = ("AXCloseButton", "AXMinimizeButton", "AXZoomButton", "AXFullScreenButton")
SECRET = "AXSecureTextField"
EDGE = 3                                # 화살표를 치워 둘 자리 : 창 오른쪽 끝에서 이만큼 안쪽 (점)


#----------------------------------------------------------------------
# 프로그램 묶음(.app)에서 고유 이름과 실행 파일 읽기
# -in : path = '/Applications/Visual Studio Code.app' -out: ('com.microsoft.VSCode', '/Applications/…/MacOS/Code') (읽지 못하면 ScreenNotReady)
#----------------------------------------------------------------------
def read_bundle(path:str)->tuple[str, str]:
    try:
        with open(os.path.join(path, "Contents", "Info.plist"), "rb") as f:
            info = plistlib.load(f)
        binary = os.path.realpath(os.path.join(path, "Contents", "MacOS", info["CFBundleExecutable"]))
        return str(info["CFBundleIdentifier"]), binary
    except (OSError, KeyError, ValueError, plistlib.InvalidFileException):
        raise ScreenNotReady(f'맥 프로그램(.app)이 아니거나 읽을 수 없습니다: {path}') from None


# 권한이 있는지 (묻는 창을 띄우지 않음). 허락은 사람이 시스템 설정에서 함
def check_mac(needs_picture:bool):
    if cf.is_screen_locked():
        raise ScreenNotReady("맥 화면이 잠겨 있습니다. 잠금을 직접 푼 뒤 다시 하세요")
    where = "시스템 설정 → 개인정보 보호 및 보안"
    if not cf.has_ax_permission():
        raise ScreenNotReady(f'맥의 손쉬운 사용 권한이 없습니다. {where} → 손쉬운 사용에서 deepagent 를 돌리는 터미널을 직접 켜 주세요')
    if needs_picture and not cf.has_picture_permission():
        raise ScreenNotReady(f'맥의 화면 기록 권한이 없습니다. {where} → 화면 기록에서 deepagent 를 돌리는 터미널을 직접 켜 주세요')


class MacScreen:

    def __init__(self, program:Program, step_timeout_sec:float=15, check_stop=lambda: None):
        self.program = program
        self.step_timeout_sec = step_timeout_sec
        self.check_stop = check_stop                    # [bong][2026-12-27] 기다리는 동안 멈춤을 눌렀는지 (눌렀으면 KeyboardInterrupt)
        self.binary = read_bundle(program.path)[1]
        self.pids:list = []                             # 내가 다룰 수 있는 프로그램 (새로 띄웠으면 그것만)
        self.pid = 0
        self.app = None
        self.window = None

    #######################################################################################################
    # 프로그램 · 창
    #######################################################################################################
    #------------------------------------------------------------------
    # 프로그램 열기 => 셸을 거치지 않음. 명령과 인자는 설정에서만 오고, 레시피는 경로만 넘김
    # -in : paths = 열 폴더 · 파일의 전체 경로 (부르는 쪽이 허락한 폴더 안인지 이미 봄)
    # -option : title = 창 제목에 든 말 ('' 이면 창이 하나여야 함)
    #------------------------------------------------------------------
    def open(self, paths:list[str], title:str="", is_same:bool=False):
        before = cf.running_pids(self.binary)
        if self.program.command != "":
            command = [self.program.command, *self.program.args, *paths]
        else:
            command = ["/usr/bin/open"] + (["-n"] if self.program.new_instance else []) + ["-a", self.program.path, *paths]
            if len(self.program.args) > 0:
                command += ["--args", *self.program.args]
        # 코드 편집기 계열이 '파이썬처럼 돌기' 로 켜지지 않게 이 변수만 뺌
        environment = {name: value for name, value in os.environ.items() if name != "ELECTRON_RUN_AS_NODE"}
        try:
            done = subprocess.run(command, env=environment, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=self.step_timeout_sec)
        except (OSError, subprocess.TimeoutExpired) as e:
            raise StepStopped(f'프로그램을 열지 못했습니다 ({type(e).__name__})') from None
        if done.returncode != 0:
            raise StepStopped(f'프로그램을 열지 못했습니다 (종료 코드 {done.returncode})')

        # 새로 뜬 것이 있으면 그것만 다룸 => 사용자가 쓰던 창을 건드리지 않게
        until = time.monotonic() + self.step_timeout_sec
        while time.monotonic() < until:
            now = cf.running_pids(self.binary)
            fresh = [pid for pid in now if pid not in before]
            self.pids = fresh if len(fresh) > 0 else now
            if len(self.pids) > 0 and self._find_windows(title, is_same):
                break
            time.sleep(POLL_SEC)
            self.check_stop()
        self.choose_window(title, is_same)
        self.bring_front()

    # 맞는 창들 -option : is_same = 제목이 똑같아야 함 [bong][2026-12-27] -out: [(pid, 창), …]
    def _find_windows(self, title:str, is_same:bool=False)->list[tuple]:
        found:list = []
        for pid in self.pids:
            for window in cf.read_attribute(cf.app_element(pid), "AXWindows") or []:
                facts = cf.read_attributes(window, ("AXSubrole", "AXTitle"))
                name = facts.get("AXTitle")
                name = name if isinstance(name, str) else ""
                is_right = same_text(name, title) if is_same else title in name
                if facts.get("AXSubrole") == "AXStandardWindow" and is_right:
                    found.append((pid, window))
        return found

    # 다룰 창 정하기 => 정확히 하나일 때만 (나타날 때까지 기다림)
    def choose_window(self, title:str, is_same:bool=False):
        until = time.monotonic() + self.step_timeout_sec
        found = self._find_windows(title, is_same)
        while len(found) != 1 and time.monotonic() < until:
            time.sleep(POLL_SEC)
            self.check_stop()
            found = self._find_windows(title, is_same)
        if len(found) != 1:
            raise StepStopped("창을 찾지 못했습니다" if len(found) == 0 else f'맞는 창이 {len(found)}개라 고르지 않았습니다')
        self.pid, self.window = found[0]
        self.app = cf.app_element(self.pid)

    def title_has(self, text:str)->bool:
        return text in str(cf.read_attribute(self.window, "AXTitle") or "")

    # 앞으로 가져오기 (열 때와 사람에게 물은 바로 뒤에만 부름)
    def bring_front(self):
        cf.set_attribute(self.app, "AXFrontmost", True)
        cf.do_action(self.window, "AXRaise")
        until = time.monotonic() + FRONT_WAIT_SEC
        while cf.read_attribute(self.app, "AXFrontmost") is not True and time.monotonic() < until:
            time.sleep(POLL_SEC)
            self.check_stop()

    #------------------------------------------------------------------
    # 아직 그 창인지 (단계마다 앞뒤로 부름, FR-010) => 다르면 멈춤
    #------------------------------------------------------------------
    def check_place(self):
        if cf.is_screen_locked():
            raise StepStopped("맥 화면이 잠겨 멈췄습니다")
        if cf.main_program_path(self.pid) != self.binary:
            raise AppClosed("프로그램이 닫혔습니다")
        if cf.read_attribute(self.window, "AXRole") != "AXWindow":
            raise AppClosed("다루던 창이 닫혔습니다")
        if cf.read_attribute(self.app, "AXFrontmost") is not True:
            raise StepStopped("다른 프로그램이 앞에 와서 멈췄습니다")
        for child in cf.read_attribute(self.window, "AXChildren") or []:
            if isinstance(child, cf.Ref) and cf.read_attribute(child, "AXRole") == "AXSheet":
                raise StepStopped("알림이나 확인 창이 떠 있습니다")
        focused = cf.read_attribute(self.app, "AXFocusedWindow")
        if isinstance(focused, cf.Ref) and not cf.is_same(focused, self.window):
            raise StepStopped("같은 프로그램의 다른 창이 앞에 떴습니다")

    #######################################################################################################
    # 읽기
    #######################################################################################################
    #------------------------------------------------------------------
    # 창 안의 것 모두 -out: list[ScreenItem]
    #------------------------------------------------------------------
    def read_items(self)->list[ScreenItem]:
        items:list = []
        self.seen_count = 0
        self._walk(element=self.window, depth=0, items=items)
        if self.seen_count >= MAX_ITEMS:
            raise StepStopped("화면에 있는 것이 너무 많아 다 살피지 못했습니다")
        return items

    def _walk(self, element, depth:int, items:list):
        for child in cf.read_attribute(element, "AXChildren") or []:
            if not isinstance(child, cf.Ref) or depth > MAX_DEPTH or self.seen_count >= MAX_ITEMS:
                continue
            self.seen_count += 1
            facts = cf.read_attributes(child, ITEM_NAMES)
            item = self._read_item(element=child, facts=facts)
            if item is not None:
                items.append(item)
            if item is not None and item.kind == "row":     # 줄 안의 글 => 줄의 이름이기도 하고 화면의 글이기도 함
                inside:list = []
                self._walk(element=child, depth=depth + 1, items=inside)
                item.names += [name for found in inside if found.kind == "text" for name in found.names]
                items += inside
            elif item is None or item.kind not in ("text", "secret", "field"):      # [bong][2026-12-27] 칸 안의 돋보기 같은 단추는 칸의 일부로 봄
                self._walk(element=child, depth=depth + 1, items=items)

    # 하나 읽기 (자리가 없거나 이름 · 종류로 쓸모없으면 None)
    def _read_item(self, element, facts:dict)->ScreenItem | None:
        role = facts.get("AXRole")
        subrole = facts.get("AXSubrole")
        position = facts.get("AXPosition")
        size = facts.get("AXSize")
        if not isinstance(position, tuple) or not isinstance(size, tuple) or size[0] <= 0 or size[1] <= 0 or subrole in WINDOW_BUTTONS:
            return None
        if subrole == SECRET:
            kind = "secret"
        elif role in FIELD_ROLES:
            kind = "field"
        elif role == "AXPopUpButton":
            kind = "choice"
        elif role in BUTTON_ROLES:
            kind = "button"
        elif role == "AXRow":
            kind = "row"
        elif role == "AXStaticText":
            kind = "text"
        else:
            return None
        names = [text for text in (facts.get("AXTitle"), facts.get("AXDescription"), facts.get("AXPlaceholderValue")) if isinstance(text, str) and text.strip() != ""]
        # [bong][2026-12-27] 이름이 하나도 없는 단추는 만든 이가 붙인 표시(friends 같은 말)를 이름으로 씀. '_NS:10' 은 판마다 바뀌어 쓰지 않음
        mark = facts.get("AXIdentifier")
        if kind == "button" and len(names) == 0 and isinstance(mark, str) and mark != "" and not mark.startswith("_NS:"):
            names = [mark]
        if kind == "text":
            value = cf.read_attribute(element, "AXValue")
            names += [value] if isinstance(value, str) and value.strip() != "" else []
            if len(names) == 0:
                return None
        box = (position[0], position[1], position[0] + size[0], position[1] + size[1])
        return ScreenItem(kind=kind, names=names, box=box, is_enabled=facts.get("AXEnabled") is not False, is_search=subrole == "AXSearchField", ref=element)

    # 칸에 든 글 (비밀번호 칸은 부르지 않음)
    def read_value(self, item:ScreenItem)->str:
        assert item.kind != "secret", "secret field"
        value = cf.read_attribute(item.ref, "AXValue")
        return value if isinstance(value, str) else ""

    #######################################################################################################
    # 하기
    #######################################################################################################
    # 단추 누르기 · 목록 줄 고르기 -out: 프로그램이 받아들였는지
    def press(self, item:ScreenItem)->bool:
        if item.kind == "row":
            return cf.set_attribute(item.ref, "AXSelected", True)
        return cf.do_action(item.ref, "AXPress")

    # 칸에 글 넣기 => 값을 통째로 바꿈. 글자를 치는 것이 아니라서 Enter 가 가지 않음
    def set_value(self, item:ScreenItem, text:str)->bool:
        assert item.kind == "field", f'kind is wrong:{item.kind}'
        return cf.set_attribute(item.ref, "AXValue", text)

    #------------------------------------------------------------------
    # 펼침 목록에서 고르기 => 펼친 뒤 이름이 똑같은 것이 하나일 때만. 없으면 도로 접음
    #------------------------------------------------------------------
    def choose(self, item:ScreenItem, text:str)->bool:
        cf.do_action(item.ref, "AXPress")
        until = time.monotonic() + self.step_timeout_sec
        menus:list = []
        while len(menus) == 0 and time.monotonic() < until:
            time.sleep(POLL_SEC)
            self.check_stop()
            menus = [child for child in cf.read_attribute(item.ref, "AXChildren") or [] if cf.read_attribute(child, "AXRole") == "AXMenu"]
        if len(menus) == 0:
            return False
        matched = [choice for choice in cf.read_attribute(menus[0], "AXChildren") or [] if cf.read_attribute(choice, "AXTitle") == text]
        if len(matched) != 1:
            cf.do_action(menus[0], "AXCancel")
            return False
        return cf.do_action(matched[0], "AXPress")

    #######################################################################################################
    # 캡처와 마우스 (이름이 없는 곳에만)
    #######################################################################################################
    # 다루는 창의 모니터 자리
    def window_box(self)->tuple:
        facts = cf.read_attributes(self.window, ("AXPosition", "AXSize"))
        left, top = facts["AXPosition"]
        width, height = facts["AXSize"]
        return (left, top, left + width, top + height)

    # 다루는 창의 번호 (찍을 때 씀. 자리가 같은 창이 하나일 때만)
    def _window_number(self)->int:
        box = self.window_box()
        matched = [number for number, other in cf.window_list(self.pid) if all(abs(one - two) <= WINDOW_SLACK for one, two in zip(box, other))]
        if len(matched) != 1:
            raise StepStopped("찍을 창을 하나로 정하지 못했습니다")
        return matched[0]

    # 그 창만 찍기 (메모리에만) -out: PIL 그림
    def picture(self):
        image = cf.window_picture(self._window_number())
        if image is None:
            raise StepStopped("창을 찍지 못했습니다")
        return image

    # [bong][2026-12-27] 화살표가 다루는 창 위에 있으면 오른쪽 가장자리로 치움 => 화살표 밑에 뜬 말풍선이 글을 가린 채 찍히지 않게. 누르지 않음
    def clear_pointer(self):
        left, top, right, bottom = self.window_box()
        x, y = cf.pointer_place()
        if left <= x <= right and top <= y <= bottom:
            cf.slide_pointer(right - EDGE, (top + bottom) / 2)

    # 마우스 화살표만 옮김 (누르지 않음)
    def move_to(self, x:float, y:float):
        cf.move_pointer(x, y)

    # [bong][2026-12-27] 이름이 적힌 자리를 두 번 누름 => 누르기 바로 앞에 그 자리에 정말 그 글이 있는지 맥에 다시 물음
    def double_click(self, item:ScreenItem, text:str):
        x, y = (item.box[0] + item.box[2]) / 2, (item.box[1] + item.box[3]) / 2
        found = cf.element_at(x, y)
        names = [cf.read_attribute(found, name) for name in ("AXValue", "AXTitle")] if found is not None else []
        if found is not None and cf.read_attribute(found, "AXRole") in ("AXCell", "AXRow"):      # 글 대신 그 글이 든 줄을 알려 줄 때가 있음
            inside:list = []
            self._walk(element=found, depth=0, items=inside)
            names = [name for inner in inside if inner.kind == "text" and inner.box == item.box for name in inner.names]
        if not any(isinstance(name, str) and same_text(name, text) for name in names):
            raise StepStopped("이름이 가려져 있거나 화면 밖에 있어 누르지 않았습니다")
        self.click_at(x, y, times=2)

    # 그 자리를 한 번 누름 => 앞에 있는 것이 이 프로그램인지 부르는 쪽이 check_place 로 먼저 봄
    def click_at(self, x:float, y:float, times:int=1):
        found = cf.element_at(x, y)
        window = cf.read_attribute(found, "AXWindow") if found is not None else None
        if window is None:                              # 창의 빈 바탕이면 그 창 자체가 나옴
            window = found
        if window is None or not cf.is_same(window, self.window):
            raise StepStopped("누를 자리가 다른 창에 가려져 있습니다")
        cf.click_point(x, y, times)
