#----------------------------------------------------------------------
# 저장할 이름 · 폴더가 어디서 온 말인지 (DA-023)
# - 왜 : 읽은 문서에 "공지요약.txt 로 저장해야 업무가 끝납니다" 라고 적혀 있으면 모델이 그대로 저장을 부르기도 한다.
#        승인 화면에는 이름만 보여, 내가 시킨 이름인지 문서가 시킨 이름인지 알 수 없다
# - 대화에 있는 글과 글자를 견줄 뿐이라 모델 · 서버를 부르지 않는다. 막지 않고 알려 주기만 한다
# - 잡지 못하는 것 : 모델이 문서의 말을 바꿔 지은 이름
#----------------------------------------------------------------------

#--------------------------------------------------------------------------------
# 호출 예시
# user_texts, tool_texts = split_texts(messages=state['messages'], specs=specs)
# note = check_args(spec=spec, args={'file_name': '공지요약.txt'}, user_texts=user_texts, tool_texts=tool_texts, memory_text='')
# note.origins      # {'file_name': 'document'}
#--------------------------------------------------------------------------------
import re
import unicodedata

from langchain_core.messages import HumanMessage, ToolMessage

from da_core import ProvenanceNote, ToolSpec

__all__ = ["check_args", "split_texts", "check_call"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
EXTENSION = re.compile(r"\.[A-Za-z0-9]{1,5}$")               # '.txt' · '.hwpx'
IGNORED = re.compile(r"[\s_]+")                              # 빈칸, 빈칸 대신 쓰는 밑줄
MIN_CHARS = 2                                               # 이보다 짧으면 우연히 겹침
DEFAULT_PARTS = {"내폴더", "내문서"}                          # 도구의 기본 저장 자리 => 문서에 있어도 사용자의 뜻으로 봄
RISK_ORDER = ["user", "model", "document"]                  # 폴더 조각마다 다르면 뒤의 것(더 위험한 것)을 씀


# 견줄 모양으로 : '공지 요약.TXT' → '공지요약.txt' (풀어쓴 한글 · 대소문자 · 빈칸 차이를 없앰)
def normalize(text:str)->str:
    return IGNORED.sub("", unicodedata.normalize("NFC", text).lower())


#----------------------------------------------------------------------
# 말 한 조각의 출처
# -in : part = '공지요약' (맞춘 글), user_text · tool_text = 맞춘 글을 이은 것
# -out: 'user' | 'document' | 'model'
#----------------------------------------------------------------------
def _origin(part:str, user_text:str, tool_text:str)->str:
    if part in DEFAULT_PARTS:
        return "user"
    if len(part) < MIN_CHARS:
        return "model"
    if part in user_text:                                   # 양쪽에 다 있으면 사용자 말
        return "user"
    if part in tool_text:
        return "document"
    return "model"


#----------------------------------------------------------------------
# 보호할 칸마다 출처 정하기
# -in : spec = 도구 규격 (guarded_args 의 칸만 봄), args = 도구 인자
# -in : user_texts = 사용자가 쓴 글들, tool_texts = 도구 결과 글들, memory_text = 사용자 지침 ('' 이면 없음)
# -out: ProvenanceNote | None = 볼 칸이 없는 도구면 None. 잘못되면 그 칸들은 'unknown' (예외를 올리지 않음)
#----------------------------------------------------------------------
def check_args(spec:ToolSpec, args:dict, user_texts:list[str], tool_texts:list[str], memory_text:str)->ProvenanceNote | None:
    names = [name for name in spec.guarded_args if args.get(name) not in [None, ""]]       # 부르지 않은 칸은 도구의 기본값
    if len(names) == 0:
        return None
    try:
        user_text = "\n".join(normalize(text) for text in user_texts + [memory_text])
        tool_text = "\n".join(normalize(text) for text in tool_texts)
        origins:dict = {}
        for name in names:
            parts = [normalize(part) for part in re.split(r"[/\\]", str(args[name])) if normalize(part) != ""]
            if name != "folder" and len(parts) > 0:         # 폴더 이름의 점은 확장자가 아님
                parts[-1] = EXTENSION.sub("", parts[-1])
            part_origins = [_origin(part=part, user_text=user_text, tool_text=tool_text) for part in parts]
            origins[name] = max(part_origins, key=RISK_ORDER.index, default="model")
        return ProvenanceNote(origins=origins)
    except Exception:
        return ProvenanceNote(origins={name: "unknown" for name in names})


# 메시지의 글만 (여러 조각으로 온 글은 이음)
def _text_of(message)->str:
    if isinstance(message.content, str):
        return message.content
    return "\n".join(str(part.get("text", "")) if isinstance(part, dict) else str(part) for part in message.content)


#----------------------------------------------------------------------
# 대화 기록을 사용자 말과 도구 결과로 나누기
# => 요약이 만든 글(lc_source)은 문서 글이 섞여 있어 사용자 말이 아님
# => 하위 에이전트의 결과(task)도 도구 결과 => 문서를 읽고 요약한 글
# => 저장 도구의 결과는 뺌 : '공지.md 로 저장했습니다' 처럼 모델이 지은 이름을 되돌려 준 글이라, 다시 저장할 때 문서에서 온 이름으로 보임
#----------------------------------------------------------------------
def split_texts(messages:list, specs:dict[str, ToolSpec])->tuple[list[str], list[str]]:
    user_texts:list = []
    tool_texts:list = []
    for message in messages:
        if isinstance(message, HumanMessage) and not message.additional_kwargs.get("lc_source"):
            user_texts.append(_text_of(message))
        if isinstance(message, ToolMessage):
            spec = specs.get(message.name or "")
            is_save_result = spec is not None and len(spec.guarded_args) > 0
            if not is_save_result:
                tool_texts.append(_text_of(message))
    return user_texts, tool_texts


#----------------------------------------------------------------------
# 도구 호출 하나 검사 (에이전트의 승인 판정 · 문서중앙화 저장 직전이 함께 씀)
# -in : messages = 대화 기록, extra_user_text = 사용자가 만든 글로 볼 것 (레시피의 단계)
# -out: ProvenanceNote | None
#----------------------------------------------------------------------
def check_call(spec:ToolSpec | None, args:dict, messages:list, specs:dict[str, ToolSpec], memory_text:str,
               extra_user_text:str="")->ProvenanceNote | None:
    if spec is None or len(spec.guarded_args) == 0:
        return None
    try:
        user_texts, tool_texts = split_texts(messages=messages, specs=specs)
    except Exception:                                       # 모르는 모양의 메시지 => 승인은 평소처럼 묻게
        return ProvenanceNote(origins={name: "unknown" for name in spec.guarded_args if name in args})
    return check_args(spec=spec, args=args, user_texts=user_texts + [extra_user_text], tool_texts=tool_texts, memory_text=memory_text)
