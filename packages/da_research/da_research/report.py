#----------------------------------------------------------------------
# 보고서 글 → .html (DA-051 T016) — 모양은 da_tool_document 의 웹 문서 만들기를 그대로 씀
# - 변환기는 부르는 쪽이 넘긴다 (패키지끼리 바로 부르지 않는 규칙)
# - 그 변환기는 글을 모두 글자로만 넣으므로(링크도 글자), 링크 자리에 표시를 두었다가 만든 뒤에 바꾼다
#   => 링크는 프로그램이 찾은 http(s) 주소만. 글 속의 것은 링크가 되지 않음
# - 인터넷 없이 열리고 밖의 그림 · 스크립트를 부르지 않는다. 음성은 옆에 둔 파일만 이름으로 잇는다
#--------------------------------------------------------------------------------
# 호출 예시
# data = make_html(result, to_html=markdown_to_html)          # 보고서만
# data = make_html(result, to_html=markdown_to_html, audio_name='아침소식_2027-01-02.m4a')     # 맨 위에 듣기를 더함
# text = make_markdown(result)                      # 같은 내용의 글
#--------------------------------------------------------------------------------
import re
import secrets
from collections.abc import Callable
from datetime import datetime
from html import escape
from urllib.parse import quote, urlsplit

from da_core import remove_hidden_characters

from .digest import Digest
from .site import site_label
from .types import Found, TopicResult

