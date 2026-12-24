#----------------------------------------------------------------------
# 표시 프로세스와 주고받기 (plan Phase 1) — 표준 입출력으로 한 줄씩
# => 따로 띄우는 까닭 : 모델을 기다리는 동안에도 [그만]이 바로 들어야 함
#----------------------------------------------------------------------
import json
import queue
import subprocess
import sys
import threading

from .types import GuideError

__all__ = ["OverlayLink"]

READY_SEC = 15
PING_SEC = 1.0                      # 살아 있다는 신호 간격 (표시 쪽은 5초 끊기면 끝남)


class OverlayLink:

    # -option : command = 시험에서 바꿔 띄울 명령 (default=None → 윈도우 표시 창)
    def __init__(self, command:list | None=None):
        if command is None:
            command = [sys.executable, "-m", "da_guide.windows.overlay"]
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        self.process = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, creationflags=flags)
        self.lines:queue.Queue = queue.Queue()
        self.write_lock = threading.Lock()              # 신호 줄기와 본체가 한 줄을 섞어 쓰지 않게
        self.is_closed = threading.Event()
        threading.Thread(target=self._read, daemon=True).start()
        threading.Thread(target=self._ping, daemon=True).start()
        try:
            first = self.lines.get(timeout=READY_SEC)
        except queue.Empty:
            first = "closed"
        if first != "ready":
            self.close()
            raise GuideError("표시 창을 띄우지 못했습니다")

    def _read(self):
        for line in self.process.stdout:
            self.lines.put(line.decode("utf-8", "replace").strip())
        self.lines.put("closed")                        # 표시 창이 꺼짐 => 그만둔 것으로 다룸

    # 1초마다 살아 있다는 신호 => 본체가 느린 프로그램의 단추 목록을 오래 기다려도 표시가 꺼지지 않게 따로 돎
    def _ping(self):
        while not self.is_closed.wait(PING_SEC):
            self._send(do="ping")

    def _send(self, **command):
        line = json.dumps(command, ensure_ascii=False).encode("utf-8") + b"\n"
        try:
            with self.write_lock:
                self.process.stdin.write(line)
                self.process.stdin.flush()
        except (OSError, ValueError):
            pass                                        # 꺼졌으면 events 가 'stop' 을 알려 줌

    def show(self, box:tuple, text:str, is_caution:bool):
        self._send(do="show", box=list(box), text=text, caution=is_caution)

    def hide(self):
        self._send(do="hide")

    def status(self, text:str):
        self._send(do="status", text=text)

    # 그사이 누른 것 ['stop' | 'again']
    def events(self)->list[str]:
        found:list = []
        while not self.lines.empty():
            line = self.lines.get()
            found.append("stop" if line == "closed" else line)
        return found

    def close(self):
        self.is_closed.set()
        self._send(do="quit")
        try:
            self.process.wait(timeout=2)
        except subprocess.TimeoutExpired:
            self.process.kill()
