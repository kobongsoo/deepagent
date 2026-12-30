#----------------------------------------------------------------------
# 프로그램 레시피 실행 (DA-029) — 정해진 차례대로 하고, 다르면 멈추고, 끝에는 사람에게 넘긴다
# - 실패한 단계를 다시 하지 않는다. 키보드를 흉내 내지 않는다. 프로그램을 닫지 않는다
#
# 호출 예시
# runner = AppRecipeRunner(screen=MacScreen(program=program), eyes=eyes, notify=print, confirm=ask_yes, step_timeout_sec=15)
# run = runner.run(recipe=recipe, texts={'상대': '김민지', '글': '…'})
#----------------------------------------------------------------------
import re
import time

from PIL import ImageChops, ImageStat                   # pip install pillow

from .files import write_new_file
from .finder import find_items, same_text
from .recipe_file import put_values
from .risk import RiskVerdict, combine, find_name_word        # [bong][2026-12-30] DA-038
from .types import AppClosed, AppRecipe, AppRun, ScreenItem, StepStopped, Target

__all__ = ["AppRecipeRunner"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
POLL_SEC = 0.2
SETTLE_SEC = 1.0                        # 맞는 것이 너무 많을 때, 화면이 바뀌는 중인지 이만큼 더 봄
STILL_SEC = 0.8                         # 찍기 전에 화면이 다 그려지기를 적어도 이만큼 기다림
STILL_GAP_SEC = 0.4                     # 이 사이를 두고 찍은 두 장이 똑같으면 다 그려진 것 (글자 끝의 깜박임보다 짧게)
STILL_MAX_SEC = 3.0                     # 늘 움직이는 화면이면 이만큼만 기다림
READ_BACK_SEC = 2.0                     # 넣은 글이 칸에 나타나기를 기다리는 시간
SAME_AREA = 40                          # 누르기 전에 다시 견줄 자리의 반지름 (1배 점)
MAX_DIFFERENCE = 6.0                    # 그 자리의 밝기 차이 평균이 이보다 크면 화면이 바뀐 것 (0~255)
CONTROL_LETTERS = re.compile(r"[\x00-\x1f\x7f]")


def _never_stop():
    pass


class AppRecipeRunner:

    # -in : screen = MacScreen (또는 같은 모양의 시험용), eyes = ModelEyes | None (캡처 단계가 없으면), confirm = 글 → 사람이 y 라고 했는지
    # [bong][2026-12-27] -option : check_stop = 멈춤을 눌렀으면 KeyboardInterrupt 를 내는 함수 (웹 화면의 [멈춤]. 터미널은 Ctrl+C 가 바로 냄)
    # [bong][2026-12-30] -option : extra_words = 설정으로 더한 위험 낱말 (DA-038)
    def __init__(self, screen, eyes, notify, confirm, step_timeout_sec:float=15, check_stop=None, extra_words:tuple=()):
        self.screen = screen
        self.eyes = eyes
        self.notify = notify
        self.confirm = confirm
        self.step_timeout_sec = step_timeout_sec
        self.check_stop = check_stop if check_stop is not None else _never_stop
        self.person_sec = 0.0                           # 사람의 답을 기다린 시간
        self.texts:dict = {}
        self.extra_words = extra_words
        self.risk_rows:list[dict] = []                  # 위험 판정들 => run.risk 와 같은 목록
        self.number = 0                                 # 지금 하는 단계

    #------------------------------------------------------------------
    # 모든 단계 하기
    # -in : texts = 승인받은 값
    # -option : run = 결과를 적을 곳 (예외가 나도 어디까지 했는지 남게)
    # -out: AppRun (멈춘 까닭은 message 에. 모델 서버가 답하지 않는 것만 예외로 올라감)
    #------------------------------------------------------------------
    def run(self, recipe:AppRecipe, texts:dict[str, str], run:AppRun | None=None)->AppRun:
        work = recipe.steps[:-1]                        # 마지막은 사람에게 넘기기
        if run is None:
            run = AppRun()
        run.steps_total = len(work)
        run.approved = True
        self.texts = texts
        self.risk_rows = run.risk
        started = time.monotonic()
        shown = ""
        try:
            is_open = False
            for number, step in enumerate(work, start=1):
                self.number = number
                shown = f'{number}단계 {step.shown()}'      # 멈춘 까닭은 기록에 남으므로 값(사람 이름)을 넣지 않음
                self.notify(f'[{number}/{len(work)}] {self._put(step.shown())}')
                self.check_stop()
                if is_open and step.kind != "window":   # [bong][2026-12-27] 창을 고르는 단계 앞에서는 새 창이 앞에 와 있는 것이 맞음. 고른 뒤에 봄
                    self.screen.check_place()
                self._do(step=step, next_step=recipe.steps[number])
                is_open = is_open or step.kind == "open"
                run.steps_done = number
            shown = "넣은 값 확인"
            self.screen.check_place()
            different = self._find_different(work)
            self.screen.check_place()
            run.end = "done"
            if len(different) > 0:
                run.end = "different"
                run.message = f'넣은 값이 화면과 다릅니다. 직접 고쳐 주세요: {", ".join(different)}'
        except KeyboardInterrupt:                       # 더 누르지 않고 멈춤
            run.end = "cancelled"
            run.message = f'{shown}에서 멈췄습니다'
        except AppClosed as e:
            run.end = "closed"
            run.message = f'{shown}에서 멈췄습니다. {e}'
        except StepStopped as e:
            run.end = "stopped"
            run.message = f'{shown}에서 멈췄습니다. {e}'
        finally:
            run.run_sec = round(time.monotonic() - started - self.person_sec, 1)
            if self.eyes is not None:
                run.pictures = self.eyes.pictures
        return run

    # 단계 하나 => next_step 은 open 바로 뒤에 창 제목이 적혀 있는지 보려고 받음
    def _do(self, step, next_step):
        if step.when != "" or step.unless != "":        # [bong][2026-12-27] 조건이 맞지 않으면 누르지 않고 다음으로
            has_field = len(find_items(items=self.screen.read_items(), target=Target(by="field", text=step.when or step.unless))) > 0
            if has_field != (step.when != ""):
                self.notify("  누를 필요가 없어 지나갑니다")
                return
        if step.kind == "new_file":
            write_new_file(path=self._put(step.path), text=self._put(step.value))
        elif step.kind == "open":
            title = self._put(next_step.target.text) if next_step.kind == "window" else ""
            is_same = next_step.kind == "window" and next_step.target.by == "same_title"
            self.screen.open(paths=[self._full(path) for path in step.paths], title=title, is_same=is_same)
        elif step.kind == "window":
            self.screen.choose_window(self._put(step.target.text), is_same=step.target.by == "same_title")
            self.screen.check_place()
        elif step.kind == "expect":
            self._expect(step.target)
        elif step.kind == "look":
            self._look(self._put(step.value))
        elif step.kind == "click" and step.target.by == "seen":
            self._click_seen(self._put(step.target.text))
        elif step.kind == "click":
            self._click(step.target)
        elif step.kind == "double_click":
            self._double_click(step.target)
        elif step.kind == "fill":
            self._fill(target=step.target, text=self._put(step.value))
        elif step.kind == "select":
            self._select(target=step.target, text=self._put(step.value))
        else:
            raise StepStopped(f'모르는 할 일입니다: {step.kind}')

    # [bong][2026-12-27] 기다리는 동안 잠깐 쉬고, 멈춤을 눌렀는지 봄
    def _rest(self):
        time.sleep(POLL_SEC)
        self.check_stop()

    def _put(self, pattern:str)->str:
        return put_values(pattern, self.texts)

    def _full(self, path:str)->str:
        from .files import full_path
        return full_path(self._put(path))

    #######################################################################################################
    # 찾기
    #######################################################################################################
    # 값을 넣은 찾을 것
    def _real(self, target:Target)->Target:
        return Target(by=target.by, text=self._put(target.text), index=target.index, of=target.of)

    #------------------------------------------------------------------
    # 정확히 적은 개수(기본 하나)가 나타날 때까지 기다림
    # -out: 그 가운데 index 번째 (끝내 다르면 StepStopped)
    #------------------------------------------------------------------
    def _wait_one(self, target:Target)->ScreenItem:
        real = self._real(target)
        wanted = max(1, real.of)
        until = time.monotonic() + self.step_timeout_sec
        too_many_from:float | None = None
        while True:
            found = find_items(items=self.screen.read_items(), target=real)
            now = time.monotonic()
            if len(found) == wanted and found[real.index - 1].is_enabled:
                return found[real.index - 1]
            if len(found) <= wanted:
                too_many_from = None
            elif too_many_from is None:
                too_many_from = now
            is_too_many = too_many_from is not None and now - too_many_from >= SETTLE_SEC
            if is_too_many or now >= until:
                break
            self._rest()
            self.screen.check_place()                   # 기다리는 동안 알림이나 다른 창이 떴는지
        if len(found) == 0:
            raise StepStopped("화면에서 찾지 못했습니다")
        if len(found) != wanted:
            raise StepStopped(f'{wanted}개여야 하는데 {len(found)}개라 고르지 않았습니다')
        raise StepStopped("지금은 쓸 수 없게 잠겨 있습니다")

    #######################################################################################################
    # 하기
    #######################################################################################################
    def _expect(self, target:Target):
        if target.by == "title":
            until = time.monotonic() + self.step_timeout_sec
            while not self.screen.title_has(self._put(target.text)):
                if time.monotonic() >= until:
                    raise StepStopped("창 제목이 다릅니다")
                self._rest()
                self.screen.check_place()
            return
        if target.by == "text" and target.of == 0:      # 개수를 적지 않은 글은 하나 이상이면 됨
            real = self._real(target)
            until = time.monotonic() + self.step_timeout_sec
            while len(find_items(items=self.screen.read_items(), target=real)) == 0:
                if time.monotonic() >= until:
                    raise StepStopped("화면에서 찾지 못했습니다")
                self._rest()
                self.screen.check_place()
            return
        self._wait_one(target)

    # [bong][2026-12-30] 이름에 막을 낱말이 있으면 기록하고 멈춤 (DA-038) -in : what = '단추는' | '이름은'
    def _stop_if_blocked(self, names:list[str], what:str):
        word = find_name_word(names=names, extra_words=self.extra_words)
        if word == "":
            return
        self.risk_rows.append({"step": self.number, "verdict": "risky", "by": ["rule"], "word": word})
        raise StepStopped(f'보내기 · 저장 · 삭제 같은 {what} 누르지 않습니다 (규칙: {word})')

    # 이름으로 누르기 => 누르기 바로 앞에서 화면에 있는 이름을 다시 검사
    def _click(self, target:Target):
        item = self._wait_one(target)
        names = [self._put(target.text)] + (item.names if item.kind == "button" else [])     # 목록 줄에는 지난 대화 글도 있어 줄의 이름만 봄
        self._stop_if_blocked(names=names, what="단추는")
        self.check_stop()                               # 누르기 · 넣기 바로 앞에서 한 번 더
        if not self.screen.press(item):
            raise StepStopped("프로그램이 누르기를 받아들이지 않았습니다")

    #------------------------------------------------------------------
    # [bong][2026-12-27] 목록 줄을 두 번 눌러 열기 => 이름이 똑같은 줄이 하나이고, 그 줄에 그 이름이 한 번만 적혀 있을 때만
    #------------------------------------------------------------------
    def _double_click(self, target:Target):
        text = self._put(target.text)
        row = self._wait_one(target)
        if row.kind != "row":
            raise StepStopped("목록의 줄이 아닙니다")
        self._stop_if_blocked(names=[text], what="이름은")
        left, top, right, bottom = row.box
        places = [item for item in find_items(items=self.screen.read_items(), target=Target(by="text", text=text))
                  if left <= item.box[0] <= right and top <= (item.box[1] + item.box[3]) / 2 <= bottom]
        if len(places) != 1:
            raise StepStopped("누를 이름의 자리를 하나로 정하지 못했습니다")
        self.screen.check_place()
        self.check_stop()
        self.screen.double_click(places[0], text)

    def _find_field(self, target:Target)->ScreenItem:
        item = self._wait_one(target)
        if item.kind == "secret":
            raise StepStopped("비밀번호 칸은 다루지 않습니다")
        return item

    # 글 넣기 => 이미 다른 글이 있으면 덮어쓰지 않음 (쓰다 만 글일 수 있어)
    def _fill(self, target:Target, text:str):
        if CONTROL_LETTERS.search(text) is not None:
            raise StepStopped("줄바꿈이나 특수 글자가 든 글은 넣지 않습니다")
        item = self._find_field(target)
        if item.kind != "field":
            raise StepStopped("글을 넣는 칸이 아닙니다")
        before = self.screen.read_value(item)
        if before != "" and before != text and not item.is_search:
            raise StepStopped("칸에 이미 다른 글이 있어 덮어쓰지 않았습니다")
        self.check_stop()
        if not self.screen.set_value(item, text):
            raise StepStopped("프로그램이 글 넣기를 받아들이지 않았습니다")
        self._wait_value(item=item, text=text)

    def _select(self, target:Target, text:str):
        item = self._find_field(target)
        if item.kind != "choice":
            raise StepStopped("고르는 칸이 아닙니다")
        self.check_stop()
        if not self.screen.choose(item, text):
            raise StepStopped("고를 것이 목록에 없습니다")
        self._wait_value(item=item, text=text)

    def _wait_value(self, item:ScreenItem, text:str):
        until = time.monotonic() + READ_BACK_SEC
        while self.screen.read_value(item) != text:
            if time.monotonic() >= until:
                raise StepStopped("넣은 글이 칸에 그대로 들어가지 않았습니다. 칸을 직접 확인해 주세요")
            self._rest()

    # 채운 칸을 모두 다시 읽어 견줌 -out: 다른 칸의 이름들
    def _find_different(self, work:list)->list[str]:
        # [bong][2026-12-27] 마지막으로 고른 창의 칸만 견줌 (앞 창의 검색 칸은 이미 넣을 때 확인했고 지금 창에는 없음)
        last_window = max([number for number, step in enumerate(work) if step.kind == "window"], default=0)
        filled = [step for step in work[last_window:] if step.kind in ("fill", "select")]
        if len(filled) == 0:
            return []
        items = self.screen.read_items()
        different:list = []
        for step in filled:
            real = self._real(step.target)
            found = find_items(items=items, target=real)
            is_same = len(found) == max(1, real.of) and same_text(self.screen.read_value(found[real.index - 1]), self._put(step.value))
            if not is_same:
                different.append(step.target.shown())
        return different

    #######################################################################################################
    # 캡처
    #######################################################################################################
    #------------------------------------------------------------------
    # 창 찍기 => 비밀번호 칸이 보이면 찍지 않음 (FR-015)
    # => 제목이 먼저 바뀌고 글은 나중에 그려지는 프로그램이 있어(VS Code), 두 장이 똑같아질 때까지 기다림. 모델에는 마지막 한 장만 보임
    #------------------------------------------------------------------
    def _picture(self):
        if self.eyes is None:
            raise StepStopped("캡처를 볼 모델이 없습니다")
        if any(item.kind == "secret" for item in self.screen.read_items()):
            raise StepStopped("비밀번호 칸이 보여 화면을 찍지 않았습니다")
        self.screen.clear_pointer()                     # [bong][2026-12-27] 말풍선이 글을 가리지 않게
        started = time.monotonic()
        image = self.screen.picture()
        while time.monotonic() - started < STILL_MAX_SEC:
            time.sleep(STILL_GAP_SEC)
            before, image = image, self.screen.picture()
            is_still = before.size == image.size and ImageChops.difference(before, image).getbbox() is None
            if is_still and time.monotonic() - started >= STILL_SEC:
                break
        self.screen.check_place()
        if any(item.kind == "secret" for item in self.screen.read_items()):      # 기다리는 동안 비밀번호 칸이 생겼는지
            raise StepStopped("비밀번호 칸이 보여 화면을 찍지 않았습니다")
        return image

    def _look(self, question:str):
        image = self._picture()
        if not self.eyes.is_true(image=image, question=question):
            raise StepStopped("캡처를 보니 레시피에 적은 모습이 아니거나 확실하지 않습니다")

    #------------------------------------------------------------------
    # 이름 없는 단추 => 모델이 찾고, 크게 잘라 다시 확인하고, 화살표로 가리켜 사람에게 묻고, 화면이 그대로일 때만 누름
    #------------------------------------------------------------------
    def _click_seen(self, description:str):
        # 1) 모델이 찾기
        image = self._picture()
        box = self.screen.window_box()
        size = (box[2] - box[0], box[3] - box[1])
        place = self.eyes.find(image=image, size=size, description=description)
        risk:RiskVerdict | None = getattr(self.eyes, "last_risk", None)          # [bong][2026-12-30] 모델 답 + 낱말 규칙 (DA-038)
        if place is None:
            if risk is not None:
                self.risk_rows.append(risk.to_row(self.number))
                if risk.verdict != "safe":              # 못 찾은 것과 위험해서 멈춘 것을 나눠 알림
                    raise StepStopped(risk.reason())
            raise StepStopped("캡처에서 찾지 못했거나 확실하지 않습니다")
        x, y = box[0] + place[0], box[1] + place[1]

        # [bong][2026-12-30] 그 자리에 겹친 모든 것(글 포함)의 이름에도 낱말 규칙 => 모델이 안전하다고 해도 멈춤 (DA-038 FR-002)
        here:list = []
        for item in self.screen.read_items():
            left, top, right, bottom = item.box
            if left <= x <= right and top <= y <= bottom:
                here.append(item)
        names = [name for item in here for name in item.names]
        word = find_name_word(names=names, extra_words=self.extra_words)
        risk = combine(word=word, model=risk.model if risk is not None else "safe")
        self.risk_rows.append(risk.to_row(self.number))

        # 2) 그 자리에 이름 있는 것이 있으면 누르지 않음 => 이름이 있는 것은 이름으로 눌러야 함
        for item in here:
            if item.kind in ("button", "field", "choice", "secret", "row"):
                raise StepStopped("찾은 자리에 다른 단추나 칸이 있습니다" + (f' (규칙: {word})' if word != "" else ""))
        if risk.verdict != "safe":                      # [bong][2026-12-30] 단추 위에 얹힌 글 등 (DA-038)
            raise StepStopped(risk.reason())

        # 3) 사람에게 묻기
        self.screen.check_place()
        self.screen.move_to(x, y)
        asked_from = time.monotonic()
        is_right = self.confirm(f'  마우스 화살표가 가리키는 곳이 "{description}" 맞나요? 맞으면 누릅니다 [y/N] ')
        self.person_sec += time.monotonic() - asked_from
        if not is_right:
            raise StepStopped("누르지 않았습니다")

        # 4) 묻는 동안 화면이 바뀌지 않았으면 누르기
        self.screen.bring_front()
        self.screen.check_place()
        if self.screen.window_box() != box or not _is_same_area(before=image, after=self.screen.picture(), place=place, size=size):
            raise StepStopped("묻는 동안 화면이 바뀌어 누르지 않았습니다")
        self.check_stop()
        self.screen.click_at(x, y)


# 누를 자리 둘레가 그대로인지
def _is_same_area(before, after, place:tuple, size:tuple)->bool:
    if before.size != after.size:
        return False
    scale = before.width / size[0]
    area = tuple(round(value * scale) for value in (place[0] - SAME_AREA, place[1] - SAME_AREA, place[0] + SAME_AREA, place[1] + SAME_AREA))
    difference = ImageChops.difference(before.crop(area), after.crop(area))
    return max(ImageStat.Stat(difference).mean) <= MAX_DIFFERENCE
