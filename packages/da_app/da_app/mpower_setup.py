#----------------------------------------------------------------------
# 문서중앙화 연결 준비 — 연결하기 전에 확인할 것들 (DA-005)
# - 생성 모델이 이 컴퓨터 · 사내에 있는지 (밖이면 문서 글이 회사 밖으로 나감)
# - 문서 글을 저장해도 되는 컴퓨터인지 (DA-006 FR-016 · 019)
#----------------------------------------------------------------------
import asyncio
import ipaddress
from urllib.parse import urlsplit

from da_adapters import is_disk_encrypted, is_local_mongo, opens_without_login
from da_core import MpowerError

from .policy import locked_mark

__all__ = ["is_internal_address", "check_text_stays_inside", "index_mongo_uri", "check_index_addresses", "check_index_ready"]


#----------------------------------------------------------------------
# 이 컴퓨터나 사내에 있는 주소인지
# => 이름으로 된 주소는 설정에 적은 것만 사내로 본다 (이름만 보고는 어디로 가는지 알 수 없음)
# -in : url = 'http://127.0.0.1:8085/v1', internal_hosts = ['llm.company.local']
#----------------------------------------------------------------------
def is_internal_address(url:str, internal_hosts:list[str])->bool:
    host = urlsplit(url).hostname
    if host is None:
        return False
    if host == "localhost" or host in [name.lower() for name in internal_hosts]:
        return True
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return False                                    # IP 가 아닌 이름
    return address.is_loopback or address.is_private


#----------------------------------------------------------------------
# 문서 글이 밖으로 나가지 않는 설정인지 (나가면 MpowerError)
# -in : config = 전체 설정
#----------------------------------------------------------------------
def check_text_stays_inside(config:dict):
    mpower = config.get("mpower", {})
    if mpower.get("allow_external_llm", False):
        return
    if not is_internal_address(url=config["llm"]["base_url"], internal_hosts=mpower.get("internal_hosts", [])):
        mark = locked_mark(config=config, full_key="mpower.allow_external_llm")       # [bong][2026-12-23] DA-014
        if mark != "":                                  # 잠겼으면 켜라고 안내하지 않음
            raise MpowerError("refused", f'생성 모델이 이 컴퓨터나 사내에 있지 않아 연결하지 않습니다 (읽은 문서 글이 밖으로 나갑니다){mark}')
        raise MpowerError("refused", "생성 모델이 이 컴퓨터나 사내에 있지 않아 연결하지 않습니다 (읽은 문서 글이 밖으로 나갑니다). "
                          "사내 서버면 [mpower].internal_hosts 에 이름을 적고, 밖으로 보내도 되면 allow_external_llm = true")
    if config.get("trace", {}).get("allow_external", False):
        raise MpowerError("refused", "외부 추적([trace].allow_external)이 켜져 있어 연결하지 않습니다 (읽은 문서 글이 밖으로 나갑니다)"
                          + locked_mark(config=config, full_key="trace.allow_external"))


# [bong][2026-12-19] 문서중앙화 색인을 둘 DB 의 주소
def index_mongo_uri(config:dict)->str:
    uri = config.get("mpower", {}).get("index_mongo_uri", "")
    return uri if uri != "" else config["mongo"]["uri"]


# [bong][2026-12-19] 임베딩 · 리랭커가 회사 안에 있는지 => 색인할 때도, 색인에서 찾을 때도 본다 (FR-016)
def check_index_addresses(config:dict):
    for name, section in [("임베딩", "embed"), ("리랭커", "rerank")]:
        if not is_internal_address(url=config[section]["url"], internal_hosts=config.get("mpower", {}).get("internal_hosts", [])):
            raise MpowerError("refused", f'{name} 서버가 이 컴퓨터나 사내에 있지 않아 문서중앙화 색인을 쓰지 않습니다 (문서 글이 밖으로 나갑니다). '
                              f'사내 서버면 [mpower].internal_hosts 에 이름을 적으세요')


#----------------------------------------------------------------------
# [bong][2026-12-19] 문서 글을 이 컴퓨터에 저장해도 되는지 (DA-006 FR-016 · 019). 안 되면 MpowerError
# => 파일 목록을 받기 전에 본다. 하나라도 확인하지 못하면 색인하지 않는다
# => allow_external_llm 은 여기서 보지 않는다. 질문 하나가 아니라 폴더의 글 전체가 나가는 일이라서
#----------------------------------------------------------------------
async def check_index_ready(config:dict):
    mpower = config.get("mpower", {})

    # 1) 글을 보낼 곳이 회사 안인지
    check_index_addresses(config)

    # 2) DB 가 이 컴퓨터에 있고, 로그인해야 열리는지
    uri = index_mongo_uri(config)
    if not is_local_mongo(uri):
        raise MpowerError("refused", "색인을 둘 DB 가 이 컴퓨터에 있지 않아 색인하지 않습니다 ([mpower].index_mongo_uri)")
    if await opens_without_login(uri):
        raise MpowerError("refused", "색인을 둘 MongoDB 가 로그인 없이 열려 색인하지 않습니다. 로그인해야 열리는 MongoDB 를 쓰고 "
                          "그 주소를 [mpower].index_mongo_uri 에 적으세요 (비밀번호는 \"env:이름\" 으로)")

    # 3) 디스크가 암호화돼 있는지
    disk_path = mpower.get("index_disk", "~")
    is_encrypted = await asyncio.to_thread(is_disk_encrypted, disk_path)
    if is_encrypted is not True:
        reason = "암호화되어 있지 않아" if is_encrypted is False else "암호화되어 있는지 알 수 없어"
        raise MpowerError("refused", f'디스크가 {reason} 색인하지 않습니다 ({disk_path}). FileVault 나 BitLocker 를 켜세요')
