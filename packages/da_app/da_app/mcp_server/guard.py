#----------------------------------------------------------------------
# MCP 서버를 켜도 되는지 · 호출이 너무 잦지 않은지 (DA-017)
#----------------------------------------------------------------------
import ipaddress
import os
import re
import time
from collections import deque

from ..config import av_settings, media_settings
from ..mpower_setup import is_internal_address
from ..policy import locked_mark

__all__ = ["McpRefused", "mcp_settings", "http_settings", "check_mcp_clients", "CallLimiter"]

DEFAULT_SECTION = {"enabled": False, "transport": "stdio", "tools": ["search_docs", "get_document"], "clients_internal_only": False,
                   "max_calls_per_minute": 60, "host": "127.0.0.1", "port": 8771, "token": ""}
TRANSPORTS = ["stdio", "http"]
ENV_PREFIX = "env:"
TOKEN_SHAPE = re.compile(r"[A-Za-z0-9._~+/=-]{24,}")      # Bearer 토큰에 쓸 수 있는 글자, 24자 이상 (짧으면 맞춰 볼 수 있음)


# 설정 때문에 서버를 켜지 않음 (종료 코드 1)
class McpRefused(Exception):
    pass


# 설정 절 + 빠진 키의 기본값 (값의 모양이 틀리면 McpRefused)
def mcp_settings(config:dict)->dict:
    section = {**DEFAULT_SECTION, **config.get("mcp_server", {})}
    for key in ["enabled", "clients_internal_only"]:
        if not isinstance(section[key], bool):
            raise McpRefused(f'[mcp_server].{key} 는 true · false 여야 함:{section[key]!r}')
    if section["transport"] not in TRANSPORTS:          # [bong][2026-12-24] http 더함 (US4)
        raise McpRefused(f'[mcp_server].transport 는 "stdio" · "http" 여야 함:{section["transport"]!r}')
    tools = section["tools"]
    if not isinstance(tools, list) or any(not isinstance(name, str) for name in tools):
        raise McpRefused(f'[mcp_server].tools 는 도구 이름 목록이어야 함:{tools!r}')
    if type(section["max_calls_per_minute"]) is not int or section["max_calls_per_minute"] < 1:
        raise McpRefused(f'[mcp_server].max_calls_per_minute 는 1 이상의 정수여야 함:{section["max_calls_per_minute"]!r}')
    return section


#----------------------------------------------------------------------
# [bong][2026-12-24] HTTP 로 켤 때의 주소 · 포트 · 토큰 (US4 · FR-011) => 틀리면 McpRefused
# -in : config = 전체 설정 (token 은 'env:이름' 그대로 들어 있음)
# -out: {'host': '10.0.0.5', 'port': 8771, 'token': 환경변수에 든 실제 토큰}
#----------------------------------------------------------------------
def http_settings(config:dict)->dict:
    section = mcp_settings(config)
    # 1) 주소 => 이름은 어디로 가는지 알 수 없어 IP 만 (localhost 는 됨)
    host = section["host"]
    if not _is_inside_host(host):
        raise McpRefused(f'[mcp_server].host 는 127.0.0.1 이나 이 컴퓨터의 사내 IP 여야 함 (공인 주소 · 0.0.0.0 · 이름은 안 됨):{host!r}')
    # 2) 포트
    port = section["port"]
    if type(port) is not int or not 1 <= port <= 65535:
        raise McpRefused(f'[mcp_server].port 는 1 ~ 65535 의 정수여야 함:{port!r}')
    # 3) 토큰 => 오류 글에 값을 보이지 않음
    token_ref = section["token"]
    if not isinstance(token_ref, str) or not token_ref.startswith(ENV_PREFIX):
        raise McpRefused('[mcp_server].token 은 파일에 바로 적지 않고 "env:환경변수이름" 으로 적어야 함')
    env_name = token_ref[len(ENV_PREFIX):]
    token = os.environ.get(env_name, "")
    if token == "":
        raise McpRefused(f'MCP 토큰이 없습니다. 환경변수 {env_name} 에 넣고 다시 켜세요')
    if TOKEN_SHAPE.fullmatch(token) is None:
        raise McpRefused(f'환경변수 {env_name} 의 토큰은 영문 · 숫자로 24자 이상이어야 함')
    return {"host": host, "port": port, "token": token}


# 이 컴퓨터(loopback)나 사설망 주소 하나인지 => 0.0.0.0 · :: 은 모든 주소를 여는 것이라 뺌
def _is_inside_host(host)->bool:
    if not isinstance(host, str):
        return False
    if host == "localhost":
        return True
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return False
    if address.is_unspecified:
        return False
    return address.is_loopback or address.is_private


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
    addresses = [("임베딩", "embed", config["embed"]["url"]), ("리랭커", "rerank", config["rerank"]["url"])]
    media = media_settings(config)                         # [bong][2026-12-24] 도면 · 사진 그림을 보내는 곳 (UI-001 2단계)
    if media is not None:
        addresses.append(("도면 · 사진 임베딩", "store.uni.media", media["url"]))
    av = av_settings(config)                               # [bong][2026-12-24] 녹음 소리를 보내는 곳 (UI-001 3단계)
    if av is not None:
        addresses.append(("받아쓰기", "store.uni.media.av", av["stt_url"]))
    for name, key, url in addresses:
        if not is_internal_address(url=url, internal_hosts=mpower.get("internal_hosts", [])):
            raise McpRefused(f'{name} 서버([{key}])가 이 컴퓨터나 사내에 있지 않아 시작하지 않습니다 (검색어 · 문서 글이 밖으로 나갑니다). '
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
