#----------------------------------------------------------------------
# 예약 조사 보고 설정 · 부품 만들기 (DA-051) — [research]
# - 기본은 꺼짐. 켜기 전에는 밖으로 접속하지 않는다 (FR-021)
# - 검색 열쇠는 설정 파일에 적지 않고 운영체제 보관함에 둔다
# - 연습 화면에서는 이 컴퓨터 안의 가짜 사이트로만 간다. [실제 인터넷으로]를 켰을 때만 밖으로 나감
#--------------------------------------------------------------------------------
# 호출 예시
# settings = research_settings(config)
# parts = make_parts(config)             # ResearchParts(store, fetcher, search, llm)
#--------------------------------------------------------------------------------
import os
from dataclasses import dataclass
from datetime import datetime

from da_core import ConfigError
from da_mail import Vault
from da_research import RANGES, PageFetcher, ResearchLlm, SeenStore, WebSearch, make_search, site_host

from .care_flags import is_practice
from .mpower_setup import is_internal_address

__all__ = ["ResearchParts", "audio_reason", "drop_search_key", "has_search_key", "is_real_web", "make_parts", "research_now", "research_settings", "research_store", "save_search_key",
           "search_state"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
DEFAULTS = {"enabled": False, "file": "~/.deepagent/research.sqlite", "output_dir": "", "late_until": "12:00", "timeout_sec": 900, "max_items": 400, "seen_days": 90,
            "search": "", "search_url": "", "monthly_searches": 300, "allowed_ranges": RANGES, "sites": [], "practice_port": 0}
LIMITS = {"timeout_sec": (60, 3600), "max_items": (10, 2000), "seen_days": (1, 365), "monthly_searches": (0, 100000), "practice_port": (0, 65535)}
KEY_NAME = "research_search"                    # 보관함에 넣을 이름
REAL_WEB_MEMO = "practice.real_web"             # 연습 화면의 [실제 인터넷으로]
PRACTICE_GAP_SEC = 0.1                          # 가짜 사이트는 기다려 줄 까닭이 없음


#----------------------------------------------------------------------
# 설정 읽고 검사 => 틀리면 ConfigError -out: {'enabled', 'file', …} (빠진 값은 기본값)
#----------------------------------------------------------------------
def research_settings(config:dict)->dict:
    from da_care import parse_clock

    given = config.get("research", {})
    if not isinstance(given, dict):
        raise ConfigError("[research] 는 절이어야 함")
    settings = {**DEFAULTS, **{key: value for key, value in given.items() if key in DEFAULTS}}
    for key, default in DEFAULTS.items():
        value = settings[key]
        if type(value) is not type(default):
            raise ConfigError(f'[research].{key}: {({bool: "true · false", int: "정수", str: "글", list: "목록"})[type(default)]} 이어야 합니다')
        low, high = LIMITS.get(key, (value, value))
        if not low <= value <= high:
            raise ConfigError(f'[research].{key}: {low} ~ {high} 이어야 합니다')
    if settings["search"] not in ["", "brave", "searxng"]:
        raise ConfigError('[research].search 는 "" · "brave" · "searxng" 가운데 하나입니다')
    if settings["search"] == "searxng" and not settings["search_url"].startswith(("http://", "https://")):
        raise ConfigError('[research].search = "searxng" 이면 search_url 에 그 서버 주소를 적어야 합니다')
    if len(settings["allowed_ranges"]) == 0 or any(one not in RANGES for one in settings["allowed_ranges"]):
        raise ConfigError(f'[research].allowed_ranges 는 {" · ".join(RANGES)} 가운데에서 고릅니다')
    if any(not isinstance(site, str) or site == "" for site in settings["sites"]):
        raise ConfigError("[research].sites 는 사이트 주소의 목록이어야 합니다")
    try:
        parse_clock(settings["late_until"])
    except ValueError as e:
        raise ConfigError(f'[research].late_until: {e}') from None
    settings["file"] = os.path.abspath(os.path.expanduser(settings["file"]))
    return settings


def research_store(config:dict)->SeenStore:
    return SeenStore(research_settings(config)["file"])


# 지금 시각 => 연습 화면에서는 챙김의 시계를 따름
def research_now(config:dict)->datetime:
    if is_practice(config):
        from .care_setup import care_now, care_store
        return care_now(config, care_store(config))
    return datetime.now().astimezone()


#######################################################################################################
# 검색 서비스의 열쇠 · 상태
#######################################################################################################
def _read_key(vault:Vault | None=None)->str:
    saved = (vault if vault is not None else Vault()).get(KEY_NAME)
    return "" if saved is None else str(saved.get("key", ""))


def has_search_key(vault:Vault | None=None)->bool:
    return _read_key(vault) != ""


# -in : key = 사용자가 직접 넣은 열쇠 (모양이 이상하면 ValueError). 되돌리거나 적어 두지 않음
def save_search_key(key:str, vault:Vault | None=None):
    clean = key.strip()
    if not 8 <= len(clean) <= 300 or not clean.isascii() or not clean.isprintable() or " " in clean:
        raise ValueError("열쇠 모양이 아닙니다. 검색 서비스에서 받은 것을 그대로 넣어 주세요")
    (vault if vault is not None else Vault()).put(KEY_NAME, {"key": clean})


def drop_search_key(vault:Vault | None=None):
    (vault if vault is not None else Vault()).drop(KEY_NAME)


# 연습 화면에서 진짜 인터넷으로 나가게 켰는지
def is_real_web(config:dict)->bool:
    if not is_practice(config):
        return True
    from .care_setup import care_store
    return care_store(config).memo(REAL_WEB_MEMO, False)


# 지금 쓰일 검색 서비스 이름 => 연습에서 진짜 인터넷을 켰으면 가짜 검색 대신 Brave
def _search_kind(config:dict)->str:
    kind = research_settings(config)["search"]
    return "brave" if is_practice(config) and is_real_web(config) else kind


#----------------------------------------------------------------------
# 검색을 쓸 수 있는지 -out: {'kind': 'brave', 'reason': '' | 못 쓰는 까닭}
#----------------------------------------------------------------------
def search_state(config:dict, vault:Vault | None=None)->dict:
    kind = _search_kind(config)
    reason = ""
    if kind == "":
        reason = "검색 서비스를 정하지 않아 웹 전체에서는 찾지 못합니다. 볼 사이트를 더하면 그곳의 새 글로 만듭니다"
    elif kind == "brave" and not has_search_key(vault):
        reason = "검색 서비스의 열쇠가 없어 웹 전체에서는 찾지 못합니다. 볼 사이트를 더하면 그곳의 새 글로 만듭니다"
    return {"kind": kind, "reason": reason}


# 음성을 못 만드는 까닭 ('' = 만들 수 있음)
def audio_reason(config:dict)->str:
    tools = config.get("tools", {})
    off_reason = tools.get("audio", {}).get("off_reason", "")
    if off_reason != "":
        return off_reason
    return "" if "audio" in tools.get("enabled", []) else "음성 도구가 꺼져 있음"


#######################################################################################################
# 조사에 쓰는 것들
#######################################################################################################
@dataclass
class ResearchParts:
    store:SeenStore
    fetcher:PageFetcher
    search:WebSearch | None
    llm:ResearchLlm


def make_fetcher(config:dict)->PageFetcher:
    if is_practice(config) and not is_real_web(config):
        return PageFetcher(practice_port=research_settings(config)["practice_port"], is_practice_only=True, default_gap_sec=PRACTICE_GAP_SEC)
    return PageFetcher()


def make_parts(config:dict, vault:Vault | None=None)->ResearchParts:
    settings = research_settings(config)
    llm = config["llm"]
    # 찾는 말과 읽은 글이 정하지 않은 곳으로 나가지 않게 (FR-008)
    if not is_internal_address(url=llm["base_url"], internal_hosts=config.get("mpower", {}).get("internal_hosts", [])):
        raise ConfigError("생성 모델이 이 컴퓨터나 사내에 있지 않아 조사 보고를 하지 않습니다. 사내 서버면 [mpower].internal_hosts 에 이름을 적으세요")
    store = SeenStore(settings["file"])
    fetcher = make_fetcher(config)
    search = make_search(kind=_search_kind(config), fetcher=fetcher, store=store, monthly_limit=settings["monthly_searches"], read_key=lambda: _read_key(vault), url=settings["search_url"])
    return ResearchParts(store=store, fetcher=fetcher, search=search, llm=ResearchLlm(base_url=llm["base_url"], model=llm["model"], api_key=str(llm.get("api_key", "") or "")))


# 사이트 주소의 서버 이름이 관리자 목록에 있는지 볼 때 씀
def is_site_allowed(config:dict, site:str)->bool:
    allowed = research_settings(config)["sites"]
    hosts = [site_host(one) or one for one in allowed]
    return len(allowed) == 0 or site in allowed or any(site_host(site) == host or site_host(site).endswith("." + host) for host in hosts)
