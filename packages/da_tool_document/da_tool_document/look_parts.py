#----------------------------------------------------------------------
# 양식 미리보기에서 함께 쓰는 작은 도구 (DA-044 US13)
# - 양식의 한 쪽을 '그릴 거리'(마디)들로 적음 => 화면(form_look.js)이 허락한 이름만 골라 그대로 그림
#   마디 = {'tag': 'div' | 'span' | 'table' | 'tr' | 'td' | 'img' | 'path'(선 그림), 'style': {...}, 'text': '…', 'nodes': [마디, …]}
# - 길이는 모두 포인트(pt) => 화면에서 1pt 를 1px 로 그린 뒤 칸 너비에 맞춰 통째로 줄임
# - 프로그램(워드 · 한글)을 띄우지 않음 => 설치되어 있지 않아도 · 윈도우에서도 같음. 대신 글꼴 · 줄 나눔은 실제와 조금 다를 수 있음
#
# 호출 예시
# box = node("div", {"width": px(100)}, nodes=[node("span", text="제목")])
#----------------------------------------------------------------------
import base64
import io
import re
import zipfile

from lxml import etree
from PIL import Image                              # pip install pillow

from .office_parts import ContentError

__all__ = ["Package", "Pictures", "Sheet", "cell_grid", "children", "font_family", "local", "node", "number_of", "px"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
MAX_FILE_BYTES = 50 * 1024 * 1024
MAX_PART_BYTES = 20 * 1024 * 1024                      # XML 하나의 상한
MAX_TOTAL_BYTES = 200 * 1024 * 1024                    # 압축을 모두 푼 크기의 상한
MAX_NODES = 6000                                       # 한 양식에 그릴 마디 수의 상한 => 넘으면 앞부분만
MAX_PICTURE_SIDE = 1000                                # 그림은 이 크기로 줄여 보냄
MAX_PICTURE_PIXELS = 60_000_000                        # 풀면 너무 커지는 그림은 열지 않음
MAX_PICTURE_TOTAL = 6 * 1024 * 1024                    # 한 양식에 실어 보낼 그림의 합
SERIF_WORDS = re.compile(r"바탕|명조|궁서|batang|gungsuh|serif|times|myeongjo", re.IGNORECASE)


# 태그 이름에서 이름공간을 뗌 ('{…}tbl' → 'tbl', 주석이면 '')
def local(element)->str:
    return etree.QName(element).localname if isinstance(element.tag, str) else ""


# 바로 아래에서 이름이 같은 것들
def children(element, *names)->list:
    return [] if element is None else [one for one in element if local(one) in names]


# 글 → 수 (비었거나 수가 아니면 default)
def number_of(value, default:float=0)->float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def px(value:float)->str:
    return f"{round(value, 2):g}px"


# 글꼴 이름 → CSS 값 => 이 컴퓨터에 없으면 비슷한 갈래(명조 · 고딕)로 보이게
def font_family(name:str)->str:
    clean = re.sub(r"[^\w \-.]", "", name or "").strip()
    base = "AppleMyungjo, Batang, serif" if SERIF_WORDS.search(clean) else "'Apple SD Gothic Neo', 'Malgun Gothic', sans-serif"
    return f"'{clean}', {base}" if clean != "" else base


#----------------------------------------------------------------------
# 마디 하나
# -in : tag = 'div', style = {'fontSize': '12px'} (CSS 이름은 자바스크립트 모양)
# -option : text = 글, nodes = 안에 든 마디들, more = 표 칸의 합친 수 {'colSpan': 2} 등
#----------------------------------------------------------------------
def node(tag:str, style:dict | None=None, text:str="", nodes:list | None=None, **more)->dict:
    made:dict = {"tag": tag}
    shown = {name: value for name, value in (style or {}).items() if value not in ("", None)}
    if len(shown) > 0:
        made["style"] = shown
    if text != "":
        made["text"] = text
    if nodes:
        made["nodes"] = nodes
    made.update({name: value for name, value in more.items() if value not in (None, 1, "")})
    return made


# 한 쪽
class Sheet:

    # -in : width · height = 쪽 크기(pt), is_fixed = 높이를 넘겨도 늘리지 않음 (파워포인트)
    def __init__(self, width:float, height:float, label:str="", style:dict | None=None, is_fixed:bool=False):
        self.width, self.height, self.label, self.style, self.is_fixed = width, height, label, style or {}, is_fixed
        self.nodes:list = []

    def as_dict(self)->dict:
        return {"width": round(self.width, 1), "height": round(self.height, 1), "label": self.label, "style": self.style, "is_fixed": self.is_fixed, "nodes": self.nodes}


#######################################################################################################
# 압축 안의 것 읽기 (.docx · .hwpx)
#######################################################################################################
class Package:

    def __init__(self, data:bytes):
        if len(data) > MAX_FILE_BYTES:
            raise ContentError(f"양식이 너무 큽니다 ({MAX_FILE_BYTES // 1024 // 1024}MB 까지)")
        try:
            self.archive = zipfile.ZipFile(io.BytesIO(data))
        except (zipfile.BadZipFile, OSError):
            raise ContentError("양식을 열 수 없습니다. 암호가 걸렸거나 손상된 파일일 수 있습니다") from None
        self.sizes = {info.filename: info.file_size for info in self.archive.infolist()}
        if sum(self.sizes.values()) > MAX_TOTAL_BYTES:
            raise ContentError("양식이 너무 큽니다")

    def names(self)->list[str]:
        return list(self.sizes)

    def read(self, name:str)->bytes:
        if name not in self.sizes:
            return b""
        if self.sizes[name] > MAX_PART_BYTES:
            raise ContentError("양식이 너무 큽니다")
        try:
            return self.archive.read(name)
        except (zipfile.BadZipFile, RuntimeError, NotImplementedError, EOFError, OSError):
            raise ContentError("양식을 열 수 없습니다. 암호가 걸렸거나 손상된 파일일 수 있습니다") from None

    # XML → 나무 (없으면 None) => 바깥 파일 · 엔티티는 풀지 않음
    def xml(self, name:str):
        data = self.read(name)
        if data == b"":
            return None
        try:
            return etree.fromstring(data, parser=etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False))
        except etree.XMLSyntaxError:
            raise ContentError("양식을 읽을 수 없습니다. 손상된 파일일 수 있습니다") from None


