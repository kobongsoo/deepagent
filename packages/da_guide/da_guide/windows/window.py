#----------------------------------------------------------------------
# 윈도우 창 찾기 · 찍기 (FR-001 · 002) — 보기만 한다. 창을 앞으로 가져오거나 누르는 함수는 부르지 않는다
# - 고른 창과 그 창이 띄운 팝업만 본다. 화면 전체를 찍지 않음
# - 자리는 모두 실제 점(물리 픽셀) => 시작할 때 배율 인식을 켜서 150% 화면 · 모니터 두 대에서도 어긋나지 않게 함
#
# 호출 예시
# source = WindowsScreen()
# window = source.list_windows()[0]
# image = source.grab(window)
#----------------------------------------------------------------------
import ctypes
import os
from ctypes import wintypes

from PIL import Image

from ..types import GuideError, WindowInfo, WindowState
from .elements import ElementReader

__all__ = ["WindowsScreen", "use_real_pixels"]

#----------------------------------------------------------------------
# 전역 변수들 선언 (윈도우 상수)
#----------------------------------------------------------------------
GA_ROOTOWNER = 3
GWL_EXSTYLE = -20
WS_EX_TOOLWINDOW = 0x80
DWMWA_EXTENDED_FRAME_BOUNDS = 9     # 그림자를 뺀 창의 자리
DWMWA_CLOAKED = 14                  # 다른 가상 바탕화면에 있는 등 보이지 않는 창
PW_RENDERFULLCONTENT = 2            # 크롬처럼 그래픽 카드로 그리는 창도 찍힘
PROCESS_QUERY_LIMITED = 0x1000
PER_MONITOR_AWARE_V2 = -4
# 안내할 일이 없는 창 (바탕화면 · 작업 표시줄 · 입력기)
SKIP_CLASSES = ("Progman", "WorkerW", "Shell_TrayWnd", "Windows.UI.Core.CoreWindow")

user32 = ctypes.WinDLL("user32", use_last_error=True)
gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
dwmapi = ctypes.WinDLL("dwmapi")

# 핸들은 64비트라 돌려받는 모양을 적어 두지 않으면 잘린다
for _library, _name, _result, _args in [
        (user32, "GetForegroundWindow", wintypes.HWND, []),
        (user32, "GetAncestor", wintypes.HWND, [wintypes.HWND, wintypes.UINT]),
        (user32, "GetWindowDC", wintypes.HDC, [wintypes.HWND]),
        (user32, "ReleaseDC", ctypes.c_int, [wintypes.HWND, wintypes.HDC]),
        (user32, "PrintWindow", wintypes.BOOL, [wintypes.HWND, wintypes.HDC, wintypes.UINT]),
        (user32, "GetWindowLongW", wintypes.LONG, [wintypes.HWND, ctypes.c_int]),
        (user32, "IsWindow", wintypes.BOOL, [wintypes.HWND]),
        (user32, "IsIconic", wintypes.BOOL, [wintypes.HWND]),
        (user32, "IsWindowVisible", wintypes.BOOL, [wintypes.HWND]),
        (user32, "GetWindowRect", wintypes.BOOL, [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]),
        (user32, "GetWindowTextW", ctypes.c_int, [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]),
        (user32, "GetClassNameW", ctypes.c_int, [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]),
        (user32, "GetWindowThreadProcessId", wintypes.DWORD, [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]),
        (gdi32, "CreateCompatibleDC", wintypes.HDC, [wintypes.HDC]),
        (gdi32, "CreateDIBSection", wintypes.HBITMAP, [wintypes.HDC, ctypes.c_void_p, wintypes.UINT, ctypes.POINTER(ctypes.c_void_p), wintypes.HANDLE, wintypes.DWORD]),
        (gdi32, "SelectObject", wintypes.HGDIOBJ, [wintypes.HDC, wintypes.HGDIOBJ]),
        (gdi32, "DeleteObject", wintypes.BOOL, [wintypes.HGDIOBJ]),
        (gdi32, "DeleteDC", wintypes.BOOL, [wintypes.HDC]),
        (kernel32, "OpenProcess", wintypes.HANDLE, [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]),
        (kernel32, "CloseHandle", wintypes.BOOL, [wintypes.HANDLE]),
        (kernel32, "QueryFullProcessImageNameW", wintypes.BOOL, [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)]),
        (dwmapi, "DwmGetWindowAttribute", ctypes.c_long, [wintypes.HWND, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD])]:
    _function = getattr(_library, _name)
    _function.restype = _result
    _function.argtypes = _args
