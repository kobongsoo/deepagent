#----------------------------------------------------------------------
# 실행 감시 — 모델 · 도구 호출 수 상한, 시간 재기, 도구 오류 처리, 진행 알림
# - 주 에이전트와 하위 에이전트에 하나씩 붙인다 (deepagents 하위 에이전트는 부모의 middleware 를 물려받지 않음)
# - 세는 값은 RunScope 하나에 모이므로, 하위 에이전트가 쓴 호출도 질문 하나의 상한에 들어간다
#----------------------------------------------------------------------
import asyncio
import json
import time
from typing import Callable

from langchain.agents.middleware import AgentMiddleware
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langgraph.errors import GraphBubbleUp

from da_core import ToolCallRecord, ToolSpec, current_scope

__all__ = ["RunGuard"]

SUBAGENT_TOOL = "task"              # deepagents 가 하위 에이전트를 부르는 도구 이름
LAST_CALL_NOTICE = "(시스템 안내) 더는 도구를 쓸 수 없다. 지금까지 얻은 내용만으로 답하고, 모자라면 찾지 못했다고 밝혀라."


# [bong][2026-12-19] 도구 호출이 글 길이 상한에서 끊겼을 때 사용자에게 보일 답 (DA-004)
# => 8085 서버는 끊긴 도구 호출을 '<tool_call>…' 이라는 글로 돌려준다. 막지 않으면 그 글이 답으로 나간다
CUT_CALL_MARKS = ["<tool_call>", "<function="]
CUT_CALL_ANSWER = ("내용이 길어 한 번에 다 쓰지 못했습니다. 마지막 작업은 실행하지 않았고, 파일로 만드는 일이었다면 저장되지 않았습니다. "
                   "내용을 나누거나 짧게 해서 다시 시켜 주세요.")


# [bong][2026-12-19] 질문 바로 뒤에 붙이는 안내
# => 로컬 35B 모델은 도구를 부르지 않고 규정 · 금액을 지어내는 일이 있다. 시스템 프롬프트에 적는 것은 효과가 없었고,
#    질문 바로 뒤에 붙이면 크게 줄었다 (첫 행동 측정 20문항: 14 → 19, specs/DA-002 plan 6장)
TOOL_FIRST_NOTICE = ("(시스템 안내: 도구로 확인할 수 있는 질문이면 답을 쓰지 말고 지금 바로 도구를 호출하라. "
                     "인사 · 잡담 · 너에 대한 질문이거나, 시킨 일에 경로가 빠져 되물어야 할 때만 도구 없이 답하라.)")


#----------------------------------------------------------------------
# 마지막이 사용자 질문이면 뒤에 안내를 붙인 메시지 목록 (모델에 보낼 때만 => 대화 기록에는 남지 않음)
#----------------------------------------------------------------------
def _with_tool_notice(messages:list)->list:
    is_question_last = len(messages) > 0 and isinstance(messages[-1], HumanMessage)
    if not is_question_last or not isinstance(messages[-1].content, str):
        return messages
    question = messages[-1].model_copy(update={"content": f'{messages[-1].content}\n\n{TOOL_FIRST_NOTICE}'})
    return list(messages[:-1]) + [question]


#----------------------------------------------------------------------
# [bong][2026-12-19] 새 글을 저장하라는데 검색만 되풀이할 때 붙이는 안내
# => 사내 문서에 없는 글이면 모델이 검색을 10번까지 되풀이하다 상한에 걸려 저장하지 못했다 (워드 8문항 중 4개)
# => 도구 설명에 적으면 보통 문서 질문에서 지어낸 답이 늘어, 필요한 때에만 붙인다 (specs/DA-004 plan 12장)
#----------------------------------------------------------------------
SEARCH_TOOL = "search_docs"
CREATE_TOOL = "create_document"
MPOWER_SAVE_TOOL = "mpower_save"                    # [bong][2026-12-20] 문서중앙화에 저장 (켰을 때만 있음)
MPOWER_WORDS = ["문서중앙화", "엠파워", "mpower", "내문서", "내 문서", "내 폴더", "내폴더"]
MAX_SEARCHES_BEFORE_WRITING = 3                     # 이만큼 찾은 뒤부터 안내를 붙임
WRITING_WORDS = ["저장", "만들", "파일로"]            # 사용자 말에 이 중 하나가 있을 때만
WRITE_NOW_NOTICE = ("(시스템 안내: 이미 여러 번 검색했다. 사용자가 새 글을 써서 파일로 저장하라고 했다면, 더 검색하지 말고 "
                    f"지금 {CREATE_TOOL} 로 저장하라. 참고할 문서가 없으면 일반적인 내용으로 쓰고, 모르는 날짜 · 번호 · 이름은 빈칸으로 두어라. "
                    "워드로 달라고 했으면 파일 이름을 .docx 로 끝내라. "
                    "새 글을 저장하라는 말이 아니었다면 이 안내는 무시하라.)")


