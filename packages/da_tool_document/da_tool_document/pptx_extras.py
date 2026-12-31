#----------------------------------------------------------------------
# 파워포인트에 넣을 차트 · 그림 읽기 (DA-009 US7 · US8)
# - 차트 : '[차트: 막대] 월별 매출' 줄 + 바로 아래의 표. 승인 화면에는 숫자가 표로 보임
# - 그림 : '![로고](로고.png)' 줄. 파일 이름만 받고, 이 대화에 붙인 그림과 설정한 폴더에서만 찾음
# - 틀린 숫자 · 없는 그림이면 저장하지 않고 까닭을 알림 => 짐작해 그리면 틀린 자료가 됨
#
# 호출 예시
# blocks = find_extras(parse_markdown(text='[차트: 막대] 매출\n| 월 | 매출 |\n|---|---|\n| 1월 | 120 |'))      # [Chart(kind='막대', …)]
# finder = PictureFinder(pictures={'로고.png': '/tmp/…/u_1.png'}, folders=['~/그림'])
# picture = load_picture(finder.find('로고.png'))
#----------------------------------------------------------------------
import io
import os
import re
import unicodedata
from contextvars import ContextVar
from dataclasses import dataclass, field

from .md_blocks import ListItem, Paragraph, Table, parse_markdown
from .office_parts import ContentError

