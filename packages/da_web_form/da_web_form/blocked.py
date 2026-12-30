#----------------------------------------------------------------------
# 누르면 안 되는 이름 (DA-026 FR-016) — 레시피를 읽을 때와 누르기 바로 앞에서 두 번 본다
# - 단추 · 링크 · 메뉴를 가리지 않는다. 설정이나 레시피로 줄일 수 없다
#----------------------------------------------------------------------
import re
import unicodedata

__all__ = ["is_blocked_name", "find_blocked_word"]

# 이 말이 들어 있으면 막음
BLOCKED_PARTS = ("결재요청", "상신", "재기안", "삭제", "회수",
                 "구매하기", "바로구매", "즉시구매", "주문하기", "결제", "buynow", "checkout", "placeorder")      # [bong][2026-12-25] 돈이 나가는 단추 (DA-028 FR-009)
# [bong][2026-12-30] 아이콘 단추의 title · aria-label · alt 에 적히는 말 (DA-038 FR-008). '전송함' 같은 메뉴도 함께 막힘 => 막는 쪽을 고름
BLOCKED_PARTS += ("전송", "발송", "송신", "휴지통", "remove")
BLOCKED_SYMBOLS = ("🗑",)
# 이름이 이것과 똑같으면 막음 ('전자결재' · '기안문작성' 같은 메뉴는 지나가야 하므로)
BLOCKED_NAMES = ("기안", "결재", "승인", "반려", "제출", "신청", "확인", "저장", "임시저장", "보내기", "submit", "delete", "send", "save", "ok")


#----------------------------------------------------------------------
# 누르면 안 되는 이름에 걸린 낱말 찾기 (DA-038)
# -in : name = '결재 요청'
# -option : extra_words = 설정 risky_words 로 더한 낱말 (들어 있으면 막음)
# -out: '결재요청' (걸린 목록의 낱말 그대로) | '' (걸리지 않음)
# => 전각 글자 · 빈칸 · 보이지 않는 글자를 끼워 비켜 가지 않게 글자와 숫자만 남겨 견줌
#----------------------------------------------------------------------
def _letters(text:str)->str:
    return re.sub(r"[\W_]+", "", unicodedata.normalize("NFKC", text)).lower()


def find_blocked_word(name:str, extra_words:tuple=())->str:
    letters = _letters(name)
    if letters in BLOCKED_NAMES:
        return letters
    for part in BLOCKED_PARTS:
        if part in letters:
            return part
    for symbol in BLOCKED_SYMBOLS:                      # 그림 글자는 위에서 지워지므로 원래 글에서 찾음
        if symbol in name:
            return symbol
    for word in extra_words:
        word_letters = _letters(word)
        is_found = word_letters in letters if word_letters != "" else word in name      # 그림 글자만 적은 낱말은 원래 글에서
        if is_found:
            return word
    return ""


# '결재 요청' → True, '전자결재' → False
def is_blocked_name(name:str, extra_words:tuple=())->bool:
    return find_blocked_word(name=name, extra_words=extra_words) != ""
