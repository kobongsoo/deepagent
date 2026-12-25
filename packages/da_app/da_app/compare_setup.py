#----------------------------------------------------------------------
# 상품 비교의 설정과 시작 조건 (DA-027)
# - 사람이 웹 화면의 [비교] 탭에서 시작할 때만 돈다. 예약 · MCP · 레시피 · 채팅의 도구 목록에는 없다 (FR-018)
#----------------------------------------------------------------------
from da_core import ConfigError

from .mpower_setup import is_internal_address
from .policy import locked_mark

__all__ = ["CompareRefused", "check_compare_allowed", "compare_settings"]


# 시작할 수 없음 (글은 그대로 보임)
class CompareRefused(Exception):
    pass


#----------------------------------------------------------------------
# [compare] 읽고 검사
# -out: dict = {'enabled', 'max_images', 'min_reviews', 'keep_minutes'} (틀리면 ConfigError)
#----------------------------------------------------------------------
def compare_settings(config:dict)->dict:
    section = config.get("compare", {})
    settings = {"enabled": section.get("enabled", False), "max_images": section.get("max_images", 5),
                "min_reviews": section.get("min_reviews", 10), "keep_minutes": section.get("keep_minutes", 30)}
    if not isinstance(settings["enabled"], bool):
        raise ConfigError("[compare].enabled 는 true 나 false")
    for key, lowest, highest in [("max_images", 1, 10), ("min_reviews", 1, 100_000), ("keep_minutes", 1, 240)]:
        value = settings[key]
        is_number = isinstance(value, int) and not isinstance(value, bool)
        if not is_number or value < lowest or value > highest:
            raise ConfigError(f'[compare].{key} 는 {lowest} ~ {highest} 사이 정수')
    return settings


#----------------------------------------------------------------------
# 시작해도 되는지 (안 되면 CompareRefused) => 그림을 받기 전에 부른다
#----------------------------------------------------------------------
def check_compare_allowed(config:dict):
    if not compare_settings(config)["enabled"]:
        mark = locked_mark(config=config, full_key="compare.enabled")
        if mark != "":                                  # 정책으로 잠겼으면 켜라고 안내하지 않음
            raise CompareRefused(f'상품 비교가 꺼져 있습니다{mark}')
        raise CompareRefused("상품 비교가 꺼져 있습니다. 쓰려면 config/config.local.toml 에 [compare] enabled = true 를 적으세요")
    # 캡처에 이름 · 주소가 함께 찍힐 수 있어, 밖으로 보내는 것을 푸는 설정은 두지 않는다 (FR-004)
    if not is_internal_address(url=config["llm"]["base_url"], internal_hosts=config.get("mpower", {}).get("internal_hosts", [])):
        raise CompareRefused("생성 모델이 이 컴퓨터나 사내에 있지 않아 쓸 수 없습니다 (캡처한 그림이 밖으로 나갑니다). 사내 서버면 [mpower].internal_hosts 에 이름을 적으세요")
