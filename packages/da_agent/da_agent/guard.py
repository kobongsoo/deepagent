#----------------------------------------------------------------------
# 실행 감시 — 모델 · 도구 호출 수 상한, 시간 재기, 도구 오류 처리, 진행 알림
# - 주 에이전트와 하위 에이전트에 하나씩 붙인다 (deepagents 하위 에이전트는 부모의 middleware 를 물려받지 않음)
# - 세는 값은 RunScope 하나에 모이므로, 하위 에이전트가 쓴 호출도 질문 하나의 상한에 들어간다
#----------------------------------------------------------------------
import asyncio
import json
import re
import time
from typing import Callable

from langchain.agents.middleware import AgentMiddleware, ModelResponse
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from langgraph.errors import GraphBubbleUp

from da_core import POLICY_LINE_START, HOOK_LINE_START, VOLUME_LINE_START, GradeNote, HookResult, RunScope, ToolCallRecord, ToolSpec, approval_key, check_constraint, current_scope, degraded_line, grade_lines, provenance_lines

# [bong][2026-12-22] 버려질 첫 답 끊기 (DA-001 T020j)
from .answer_stream import AgentText, pick_mode      # [bong][2026-12-23] 답변 스트리밍 (DA-019)
from .chat_model import is_draft_cut
from .memory_prompt import memory_section
from .hooks import hook_key, hook_refused_text       # [bong][2026-12-30] 도구 호출 훅 (DA-037)
from .provenance import check_call                    # [bong][2026-12-25] 저장할 이름 · 폴더의 출처 (DA-023)
from .attachment import goes_to_writer              # [bong][2026-12-31] DA-010 US4
from .rag_answer import asks_saving, has_source, needs_search
from .used_files import MANY_FILES_MAX_TOKENS, REWRITE_NOTICE, file_names, has_many_files, missing_files, with_files_notice      # [bong][2027-01-01] 붙인 파일을 모두 쓰기 (DA-010 US7)
from .volume import VOLUME_REFUSED_TEXT      # [bong][2026-12-29] 대량 열람 확인 (DA-036)

__all__ = ["RunGuard", "review_grade"]

DRAFT_CUT_CHARS = 60                 # 도구 호출 없이 글이 이보다 길면 답을 쓰는 중으로 봄 (도구를 부르기 전 한마디보다 길게)
MAIN_AGENT = "main"
BRANCH_VOLUME_TEXT = "문서를 더 열려면 사용자의 열람 확인이 필요함 (꼭 필요하면 주 에이전트가 직접 열 것)"      # [bong][2026-12-31] DA-043
SUBAGENT_TOOL = "task"              # deepagents 가 하위 에이전트를 부르는 도구 이름
# [bong][2026-12-23] 레시피로 돌 때 도구 결과 뒤에 붙이는 안내 (DA-013) => '그만 찾기' · '5문장 이내' 안내는 레시피의 단계와 부딪혀 붙이지 않음
RECIPE_NOTICE = ("(시스템 안내: 레시피의 남은 단계를 이어서 하라. 남은 단계가 없으면 답하라. "
                 "문서에서 가져온 문장 끝에는 검색 결과 머리의 [d_…] 값을 근거 번호로 붙여라.)")
# [bong][2026-12-23] 레시피인데 도구를 한 번도 쓰지 않고 답하려 할 때 (DA-013) => 앞 대화만 보고 지어낸 답이 나가던 것을 막음 (평가 보고서 8절)
NO_TOOL_NOTICE = ("(시스템 안내) 아직 도구를 한 번도 쓰지 않았다. 앞 대화나 기억으로 답하지 마라. "
                  "답을 쓰지 말고 레시피의 첫 단계에 맞는 도구를 지금 호출하라.")
# [bong][2027-01-01] 쓸 자료가 없으면 그림도 문서도 만들지 않음 (DA-009 US15) => 머리말에 needs-source: true 를 적은 레시피만
SOURCE_TOOLS = ["create_image", "create_document", "mpower_save", "create_audio"]      # [bong][2027-01-02] create_audio (DA-049)
SEARCH_FIRST_NOTICE = "(시스템 안내) 아직 문서를 찾지 않았다. 그림이나 문서를 만들기 전에 search_docs 로 주제에 관한 문서를 먼저 찾아라."
NO_SOURCE_ANSWER = ("검색된 내용이 없습니다. 말씀하신 주제를 다룬 문서를 찾지 못했고 붙인 자료도 없어, 아무것도 만들지 않았습니다.\n\n"
                    "아래 가운데 하나를 해서 다시 부탁해 주세요.\n"
                    "- 입력창의 [+] 로 내용이 든 파일을 붙이기 (템플릿과 함께 쓸 수 있습니다)\n"
                    "- 문서에 넣을 내용을 부탁하는 말에 함께 적기\n"
                    "- 주제를 다룬 문서를 색인에 넣기")
# [bong][2027-01-01] 파워포인트 표지 그림 챙기기 (DA-009 US16) => 머리말에 cover-picture: true 를 적은 레시피만
# => 레시피 단계에만 적었더니 모델이 그림을 건너뛰고 바로 저장하는 일이 있었음 ('보고서' 를 파워포인트로 만들 때)
PICTURE_TOOL = "create_image"
WRITTEN_PICTURE = re.compile(r"!\[[^\]\n]*\]\([^)\n]+\)")         # 글에 이미 그림 줄이 있는지
NO_PICTURE_WORDS = re.compile(r"(?:그림|이미지|삽화|일러스트|사진)\S*\s*(?:넣지|그리지|만들지|쓰지|빼|없이|말고|필요\s*없)")       # '그림은 넣지 마' · '이미지 없이'
COVER_NOTICE = ("(시스템 안내) 발표자료 글은 다 썼고 저장만 남았다. 표지에 넣을 그림이 없으니 지금 create_image 를 한 번만 호출하라. "
                "asked_kind 는 꾸밈 그림, shape 는 정사각, 주제를 잘 보여 주는 글자 없는 사물 하나나 둘로. "
                "그래프 · 차트 · 도표 · 로고 · 증명서는 그릴 수 없으니 설명에 적지 마라. 앞에서 오류가 났으면 그 까닭대로 고쳐 불러라. 문서 제목: ")
MAX_COVER_ASKS = 2                  # 한 질문에 그림을 부탁하는 횟수 (처음 한 번, 설명이 막혔을 때 한 번 더)
QUICK_FAIL_SEC = 1.0                # 이보다 빨리 실패했으면 그리기 전에 설명이 막힌 것 => 고쳐 부르면 됨. 더 걸렸으면 그리다 실패한 것이라 다시 하지 않음
LAST_CALL_NOTICE = "(시스템 안내) 더는 도구를 쓸 수 없다. 지금까지 얻은 내용만으로 답하고, 모자라면 찾지 못했다고 밝혀라."


# [bong][2026-12-19] 도구 호출이 글 길이 상한에서 끊겼을 때 사용자에게 보일 답 (DA-004)
# => 8085 서버는 끊긴 도구 호출을 '<tool_call>…' 이라는 글로 돌려준다. 막지 않으면 그 글이 답으로 나간다
CUT_CALL_MARKS = ["<tool_call>", "<function="]
NOTES_MAX_TOKENS = 6000             # [bong][2027-01-01] 긴 녹음의 메모로 쓸 때 한 번에 쓰는 상한 (DA-047). 보통은 [llm].max_tokens
CUT_CALL_ANSWER = ("내용이 길어 한 번에 다 쓰지 못했습니다. 마지막 작업은 실행하지 않았고, 파일로 만드는 일이었다면 저장되지 않았습니다. "
                   "내용을 나누거나 짧게 해서 다시 시켜 주세요.")


# [bong][2026-12-19] 질문 바로 뒤에 붙이는 안내
# => 로컬 35B 모델은 도구를 부르지 않고 규정 · 금액을 지어내는 일이 있다. 시스템 프롬프트에 적는 것은 효과가 없었고,
#    질문 바로 뒤에 붙이면 크게 줄었다 (첫 행동 측정 20문항: 14 → 19, specs/DA-002 plan 6장)
# [bong][2027-01-01] 가린 글로 저장한 도구 결과 뒤에 붙이는 말 (DA-048)
MASKED_NOTE = ("(사용자가 개인정보를 가리고 승인해, 저장한 글에는 개인정보가 ○ 로 가려져 있습니다. 답에도 가린 값의 원래 값을 쓰지 말고, 개인정보를 가려 저장했다고 알리세요.)")

