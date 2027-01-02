#----------------------------------------------------------------------
# 파워포인트 기본 디자인 (DA-009 US12) — 양식을 고르지 않았을 때의 표지 · 본문 · 마무리 장
# - 장마다 글의 모양(글머리 · 차트 · 도식 · 표 · 그림)을 보고 카드 · 숫자 타일 · 절차도로 놓음 => 글이 위에 몰리고 아래가 비지 않게
# - 어느 모양에도 안 들어가는 긴 글은 예전처럼 글자를 줄이고 다음 장으로 이어 감 (pptx_file.py) => 글이 빠지지 않음
# - 글은 더하지 않음. 차트 옆의 합계 · 평균 · 최고 · 증감만 표의 숫자로 계산함
#
# 호출 예시
# writer = DeckWriter(finder=PictureFinder(pictures={}, folders=[]))
# writer.write(text="# 영업 실적\n\n## 매출\n[차트: 막대] 매출\n| 월 | 만원 |\n|---|---|\n| 1월 | 120 |")
# writer.show.save("실적.pptx")
#----------------------------------------------------------------------
import io
import re
from dataclasses import dataclass

from lxml import etree
from pptx.enum.chart import XL_LABEL_POSITION               # pip install python-pptx
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.opc.constants import RELATIONSHIP_TYPE
from pptx.oxml.ns import qn
from pptx.util import Pt

from .diagram import Diagram
from .md_blocks import Table, split_bold
from .pptx_cards import CARD, CARD_LINE, GAP, SOFT, TILE_HEIGHT, Item, draw_tiles, plan_callout, plan_cards, plan_flow, plan_strip, plan_tree, read_items, styled_runs, summarize_chart
from .pptx_extras import AI_MADE_TEXT, Chart, Picture
from .pptx_file import (BODY_WIDTH, CELL_PADDING, LEFT, LINE_HEIGHT, SLIDE_HEIGHT, SLIDE_WIDTH, TABLE_SIZES, _cells_height, _column_widths, _join_short, _lay_out,
                        _line_count, _Piece, _plain, _PptxWriter, _Row, _Section, _Space, _split_sections)
from .pptx_icons import draw_icon, pick_icon
from .pptx_prose import reshape_sections, split_sentences
from .pptx_shapes import DECORATION, DRAWING, THEME_COLORS, Box, Para, Run, add_box, color_xml, paint, text_height, write_text

__all__ = ["DeckWriter"]

#----------------------------------------------------------------------
# 전역 변수들 선언 (길이는 pt)
#----------------------------------------------------------------------
HEAD_TOP, HEAD_SIZE = 24, 40                  # 제목 앞 아이콘의 자리와 크기
LEAD_TOP = 72                                 # 핵심 문장
BODY_TOP, BODY_BOTTOM = 90, 490
FOOT_TOP = 504
TITLE_SIZES = [28, 24, 20, 16]
COVER_TITLE_SIZES = [44, 38, 32, 26, 20]
PICTURE_LEFT = 480                            # 표지 그림이 시작하는 자리
COVER_NAMES = re.compile(r"^(?:표지|타이틀|제목)(?:\s*(?:장|페이지|슬라이드))?$")
CHAPTER_MARK = re.compile(r"^제\s*\d+\s*장\s*[:.\-–]\s*(?=\S)")          # [bong][2027-01-01] 슬라이드 제목 앞의 장 번호 (DA-009 US13)
COVER_LINE = re.compile(r"^(?:(?:발표|작성|보고|제출)?\s*(?:일|일자|날짜|자|자명|부서|기관)|소속|대상|부서|장소)\s*[:：]\s*.{1,40}$|^\d{4}\s*[-.년].{0,16}$")
THANKS_NAMES = re.compile(r"감사|질의|질문|Q\s*&\s*A", re.IGNORECASE)           # [bong][2027-01-01] 이미 인사로 끝나는 글 (US14)
MIN_DECK_SECTIONS = 3                         # 항목이 이보다 적으면 짧은 자료라 인사 장을 붙이지 않음
CLOSING_NAMES = re.compile(r"마무리|결론|감사|맺음말|질의|질문|Q\s*&\s*A|마치며", re.IGNORECASE)
SUMMARY_NAMES = re.compile(r"결론")           # [bong][2027-01-01] 맺음으로 그리되 그 뒤에 인사 장이 따로 붙는 것 (US18)
# [bong][2027-01-01] 차례가 아닌데 '흐름' 으로 적은 도식 => 화살표 대신 나란한 카드로 (US18)
SIDE_BY_SIDE = re.compile(r"방향|구성|특징|분야|요소|유형|종류|강점|가치|원칙|전략")
IN_ORDER = re.compile(r"단계|절차|과정|순서|흐름|로드맵|일정|프로세스|추진")
UNIT_NOTE = re.compile(r"\s*(\(\s*단위\s*[:：][^)]*\))\s*$")
MAX_COVER_LINES = 5
VISUALS = (Table, Chart, Diagram, Picture)
TOTAL_ROW = re.compile(r"^(?:합계|총계|계|소계|총합|평균|전체)")
NUMBER_CELL = re.compile(r"^[₩$€]?\s*[+\-−]?\d[\d,.]*\s*\D{0,4}$")


# 단락의 첫 문장 (글머리면 '')
def _first_sentence(section:_Section)->str:
    first = next((part for part in section.parts if isinstance(part, list)), None)          # [bong][2027-01-01] 차트가 앞에 있어도 그 아래의 첫 문장 (US18)
    if not isinstance(first, list) or len(first) == 0 or first[0].level >= 0 or first[0].is_heading:
        return ""
    return _plain(split_sentences(first[0].runs)[0]).strip() if _plain(first[0].runs).strip() != "" else ""        # [bong][2027-01-01] 문단이면 첫 문장만 (US18)


