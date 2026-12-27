#----------------------------------------------------------------------
# 자동 접속을 금지한 곳 (DA-028 FR-002) — 기본은 시작하지 않는다
# - [bong][2026-12-27] 사용자가 위험을 알고 설정 [web_form].risk_accepted_sites 에 직접 적은 곳만 열린다. 레시피로는 풀 수 없다
# - 막지 않으면 사용자가 모르고 약관을 어겨 본인 계정이 제한될 수 있다
# - 여기에 없다고 허락한 곳이라는 뜻은 아니다. 쓰기 전에 그 사이트의 약관을 사람이 확인해야 한다
#----------------------------------------------------------------------

__all__ = ["forbidden_reason"]

# 사이트 이름 → 까닭 (출처: 2026-12 언론 보도, specs/DA-028-shopping-recipe/spec.md)
FORBIDDEN_SITES = {
    "coupang.com": "쿠팡은 2026-12-04부터 승인받지 않은 자동화 프로그램의 접속을 금지합니다. 화면을 캡처해 웹 화면의 [비교] 탭에 넣고, 담기는 직접 해 주세요",
}


# -in : site = 'www.coupang.com' (포트가 붙어 있어도 됨)  -out: 까닭 ('' 이면 목록에 없음)
def forbidden_reason(site:str)->str:
    host = site.lower().partition(":")[0].rstrip(".")
    for name, reason in FORBIDDEN_SITES.items():
        if host == name or host.endswith("." + name):
            return reason
    return ""
