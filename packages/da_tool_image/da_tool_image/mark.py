#----------------------------------------------------------------------
# AI 가 만든 그림이라는 표시 (DA-045 FR-009 · FR-010)
# - 세 가지 : 파일 이름 끝의 '_AI생성', 파일 정보, 그림 구석의 작은 글씨
# - 그림을 새로 저장하면서 딸려 온 파일 정보를 모두 버린다 => 설명 글에 회사 내용이 들어 있을 수 있음
#----------------------------------------------------------------------
import io
import os
import re

from PIL import Image, ImageDraw, ImageFont, PngImagePlugin

__all__ = ["AI_NAME_TAIL", "MARK_TEXT", "add_name_mark", "mark_picture", "next_free_name"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
AI_NAME_TAIL = "_AI생성"
MARK_TEXT = "AI 생성"
OLD_NUMBER = re.compile(r"_\d{1,2}$")         # '표지_2' 의 '_2' => 번호가 '_2_2' 로 늘어 붙지 않게 ('보고서_2027' 은 그대로)
INFO_TEXT = "AI 생성 이미지 (AI-generated image)"
PNG_EXTENSION = ".png"
FONT_PATHS = ["/System/Library/Fonts/AppleSDGothicNeo.ttc", "/System/Library/Fonts/Supplemental/AppleGothic.ttf"]    # 맥에 들어 있는 한글 글꼴
FALLBACK_TEXT = "AI"                    # 한글 글꼴이 없을 때 => 네모로 깨져 보이지 않게 영문으로
MARK_RATIO = 0.026                      # 글씨 높이 = 짧은 변의 2.6%
MIN_MARK_SIZE = 14                      # 글씨 최소 크기(픽셀)


#----------------------------------------------------------------------
# 파일 이름 끝에 표시 붙이기 => 이미 붙어 있으면 한 번만
# -in : name = '보안교육 표지.png' | '보안교육 표지' -out: '보안교육 표지_AI생성.png'
#----------------------------------------------------------------------
def add_name_mark(name:str)->str:
    stem = name.strip()
    if stem.lower().endswith(PNG_EXTENSION):
        stem = stem[:-len(PNG_EXTENSION)].rstrip()
    if stem == "":                                  # 이름이 비었으면 그대로 => 이름 검사가 까닭을 알림
        return ""
    if not stem.endswith(AI_NAME_TAIL):
        stem += AI_NAME_TAIL
    return stem + PNG_EXTENSION


#----------------------------------------------------------------------
# 폴더에 아직 없는 이름 => 같은 이름이 있을 때 모델이 번호를 어림하다 포기한 일이 있어 프로그램이 정함 (2027-01-01)
# -in : folder = 그림 폴더, name = '표지_AI생성.png' -out: '표지_2' (그것도 있으면 '표지_3')
#----------------------------------------------------------------------
def next_free_name(folder:str, name:str)->str:
    stem = os.path.splitext(name)[0].removesuffix(AI_NAME_TAIL)
    base = OLD_NUMBER.sub("", stem) or "그림"
    number = 2
    while os.path.lexists(os.path.join(folder, add_name_mark(f'{base}_{number}'))):
        number += 1
    return f'{base}_{number}'


# 글꼴 고르기 -out: (글꼴, 쓸 글)
def _pick_font(size:int)->tuple:
    for path in FONT_PATHS:
        if os.path.isfile(path):
            return ImageFont.truetype(path, size), MARK_TEXT
    return ImageFont.load_default(size), FALLBACK_TEXT


# 오른쪽 아래 구석에 작은 글씨 => 밝은 그림 · 어두운 그림 모두에서 보이게 반투명 검은 바탕에 흰 글씨
def _draw_visible_mark(picture:Image.Image)->Image.Image:
    size = max(round(min(picture.size) * MARK_RATIO), MIN_MARK_SIZE)
    font, text = _pick_font(size)
    layer = Image.new("RGBA", picture.size, (0, 0, 0, 0))
    pen = ImageDraw.Draw(layer)
    left, top, right, bottom = pen.textbbox((0, 0), text, font=font)
    padding = size // 2
    box_width = right - left + padding * 2
    box_height = bottom - top + padding
    x = picture.width - box_width - padding
    y = picture.height - box_height - padding
    pen.rounded_rectangle((x, y, x + box_width, y + box_height), radius=padding, fill=(0, 0, 0, 120))
    pen.text((x + padding - left, y + padding // 2 - top), text, font=font, fill=(255, 255, 255, 235))
    return Image.alpha_composite(picture.convert("RGBA"), layer)


#----------------------------------------------------------------------
# 그린 그림 → 저장할 PNG 내용
# -in : path = 임시 폴더의 PNG, visible_mark = 구석에 작은 글씨를 넣을지
# -out: (data:bytes, size:tuple = (가로, 세로))
#----------------------------------------------------------------------
def mark_picture(path:str, visible_mark:bool)->tuple[bytes, tuple]:
    with Image.open(path) as opened:
        opened.load()
        # 1) 픽셀만 새 그림으로 옮김 => 딸려 온 파일 정보는 따라오지 않음
        picture = Image.new("RGB", opened.size)
        picture.paste(opened.convert("RGB"))
    # 2) 보이는 표시
    if visible_mark:
        picture = _draw_visible_mark(picture).convert("RGB")
    # 3) 파일 정보에는 AI 가 만들었다는 것만
    info = PngImagePlugin.PngInfo()
    info.add_itxt("Comment", INFO_TEXT)
    info.add_text("Software", "deepagent")
    buffer = io.BytesIO()
    picture.save(buffer, format="PNG", pnginfo=info)
    return buffer.getvalue(), picture.size