#----------------------------------------------------------------------
# 위 안내가 필요하면 마지막 도구 결과 뒤에 붙인 메시지 목록 (모델에 보낼 때만 => 대화 기록에는 남지 않음)
# -in : messages = 대화, tool_names = 지금 쓸 수 있는 도구 이름들
#----------------------------------------------------------------------
def _with_write_notice(messages:list, tool_names:list[str])->list:
    is_result_last = len(messages) > 0 and isinstance(messages[-1], ToolMessage)
    has_tool = CREATE_TOOL in tool_names or MPOWER_SAVE_TOOL in tool_names
    if not is_result_last or not has_tool:
        return messages

    # 1) 마지막 사용자 말 뒤로 검색을 몇 번 했고, 저장을 이미 불렀는지
    question:str = ""
    search_count:int = 0
    for message in reversed(messages):
        if isinstance(message, HumanMessage):
            question = str(message.content)
            break
        if isinstance(message, ToolMessage):
            if message.name in [CREATE_TOOL, MPOWER_SAVE_TOOL]:         # 이미 저장했거나 거절당함 => 또 저장하라고 하지 않음
                return messages
            if message.name == SEARCH_TOOL:
                search_count += 1

    # 2) 새 글을 만들라는 말이고, 충분히 찾았을 때만
    wants_writing = any(word in question for word in WRITING_WORDS)
    if not wants_writing or search_count < MAX_SEARCHES_BEFORE_WRITING:
        return messages
    # [bong][2026-12-20] 문서중앙화에 저장하라는 말이면 그 도구를 쓰라고 안내
    wants_mpower = any(word in question.lower() for word in MPOWER_WORDS)
    notice = WRITE_NOW_NOTICE
    if wants_mpower and MPOWER_SAVE_TOOL in tool_names:
        notice = notice.replace(CREATE_TOOL, MPOWER_SAVE_TOOL)
    elif CREATE_TOOL not in tool_names:
        return messages
    last_result = messages[-1].model_copy(update={"content": f'{messages[-1].content}\n\n{notice}'})
    return list(messages[:-1]) + [last_result]


#----------------------------------------------------------------------
# 도구 호출을 쓰다가 길이 상한에서 끊긴 메시지인지
#----------------------------------------------------------------------
def _is_cut_tool_call(message)->bool:
    if getattr(message, "response_metadata", {}).get("finish_reason") != "length":
        return False
    has_call = len(getattr(message, "tool_calls", [])) > 0 or len(getattr(message, "invalid_tool_calls", [])) > 0
    has_call_text = any(mark in str(message.content) for mark in CUT_CALL_MARKS)
    return has_call or has_call_text


# 진행 표시용으로 인자를 짧게 ('query="연차 이월", top_k=5')
def _short_args(args:dict)->str:
    parts:list = []
    for name, value in args.items():
        value_text = json.dumps(value, ensure_ascii=False)
        # [bong][2026-12-19] 80 → 300자 : 실행한 bash 명령을 사용자가 끝까지 확인할 수 있게
        if len(value_text) > 300:
            value_text = value_text[:300] + "…"
        parts.append(f'{name}={value_text}')
    return ", ".join(parts)