__all__ = ["NOTHING_NEW_TEXT", "make_html", "make_markdown"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
NOTHING_NEW_TEXT = "새로 볼 만한 글이 없습니다"
MAX_RELATED = 5
MAX_TITLE_CHARS = 200
IMAGE_RULE = "img-src data:"                    # 변환기가 넣는 보안 규칙의 한 부분


# 남이 쓴 제목을 한 줄 글로 => 보고서의 모양(제목 · 표 · 굵게)을 바꾸는 글자를 뺌
def _plain(text:str)->str:
    clean = re.sub(r"[*`|⟦⟧]|<!--|-->", " ", remove_hidden_characters(text))
    clean = " ".join(clean.split())
    return clean if len(clean) <= MAX_TITLE_CHARS else clean[:MAX_TITLE_CHARS] + "…"


def _day(moment:datetime | None, zone)->str:
    if moment is None:
        return "날짜 모름"
    local = moment.astimezone(zone)
    return f'{local.year}-{local.month:02d}-{local.day:02d}'


def _is_web(url:str)->bool:
    try:
        return urlsplit(url).scheme in ["http", "https"]
    except ValueError:
        return False


def _item_lines(number:int, digest:Digest, result, is_site_only:bool, link)->list[str]:
    row = digest.row
    lines = [f'### {number}. {_plain(digest.title)}', ""]
    if _plain(row.title) != _plain(digest.title):
        lines += [f'원래 제목: {_plain(row.title)}', ""]
    if digest.past is not None:                 # 지난 제목 · 날짜는 장부의 것 (모델이 쓴 것이 아님)
        past_day = digest.past.reported_at.astimezone(result.now.tzinfo)
        lines += [f'**이어진 소식** · {past_day.month}/{past_day.day} 보고한 일: {link(_plain(digest.past.title), digest.past.url)}', ""]
    lines += [f'- {point}' for point in digest.points]
    lines.append("")
    if digest.why != "":
        lines += [f'**왜 볼 만한가** {digest.why}', ""]
    marks:list = []
    if row.site_count == 1 and not row.is_paper and not is_site_only:
        marks.append("한 곳만 보도")
    if row.is_partial:
        marks.append("일부만 보고 쓴 요약")
    shown = f'출처: {_plain(site_label(row.site))} · {_day(row.published, zone=result.now.tzinfo)} · {link("원문 보기", row.url)}'
    lines += [shown + "".join(f' · **{mark}**' for mark in marks), ""]
    if len(row.related) > 0:
        lines.append("관련 기사")
        lines.append("")
        lines += [f'- {_plain(site_label(one.site))} · {link(_plain(one.title), one.url)}' for one in row.related[:MAX_RELATED]]
        lines.append("")
    return lines


def _title_line(row:Found, result, link)->str:
    reason = f' · {row.reason}' if row.reason != "" else ""
    return f'- {link(_plain(row.title), row.url)} · {_plain(site_label(row.site))} · {_day(row.published, zone=result.now.tzinfo)}{reason}'


#----------------------------------------------------------------------
# 보고서 글 (링크는 link 함수가 정한 모양으로)
#----------------------------------------------------------------------
def _write(result, link)->str:
    now = result.now
    lines = [f'# {_plain(result.name)} — {now.year}년 {now.month}월 {now.day}일', ""]
    if result.item_count == 0:
        lines += [NOTHING_NEW_TEXT + ".", ""]
    else:
        lines += ["## 오늘의 요점", ""] + [f'{number}. {line}' for number, line in enumerate(result.headlines, start=1)] + [""]
    for topic in result.topics:
        lines += _topic_lines(topic, result=result, link=link)

    # 제목만 싣는 글
    title_only = [(topic, row) for topic in result.topics for row in topic.title_only]
    if len(title_only) > 0:
        lines += ["## 제목만 싣는 글", "", "AI 활용을 금지했거나 자동으로 읽지 못하는 곳의 글입니다. AI 에 주지 않고 제목과 링크만 싣습니다.", ""]
        for topic in result.topics:
            if len(topic.title_only) > 0:
                lines += [f'### {_plain(topic.topic.name)}', ""] + [_title_line(row, result=result, link=link) for row in topic.title_only] + [""]

    # 본 곳 · 못 본 곳
    lines += ["## 본 곳과 못 본 곳", ""]
    lines.append(f'- 본 곳: {", ".join(_plain(name) for name in result.seen_places) or "없음"}')
    lines += [f'- 못 본 곳: {_plain(name)} — {_plain(reason)}' for name, reason in result.failed_places.items()]
    if len(result.left_out_sites) > 0:
        lines.append(f'- 사용자가 뺀 사이트: {", ".join(_plain(site_label(site)) for site in result.left_out_sites)}')
    for topic in result.topics:
        lines.append(f'- {_plain(topic.topic.name)}: 찾은 글 {topic.found_count} · 이미 보고한 글 {topic.seen_count} · 읽은 글 {topic.read_count} · 고른 글 {len(topic.items)}')
        lines += [f'- {_plain(topic.topic.name)}: {_plain(note)}' for note in topic.notes]
    lines += ["", "이 보고서는 AI 가 고르고 요약했습니다. 중요한 내용은 원문에서 확인하세요.", ""]
    return "\n".join(lines)


def _topic_lines(topic:TopicResult, result, link)->list[str]:
    lines = [f'## {_plain(topic.topic.name)}', ""]
    if topic.error != "":
        lines += [f'만들지 못했습니다: {_plain(topic.error)}', ""]
    elif len(topic.items) == 0:
        lines += [NOTHING_NEW_TEXT + ".", ""]
    for number, digest in enumerate(topic.items, start=1):
        lines += _item_lines(number, digest, result=result, is_site_only=topic.topic.range == "sites", link=link)
    return lines


# 같은 내용의 글 -out: Markdown (링크는 [이름](주소))
def make_markdown(result)->str:
    return _write(result, link=lambda label, url: f'[{label.replace("[", "(").replace("]", ")")}]({quote(url, safe="%/:=&?~#+!$,;@")})' if _is_web(url) else label)


#----------------------------------------------------------------------
# 보고서 파일 내용
# -in : result = ResearchResult (job.py), to_html = 글 → .html 바이트 (da_tool_document 의 markdown_to_html)
# -option : audio_name = 같은 폴더에 둔 음성 파일 이름 (빈칸이면 듣기 없음)
# -out: data:bytes (UTF-8 .html)
#----------------------------------------------------------------------
def make_html(result, to_html:Callable[[str], bytes], audio_name:str="")->bytes:
    mark = secrets.token_hex(8)                 # 매번 다른 표시 => 글쓴이가 미리 적어 둘 수 없음
    links:list = []

    def link(label:str, url:str)->str:
        if not _is_web(url):
            return label
        links.append((label, url))
        return f'⟦{mark}:{len(links) - 1}⟧'
    text = _write(result, link=link)
    if audio_name != "":
        text = text.replace("\n", f'\n\n⟦{mark}:audio⟧\n', 1)
    page = to_html(text).decode("utf-8")
    for number, (label, url) in enumerate(links):
        page = page.replace(f'⟦{mark}:{number}⟧', f'<a href="{escape(url, quote=True)}" target="_blank" rel="noopener noreferrer">{escape(label)}</a>')
    if audio_name != "":
        assert "/" not in audio_name and "\\" not in audio_name, f'audio_name is wrong'
        player = f'<audio controls preload="none" src="./{escape(quote(audio_name), quote=True)}" style="width:100%"></audio>'
        page = page.replace(f'⟦{mark}:audio⟧', player)
        page = page.replace(IMAGE_RULE, f"{IMAGE_RULE}; media-src 'self' file:", 1)
    return page.encode("utf-8")
