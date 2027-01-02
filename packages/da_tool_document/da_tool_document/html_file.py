#----------------------------------------------------------------------
# Markdown 글 → 웹 문서(.html) 파일 내용 (DA-009 US19)
# - 파일 하나로 끝남 : 모양(CSS) · 그림 · 차트를 모두 안에 담아, 인터넷 없이 브라우저로 열고 메일로 보낼 수 있음
# - 글은 모두 글자로만 넣음(escape). 스크립트 · 바깥 주소는 넣지 않고, 혹시 섞여도 돌지 않게 CSP 로 한 번 더 막음
# - 차트는 선과 막대로 그린 그림(SVG)이고, 숫자 표를 바로 아래에 함께 적음
#
# 호출 예시
# data = markdown_to_html(text="# 안내\n- 첫째", finder=PictureFinder(pictures={}, folders=[]))
#----------------------------------------------------------------------
import base64
import math
import re
from html import escape

from .check_marks import split_checks
from .diagram import Diagram, document_grid
from .md_blocks import Heading, ListItem, Paragraph, Table, parse_markdown, split_bold
from .office_parts import ContentError
from .pptx_extras import AI_MADE_TEXT, Chart, Picture, find_extras, load_picture

__all__ = ["looks_like_html", "markdown_to_html"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
COLORS = ["#257DE0", "#F47230", "#00B894", "#F2A600", "#EE7FAC", "#008A17", "#6A4CE2", "#EC4647"]      # 파워포인트 차트와 같은 색
WIDTH, HEIGHT = 720, 340                      # 차트의 크기 (화면 너비에 맞춰 줄어듦)
LEFT, RIGHT, TOP, BOTTOM = 70, 20, 24, 44     # 차트 둘레의 빈 곳
TICKS = 4                                     # 눈금 수
MAX_LABEL_CHARS = 12                          # 차트 아래 항목 이름 (넘으면 … , 전체 이름은 표에 있음)
RAW_HTML = re.compile(r"^\s*(?:```html\s*)?<(?:!doctype|html|head|body)\b", re.IGNORECASE)

CSP = "default-src 'none'; style-src 'unsafe-inline'; img-src data:"
STYLE = """
body { margin: 0; background: #f4f6f9; color: #1f2933; font: 16px/1.7 -apple-system, "Apple SD Gothic Neo", "Malgun Gothic", "Noto Sans KR", sans-serif; }
main { max-width: 860px; margin: 32px auto; padding: 40px 48px; background: #fff; border-radius: 12px; box-shadow: 0 1px 6px rgba(0,0,0,.08); overflow-wrap: anywhere; }
h1 { margin: 0 0 20px; padding-bottom: 12px; border-bottom: 3px solid #1f3a5f; color: #1f3a5f; font-size: 28px; line-height: 1.35; }
h2 { margin: 32px 0 12px; color: #1f3a5f; font-size: 21px; }
h3, h4, h5, h6 { margin: 22px 0 8px; font-size: 17px; }
ul, ol { margin: 8px 0; padding-left: 26px; }
.scroll { margin: 14px 0; overflow-x: auto; }
table { width: 100%; border-collapse: collapse; font-size: 15px; }
th, td { padding: 8px 12px; border: 1px solid #d5dce5; text-align: left; vertical-align: top; }
th { background: #eef2f7; }
pre { padding: 12px 16px; background: #f4f6f9; border-radius: 8px; white-space: pre-wrap; }
mark { padding: 0 3px; background: #fff176; color: #c2410c; font-weight: 700; }
figure { margin: 20px 0; text-align: center; }
figure img, figure svg { max-width: 100%; height: auto; }
figcaption { margin: 4px 0; font-weight: 600; }
.legend { font-size: 14px; } .legend span { margin: 0 8px; white-space: nowrap; }
.dot { display: inline-block; width: 11px; height: 11px; margin: 0 5px 0 0 !important; border-radius: 3px; }
.diagram td { border: 0; text-align: center; vertical-align: middle; }
.diagram .box { border: 1px solid #1f3a5f; background: #eef2f7; } .diagram .head { background: #1f3a5f; color: #fff; }
.diagram .arrow { padding: 4px; color: #1f3a5f; } .diagram small { display: block; }
@media (max-width: 700px) { main { margin: 0; padding: 24px 18px; border-radius: 0; } }
@media print { body { background: #fff; } main { margin: 0; padding: 0; box-shadow: none; } h2, h3 { break-after: avoid; } tr, figure { break-inside: avoid; } }
"""


# 모델이 Markdown 대신 HTML 을 통째로 적었는지 => 글자로 바꾸면 태그가 그대로 보이므로 다시 쓰게 함
def looks_like_html(text:str)->bool:
    return RAW_HTML.match(text) is not None


#----------------------------------------------------------------------
# 한 줄의 글 → HTML (굵게 · [확인 필요] 강조, 나머지는 글자 그대로)
# -in : text = '마감은 **금요일** [확인 필요]'
# -out: '마감은 <strong>금요일</strong> <mark>[확인 필요]</mark>'
#----------------------------------------------------------------------
def _inline(text:str)->str:
    shown:str = ""
    for run, is_bold in split_bold(text):
        part = "".join(f'<mark>{escape(piece)}</mark>' if is_check else escape(piece) for piece, is_check in split_checks(run))
        shown += f'<strong>{part}</strong>' if is_bold else part
    return shown


# 줄들 → HTML => ``` 사이의 줄은 <pre> 로 묶고, 보통 줄은 줄만 바꿈
def _lines(lines:list)->str:
    shown:str = ""
    index:int = 0
    while index < len(lines):
        if lines[index].is_code:
            codes:list = []
            while index < len(lines) and lines[index].is_code:
                if not lines[index].text.strip().startswith("```"):      # 코드의 처음 · 끝 표시는 상자로 보이므로 뺌
                    codes.append(escape(lines[index].text))
                index += 1
            shown += "<pre>" + "\n".join(codes) + "</pre>"
            continue
        shown += _inline(lines[index].text)
        index += 1
        if index < len(lines) and not lines[index].is_code:
            shown += "<br>"
    return shown


def _table(rows:list)->str:
    count = max(len(row) for row in rows)
    shown:list = []
    for index, row in enumerate(rows):
        tag = "th" if index == 0 else "td"
        cells = list(row) + [""] * (count - len(row))           # 모자란 칸은 빈칸으로
        shown.append("<tr>" + "".join(f'<{tag}>{_inline(cell)}</{tag}>' for cell in cells) + "</tr>")
    return f'<div class="scroll"><table><thead>{shown[0]}</thead><tbody>{"".join(shown[1:])}</tbody></table></div>'


#----------------------------------------------------------------------
# 이어진 목록 항목들 → <ul> · <ol> (들여 쓴 것은 안쪽 목록으로)
# -in : items = [ListItem, …] (level 0 ~ 2)
#----------------------------------------------------------------------
def _list(items:list)->str:
    shown:str = ""
    opened:list = []                            # 지금 열려 있는 목록들 [(level, 'ul')]
    for item in items:
        tag = "ol" if item.is_numbered() else "ul"
        while len(opened) > 0 and (opened[-1][0] > item.level or opened[-1] == (item.level, "ol" if tag == "ul" else "ul")):
            shown += f'</li></{opened.pop()[1]}>'
        if len(opened) > 0 and opened[-1][0] == item.level:
            shown += "</li>"
        else:
            shown += f'<{tag}>'
            opened.append((item.level, tag))
        value = f' value="{item.number()}"' if item.is_numbered() else ""
        shown += f'<li{value}>{_lines(item.lines)}'
    while len(opened) > 0:
        shown += f'</li></{opened.pop()[1]}>'
    return shown


#######################################################################################################
# 차트
#######################################################################################################
# 눈금의 위 · 아래 끝 -in : values = [3, 118] -out: (0, 120, 30) = 아래, 위, 눈금 하나
def _scale(values:list)->tuple[float, float, float]:
    low, high = min(0, min(values)), max(0, max(values))
    if low == high:
        high = 1
    rough = (high - low) / TICKS
    size = 10 ** math.floor(math.log10(rough))
    step = next(size * rate for rate in [1, 2, 2.5, 3, 5, 10] if size * rate >= rough * 0.999)
    return math.floor(low / step) * step, math.ceil(high / step) * step, step


def _number(value:float, decimals:int, unit:str)->str:
    text = f'{value:,.{decimals}f}'
    return f'{unit}{text}' if unit in ["₩", "$", "€"] else f'{text}{unit}'


def _svg_text(x:float, y:float, text:str, anchor:str="middle")->str:
    return f'<text x="{x:.1f}" y="{y:.1f}" text-anchor="{anchor}">{escape(text)}</text>'


def _short(text:str)->str:
    clean = text.strip()
    return clean if len(clean) <= MAX_LABEL_CHARS else clean[:MAX_LABEL_CHARS - 1] + "…"


# 원 차트 => 조각마다 부채꼴 하나 (한 항목이 전부면 원)
def _pie(chart:Chart)->str:
    values = [value or 0 for value in chart.series[0].values]
    total, angle, shown = sum(values), -math.pi / 2, ""
    center_x, center_y, radius = WIDTH / 2, HEIGHT / 2, HEIGHT / 2 - 20
    for index, value in enumerate(values):
        rate = value / total
        if rate == 0:
            continue
        end = angle + rate * 2 * math.pi
        if rate > 0.9999:
            shown += f'<circle cx="{center_x}" cy="{center_y}" r="{radius}" fill="{COLORS[index]}"/>'
        else:
            start_point = f'{center_x + radius * math.cos(angle):.1f} {center_y + radius * math.sin(angle):.1f}'
            end_point = f'{center_x + radius * math.cos(end):.1f} {center_y + radius * math.sin(end):.1f}'
            shown += f'<path d="M{center_x} {center_y}L{start_point}A{radius} {radius} 0 {int(rate > 0.5)} 1 {end_point}Z" fill="{COLORS[index]}" stroke="#fff"/>'
        if rate >= 0.05:                        # 좁은 조각의 글자는 겹치므로 아래 표에서 봄
            middle = (angle + end) / 2
            shown += f'<g fill="#fff">{_svg_text(center_x + radius * 0.68 * math.cos(middle), center_y + radius * 0.68 * math.sin(middle) + 4, f"{rate:.0%}")}</g>'
        angle = end
    return shown


# 막대 · 가로막대 · 선 차트
def _bars(chart:Chart)->str:
    is_flat = chart.kind == "가로막대"
    low, high, step = _scale([value for one in chart.series for value in one.values if value is not None])
    left = 130 if is_flat else LEFT
    height = max(HEIGHT, TOP + BOTTOM + 26 * len(chart.categories)) if is_flat else HEIGHT
    across, down = WIDTH - left - RIGHT, height - TOP - BOTTOM
    decimals = 0 if step >= 1 and step == int(step) else max(1, -math.floor(math.log10(step)))
    unit = chart.series[0].unit if len({one.unit for one in chart.series}) == 1 else ""

    def place(value:float)->float:              # 값 → 자리 (가로막대면 x, 아니면 y)
        rate = (value - low) / (high - low)
        return left + across * rate if is_flat else TOP + down * (1 - rate)

    # 1) 눈금
    shown:str = ""
    for number in range(round((high - low) / step) + 1):
        value = low + step * number
        spot = place(value)
        line = (spot, TOP, spot, TOP + down) if is_flat else (left, spot, left + across, spot)
        shown += '<line x1="{:.1f}" y1="{:.1f}" x2="{:.1f}" y2="{:.1f}" stroke="#d5dce5"/>'.format(*line)
        label = _number(value, decimals=decimals, unit=unit)
        shown += _svg_text(spot, TOP + down + 18, label) if is_flat else _svg_text(left - 8, spot + 4, label, anchor="end")

    # 2) 항목 이름 => 많으면 몇 개씩 건너뜀
    room = (down if is_flat else across) / len(chart.categories)
    skip = 1 if is_flat else math.ceil(len(chart.categories) * 60 / across)
    for index, name in enumerate(chart.categories):
        if index % skip == 0:
            middle = room * (index + 0.5)
            shown += _svg_text(left - 8, TOP + middle + 4, _short(name), anchor="end") if is_flat else _svg_text(left + middle, TOP + down + 20, _short(name))

    # 3) 값
    thick = room * 0.7 / len(chart.series)
    for order, one in enumerate(chart.series):
        before = None                           # 선 차트에서 바로 앞의 점 (빈칸이면 선을 끊음)
        for index, value in enumerate(one.values):
            if value is None:
                before = None
                continue
            tip = f'<title>{escape(chart.categories[index].strip())} {escape(one.name.strip())} {escape(_number(value, decimals=one.decimals, unit=one.unit))}</title>'
            if chart.kind == "선":
                point = (left + room * (index + 0.5), place(value))
                if before is not None:
                    shown += f'<line x1="{before[0]:.1f}" y1="{before[1]:.1f}" x2="{point[0]:.1f}" y2="{point[1]:.1f}" stroke="{COLORS[order]}" stroke-width="3"/>'
                shown += f'<circle cx="{point[0]:.1f}" cy="{point[1]:.1f}" r="4" fill="{COLORS[order]}">{tip}</circle>'
                before = point
                continue
            start = room * (index + 0.15) + thick * order
            edge, zero = place(value), place(0)
            box = (min(edge, zero), TOP + start, abs(edge - zero), thick) if is_flat else (left + start, min(edge, zero), thick, abs(edge - zero))
            shown += '<rect x="{:.1f}" y="{:.1f}" width="{:.1f}" height="{:.1f}"'.format(*box) + f' fill="{COLORS[order]}">{tip}</rect>'
    return f'<svg viewBox="0 0 {WIDTH} {height}" role="img" aria-label="{escape(chart.title or chart.kind)}" font-size="12" fill="#52606d">{shown}</svg>'


# 차트 => 제목 · 그림 · 색 설명 · 숫자 표
def _chart(chart:Chart)->str:
    if chart.kind == "원":
        picture = f'<svg viewBox="0 0 {WIDTH} {HEIGHT}" role="img" aria-label="{escape(chart.title or chart.kind)}" font-size="13">{_pie(chart)}</svg>'
        names = chart.categories
    else:
        picture = _bars(chart)
        names = [one.name for one in chart.series]
    legend = "".join(f'<span><i class="dot" style="background:{COLORS[index]}"></i>{escape(name.strip())}</span>' for index, name in enumerate(names))
    title = f'<figcaption>{_inline(chart.title)}</figcaption>' if chart.title != "" else ""
    return f'<figure>{title}{picture}<div class="legend">{legend}</div></figure>{_table(chart.rows)}'


#######################################################################################################
# 그림 · 도식
#######################################################################################################
def _picture(picture:Picture, finder)->str:
    data = load_picture(finder.find(picture.name))          # 찍은 자리 같은 숨은 정보를 지운 사본
    kind = "jpeg" if data.data.startswith(b"\xff\xd8") else "png"
    alt_text = picture.description or picture.name
    if data.is_ai_made:                                     # DA-045 FR-018
        alt_text = f'{AI_MADE_TEXT} — {alt_text}'
    caption = f'<figcaption>{_inline(picture.description)}</figcaption>' if picture.description != "" else ""
    return f'<figure><img src="data:image/{kind};base64,{base64.b64encode(data.data).decode("ascii")}" alt="{escape(alt_text)}">{caption}</figure>'


def _diagram(diagram:Diagram)->str:
    rows, weights = document_grid(diagram)
    columns = "".join(f'<col style="width:{weight / sum(weights):.1%}">' for weight in weights)
    shown:str = ""
    for row in rows:
        cells = ""
        for cell in row:
            notes = "".join(f'<small>{_inline(note)}</small>' for note in cell.notes)
            text = f'<strong>{_inline(cell.text)}</strong>' if cell.style in ["head", "box"] else escape(cell.text)
            cells += f'<td class="{cell.style}" colspan="{cell.span}">{text}{notes}</td>'
        shown += f'<tr>{cells}</tr>'
    title = f'<figcaption>{_inline(diagram.title)}</figcaption>' if diagram.title != "" else ""
    return f'<figure>{title}<table class="diagram"><colgroup>{columns}</colgroup>{shown}</table></figure>'


#----------------------------------------------------------------------
# Markdown 글 → HTML 파일 내용
# -in : text = Markdown 글
# -option : finder = PictureFinder (넣어도 되는 그림 찾기. None 이면 차트 · 그림 · 도식 줄을 글로 남김)
# -out: data:bytes (UTF-8. 틀린 차트 · 없는 그림 · HTML 을 통째로 적은 글이면 ContentError)
#----------------------------------------------------------------------
def markdown_to_html(text:str, finder=None)->bytes:
    if looks_like_html(text):
        raise ContentError("HTML 태그로 쓰지 말고 Markdown 글(#, -, |)로 적어 다시 부르세요. 프로그램이 .html 로 바꿉니다.")
    blocks = parse_markdown(text=text)
    if finder is not None:
        blocks = find_extras(blocks)
    title = next((block.text for block in blocks if isinstance(block, Heading)), "문서").replace("**", "")
    body:list = []
    items:list = []                             # 이어진 목록 항목들 (다른 블록이 나오면 한꺼번에 적음)
    for block in blocks + [None]:
        if isinstance(block, ListItem):
            items.append(block)
            continue
        if len(items) > 0:
            body.append(_list(items))
            items = []
        if isinstance(block, Heading):
            body.append(f'<h{block.level}>{_inline(block.text)}</h{block.level}>')
        elif isinstance(block, Paragraph):
            shown = _lines(block.lines)
            body.append(shown if shown.startswith("<pre>") else f"<p>{shown}</p>")
        elif isinstance(block, Table):
            body.append(_table(block.rows))
        elif isinstance(block, Chart):
            body.append(_chart(block))
        elif isinstance(block, Picture):
            body.append(_picture(block, finder=finder))
        elif isinstance(block, Diagram):
            body.append(_diagram(block))
    page = (f'<!DOCTYPE html>\n<html lang="ko">\n<head>\n<meta charset="utf-8">\n<meta http-equiv="Content-Security-Policy" content="{CSP}">\n'
            f'<meta name="viewport" content="width=device-width, initial-scale=1">\n<title>{escape(title)}</title>\n<style>{STYLE}</style>\n</head>\n'
            f'<body>\n<main>\n' + "\n".join(body) + "\n</main>\n</body>\n</html>\n")
    return page.encode("utf-8")
