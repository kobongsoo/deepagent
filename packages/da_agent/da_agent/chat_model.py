#----------------------------------------------------------------------
# 채팅 모델 — 도구를 부르지 않고 글을 쓰기 시작하면 거기서 끊을 수 있는 ChatOpenAI (DA-001 T020j)
# - 왜 : 검색을 마친 질문은 답 전용 단계가 답을 새로 쓰므로, 에이전트가 쓰는 첫 답(건당 2~7초)은 거의 버려진다
# - 어떻게 : 답을 조각으로 받다가 글이 정한 길이를 넘으면 연결을 닫는다 (8085 서버는 닫으면 만들기를 멈춤 — 12-22 확인)
#   => 도구를 부르기 전 한마디("더 찾아보겠습니다")는 짧으므로, 그보다 길어질 때만 답으로 보고 끊는다
# - cut_text_chars 를 주지 않은 호출은 ChatOpenAI 와 똑같다
#----------------------------------------------------------------------

#--------------------------------------------------------------------------------
# 호출 예시 (guard.py)
# request = request.override(model_settings={**request.model_settings, 'cut_text_chars': 60})
#--------------------------------------------------------------------------------
from langchain_core.messages import AIMessage
from langchain_core.messages.utils import message_chunk_to_message
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_openai import ChatOpenAI

__all__ = ["CuttableChatOpenAI", "DRAFT_CUT", "is_draft_cut"]

DRAFT_CUT = "draft_cut"             # 일부러 끊은 답의 finish_reason


# 일부러 끊은 답인지
def is_draft_cut(message)->bool:
    return (getattr(message, "response_metadata", None) or {}).get("finish_reason") == DRAFT_CUT


class CuttableChatOpenAI(ChatOpenAI):

    #------------------------------------------------------------------
    # 답 만들기
    # -option : cut_text_chars = 60 이면 도구 호출 없이 글이 이보다 길어질 때 끊음 (default=0 → 끊지 않음)
    # -out: ChatResult (끊었으면 finish_reason='draft_cut'. 서버가 토큰 수를 마지막에 주므로, 끊은 답은 토큰 수가 없음)
    #------------------------------------------------------------------
    async def _agenerate(self, messages, stop=None, run_manager=None, cut_text_chars:int=0, **kwargs):
        if cut_text_chars <= 0:
            return await super()._agenerate(messages, stop=stop, run_manager=run_manager, **kwargs)

        whole = None                                            # 지금까지 받은 조각을 이은 것
        chunks = self._astream(messages, stop=stop, stream_usage=True, **kwargs)
        try:
            async for chunk in chunks:
                whole = chunk.message if whole is None else whole + chunk.message
                has_tool_call = len(whole.tool_call_chunks) > 0
                is_long_text = len(str(whole.content)) > cut_text_chars
                # 서버가 도구 호출을 글로 흘린 경우('<tool_call>')는 끊지 않음 => guard 가 따로 다룸
                if is_long_text and not has_tool_call and "<" not in str(whole.content):
                    cut_message = AIMessage(content=str(whole.content), id=whole.id,
                                            response_metadata={"finish_reason": DRAFT_CUT})
                    return ChatResult(generations=[ChatGeneration(message=cut_message)])
        finally:
            await chunks.aclose()                               # 연결을 닫아 서버도 멈추게 함
        if whole is None:
            raise ValueError("모델이 아무것도 보내지 않음")
        return ChatResult(generations=[ChatGeneration(message=message_chunk_to_message(whole))])
