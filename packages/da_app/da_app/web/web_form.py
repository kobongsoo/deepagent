#----------------------------------------------------------------------
# 웹 화면에서 화면 레시피 돌리기 (DA-026 3단계) — 터미널과 같은 run_web_recipe 를 쓰고, 묻고 답하는 길만 웹으로
# - 브라우저 도구는 한 스레드 안에서만 써야 해서 실행 하나가 스레드 하나를 쓴다 (서버는 그동안에도 답함)
# - 이벤트 : form_line(보일 글) · form_question(물음 · 확인 카드) · form_closed(물음 닫힘) · form_done(이 차례 끝)
# - [bong][2026-12-27] 프로그램 레시피(DA-029)도 여기서 돎 => 묻고 답하는 길이 같고, 넘긴 뒤 남는 창이 없어 바로 끝남
# - 사람에게 넘기면 웹의 차례는 끝난다. 크롬 창은 사용자가 닫을 때까지 두고, 그동안 다른 화면 레시피는 시작하지 못한다
#
# 호출 예시
# form = WebFormTurn(tab=tab, config=config, recipe=recipe, recorder=recorder, timeout_sec=300)
# form.start(text='낼부터 3일간 가사일로'); await form.wait_turn()       # 넘겼거나 그만뒀을 때 돌아옴
# form.answer(question_id='q_…', answer='2')                            # 화면의 답
# form.stop()                                                           # 멈춤 · 서버 끄기 => 크롬도 닫음
#----------------------------------------------------------------------
import asyncio
import queue
import secrets
import threading
import time

from ..app_recipe_cli import run_app_recipe
from ..web_form_cli import is_shop_recipe, run_web_recipe