class RunGuard(AgentMiddleware):

    #------------------------------------------------------------------
    # 클래스 초기화
    # -in : agent_name = 'main' | 'researcher'
    # -in : max_model_calls · max_tool_calls = 질문 하나당 상한
    # -in : specs = {도구 이름: ToolSpec}
    # -in : notify = 진행 알림 함수, model_slots = 모델 동시 호출 제한
    # -option : reserve = 남겨 둘 모델 호출 수 (default=0) => 하위 에이전트는 주 에이전트가 답할 몫을 남긴다
    #------------------------------------------------------------------
    def __init__(self, agent_name:str, max_model_calls:int, max_tool_calls:int, specs:dict[str, ToolSpec],
                 notify:Callable[[str], None], model_slots:asyncio.Semaphore, reserve:int=0):
        super().__init__()
        self.agent_name = agent_name
        self.max_model_calls = max_model_calls - reserve
        self.max_tool_calls = max_tool_calls
        self.specs = specs
        self.notify = notify
        self.model_slots = model_slots

    #------------------------------------------------------------------
    # 모델 호출마다 => 마지막 한 번은 도구를 빼고 불러, 빈손으로 끝나지 않고 답하게 한다
    #------------------------------------------------------------------
    async def awrap_model_call(self, request, handler):
        scope = current_scope()
        if scope.model_calls >= self.max_model_calls:
            scope.limit_reason = f'모델 호출 상한 {self.max_model_calls}회'
            return AIMessage(content="호출 상한에 걸려 여기서 멈췄습니다.")

        scope.model_calls += 1
        is_last_call = scope.model_calls >= self.max_model_calls
        if is_last_call:
            scope.limit_reason = f'모델 호출 상한 {self.max_model_calls}회'
            messages = list(request.messages) + [HumanMessage(content=LAST_CALL_NOTICE)]
            request = request.override(tools=[], messages=messages)
        elif len(request.tools) > 0:
            messages = _with_tool_notice(request.messages)
            tool_names = [getattr(tool, "name", "") for tool in request.tools]
            request = request.override(messages=_with_write_notice(messages=messages, tool_names=tool_names))

        async with self.model_slots:
            response = await handler(request)

        # 토큰 수 더하기
        for message in response.result:
            usage = getattr(message, "usage_metadata", None)
            if usage:
                scope.tokens_in += usage.get("input_tokens", 0)
                scope.tokens_out += usage.get("output_tokens", 0)

        # [bong][2026-12-19] 끊긴 도구 호출은 실행하지 않고 알림 => 반만 쓴 글이 저장되지 않게
        if any(_is_cut_tool_call(message) for message in response.result):
            scope.limit_reason = "한 번에 쓸 수 있는 글 길이"
            return AIMessage(content=CUT_CALL_ANSWER)
        return response

    #------------------------------------------------------------------
    # 도구 호출마다 => 상한 검사 · 시간 재기 · 오류를 글로 바꿔 모델에 돌려주기
    #------------------------------------------------------------------
    async def awrap_tool_call(self, request, handler):
        scope = current_scope()
        tool_call = request.tool_call
        name = tool_call["name"]
        args = tool_call.get("args") or {}
        is_subagent_call = name == SUBAGENT_TOOL

        # 1) 호출 수 상한 (하위 에이전트를 부르는 것 자체는 세지 않고, 그 안의 호출을 센다)
        if not is_subagent_call:
            if scope.tool_call_count >= self.max_tool_calls:
                scope.limit_reason = f'도구 호출 상한 {self.max_tool_calls}회'
                return ToolMessage(content="오류: 도구 호출 상한에 걸렸습니다. 지금까지 얻은 내용으로 답하세요.",
                                   name=name, tool_call_id=tool_call["id"], status="error")
            scope.tool_call_count += 1

        # 2) 실행
        self.notify(f'[도구] {name}({_short_args(args)})')
        spec = self.specs.get(name)
        is_outside_budget = spec is not None and spec.outside_time_budget
        start_time = time.monotonic()
        if is_outside_budget:
            scope.long_running += 1
        try:
            result = await handler(request)
        except GraphBubbleUp:
            raise                                   # LangGraph 의 제어 신호(중단 · 이동)라 그대로 넘긴다
        except Exception as e:
            result = ToolMessage(content=f'오류: 도구 실행 실패 — {type(e).__name__}: {e}', name=name,
                                 tool_call_id=tool_call["id"], status="error")
        finally:
            elapsed_sec = time.monotonic() - start_time
            if is_outside_budget:
                scope.long_running -= 1
                scope.excluded_sec += elapsed_sec

        # 3) 장부에 적기
        is_ok = True
        result_chars = 0
        if isinstance(result, ToolMessage):
            content_text = str(result.content)
            is_ok = result.status != "error" and not content_text.startswith("오류")
            result_chars = len(content_text)
            if not is_ok:
                self.notify(f'       {content_text[:200]}')
        approval = scope.take_approval(name=name, args=args)        # [bong][2026-12-21] 허락받고 돈 호출이면 'approved' (DA-008)
        scope.tool_calls.append(ToolCallRecord(name=name, agent=self.agent_name, args=args, ok=is_ok,
                                               elapsed_sec=round(elapsed_sec, 2), result_chars=result_chars, approval=approval))
        self.notify(f'       → {name} {"완료" if is_ok else "실패"} · {elapsed_sec:.1f}초')
        return result