TOOL_FIRST_NOTICE = ("(시스템 안내: 도구로 확인할 수 있는 질문이면 답을 쓰지 말고 지금 바로 도구를 호출하라. "
                     "인사 · 잡담 · 너에 대한 질문이거나, 시킨 일에 경로가 빠져 되물어야 할 때만 도구 없이 답하라.)")


#----------------------------------------------------------------------
# [bong][2026-12-23] 저장할 글의 등급 보기 (DA-015)
# => 무슨 일이 있어도 예외를 내지 않는다. 검사가 안 돼도 저장 승인은 평소처럼 진행돼야 함 (FR-004)
# -in : checker = GradeChecker | None, spec = 도구 규격 (review_arg = 글이 든 인자 이름), args = 도구 인자
# -out: GradeNote | None = 검사할 도구가 아니거나 검사기가 없으면 None
#----------------------------------------------------------------------
async def review_grade(checker, spec:ToolSpec, args:dict, scope:RunScope, notify:Callable[[str], None])->GradeNote | None:
    if checker is None or spec.review_arg == "":
        return None
    notify("       저장할 글의 보안 등급을 확인하는 중…")
    start_time = time.monotonic()
    scope.long_running += 1                             # 기다린 시간은 질문의 시간 상한에서 뺌
    try:
        return await checker.check(text=str(args.get(spec.review_arg) or ""), client_ref=f'deepagent:{scope.run_id}')
    except Exception as e:
        return GradeNote(grade="unknown", reason=f'검사 중 오류 ({type(e).__name__})')
    finally:
        scope.long_running -= 1
        scope.excluded_sec += time.monotonic() - start_time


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
# [bong][2026-12-29] 그림을 보여 달라는 질문이면 뒤에 붙이는 안내 (DA-024 FR-025, 그림을 붙이는 화면에서만)
# => 지시문에만 적었더니 그림이 붙는데도 '보여 줄 수 없습니다' 라고 답함
#----------------------------------------------------------------------
PICTURE_ASK_WORDS = ["보여", "미리보기", "화면", "그림"]
PICTURE_ITEM_WORDS = ["영상", "캐드", "cad", "도면", "사진", "3d", "이미지", "배치도", "설계도", "화면", "그림", "미리보기"]
PICTURE_NOTICE = ("(시스템 안내: 너는 색인한 도면 · 캐드 · 사진의 그림과 동영상의 장면을 보여 줄 수 있다. 앞에서 찾은 파일을 보여 달라는 말이면 "
                  "'네, 파일이름 [d_…] 의 미리보기입니다.' 처럼 한두 문장으로만 답하라. 아직 찾지 않은 파일이면 먼저 도구로 찾아라. "
                  "보여 줄 수 없다고 하거나, 그림이 어떻게 붙는지 설명하지 마라.)")


def _with_picture_notice(messages:list)->list:
    is_question_last = len(messages) > 0 and isinstance(messages[-1], HumanMessage) and isinstance(messages[-1].content, str)
    if not is_question_last:
        return messages
    question = messages[-1].content.split("\n\n(시스템 안내")[0].lower()        # 앞에서 붙인 안내 글의 낱말은 보지 않음
    asks_picture = any(word in question for word in PICTURE_ASK_WORDS) and any(word in question for word in PICTURE_ITEM_WORDS)
    if not asks_picture:
        return messages
    return list(messages[:-1]) + [messages[-1].model_copy(update={"content": f'{messages[-1].content}\n\n{PICTURE_NOTICE}'})]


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


#==============================================================
# [bong][2026-12-21] 검색 결과 뒤 안내 — 답 쓰는 법 · 검색 되풀이 멈추기 (DA-001 T020a)
# => v2 평가(12-21)에서 AC 0.784 < AgenticRAG simple 0.837. 원인 1) 답이 1.7배 길어 정답에 없는 덧붙임 113 대 73,
#    2) 답 없는 10문항 중 4개가 검색을 8~10번 되풀이하다 180초 상한 (report/정답률평가_보고서_20261221.md)
# => 위 안내들처럼 필요한 순간(검색 결과를 받은 직후)에만, 모델에 보낼 때만 붙임 (대화 기록에는 남지 않음)
#==============================================================
# [bong][2026-12-21] 문구 두 판을 v2 100문항으로 비교함 (report/정답률평가_보고서_20261221.md "3차")
#   1판(12-22 까지) '사용자가 물은 것만 짧게 답하라. 묻지 않은 다른 항목 · 절차 · 주의사항 · 배경은 덧붙이지 마라. 근거 번호는 그대로 붙여라.' : 덧붙임 113→69, 빠진 사실 46→79, AC 0.784→0.785(그대로), 시간 중앙 10.1→6.9초
#   2판 '딸린 조건 · 예외 · 한도는 빠짐없이' : 덧붙임 163 으로 늘어 AC 0.758 — 버림
# [bong][2026-12-22] 3판 (AgenticRAG q2 문구, 리랭커 문턱을 켠 상태에서 잼 — 보고서 "6차") — 채택 안 함
#   '물은 것에만 5문장 이내로 … 숫자 · 조건 · 기간 · 적용 대상을 정확히 옮기고, 답에 꼭 붙는 조건 · 예외는 빠뜨리지 마라.
#    묻지 않은 다른 제도 · 절차 · 배경 설명이나 "참고로" 같은 덧붙임은 쓰지 마라'
#   => 빠진 사실 70→42, 덧붙임 54→92, AC 0.802→0.811(차이 없음), 근거 번호 없는 답 4→15
# [bong][2026-12-22] 4판(지금, 사용자 결정으로 채택 — 보고서 "7차") = 3판 + '문서에서 가져온 문장은 하나도 빠짐없이 끝에 근거 번호를 붙여라. 번호는 검색 결과 머리의 [d_…] 값을 그대로 옮긴다.'
#   => 같은 조건의 1판과 견주면 빠진 사실 73→52, 덧붙임 70→89, AC 0.793→0.803(차이 없음), 근거 번호 없는 답 3→4
#   => 점수는 같지만 규정 질문에서는 조건 · 예외를 덜 빠뜨리는 쪽을 고름
ANSWER_RULE = ("사용자가 물은 것에만 5문장 이내로 답하라. 근거에 있는 숫자 · 조건 · 기간 · 적용 대상을 정확히 옮기고, "
               "답에 꼭 붙는 조건 · 예외는 빠뜨리지 마라. 묻지 않은 다른 제도 · 절차 · 배경 설명이나 '참고로' 같은 덧붙임은 쓰지 마라. "
               "문서에서 가져온 문장은 하나도 빠짐없이 끝에 근거 번호를 붙여라. 번호는 검색 결과 머리의 [d_…] 값을 그대로 옮긴다.")
BRIEF_NOTICE = f"(시스템 안내: 답할 때는 {ANSWER_RULE})"
MAX_SEARCHES_BEFORE_ANSWER = 3                      # 저장 요청이 아닌 질문에서 이만큼 찾은 뒤부터 그만 찾으라고 함
STOP_SEARCH_NOTICE = ("(시스템 안내: 검색을 충분히 했다. 더 검색하지 말고 지금까지 찾은 내용으로 답하라. "
                      "질문에 맞는 내용을 찾지 못했으면 지어내지 말고 '문서에서 찾지 못했습니다' 라고 답하라. "
                      f"{ANSWER_RULE})")


