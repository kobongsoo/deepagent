#----------------------------------------------------------------------
# 모델에 넘기기 전에 화면 손보기 — 비밀번호 칸 가리기 · 막힌 화면 알아보기 (FR-003, US2-3)
#----------------------------------------------------------------------
from PIL import Image, ImageDraw

from .types import ScreenElement

__all__ = ["mask_secrets", "is_blocked"]

BLACK_LEVEL = 8                     # 가장 밝은 점이 이보다 어두우면 까만 화면
MASK_MARGIN = 2                     # 테두리에 걸친 글자까지 가리게


# 비밀번호 칸을 까맣게 칠한 새 그림
def mask_secrets(image:Image.Image, elements:list[ScreenElement])->Image.Image:
    masked = image.convert("RGB")                       # RGB 여도 새 그림이 아닐 수 있어 아래에서 복사
    masked = masked.copy()
    draw = ImageDraw.Draw(masked)
    for element in elements:
        if element.is_secret:
            left, top, right, bottom = element.box
            draw.rectangle((left - MASK_MARGIN, top - MASK_MARGIN, right + MASK_MARGIN, bottom + MASK_MARGIN), fill="black")
    return masked


#----------------------------------------------------------------------
# 화면 보호 프로그램 등이 막아 온통 까맣거나 한 색으로 찍혔는지
# => 제목 줄만 보이고 속이 까만 경우도 있어, 위 15% 를 뺀 속을 본다
#----------------------------------------------------------------------
def is_blocked(image:Image.Image)->bool:
    inner_top = round(image.height * 0.15)
    inner = image.convert("L").crop((round(image.width * 0.03), inner_top, round(image.width * 0.97), round(image.height * 0.97)))
    darkest, brightest = inner.getextrema()
    return brightest <= BLACK_LEVEL or darkest == brightest
