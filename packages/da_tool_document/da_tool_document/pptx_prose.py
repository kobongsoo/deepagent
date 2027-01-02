#----------------------------------------------------------------------
# 파워포인트에 보고서처럼 문단으로 적은 글 다루기 (DA-009 US18)
# - '보고서' 를 파워포인트로 만들면 모델이 워드처럼 '가. 나.' 와 긴 문단으로 적어, 슬라이드가 글로만 찼음
# - 저장 전 : 문단이 많은 장을 찾아(wordy_sections) 한 번 돌려보냄. 저장할 때 : 그래도 남은 문단은 작은 제목마다 한 장, 문장마다 카드 하나로 나눔(reshape_sections)
# - 글을 지어내거나 빼지 않음. 나누고 옮기기만 하고, '한국(87.7%) > 중국(71.8%) > …' 처럼 이미 적힌 숫자만 차트로 그림
#
# 호출 예시
# wordy_sections('# 보고서\n\n## 개요\n긴 문단 …')                      # ['개요']
# sections = reshape_sections(sections)                               # pptx_file._split_sections 의 단락들
#----------------------------------------------------------------------
import re

from .diagram import Diagram
from .md_blocks import Table
from .pptx_cards import MAX_LEAD_CHARS
from .pptx_extras import Chart, Series
from .pptx_file import _plain, _Row, _Section, _split_sections

