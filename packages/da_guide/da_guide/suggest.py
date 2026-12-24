#----------------------------------------------------------------------
# 창 추천 (FR-001a ~ c) — 질문과 맞는 프로그램을 목록 맨 위로. 이 컴퓨터 안에서 낱말만 견준다 (모델을 부르지 않음)
#
# 호출 예시
# choice = suggest_windows(question='연차 신청은 어떻게 올려?', windows=source.list_windows(),
#                          apps=[{'app': 'approval.exe', 'name': '전자결재', 'words': ['연차']}], allowed_apps=[])
# choice.windows[0], choice.best_count, choice.closed_names
#----------------------------------------------------------------------
import re
from dataclasses import dataclass, field

from .types import WindowInfo

__all__ = ["WindowChoice", "suggest_windows"]

WORD_POINT = 2                      # 관리자가 적은 업무 낱말이 질문에 있음
TITLE_POINT = 1                     # 창 제목에 질문의 낱말이 있음
MIN_WORD = 2                        # 한 글자는 우연히 겹치기 쉬워 보지 않음
# 어느 질문에나 나오는 말 => 창 제목과 겹쳐도 뜻이 없음
COMMON_WORDS = ("어떻게", "어디", "어디서", "하려면", "하고", "싶어", "해줘", "알려줘", "방법", "화면", "버튼", "단추", "페이지", "지금", "여기", "새로", "있어", "프로그램", "the", "how", "to")


# 창 목록. 앞의 best_count 개가 추천 (0 이면 추천 없음)
@dataclass(frozen=True)
class WindowChoice:
    windows: list = field(default_factory=list)
    best_count: int = 0
    closed_names: list = field(default_factory=list)    # 질문과 맞지만 꺼져 있는 프로그램 ['전자결재']


# '연차를 신청하려면?' → ['연차를', '신청하려면'] (흔한 말은 뺌)
def _question_words(question:str)->list[str]:
    words:list = []
    for word in re.findall(r"\w+", question.lower()):
        if len(word) >= MIN_WORD and word not in COMMON_WORDS:
            words.append(word)
    return words


#----------------------------------------------------------------------
# 창 제목에 질문의 낱말이 있는지 => 조사가 붙으므로('연차를') 끝을 두 글자까지 떼어 가며 찾음
#----------------------------------------------------------------------
def _is_in_title(question_words:list[str], title:str)->bool:
    lowered = title.lower()
    for word in question_words:
        shortest = max(MIN_WORD, len(word) - 2)
        for length in range(len(word), shortest - 1, -1):
            if word[:length] in lowered:
                return True
    return False


def suggest_windows(question:str, windows:list[WindowInfo], apps:list[dict], allowed_apps:list[str])->WindowChoice:
    # 1) 허락한 프로그램만 (추천이 이 제한을 넓히지 않음)
    allowed = [name.lower() for name in allowed_apps]
    shown:list = []
    for window in windows:
        if len(allowed) == 0 or window.app.lower() in allowed:
            shown.append(window)

    # 2) 업무 낱말이 질문에 든 프로그램
    lowered = question.lower()
    matched_apps:list = []
    closed_names:list = []
    open_apps = [window.app.lower() for window in shown]
    for app in apps:
        if not any(word.lower() in lowered for word in app.get("words", [])):
            continue
        app_name = app["app"].lower()
        if len(allowed) > 0 and app_name not in allowed:
            continue
        matched_apps.append(app_name)
        if app_name not in open_apps:
            closed_names.append(app.get("name") or app["app"])

    # 3) 점수 => 가장 높은 것만 추천
    question_words = _question_words(question)
    scores:dict = {}
    for window in shown:
        score = 0
        if window.app.lower() in matched_apps:
            score += WORD_POINT
        if _is_in_title(question_words=question_words, title=window.title):
            score += TITLE_POINT
        scores[window.id] = score
    ordered = sorted(shown, key=lambda window: -scores[window.id])      # 점수가 같으면 원래 차례 그대로
    best_score = max(scores.values(), default=0)
    best_count = 0
    if best_score > 0:
        best_count = sum(score == best_score for score in scores.values())
    return WindowChoice(windows=ordered, best_count=best_count, closed_names=closed_names)
