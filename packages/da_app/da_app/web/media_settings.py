#----------------------------------------------------------------------
# 웹 화면 [찾기] · [색인] 탭의 설정 [web.search] 읽기 (DA-024)
# - 기본은 꺼짐. [store].backend 가 "uni" 일 때만 쓸 수 있음
#----------------------------------------------------------------------

#--------------------------------------------------------------------------------
# 호출 예시
# settings = search_settings(config)
# settings['index_roots']   # ['/Users/me/자료']  (진짜 경로)
#--------------------------------------------------------------------------------
import ipaddress
import os
import re

from da_core import ConfigError, canonical_path

__all__ = ["search_settings"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
SECTION = "web.search"
DEFAULTS = {"enabled": False, "index_roots": [], "folder_picker": False, "upload_dir": "", "upload_max_mb": 2048, "upload_total_mb": 20480,
            "url_hosts": [], "url_private_nets": [], "url_max_mb": 2048, "url_timeout_sec": 1800}
MB = 1024 * 1024
HOST_PATTERN = re.compile(r"[a-z0-9]([a-z0-9.-]*[a-z0-9])?(:[0-9]{1,5})?")      # 이름 또는 '이름:포트' (포트를 안 적으면 80 · 443 만)


#----------------------------------------------------------------------
# [web.search] 절 읽기
# -in : config = load_config 결과
# -out: settings:dict = DEFAULTS 와 같은 칸. 크기는 바이트(upload_max · upload_total · url_max)로 바꿔 더함 (잘못된 값이면 ConfigError)
#----------------------------------------------------------------------
def search_settings(config:dict)->dict:
    section = config.get("web", {}).get("search", {})
    settings:dict = {}
    for key, default in DEFAULTS.items():
        settings[key] = section.get(key, default)

    # 1) 값의 종류
    if not isinstance(settings["enabled"], bool):
        raise ConfigError(f'[{SECTION}].enabled 는 true · false 여야 합니다 (지금 값: {settings["enabled"]})')
    if not isinstance(settings["folder_picker"], bool):         # [bong][2026-12-29] FR-023
        raise ConfigError(f'[{SECTION}].folder_picker 는 true · false 여야 합니다 (지금 값: {settings["folder_picker"]})')
    for key in ["index_roots", "url_hosts", "url_private_nets"]:
        value = settings[key]
        if not isinstance(value, list) or not all(isinstance(item, str) and item.strip() != "" for item in value):
            raise ConfigError(f'[{SECTION}].{key} 는 글 목록이어야 합니다 (지금 값: {value})')
    for key in ["upload_max_mb", "upload_total_mb", "url_max_mb", "url_timeout_sec"]:
        value = settings[key]
        is_good = isinstance(value, (int, float)) and not isinstance(value, bool) and value > 0
        if not is_good:
            raise ConfigError(f'[{SECTION}].{key} 는 0 보다 큰 수여야 합니다 (지금 값: {value})')

    # 2) 폴더 => 바로가기를 풀어 낸 진짜 경로로. 없는 폴더는 빼지 않고 화면에 '없음' 으로 보임
    roots:list = []
    for root in settings["index_roots"]:
        expanded = os.path.expanduser(root.strip())
        if not os.path.isabs(expanded):
            raise ConfigError(f'[{SECTION}].index_roots 는 절대경로나 ~ 로 적어야 합니다 (지금 값: {root})')
        roots.append(canonical_path(expanded))
    settings["index_roots"] = roots

    # 3) 주소로 받을 서버 이름은 소문자로, 사내 주소 대역은 읽을 수 있는 모양인지
    settings["url_hosts"] = [host.strip().lower() for host in settings["url_hosts"]]
    for host in settings["url_hosts"]:
        if HOST_PATTERN.fullmatch(host) is None:
            raise ConfigError(f'[{SECTION}].url_hosts 에는 서버 이름만 적어야 합니다 (예: files.example.com · files.example.com:8443, 지금 값: {host})')
    networks:list = []
    for net in settings["url_private_nets"]:
        try:
            networks.append(ipaddress.ip_network(net.strip()))
        except ValueError:
            raise ConfigError(f'[{SECTION}].url_private_nets 는 "192.168.10.0/24" 모양이어야 합니다 (지금 값: {net})')
    settings["url_private_nets"] = networks

    # 4) 켰으면 올린 파일을 둘 폴더가 있어야 함
    if settings["enabled"] and settings["upload_dir"] == "":
        raise ConfigError(f'설정 값 없음:[{SECTION}].upload_dir')
    if settings["upload_dir"] != "":
        settings["upload_dir"] = canonical_path(settings["upload_dir"])
    settings["upload_max"] = int(settings["upload_max_mb"] * MB)
    settings["upload_total"] = int(settings["upload_total_mb"] * MB)
    settings["url_max"] = int(settings["url_max_mb"] * MB)
    return settings
