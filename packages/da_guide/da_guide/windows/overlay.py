#----------------------------------------------------------------------
# 표시 프로세스 — 테두리 · 말풍선 · 조작 막대를 다른 프로그램 위에 그린다 (FR-009 ~ 013)
# - 실행 : python -m da_guide.windows.overlay   (본체가 overlay_link.py 로 띄움)
# - 표준 입력 한 줄 = JSON {"do": "show", "box": [왼쪽, 위, 오른쪽, 아래], "text": "…", "caution": false} | hide | status | ping | quit
# - 표준 출력 한 줄 = "stop" · "again" (막대의 단추를 사람이 눌렀을 때) · "ready"
# - 테두리와 말풍선은 클릭이 지나가고 초점도 받지 않는다. 막대는 단추를 눌러야 해서 클릭만 받는다
# - 창은 시작할 때 화면 밖에 띄워 두고 자리만 옮긴다 => 감췄다 다시 띄우면 안내받는 프로그램이 초점을 잃음 (FR-009, 실기에서 확인)
# - 본체의 신호가 5초 끊기면 스스로 끝난다 => 본체가 죽어도 표시가 남지 않게
#----------------------------------------------------------------------
import ctypes
import json
import queue
import sys
import threading
import time
import tkinter
from ctypes import wintypes

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
GWL_EXSTYLE = -20
WS_EX_TRANSPARENT = 0x20            # 클릭이 지나감
WS_EX_TOOLWINDOW = 0x80             # 작업 표시줄 · Alt+Tab 에 안 나옴
WS_EX_LAYERED = 0x80000
WS_EX_NOACTIVATE = 0x08000000       # 눌러도 초점을 받지 않음
WDA_EXCLUDEFROMCAPTURE = 0x11       # 화면 찍기에 나오지 않음
MONITOR_NEAREST = 2
LWA_ALPHA = 2
OUTSIDE = "+-32000+-32000"            # 감춘 창을 두는 자리 (화면 밖)
SILENCE_SEC = 5                     # 본체 신호가 이만큼 끊기면 끝냄
HOLE = "#010203"                    # 이 색은 투명하게 뚫림
ORANGE = "#e65100"
RED = "#c62828"
CAUTION_TEXT = "⚠ 누르면 되돌리기 어려울 수 있습니다. 내용을 확인하세요"
FONT = "맑은 고딕"

user32 = ctypes.WinDLL("user32")
user32.GetAncestor.restype = wintypes.HWND
user32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
user32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
user32.SetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.LONG]
user32.SetWindowDisplayAffinity.argtypes = [wintypes.HWND, wintypes.DWORD]
user32.SetLayeredWindowAttributes.argtypes = [wintypes.HWND, wintypes.DWORD, ctypes.c_ubyte, wintypes.DWORD]
user32.MonitorFromPoint.restype = wintypes.HANDLE
user32.MonitorFromPoint.argtypes = [wintypes.POINT, wintypes.DWORD]


class MonitorInfo(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("monitor", wintypes.RECT), ("work", wintypes.RECT), ("flags", wintypes.DWORD)]


# 그 점이 있는 모니터의 (쓸 수 있는 자리, 배율) — 배율 1.0 = 96dpi
def _monitor(x:int, y:int)->tuple[tuple, float]:
    handle = user32.MonitorFromPoint(wintypes.POINT(x, y), MONITOR_NEAREST)
    info = MonitorInfo(size=ctypes.sizeof(MonitorInfo))
    user32.GetMonitorInfoW(wintypes.HANDLE(handle), ctypes.byref(info))
    dpi_x = wintypes.UINT(96)
    dpi_y = wintypes.UINT(96)
    ctypes.WinDLL("shcore").GetDpiForMonitor(wintypes.HANDLE(handle), 0, ctypes.byref(dpi_x), ctypes.byref(dpi_y))
    work = info.work
    return (work.left, work.top, work.right, work.bottom), dpi_x.value / 96