__all__ = ["CHART_KINDS", "PICTURE_EXTENSIONS", "TURN_PICTURES", "Chart", "Picture", "Series", "PictureFinder", "PictureData", "describe_extras", "find_extras", "load_picture"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
CHART_KINDS = ["막대", "가로막대", "선", "원"]
CHART_LINE = re.compile(r"^\s*(?:[-*+]\s+)?\[\s*차트\s*[:：]\s*([^\]]*?)\s*\]\s*(.*?)\s*$")
PICTURE_LINE = re.compile(r"^\s*!\[([^\]]*)\]\(\s*<?([^()<>]*(?:\([^()]*\)[^()<>]*)*)>?\s*\)\s*$")       # 이름에 괄호가 있어도 됨 '배치도(1).png'
KIND_ALIASES = {"세로막대": "막대", "막대그래프": "막대", "bar": "막대", "column": "막대", "꺾은선": "선", "꺾은선그래프": "선", "line": "선",
                "pie": "원", "파이": "원", "원형": "원", "원그래프": "원"}
NUMBER = re.compile(r"^([₩$€]?)\s*([-−]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?)\s*(\D{0,6})$")
MAX_CATEGORIES = 30
MAX_SERIES = 6
MAX_PIE_SLICES = 8                            # 서로 구분되는 색의 수
PICTURE_EXTENSIONS = [".png", ".jpg", ".jpeg"]
MAX_PICTURE_BYTES = 20 * 1024 * 1024
MAX_PIXELS = 50_000_000                       # 풀었을 때 메모리를 다 쓰는 그림은 거절
MAX_SIDE = 1920                               # 넣을 때의 긴 변 (픽셀)
MAX_WALKED_FILES = 5000
MAX_PICTURES = 30                             # 문서 하나에 넣을 그림 수

# 이 질문에서 쓸 수 있는 그림 {'로고.png': '/임시폴더/u_….png'} => 웹 화면이 질문마다 정함 (다른 대화의 그림은 보이지 않음)
TURN_PICTURES:ContextVar[dict] = ContextVar("da_turn_pictures", default={})


# 차트의 값 한 줄기
@dataclass
class Series:
    name:str
    values:list                               # [120.0, None, …] (None = 빈칸)
    unit:str = ""                             # '원' · '%' · '₩'
    decimals:int = 0                          # 소수 자릿수


@dataclass
class Chart:
    kind:str                                  # CHART_KINDS 중 하나
    title:str
    categories:list = field(default_factory=list)
    series:list = field(default_factory=list)


@dataclass
class Picture:
    name:str                                  # '로고.png'
    description:str = ""                      # 화면 읽기에 쓰는 설명


@dataclass
class PictureData:
    data:bytes
    width:int
    height:int


#######################################################################################################
# 차트
#######################################################################################################
# 글자가 계산식 · 링크로 읽히지 않게 => 차트에 딸린 엑셀 표를 만드는 라이브러리가 '=…' 와 'http://…' 를 바꿔 버림
def _plain_label(text:str)->str:
    clean = text.replace("**", "").strip()
    return " " + clean if re.match(r"[={]|[a-zA-Z]+:", clean) else clean


# 차트 하나 읽기 -in : kind_text = '막대', title = '월별 매출', rows = [['월', '매출'], ['1월', '120']]
def _read_chart(kind_text:str, title:str, rows:list)->Chart:
    shown = f"차트 '{title or kind_text}'"
    kind = re.sub(r"\s", "", kind_text).lower()
    kind = KIND_ALIASES.get(kind, kind)
    if kind not in CHART_KINDS:
        raise ContentError(f"{shown}: 차트 종류는 {' · '.join(CHART_KINDS)} 중 하나여야 합니다.")
    header, body = rows[0], rows[1:]
    if len(header) < 2 or len(body) == 0:
        raise ContentError(f"{shown}: 표에 항목 칸과 숫자 칸, 값이 한 줄 이상 있어야 합니다.")
    if len(body) > MAX_CATEGORIES or len(header) - 1 > MAX_SERIES:
        raise ContentError(f"{shown}: 항목은 {MAX_CATEGORIES}개, 숫자 칸은 {MAX_SERIES}개까지입니다. 나눠 그리거나 표로 적으세요.")
    if any(len(row) > len(header) for row in body):
        raise ContentError(f"{shown}: 머리줄보다 칸이 많은 줄이 있습니다.")

    series:list = []
    for column in range(1, len(header)):
        name = _plain_label(header[column])
        values, units, decimals = [], set(), 0
        for row in body:
            cell = row[column].replace("**", "").strip() if column < len(row) else ""
            if cell in ["", "-"]:
                values.append(None)
                continue
            matched = NUMBER.match(cell)
            if matched is None:
                raise ContentError(f"{shown}: '{name.strip()}' 칸의 '{cell[:30]}' 은(는) 숫자가 아닙니다. 확인된 숫자만 차트로 그리고, 모르면 차트 대신 표로 적으세요.")
            number = matched.group(2).replace(",", "").replace("−", "-")
            values.append(float(number))
            units.add(matched.group(1) + matched.group(3).strip())
            decimals = max(decimals, len(number.partition(".")[2]))
        if len(units) > 1:
            raise ContentError(f"{shown}: '{name.strip()}' 칸의 단위가 섞여 있습니다 ({' · '.join(sorted(unit or '없음' for unit in units))}). 단위를 맞추세요.")
        if all(value is None for value in values):
            raise ContentError(f"{shown}: '{name.strip()}' 칸에 숫자가 없습니다.")
        series.append(Series(name=name, values=values, unit=next(iter(units)), decimals=decimals))

    if kind == "원":
        total = sum(value or 0 for value in series[0].values)
        if len(series) != 1 or len(body) > MAX_PIE_SLICES or any((value or 0) < 0 for value in series[0].values) or total <= 0:
            raise ContentError(f"{shown}: 원 차트는 숫자 칸 하나, 항목 {MAX_PIE_SLICES}개까지, 0 이상의 값만 됩니다. 막대로 그리세요.")
    return Chart(kind=kind, title=title, categories=[_plain_label(row[0]) for row in body], series=series)


#######################################################################################################
# 블록에서 찾기
#######################################################################################################
#----------------------------------------------------------------------
# 차트 줄 + 표, 그림 줄을 Chart · Picture 로 바꿈 (``` 사이의 줄은 그대로)
# -in : blocks = parse_markdown 의 결과 -out: 새 블록 목록
#----------------------------------------------------------------------
def find_extras(blocks:list)->list:
    result:list = []
    waiting = None                                          # 표를 기다리는 차트 줄 (종류, 제목)
    picture_count = 0

    def refuse_waiting():
        if waiting is not None:
            raise ContentError(f"'[차트: {waiting[0]}] {waiting[1]}' 줄 바로 아래에 숫자 표가 있어야 합니다.")

    for block in blocks:
        if isinstance(block, Table) and waiting is not None:
            result.append(_read_chart(kind_text=waiting[0], title=waiting[1], rows=block.rows))
            waiting = None
            continue
        refuse_waiting()
        if not isinstance(block, (Paragraph, ListItem)):
            result.append(block)
            continue

        rest:list = []                                      # 이 문단에 남는 보통 줄

        def keep_rest():
            if len(rest) > 0:
                is_start = isinstance(block, ListItem) and rest[0] is block.lines[0]
                result.append(ListItem(level=block.level, marker=block.marker, lines=list(rest)) if is_start else Paragraph(lines=list(rest)))
                rest.clear()
        for line in block.lines:
            chart = None if line.is_code else CHART_LINE.match(line.text)
            picture = None if line.is_code else PICTURE_LINE.match(line.text)
            if chart is None and picture is None:
                refuse_waiting()
                rest.append(line)
                continue
            refuse_waiting()
            keep_rest()
            if chart is not None:
                waiting = (chart.group(1), chart.group(2).replace("**", ""))
                continue
            picture_count += 1
            if picture_count > MAX_PICTURES:
                raise ContentError(f"그림은 문서 하나에 {MAX_PICTURES}개까지 넣을 수 있습니다.")
            result.append(Picture(name=picture.group(2).strip(), description=picture.group(1).strip()))
        keep_rest()
    refuse_waiting()
    return result


# 승인 화면에 보일 말 -out: '차트 2개, 그림 1개(로고.png)' ('' 이면 없음)
def describe_extras(text:str)->str:
    blocks = find_extras(parse_markdown(text=text))
    chart_count = sum(isinstance(block, Chart) for block in blocks)
    names = list(dict.fromkeys(block.name for block in blocks if isinstance(block, Picture)))
    parts = [f'차트 {chart_count}개'] if chart_count > 0 else []
    if len(names) > 0:
        parts.append(f'그림 {len(names)}개({", ".join(names)})')
    return ", ".join(parts)


#######################################################################################################
# 그림
#######################################################################################################
def _key(name:str)->str:
    return unicodedata.normalize("NFC", name).strip().lower()


class PictureFinder:

    # -in : pictures = 이 대화에 붙인 그림 {이름: 경로}, folders = 설정한 그림 폴더들
    def __init__(self, pictures:dict, folders:list):
        self.pictures = {_key(name): (name, path) for name, path in pictures.items()}
        self.folders = folders
        self.in_folders:dict | None = None                  # {이름: [경로, …]} (처음 찾을 때 읽음)

    # 폴더 안의 그림들 => 바로가기(링크)는 폴더 밖을 가리킬 수 있어 뺌
    def _walk(self)->dict:
        if self.in_folders is None:
            self.in_folders = {}
            count = 0
            for root in self.folders:
                for folder, names, file_names in os.walk(os.path.expanduser(root)):
                    names[:] = sorted(name for name in names if not name.startswith("."))
                    for file_name in sorted(file_names):
                        count += 1
                        path = os.path.join(folder, file_name)
                        is_picture = os.path.splitext(file_name)[1].lower() in PICTURE_EXTENSIONS and not file_name.startswith(".")
                        if count <= MAX_WALKED_FILES and is_picture and not os.path.islink(path):
                            self.in_folders.setdefault(_key(file_name), []).append(path)
        return self.in_folders

    # 이름 → 경로 (없거나 둘 이상이면 ContentError)
    def find(self, name:str)->str:
        if name == "" or "/" in name or "\\" in name or ":" in name:
            raise ContentError(f"그림은 파일 이름만 적을 수 있습니다: {name[:80]!r}")
        if _key(name) in self.pictures:
            return self.pictures[_key(name)][1]
        paths = self._walk().get(_key(name), [])
        if len(paths) > 1:
            raise ContentError(f"그림 폴더에 '{name}' 이(가) {len(paths)}개 있어 고를 수 없습니다. 이름을 다르게 하거나 채팅에 붙여 주세요.")
        if len(paths) == 0:
            attached = [shown for shown, _ in self.pictures.values()]
            can_use = f" 쓸 수 있는 그림: {', '.join(attached)}" if len(attached) > 0 else " 이 대화에 붙인 그림이 없습니다. 그림 줄을 빼거나 사용자에게 붙여 달라고 하세요."
            raise ContentError(f"그림 '{name[:80]}' 을(를) 찾을 수 없습니다.{can_use}")
        return paths[0]


#----------------------------------------------------------------------
# 그림 읽기 => 새로 저장해 숨은 정보(찍은 자리 · 기기)를 지우고, 큰 그림은 줄임
# -out: PictureData (읽을 수 없으면 ContentError)
#----------------------------------------------------------------------
def load_picture(path:str)->PictureData:
    from PIL import Image, ImageOps                         # pip install pillow — 그림이 있을 때만 불러옴

    name = os.path.basename(path)
    try:
        if os.path.getsize(path) > MAX_PICTURE_BYTES:
            raise ContentError(f"그림이 너무 큽니다: {name} ({MAX_PICTURE_BYTES // 1024 // 1024}MB 까지)")
        with Image.open(path, formats=["PNG", "JPEG"]) as opened:
            if opened.width * opened.height > MAX_PIXELS:
                raise ContentError(f"그림이 너무 큽니다: {name} ({opened.width}×{opened.height})")
            is_photo = opened.format == "JPEG"
            image = ImageOps.exif_transpose(opened)         # 눕혀 찍은 사진을 바로 세움
            image.thumbnail((MAX_SIDE, MAX_SIDE))
            image = image.convert("RGB" if is_photo else "RGBA")
    except ContentError:
        raise
    except Exception:                                       # 깨진 그림은 라이브러리마다 다른 오류를 냄
        raise ContentError(f"그림을 읽을 수 없습니다: {name} (png · jpg 만 됩니다)") from None
    clean = Image.new(image.mode, image.size)               # 새 그림에 점만 옮김 => 딸린 정보가 따라오지 않음
    clean.paste(image)
    buffer = io.BytesIO()
    if is_photo:
        clean.save(buffer, format="JPEG", quality=88)
    else:
        clean.save(buffer, format="PNG")
    return PictureData(data=buffer.getvalue(), width=clean.width, height=clean.height)
