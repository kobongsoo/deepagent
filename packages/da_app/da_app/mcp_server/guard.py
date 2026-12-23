#----------------------------------------------------------------------
# MCP 서버를 켜도 되는지 · 호출이 너무 잦지 않은지 (DA-017)
#----------------------------------------------------------------------
import time
from collections import deque

from ..mpower_setup import is_internal_address
from ..policy import locked_mark

__all__ = ["McpRefused", "mcp_settings", "check_mcp_clients", "CallLimiter"]

DEFAULT_SECTION = {"enabled": False, "transport": "stdio", "tools": ["search_docs", "get_document"], "clients_internal_only": False,
                   "max_calls_per_minute": 60}


# 설정 때문에 서버를 켜지 않음 (종료 코드 1)
class McpRefused(Exception):
    pass


# 설정 절 + 빠진 키의 기본값 (값의 모양이 틀리면 McpRefused)
def mcp_settings(config:dict)->dict:
    section = {**DEFAULT_SECTION, **config.get("mcp_server", {})}
    for key in ["enabled", "clients_internal_only"]:
        if not isinstance(section[key], bool):
            raise McpRefused(f'[mcp_server].{key} 는 true · false 여야 함:{section[key]!r}')
    if section["transport"] != "stdio":
        raise McpRefused(f'[mcp_server].transport 는 지금 "stdio" 만 됨:{section["transport"]!r}')
    tools = section["tools"]
    if not isinstance(tools, list) or any(not isinstance(name, str) for name in tools):
        raise McpRefused(f'[mcp_server].tools 는 도구 이름 목록이어야 함:{tools!r}')
    if type(section["max_calls_per_minute"]) is not int or section["max_calls_per_minute"] < 1:
        raise McpRefused(f'[mcp_server].max_calls_per_minute 는 1 이상의 정수여야 함:{section["max_calls_per_minute"]!r}')
    return section


#----------------------------------------------------------------------
# 켜도 되는지 => 안 되면 McpRefused
# => 검색 결과 글은 붙은 클라이언트의 모델로 넘어간다. 그 모델이 어디 있는지 deepagent 는 알 수 없어, 관리자가 설정으로 확인한다
#----------------------------------------------------------------------
def check_mcp_clients(config:dict):
    section = mcp_settings(config)
    if not section["enabled"]:
        raise McpRefused("MCP 서버가 꺼져 있습니다 ([mcp_server].enabled)" + locked_mark(config=config, full_key="mcp_server.enabled"))
    mpower = config.get("mpower", {})
    if mpower.get("allow_external_llm", False):             # 문서 글을 밖으로 보내도 된다고 정한 곳
        return
    if not section["clients_internal_only"]:
        raise McpRefused("검색 결과 글이 연결한 클라이언트의 모델로 넘어갑니다. 사내 모델만 쓰는 클라이언트라면 [mcp_server].clients_internal_only = true"
                         + locked_mark(config=config, full_key="mcp_server.clients_internal_only"))
    if config.get("trace", {}).get("allow_external", False):
        raise McpRefused("외부 추적([trace].allow_external)이 켜져 있어 시작하지 않습니다 (문서 글이 밖으로 나갑니다)"
                         + locked_mark(config=config, full_key="trace.allow_external"))
    for name, key in [("임베딩", "embed"), ("리랭커", "rerank")]:
        if not is_internal_address(url=config[key]["url"], internal_hosts=mpower.get("internal_hosts", [])):
            raise McpRefused(f'{name} 서버([{key}].url)가 이 컴퓨터나 사내에 있지 않아 시작하지 않습니다 (검색어 · 문서 글이 밖으로 나갑니다). '
                             "사내 서버면 [mpower].internal_hosts 에 이름을 적으세요")


#######################################################################################################
# 최근 1분의 호출 수 상한 => GPU · 리랭커 서버 보호
#######################################################################################################
class CallLimiter:

    # -option : clock = 시각 함수 (시험에서 바꿈)
    def __init__(self, max_calls:int, clock=time.monotonic):
        self.max_calls = max_calls
        self.clock = clock
        self.times:deque = deque()

    # 이번 호출을 받아도 되는지 -out: allowed:bool (받으면 셈에 넣음)
    def take(self)->bool:
        now = self.clock()
        while len(self.times) > 0 and now - self.times[0] >= 60:
            self.times.popleft()
        if len(self.times) >= self.max_calls:
            return False
        self.times.append(now)
        return True
