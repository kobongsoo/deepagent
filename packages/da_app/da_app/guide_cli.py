#----------------------------------------------------------------------
# deepagent guide — 고른 창을 보고 누를 곳을 표시 (DA-025)
# - 사람이 터미널에서 시작할 때만 돈다. 예약 · MCP · 레시피 · 채팅의 도구 목록에는 없다 (FR-017)
# - 직접 누르지 않는다. 화면 그림은 메모리에서 이 컴퓨터 · 사내 모델로만 간다 (FR-004 · 014 · 015)
#----------------------------------------------------------------------
import sys
import uuid
from datetime import datetime

from da_core import ConfigError
from da_guide import GuideLoop, GuideError, GuideRun, GuideSettings, ModelPicker, WindowInfo, suggest_windows
from da_guide.caution import DEFAULT_CAUTION_WORDS

from .mpower_setup import is_internal_address
from .policy import locked_mark

__all__ = ["run_guide", "guide_settings", "check_guide_allowed", "choose_window", "GuideRefused"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
EXIT_OK = 0                         # 끝남 · 사용자가 그만둠
EXIT_NOT_DONE = 1                   # 못 찾음 · 상한 · 볼 수 없음 · 꺼짐
EXIT_MODEL = 2                      # 모델 서버에 못 붙음
MAX_TITLE = 60                      # 목록에 보일 창 제목 글자 수


# 시작할 수 없음 (글은 그대로 보임)
class GuideRefused(Exception):
    pass


#######################################################################################################
# 설정
#######################################################################################################
# 글자들의 목록인지 (빈 글은 안 됨)
def _is_texts(value)->bool:
    return isinstance(value, list) and all(isinstance(text, str) and text.strip() != "" for text in value)


#----------------------------------------------------------------------
# [guide] 읽고 검사
# -out: dict = {'enabled', 'allowed_apps', 'max_steps', 'max_minutes', 'caution_words', 'apps'} (틀리면 ConfigError)
#----------------------------------------------------------------------
def guide_settings(config:dict)->dict:
    section = config.get("guide", {})
    settings = {"enabled": section.get("enabled", False), "allowed_apps": section.get("allowed_apps", []), "max_steps": section.get("max_steps", 20),
                "max_minutes": section.get("max_minutes", 10), "caution_words": section.get("caution_words", list(DEFAULT_CAUTION_WORDS)), "apps": section.get("apps", [])}
    if not isinstance(settings["enabled"], bool):
        raise ConfigError("[guide].enabled 는 true 나 false")
    for key in ["allowed_apps", "caution_words"]:
        if not _is_texts(settings[key]):
            raise ConfigError(f'[guide].{key} 는 글자의 목록 (예: ["approval.exe"])')
    for key, highest in [("max_steps", 100), ("max_minutes", 60)]:
        value = settings[key]
        is_number = isinstance(value, (int, float)) and not isinstance(value, bool)
        if not is_number or value < 1 or value > highest:
            raise ConfigError(f'[guide].{key} 는 1 ~ {highest}')
    if not isinstance(settings["apps"], list):
        raise ConfigError("[[guide.apps]] 는 app · name · words 를 적은 묶음")
    for app in settings["apps"]:
        is_right = isinstance(app, dict) and isinstance(app.get("app"), str) and app["app"] != "" and isinstance(app.get("name", ""), str) and _is_texts(app.get("words"))
        if not is_right:
            raise ConfigError('[[guide.apps]] 에는 app = "approval.exe" 와 words = ["연차"] 가 있어야 함')
    return settings


#----------------------------------------------------------------------
# 시작해도 되는지 (안 되면 GuideRefused) => 창 목록을 읽기 전에 부른다
# -in : config = 전체 설정, settings = guide_settings 결과
#----------------------------------------------------------------------
def check_guide_allowed(config:dict, settings:dict):
    if not settings["enabled"]:
        mark = locked_mark(config=config, full_key="guide.enabled")
        if mark != "":                                  # 정책으로 잠겼으면 켜라고 안내하지 않음
            raise GuideRefused(f'화면 안내가 꺼져 있습니다{mark}')
        raise GuideRefused("화면 안내가 꺼져 있습니다. 쓰려면 config/config.local.toml 에 [guide] enabled = true 를 적으세요")
    # 화면에는 고객 정보가 있을 수 있어, 밖으로 보내는 것을 푸는 설정은 두지 않는다 (FR-015)
    if not is_internal_address(url=config["llm"]["base_url"], internal_hosts=config.get("mpower", {}).get("internal_hosts", [])):
        raise GuideRefused("생성 모델이 이 컴퓨터나 사내에 있지 않아 시작하지 않습니다 (화면 그림이 밖으로 나갑니다). 사내 서버면 [mpower].internal_hosts 에 이름을 적으세요")


#######################################################################################################
# 창 고르기
#######################################################################################################
# 창 제목을 터미널에 그대로 찍지 않게 (제목은 웹 페이지가 정할 수 있어 제어 글자를 뺌)
def _shown_title(title:str)->str:
    text = "".join(letter for letter in title if letter.isprintable())
    return text if len(text) <= MAX_TITLE else text[:MAX_TITLE] + "…"


#----------------------------------------------------------------------
# 사용자가 창을 고르게 함 => 고르기 전에는 아무 창도 찍지 않음 (FR-001b)
# -in : source = ScreenSource, settings = guide_settings 결과, read_line = 한 줄 받는 함수, show = 글 보이는 함수
# -option : title_part = --window 에 준 말. 하나만 맞으면 묻지 않음
# -out: WindowInfo | None = 고르지 않고 나감
#----------------------------------------------------------------------
def choose_window(source, question:str, settings:dict, read_line, show, title_part:str="")->WindowInfo | None:
    while True:
        # 1) 목록과 추천
        choice = suggest_windows(question=question, windows=source.list_windows(), apps=settings["apps"], allowed_apps=settings["allowed_apps"])
        windows = choice.windows
        best_count = choice.best_count
        if title_part != "":
            windows = [window for window in windows if title_part.lower() in window.title.lower()]
            best_count = 0                              # 사용자가 준 말이 추천보다 먼저
            if len(windows) == 1:
                return windows[0]
        for name in choice.closed_names:
            show(f'{name}을(를) 먼저 열어 주세요. 연 뒤 r 을 누르면 목록을 다시 봅니다')
        if len(windows) == 0:
            show("고를 수 있는 창이 없습니다" + (" ([guide].allowed_apps 에 적힌 프로그램만 보입니다)" if len(settings["allowed_apps"]) > 0 else ""))
        else:
            show("어느 창을 볼까요?")
        for number, window in enumerate(windows, start=1):
            mark = "   ← 추천" if number <= best_count else ""
            show(f'  {number}. {_shown_title(window.title)}   {window.app}{mark}')

        # 2) 번호 받기 (추천이 하나일 때만 Enter 로 고름)
        prompt = "번호 (Enter = 1, r = 다시 보기, q = 그만): " if best_count == 1 else "번호 (r = 다시 보기, q = 그만): "
        while True:
            answer = read_line(prompt).strip().lower()
            if answer == "q":
                return None
            if answer == "r":
                break
            if answer == "" and best_count == 1:
                return windows[0]
            if answer.isdecimal() and 1 <= int(answer) <= len(windows):
                return windows[int(answer) - 1]
            show("목록에 있는 번호를 적어 주세요")


#######################################################################################################
# 실행
#######################################################################################################
# 윈도우의 창 보기 · 표시
def _windows_parts():
    from da_guide.overlay_link import OverlayLink
    from da_guide.windows.window import WindowsScreen
    return WindowsScreen(), OverlayLink


#----------------------------------------------------------------------
# deepagent guide "질문" [--window 제목]
# -in : config = 설정, args = 명령줄 인자, recorder = JsonlRecorder, notify = 진행 알림
# -option : read_line · is_terminal · platform · make_parts = 시험에서 바꿔 넣음
# -out: 종료 코드
#----------------------------------------------------------------------
def run_guide(config:dict, args, recorder, notify, read_line=input, is_terminal:bool | None=None, platform:str=sys.platform, make_parts=_windows_parts)->int:
    settings = guide_settings(config)
    if is_terminal is None:
        is_terminal = sys.stdin.isatty()
    try:
        # 1) 시작해도 되는지
        check_guide_allowed(config=config, settings=settings)
        if not is_terminal:                             # 예약 · 다른 프로그램이 부르는 것을 막음 (FR-017)
            raise GuideRefused("화면 안내는 사람이 터미널에서 직접 시작할 때만 됩니다")
        if platform != "win32":
            raise GuideRefused("화면 안내는 지금 윈도우에서만 됩니다")
        source, make_overlay = make_parts()

        # 2) 창 고르기
        window = choose_window(source=source, question=args.question, settings=settings, read_line=read_line, show=print, title_part=args.window or "")
        if window is None:
            return EXIT_OK
        overlay = make_overlay()
    except (GuideRefused, GuideError) as e:
        print(f'[error]{e}', file=sys.stderr)
        return EXIT_NOT_DONE

    # 3) 안내
    llm = config["llm"]
    picker = ModelPicker(base_url=llm["base_url"], model=llm["model"], api_key=llm.get("api_key", ""), timeout_sec=llm.get("timeout_sec", 60),
                         caution_words=tuple(settings["caution_words"]))
    loop = GuideLoop(source=source, overlay=overlay, picker=picker, notify=lambda text: print(f'  {text}', flush=True),
                     settings=GuideSettings(max_steps=settings["max_steps"], max_minutes=settings["max_minutes"]))
    notify("안내를 시작합니다. 고른 창을 눌러 앞으로 가져와 주세요. 직접 누르지는 않으며, 그만두려면 화면 아래의 [그만]이나 Ctrl+C")
    started = datetime.now().astimezone()
    run = GuideRun(app=window.app, end="stopped", message="그만뒀습니다")
    try:
        run = loop.run(goal=args.question, window=window)
    except KeyboardInterrupt:
        pass
    finally:
        overlay.close()
        picker.close()

    # 4) 결과와 기록
    print(run.message)
    recorder.write_guide(run_id=uuid.uuid4().hex, question=args.question, title=window.title, run=run, started=started)
    if run.end == "model_error":
        return EXIT_MODEL
    return EXIT_OK if run.end in ["done", "stopped"] else EXIT_NOT_DONE
