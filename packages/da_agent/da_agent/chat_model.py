#----------------------------------------------------------------------
# 채팅 모델 — 도구를 부르지 않고 글을 쓰기 시작하면 거기서 끊을 수 있는 ChatOpenAI (DA-001 T020j)
# - 왜 : 검색을 마친 질문은 답 전용 단계가 답을 새로 쓰므로, 에이전트가 쓰는 첫 답(건당 2~7초)은 거의 버려진다
# - 어떻게 : 답을 조각으로 받다가 글이 정한 길이를 넘으면 연결을 닫는다 (8085 서버는 닫으면 만들기를 멈춤 — 12-22 확인)
#   => 도구를 부르기 전 한마디("더 찾아보겠습니다")는 짧으므로, 그보다 길어질 때만 답으로 보고 끊는다
# - [bong][2026-12-23] on_text 를 주면 글이 만들어지는 대로 넘긴다 (답변 스트리밍, DA-019)
# - cut_text_chars · on_text 를 주지 않은 호출은 ChatOpenAI 와 똑같다
#----------------------------------------------------------------------

#--------------------------------------------------------------------------------
# 호출 예시 (guard.py)
# request = request.override(model_settings={**request.model_settings, 'cut_text_chars': 60})
#--------------------------------------------------------------------------------
import time

from langchain_core.messages import AIMessage
from langchain_core.messages.utils import message_chunk_to_message
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_openai import ChatOpenAI

__all__ = ["CuttableChatOpenAI", "DRAFT_CUT", "WRITING", "is_draft_cut"]

DRAFT_CUT = "draft_cut"             # 일부러 끊은 답의 finish_reason


WRITING = "writing"                 # [bong][2027-01-01] 조각으로 받은 답에 붙이는 칸 {'model': 서버가 알려 준 이름, 'sec': 첫 글자부터 마지막 글자까지} (DA-019 FR-011)


# 일부러 끊은 답인지
def is_draft_cut(message)->bool:
    return (getattr(message, "response_metadata", None) or {}).get("finish_reason") == DRAFT_CUT


class CuttableChatOpenAI(ChatOpenAI):

    #------------------------------------------------------------------
    # 답 만들기
    # -option : cut_text_chars = 60 이면 도구 호출 없이 글이 이보다 길어질 때 끊음 (default=0 → 끊지 않음)
    # -option : on_text = 조각을 받을 때마다 부를 함수 (지금까지의 글, 도구를 부르기 시작했는지) (default=None, DA-019)
    # -option : on_call = [bong][2027-01-01] 도구 인자를 쓰는 동안 부를 함수 (도구 이름, 지금까지 쓴 인자의 글자 수) (default=None, DA-010 FR-027)
    # -out: ChatResult (끊었으면 finish_reason='draft_cut'. 서버가 토큰 수를 마지막에 주므로, 끊은 답은 토큰 수가 없음)
    #------------------------------------------------------------------
    async def _agenerate(self, messages, stop=None, run_manager=None, cut_text_chars:int=0, on_text=None, on_call=None, **kwargs):
        if cut_text_chars <= 0 and on_text is None and on_call is None:
            return await super()._agenerate(messages, stop=stop, run_manager=run_manager, **kwargs)

        whole = None                                            # 지금까지 받은 조각을 이은 것
        finish_reason:str = ""                                  # 모델이 끝낸 까닭 ('stop' · 'tool_calls' · 'length')
        call_name:str = ""                                      # [bong][2027-01-01] 지금 인자를 쓰고 있는 도구 · 쓴 글자 수 (DA-010 FR-027)
        call_chars:int = 0
        model_name:str = ""                                     # [bong][2027-01-01] 서버가 알려 준 모델 이름 (DA-019 FR-011)
        first_at = last_at = None                               # 첫 글자 · 마지막 글자를 받은 때
        chunks = self._astream(messages, stop=stop, stream_usage=True, **kwargs)
        try:
            async for chunk in chunks:
                whole = chunk.message if whole is None else whole + chunk.message
                if (chunk.generation_info or {}).get("finish_reason"):
                    finish_reason = chunk.generation_info["finish_reason"]
                model_name = (chunk.generation_info or {}).get("model_name") or model_name
                if chunk.message.content:
                    last_at = time.monotonic()
                    first_at = last_at if first_at is None else first_at
                has_tool_call = len(whole.tool_call_chunks) > 0
                if on_text is not None:                         # [bong][2026-12-23] DA-019
                    on_text(str(whole.content), has_tool_call)
                if on_call is not None:                         # [bong][2027-01-01] DA-010 FR-027 => 문서 글은 인자로 쓰이므로 이 길이가 진행 상황
                    for piece in chunk.message.tool_call_chunks:
                        if piece.get("name"):                   # 이름은 첫 조각에만 옴 => 새 도구의 시작
                            call_name, call_chars = piece["name"], 0
                        call_chars += len(piece.get("args") or "")
                    if call_name != "" and len(chunk.message.tool_call_chunks) > 0:
                        on_call(call_name, call_chars)
                is_long_text = cut_text_chars > 0 and len(str(whole.content)) > cut_text_chars
                # 서버가 도구 호출을 글로 흘린 경우('<tool_call>')는 끊지 않음 => guard 가 따로 다룸
                if is_long_text and not has_tool_call and "<" not in str(whole.content):
                    cut_message = AIMessage(content=str(whole.content), id=whole.id,
                                            response_metadata={"finish_reason": DRAFT_CUT})
                    return ChatResult(generations=[ChatGeneration(message=cut_message)])
        finally:
            await chunks.aclose()                               # 연결을 닫아 서버도 멈추게 함
        if whole is None:
            raise ValueError("모델이 아무것도 보내지 않음")
        message = message_chunk_to_message(whole)
        # [bong][2026-12-23] 끝난 까닭은 조각의 글이 아니라 옆 칸(generation_info)으로 와서 따로 옮김 (DA-019)
        # => 없으면 길이 상한에서 끊긴 도구 호출을 guard 가 알아보지 못해, 반만 쓴 문서가 저장됨
        if finish_reason != "":
            message.response_metadata = {**message.response_metadata, "finish_reason": finish_reason}
        if first_at is not None and len(message.tool_calls) == 0:           # 도구 호출은 서버가 모아 보내 속도를 잴 수 없음
            message.response_metadata = {**message.response_metadata, WRITING: {"model": model_name or self.model_name, "sec": last_at - first_at}}
        return ChatResult(generations=[ChatGeneration(message=message)])