__all__ = ["WebFormTurn"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
MAX_ANSWER_CHARS = 500                  # 답 하나의 글자 상한
WAIT_SEC = 0.2                          # 답을 기다리며 멈춤을 확인하는 간격


class WebFormTurn:

    # -in : tab = WebTab, recipe = 화면 레시피, timeout_sec = 물음 하나를 기다릴 시간
    # -option : run = 시험에서 바꿔 넣음
    def __init__(self, tab, config:dict, recipe, recorder, timeout_sec:float, run=None):
        self.tab = tab
        self.config = config
        self.recipe = recipe
        self.recorder = recorder
        self.timeout_sec = timeout_sec
        self.is_app = recipe.is_app_recipe              # [bong][2026-12-27] 프로그램 레시피인지
        if run is None:
            run = run_app_recipe if self.is_app else run_web_recipe
        self.run = run
        self.loop = asyncio.get_running_loop()
        self.turn_done = asyncio.Event()                # 웹의 차례가 끝남 (넘겼거나 그만둠)
        self.stopping = threading.Event()
        self.question_id = ""                           # 지금 기다리는 물음 ('' 이면 없음)
        self.answers:queue.Queue = queue.Queue()
        self.lock = threading.Lock()                    # question_id 를 두 스레드가 봄
        self.is_reported = False
        self.thread:threading.Thread | None = None
        self.note_work = None                           # [bong][2027-01-02] 장부에 적는 함수 (DA-052). WebHub 가 넣음

    #------------------------------------------------------------------
    # 서버 쪽 (asyncio 스레드에서 부름)
    #------------------------------------------------------------------
    def start(self, text:str):
        self.thread = threading.Thread(target=self._work, args=(text,), name="web_form")
        self.thread.start()

    async def wait_turn(self):
        await self.turn_done.wait()

    def is_alive(self)->bool:
        return self.thread is not None and self.thread.is_alive()

    # 멈춤 => 다음 확인 자리에서 KeyboardInterrupt 가 나고, 터미널의 Ctrl+C 와 같은 길로 정리됨
    def stop(self):
        self.stopping.set()

    # 화면의 답 넣기 -out: 'ok' | 'gone'(없거나 끝난 물음) | 'bad'(글이 아니거나 너무 김)
    def answer(self, question_id:str, answer)->str:
        if not isinstance(answer, str) or len(answer) > MAX_ANSWER_CHARS or "\n" in answer:
            return "bad"
        with self.lock:
            if question_id == "" or question_id != self.question_id:
                return "gone"
            self.question_id = ""                       # 두 번 답하지 못하게
        self.answers.put(answer)
        return "ok"

    # 화면 연결이 끊김 => 묻는 중이면 그만둠. 채우는 중이면 그대로 둠 (크롬 창이 보이므로)
    def on_disconnect(self):
        with self.lock:
            is_asking = self.question_id != ""
        if is_asking or self.is_app:                    # [bong][2026-12-27] 프로그램 레시피는 도는 중이어도 멈춤 => 멈출 화면이 없어졌으므로
            self.stop()

    #------------------------------------------------------------------
    # 실행 쪽 (따로 도는 스레드)
    #------------------------------------------------------------------
    def _push(self, kind:str, data:dict):
        try:
            self.loop.call_soon_threadsafe(self.tab.push, kind, data)
        except RuntimeError:                            # 서버가 이미 꺼짐
            pass

    def _check_stop(self):
        if self.stopping.is_set():
            raise KeyboardInterrupt

    def _show(self, text:str):
        self._push("form_line", {"text": text, "level": "warn" if text.lstrip().startswith("[주의]") else ""})

    def _show_error(self, text:str):
        self._push("form_line", {"text": text, "level": "error"})

    # 단계 알림 => 여기서 멈춤을 확인
    def _notify(self, text:str):
        self._show(text)
        self._check_stop()

    #------------------------------------------------------------------
    # 물음 하나 -in : kind = 'text' | 'yesno' | 'choice' | 'confirm', lines = 확인 카드의 줄들
    # -out: 답 (시간이 지나면 EOFError => 그만둠)
    #------------------------------------------------------------------
    def _ask(self, prompt:str, kind:str, lines:list | None=None, yes:str="채우기")->str:
        question_id = "q_" + secrets.token_hex(8)
        with self.lock:
            self.question_id = question_id
        self._push("form_question", {"id": question_id, "kind": kind, "prompt": prompt, "lines": lines or [], "yes": yes, "timeout_sec": self.timeout_sec})
        deadline = time.monotonic() + self.timeout_sec
        try:
            while True:
                self._check_stop()
                try:
                    answer = self.answers.get(timeout=WAIT_SEC)
                    self._push("form_closed", {"id": question_id, "text": ""})
                    return answer
                except queue.Empty:
                    if time.monotonic() > deadline:
                        self._push("form_closed", {"id": question_id, "text": "시간 안에 답하지 않아 그만뒀습니다"})
                        raise EOFError from None
        except KeyboardInterrupt:
            self._push("form_closed", {"id": question_id, "text": "그만뒀습니다"})
            raise
        finally:
            with self.lock:
                if self.question_id == question_id:
                    self.question_id = ""

    def _read_line(self, prompt:str)->str:
        text = prompt.strip()
        kind = "text"
        if text.endswith("[y/N]"):
            kind = "yesno"
            text = text.removesuffix("[y/N]").strip()
        elif text == "번호:":
            kind = "choice"
            text = "번호를 고르세요"
        return self._ask(prompt=text, kind=kind)

    def _confirm(self, lines:list[str])->bool:
        if self.is_app:                                 # [bong][2026-12-27] DA-029
            return self._ask(prompt="이대로 시작할까요?", kind="confirm", lines=lines, yes="시작") == "y"
        if is_shop_recipe(self.recipe):                 # [bong][2026-12-25] 쇼핑 레시피 (DA-028)
            return self._ask(prompt="이대로 찾아볼까요?", kind="confirm", lines=lines, yes="찾기") == "y"
        return self._ask(prompt="이대로 채울까요?", kind="confirm", lines=lines) == "y"

    # 사람에게 넘김 => 웹의 차례는 여기서 끝. 스레드는 크롬 창이 닫힐 때까지 남음
    def _on_handed(self, run):
        self._finish(end=run.end)

    def _finish(self, end:str):
        if self.is_reported:
            return
        self.is_reported = True
        self._push("form_done", {"end": end})
        try:
            self.loop.call_soon_threadsafe(self.turn_done.set)
        except RuntimeError:
            pass

    def _work(self, text:str):
        options:dict = {"config": self.config, "recipe": self.recipe, "text": text, "recorder": self.recorder, "notify": self._show, "read_line": self._read_line,
                        "show_error": self._show_error, "confirm": self._confirm, "check_stop": self._check_stop, "can_ask": True}
        if self.is_app:                                 # [bong][2026-12-27] 멈춤은 check_stop 이 봄 => show 는 어디서 멈췄는지까지 보임
            options.update(show=self._show, how_to_stop="이 화면의 [멈춤]")
        else:
            options.update(show=self._notify, on_handed=self._on_handed)
        if self.note_work is not None:                  # [bong][2027-01-02] DA-052
            options["note_work"] = self.note_work
        try:
            self.run(**options)
            if self.is_reported and not self.stopping.is_set():     # 넘긴 뒤 사용자가 크롬 창을 닫음
                self._show("브라우저 창이 닫혀 화면 레시피를 끝냈습니다")
        except KeyboardInterrupt:                       # 정리하기 전 자리에서 멈춤
            pass
        except Exception as e:                          # 스레드의 오류는 저절로 보이지 않음 => 종류만 알림 (글에 값이 섞일 수 있음)
            kind = "프로그램" if self.is_app else "화면"
            self._show_error(f'{kind} 레시피가 멈췄습니다 ({type(e).__name__})')
        finally:
            self._finish(end="ended")