ENUM_CALLBACK = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)


class BitmapHeader(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("width", wintypes.LONG), ("height", wintypes.LONG), ("planes", wintypes.WORD), ("bits", wintypes.WORD),
                ("compression", wintypes.DWORD), ("image_size", wintypes.DWORD), ("x_per_meter", wintypes.LONG), ("y_per_meter", wintypes.LONG),
                ("colors_used", wintypes.DWORD), ("colors_important", wintypes.DWORD)]


# 배율과 상관없이 실제 점으로 세게 함 (프로세스마다 한 번, 창을 다루기 전에)
def use_real_pixels():
    user32.SetProcessDpiAwarenessContext.argtypes = [ctypes.c_void_p]
    user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(PER_MONITOR_AWARE_V2))


#######################################################################################################
# 창 하나의 정보
#######################################################################################################
def _title(handle:int)->str:
    buffer = ctypes.create_unicode_buffer(512)
    user32.GetWindowTextW(handle, buffer, 512)
    return buffer.value


def _class_name(handle:int)->str:
    buffer = ctypes.create_unicode_buffer(256)
    user32.GetClassNameW(handle, buffer, 256)
    return buffer.value


def _process_id(handle:int)->int:
    process_id = wintypes.DWORD()
    user32.GetWindowThreadProcessId(handle, ctypes.byref(process_id))
    return process_id.value


# 프로세스 번호 → 'approval.exe' (알 수 없으면 '')
def _app_name(process_id:int)->str:
    process = kernel32.OpenProcess(PROCESS_QUERY_LIMITED, False, process_id)
    if not process:
        return ""
    try:
        size = wintypes.DWORD(1024)
        buffer = ctypes.create_unicode_buffer(size.value)
        if not kernel32.QueryFullProcessImageNameW(process, 0, buffer, ctypes.byref(size)):
            return ""
        return os.path.basename(buffer.value).lower()
    finally:
        kernel32.CloseHandle(process)


def _is_cloaked(handle:int)->bool:
    value = wintypes.DWORD()
    dwmapi.DwmGetWindowAttribute(handle, DWMWA_CLOAKED, ctypes.byref(value), ctypes.sizeof(value))
    return value.value != 0


# 그림자까지 든 자리 (PrintWindow 가 그리는 크기)
def _outer_box(handle:int)->tuple:
    rect = wintypes.RECT()
    if not user32.GetWindowRect(handle, ctypes.byref(rect)):
        raise GuideError("창이 닫혔습니다")
    return (rect.left, rect.top, rect.right, rect.bottom)


# 눈에 보이는 자리
def _visible_box(handle:int)->tuple:
    rect = wintypes.RECT()
    result = dwmapi.DwmGetWindowAttribute(handle, DWMWA_EXTENDED_FRAME_BOUNDS, ctypes.byref(rect), ctypes.sizeof(rect))
    if result != 0:
        return _outer_box(handle)
    return (rect.left, rect.top, rect.right, rect.bottom)


# 지금 떠 있는 맨 위 창들 (앞에 있는 것부터)
def _top_windows()->list[int]:
    handles:list = []

    def add(handle, _):
        handles.append(handle)
        return True

    user32.EnumWindows(ENUM_CALLBACK(add), 0)
    return handles


