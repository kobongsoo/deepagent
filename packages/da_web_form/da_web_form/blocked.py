#----------------------------------------------------------------------
# 누르면 안 되는 이름 (DA-026 FR-016) — 레시피를 읽을 때와 누르기 바로 앞에서 두 번 본다
# - 단추 · 링크 · 메뉴를 가리지 않는다. 설정이나 레시피로 줄일 수 없다
#----------------------------------------------------------------------
import re
import unicodedata

__all__ = ["is_blocked_name"]

# 이 말이 들어 있으면 막음
BLOCKED_PARTS = ("결재요청", "상신", "재기안", "삭제", "회수",
                 "구매하기", "바로구매", "즉시구매", "주문하기", "결제", "buynow", "checkout", "placeorder")      # [bong][2026-12-25] 돈이 나가는 단추 (DA-028 FR-009)
# 이름이 이것과 똑같으면 막음 ('전자결재' · '기안문작성' 같은 메뉴는 지나가야 하므로)
BLOCKED_NAMES = ("기안", "결재", "승인", "반려", "제출", "신청", "확인", "저장", "임시저장", "보내기", "submit", "delete", "send", "save", "ok")


# '결재 요청' → True, '전자결재' → False
def is_blocked_name(name:str)->bool:
    # 전각 글자 · 빈칸 · 보이지 않는 글자를 끼워 비켜 가지 않게 글자와 숫자만 남김
    letters = re.sub(r"[\W_]+", "", unicodedata.normalize("NFKC", name)).lower()
    if letters in BLOCKED_NAMES:
        return True
    return any(part in letters for part in BLOCKED_PARTS)