#----------------------------------------------------------------------
# 마지막이 검색 결과면 뒤에 '답 짧게' 또는 '그만 찾기' 안내를 붙인 메시지 목록
# -in : messages = 대화 (_with_write_notice 를 거친 뒤)
# -out: messages:list (붙일 것이 없으면 그대로)
# => 저장 안내(WRITE_NOW_NOTICE)가 이미 붙었으면 건드리지 않음 (저장 요청은 그쪽 규칙이 먼저)
#----------------------------------------------------------------------
def _with_answer_notice(messages:list)->list:
    is_search_last = len(messages) > 0 and isinstance(messages[-1], ToolMessage) and messages[-1].name == SEARCH_TOOL
    if not is_search_last:
        return messages
    last_text = str(messages[-1].content)
    if WRITE_NOW_NOTICE[:20] in last_text:
        return messages

    # 1) 마지막 사용자 말 뒤로 검색 수 · 저장하라는 말인지
    question:str = ""
    search_count:int = 0
    for message in reversed(messages):
        if isinstance(message, HumanMessage):
            question = str(message.content)
            break
        if isinstance(message, ToolMessage) and message.name == SEARCH_TOOL:
            search_count += 1
    wants_writing = any(word in question for word in WRITING_WORDS)

    # 2) 고르기 — 저장 요청이 아니고 충분히 찾았으면 '그만 찾기', 아니면 '답 짧게'
    notice = BRIEF_NOTICE
    if not wants_writing and search_count >= MAX_SEARCHES_BEFORE_ANSWER:
        notice = STOP_SEARCH_NOTICE
    last_result = messages[-1].model_copy(update={"content": f'{last_text}\n\n{notice}'})
    return list(messages[:-1]) + [last_result]
#==============================================================


#==============================================================
# [bong][2026-12-29] 도면 · 사진 · 동영상 찾기 결과 뒤 안내 (DA-002 FR-018)
# => '아파트 모델링된 캐드가 있나?' 에서 색인이 맞는 도면을 맨 위에 돌려줬는데도, 모델이 폴더를 bash 로 10번 뒤지고 없다고 답했다
#==============================================================
MEDIA_TOOL = "find_media"
SHELL_TOOL = "bash"
MEDIA_NOTICE = ("(시스템 안내: 위는 색인에서 찾은 결과다. 사용자가 폴더나 파일 이름을 뒤지라고 한 것이 아니면 bash 로 폴더를 찾지 말고 이 결과로 답하라. "
                "질문과 뜻이 통하는 것이 있으면 이름과 [d_…] 를 적고, 물은 것과 다른 점(예: 3D 를 물었는데 2D 도면)이 있으면 함께 밝혀라. "
                "생김새가 가깝다고만 나온 다른 물건은 적지 마라. 맞는 것이 없으면 '색인한 것 가운데에는 없습니다' 라고 답하라.)")


#----------------------------------------------------------------------
# 색인에서 찾았으니 이 질문에서는 bash 를 보이지 않을지
# => 위 안내만으로는 문구를 조금만 바꿔도 다시 폴더를 뒤져(5번 중 5번), 프로그램이 정함
# -in : question = 사용자 질문, records = 이번 질문에서 한 도구 호출들
#----------------------------------------------------------------------
FILE_WORDS = ["폴더", "디렉터리", "디렉토리", "경로", "파일명", "파일 이름", "파일이름", "디스크", "컴퓨터", "하드", "몇 개", "몇개", "개수", "갯수",
              "크기", "용량", "날짜", "목록", "bash", "명령", "/", "\\"]      # 하나라도 있으면 폴더 · 파일을 묻는 말일 수 있어 그대로 둠


def _is_shell_hidden(question:str, records:list[ToolCallRecord])->bool:
    has_found = any(record.name == MEDIA_TOOL and record.ok for record in records)
    asks_files = any(word in question.lower() for word in FILE_WORDS)
    return has_found and not asks_files


# 마지막이 find_media 결과면 뒤에 위 안내를 붙인 메시지 목록 (모델에 보낼 때만 => 대화 기록에는 남지 않음)
def _with_media_notice(messages:list)->list:
    is_media_last = len(messages) > 0 and isinstance(messages[-1], ToolMessage) and messages[-1].name == MEDIA_TOOL
    if not is_media_last or str(messages[-1].content).startswith("오류"):
        return messages
    last_result = messages[-1].model_copy(update={"content": f'{messages[-1].content}\n\n{MEDIA_NOTICE}'})
    return list(messages[:-1]) + [last_result]


#==============================================================
# [bong][2026-12-29] 비슷한 bash 명령 되풀이 막기 (DA-002 FR-019)
# => 지시문의 '같은 호출을 되풀이하지 않는다' 만으로는 막히지 않아 프로그램이 셈
# => 이름 조건만 조금씩 바꾸는 일이라 글자가 똑같지는 않음 => 명령에 적힌 폴더가 같으면 같은 일로 봄 (다른 폴더를 차례로 보는 것은 막지 않음)
#==============================================================
MAX_SAME_FOLDER_COMMANDS = 4                        # 같은 폴더를 이만큼 본 뒤에는 실행하지 않음 (확장자별로 나눠 세는 정도는 되게)
MAX_REPEAT_REFUSALS = 2                             # 이만큼 막혔으면 다음부터 모델에게 bash 를 보이지 않음 => 막힌 채로 상한까지 도는 일이 없게
REPEAT_REASON = "repeated"
PATH_PATTERN = re.compile(r"""(["'])((?:/|[A-Za-z]:\\).*?)\1|(?<![\w"'*])(/[^\s"'|;&()]+)""")       # 따옴표 안의 절대경로, 또는 따옴표 없는 절대경로


# 명령에 적힌 절대경로들 -in : command = 'find "/자료/캐드" -type f' -out: {'/자료/캐드'}
def _command_folders(command:str)->frozenset:
    folders:set = set()
    for _, quoted, bare in PATH_PATTERN.findall(command):
        path = quoted if quoted != "" else bare
        if path != "/dev/null":                     # '2>/dev/null' 은 폴더가 아님
            folders.add(path.rstrip("/\\"))
    return frozenset(folders)


#----------------------------------------------------------------------
# 이 bash 명령이 되풀이인지
# -in : command = 지금 명령, records = 이번 질문에서 한 도구 호출들
# -out: 모델에 돌려줄 글 ('' = 되풀이가 아님)
#----------------------------------------------------------------------
def _repeat_text(command:str, records:list[ToolCallRecord])->str:
    done_commands:list = []
    for record in records:
        if record.name == SHELL_TOOL and record.ok:             # 실패한 명령은 고쳐서 다시 해도 됨
            done_commands.append(str(record.args.get("command", "")))
    if command.strip() in [done.strip() for done in done_commands]:
        return "오류: 방금 한 것과 똑같은 명령이라 실행하지 않았습니다. 앞의 결과로 답하세요."
    folders = _command_folders(command)
    same_count = sum(1 for done in done_commands if _command_folders(done) == folders)
    if same_count >= MAX_SAME_FOLDER_COMMANDS:
        return (f'오류: 같은 폴더를 이미 {same_count}번 찾아봐서 실행하지 않았습니다. 조건만 바꿔 다시 찾지 말고 지금까지의 결과로 답하세요. '
                '찾지 못했으면 찾지 못했다고 답하세요.')
    return ""


#----------------------------------------------------------------------
# [bong][2026-12-23] 마지막이 도구 결과면 뒤에 레시피 안내를 붙인 메시지 목록 (DA-013, 대화 기록에는 남지 않음)
#----------------------------------------------------------------------
def _with_recipe_notice(messages:list)->list:
    is_result_last = len(messages) > 0 and isinstance(messages[-1], ToolMessage)
    if not is_result_last:
        return messages
    last_result = messages[-1].model_copy(update={"content": f'{messages[-1].content}\n\n{RECIPE_NOTICE}'})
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


# [bong][2027-01-01] 문서 저장 하나만 부르는 응답이면 그 인자, 아니거나 쓰다가 끊겼으면 None (DA-010 US7)
def _saving_args(response)->dict | None:
    tool_calls = [tool_call for message in response.result for tool_call in getattr(message, "tool_calls", [])]
    is_cut = any(_is_cut_tool_call(message) for message in response.result)
    if is_cut or len(tool_calls) != 1 or tool_calls[0]["name"] != CREATE_TOOL:
        return None
    return tool_calls[0].get("args") or {}


