#----------------------------------------------------------------------
# 되돌리기 어려운 단추 가리기 (FR-012) — 모델의 말과 낱말 목록 가운데 하나라도 해당하면 조심
#----------------------------------------------------------------------
from .types import ScreenElement

__all__ = ["DEFAULT_CAUTION_WORDS", "is_caution"]

DEFAULT_CAUTION_WORDS = ("신청", "상신", "결재", "승인", "반려", "제출", "전송", "보내기", "발송", "삭제", "지우기", "없애기", "폐기", "초기화", "결제",
                         "이체", "송금", "확정", "마감", "종료", "탈퇴", "해지", "취소", "넘기기", "이관", "합치기", "로그아웃",
                         "delete", "remove", "send", "submit", "pay", "transfer")
# 화면을 옮기기만 하는 것 => '결재함' · '휴가 신청' 메뉴마다 경고하면 정작 중요한 경고를 안 보게 됨
MOVE_ROLES = ("메뉴", "탭", "목록", "링크", "입력칸", "비밀번호 칸", "고르기 칸", "체크 상자", "고르기 단추")
HARMLESS_NAMES = ("취소", "cancel")                     # 대화창을 닫는 단추. '예약 취소' 는 여기 들지 않음


# -in : model_says = 모델이 답한 caution, words = [guide].caution_words
def is_caution(element:ScreenElement, model_says:bool, words:tuple)->bool:
    if model_says:
        return True
    name = element.name.strip().lower()
    if element.role in MOVE_ROLES or name in HARMLESS_NAMES:
        return False
    return any(word.lower() in name for word in words)
