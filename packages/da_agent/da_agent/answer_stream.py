#----------------------------------------------------------------------
# 답변 스트리밍 — 만들어지는 글 가운데 '최종 답이 될 글' 만 골라 화면으로 보냄 (DA-019)
# - 모델이 쓰는 글이 모두 답은 아니다 : 도구를 부르기 전의 말 · 끊고 버릴 첫 답 · 하위 에이전트의 글은 보이지 않게 한다
# - 조각이 아니라 '지금까지의 글 전체' 를 넘겨받는다 => 앞에 보인 글과 견주어 이어 쓰거나, 다르면 버리고 다시 보냄
# - 끝날 때 결과의 답으로 한 번 더 맞춘다 => 화면의 최종 글은 늘 결과 · 기록과 같음
#----------------------------------------------------------------------

#--------------------------------------------------------------------------------
# 호출 예시
# stream = AnswerStream(emit=lambda kind, text: print(kind, text))     # ('delta', '이어 쓸 글') | ('reset', '')
# result = await agent.ask(question='숙박비 한도는?', stream=stream)
# assert stream.shown == result.answer                                 # 오류로 끝났으면 ''
#--------------------------------------------------------------------------------
import time
from typing import Callable

from .chat_model import WRITING                       # [bong][2027-01-01] DA-019 FR-011