# 숫자 칸인지 => '[확인 필요]' 나 '1,000 / 500' 이 한 줄 섞여도 숫자 칸으로 봄 ([bong][2027-01-01] DA-009 US13)
def _is_number_column(cells:list)->bool:
    values = [cell.replace("**", "").strip() for cell in cells]
    values = [value for value in values if value not in ["", "-", "[확인 필요]"]]
    return len(values) > 0 and all(NUMBER_CELL.match(part.strip()) for value in values for part in value.split(" / "))


# 첫 문장과 그 아래의 글 -in : rows = [_Row, …]
def _cut_lead(rows:list)->tuple[list, list]:
    has_lead = len(rows) > 0 and rows[0].level < 0 and not rows[0].is_heading
    return (rows[:1], rows[1:]) if has_lead else ([], rows)


# 글자만 견줌 ('영업 절차' 와 '영업절차' 는 같음)
def _squeeze(text:str)->str:
    return re.sub(r"[\s\W]", "", text)


# [bong][2027-01-01] 내용을 놓을 자리 => 회사 양식은 장의 크기와 제목 자리가 저마다 다름 (DA-009 US13)
@dataclass
class _Area:
    left:float = LEFT
    width:float = BODY_WIDTH
    lead_top:float = LEAD_TOP                 # 핵심 문장이 시작하는 높이
    top:float = BODY_TOP                      # 핵심 문장이 없을 때 본문이 시작하는 높이
    bottom:float = BODY_BOTTOM