class OverlayWindows:

    def __init__(self):
        self.root = tkinter.Tk()
        self.root.withdraw()
        self.commands:queue.Queue = queue.Queue()
        self.last_signal = time.monotonic()

        # 1) 테두리 : 속이 뚫린 창
        self.mark = None
        self.mark = self._window(is_click_through=True)
        self.mark.attributes("-transparentcolor", HOLE)
        self.border = tkinter.Frame(self.mark, bg=ORANGE)
        self.border.pack(fill="both", expand=True)
        self.hole = tkinter.Frame(self.border, bg=HOLE)

        # 2) 말풍선
        self.bubble = self._window(is_click_through=True)
        self.bubble_text = tkinter.Label(self.bubble, fg="white", bg=ORANGE, justify="left")
        self.bubble_text.pack()

        # 3) 조작 막대 => 보고 있는 동안 늘 보임 (FR-002)
        self.bar = self._window(is_click_through=False)
        frame = tkinter.Frame(self.bar, bg="#263238")
        frame.pack()
        self.status = tkinter.Label(frame, fg="white", bg="#263238", text="화면 안내 준비 중")
        self.status.pack(side="left")
        self.buttons:list = []
        for text, event in [("다시 보기", "again"), ("그만", "stop")]:
            button = tkinter.Button(frame, text=text, relief="flat", bg="#eceff1", takefocus=0, command=lambda event=event: self._send(event))
            button.pack(side="left")
            self.buttons.append(button)
        for window in [self.mark, self.bubble, self.bar]:
            window.deiconify()
            window.update()
            self._style(window=window, is_click_through=window is not self.bar)
        self._place_bar(x=0, y=0)

    # 테두리 없는 맨 위 창
    def _window(self, is_click_through:bool)->tkinter.Toplevel:
        window = tkinter.Toplevel(self.root)
        window.withdraw()
        window.overrideredirect(True)
        window.geometry(OUTSIDE)
        window.attributes("-topmost", True)
        window.update_idletasks()
        self._style(window=window, is_click_through=is_click_through)
        return window

    # 클릭 통과 · 초점 안 받음 · 찍히지 않음
    def _style(self, window:tkinter.Toplevel, is_click_through:bool):
        handle = user32.GetAncestor(window.winfo_id(), 2)
        style = user32.GetWindowLongW(handle, GWL_EXSTYLE) | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE | WS_EX_LAYERED
        if is_click_through:
            style |= WS_EX_TRANSPARENT
        user32.SetWindowLongW(handle, GWL_EXSTYLE, ctypes.c_long(style).value)
        if window is not self.mark:                     # 투명도를 정하지 않은 LAYERED 창은 아예 보이지 않음 (테두리는 tkinter 가 정함)
            user32.SetLayeredWindowAttributes(handle, 0, 255, LWA_ALPHA)
        user32.SetWindowDisplayAffinity(handle, WDA_EXCLUDEFROMCAPTURE)

    def _send(self, event:str):
        print(event, flush=True)
        if event == "stop":                             # 본체를 기다리지 않고 바로 사라짐 (US1-8)
            self.root.quit()

    #------------------------------------------------------------------
    # 표시
    # -in : box = 모니터에서의 단추 자리 (실제 점), text = 한 문장, is_caution = 빨간색 + 경고 글
    #------------------------------------------------------------------
    def show(self, box:list, text:str, is_caution:bool):
        left, top, right, bottom = box
        work, scale = _monitor(x=(left + right) // 2, y=(top + bottom) // 2)
        color = RED if is_caution else ORANGE
        width = round(4 * scale)
        gap = round(3 * scale) + width

        # 1) 테두리 (단추를 가리지 않게 바깥으로)
        self.border.configure(bg=color)
        self.hole.place(x=width, y=width, relwidth=1, relheight=1, width=-2 * width, height=-2 * width)
        self.mark.geometry(f'{right - left + 2 * gap}x{bottom - top + 2 * gap}+{left - gap}+{top - gap}')

        # 2) 말풍선 : 아래에 자리가 없으면 위로, 옆으로 넘치면 안으로
        shown_text = text
        if is_caution:
            shown_text = f'{text}\n{CAUTION_TEXT}'
        self.bubble_text.configure(text=shown_text, bg=color, font=(FONT, -round(16 * scale), "bold"), padx=round(12 * scale), pady=round(8 * scale),
                                   wraplength=round(460 * scale))
        self.bubble.update_idletasks()
        bubble_width = self.bubble_text.winfo_reqwidth()
        bubble_height = self.bubble_text.winfo_reqheight()
        x = min(max(left - gap, work[0]), work[2] - bubble_width)
        y = bottom + gap + round(6 * scale)
        if y + bubble_height > work[3]:
            y = top - gap - round(6 * scale) - bubble_height
        if y < work[1]:                                 # 위아래 모두 좁음 (창만 한 단추) => 단추 안 아래쪽
            y = work[3] - bubble_height
        self.bubble.geometry(f'{bubble_width}x{bubble_height}+{x}+{y}')
        self._place_bar(x=(left + right) // 2, y=(top + bottom) // 2)

    def hide(self):
        self.mark.geometry(OUTSIDE)
        self.bubble.geometry(OUTSIDE)

    # 막대는 안내하는 모니터의 아래 가운데
    def _place_bar(self, x:int, y:int):
        work, scale = _monitor(x=x, y=y)
        self.status.configure(font=(FONT, -round(14 * scale)), padx=round(12 * scale), pady=round(8 * scale))
        for button in self.buttons:
            button.configure(font=(FONT, -round(14 * scale)), padx=round(8 * scale))
        self.bar.update_idletasks()
        width = self.bar.winfo_reqwidth()
        height = self.bar.winfo_reqheight()
        self.bar.geometry(f'+{(work[0] + work[2] - width) // 2}+{work[3] - height - round(10 * scale)}')

    #------------------------------------------------------------------
    # 본체의 명령 처리 (0.05초마다)
    #------------------------------------------------------------------
    def tick(self):
        while not self.commands.empty():
            command = self.commands.get()
            self.last_signal = time.monotonic()
            if command["do"] == "show":
                self.show(box=command["box"], text=command["text"], is_caution=command["caution"])
            elif command["do"] == "hide":
                self.hide()
            elif command["do"] == "status":
                self.status.configure(text=command["text"])
            elif command["do"] == "quit":
                self.root.quit()
                return
        if time.monotonic() - self.last_signal > SILENCE_SEC:
            self.root.quit()
            return
        self.root.after(50, self.tick)

    # 표준 입력을 읽는 줄기. 본체가 끝나 입력이 닫히면 quit
    def read_input(self):
        for line in sys.stdin.buffer:
            self.commands.put(json.loads(line.decode("utf-8")))
        self.commands.put({"do": "quit"})


def main():
    user32.SetProcessDpiAwarenessContext.argtypes = [ctypes.c_void_p]
    user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))       # 본체와 같은 실제 점으로
    windows = OverlayWindows()
    threading.Thread(target=windows.read_input, daemon=True).start()
    print("ready", flush=True)
    windows.tick()
    windows.root.mainloop()


if __name__ == "__main__":
    main()
