#----------------------------------------------------------------------
# 실행 결과 → 장부에 적을 한 일 (DA-052)
# - 답과 도구에 넣은 값은 읽지 않는다. 쓴 도구 이름 · 승인 여부 · 저장한 파일 경로만 본다
# - 부탁한 말은 개인정보를 가리고 200자까지. 비밀번호처럼 보이면 아예 적지 않는다 (FR-003a)
#--------------------------------------------------------------------------------
# 호출 예시
# draft = work_of_result(request='출장 계획서 만들어줘', result=result, recipe_name='문서초안작성', recipe_tools=['create_document'])
#--------------------------------------------------------------------------------
import re
from collections.abc import Callable

from da_core import AgentResult, mask_private

from .store import WorkDraft

__all__ = ["clean_request", "result_paths", "wants_forget", "work_of_result", "work_of_screen"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
MAX_REQUEST_CHARS = 200
# 무엇을 만드는 도구인지 => 여럿을 썼으면 앞의 것이 그 일의 종류 (그림을 넣은 문서는 문서)
TOOL_KINDS = {"create_document": "문서", "mpower_save": "문서", "save_extracted": "문서", "create_audio": "음성", "create_image": "그림",
              "index_documents": "색인", "save_fields_to_index": "색인"}
KIND_ORDER = ["문서", "음성", "그림", "색인"]
REJECTED = ["rejected_user", "rejected_no_approver"]
# '이번 대화는 기억하지 마' => '그 규정은 기억하지 마세요' 같은 글 안의 말에는 걸리지 않게 대화 · 이거 를 함께 봄
FORGET_WORDS = re.compile(r"(?:이번|지금|이)\s*(?:대화|채팅|얘기|이야기|일|거|건|것)\S{0,2}\s*(?:은|는|을|를)?\s*(?:장부에\s*)?(?:기억|기록|적)\S{0,3}\s*(?:하지|남기지|적지|두지|지)?\s*(?:마|말아|말고|않)")


def wants_forget(text:str)->bool:
    return FORGET_WORDS.search(text) is not None


#----------------------------------------------------------------------
# 부탁한 말 다듬기 -in : is_secret = 비밀값처럼 보이는지 보는 함수 -out: 가린 글 ('' = 적지 않음)
#----------------------------------------------------------------------
def clean_request(text:str, is_secret:Callable[[str], bool] | None=None)->str:
    masked = mask_private(text)[0]                      # 자르기 전에 가림 => 번호가 잘려 못 알아보는 일이 없게
    if is_secret is not None and is_secret(masked):     # 가려도 남는 비밀번호 · 열쇠
        return ""
    one_line = " ".join(masked.split())
    return one_line if len(one_line) <= MAX_REQUEST_CHARS else one_line[:MAX_REQUEST_CHARS - 1].rstrip() + "…"


#----------------------------------------------------------------------
# 에이전트가 끝낸 일 하나
# -in : request = 사용자가 적은 말, result = AgentResult
# -option : recipe_name · recipe_tools = 레시피로 했으면, is_mail = 메일 레시피 (종류와 시각만 적음, FR-003b)
# -option : saves_request = False 면 부탁한 말을 적지 않음, count_marks = 파일 경로 → 남은 [확인 필요] 수
#----------------------------------------------------------------------
def work_of_result(request:str, result:AgentResult, recipe_name:str="", recipe_tools:list[str] | None=None, is_mail:bool=False, source:str="web",
                   saves_request:bool=True, is_secret:Callable[[str], bool] | None=None, count_marks:Callable[[str], int] | None=None)->WorkDraft:
    has_failed = result.status in ["error", "limit"]
    if is_mail:
        return WorkDraft(kind="메일", state="failed" if has_failed else "done", source=source, recipe=recipe_name, run_id=result.run_id)

    # 1) 무엇을 만든 일인지
    makers = [call for call in result.tool_calls if call.name in TOOL_KINDS]
    made_kinds = [TOOL_KINDS[call.name] for call in makers]
    wanted_kinds = made_kinds or [TOOL_KINDS[name] for name in recipe_tools or [] if name in TOOL_KINDS]
    kind = next((name for name in KIND_ORDER if name in wanted_kinds), "찾기")

    # 2) 어떻게 끝났는지 => 그 종류의 도구가 한 번이라도 되면 끝난 것
    calls = [call for call in makers if TOOL_KINDS[call.name] == kind]
    if any(call.ok and call.approval not in REJECTED for call in calls):
        state = "done"
    elif any(call.approval in REJECTED for call in calls):
        state = "rejected"
    elif len(calls) > 0 or has_failed:
        state = "failed"
    else:
        state = "done" if kind == "찾기" else "answered"            # 만드는 레시피인데 저장하지 않고 말로 답함 (되묻기 · 자료 없음)

    # 3) 결과 파일
    files:list = []
    if state == "done":
        files = [file["path"] for file in result.saved_files]
        for call in calls:                              # 문서중앙화 => 이름만. 확인하러 접속하지 않음
            if call.name == "mpower_save" and call.ok and isinstance(call.args.get("file_name"), str):
                files.append(call.args["file_name"])
    open_marks = 0
    if kind == "문서" and count_marks is not None:
        open_marks = sum(count_marks(path) for path in result_paths(files))

    tools:list = []
    for call in result.tool_calls:                      # 이어서 여러 번 부른 것은 한 번으로
        if len(tools) == 0 or tools[-1] != call.name:
            tools.append(call.name)
    return WorkDraft(kind=kind, state=state, request=clean_request(text=request, is_secret=is_secret) if saves_request else "", source=source, recipe=recipe_name,
                     tools=tools[:20], files=files, open_marks=open_marks, run_id=result.run_id)


# 이 컴퓨터에 있는 파일만 (문서중앙화의 것은 이름뿐)
def result_paths(files:list[str])->list[str]:
    return [path for path in files if "/" in path or "\\" in path]


#----------------------------------------------------------------------
# 화면 · 프로그램 레시피로 한 일 => 화면에 넣은 값은 받지 않음
# -in : end = WebFormRun.end · AppRecipeRun.end, kind = '화면 채우기' | '쇼핑' | '메신저'
# -out: WorkDraft (시작하지 않은 것 · 사용자가 그만둔 것은 '직접 멈춤')
#----------------------------------------------------------------------
def work_of_screen(request:str, end:str, kind:str, recipe_name:str, source:str="web", saves_request:bool=True,
                   is_secret:Callable[[str], bool] | None=None)->WorkDraft:
    state = {"done": "handed", "different": "handed", "refused": "stopped", "cancelled": "stopped", "closed": "stopped"}.get(end, "failed")
    return WorkDraft(kind=kind, state=state, request=clean_request(text=request, is_secret=is_secret) if saves_request else "", source=source, recipe=recipe_name)
