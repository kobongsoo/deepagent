#----------------------------------------------------------------------
# 받은 그림 검사 (FR-001 · 002) — 메모리에서만 다룬다
#----------------------------------------------------------------------
import io

from PIL import Image, ImageOps                          # pip install pillow==13.0.0

from .types import CompareError

__all__ = ["MAX_IMAGE_BYTES", "open_image"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
MAX_IMAGE_BYTES = 10 * 1024 * 1024
FORMATS = ("PNG", "JPEG", "WEBP")
MAX_OPEN_PIXELS = 80_000_000           # 이보다 크면 열지 않음 (작은 파일이 메모리를 다 쓰게 하는 것을 막음)
MAX_SEND_PIXELS = 9_000_000             # 모델에 보낼 크기 (0단계에서 재 본 가장 큰 그림이 약 870만 점)
MIN_SIDE = 100


#----------------------------------------------------------------------
# 파일 내용 → 모델에 보낼 그림
# -in : data = 파일 내용 (이름이나 확장자는 믿지 않고 내용으로 봄)
# -out: Image (RGB). 그림이 아니거나 너무 크면 CompareError
#----------------------------------------------------------------------
def open_image(data:bytes)->Image.Image:
    if len(data) > MAX_IMAGE_BYTES:
        raise CompareError(f'그림 한 장은 {MAX_IMAGE_BYTES // 1024 // 1024}MB 까지입니다')
    try:
        image = Image.open(io.BytesIO(data), formats=FORMATS)
        width, height = image.size                       # 여기까지는 머리만 읽음
        if width * height > MAX_OPEN_PIXELS:
            raise CompareError("그림이 너무 큽니다. 화면을 나누어 캡처해 주세요")
        if min(width, height) < MIN_SIDE:
            raise CompareError("그림이 너무 작습니다")
        image.load()
        image = ImageOps.exif_transpose(image)           # 휴대전화 사진의 돌아간 방향 맞추기
    except CompareError:
        raise
    except Exception:                                    # 깨진 파일은 라이브러리마다 다른 오류를 냄
        raise CompareError("읽을 수 있는 그림이 아닙니다 (PNG · JPG · WebP)")

    # 투명한 곳은 흰색으로 => 그대로 바꾸면 까맣게 되어 글자가 안 보임
    if image.mode in ("RGBA", "LA", "P"):
        image = image.convert("RGBA")
        white = Image.new("RGBA", image.size, "white")
        image = Image.alpha_composite(white, image)
    image = image.convert("RGB")

    pixels = image.width * image.height
    if pixels > MAX_SEND_PIXELS:
        ratio = (MAX_SEND_PIXELS / pixels) ** 0.5
        image = image.resize((round(image.width * ratio), round(image.height * ratio)), Image.LANCZOS)
    return image
