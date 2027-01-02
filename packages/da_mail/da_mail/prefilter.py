#----------------------------------------------------------------------
# 모델에 보내기 전에 거르기 (DA-050 FR-008) — 광고함 · 스팸함 · 대량 발송 · 자동으로 보낸 메일 · 내가 보낸 메일
# - 애매한 것은 거르지 않고 모델에 보낸다 (주소가 noreply 라는 것만으로는 거르지 않음 : 결재 요청이 그런 주소로 오기도 함)
#----------------------------------------------------------------------
from .types import Mail

__all__ = ["skip_reason"]

SKIP_LABELS = {"SPAM": "스팸함", "TRASH": "휴지통", "CATEGORY_PROMOTIONS": "광고함", "CATEGORY_SOCIAL": "소셜", "DRAFT": "임시 저장", "SENT": "내가 보낸 메일"}


#----------------------------------------------------------------------
# -in : mail = Mail, my_address = 연결한 주소 ('' = 모름)
# -option : is_always = 사용자가 '늘 알림' 으로 정한 사람 => 대량 발송 · 자동 · 광고함은 거르지 않음 (스팸함 · 휴지통은 그대로, FR-028)
# -out: 거르는 까닭 ('' = 모델에 물어볼 것)
#----------------------------------------------------------------------
def skip_reason(mail:Mail, my_address:str="", is_always:bool=False)->str:
    # [bong][2027-01-02] 같은 회사 사람이 보낸 것은 단체 메일 표시가 있어도 모델에 물어봄 => 전체 메일이 광고처럼 걸러지지 않게 (FR-034)
    is_kept = is_always or mail.is_colleague
    for label, reason in SKIP_LABELS.items():
        if label in mail.labels and not (is_kept and label.startswith("CATEGORY_")):
            return reason
    if my_address != "" and mail.sender_address == my_address.lower():
        return "내가 보낸 메일"
    if is_always:
        return ""
    if mail.is_bulk and not is_kept:
        return "대량 발송"
    if mail.is_automatic:
        return "자동 알림"
    return ""
