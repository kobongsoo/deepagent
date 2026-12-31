#----------------------------------------------------------------------
# 근거 책갈피 — 오래된 큰 도구 결과를 한 줄로 접고, 필요하면 원문을 되찾기 (DA-041)
# - 왜 : 긴 조사에서 앞에서 연 문서가 대화에 계속 남으면 느려지고, 요약이 돌면 조항 번호 · 금액이 사라진다
# - 하는 일 : 모델을 부르기 직전에 '보낼 목록' 만 바꾼다. 대화 기록(상태)은 그대로라 세션 저장과 부딪히지 않음
#   => 요약 미들웨어보다 바깥에 두어 먼저 돈다. 줄어든 글로 셈하므로 요약이 늦게 돌거나 돌지 않음
# - 원문은 질문 하나가 도는 동안 메모리에만 둔다 (디스크 · 실행 기록 · 세션에 쓰지 않음, FR-004)
# - 접힌 것이 하나도 없으면 load_evidence 도구와 규칙도 보내지 않는다 => 짧은 질문은 꺼 둔 것과 똑같이 돎
# - 인용 검사는 RunScope.hits(도구가 돌려준 조각의 원본)를 보므로 접어도 달라지지 않는다 (FR-006)
#----------------------------------------------------------------------

#--------------------------------------------------------------------------------
# 호출 예시
# settings = bookmark_settings({"enabled": True})
# middleware = [guard, BookmarkMiddleware(settings=settings, always=False), summarizer]
# tools.append(make_load_evidence_tool())
#--------------------------------------------------------------------------------
import re

from langchain.agents.middleware import AgentMiddleware
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_core.tools import tool      # pip install langchain-core

from da_core import ConfigError, ToolSpec, current_scope