class DeckWriter(_PptxWriter):

    def _open(self):
        super()._open()
        self.area = _Area()
        self.space = _Space(left=LEFT, top=BODY_TOP, width=BODY_WIDTH, height=BODY_BOTTOM - BODY_TOP)
        self.deck_title:str = ""
        self.card_pages:int = 0                             # 카드만 있는 장의 수 => 세 가지 모양을 번갈아 씀

    #------------------------------------------------------------------
    # 마스터에 색 한 벌과 쪽 번호 자리를 더함
    #------------------------------------------------------------------
    def _set_design(self):
        super()._set_design()
        master = self.show.slide_master
        theme = master.part.part_related_by(RELATIONSHIP_TYPE.THEME)
        root = etree.fromstring(theme.blob)
        scheme = root.find(".//" + qn("a:clrScheme"))
        scheme.set("name", "deepagent")
        for name, value in THEME_COLORS.items():
            one = scheme.find(qn("a:" + name))
            for child in list(one):
                one.remove(child)
            etree.SubElement(one, qn("a:srgbClr")).set("val", value)
        theme._blob = etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True)
        for owner in [master] + list(self.show.slide_layouts):
            for shape in owner.placeholders:
                if "sldNum" in str(shape._element.find(".//" + qn("p:ph")).get("type")):
                    self._place(shape, SLIDE_WIDTH - LEFT - 80, FOOT_TOP, 80, 20)
                elif shape.placeholder_format.idx == 0 and owner is not self.show.slide_layouts[0]:
                    self._place(shape, LEFT + HEAD_SIZE + 12, HEAD_TOP, BODY_WIDTH - HEAD_SIZE - 12, HEAD_SIZE)
        color = master._element.find(".//" + qn("p:titleStyle") + "//" + qn("a:srgbClr"))           # 제목도 테마 색으로
        color.getparent().replace(color, etree.fromstring(f'<a:schemeClr xmlns:a="{DRAWING}" val="tx2"/>'))

    # 그라데이션 배경 (슬라이드의 배경으로 => 도형을 고를 때 걸리지 않음)
    def _set_background(self, slide, colors:tuple):
        xml = (f'<p:bg xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" xmlns:a="{DRAWING}"><p:bgPr><a:gradFill rotWithShape="1"><a:gsLst>'
               f'<a:gs pos="0">{color_xml(colors[0])}</a:gs><a:gs pos="100000">{color_xml(colors[1])}</a:gs></a:gsLst><a:lin ang="2700000" scaled="0"/></a:gradFill><a:effectLst/></p:bgPr></p:bg>')
        slide._element.find(qn("p:cSld")).insert(0, etree.fromstring(xml))

    ###################################################################################################
    # 표지 · 마무리
    ###################################################################################################
    # 어두운 장의 꾸밈 => 큰 고리와 옅은 아이콘
    def _add_rings(self, slide, icon:str):
        for left, top, size, strength in [(600, -90, 460, 7), (680, 150, 330, 9), (560, 330, 190, 6)]:
            ring = add_box(slide, "donut", Box(left, top, size, size), fill=f"FFFFFF@{strength}", name=f"{DECORATION}고리")
            ring.adjustments[0] = 0.12
        draw_icon(slide, icon, left=770, top=240, size=150, color="FFFFFF@45", line_width=4)

    #------------------------------------------------------------------
    # 표지 -in : subtitle = [_Row, …], picture = (Picture, PictureData) | None
    #------------------------------------------------------------------
    def add_cover(self, title:str, subtitle:list, picture:tuple | None=None):
        slide = self.show.slides.add_slide(self.show.slide_layouts[0])
        self._set_background(slide, ("tx2", "accent1-45" if picture is None else "tx2"))
        if picture is not None:
            self._add_cover_picture(slide, picture=picture[0], data=picture[1])
        else:
            self._add_rings(slide, icon=pick_icon([title], used=set()))
        width = (PICTURE_LEFT if picture is not None else 640) - LEFT - 16

        # 1) 제목 => 아래 끝을 맞추고 그 밑에 강조선
        size = next((one for one in COVER_TITLE_SIZES if text_height([Para([Run(title, one, is_bold=True)])], width) <= 190), COVER_TITLE_SIZES[-1])
        head = slide.shapes.title
        self._place(head, LEFT, 84, width, 196)
        write_text(head, [Para([Run(title, size, "FFFFFF", is_bold=True)])], anchor="b")
        add_box(slide, "rect", Box(LEFT, 296, 72, 5), fill=("accent4+20", "accent4", 0), name=f"{DECORATION}강조선")

        # 2) 부제
        under = slide.placeholders[1]
        if len(subtitle) == 0:
            under._element.getparent().remove(under._element)
        else:
            paras:list = []
            for index, row in enumerate(subtitle):
                is_first = index == 0 and ":" not in _plain(row.runs)
                text_size, color = (20, "FFFFFF") if is_first else (15, "D5DEEE")
                runs = [Run(("" if row.marker in ["", "•"] else row.marker + " ") + text if place == 0 else text, text_size, color, is_bold=is_bold) for place, (text, is_bold) in enumerate(row.runs)]
                paras.append(Para(runs, after=10 if is_first else 4))
            self._place(under, LEFT, 314, width, 170)
            write_text(under, paras)
        # 3) 꾸밈은 글 뒤로
        tree = slide.shapes._spTree
        texts = [shape._element for shape in slide.placeholders]
        for element in texts:
            tree.remove(element)
            tree.append(element)

    # 표지 오른쪽을 채우는 그림 => 왼쪽만 잘라 오른쪽 아래의 'AI 생성' 표시가 남게 함
    def _add_cover_picture(self, slide, picture:Picture, data):
        width = SLIDE_WIDTH - PICTURE_LEFT
        shape = slide.shapes.add_picture(io.BytesIO(data.data), Pt(PICTURE_LEFT), 0, Pt(width), Pt(SLIDE_HEIGHT))
        wanted, real = width / SLIDE_HEIGHT, data.width / data.height
        if real > wanted:
            shape.crop_left = 1 - wanted / real
        else:
            shape.crop_top = 1 - real / wanted
        self._name_picture(shape, picture=picture, data=data)
        add_box(slide, "rect", Box(PICTURE_LEFT, 0, 150, SLIDE_HEIGHT), fill=("tx2", "tx2@0", 0), name=f"{DECORATION}그림 가장자리")

    def _name_picture(self, shape, picture:Picture, data):
        shape.name = f'그림: {picture.name}'
        alt_text = picture.description or picture.name
        if data.is_ai_made:                                 # 넣을 때 파일 정보가 지워지므로 여기에도 표시 (DA-045 FR-018)
            alt_text = f'{AI_MADE_TEXT} — {alt_text}'
        shape._element.nvPicPr.cNvPr.set("descr", alt_text)

    # 마무리 장 -in : rows = 그 장의 글
    def _add_closing(self, title:str, rows:list):
        slide = self.show.slides.add_slide(self.show.slide_layouts[5])
        self._set_background(slide, ("tx2", "accent1-45"))
        for left, top, size in [(-120, -140, 380), (700, 280, 400)]:
            ring = add_box(slide, "donut", Box(left, top, size, size), fill="FFFFFF@6", name=f"{DECORATION}고리")
            ring.adjustments[0] = 0.12
        add_box(slide, "ellipse", Box(SLIDE_WIDTH / 2 - 36, 92, 72, 72), fill="FFFFFF@14", name=f"{DECORATION}동그라미")
        draw_icon(slide, pick_icon([title, " ".join(_plain(row.runs) for row in rows)], used=set()), left=SLIDE_WIDTH / 2 - 18, top=110, size=36, color="FFFFFF")
        head = slide.shapes.title
        self._place(head, LEFT, 176, BODY_WIDTH, 70)
        write_text(head, [Para([Run(title, 36 if len(title) <= 20 else 24, "FFFFFF", is_bold=True)], align="ctr")], anchor="ctr")
        slide.shapes._spTree.append(head._element)
        add_box(slide, "rect", Box(SLIDE_WIDTH / 2 - 36, 256, 72, 4), fill=("accent4+20", "accent4", 0), name=f"{DECORATION}강조선")
        paras = []
        for row in rows:
            mark = "" if row.marker in ["", "•"] else row.marker + " "
            paras.append(Para([Run(mark, 18, "D5DEEE")] * (mark != "") + [Run(text, 18, "FFFFFF" if is_bold else "D5DEEE", is_bold=is_bold) for text, is_bold in row.runs], after=8, align="ctr"))
        body = slide.shapes.add_textbox(Pt(120), Pt(278), Pt(720), Pt(200))
        body.name = "마무리 글"
        write_text(body, paras)
        self._finish_page(slide)

    ###################################################################################################
    # 본문 장의 틀
    ###################################################################################################
    def _new_page(self, title:str, has_text:bool):
        slide = self.show.slides.add_slide(self.show.slide_layouts[1 if has_text else 5])
        head = slide.shapes.title
        if title == "":
            head._element.getparent().remove(head._element)
            return slide
        # 1) 제목과 그 앞의 아이콘
        add_box(slide, "roundRect", Box(LEFT, HEAD_TOP, HEAD_SIZE, HEAD_SIZE), fill=("accent1", "tx2", 45), name=f"{DECORATION}제목 바탕", round_size=9)
        draw_icon(slide, pick_icon([title], used=set()), left=LEFT + 9, top=HEAD_TOP + 9, size=HEAD_SIZE - 18, color="FFFFFF")
        width = BODY_WIDTH - HEAD_SIZE - 12
        size = next((one for one in TITLE_SIZES if _line_count(text=title, size=one * 1.05, width=width) * one * LINE_HEIGHT <= HEAD_SIZE), TITLE_SIZES[-1])
        write_text(head, [Para([Run(title, size, "tx2", is_bold=True)])], anchor="ctr")
        # 2) 바닥글
        add_box(slide, "rect", Box(LEFT, FOOT_TOP - 4, BODY_WIDTH, 0.75), fill="E3E8F0", name=f"{DECORATION}바닥선")
        if self.deck_title != "":
            foot = slide.shapes.add_textbox(Pt(LEFT), Pt(FOOT_TOP), Pt(640), Pt(20))
            foot.name = f"{DECORATION}바닥글"
            shown = self.deck_title if len(self.deck_title) <= 50 else self.deck_title[:49] + "…"
            write_text(foot, [Para([Run(shown, 10, "94A3B8", is_italic=True)])], anchor="ctr")
        return slide

    # 글 넣기 => 이어 쓰는 긴 장도 강조색을 같이 씀
    def _fill(self, paragraph, runs:list, size:int, color=None, is_bold:bool=False):
        super()._fill(paragraph, runs=runs, size=size, color=color, is_bold=is_bold)
        if color is None:
            for run in paragraph._p.iter(qn("a:rPr")):
                name = "accent1-25" if run.get("b") == "1" else "tx1"
                if run.find(qn("a:solidFill")) is None:
                    run.insert(0, etree.fromstring(f'<a:solidFill xmlns:a="{DRAWING}">{color_xml(name)}</a:solidFill>'))

    ###################################################################################################
    # 차트 · 표 · 그림
    ###################################################################################################
    #------------------------------------------------------------------
    # 차트 => 흰 카드 위에, 막대는 위에서 아래로 옅어지는 색 · 부드러운 그림자, 가장 큰 막대만 짙게
    #------------------------------------------------------------------
    def _add_chart(self, slide, chart:Chart, top:float, height:float):
        add_box(slide, "roundRect", Box(self.space.left, top, self.space.width, height), fill=CARD, name=f"{DECORATION}차트 바탕", line=CARD_LINE, has_shadow=True)
        whole = self.space
        self.space = _Space(left=whole.left + 10, top=whole.top, width=whole.width - 20, height=whole.height)
        super()._add_chart(slide, chart=chart, top=top + 8, height=height - 16)
        self.space = whole
        shown = list(slide.shapes)[-1].chart
        self._align_chart_title(shown)
        plot = shown.plots[0]
        point_count = len(chart.categories) * len(chart.series)
        if chart.kind == "원":
            for index in range(len(chart.categories)):
                color = f"accent{index + 1}" if index < 5 else ["64748B", "F2A600", "EC4647"][index - 5]
                paint(plot.series[0].points[index].format.fill._xPr, fill=(f"{color}+15" if index < 5 else color, color), line=("FFFFFF", 2), has_shadow=True)
            plot.data_labels.font.bold = True
            return
        #---------------------------------------------------------------
        values = [value for value in chart.series[0].values if value is not None]
        for index, one in enumerate(plot.series):
            color = f"accent{index % 5 + 1}"
            settings = one.format.fill._xPr
            if chart.kind == "선":
                paint(settings, fill=None, line=(color, 3.25), has_shadow=True)
                settings.remove(settings.find(qn("a:noFill")))
                paint(one.marker.format.fill._xPr, fill="FFFFFF", line=(color, 2.25))
                one.marker.size = 9
                continue
            is_flat = 0 if chart.kind == "가로막대" else 90
            paint(settings, fill=(f"{color}+30", color, is_flat) if len(plot.series) > 1 else (f"{color}+70", f"{color}+50", is_flat))          # [bong][2027-01-01] 나머지는 옅게, 하나만 또렷하게 (US18)
            if len(plot.series) == 1 and values.count(max(values)) == 1:
                best = chart.series[0].values.index(max(values))
                paint(one.points[best].format.fill._xPr, fill=(f"{color}+15", color, is_flat), has_shadow=True)
        if point_count <= 12:                               # 값을 막대 위에 적었으므로 세로축은 지움
            shown.value_axis.visible = False
            shown.value_axis.has_major_gridlines = False      # [bong][2027-01-01] 값이 적혀 있으니 눈금선은 군더더기 (US18)
            highest = max(value for one in chart.series for value in one.values if value is not None)
            if highest > 0:
                shown.value_axis.maximum_scale = highest * 1.12            # 가장 큰 막대의 값이 제목에 닿지 않게
            plot.data_labels.font.bold, plot.data_labels.font.size = True, Pt(14)
            plot.data_labels._element.find(qn("c:txPr") + "/" + qn("a:bodyPr")).set("wrap", "none")          # '1,200만 원' 이 두 줄로 꺾이지 않게
            if chart.kind == "선":
                plot.data_labels.position = XL_LABEL_POSITION.ABOVE
        if chart.kind != "선":
            plot.gap_width = 70 if len(chart.categories) > 3 else 110 if len(chart.categories) == 3 else 170         # [bong][2027-01-01] 둘뿐인 막대가 벽처럼 넓어지지 않게 (US18)

    #------------------------------------------------------------------
    # [bong][2027-01-01] 차트 제목 => 왼쪽 위에, '(단위: 억 원)' 은 작고 옅게 (DA-009 US18)
    #------------------------------------------------------------------
    def _align_chart_title(self, chart):
        if not chart.has_title:
            return
        paragraph = chart.chart_title.text_frame.paragraphs[0]
        title = "".join(run.text for run in paragraph.runs)
        unit = UNIT_NOTE.search(title)
        for run in list(paragraph.runs):
            run._r.getparent().remove(run._r)
        pieces = [(title if unit is None else title[:unit.start()], 16 if len(title) <= 24 else 14, "tx2", True)] + ([] if unit is None else [("  " + unit.group(1), 11, SOFT, False)])
        for text, size, color, is_bold in pieces:
            run = paragraph.add_run()
            run.text, run.font.size, run.font.bold = text, Pt(size), is_bold
            run._r.get_or_add_rPr().insert(0, etree.fromstring(f'<a:solidFill xmlns:a="{DRAWING}">{color_xml(color)}</a:solidFill>'))
        shape = chart.chart_title._element
        layout = shape.find(qn("c:layout"))
        if layout is None:                                  # 차례가 정해져 있음 : 글(c:tx) → 자리(c:layout) → 겹침(c:overlay)
            layout = etree.Element(qn("c:layout"))
            shape.find(qn("c:tx")).addnext(layout)
        for one in list(layout):
            layout.remove(one)
        layout.append(etree.fromstring('<c:manualLayout xmlns:c="http://schemas.openxmlformats.org/drawingml/2006/chart"><c:xMode val="edge"/><c:yMode val="edge"/>'
                                       '<c:x val="0.02"/><c:y val="0.025"/></c:manualLayout>'))

    # 표 => 짙은 머리줄 · 가는 가로줄, 숫자 칸은 오른쪽 맞춤, 합계 줄은 굵게
    def _add_table(self, slide, piece:_Piece, top:float, has_header:bool):
        rows = piece.content
        graphic = slide.shapes.add_table(len(rows), len(rows[0]), Pt(self.space.left), Pt(top), Pt(self.space.width), Pt(piece.height))
        graphic.name = "표"
        table = graphic.table
        table.first_row, table.first_col, table.horz_banding = has_header, not has_header, False
        style = graphic._element.find(".//" + qn("a:tableStyleId"))
        if style is not None:
            style.text = "{2D5ABB26-0587-4C30-8999-92F81FD0307C}"                # '스타일 없음' => 아래에서 직접 칠함
        heights = [_cells_height(cells, piece.widths, piece.size) for cells in rows]
        extra = max(piece.height - sum(heights), 0) / len(rows)
        body = rows[1:] if has_header else rows
        is_number = [len(body) > 0 and _is_number_column([row[column] for row in body]) and (column > 0 or len(rows[0]) == 1) for column in range(len(rows[0]))]
        for index, width in enumerate(piece.widths):
            table.columns[index].width = Pt(width)
        for row_index, cells in enumerate(rows):
            table.rows[row_index].height = Pt(heights[row_index] + extra)
            is_head = has_header and row_index == 0
            is_total = not is_head and TOTAL_ROW.match(cells[0].replace("**", "").strip()) is not None and row_index == len(rows) - 1
            for column_index, text in enumerate(cells):
                cell = table.cell(row_index, column_index)
                cell.margin_left = cell.margin_right = Pt(CELL_PADDING)
                cell.margin_top = cell.margin_bottom = Pt(CELL_PADDING / 2)
                cell.vertical_anchor = MSO_ANCHOR.MIDDLE
                is_name = column_index == 0
                fill = "tx2" if is_head else "accent1+85" if is_total or is_name and not has_header else "F7F9FC" if row_index % 2 == 0 else "FFFFFF"
                self._paint_cell(cell, fill=fill, line="tx2" if is_head else "D9E0EA")
                paragraph = cell.text_frame.paragraphs[0]
                if is_number[column_index] and not (is_name and not has_header):
                    paragraph.alignment = PP_ALIGN.RIGHT
                color = "FFFFFF" if is_head else "tx2" if is_name or is_total else "374151"
                for one in styled_runs(split_bold(text), size=piece.size, color=color, accent="FFFFFF" if is_head else "accent1-25"):
                    is_plain_number = is_number[column_index] and not is_total and not is_head              # 숫자 칸 전체가 굵어지지 않게
                    run = paragraph.add_run()
                    run.text = one.text
                    run.font.size = Pt(one.size)
                    run.font.bold = is_head or is_total or is_name or one.is_bold and not is_plain_number
                    run.font.italic = one.is_italic
                    shown = color if is_plain_number and not one.is_italic else one.color          # [확인 필요] 의 눈에 띄는 색은 그대로
                    run._r.get_or_add_rPr().insert(0, etree.fromstring(f'<a:solidFill xmlns:a="{DRAWING}">{color_xml(shown)}</a:solidFill>'))

    def _paint_cell(self, cell, fill:str, line:str):
        settings = cell._tc.get_or_add_tcPr()
        for one in list(settings):
            settings.remove(one)
        for side in ["lnL", "lnR", "lnT"]:
            settings.append(etree.fromstring(f'<a:{side} xmlns:a="{DRAWING}" w="0"><a:noFill/></a:{side}>'))
        settings.append(etree.fromstring(f'<a:lnB xmlns:a="{DRAWING}" w="9525"><a:solidFill>{color_xml(line)}</a:solidFill></a:lnB>'))
        settings.append(etree.fromstring(f'<a:solidFill xmlns:a="{DRAWING}">{color_xml(fill)}</a:solidFill>'))

    # 그림 => 비율 그대로 자리 가운데에. 설명은 아래에 기울임으로
    def _draw_picture(self, slide, picture:Picture, data, box:Box):
        caption = [Para([Run(picture.description, 12, SOFT, is_italic=True)], align="ctr")] if picture.description != "" else []
        caption_height = text_height(caption, box.width) + 8 if len(caption) > 0 else 0
        room = box.height - caption_height
        width = min(box.width, room * data.width / data.height, data.width * 0.75 * 2)                    # 작은 그림을 두 배보다 크게 늘리지 않음
        height = width * data.height / data.width
        left, top = box.left + (box.width - width) / 2, box.top + (room - height) / 2
        add_box(slide, "rect", Box(left - 4, top - 4, width + 8, height + 8), fill="FFFFFF", name=f"{DECORATION}액자", line=CARD_LINE, has_shadow=True)
        shape = slide.shapes.add_picture(io.BytesIO(data.data), Pt(left), Pt(top), Pt(width), Pt(height))
        self._name_picture(shape, picture=picture, data=data)
        if len(caption) > 0:
            text = slide.shapes.add_textbox(Pt(box.left), Pt(top + height + 8), Pt(box.width), Pt(caption_height - 8))
            text.name = "그림 설명"
            write_text(text, caption)

    ###################################################################################################
    # 한 장 짜기
    ###################################################################################################
    #------------------------------------------------------------------
    # 단락 → 눈에 띄는 것(차트 · 표 · 도식 · 그림)이 하나씩 든 묶음들
    # -out: [(visual | None, 글 [_Row, …], 원래 parts), …]
    #------------------------------------------------------------------
    def _split_parts(self, parts:list)->list[tuple]:
        chunks:list = [[None, [], []]]
        for part in parts:
            if isinstance(part, VISUALS):
                if chunks[-1][0] is not None:
                    chunks.append([None, [], []])
                chunks[-1][0] = part
            else:
                chunks[-1][1].extend(part)
            chunks[-1][2].append(part)
        return chunks

    #------------------------------------------------------------------
    # 한 장에 담아 보기
    # -in : title = 슬라이드 제목, visual · rows = _split_parts 의 한 묶음
    # -out: 그렸는지 (False 이면 아무것도 만들지 않음 => 부르는 쪽이 이어 쓰기로)
    #------------------------------------------------------------------
    def _compose(self, title:str, visual, rows:list)->bool:
        found = read_items(rows)
        if found is None or title == "" or any(row.marker == "" and row.level < 0 and "\t" in _plain(row.runs) for row in rows):
            return False
        lead, items, tail = found
        if lead is not None and visual is None and len(items) == 0:            # 한 문장뿐인 장
            lead, items, tail = None, [Item(runs=lead.runs)] + [Item(runs=row.runs) for row in tail], []

        # 1) 제목 아래의 핵심 문장
        area = self.area
        lead_paras, top = [], area.top
        if lead is not None:
            lead_paras = [Para(styled_runs(lead.runs, size=17, color="accent1-25", accent="accent1-25", is_italic=True))]
            lead_height = text_height(lead_paras, area.width)
            top = area.lead_top + lead_height + 12
        box = Box(area.left, top, area.width, area.bottom - top)

        # 2) 맺는 말은 맨 아래 띠로
        callout = None
        if len(tail) > 0:
            callout = plan_callout(tail, left=area.left, width=area.width, most=110)
            if callout is None:
                return False
            box.height -= callout[0] + GAP

        # 3) 본문
        side_panel = None
        if visual is None:
            used = {pick_icon([title], used=set())}
            draw = None
            if self.card_pages % 3 == 2 and lead is not None and 2 <= len(items) <= 4:
                panel_width = min(264, area.width * 0.31)
                side_panel = Box(area.left, area.top, panel_width, box.top + box.height - area.top)
                draw = plan_cards(items, Box(area.left + panel_width + GAP, area.top, area.width - panel_width - GAP, side_panel.height), used=used)
            if draw is None:
                side_panel = None
                draw = plan_cards(items, box, prefers_columns=self.card_pages % 3 == 1, used=used)
        elif isinstance(visual, Chart):
            draw = self._plan_chart(visual, items, box)
        elif isinstance(visual, Diagram):
            draw = self._plan_diagram(visual, items, box, title=title)
        elif isinstance(visual, Table):
            draw = self._plan_table(visual, items, box)
        else:
            draw = self._plan_picture(visual, items, box)
        if draw is None:
            return False

        # 4) 모두 들어가면 그림
        slide = self._new_page(title=title, has_text=False)
        if side_panel is not None:
            self._add_side_panel(slide, box=side_panel, icon=pick_icon([title], used=set()), lead=lead)
        elif lead is not None:
            shape = slide.shapes.add_textbox(Pt(area.left), Pt(area.lead_top), Pt(area.width), Pt(lead_height))
            shape.name = "핵심 문장"
            write_text(shape, lead_paras)
        draw(slide)
        if callout is not None:
            callout[1](slide, area.bottom - callout[0])
        self._finish_page(slide)
        self.card_pages += 1 if visual is None else 0
        return True

    # 핵심 문장을 크게 적은 왼쪽의 짙은 판
    def _add_side_panel(self, slide, box:Box, icon:str, lead):
        panel = add_box(slide, "roundRect", box, fill=("accent1-35", "tx2", 60), name="핵심 문장", has_shadow=True)
        draw_icon(slide, icon, left=box.left + box.width - 150, top=box.top + box.height - 150, size=130, color="FFFFFF@10", line_width=5)
        add_box(slide, "rect", Box(box.left + 24, box.top + 34, 44, 4), fill=("accent4+20", "accent4", 0), name=f"{DECORATION}강조선")
        size = next((one for one in [24, 21, 18, 16] if text_height([Para([Run(_plain(lead.runs), one, is_bold=True)])], box.width - 48) <= box.height - 90), 14)
        write_text(panel, [Para([Run(text, size, "FFFFFF", is_bold=True) for text, _ in lead.runs])], margins=(24, 54, 24, 20))

    # 차트 : 위에 숫자 타일, 아래 왼쪽에 차트 · 오른쪽에 설명
    def _plan_chart(self, chart:Chart, items:list, box:Box):
        tiles = summarize_chart(chart)
        top = box.top + (TILE_HEIGHT + GAP if len(tiles) > 0 else 0)
        height = box.top + box.height - top
        if height < 170:
            return None
        chart_width, side = box.width, None
        if len(items) > 0:
            for chart_width in [box.width * part for part in ([0.59, 0.51, 0.44] if len(chart.categories) > 2 else [0.5, 0.44])]:             # 설명이 길면 차트를 조금 좁힘
                side = plan_cards(items, Box(box.left + chart_width + GAP, top, box.width - chart_width - GAP, height), is_narrow=True)
                if side is not None:
                    break
        strip = None
        if len(items) > 0 and side is None:                 # 옆에 안 들어가면 아래로
            chart_width = box.width
            strip = plan_strip(items, left=box.left, width=box.width, most=height - 190)
            if strip is None:
                return None

        def draw(slide):
            if len(tiles) > 0:
                draw_tiles(slide, tiles, left=box.left, top=box.top, width=box.width)
            whole = self.space
            self.space = _Space(left=box.left, top=top, width=chart_width, height=height)
            self._add_chart(slide, chart=chart, top=top, height=height - (strip[0] + GAP if strip is not None else 0))
            self.space = whole
            if side is not None:
                side(slide)
            if strip is not None:
                strip[1](slide, top + height - strip[0])
        return draw

    # 도식 : 자리를 채우고, 설명은 아래 낮은 카드로
    def _plan_diagram(self, diagram:Diagram, items:list, box:Box, title:str):
        strip = plan_strip(items, left=box.left, width=box.width, most=box.height * 0.45) if len(items) > 0 else None
        if len(items) > 0 and strip is None:
            return None
        name = diagram.title
        is_same = name == "" or _squeeze(name) in _squeeze(title)              # 슬라이드 제목과 같은 말은 두 번 적지 않음
        head = 0 if is_same else 30
        room = box.height - head - (strip[0] + GAP if strip is not None else 0)
        plan = plan_flow if diagram.kind == "흐름" else plan_tree
        is_parallel = diagram.kind == "흐름" and SIDE_BY_SIDE.search(name or title) is not None and IN_ORDER.search(name or title) is None
        drawn = self._plan_parallel(diagram, left=box.left, width=box.width, most=room) if is_parallel else None
        drawn = drawn or plan(diagram, left=box.left, width=box.width, most=room)
        if drawn is None:
            return None
        used = drawn[0] + head + (strip[0] + GAP if strip is not None else 0)
        spare = box.height - used

        def draw(slide):
            has_notes = any(len(one.notes) > 0 for one in diagram.boxes)
            top = box.top + (min(spare / 3, 36) if has_notes or strip is not None else spare * 0.4)          # 이름뿐인 작은 도식은 가운데쯤에
            if not is_same:
                shape = slide.shapes.add_textbox(Pt(box.left), Pt(top), Pt(box.width), Pt(24))
                shape.name = "도식 제목"
                write_text(shape, [Para([Run(name, 16, "accent1-25", is_bold=True)])], anchor="ctr")
            drawn[1](slide, top + head)
            if strip is not None:
                strip[1](slide, min(top + head + drawn[0] + GAP + min(spare / 3, 24), box.top + box.height - strip[0]))
        return draw

    # [bong][2027-01-01] 차례가 없는 것들 => 번호 · 화살표 없는 나란한 카드 (DA-009 US18) -out: plan_flow 와 같음
    def _plan_parallel(self, diagram:Diagram, left:float, width:float, most:float):
        if not 2 <= len(diagram.boxes) <= 5 or any(len(one.notes) == 0 for one in diagram.boxes):
            return None
        items = [Item(head=one.text, runs=[(one.notes[0], False)], notes=[_Row(runs=[(note, False)], level=0, marker="•") for note in one.notes[1:]]) for one in diagram.boxes]
        height = min(most, 300)
        if plan_cards(items, Box(left, 0, width, height), prefers_columns=True) is None:
            return None
        return height, lambda slide, top: plan_cards(items, Box(left, top, width, height), prefers_columns=True)(slide)

    # 표 : 줄을 조금 키워 자리를 채우고, 설명은 아래에
    def _plan_table(self, table:Table, items:list, box:Box):
        strip = plan_strip(items, left=box.left, width=box.width, most=box.height * 0.5) if len(items) > 0 else None
        if len(items) > 0 and strip is None:
            return None
        room = box.height - (strip[0] + GAP if strip is not None else 0)
        columns = max(len(row) for row in table.rows)
        rows = [row + [""] * (columns - len(row)) for row in table.rows]
        widths = _column_widths(rows, box.width)
        fits = []                                           # [(글자 크기, 높이, 줄마다 높이가 같은지), …] 큰 것부터
        for size in TABLE_SIZES:
            heights = [_cells_height(row, widths, size) for row in rows]
            if sum(heights) * 1.08 <= room:
                fits.append((size, sum(heights), max(heights) < min(heights) * 1.2))
        if len(fits) == 0:
            return None
        # [bong][2027-01-01] 한두 줄만 꺾여 키가 들쭉날쭉하면, 조금 작아도 고른 크기로 (DA-009 US13)
        size, needed, _ = next((fit for fit in fits if fit[2] and fit[0] >= fits[0][0] - 3), fits[0])
        height = min(room, max(needed, len(rows) * (58 if strip is None else 46)))
        has_header = getattr(table, "has_header", True)

        def draw(slide):
            self._add_table(slide, piece=_Piece(content=rows, kind="table", size=size, height=height, widths=widths), top=box.top, has_header=has_header)
            if strip is not None:
                strip[1](slide, min(box.top + height + GAP + 6, box.top + box.height - strip[0]))
        return draw

    # 그림 : 글이 있으면 왼쪽에 카드 · 오른쪽에 그림
    def _plan_picture(self, picture:Picture, items:list, box:Box):
        data = self._load(picture)
        if len(items) == 0:
            return lambda slide: self._draw_picture(slide, picture=picture, data=data, box=box)
        cards = None
        for part in [1, 0.82, 0.68]:                        # [bong][2027-01-01] 글이 길면 그림을 줄여서라도 나란히 (DA-009 US13)
            width = box.width * (0.44 if data.width >= data.height else 0.335) * part
            cards = plan_cards(items, Box(box.left, box.top, box.width - width - GAP * 2, box.height))
            if cards is not None:
                break
        if cards is None:
            return None

        def draw(slide):
            cards(slide)
            self._draw_picture(slide, picture=picture, data=data, box=Box(box.left + box.width - width, box.top + 4, width - 4, box.height - 8))
        return draw

    ###################################################################################################
    # 문서 전체
    ###################################################################################################
    #------------------------------------------------------------------
    # 첫 단락이 표지에 들어갈 것인지 => '표지' 라는 단락이나 큰 제목 바로 아래의 짧은 글 · 그림
    # -out: (부제 [_Row, …], 그림 | None, 남은 sections)
    #------------------------------------------------------------------
    def _take_cover(self, title:str, subtitle:list, sections:list)->tuple:
        if title == "" or len(sections) == 0:
            return subtitle, None, sections
        first = sections[0]
        pictures = [part for part in first.parts if isinstance(part, Picture)]
        is_ours = all(self._load(one).is_ai_made for one in pictures)           # 사용자가 붙인 사진은 표지에 맞춰 자르지 않고 제 장에 온전히 넣음
        is_cover = COVER_NAMES.match(first.title.strip()) is not None or first.title == title and is_ours and len(sections) > 1
        rows = [row for part in first.parts if isinstance(part, list) for row in part]
        is_simple = len(pictures) <= 1 and all(isinstance(part, (Picture, list)) for part in first.parts)
        # [bong][2027-01-01] 표지에 둘 그림을 첫 항목 안에 적은 글 => 자료에 그것 하나뿐인 AI 그림이면 표지로. 설명을 붙였어도 꾸밈 그림임 (DA-009 US14)
        all_pictures = [part for section in sections for part in section.parts if isinstance(part, Picture)]
        is_cover_picture = len(all_pictures) == 1 and len(pictures) == 1 and is_ours and len(sections) > 1 and len(rows) > 0
        if is_cover_picture and not is_cover and sum(len(_plain(row.runs)) for row in rows) > 0:
            lifted, lines = pictures[0], [row for row in rows if COVER_LINE.match(_plain(row.runs).strip()) is None]
            if len(lines) > 0:                              # 날짜뿐이면 아래의 표지 규칙이 통째로 올림
                first.parts = [part for part in first.parts if part is not lifted]
                return subtitle, lifted, sections
        # 부제를 '## 부제' 로 적은 글 => 그 아래에 날짜 · 발표자 같은 짧은 줄과 그림뿐이면 표지의 것
        is_date_title = COVER_LINE.match(first.title.strip()) is not None       # '## 발표일: 2027-01-01' 처럼 적은 글
        is_named = is_ours and (len(subtitle) == 0 or is_date_title) and len(rows) + len(pictures) > 0 and all(COVER_LINE.match(_plain(row.runs).strip()) is not None for row in rows)
        if is_named and not is_cover and is_simple and len(first.title) <= 50 and len(sections) > 1 and (len(rows) > 0 or pictures[0].description == "" or is_date_title):
            is_cover = True
            rows = [_Row(runs=[(first.title, False)])] + rows
        is_short = len(subtitle) + len(rows) <= MAX_COVER_LINES and sum(len(_plain(row.runs)) for row in rows) <= 160
        if not (is_cover and is_simple and is_short):
            return subtitle, None, sections
        shown = _squeeze(title)
        rows = [row for row in rows if _squeeze(_plain(row.runs)) != shown]     # 제목을 한 번 더 적은 줄
        # 표지 그림의 설명은 글로 적지 않고 그림의 대체 글로만 남김
        return subtitle + rows, pictures[0] if len(pictures) > 0 else None, sections[1:]

    def _is_closing(self, section:_Section)->bool:
        rows = [row for part in section.parts if isinstance(part, list) for row in part]
        is_text = all(isinstance(part, list) for part in section.parts)
        return CLOSING_NAMES.search(section.title) is not None and len(section.title) <= 30 and is_text and len(rows) <= 4 and sum(len(_plain(row.runs)) for row in rows) <= 220

    # [bong][2027-01-01] 표지에 그림을 놓을 수 있는지 (양식은 자리가 없을 수 있음, DA-009 US14)
    def _can_show_cover(self, title:str, subtitle:list, picture:Picture)->bool:
        return True

    # [bong][2027-01-01] 맨 끝 장 => 마무리 장이 따로 없으면 인사 장을 붙임 (DA-009 US14)
    # -in : has_closing = 마무리 장을 이미 그렸는지, is_deck = 표지와 본문이 갖춰진 발표자료인지
    def _add_ending(self, has_closing:bool, is_deck:bool):
        if is_deck and not has_closing:
            self._add_closing(title="감사합니다", rows=[])

    def write(self, text:str):
        title, subtitle, sections = _split_sections(text)
        subtitle, picture, sections = self._take_cover(title=title, subtitle=subtitle, sections=sections)
        if picture is not None and not self._can_show_cover(title=title, subtitle=subtitle, picture=picture):       # [bong][2027-01-01] 표지에 못 놓는 그림은 글만 있는 첫 장으로 (DA-009 US13)
            places = [section for section in sections if not any(isinstance(part, VISUALS) for part in section.parts) and not self._is_closing(section)]
            (places or sections)[0].parts.append(Picture(name=picture.name))    # 표지 그림의 설명은 글로 적지 않음
            picture = None
        if title != "":
            self.deck_title = title
            self.show.core_properties.title = title[:255]
            self.add_cover(title=title, subtitle=subtitle, picture=(picture, self._load(picture)) if picture is not None else None)
        for section in sections:                            # [bong][2027-01-01] '제1장: 개요' → '개요' ('제1장 총칙' 같은 규정의 장 이름은 그대로, DA-009 US13)
            section.title = CHAPTER_MARK.sub("", section.title)
        sections = reshape_sections(sections)               # [bong][2027-01-01] 보고서처럼 문단으로 적은 항목 → 문장마다 카드 (DA-009 US18)
        section_count = len(sections)
        closing = sections.pop() if title != "" and len(sections) > 1 and self._is_closing(sections[-1]) else None
        self.recap = [(section.title, _first_sentence(section)) for section in sections if section.title != ""]
        for section in _join_short(sections=sections, title=title):
            count = 0                                       # 이 단락으로 만든 장 수
            for visual, rows, parts in self._split_parts(section.parts):
                shown = section.title + (f" ({count + 1})" if count > 0 and section.title != "" else "")
                if self._compose(title=shown, visual=visual, rows=rows):
                    count += 1
                    continue
                # [bong][2027-01-01] 설명까지는 안 들어가면 표 · 차트 한 장 + 설명 카드 한 장 => 한 줄만 넘어간 장이 생기지 않게 (DA-009 US13)
                heads, bodies = _cut_lead(rows)
                if visual is not None and len(bodies) > 0 and parts[-1] is not visual and self._compose(title=shown, visual=visual, rows=heads):
                    count += 1
                    shown = section.title + (f" ({count + 1})" if section.title != "" else "")
                    if self._compose(title=shown, visual=None, rows=bodies):
                        count += 1
                        continue
                    parts = [bodies]
                has_header = all(getattr(part, "has_header", True) for part in parts)
                for pieces in _lay_out(section=_Section(title=section.title, parts=parts), space=self.space, load=self._load):
                    shown = section.title + (f" ({count + 1})" if count > 0 and section.title != "" else "")
                    self.add_page(title=shown, pieces=pieces, has_header=has_header)
                    count += 1
        if closing is not None:
            self._add_closing(title=closing.title, rows=[row for part in closing.parts for row in part])
        has_thanks = len(sections) > 0 and THANKS_NAMES.search(sections[-1].title) is not None
        self._add_ending(has_closing=closing is not None and SUMMARY_NAMES.search(closing.title) is None, is_deck=title != "" and section_count >= MIN_DECK_SECTIONS and not has_thanks)     # [bong][2027-01-01] US14


def _rgb(text:str):
    from pptx.dml.color import RGBColor
    return RGBColor.from_string(text)