#######################################################################################################
# ScreenSource 구현
#######################################################################################################
class WindowsScreen:

    def __init__(self):
        use_real_pixels()
        self.reader = ElementReader()
        self.old_handles:set = set()                    # 안내를 시작할 때 이미 떠 있던 창 => 같은 프로그램이어도 고르지 않은 창은 보지 않음

    #------------------------------------------------------------------
    # 고를 수 있는 창들 (이 프로그램이 도는 터미널도 나옴)
    #------------------------------------------------------------------
    def list_windows(self)->list[WindowInfo]:
        windows:list = []
        self.old_handles = set(_top_windows())
        for handle in _top_windows():
            is_shown = user32.IsWindowVisible(handle) and not _is_cloaked(handle)
            is_tool = (user32.GetWindowLongW(handle, GWL_EXSTYLE) & WS_EX_TOOLWINDOW) != 0
            is_popup = user32.GetAncestor(handle, GA_ROOTOWNER) != handle       # 다른 창이 띄운 창은 그 창을 고르면 따라감
            title = _title(handle)
            if not is_shown or is_tool or is_popup or title == "" or _class_name(handle) in SKIP_CLASSES:
                continue
            process_id = _process_id(handle)
            windows.append(WindowInfo(id=handle, app=_app_name(process_id), title=title, pid=process_id))
        return windows

    #------------------------------------------------------------------
    # 맨 앞 창이 고른 창의 팝업이면 팝업을, 아니면 고른 창을
    # => 팝업 = 고른 창이 띄운 창, 또는 안내를 시작한 뒤 같은 프로그램이 새로 연 창
    #------------------------------------------------------------------
    def follow(self, window:WindowInfo)->WindowInfo:
        front = user32.GetForegroundWindow()
        if not front or front == window.id or not user32.IsWindowVisible(front):
            return window
        is_owned = user32.GetAncestor(front, GA_ROOTOWNER) == window.id
        is_new_of_same_app = front not in self.old_handles and _process_id(front) == window.pid
        if is_owned or is_new_of_same_app:
            return WindowInfo(id=front, app=window.app, title=_title(front), pid=window.pid)
        return window

    def state(self, window:WindowInfo)->WindowState:
        if not user32.IsWindow(window.id):
            return WindowState(is_open=False)
        if user32.IsIconic(window.id) or not user32.IsWindowVisible(window.id):
            return WindowState(is_open=True)
        is_front = user32.GetForegroundWindow() == window.id
        return WindowState(is_open=True, is_front=is_front, box=_visible_box(window.id))

    #------------------------------------------------------------------
    # 창 하나를 메모리 그림으로 (다른 창에 가려져 있어도 그 창만 찍힘)
    #------------------------------------------------------------------
    def grab(self, window:WindowInfo)->Image.Image:
        outer = _outer_box(window.id)
        visible = _visible_box(window.id)
        width = outer[2] - outer[0]
        height = outer[3] - outer[1]
        if width <= 0 or height <= 0:
            raise GuideError("창의 크기를 알 수 없습니다")

        # 1) 그릴 자리를 메모리에 만듦 (높이를 음수로 주면 위에서 아래로 담김)
        window_dc = user32.GetWindowDC(window.id)
        memory_dc = gdi32.CreateCompatibleDC(window_dc)
        header = BitmapHeader(size=ctypes.sizeof(BitmapHeader), width=width, height=-height, planes=1, bits=32)
        pixels = ctypes.c_void_p()
        bitmap = gdi32.CreateDIBSection(memory_dc, ctypes.byref(header), 0, ctypes.byref(pixels), None, 0)
        if not bitmap:
            gdi32.DeleteDC(memory_dc)
            user32.ReleaseDC(window.id, window_dc)
            raise GuideError("창을 찍지 못했습니다")
        old_bitmap = gdi32.SelectObject(memory_dc, bitmap)
        try:
            # 2) 창에게 그려 달라고 함
            if not user32.PrintWindow(window.id, memory_dc, PW_RENDERFULLCONTENT):
                raise GuideError("창을 찍지 못했습니다")
            data = ctypes.string_at(pixels, width * height * 4)
        finally:
            gdi32.SelectObject(memory_dc, old_bitmap)
            gdi32.DeleteObject(bitmap)
            gdi32.DeleteDC(memory_dc)
            user32.ReleaseDC(window.id, window_dc)

        # 3) 그림자를 잘라 냄
        image = Image.frombuffer("RGB", (width, height), data, "raw", "BGRX", 0, 1)
        return image.crop((visible[0] - outer[0], visible[1] - outer[1], visible[2] - outer[0], visible[3] - outer[1]))

    def read_elements(self, window:WindowInfo)->tuple[list, list, bool]:
        return self.reader.read(handle=window.id, window_box=_visible_box(window.id))