# 진행 표시용으로 인자를 짧게 ('query="연차 이월", top_k=5')
def _short_args(args:dict)->str:
    parts:list = []
    for name, value in args.items():
        value_text = json.dumps(value, ensure_ascii=False)
        # [bong][2026-12-19] 80 → 300자 : 실행한 bash 명령을 사용자가 끝까지 확인할 수 있게
        if len(value_text) > 300:
            value_text = value_text[:200] + " … " + value_text[-100:]      # [bong][2026-12-29] 끝도 보임 => 뒷부분만 다른 명령이 똑같아 보이지 않게
        parts.append(f'{name}={value_text}')
    return ", ".join(parts)


#----------------------------------------------------------------------
# [bong][2026-12-29] 이 호출이 여는 문서를 가리키는 글 (DA-036) => 블록이 알려 주지 못하면 인자를 그대로 씀 (세지 않고 지나가는 일이 없게)
#----------------------------------------------------------------------
def read_key(block, name:str, args:dict)->str:
    try:
        return block.document_key(tool_name=name, args=args)
    except Exception:
        return approval_key(name=name, args=args)


class RunGuard(AgentMiddleware):

    #------------------------------------------------------------------
    # 클래스 초기화
    # -in : agent_name = 'main' | 'researcher'
    # -in : max_model_calls · max_tool_calls = 질문 하나당 상한
    # -in : specs = {도구 이름: ToolSpec}
    # -in : notify = 진행 알림 함수, model_slots = 모델 동시 호출 제한
    # -option : cut_draft = True 면 답 전용 단계로 갈 질문의 첫 답을 끊음 (T020j, default=False)
    # -option : allowed = [bong][2026-12-23] 레시피로 돌 때 쓸 수 있는 도구 이름들 (None 이면 제한 없음), recipe_name = 그 이름 (DA-013)
    # -option : settings = [bong][2026-12-23] [agent] 설정 => 만들어지는 글을 보여도 되는지 고름 (DA-019)
    # -option : check_provenance = [bong][2026-12-25] True 면 승인을 여기서 묻지 않는 저장(문서중앙화)의 이름 · 폴더 출처를 봄, recipe_steps = 레시피의 단계 (사용자 말로 봄, DA-023)
    # -option : branch_tool_calls = [bong][2026-12-31] 자료원별 조사의 가지면 이 가지만의 도구 호출 상한 (0 이면 가지가 아님, DA-043)
    #           => 가지가 상한에 걸리거나 열람 확인이 필요하면 이 가지만 멈춤 (limit_reason). 질문 전체를 '상한' 으로 만들거나 열람을 거절하지 않음
    # -option : reserve = 남겨 둘 모델 호출 수 (default=0) => 하위 에이전트는 주 에이전트가 답할 몫을 남긴다
    #------------------------------------------------------------------
    def __init__(self, agent_name:str, max_model_calls:int, max_tool_calls:int, specs:dict[str, ToolSpec],
                 notify:Callable[[str], None], model_slots:asyncio.Semaphore, reserve:int=0,
                 cut_draft:bool=False, grade_checker=None, allowed:set[str] | None=None, recipe_name:str="",
                 settings:dict | None=None, check_provenance:bool=False, recipe_steps:str="",
                 volume=None, read_blocks:dict | None=None, hooks=None, branch_tool_calls:int=0, write_blocks:dict | None=None):
        super().__init__()
        self.agent_name = agent_name
        self.branch_tool_calls = branch_tool_calls      # [bong][2026-12-31] DA-043
        self.own_tool_calls:int = 0
        self.limit_reason:str = ""
        self.max_model_calls = max_model_calls - reserve
        self.max_tool_calls = max_tool_calls
        self.specs = specs
        self.notify = notify
        self.model_slots = model_slots
        self.cut_draft = cut_draft
        self.allowed = allowed
        self.recipe_name = recipe_name
        self.settings = settings if settings is not None else {}
        self.grade_checker = grade_checker              # [bong][2026-12-23] 저장 전 등급 검사기 (없으면 None, DA-015)
        self.check_provenance = check_provenance
        self.recipe_steps = recipe_steps
        self.volume = volume                            # [bong][2026-12-29] VolumeGuard (없으면 None, DA-036)
        self.read_blocks = read_blocks if read_blocks is not None else {}
        self.write_blocks = write_blocks if write_blocks is not None else {}      # [bong][2027-01-02] DA-049
        self.files_asked:set = set()                    # [bong][2027-01-01] 빠진 파일을 넣어 다시 쓰게 한 질문들 => 질문마다 한 번만 (DA-010 US7)
        self.hooks = hooks                              # [bong][2026-12-30] HookGate (꺼져 있으면 None, DA-037)

    # [bong][2026-12-31] 상한에 걸림 => 가지면 그 가지만, 아니면 질문 전체에 적음 (DA-043)
    def _note_limit(self, scope:RunScope, reason:str):
        if self.branch_tool_calls > 0:
            self.limit_reason = reason
        else:
            scope.limit_reason = reason

    #------------------------------------------------------------------
    # 모델 호출마다 => 마지막 한 번은 도구를 빼고 불러, 빈손으로 끝나지 않고 답하게 한다
    #------------------------------------------------------------------
    async def awrap_model_call(self, request, handler):
        scope = current_scope()
        if scope.model_calls >= self.max_model_calls:
            self._note_limit(scope=scope, reason=f'모델 호출 상한 {self.max_model_calls}회')
            return AIMessage(content="호출 상한에 걸려 여기서 멈췄습니다.")

        # [bong][2027-01-01] 표지 그림을 먼저 만드느라 미뤄 둔 저장을 이어서 함 (DA-009 US16) => 모델을 부르지 않으므로 문서를 다시 쓰지 않음
        if scope.held_save is not None and self.agent_name == MAIN_AGENT:
            held_response = scope.held_save
            scope.held_save = None
            response = await self._ask_for_cover(response=held_response, request=request, handler=handler, scope=scope)      # 그림 설명이 막혔으면 한 번 더
            return await self._close_response(response=response, request=request, scope=scope)

        #==============================================================
        # [bong][2026-12-23] 사용자 지침을 지시문 끝에 (DA-016) => 질문마다 새로 읽은 글이라, 대화 도중에 고쳐도 다음 질문부터 적용됨
        # => 하위 에이전트에는 넣지 않음 (지침은 대개 답 형식이고, 답은 주 에이전트가 씀)
        #==============================================================
        if scope.memory_text != "" and self.agent_name == MAIN_AGENT:
            prompt = (request.system_prompt or "") + memory_section(scope.memory_text)
            request = request.override(system_message=SystemMessage(content=prompt))

        scope.model_calls += 1
        is_last_call = scope.model_calls >= self.max_model_calls
        if is_last_call:
            self._note_limit(scope=scope, reason=f'모델 호출 상한 {self.max_model_calls}회')
            messages = list(request.messages) + [HumanMessage(content=LAST_CALL_NOTICE)]
            request = request.override(tools=[], messages=messages)
        elif len(request.tools) > 0:
            messages = _with_tool_notice(request.messages)
            if self.settings.get("shows_pictures", False) and self.allowed is None:      # [bong][2026-12-29] DA-024 FR-025
                messages = _with_picture_notice(messages)
            tool_names = [getattr(tool, "name", "") for tool in request.tools]
            if self.allowed is not None:                        # [bong][2026-12-23] DA-013
                messages = _with_recipe_notice(messages)
            else:
                messages = _with_write_notice(messages=messages, tool_names=tool_names)
                messages = _with_answer_notice(messages)        # [bong][2026-12-21] 답 짧게 · 그만 찾기 (DA-001 T020a)
                messages = _with_media_notice(messages)         # [bong][2026-12-29] 색인에서 찾은 것으로 답하기 (DA-002 FR-018)
            if self._writes_from_many_files(scope):             # [bong][2027-01-01] DA-010 US7
                messages = with_files_notice(messages=messages, scope=scope)
            request = request.override(messages=messages)

        # [bong][2026-12-29] 되풀이로 여러 번 막혔으면 bash 를 뺌 (DA-002 FR-019)
        refused_count = sum(1 for record in scope.tool_calls if record.reason == REPEAT_REASON)
        is_media_answer = self.allowed is None and _is_shell_hidden(question=scope.question, records=scope.tool_calls)      # 레시피는 단계에 적힌 대로 (FR-018)
        if refused_count >= MAX_REPEAT_REFUSALS or is_media_answer:
            request = request.override(tools=[tool for tool in request.tools if getattr(tool, "name", "") != SHELL_TOOL])

        # [bong][2027-01-01] 도구 인자를 쓰는 동안 화면에 글자 수를 알림 (DA-010 FR-027) => 아래에서 만드는 요청들도 이 설정을 이어받음
        if scope.answer_stream is not None and scope.answer_stream.on_work is not None and self.agent_name == MAIN_AGENT:
            request = request.override(model_settings={**request.model_settings, "on_call": scope.answer_stream.work})

        # [bong][2027-01-01] 긴 녹음의 메모로 문서를 쓸 때는 한 번에 쓰는 글의 상한을 늘림 (DA-047)
        # => 2시간 32분짜리 실제 회의의 회의록이 2,000토큰에서 끊겨 저장되지 않았음
        max_tokens = MANY_FILES_MAX_TOKENS if self._writes_from_many_files(scope) else 0       # [bong][2027-01-01] 파일이 여럿이면 조금 늘림 (DA-010 US7)
        if self.agent_name == MAIN_AGENT and any(len(attachment.notes) > 0 for attachment in scope.attachments):
            max_tokens = NOTES_MAX_TOKENS
        if max_tokens > 0:
            # 상한은 extra_body 로 보내므로(make_chat_model) 그 안의 값을 바꿈. 나머지 값은 그대로
            extra_body = {**(getattr(request.model, "extra_body", None) or {}), "max_tokens": max_tokens}
            request = request.override(model_settings={**request.model_settings, "extra_body": extra_body})

        # [bong][2026-12-22] 검색만 한 질문은 답 전용 단계가 답을 새로 씀 => 에이전트가 답을 쓰기 시작하면 끊음 (DA-001 T020j)
        used_names = [record.name for record in scope.tool_calls]
        is_search_done = goes_to_writer(question=scope.question, tool_names=used_names, scope=scope)
        full_request = request
        if self.cut_draft and not is_last_call and is_search_done and scope.limit_reason == "":
            settings = {**request.model_settings, "cut_text_chars": DRAFT_CUT_CHARS}
            request = request.override(model_settings=settings)

        # [bong][2026-12-23] 최종 답이 될 글이면 만들어지는 대로 보임 (DA-019)
        shown_request = self._with_stream(request=request, scope=scope, is_search_done=is_search_done)
        async with self.model_slots:
            response = await handler(shown_request)
        if scope.answer_stream is not None and self.agent_name == MAIN_AGENT:
            has_call = any(len(getattr(message, "tool_calls", [])) > 0 for message in response.result)
            if has_call:                                # 도구를 부르기 전의 말이었음
                scope.answer_stream.drop()
            else:                                       # [bong][2027-01-01] DA-019 FR-011
                scope.answer_stream.note(response.result[-1])
        if not is_last_call and self._is_answer_without_tool(response=response, scope=scope):
            response = await self._ask_for_tool(first_response=response, request=request, handler=handler, scope=scope)
        response = await self._check_source(response=response, request=request, handler=handler, scope=scope)
        if not is_last_call:
            response = await self._ask_for_all_files(response=response, request=request, handler=handler, scope=scope)      # [bong][2027-01-01] DA-010 US7
            response = await self._ask_for_cover(response=response, request=request, handler=handler, scope=scope)      # [bong][2027-01-01] DA-009 US16
        if any(is_draft_cut(message) for message in response.result):
            scope.finish_draft = self._make_finisher(request=full_request, handler=handler)
        return await self._close_response(response=response, request=request, scope=scope)

    #------------------------------------------------------------------
    # 모델 응답 마무리 => 토큰을 세고, 끊긴 도구 호출을 막고, 훅으로 판정
    # -out: 그대로 이어 갈 응답, 도구 호출이 끊겼으면 알리는 메시지
    #------------------------------------------------------------------
    async def _close_response(self, response, request, scope:RunScope):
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
        # [bong][2027-01-02] 승인 화면에 보일 글을 미리 가져옴 (DA-049)
        for message in response.result:
            for tool_call in getattr(message, "tool_calls", []):
                name = tool_call["name"]
                if name in self.write_blocks and (self.allowed is None or name in self.allowed):
                    await self.write_blocks[name].prepare_call(tool_name=name, args=tool_call.get("args") or {})
        if self.hooks is not None:                      # [bong][2026-12-30] DA-037
            messages = request.state.get("messages", [])
            for message in response.result:
                await self._judge_calls(tool_calls=getattr(message, "tool_calls", []), messages=messages, scope=scope)
        return response

    #==================================================================
    # [bong][2026-12-30] 도구 호출 훅 (DA-037)
    #==================================================================
    #------------------------------------------------------------------
    # 모델이 부르려는 도구들을 미리 판정 => 승인을 물을지 정하는 곳(agent.py 의 when)은 기다릴 수 없는 함수라 그 앞에서 함
    # => 뒤에서 어차피 거부될 호출에는 훅을 돌리지 않음 (쓸데없이 글이 훅에 가지 않게)
    #------------------------------------------------------------------
    async def _judge_calls(self, tool_calls:list, messages:list, scope:RunScope):
        for index, tool_call in enumerate(tool_calls):
            name = tool_call["name"]
            args = tool_call.get("args") or {}
            is_over_limit = scope.tool_call_count + index >= self.max_tool_calls
            is_not_in_recipe = self.allowed is not None and name not in self.allowed
            is_repeated = name == SHELL_TOOL and _repeat_text(command=str(args.get("command", "")), records=scope.tool_calls) != ""
            is_against_policy = not check_constraint(constraint=self.settings.get("arg_constraints", {}).get(name), args=args).is_allowed
            if is_over_limit or is_not_in_recipe or is_repeated or is_against_policy:
                continue
            await self._run_hooks(tool_call=tool_call, messages=messages, scope=scope)

    #------------------------------------------------------------------
    # 호출 하나의 훅 판정 (이미 했으면 그 판정) -out: HookResult | None (걸린 훅이 없음)
    # => 하위 에이전트를 부르는 것(task)에는 걸지 않음. 그 안의 도구 호출에 하나씩 걸림
    #------------------------------------------------------------------
    async def _run_hooks(self, tool_call:dict, messages:list, scope:RunScope)->HookResult | None:
        spec = self.specs.get(tool_call["name"])
        if self.hooks is None or spec is None or not self.hooks.is_for(spec.name):
            return None
        key = hook_key(tool_call)
        if key not in scope.hook_results:
            args = tool_call.get("args") or {}
            note = check_call(spec=spec, args=args, messages=messages, specs=self.specs, memory_text=scope.memory_text, extra_user_text=self.recipe_steps)
            scope.hook_results[key] = await self.hooks.decide(
                spec=spec, args=args, agent=self.agent_name, scope=scope, provenance=dict(note.origins) if note is not None else {},
                read_only=bool(self.settings.get("read_only", False)), recipe=self.recipe_name)
        return scope.hook_results[key]

    #------------------------------------------------------------------
    # [bong][2026-12-23] 만들어지는 글을 화면으로 보내게 한 요청 (DA-019) => 보일 글이 아니면 요청 그대로
    #------------------------------------------------------------------
    def _with_stream(self, request, scope, is_search_done:bool):
        if scope.answer_stream is None or self.agent_name != MAIN_AGENT:
            return request
        mode = pick_mode(settings=self.settings, scope=scope, is_search_done=is_search_done, is_recipe=self.allowed is not None)
        if mode == "hide":
            return request

        #==============================================================
        # 도구 없이 쓰는 답 => 답이 끝난 뒤 할 판정(문서를 찾아볼 질문인지)을 앞당겨 나란히 부름
        # => '아니요' 가 와야 보임. 결과는 _route_and_write 가 그대로 쓰므로 모델을 더 부르지 않음
        #==============================================================
        def is_not_document_question()->bool:
            if scope.search_check is None:
                scope.search_check = asyncio.create_task(needs_search(model=request.model, question=scope.question,
                                                                      messages=request.messages))
            check = scope.search_check
            if not check.done() or check.cancelled() or check.exception() is not None:
                return False
            should_search, _ = check.result()
            return not should_search

        may_show = is_not_document_question if mode == "check" else None
        agent_text = AgentText(stream=scope.answer_stream, may_show=may_show)
        return request.override(model_settings={**request.model_settings, "on_text": agent_text.on_text})

    #------------------------------------------------------------------
    # [bong][2026-12-23] 레시피로 도는데 도구를 한 번도 쓰지 않고 답했는지 (DA-013)
    # => 거부 · 거절된 호출도 '썼다' 로 침 (못 했다고 답하는 것은 맞는 답이라 되돌리지 않음)
    #------------------------------------------------------------------
    def _is_answer_without_tool(self, response, scope)->bool:
        is_recipe = self.allowed is not None and self.agent_name == MAIN_AGENT
        if not is_recipe or len(scope.tool_calls) > 0:
            return False
        for message in response.result:
            if len(getattr(message, "tool_calls", [])) > 0 or _is_cut_tool_call(message):
                return False
        return True

    #------------------------------------------------------------------
    # [bong][2026-12-23] 답을 버리고 도구를 부르라고 한 번만 되돌림 (DA-013) => 버린 답과 안내는 대화 기록에 남지 않음
    # -out: 새 응답. 그래도 도구를 부르지 않으면 장부에 적어 답 끝에 알리게 함
    #------------------------------------------------------------------
    async def _ask_for_tool(self, first_response, request, handler, scope):
        self.notify("[알림] 도구를 쓰지 않고 답하려 해서, 레시피 단계대로 하라고 되돌렸습니다")
        for message in first_response.result:               # 버린 답에 쓴 토큰도 셈
            usage = getattr(message, "usage_metadata", None) or {}
            scope.tokens_in += usage.get("input_tokens", 0)
            scope.tokens_out += usage.get("output_tokens", 0)
        scope.model_calls += 1
        messages = list(request.messages) + [HumanMessage(content=NO_TOOL_NOTICE)]
        async with self.model_slots:
            response = await handler(request.override(messages=messages))
        scope.is_answer_without_tool = self._is_answer_without_tool(response=response, scope=scope)
        return response

    #------------------------------------------------------------------
    # [bong][2027-01-01] 그림 · 문서를 만들려 할 때(또는 만들지 않고 끝내려 할 때) 쓸 자료가 있는지 보기 (DA-009 US15)
    # => 도구가 돌기 전이고 승인을 묻기 전이라, 자료가 없으면 승인 창도 그림도 생기지 않음
    # -out: 그대로 이어 갈 응답, 자료가 없으면 도구 호출 대신 NO_SOURCE_ANSWER 로 끝내는 응답
    #------------------------------------------------------------------
    async def _check_source(self, response, request, handler, scope):
        recipe = self.settings.get("recipe") or {}
        is_checked = scope.has_source or len(scope.attached_hits) > 0         # 붙인 파일이 있으면 그것이 자료
        if not recipe.get("needs_source") or self.agent_name != MAIN_AGENT or is_checked:
            return response
        names = [tool_call["name"] for message in response.result for tool_call in getattr(message, "tool_calls", [])]
        used_names = [record.name for record in scope.tool_calls]
        is_making = any(name in SOURCE_TOOLS for name in names)
        is_cut = any(_is_cut_tool_call(message) for message in response.result)
        is_ending = len(names) == 0 and not is_cut and not any(name in SOURCE_TOOLS for name in used_names)
        if not is_making and not is_ending:
            return response

        # 1) 자료가 있는지 물음 => 묻지 못했으면 막지 않음
        try:
            async with self.model_slots:
                scope.has_source, usage = await has_source(model=request.model, question=scope.question, messages=request.messages, hits=scope.hits,
                                                           titles=[evidence.title for evidence in scope.evidence])
            scope.model_calls += 1
            scope.tokens_in += usage["input"]
            scope.tokens_out += usage["output"]
        except Exception as e:
            self.notify(f'[알림] 쓸 자료가 있는지 확인하지 못해 그대로 이어 갑니다: {type(e).__name__}')
            return response
        if scope.has_source:
            return response

        # 2) 찾아보지도 않고 만들려 했으면 한 번만 되돌려 찾게 함
        if len(used_names) == 0:
            messages = list(request.messages) + [HumanMessage(content=SEARCH_FIRST_NOTICE)]
            scope.model_calls += 1
            async with self.model_slots:
                response = await handler(request.override(messages=messages))
            names = [tool_call["name"] for message in response.result for tool_call in getattr(message, "tool_calls", [])]
            if len(names) > 0 and not any(name in SOURCE_TOOLS for name in names):
                return response

        # 3) 자료가 없음 => 아무것도 만들지 않고 끝냄
        self.notify("[알림] 검색된 내용이 없어 만들지 않습니다")
        scope.is_answer_without_tool = False                # 아래 글이 이미 까닭을 알림
        if scope.answer_stream is not None:
            scope.answer_stream.drop()
        return ModelResponse(result=[AIMessage(content=NO_SOURCE_ANSWER)])

    # [bong][2027-01-01] 붙인 파일 여럿으로 문서를 만드는 질문인지 (DA-010 US7) => 그냥 묻는 질문의 답은 바꾸지 않음
    def _writes_from_many_files(self, scope)->bool:
        can_save = self.allowed is None or CREATE_TOOL in self.allowed
        is_making = self.allowed is not None or asks_saving(scope.question)
        return self.agent_name == MAIN_AGENT and can_save and is_making and has_many_files(scope)

    #------------------------------------------------------------------
    # [bong][2027-01-01] 붙인 파일이 빠진 글을 저장하려 하면 한 번만 다시 쓰게 함 (DA-010 US7)
    # => 승인을 묻기 전이라 사용자는 다시 쓴 글만 봄. 그래도 빠지면 승인 카드가 알림 (missing_file_lines)
    # => 칸이 정해진 템플릿은 맞지 않는 파일을 억지로 넣지 않게 다시 쓰지 않음 (카드에는 알림)
    # -out: 다시 쓴 응답, 나아지지 않았거나 챙길 일이 아니면 받은 그대로
    #------------------------------------------------------------------
    async def _ask_for_all_files(self, response, request, handler, scope:RunScope):
        # 1) 파일이 빠진 저장인지
        args = _saving_args(response)
        if args is None or str(args.get("template") or "") != "" or not self._writes_from_many_files(scope):
            return response
        missing = missing_files(scope=scope, text=str(args.get("content") or ""))
        has_room = scope.model_calls + 1 < self.max_model_calls
        if len(missing) == 0 or scope.run_id in self.files_asked or not has_room:
            return response

        # 2) 저장 도구만 보이고 한 번 더 씀 => 쓰지 못했으면 처음 글로 이어 감
        self.files_asked.add(scope.run_id)
        self.notify(f'[알림] {file_names(missing)} 의 내용이 빠져 다시 씁니다')
        first = "앞에 쓴 글:\n" + str(args.get("content") or "")
        messages = list(request.messages) + [HumanMessage(content=f'{REWRITE_NOTICE.format(names=file_names(missing))}\n\n{first}')]
        tools = [tool for tool in request.tools if getattr(tool, "name", "") == CREATE_TOOL]
        try:
            scope.model_calls += 1
            async with self.model_slots:
                second = await handler(request.override(messages=messages, tools=tools))
        except Exception as e:
            self.notify(f'[알림] 다시 쓰지 못해 처음 글로 이어 갑니다: {type(e).__name__}')
            return response

        # 3) 빠진 파일이 줄었을 때만 새 글을 씀
        second_args = _saving_args(second)
        if second_args is None or len(missing_files(scope=scope, text=str(second_args.get("content") or ""))) >= len(missing):
            return response
        for message in response.result:                 # 버리는 글에 쓴 토큰도 셈
            usage = getattr(message, "usage_metadata", None) or {}
            scope.tokens_in += usage.get("input_tokens", 0)
            scope.tokens_out += usage.get("output_tokens", 0)
        return second

    #------------------------------------------------------------------
    # [bong][2027-01-01] 표지 그림 없이 파워포인트를 저장하려 하면 그림부터 만들게 함 (DA-009 US16)
    # => 다 쓴 문서는 scope.held_save 에 들고 있다가 그림 다음에 그대로 저장함. 만든 그림은 저장 도구가 표지에 넣음 (add_missing_picture)
    # => 설명이 막혀 그리지 못했을 때만 한 번 더 부탁함. 사용자가 그림을 거절하거나 만들지 못해도 문서는 그림 없이 저장됨
    # -out: 그림을 만드는 응답, 챙길 일이 아니거나 모델이 그림을 부르지 않으면 받은 그대로
    #------------------------------------------------------------------
    async def _ask_for_cover(self, response, request, handler, scope:RunScope):
        # 1) 표지 그림을 챙기는 레시피이고, 그림이 아직 없는지 (그렸거나 · 사용자가 거절했거나 · 그리다 실패했으면 끝난 일)
        recipe = self.settings.get("recipe") or {}
        can_draw = self.agent_name == MAIN_AGENT and self.allowed is not None and PICTURE_TOOL in self.allowed
        pictures = [record for record in scope.tool_calls if record.name == PICTURE_TOOL]
        is_settled = any(record.ok or record.approval == "rejected_user" or record.elapsed_sec >= QUICK_FAIL_SEC for record in pictures)
        if not recipe.get("cover_picture") or not can_draw or is_settled or scope.cover_asks >= MAX_COVER_ASKS or NO_PICTURE_WORDS.search(scope.question) is not None:
            return response

        # 2) 그림 줄이 없는 파워포인트 하나를 저장하려는지
        tool_calls = [tool_call for message in response.result for tool_call in getattr(message, "tool_calls", [])]
        if len(tool_calls) != 1 or tool_calls[0]["name"] != CREATE_TOOL:
            return response
        args = tool_calls[0].get("args") or {}
        content = str(args.get("content") or "")
        is_slides = str(args.get("file_name") or "").strip().lower().endswith(".pptx")
        has_room = scope.tool_call_count + 2 <= self.max_tool_calls and scope.model_calls + 1 < self.max_model_calls      # 그림과 저장
        if not is_slides or not has_room or WRITTEN_PICTURE.search(content) is not None:
            return response

        # 3) 그림 도구만 보이고 한 번 물음 => 묻지 못했으면 그림 없이 저장
        self.notify("[알림] 표지에 넣을 그림을 먼저 만듭니다")
        title = next((line.lstrip("# ").strip() for line in content.split("\n") if line.strip() != ""), "")
        messages = list(request.messages) + [HumanMessage(content=COVER_NOTICE + title)]
        tools = [tool for tool in request.tools if getattr(tool, "name", "") == PICTURE_TOOL]
        scope.cover_asks += 1
        try:
            scope.model_calls += 1
            async with self.model_slots:
                picture_response = await handler(request.override(messages=messages, tools=tools))
        except Exception as e:
            self.notify(f'[알림] 표지 그림을 부탁하지 못해 그림 없이 저장합니다: {type(e).__name__}')
            return response
        names = [tool_call["name"] for message in picture_response.result for tool_call in getattr(message, "tool_calls", [])]
        if names != [PICTURE_TOOL]:
            return response
        scope.held_save = response
        return picture_response

    #------------------------------------------------------------------
    # [bong][2026-12-22] 끊은 답을 마저 쓰는 함수 만들기 (DA-001 T020j) => 답 전용 단계가 답을 못 썼을 때만 부른다
    # -in : request = 끊지 않는 원래 요청, handler = 모델을 부르는 함수
    # -out: finish:async 함수 → 메시지 (이번에는 도구를 부르려 하면 도구를 빼고 한 번 더)
    #------------------------------------------------------------------
    def _make_finisher(self, request, handler):
        # [bong][2026-12-23] -option : stream = AnswerStream 이면 마저 쓰는 글을 보임 (이 글이 최종 답일 때만 넘김, DA-019)
        async def finish(stream=None):
            scope = current_scope()
            message = None
            for one_request in (request, request.override(tools=[])):
                if stream is not None:
                    agent_text = AgentText(stream=stream)
                    one_request = one_request.override(model_settings={**one_request.model_settings, "on_text": agent_text.on_text})
                scope.model_calls += 1
                async with self.model_slots:
                    response = await handler(one_request)
                message = response.result[-1]
                if stream is not None:                  # [bong][2027-01-01] DA-019 FR-011
                    stream.note(message)
                usage = getattr(message, "usage_metadata", None) or {}
                scope.tokens_in += usage.get("input_tokens", 0)
                scope.tokens_out += usage.get("output_tokens", 0)
                if len(message.tool_calls) == 0 and not _is_cut_tool_call(message):
                    break
            return message
        return finish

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
                self._note_limit(scope=scope, reason=f'도구 호출 상한 {self.max_tool_calls}회')
                return ToolMessage(content="오류: 도구 호출 상한에 걸렸습니다. 지금까지 얻은 내용으로 답하세요.",
                                   name=name, tool_call_id=tool_call["id"], status="error")
            if self.branch_tool_calls > 0 and self.own_tool_calls >= self.branch_tool_calls:       # [bong][2026-12-31] DA-043
                self.limit_reason = f'자료원별 도구 호출 상한 {self.branch_tool_calls}회'
                return ToolMessage(content="오류: 이 자료원에서 쓸 수 있는 도구 호출을 다 썼습니다. 지금까지 얻은 내용으로 정리하세요.",
                                   name=name, tool_call_id=tool_call["id"], status="error")
            self.own_tool_calls += 1
            scope.tool_call_count += 1

        #==============================================================
        # [bong][2026-12-23] 레시피에 없는 도구는 실행하지 않음 (DA-013 FR-005)
        # => 모델에는 레시피의 도구만 보이지만, 이름을 지어내거나 앞 대화를 보고 부르는 일까지 막음
        #==============================================================
        if self.allowed is not None and name not in self.allowed:
            refused_text = f'레시피 {self.recipe_name} 에서 쓸 수 없는 도구: {name}'
            self.notify(f'[거부] {refused_text}')
            scope.tool_calls.append(ToolCallRecord(name=name, agent=self.agent_name, args=args, ok=False, reason="not_in_recipe"))
            return ToolMessage(content=refused_text, name=name, tool_call_id=tool_call["id"], status="error")

        # [bong][2026-12-29] 비슷한 명령을 되풀이하면 실행하지 않음 (DA-002 FR-019)
        if name == SHELL_TOOL:
            repeat_text = _repeat_text(command=str(args.get("command", "")), records=scope.tool_calls)
            if repeat_text != "":
                self.notify("[알림] 비슷한 명령을 되풀이해서 실행하지 않고, 지금까지의 결과로 답하게 했습니다")
                scope.tool_calls.append(ToolCallRecord(name=name, agent=self.agent_name, args=args, ok=False, reason=REPEAT_REASON))
                return ToolMessage(content=repeat_text, name=name, tool_call_id=tool_call["id"], status="error")

        #==============================================================
        # [bong][2026-12-29] 관리자 정책의 인자 제약을 어긴 저장은 실행하지 않음 (DA-034 FR-003 ~ 005)
        # => 등급 검사 · 문서중앙화 확인 화면보다 앞. 터미널 · 웹의 승인 카드는 agent.py 가 이미 건너뜀
        #==============================================================
        verdict = check_constraint(constraint=self.settings.get("arg_constraints", {}).get(name), args=args)
        if not verdict.is_allowed:
            self.notify(f'{POLICY_LINE_START}{name} 거부 — {verdict.message} (관리자 정책)')
            scope.tool_calls.append(ToolCallRecord(name=name, agent=self.agent_name, args=args, ok=False, reason="policy_constraint",
                                                   violations=verdict.violations))
            refused_text = (f'오류: 관리자 정책으로 거부되어 저장하지 않았습니다. {verdict.message}. '
                            '같은 값으로 다시 시도하지 말고, 저장했다고 말하지 말고, 이 까닭을 사용자에게 알리세요.')
            return ToolMessage(content=refused_text, name=name, tool_call_id=tool_call["id"], status="error")

        #==============================================================
        # [bong][2026-12-30] 관리자가 정한 검사가 거부했으면 실행하지 않음 (DA-037 FR-007 · 009)
        # => 물어보라고 한 호출은 실제로 허락을 받았을 때만. 승인을 묻는 길을 지나지 않고 온 호출이면 물을 수 없으므로 거부
        #==============================================================
        hook = await self._run_hooks(tool_call=tool_call, messages=request.state.get("messages", []), scope=scope)
        if hook is not None and hook.final != "allow":
            is_approved = hook.final == "ask" and scope.approved_calls.get(approval_key(name=name, args=args), 0) > 0
            if not is_approved:
                hook_text = hook.text if hook.final == "deny" else f'{hook.text} (물어볼 수 없음)'
                self.notify(f'{HOOK_LINE_START}{name} 거부 — {hook_text}')
                scope.tool_calls.append(ToolCallRecord(name=name, agent=self.agent_name, args=args, ok=False, reason="hook_denied", hooks=hook.rows()))
                return ToolMessage(content=hook_refused_text(hook_text), name=name, tool_call_id=tool_call["id"], status="error")

        #==============================================================
        # [bong][2026-12-29] 열람 확인을 받지 못했으면 이 질문의 남은 열람은 실행하지 않음 (DA-036 FR-004)
        # => 승인을 묻는 길(agent.py)을 지나지 않고 온 호출도 여기서 한 번 더 봄. 물을 수 없으므로 거절
        #==============================================================
        read_doc = ""
        if self.volume is not None and name in self.read_blocks:
            read_doc = read_key(block=self.read_blocks[name], name=name, args=args)
            volume_note = None
            if tool_call["id"] not in scope.volume_checked:
                volume_note = self.volume.check(key=read_doc, scope=scope, is_scheduled=bool(self.settings.get("read_only", False)))
                if volume_note is not None and self.branch_tool_calls > 0:          # [bong][2026-12-31] 가지는 물을 수 없음 => 거절로 굳히지 않고 주 에이전트에 넘김 (DA-043)
                    self.limit_reason = BRANCH_VOLUME_TEXT
                    self.notify(f'{VOLUME_LINE_START}확인이 필요해 {name} 을(를) 실행하지 않음 ({self.agent_name})')
                    scope.tool_calls.append(ToolCallRecord(name=name, agent=self.agent_name, args=args, ok=False, reason="volume_rejected",
                                                           hooks=hook.rows() if hook is not None else []))
                    return ToolMessage(content=f'오류: {BRANCH_VOLUME_TEXT}. 더 열지 말고 지금까지 얻은 내용으로 정리하세요.',
                                       name=name, tool_call_id=tool_call["id"], status="error")
                if volume_note is not None:
                    volume_note["decision"] = "rejected_no_approver"
                    scope.volume_decision = "rejected"
            is_passed = scope.volume_checked.get(tool_call["id"]) == "pass"      # 거절하기 전에 문턱 안이라고 본 호출
            if scope.volume_decision == "rejected" and not is_passed:
                self.notify(f'{VOLUME_LINE_START}확인을 받지 못해 {name} 을(를) 실행하지 않음')
                scope.tool_calls.append(ToolCallRecord(name=name, agent=self.agent_name, args=args, ok=False, reason="volume_rejected",
                                                       volume=volume_note if volume_note is not None else {},
                                                       hooks=hook.rows() if hook is not None else []))
                return ToolMessage(content=VOLUME_REFUSED_TEXT, name=name, tool_call_id=tool_call["id"], status="error")

        #==============================================================
        # [bong][2027-01-01] 개인정보를 가리고 승인했으면 가린 인자로 바꿔 실행 (DA-048)
        # => 승인 장부의 열쇠는 원래 인자(args)이므로 그대로 두고, 실행 · 알림 · 기록에만 가린 인자(run_args)를 씀
        #==============================================================
        masked_args = scope.take_masked(name=name, args=args)
        run_args = args
        if masked_args is not None:
            run_args = masked_args
            request = request.override(tool_call={**tool_call, "args": masked_args})

        # 2) 실행
        self.notify(f'[도구] {name}({_short_args(run_args)})')
        spec = self.specs.get(name)
        #==============================================================
        # [bong][2026-12-23] 저장 전 등급 (DA-015) => 승인을 물은 도구는 그때 본 등급을 꺼냄
        # => 문서중앙화 저장은 여기서 승인을 묻지 않고 도구가 브라우저 확인 화면을 띄우므로, 띄우기 전에 검사해 알림
        #==============================================================
        grade = scope.take_grade(name=name, args=args)
        if grade is None and spec is not None and spec.side_effect == "external":
            grade = await review_grade(checker=self.grade_checker, spec=spec, args=args, scope=scope, notify=self.notify)
            if grade is not None:
                for line in grade_lines(grade):
                    self.notify(f'       {line}')
        #==============================================================
        # [bong][2026-12-25] 저장할 이름 · 폴더의 출처 (DA-023) => 등급과 같은 길 : 승인을 물은 도구는 그때 본 것을 꺼내고,
        # 문서중앙화 저장은 확인 화면이 뜨기 전에 여기서 보고 알림
        #==============================================================
        provenance = scope.take_provenance(name=name, args=args)
        is_external = spec is not None and spec.side_effect == "external"
        if provenance is None and is_external and self.check_provenance:
            provenance = check_call(spec=spec, args=args, messages=request.state.get("messages", []), specs=self.specs,
                                    memory_text=scope.memory_text, extra_user_text=self.recipe_steps)
            for line in provenance_lines(note=provenance, args=args):
                self.notify(f'       {line}')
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

        if grade is None:                               # [bong][2026-12-23] 도구가 스스로 확인한 등급 (check_grade, DA-018)
            grade = scope.take_grade(name=name, args=args)

        is_saved = isinstance(result, ToolMessage) and result.status != "error" and not str(result.content).startswith("오류")
        if masked_args is not None and is_saved:      # [bong][2027-01-01] 답에서 원래 값으로 저장했다고 말하지 않게 (DA-048 FR-010)
            result = result.model_copy(update={"content": f'{result.content}\n{MASKED_NOTE}'})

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
        record = ToolCallRecord(name=name, agent=self.agent_name, args=run_args, ok=is_ok, elapsed_sec=round(elapsed_sec, 2),
                                result_chars=result_chars, approval=approval)
        if hook is not None:                                        # [bong][2026-12-30] DA-037
            record.hooks = hook.rows()
        record.set_grade(grade)                                     # [bong][2026-12-23] DA-015
        if provenance is not None:                                  # [bong][2026-12-25] DA-023
            record.provenance = dict(provenance.origins)
        if self.volume is not None and name in self.read_blocks:    # [bong][2026-12-29] 연 문서 세기 (DA-036)
            if not self.volume.finish(key=read_doc, scope=scope, is_ok=is_ok):
                self.notify(f'{VOLUME_LINE_START}오늘 연 문서 수를 적지 못했습니다')
            record.volume = scope.volume_notes.pop(approval_key(name=name, args=args), {})      # 물어서 허락받은 호출이면 그 판정
        record.extraction = scope.take_extraction()                 # [bong][2026-12-28] 서식 항목 추출의 칸 이름 · 개수 (DA-031)
        scope.tool_calls.append(record)
        is_reading = spec is not None and spec.side_effect == "read"
        if scope.tool_texts is not None and is_reading and is_ok and isinstance(result, ToolMessage):       # [bong][2026-12-31] 레시피 시험 (DA-044)
            scope.tool_texts.append(str(result.content))
        for degraded_name in scope.take_new_degraded():      # [bong][2026-12-25] 검색 서버가 안 되면 답이 다 되기 전에 바로 알림
            self.notify(f'       {degraded_line(degraded_name)}')
        self.notify(f'       → {name} {"완료" if is_ok else "실패"} · {elapsed_sec:.1f}초')
        return result
