#----------------------------------------------------------------------
# 도구 호출 훅 (DA-037) — 도구가 돌기 직전에 관리자가 정한 검사 프로그램을 한 번 돌려 allow · deny · ask 를 받는다
# - 여기에는 설정 모양 · 판정 모양 · 합치는 규칙만 있다 (프로그램 실행은 da_adapters/hook_runner.py, 고르고 부르는 일은 da_agent/hooks.py)
# - 훅은 좁히기만 한다 : allow 는 '훅은 막지 않음' 일 뿐, 저장 승인을 대신하지 않는다
# - 훅이 실패하거나 시간을 넘기면 거부한다
#
# 호출 예시
# specs = parse_hooks({'enabled': True, 'pre_tool': [{'name': 'dlp', 'match': ['*'], 'command': ['/opt/dlp']}]})
# result = merge([HookVerdict(name='dlp', decision='timeout', reason='시간 초과 5초')])
# print(result.final, result.text)        # deny dlp 실패(시간 초과 5초)
#----------------------------------------------------------------------
import re
from dataclasses import dataclass, field

__all__ = ["HookSpec", "HookVerdict", "HookResult", "HOOK_LINE_START", "HOOK_DECISIONS", "parse_hooks", "merge_verdicts", "is_hook_line"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
HOOK_LINE_START = "[훅] "
HOOK_DECISIONS = ["allow", "deny", "ask"]               # 훅 프로그램이 돌려줄 수 있는 판정
FAILED_DECISIONS = ["error", "timeout"]                 # 판정을 받지 못한 경우 => 거부
SECTION_KEYS = ["enabled", "max_arg_chars", "pre_tool"]
HOOK_KEYS = ["name", "match", "command", "timeout_sec", "on_error", "send_args", "env"]
MAX_TIMEOUT_SEC = 60
MAX_ARG_CHARS_LIMIT = 1000000
HOOK_NAME = re.compile(r"[0-9A-Za-z가-힣_-]{1,40}")       # 화면 · 기록에 그대로 나오는 이름
ENV_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
ENV_PREFIX = "env:"
SECRET_WORDS = ["token", "key", "secret", "password", "passwd", "pwd", "credential"]     # 이런 말이 든 환경변수의 값은 파일에 바로 적지 못함
URL_LOGIN = re.compile(r"://[^/\s]*@")                   # 'http://아이디:비밀번호@서버'


# 훅 하나의 설정 ([[hooks.pre_tool]] 한 덩이)
@dataclass
class HookSpec:
    name:str                                            # 'dlp_check'
    match:list[str]                                     # ['mpower_save', 'create_document'] | ['*']
    command:list[str]                                   # ['/usr/bin/python3', 'config/hooks/example_dlp_check.py'] (셸을 거치지 않음)
    timeout_sec:float = 5
    send_args:list[str] = field(default_factory=list)   # 값을 보낼 인자 이름 (나머지는 이름만 감)
    env:dict[str, str] = field(default_factory=dict)    # 훅에 넘길 환경변수

    def is_for(self, tool_name:str)->bool:
        return "*" in self.match or tool_name in self.match


# 훅 하나가 낸 판정
@dataclass
class HookVerdict:
    name:str
    decision:str                                        # 'allow' | 'deny' | 'ask' | 'error' | 'timeout'
    reason:str = ""                                     # 화면에 보일 까닭 (한 줄, 200자까지)
    exit_code:int | None = None
    elapsed_ms:int = 0

    # 화면 글 -out: 'dlp_check: 주민번호 포함' | 'dlp_check 실패(시간 초과 5초)' | 'dlp_check'
    def text(self)->str:
        if self.decision in FAILED_DECISIONS:
            return f'{self.name} 실패({self.reason})'
        return f'{self.name}: {self.reason}' if self.reason != "" else self.name


# 도구 호출 하나의 판정 (훅 여럿을 합친 것)
@dataclass
class HookResult:
    final:str = "allow"                                 # 'allow' | 'deny' | 'ask'
    verdicts:list[HookVerdict] = field(default_factory=list)
    text:str = ""                                       # 최종 판정을 낸 훅들의 화면 글

    # 실행 기록에 남길 모양 => 까닭 글은 기록기가 [trace].save_text 를 보고 뺌
    def rows(self)->list[dict]:
        rows:list = []
        for verdict in self.verdicts:
            rows.append({"name": verdict.name, "decision": verdict.decision, "exit_code": verdict.exit_code,
                         "elapsed_ms": verdict.elapsed_ms, "reason": verdict.reason})
        return rows


#######################################################################################################
# 설정 읽기
#######################################################################################################
def _is_text_list(value)->bool:
    return isinstance(value, list) and all(isinstance(item, str) and item.strip() != "" for item in value)


#----------------------------------------------------------------------
# [hooks] 절 → 훅 목록
# -in : section = {'enabled': True, 'max_arg_chars': 20000, 'pre_tool': [{…}]}
# -option : tool_names = 있는 도구 이름들 (default=None → 이름은 보지 않음)
# -out: list[HookSpec] (꺼져 있어도 값이 틀리면 ValueError => 걸린 줄 아는데 안 걸리는 일을 막음)
#----------------------------------------------------------------------
def parse_hooks(section:dict, tool_names:list[str] | None=None)->list[HookSpec]:
    if not isinstance(section, dict):
        raise ValueError("[hooks] 는 절이어야 함")
    for key in section:
        if key not in SECTION_KEYS:
            raise ValueError(f'[hooks] 에 모르는 키 {key!r} (쓸 수 있는 것: {", ".join(SECTION_KEYS)})')
    if not isinstance(section.get("enabled", False), bool):
        raise ValueError(f'[hooks].enabled 는 true · false 여야 함 (지금 값: {section["enabled"]!r})')
    max_arg_chars = section.get("max_arg_chars", 20000)
    if type(max_arg_chars) is not int or not 1 <= max_arg_chars <= MAX_ARG_CHARS_LIMIT:
        raise ValueError(f'[hooks].max_arg_chars 는 1 ~ {MAX_ARG_CHARS_LIMIT} 의 정수여야 함 (지금 값: {max_arg_chars!r})')
    rows = section.get("pre_tool", [])
    if not isinstance(rows, list):
        raise ValueError("[hooks].pre_tool 은 목록이어야 함 ([[hooks.pre_tool]] 로 적음)")

    specs:list = []
    for index, row in enumerate(rows):
        spec = _parse_hook(row=row, place=f'[hooks].pre_tool[{index}]', tool_names=tool_names)
        if any(known.name == spec.name for known in specs):
            raise ValueError(f'[hooks].pre_tool[{index}].name 이 겹침: {spec.name!r}')
        specs.append(spec)
    return specs


def _parse_hook(row, place:str, tool_names:list[str] | None)->HookSpec:
    # 1) 키와 이름
    if not isinstance(row, dict):
        raise ValueError(f'{place} 는 절이어야 함 ([[hooks.pre_tool]] 로 적음)')
    for key in row:
        if key not in HOOK_KEYS:
            raise ValueError(f'{place} 에 모르는 키 {key!r} (쓸 수 있는 것: {", ".join(HOOK_KEYS)})')
    name = row.get("name")
    if not isinstance(name, str) or HOOK_NAME.fullmatch(name) is None:
        raise ValueError(f'{place}.name 은 한글 · 영문 · 숫자 · _ · - 로 40자까지여야 함 (지금 값: {name!r})')

    # 2) 걸 도구와 명령
    match = row.get("match")
    if not _is_text_list(match) or len(match) == 0:
        raise ValueError(f'{place}.match 는 도구 이름 목록이어야 함 (예: ["mpower_save"], 모든 도구는 ["*"])')
    for tool_name in match:
        if tool_names is not None and tool_name != "*" and tool_name not in tool_names:
            raise ValueError(f'{place}.match 에 없는 도구 이름 {tool_name!r}')
    command = row.get("command")
    if not _is_text_list(command) or len(command) == 0:
        raise ValueError(f'{place}.command 는 실행할 프로그램과 인자의 목록이어야 함 (예: ["python3", "config/hooks/검사.py"])')

    # 3) 시간 · 실패했을 때
    timeout_sec = row.get("timeout_sec", 5)
    is_number = isinstance(timeout_sec, (int, float)) and not isinstance(timeout_sec, bool)
    if not is_number or not 0 < timeout_sec <= MAX_TIMEOUT_SEC:
        raise ValueError(f'{place}.timeout_sec 는 0 보다 크고 {MAX_TIMEOUT_SEC} 이하여야 함 (지금 값: {timeout_sec!r})')
    if row.get("on_error", "deny") != "deny":
        raise ValueError(f'{place}.on_error 는 지금 "deny" 만 됨 (지금 값: {row["on_error"]!r})')

    # 4) 보낼 인자 · 환경변수
    send_args = row.get("send_args", [])
    if not _is_text_list(send_args):
        raise ValueError(f'{place}.send_args 는 인자 이름 목록이어야 함 (예: ["file_name", "content"])')
    env = row.get("env", {})
    if not isinstance(env, dict):
        raise ValueError(f'{place}.env 는 절이어야 함 (예: {{ DLP_URL = "http://…" }})')
    for env_name, value in env.items():
        if ENV_NAME.fullmatch(env_name) is None or not isinstance(value, str):
            raise ValueError(f'{place}.env 의 {env_name!r} 은 영문 이름과 글이어야 함')
        looks_secret = any(word in env_name.lower() for word in SECRET_WORDS) or URL_LOGIN.search(value) is not None
        if looks_secret and not value.startswith(ENV_PREFIX):       # 오류 글에 값을 보이지 않음
            raise ValueError(f'{place}.env.{env_name} 은 비밀값으로 보여 파일에 바로 적을 수 없음 ("env:환경변수이름" 으로 적음)')
    return HookSpec(name=name, match=list(match), command=list(command), timeout_sec=float(timeout_sec), send_args=list(send_args), env=dict(env))


#######################################################################################################
# 판정 합치기 · 보이기
#######################################################################################################
#----------------------------------------------------------------------
# 훅 여럿의 판정 → 하나 (거부 > 물어봄 > 허용, 실패는 거부)
#----------------------------------------------------------------------
def merge_verdicts(verdicts:list[HookVerdict])->HookResult:
    denied = [verdict for verdict in verdicts if verdict.decision not in ["allow", "ask"]]      # 모르는 값도 거부 쪽
    asked = [verdict for verdict in verdicts if verdict.decision == "ask"]
    final, picked = "allow", []
    if len(denied) > 0:
        final, picked = "deny", denied
    elif len(asked) > 0:
        final, picked = "ask", asked
    return HookResult(final=final, verdicts=list(verdicts), text=" · ".join(verdict.text() for verdict in picked))


# 진행 알림 가운데 훅 거부 줄인지 => 승인 카드 없이 거부되므로 --quiet 나 웹의 접힌 목록에 묻히지 않게
def is_hook_line(text:str)->bool:
    return text.strip().startswith(HOOK_LINE_START)