__all__ = ["LOAD_TOOL", "LOAD_SPEC", "BOOKMARK_RULE", "BookmarkStore", "BookmarkMiddleware", "bookmark_line", "bookmark_settings",
           "make_load_evidence_tool"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
LOAD_TOOL = "load_evidence"
LOAD_SPEC = ToolSpec(name=LOAD_TOOL)                    # 읽기 도구, 하위 에이전트에도 줌
SUBAGENT_CALL = "task"                                  # 하위 에이전트를 부른 결과의 도구 이름
SEARCH_TOOLS = {"search_docs", "mpower_search"}          # 결과 하나에 문서 여럿이 드는 도구
SCOPES = ["all", "recipe_long"]
DEFAULTS:dict = {"enabled": False, "scope": "all", "long_chars": 12000, "evict_chars": 2000, "keep_recent": 4,
                 "tools": ["search_docs", "get_document", "read_document", "mpower_read", "mpower_search"]}
BOOKMARK_RULE = ("- '[근거 … 보관됨 …]' 줄은 앞에서 본 글을 접어 둔 것이다. 그 내용이 필요하면 다시 검색하지 말고 load_evidence 로 원문을 본다. "
                 "접힌 글의 내용을 짐작해서 쓰지 않는다. 인용은 원래 번호 [d_…] 로 한다.")
UNKNOWN_TEXT = "이 실행에 보관된 근거가 아닙니다: {id}. 필요하면 다시 검색하세요."

HEADER_ID = re.compile(r"^\[([dfm]_[0-9a-zA-Z]+)\]", re.MULTILINE)      # 도구 결과 머리줄의 근거 번호 '[d_…] 제목'
# 문서 글이 책갈피 줄인 척하는 모양 => 전각 괄호로 바꿔 보냄 (DA-020 과 같은 방법)
FAKE_LINE = re.compile(r"\[\s*(?:근거|도구\s*결과)[^\[\]\n]{0,200}보관됨[^\[\]\n]{0,300}\]")
TO_WIDE = str.maketrans("[]", "［］")


#----------------------------------------------------------------------
# 설정 읽기 → 기본값을 채운 것
# -in : raw = 설정 [agent.bookmark] 절 (없으면 {})
# -out: settings:dict (틀린 값이면 ConfigError => 접히지 않는데 접힌다고 믿는 일이 없게)
#----------------------------------------------------------------------
def bookmark_settings(raw:dict)->dict:
    settings = {**DEFAULTS, **raw}
    if not isinstance(settings["enabled"], bool):
        raise ConfigError(f'[agent.bookmark].enabled 는 true · false 여야 합니다 (지금 값: {settings["enabled"]})')
    if settings["scope"] not in SCOPES:
        raise ConfigError(f'[agent.bookmark].scope 는 {" · ".join(SCOPES)} 중 하나여야 합니다 (지금 값: {settings["scope"]})')
    for name, minimum in [("long_chars", 0), ("evict_chars", 1), ("keep_recent", 1)]:       # keep_recent 0 이면 방금 받은 결과도 접혀 답을 못 함
        value = settings[name]
        is_number = isinstance(value, int) and not isinstance(value, bool)
        if not is_number or value < minimum:
            raise ConfigError(f'[agent.bookmark].{name} 은 {minimum} 이상의 정수여야 합니다 (지금 값: {value})')
    is_list = isinstance(settings["tools"], list) and all(isinstance(name, str) for name in settings["tools"])
    if not is_list:
        raise ConfigError("[agent.bookmark].tools 는 도구 이름 목록이어야 합니다")
    return settings


#----------------------------------------------------------------------
# 책갈피 줄 => 번호 · 글자 수 · 되찾는 법만. 제목이나 문서 글은 넣지 않음 (FR-003)
# -in : ids = ['d_3', 'd_7'], tool = 'search_docs', chars = 6120
# -out: '[근거 d_3 · d_7 보관됨 — 6,120자 · 다시 보려면 load_evidence("d_3") 또는 load_evidence("d_7")]'
#----------------------------------------------------------------------
def bookmark_line(ids:list[str], tool:str, chars:int)->str:
    how = " 또는 ".join(f'{LOAD_TOOL}("{one_id}")' for one_id in ids)
    names = " · ".join(ids)
    if ids[0].startswith("t_"):                         # 근거 번호가 없는 결과
        return f'[도구 결과 {names} 보관됨 — {tool} · {chars:,}자 · 다시 보려면 {how}]'
    return f'[근거 {names} 보관됨 — {chars:,}자 · 다시 보려면 {how}]'


#----------------------------------------------------------------------
# 도구 결과를 근거 번호마다 나누기
# -in : text = '[d_3] 규정 · 제7조\n본문…\n\n[d_7] 지침\n본문…'
# -out: [('d_3', '[d_3] …'), ('d_7', '[d_7] …')] (번호가 없으면 [])
# => 이어 붙이면 원문과 똑같음. 앞에 번호 없는 글이 있으면 첫 조각에 붙임
#----------------------------------------------------------------------
def _split_by_id(text:str)->list[tuple[str, str]]:
    marks = list(HEADER_ID.finditer(text))
    pieces:list = []
    for index, mark in enumerate(marks):
        start = 0 if index == 0 else mark.start()
        end = marks[index + 1].start() if index + 1 < len(marks) else len(text)
        pieces.append((mark.group(1), text[start:end]))
    return pieces


#######################################################################################################
# 보관소 — 질문 하나에 하나 (RunScope.bookmarks). 하위 에이전트도 같은 것을 씀
#######################################################################################################
class BookmarkStore:

    def __init__(self):
        self.items:dict[str, str] = {}                  # 보관 번호 → 원문
        self.id_by_text:dict[str, str] = {}             # 원문 → 보관 번호 => 같은 글은 한 번만 보관
        self.line_by_call:dict[str, str] = {}           # 도구 호출 번호 → 책갈피 줄 => 한 번 접은 결과는 늘 같은 줄
        self.folded:int = 0                             # 접은 결과 수 · 글자 수 (같은 결과는 한 번만 셈)
        self.folded_chars:int = 0
        self.loads:int = 0                              # 되찾은 횟수
        self.numbers:dict[str, int] = {}                # 근거 번호 → 보관한 조각 수

    #------------------------------------------------------------------
    # 조각 하나 보관
    # => 같은 문서의 다른 부분이면 'd_17#2' : 어느 줄이 어느 글인지 섞이지 않게
    # -in : base_id = 'd_17' 또는 '' (근거 번호가 없는 결과)
    # -out: 보관 번호
    #------------------------------------------------------------------
    def _keep(self, base_id:str, text:str)->str:
        if text in self.id_by_text:
            return self.id_by_text[text]
        name = base_id if base_id != "" else "t"
        number = self.numbers.get(name, 0) + 1
        self.numbers[name] = number
        if base_id == "":
            kept_id = f't_{number}'
        else:
            kept_id = base_id if number == 1 else f'{base_id}#{number}'
        self.items[kept_id] = text
        self.id_by_text[text] = kept_id
        return kept_id

    #------------------------------------------------------------------
    # 도구 결과 하나를 보관하고 책갈피 줄 만들기
    # -in : call_id = 도구 호출 번호, tool = 'get_document', text = 결과 원문
    #------------------------------------------------------------------
    def fold(self, call_id:str, tool:str, text:str)->str:
        if call_id in self.line_by_call:
            return self.line_by_call[call_id]
        if text in self.id_by_text:                     # load_evidence 로 되찾은 글 => 같은 번호로 다시 접음
            ids = [self.id_by_text[text]]
        else:
            ids = []
            pieces = _split_by_id(text) if tool in SEARCH_TOOLS else []
            if len(pieces) == 0:                        # 문서 하나를 연 결과 => 본문 속의 '[d_…]' 로 나누지 않고 머리줄의 번호만 씀
                first = HEADER_ID.match(text)
                pieces = [(first.group(1) if first is not None else "", text)]
            for base_id, piece in pieces:
                kept_id = self._keep(base_id=base_id, text=piece)
                if kept_id not in ids:
                    ids.append(kept_id)
        line = bookmark_line(ids=ids, tool=tool, chars=len(text))
        self.line_by_call[call_id] = line
        self.folded += 1
        self.folded_chars += len(text)
        return line

    # 원문 되찾기 -in : kept_id = 'd_17' -out: 원문 | None (이 질문에서 보관한 것이 아님)
    def load(self, kept_id:str)->str | None:
        text = self.items.get(kept_id)
        if text is not None:
            self.loads += 1
        return text

    # 실행 결과 · 기록에 남길 수 (글은 넣지 않음, FR-007)
    def summary(self)->dict:
        if self.folded == 0:
            return {}
        return {"folded": self.folded, "folded_chars": self.folded_chars, "loads": self.loads}


#----------------------------------------------------------------------
# 이 질문의 보관소 (없으면 만듦)
#----------------------------------------------------------------------
def _store()->BookmarkStore:
    scope = current_scope()
    if scope.bookmarks is None:
        scope.bookmarks = BookmarkStore()
    return scope.bookmarks


#----------------------------------------------------------------------
# 원문을 되찾는 도구 만들기 => 이 질문의 메모리만 읽음
#----------------------------------------------------------------------
def make_load_evidence_tool():
    # docstring 은 모델이 읽는 설명
    @tool(LOAD_TOOL)
    async def load_evidence(id:str)->str:
        """앞에서 보았다가 '보관됨' 으로 접힌 근거의 원문을 다시 본다. 새로 검색하지 않는다.

        Args:
            id: '보관됨' 줄에 적힌 번호 그대로. 예: d_0123456789abcdef 또는 t_1
        """
        kept_id = id.strip().strip("[]\"'")             # 모델이 괄호 · 따옴표째 넣는 경우
        text = _store().load(kept_id)
        return UNKNOWN_TEXT.format(id=kept_id) if text is None else text
    return load_evidence


#######################################################################################################
# 접는 미들웨어 — [감시, 책갈피, 요약] 순서로 끼움
#######################################################################################################
class BookmarkMiddleware(AgentMiddleware):

    #------------------------------------------------------------------
    # 클래스 초기화
    # -in : settings = bookmark_settings 결과
    # -option : always = True 면 scope 를 보지 않고 늘 접음 (레시피 · 하위 에이전트, default=False)
    #------------------------------------------------------------------
    def __init__(self, settings:dict, always:bool=False):
        super().__init__()
        self.settings = settings
        self.always = always or settings["scope"] == "all"
        self.foldable = set(settings["tools"]) | {LOAD_TOOL}

    #------------------------------------------------------------------
    # 지금 접어도 되는지 (FR-010 · 011)
    # => 'recipe_long' : 이번 질문의 도구 결과가 long_chars 를 넘었거나 하위 에이전트를 불렀으면 '긴 조사'
    #------------------------------------------------------------------
    def is_active(self, messages:list)->bool:
        if self.always:
            return True
        tool_chars:int = 0
        for message in reversed(messages):
            if isinstance(message, HumanMessage) and not message.additional_kwargs.get("lc_source"):
                break                                   # 이번 질문의 시작
            if isinstance(message, ToolMessage):
                if message.name == SUBAGENT_CALL:
                    return True
                tool_chars += len(str(message.content))
        return tool_chars > self.settings["long_chars"]

    #------------------------------------------------------------------
    # 모델에 보낼 목록 만들기 (받은 목록은 고치지 않음)
    # -in : messages = 대화
    # -out: messages:list (접을 것이 없고 흉내 낸 줄도 없으면 받은 목록 그대로)
    #------------------------------------------------------------------
    def fold_messages(self, messages:list)->list:
        # 1) 최근 결과는 그대로 둠
        tool_indexes = [index for index, message in enumerate(messages) if isinstance(message, ToolMessage)]
        old_indexes = set(tool_indexes[:-self.settings["keep_recent"]])
        # => 한 번에 여러 문서를 열면 keep_recent 보다 많은 결과가 함께 옴. 모델이 아직 못 본 것은 접지 않음
        last_reply = max([index for index, message in enumerate(messages) if isinstance(message, AIMessage)], default=-1)
        old_indexes = {index for index in old_indexes if index < last_reply}
        # 2) 오래되고 큰 읽기 결과를 줄로 바꿈
        sent:list = []
        is_changed = False
        for index, message in enumerate(messages):
            is_text = isinstance(message, ToolMessage) and isinstance(message.content, str)
            if not is_text:
                sent.append(message)
                continue
            is_big = len(message.content) > self.settings["evict_chars"]
            if index in old_indexes and is_big and message.name in self.foldable:
                content = _store().fold(call_id=message.tool_call_id, tool=message.name, text=message.content)
            else:                                       # 3) 남는 글에서 책갈피 줄을 흉내 낸 것은 표지로 보이지 않게
                content = FAKE_LINE.sub(lambda found: found.group(0).translate(TO_WIDE), message.content)
            if content != message.content:
                message = message.model_copy(update={"content": content})
                is_changed = True
            sent.append(message)
        return sent if is_changed else messages

    async def awrap_model_call(self, request, handler):
        messages = request.messages
        if self.is_active(messages):
            messages = self.fold_messages(messages)
        scope = current_scope()
        has_folded = scope.bookmarks is not None and scope.bookmarks.folded > 0
        if has_folded:
            prompt = f'{request.system_prompt or ""}\n{BOOKMARK_RULE}'
            return await handler(request.override(messages=messages, system_message=SystemMessage(content=prompt)))
        # 접은 것이 없으면 되찾을 것도 없음 => 도구를 보이지 않아 꺼 둔 것과 같은 요청이 됨
        tools = [one_tool for one_tool in request.tools if getattr(one_tool, "name", "") != LOAD_TOOL]
        return await handler(request.override(messages=messages, tools=tools))