__all__ = ["find_ranking", "find_trend", "has_hidden_chart", "reshape_sections", "split_sentences", "wordy_sections"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
MAX_PARAGRAPH = 70                            # 결론 한 문장 말고 이보다 긴 문단은 읽는 글로 봄
MAX_ITEMS = 5                                 # 한 장에 놓을 카드 수 (넘으면 다음 장으로)
SENTENCE_END = re.compile(r"(?<=[가-힣)\]%][.!?])\s+(?=\S)")            # '…이다. 그러나' 의 빈칸. '3. 5' 나 'v1. 2' 는 아님
LIST_MARK = re.compile(r"^(?:[가-하]|\d{1,2}|[①-⑳])\s*[.)]\s+(?=\S)")     # 슬라이드 제목이 될 작은 제목의 '가.'
VALUE = r"\(\s*\d[\d,]*(?:\.\d+)?\s*[^\d\s()]{0,4}\s*\)"
RANKING = re.compile(rf"[^\s()<>]+\s?{VALUE}(?:\s*[>＞]\s*[^()<>＞]{{1,15}}?\s?{VALUE}){{2,}}")          # '한국(87.7%) > 유럽연합(78.9%) > 중국(71.8%)'
YEAR_VALUE = re.compile(r"((?:19|20)\d{2})년(?:에는|에|은|의)?\s*(?:약\s*)?(?:(\d[\d,]*)조\s*)?(\d[\d,]*(?:\.\d+)?)\s*(조|억|백만|만)?\s*(원|달러|건|명|개|대|%)")          # '2021년 6조 4,400억 원'
RANKED = re.compile(r"([^()<>＞]+?)\s?\(\s*(\d[\d,]*(?:\.\d+)?)\s*([^\d\s()]{0,4})\s*\)")


#######################################################################################################
# 문장 · 숫자 찾기
#######################################################################################################
#----------------------------------------------------------------------
# 문단 하나 → 문장마다의 글 (굵은 글은 그대로)
# -in : runs = [('성장한다. 그러나 ', False), ('양극화', True)]
# -out: [[('성장한다.', False)], [('그러나 ', False), ('양극화', True)]]
#----------------------------------------------------------------------
def split_sentences(runs:list)->list[list]:
    plain = _plain(runs)
    edges = [(0, 0)] + [found.span() for found in SENTENCE_END.finditer(plain)] + [(len(plain), len(plain))]
    sentences:list = []
    for before, after in zip(edges, edges[1:]):
        start, end = before[1], after[0]                    # 이 문장이 차지하는 자리
        pieces, place = [], 0
        for text, is_bold in runs:
            shown = text[max(start - place, 0):max(end - place, 0)]
            if shown != "":
                pieces.append((shown, is_bold))
            place += len(text)
        if _plain(pieces).strip() != "":
            sentences.append(pieces)
    return sentences


#----------------------------------------------------------------------
# 문장 속에 늘어놓은 순위 → 가로막대 차트 (같은 단위의 값이 셋 이상일 때만)
# -in : text = '국가별 기술 수준은 한국(87.7%) > 유럽연합(78.9%) > 중국(71.8%) 순이다.'
# -out: Chart (없으면 None)
#----------------------------------------------------------------------
def find_ranking(text:str)->Chart | None:
    found = RANKING.search(text)
    if found is None:
        return None
    rows = [(name.strip(" >＞"), number, unit) for name, number, unit in RANKED.findall(found.group(0))]
    units = {unit for _, _, unit in rows}
    if len(rows) < 3 or len(units) != 1 or len({name for name, _, _ in rows}) < len(rows):
        return None
    # 차트 제목 => 순위 바로 앞의 말 ('국가별 기술 수준은' → '국가별 기술 수준')
    before = SENTENCE_END.split(text[:found.start()])[-1].split(",")[-1].strip()
    title = re.sub(r"(?:은|는|이|가)$", "", before)
    title = title if 2 <= len(title) <= 24 else "항목별 비교"
    decimals = max(len(number.partition(".")[2]) for _, number, _ in rows)
    series = Series(name=title, values=[float(number.replace(",", "")) for _, number, _ in rows], unit=rows[0][2], decimals=decimals)
    table = [["항목", title]] + [[name, f"{number}{unit}"] for name, number, unit in rows]
    return Chart(kind="가로막대", title=title, categories=[name for name, _, _ in rows], series=[series], rows=table)


#----------------------------------------------------------------------
# 문장 속의 연도별 값 → 막대 차트 (한 문장에 같은 단위로 두 해 이상일 때만)
# -in : text = '2021년 1,073억 달러에서 2026년 2,658억 달러로 증가할 전망이다.', title = 차트 제목으로 쓸 말
# -out: Chart (없으면 None)
#----------------------------------------------------------------------
def find_trend(text:str, title:str)->Chart | None:
    for sentence in split_sentences([(text, False)]):
        rows = [(year, large, number, scale, unit) for year, large, number, scale, unit in YEAR_VALUE.findall(_plain(sentence))]
        years = [int(row[0]) for row in rows]
        is_rising = len(years) >= 2 and all(one < two for one, two in zip(years, years[1:]))
        units = {(row[3] or ("억" if row[1] != "" else ""), row[4]) for row in rows}
        if not is_rising or len(units) != 1:
            continue
        [(scale, unit)] = units
        if any(row[1] != "" for row in rows) and scale != "억":                 # '6조 4,400억' 은 억으로 모음. 다른 섞임은 짐작하지 않음
            continue
        numbers = [float(number.replace(",", "")) + float(large.replace(",", "") or 0) * 10000 for _, large, number, _, _ in rows]
        decimals = max(len(row[2].partition(".")[2]) for row in rows)
        shown = f"{title} (단위: {scale}{' ' if scale != '' else ''}{unit})"
        names = [f"{year}년" for year in years]
        table = [["연도", title]] + [[name, f"{number:,.{decimals}f}"] for name, number in zip(names, numbers)]
        return Chart(kind="막대", title=shown, categories=names, series=[Series(name=title, values=numbers, decimals=decimals)], rows=table)
    return None


# 글 한 줄에서 차트 찾기 => 순위가 먼저, 다음이 연도별 값. 제목은 굵은 첫 낱말이나 항목 이름
def _chart_in(runs:list, title:str)->Chart | None:
    head = runs[0][0].strip(" :：") if len(runs) > 1 and runs[0][1] else LIST_MARK.sub("", title)
    return find_ranking(_plain(runs)) or find_trend(_plain(runs), title=head)


# 글에 차트로 그릴 숫자가 묻혀 있는 항목이 있는지 => 승인 화면에 알리려고
def has_hidden_chart(text:str)->bool:
    _, _, sections = _split_sections(text)
    return any(_is_hiding(section) for section in sections)


#######################################################################################################
# 문단이 많은 장 찾기
#######################################################################################################
# 단락의 글 줄들 (표 · 차트 · 도식 · 그림은 뺌)
def _rows(section:_Section)->list[_Row]:
    return [row for part in section.parts if isinstance(part, list) for row in part]


# 숫자를 글에 묻어 둔 항목인지 (표 · 차트 · 도식이 이미 있으면 아님)
def _is_hiding(section:_Section)->bool:
    has_visual = any(isinstance(part, (Table, Chart, Diagram)) for part in section.parts)          # 표지로 올라갈 그림은 보지 않음
    return not has_visual and any(_chart_in(row.runs, title=section.title) is not None for row in _rows(section))


# 읽는 문단인지 => 글머리도 작은 제목도 아닌 긴 글 -option : is_first = 장의 첫 줄(결론 한 문장)이면 조금 길어도 됨
def _is_paragraph(row:_Row, is_first:bool)->bool:
    if row.level >= 0 or row.is_heading:
        return False
    return len(_plain(row.runs).strip()) > (MAX_LEAD_CHARS if is_first else MAX_PARAGRAPH)


def _has_paragraph(section:_Section)->bool:
    rows = _rows(section)
    return any(_is_paragraph(row, is_first=index == 0) for index, row in enumerate(rows))


#----------------------------------------------------------------------
# 글로만 찬 항목의 제목들 => 저장 전에 돌려보낼지 정함
# - 문단이 있거나, 표 · 차트 · 글머리 없이 한 문장뿐인 항목. 맨 끝의 맺음은 봐줌
# - 차트가 하나도 없는데 연도별 · 나라별 숫자를 글에 묻어 둔 항목도
# -in : text = Markdown 글 전체 -out: ['1. 개요', …]
#----------------------------------------------------------------------
def wordy_sections(text:str)->list[str]:
    _, _, sections = _split_sections(text)
    titles:list = []
    has_chart = any(isinstance(part, Chart) for section in sections for part in section.parts)
    for index, section in enumerate(sections):
        rows = _rows(section)
        is_last = index == len(sections) - 1
        has_visual = any(not isinstance(part, list) for part in section.parts)
        is_bare = not has_visual and not is_last and len(rows) == 1 and rows[0].level < 0 and len(_plain(rows[0].runs)) > MAX_PARAGRAPH
        if not is_last and _has_paragraph(section) or is_bare or not has_chart and _is_hiding(section):
            titles.append(section.title)
    return titles


#######################################################################################################
# 문단 → 여러 장의 카드
#######################################################################################################
# 작은 제목마다 나누기 -out: [(작은 제목 '' | '가. 시장 규모', parts), …] 첫 묶음은 첫 작은 제목 앞의 것
def _split_groups(section:_Section)->list[tuple]:
    groups:list = [("", [])]
    for part in section.parts:
        if not isinstance(part, list):                      # 표 · 차트 · 도식 · 그림
            groups[-1][1].append(part)
            continue
        for row in part:
            if row.is_heading:
                groups.append((_plain(row.runs).strip(), []))
                continue
            parts = groups[-1][1]
            if len(parts) == 0 or not isinstance(parts[-1], list):
                parts.append([])
            parts[-1].append(row)
    return groups


# 문단을 문장마다의 글머리로 => 첫 문장이 짧으면 그 장의 결론으로 남김
def _to_points(parts:list)->list:
    result:list = []
    has_lead = False
    for part in parts:
        if not isinstance(part, list):
            result.append(part)
            continue
        rows:list = []
        for row in part:
            if row.level >= 0 or row.is_heading:
                rows.append(row)
                continue
            for sentence in split_sentences(row.runs):
                can_lead = not has_lead and len(rows) == 0 and len(_plain(sentence)) <= MAX_LEAD_CHARS
                rows.append(_Row(runs=sentence) if can_lead else _Row(runs=sentence, level=0, marker="•"))
                has_lead = True                             # 결론은 장마다 하나
        result.append(rows)
    # 결론 아래에 카드가 하나뿐이면 둘 다 카드로 => 큰 카드 하나만 덩그러니 놓이지 않게
    rows = [row for part in result if isinstance(part, list) for row in part]
    is_thin = all(isinstance(part, list) for part in result) and len(rows) == 2 and rows[0].level < 0 and not rows[0].is_heading
    if is_thin:
        rows[0].level, rows[0].marker = 0, "•"
    return result


# 한 장에 놓을 카드가 너무 많으면 나눔 (표 · 차트가 있는 장은 그대로 => 짜는 쪽이 나눔)
def _cut_long(section:_Section)->list[_Section]:
    rows = _rows(section)
    heads = [row for row in rows if row.level < 0]
    points = [row for row in rows if row.level == 0]
    is_plain = all(isinstance(part, list) for part in section.parts) and len(heads) + len(points) == len(rows) and len(heads) <= 1
    if not is_plain or len(points) <= MAX_ITEMS:
        return [section]
    count = -(-len(points) // MAX_ITEMS)
    size = -(-len(points) // count)                         # 마지막 장에 하나만 남지 않게 고르게
    pages = [points[start:start + size] for start in range(0, len(points), size)]
    return [_Section(title=section.title + (f" ({index + 1})" if index > 0 else ""), parts=[(heads if index == 0 else []) + page]) for index, page in enumerate(pages)]


# 글에 묻힌 순위 · 연도별 숫자를 차트로 더하기 (이미 표 · 차트 · 도식이 있는 장은 그대로)
def _add_hidden_chart(section:_Section)->_Section:
    if any(not isinstance(part, list) for part in section.parts):
        return section
    for row in _rows(section):
        chart = _chart_in(row.runs, title=section.title)
        if chart is not None:
            return _Section(title=section.title, parts=[chart] + section.parts)
    return section


#----------------------------------------------------------------------
# 단락 하나 → 한 장씩의 단락들 (긴 문단이 없으면 그대로)
#----------------------------------------------------------------------
def _reshape(section:_Section)->list[_Section]:
    if not _has_paragraph(section):
        return [_add_hidden_chart(section)]
    groups = _split_groups(section)
    first, groups = groups[0][1], groups[1:]
    if len(groups) < 2:                                     # 작은 제목이 없거나 하나뿐 => 한 항목 그대로 두고 문단만 나눔
        return [_add_hidden_chart(one) for one in _cut_long(_Section(title=section.title, parts=_to_points(section.parts)))]

    # 1) 첫 작은 제목 앞의 것 => 표 · 차트 하나뿐이면 첫 묶음과 한 장에, 아니면 따로 한 장
    found:list = []
    has_numbers = any(find_ranking(_plain(row.runs)) is not None for row in _rows(_Section(title="", parts=groups[0][1])))      # 제 차트가 생길 묶음
    if len(first) == 1 and isinstance(first[0], (Chart, Table)) and not has_numbers and all(isinstance(part, list) for part in groups[0][1]):
        groups[0] = (groups[0][0], first + groups[0][1])
    elif len(first) > 0:
        found.append(_Section(title=section.title, parts=_to_points(first)))
    # 2) 작은 제목마다 한 장
    for name, parts in groups:
        title = LIST_MARK.sub("", name)
        found.append(_Section(title=title if len(parts) > 0 else name, parts=_to_points(parts)))
    return [_add_hidden_chart(page) for one in found for page in _cut_long(one)]


def reshape_sections(sections:list)->list[_Section]:
    return [page for section in sections for page in _reshape(section)]