#######################################################################################################
# 그림 => 줄여서 글자로(data:) 실어 보냄. 합이 상한을 넘으면 그 뒤 그림은 회색 자리로
#######################################################################################################
class Pictures:

    def __init__(self):
        self.total = 0
        self.made:dict = {}                                # 같은 그림은 한 번만 줄임

    #------------------------------------------------------------------
    # -in : blob = 그림 내용, style = 자리와 크기
    # -option : crop = 잘라 낼 몫 (왼쪽, 위, 오른쪽, 아래 — 0 ~ 1)
    # -out: img 마디 (못 여는 그림이면 회색 자리)
    #------------------------------------------------------------------
    def draw(self, blob:bytes, style:dict, crop:tuple=(0, 0, 0, 0))->dict:
        key = (hash(blob), crop)
        if key not in self.made:
            self.made[key] = self._shrink(blob, crop)
            self.total += len(self.made[key])
        source = self.made[key]
        if source == "":
            return node("div", {**style, "backgroundColor": "#E5E7EB"})
        return node("img", style, src=source)

    def _shrink(self, blob:bytes, crop:tuple)->str:
        if len(blob) > MAX_PART_BYTES or self.total > MAX_PICTURE_TOTAL:
            return ""
        try:
            with Image.open(io.BytesIO(blob)) as image:
                if image.width * image.height > MAX_PICTURE_PIXELS:
                    return ""
                image.draft("RGB", (MAX_PICTURE_SIDE, MAX_PICTURE_SIDE))
                shown = image.convert("RGBA")
        except Exception:                                   # wmf · emf 처럼 못 여는 그림
            return ""
        left, top, right, bottom = [max(0, one) for one in crop]
        if left + right >= 1 or top + bottom >= 1:
            return ""
        if any([left, top, right, bottom]):
            shown = shown.crop((int(shown.width * left), int(shown.height * top), max(int(shown.width * (1 - right)), 1), max(int(shown.height * (1 - bottom)), 1)))
        shown.thumbnail((MAX_PICTURE_SIDE, MAX_PICTURE_SIDE))
        buffer = io.BytesIO()
        is_clear = shown.getchannel("A").getextrema()[0] < 255             # 비치는 곳이 있으면 png
        if is_clear:
            shown.save(buffer, "PNG")
        else:
            shown.convert("RGB").save(buffer, "JPEG", quality=82)
        return f'data:image/{"png" if is_clear else "jpeg"};base64,' + base64.b64encode(buffer.getvalue()).decode("ascii")


# 표의 열 너비 => 칸 너비들에서 열마다 너비를 셈 -in : cells = [(열, 합친 열 수, 너비), …], count = 열 수
def cell_grid(cells:list, count:int)->list[float]:
    widths = [0.0] * count
    for column, span, width in sorted(cells, key=lambda cell: cell[1]):          # 합치지 않은 칸부터
        part = range(column, min(column + span, count))
        empty = [index for index in part if widths[index] == 0]
        left = width - sum(widths[index] for index in part)
        for index in empty:
            widths[index] = max(left / len(empty), 1)
    return [width or 10 for width in widths]