__all__ = ["AgentText", "AnswerStream", "HOLD_CHARS", "pick_mode"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
WORK_GAP_SEC = 0.5                                  # [bong][2027-01-01] 쓰고 있는 글자 수를 알리는 간격 (DA-010 FR-027)
MIN_SPEED_TOKENS = 10                               # [bong][2027-01-01] 이보다 짧은 답은 초당 토큰 수가 들쭉날쭉해 재지 않음
HOLD_CHARS = 60                                     # 이만큼 넘게 쓸 때까지는 '도구를 부르기 전의 말' 일 수 있어 붙잡아 둠
CALL_MARKS = ["<tool_call>", "<function="]          # 서버가 도구 호출을 글로 흘릴 때의 앞글자 => 여기서부터는 보이지 않음


#######################################################################################################
# 화면으로 보낸 글
#######################################################################################################
class AnswerStream:

    # -in : emit = 화면에 알리는 함수 (kind, text) : 'delta' = 이어 쓸 글, 'reset' = 지금까지 보인 글은 답이 아님 (text='')
    # [bong][2027-01-01] -option : on_work = 모델이 도구 인자를 쓰는 동안 부를 함수 (도구 이름, 글자 수). default=None → 알리지 않음 (DA-010 FR-027)
    def __init__(self, emit:Callable[[str, str], None], on_work:Callable[[str, int], None] | None=None):
        assert emit is not None, f'emit is empty'
        self.emit = emit
        self.on_work = on_work
        self.work_name:str = ""                     # 마지막으로 알린 도구 이름 · 때
        self.work_at:float = 0.0
        self.shown:str = ""                         # 지금 화면에 보이는 글
        # [bong][2027-01-01] 답 아래에 보일 값 (DA-019 FR-011)
        self.first_at:float | None = None           # 지금 보이는 글의 첫 글자를 보낸 때 (time.monotonic)
        self.model:str = ""                         # 마지막으로 답을 쓴 모델
        self.tokens_per_sec:float | None = None     # 그 답을 쓴 속도

    #------------------------------------------------------------------
    # [bong][2027-01-01] 도구 인자를 쓰는 중임을 알리기 (DA-010 FR-027) => 글자마다 오므로 0.5초에 한 번만. 글 내용은 넘기지 않음
    # -in : name = 'create_document', chars = 820
    #------------------------------------------------------------------
    def work(self, name:str, chars:int):
        now = time.monotonic()
        if name == self.work_name and now - self.work_at < WORK_GAP_SEC:
            return
        self.work_name = name
        self.work_at = now
        self.on_work(name, chars)

    # 지금까지의 글로 맞추기 -in : text = 처음부터 지금까지의 글 전체
    def show(self, text:str):
        if text == self.shown:
            return
        if not text.startswith(self.shown):         # 앞에 보인 글이 바뀜 => 버리고 처음부터
            self.drop()
        added_text = text[len(self.shown):]
        self.shown = text
        if added_text != "":
            if self.first_at is None:
                self.first_at = time.monotonic()
            self.emit("delta", added_text)

    # 보인 글 버리기 (보인 것이 없으면 아무것도 안 함)
    def drop(self):
        if self.shown == "":
            return
        self.shown = ""
        self.first_at = None
        self.emit("reset", "")

    #------------------------------------------------------------------
    # [bong][2027-01-01] 답을 다 쓴 모델 호출의 이름 · 속도 적어 두기 (DA-019 FR-011) => 마지막 것이 최종 답을 쓴 호출
    # => 첫 글자부터 재므로 첫 토큰은 뺌. 근거를 읽는 시간은 속도에 들지 않음
    # -in : message = 모델의 답 (조각으로 받은 글이 아니면 아무것도 안 함)
    #------------------------------------------------------------------
    def note(self, message):
        writing = (getattr(message, "response_metadata", None) or {}).get(WRITING)
        if writing is None:
            return
        tokens = (getattr(message, "usage_metadata", None) or {}).get("output_tokens", 0)
        self.model = writing["model"]
        self.tokens_per_sec = None
        if tokens >= MIN_SPEED_TOKENS and writing["sec"] > 0:
            self.tokens_per_sec = round((tokens - 1) / writing["sec"], 1)


#----------------------------------------------------------------------
# 이번 모델 호출의 글을 어떻게 보일지 고르기 (주 에이전트의 호출만)
# => DocAgent.ask · _route_and_write 가 답을 고르는 규칙과 짝이다. 그쪽을 바꾸면 여기도 맞춘다
# -in : settings = [agent] 설정, scope = 이 질문의 장부
# -in : is_search_done = 검색만 한 질문인지 (guard 의 goes_to_writer 결과), is_recipe = 레시피로 도는지
# -out: mode:str = 'live'(바로 보임) | 'check'(문서를 찾아볼 질문이 아닌 것을 확인한 뒤 보임) | 'hide'(보이지 않음)
#----------------------------------------------------------------------
def pick_mode(settings:dict, scope, is_search_done:bool, is_recipe:bool)->str:
    has_no_tool_call = len(scope.tool_calls) == 0
    if settings.get("revise_answer", False):        # 고쳐 쓸 초안
        return "hide"
    if is_recipe and has_no_tool_call:              # 도구를 쓰라고 되돌릴 답
        return "hide"
    goes_to_writer = settings.get("rag_answer", False) and scope.limit_reason == ""
    if not goes_to_writer:                          # 에이전트의 답이 그대로 최종 답
        return "live"
    if is_search_done:                              # 답 전용 단계가 새로 씀
        return "hide"
    if has_no_tool_call and settings.get("search_first", False):
        return "check"
    return "live"


# 도구 호출이 글로 흘러온 곳부터 잘라 냄 (끝에 걸친 '<tool_c' 같은 앞부분도 붙잡아 둠)
def _without_call_text(text:str)->str:
    for mark in CALL_MARKS:
        position = text.find(mark)
        if position >= 0:
            text = text[:position]
    for mark in CALL_MARKS:
        for size in range(len(mark) - 1, 0, -1):
            if text.endswith(mark[:size]):
                return text[:-size]
    return text


#######################################################################################################
# 에이전트가 쓰는 글 하나 (모델 호출 한 번)
#######################################################################################################
class AgentText:

    #------------------------------------------------------------------
    # -in : stream = AnswerStream
    # -option : may_show = 보여도 되는지 묻는 함수 (글이 길어질 때마다 부름. default=None → 늘 됨)
    #------------------------------------------------------------------
    def __init__(self, stream:AnswerStream, may_show:Callable[[], bool] | None=None):
        self.stream = stream
        self.may_show = may_show

    # 모델이 글을 만들 때마다 -in : text = 지금까지의 글, has_tool_call = 도구를 부르기 시작했는지
    def on_text(self, text:str, has_tool_call:bool):
        if has_tool_call:                           # 앞의 글은 답이 아니라 도구를 부르기 전의 말
            self.stream.drop()
            return
        if len(text) <= HOLD_CHARS:
            return
        if self.may_show is not None and not self.may_show():
            return
        self.stream.show(_without_call_text(text).strip())      # 끝의 빈칸은 답에서 떼므로 다음 글이 올 때 보냄
