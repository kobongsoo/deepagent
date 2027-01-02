#----------------------------------------------------------------------
# 파워포인트 양식에서 색 뽑기 (DA-009 US13)
# - 회사 양식의 테마 색은 실제 모습과 다른 것이 많음 (빨간 양식인데 테마는 청록) => 표지 · 본문에 보이는 도형과 그림의 색을 넓이로 셈
# - 뽑은 색으로 기본 디자인의 색 이름(accent1 …)을 바꿔, 카드 · 차트 · 표가 양식과 한 벌로 보이게 함
#
# 호출 예시
# colors = make_palette(weights={'E60000': 0.2, '9E9282': 0.1})       # {'accent1': 'E60000', 'accent2': '9E9282', …}
# repaint(element, colors)                                            # 도형 안의 테마 색 이름 → 뽑은 색
#----------------------------------------------------------------------
import colorsys
import io

from lxml import etree
from PIL import Image                              # pip install pillow
from pptx.opc.constants import RELATIONSHIP_TYPE
from pptx.oxml.ns import qn

__all__ = ["ColorReader", "contrast", "is_dark", "make_palette", "repaint"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
DEFAULT_MAIN = "2563EB"                       # 색이 없는(흑백) 양식에 쓰는 파랑
MIN_SATURATION = 0.35                         # 이보다 옅으면 무채색으로 봄
MIN_WEIGHT = 0.004                            # 화면의 이만큼도 안 되면 양식의 색이 아님
HUE_STEPS = 24
NEAR_HUE = 0.14                               # 이웃한 색까지의 거리 (보라 → 자주 · 파랑)
PICTURE_SIDE = 48                             # 그림은 이 크기로 줄여 색을 셈
MAX_PICTURE_BYTES = 20 * 1024 * 1024
MAP_NAMES = {"bg1": "lt1", "tx1": "dk1", "bg2": "lt2", "tx2": "dk2"}


def _rgb(color:str)->tuple:
    return tuple(int(color[index:index + 2], 16) for index in (0, 2, 4))


def _hex(values)->str:
    return "".join(f"{max(0, min(255, round(value))):02X}" for value in values)


# 두 색 섞기 -in : amount = 둘째 색의 몫 (0 ~ 1)
def _mix(color:str, other:str, amount:float)->str:
    return _hex(one * (1 - amount) + two * amount for one, two in zip(_rgb(color), _rgb(other)))


# [bong][2027-01-01] 색상만 돌린 이웃 색 -in : turn = 돌릴 만큼 (1 이면 한 바퀴)
def _turn(color:str, turn:float)->str:
    hue, saturation, value = colorsys.rgb_to_hsv(*[part / 255 for part in _rgb(color)])
    return _hex(part * 255 for part in colorsys.hsv_to_rgb((hue + turn) % 1, saturation, max(value, 0.55)))


# 밝기 (0 = 검정 ~ 1 = 하양, WCAG 의 상대 휘도)
def _light(color:str)->float:
    parts = [value / 255 for value in _rgb(color)]
    red, green, blue = [part / 12.92 if part <= 0.03928 else ((part + 0.055) / 1.055) ** 2.4 for part in parts]
    return 0.2126 * red + 0.7152 * green + 0.0722 * blue


# 두 색의 대비 (1 ~ 21, 글자는 4.5 이상이어야 잘 읽힘)
def contrast(color:str, other:str)->float:
    high, low = sorted([_light(color), _light(other)], reverse=True)
    return (high + 0.05) / (low + 0.05)


def is_dark(color:str)->bool:
    return contrast(color, "FFFFFF") > contrast(color, "1F2937")


# 흰 글자가 읽힐 만큼 어둡게
def _darken(color:str, wanted:float)->str:
    for step in range(20):
        shown = _mix(color, "000000", step * 0.05)
        if contrast(shown, "FFFFFF") >= wanted:
            return shown
    return "1F2937"


#######################################################################################################
# 색 읽기
#######################################################################################################
class ColorReader:

    # -in : slide = 색을 읽을 장 => 그 장의 마스터가 정한 테마 색으로 이름을 풀어냄
    def __init__(self, slide):
        master = slide.slide_layout.slide_master
        self.names:dict = {}
        scheme = etree.fromstring(master.part.part_related_by(RELATIONSHIP_TYPE.THEME).blob).find(".//" + qn("a:clrScheme"))
        for one in (scheme if scheme is not None else []):
            value = one[0].get("lastClr") or one[0].get("val") if len(one) > 0 else None
            if value is not None and len(value) == 6:
                self.names[etree.QName(one).localname] = value.upper()
        mapping = master._element.find(qn("p:clrMap"))
        for name, real in MAP_NAMES.items():
            real = mapping.get(name, real) if mapping is not None else real
            if real in self.names:
                self.names[name] = self.names[real]

    # 색 마디 하나 (<a:srgbClr> · <a:schemeClr>) → 'E60000' (모르면 '')
    def read(self, node)->str:
        kind = etree.QName(node).localname
        value = node.get("val", "") if kind == "srgbClr" else node.get("lastClr", "") if kind == "sysClr" else self.names.get(node.get("val", ""), "")
        if len(value) != 6:
            return ""
        for one in node:                                    # '40% 밝게' 같은 바꿈
            name, amount = etree.QName(one).localname, one.get("val", "")
            if not amount.lstrip("-").isdigit():
                continue
            part = int(amount) / 100000
            if name in ["lumMod", "shade"]:
                value = _mix(value, "000000", 1 - min(part, 1))
            elif name in ["lumOff"]:
                value = _hex(one + 255 * part for one in _rgb(value))
            elif name == "tint":
                value = _mix(value, "FFFFFF", 1 - min(part, 1))
        return value.upper()

    # 칠(<a:solidFill> · <a:gradFill>)이 바로 아래에 든 마디 → 색들 (칠이 없으면 [])
    def fills(self, owner)->list[str]:
        for name in ["a:solidFill", "a:gradFill"]:
            fill = owner.find(qn(name)) if owner is not None else None
            if fill is not None:
                nodes = list(fill.iter(qn("a:srgbClr"), qn("a:schemeClr"), qn("a:sysClr")))
                return [color for color in [self.read(node) for node in nodes] if color != ""]
        return []

    # 그림 → 줄인 점들 [(색, 몫), …] -option : part = 볼 자리 (왼쪽, 위, 오른쪽, 아래 — 그림에 대한 비율)
    def picture(self, blob:bytes, part:tuple=(0, 0, 1, 1))->list[tuple]:
        if len(blob) > MAX_PICTURE_BYTES:
            return []
        try:
            with Image.open(io.BytesIO(blob)) as image:
                image.draft("RGB", (256, 256))
                small = image.convert("RGBA").resize((PICTURE_SIDE, PICTURE_SIDE))
        except Exception:                                   # wmf · emf 처럼 못 여는 그림
            return []
        left, top, right, bottom = [int(max(0, min(1, one)) * PICTURE_SIDE) for one in part]
        small = small.crop((left, top, max(right, left + 1), max(bottom, top + 1)))
        points = small.load()
        return [(_hex(points[x, y][:3]), 1 / PICTURE_SIDE ** 2) for x in range(small.width) for y in range(small.height) if points[x, y][3] > 128]


#######################################################################################################
# 색 한 벌
#######################################################################################################
#----------------------------------------------------------------------
# 넓이로 센 색들 → 기본 디자인의 색 한 벌
# -in : weights = {'E60000': 0.2, …} (화면에 대한 넓이)
# -option : theme = 양식의 테마 색들 => 칠해진 색이 없을 때 accent1 을 씀
# -out: {'accent1' ~ 'accent6' · 'tx1' · 'tx2' · 'bg1' · 'bg2': 'RRGGBB'}
#----------------------------------------------------------------------
def make_palette(weights:dict, theme:dict | None=None)->dict:
    hues, grays = {}, {}                                    # {색상 칸: [넓이, 빨강 합, 초록 합, 파랑 합]}
    for color, weight in weights.items():
        hue, _, _ = colorsys.rgb_to_hls(*[value / 255 for value in _rgb(color)])
        _, saturation, value = colorsys.rgb_to_hsv(*[value / 255 for value in _rgb(color)])
        if value < 0.2 or saturation < 0.1:
            continue
        is_gray = saturation < MIN_SATURATION
        if is_gray and value > 0.85:                        # 거의 흰 바탕
            continue
        row = (grays if is_gray else hues).setdefault(int(hue * HUE_STEPS + 0.5) % HUE_STEPS, [0.0, 0.0, 0.0, 0.0])
        vivid = weight * (1 if is_gray else saturation)
        for index, part in enumerate([1.0, *_rgb(color)]):
            row[index] += vivid * part

    def average(row:list)->str:
        return _hex(part / row[0] for part in row[1:])

    order = sorted(hues, key=lambda step: -hues[step][0])
    has_main = len(order) > 0 and hues[order[0]][0] >= MIN_WEIGHT
    main = average(hues[order[0]]) if has_main else ""
    if main == "":
        accent = (theme or {}).get("accent1", "")
        vivid = colorsys.rgb_to_hsv(*[value / 255 for value in _rgb(accent)])[1] if accent != "" else 0
        main = accent if vivid >= MIN_SATURATION else DEFAULT_MAIN
    main = _darken(main, 4.2)

    # 둘째 색 => 색상이 많이 다른 것, 없으면 넓게 쓴 회색 계열, 그것도 없으면 첫째 색을 회색에 섞음
    second = ""
    if has_main:
        for step in order[1:]:
            distance = min((step - order[0]) % HUE_STEPS, (order[0] - step) % HUE_STEPS)
            if distance >= 3 and hues[step][0] >= hues[order[0]][0] * 0.15:
                second = average(hues[step])
                break
        if second == "" and len(grays) > 0:
            best = max(grays.values(), key=lambda row: row[0])
            second = average(best) if best[0] >= hues[order[0]][0] * 0.1 else ""
    # [bong][2027-01-01] 한 가지 색만 쓴 양식 => 회색에 섞어 칙칙하던 것을 이웃한 색 둘로 (DA-009 US18)
    is_single = has_main and second == ""
    second = _darken(_turn(main, NEAR_HUE) if is_single else second if second != "" else _mix(main, "64748B", 0.65), 4.2 if is_single else 3.2)

    hue, _, _ = colorsys.rgb_to_hsv(*[value / 255 for value in _rgb(main)])
    is_cool = 0.45 <= hue <= 0.8
    dark = _hex(part * 255 for part in colorsys.hsv_to_rgb(hue, 0.6 if is_cool else 0.22, 0.27 if is_cool else 0.22))
    return {"accent1": main, "accent2": second, "accent3": _mix(main, "000000", 0.38), "accent4": _darken(_turn(main, -NEAR_HUE), 4.2) if is_single else _mix(second, "000000", 0.35), "accent5": _mix(main, "FFFFFF", 0.4),
            "accent6": "475569", "tx1": "1F2937", "tx2": dark, "bg1": "FFFFFF", "bg2": _mix("F5F5F6", main, 0.015)}


# 안에 든 테마 색 이름을 뽑은 색으로 ('25% 어둡게' 같은 바꿈은 그대로 이어짐)
def repaint(element, colors:dict):
    for node in list(element.iter(qn("a:schemeClr"))):
        if node.get("val") in colors:
            node.set("val", colors[node.get("val")])
            node.tag = qn("a:srgbClr")
