#----------------------------------------------------------------------
# 웹 글에서 본문 뽑기 (DA-051 T012)
# - 설치 : pip install lxml==6.2.1 (이미 쓰고 있음)
# - 사람 눈에 안 보이는 글(숨긴 칸 · 주석 · 스크립트)은 뺀다 => 그 속의 지시가 모델로 가지 않게
# - 돈을 내야 보이는 글은 '일부만 읽음'으로 표시하고, 나머지를 다른 길로 찾지 않는다
# - 저작권 글은 본문에서는 빠지지만 notice 에 남겨 AI 활용 금지 표시를 볼 때 쓴다 (permit.py)
#--------------------------------------------------------------------------------
# 호출 예시
# page = read_page(html='<html>…', url='https://news.example.com/a')
# page.title · page.text · page.published · page.is_partial · page.notice
#--------------------------------------------------------------------------------
import re
from dataclasses import dataclass, field
from datetime import datetime
from urllib.parse import urljoin

from lxml import etree, html as lxml_html

from da_core import remove_hidden_characters

from .feeds import read_time

__all__ = ["FeedLink", "Page", "read_page"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
MAX_TEXT_CHARS = 20000
MIN_TEXT_CHARS = 250                            # 본문이 이보다 짧으면 '일부만 읽음'
SKIP_TAGS = {"script", "style", "noscript", "template", "nav", "header", "footer", "aside", "form", "button", "select", "iframe", "svg", "canvas", "figure", "head", "object"}
BLOCK_TAGS = {"p", "div", "li", "tr", "table", "section", "article", "blockquote", "h1", "h2", "h3", "h4", "h5", "h6", "ul", "ol", "br", "dd", "dt", "main", "td"}
HIDDEN_STYLE = re.compile(r"display\s*:\s*none|visibility\s*:\s*hidden|opacity\s*:\s*0(?:\.0+)?\s*(?:;|$|!)|font-size\s*:\s*[01](?:\.\d+)?(?:px|pt|em|rem|%)?\s*(?:;|$|!)"
                          r"|(?:max-)?(?:height|width)\s*:\s*0(?:px)?\s*(?:;|$|!)|text-indent\s*:\s*-\d{3,}|(?:left|top)\s*:\s*-\d{3,}"
                          r"|(?:^|;)\s*color\s*:\s*(?:#fff(?:fff)?|white|transparent)\s*(?:;|$|!)", re.IGNORECASE)
SIDE_NAMES = re.compile(r"(?:^|[\s_-])(?:comment|comments|reply|related|recommend|ranking|sidebar|banner|advert|ads?|share|sns|newsletter|breadcrumb|cookie|copyright|footer|nav|menu)(?:$|[\s_-])", re.IGNORECASE)
PAYWALL = re.compile(r"(?:구독|유료|로그인|회원)\S{0,6}\s*(?:후|하시면|하면|하고|전용|회원만|에게만)[^.\n]{0,25}(?:볼|보실|읽|이용|열람|확인|계속|기사|콘텐츠)|(?:subscribe|sign in|log in)\s+to\s+(?:continue|read)|subscribers?[- ]only", re.IGNORECASE)
NOT_FREE = re.compile(r'"isAccessibleForFree"\s*:\s*"?(?:false)"?', re.IGNORECASE)
TIME_NAMES = ["article:published_time", "og:article:published_time", "datePublished", "pubdate", "date", "dc.date", "dc.date.issued"]


# 글에 적힌 새 글 목록 주소 (site.py)
@dataclass
class FeedLink:
    url:str
    label:str


@dataclass
class Page:
    title:str = ""
    has_own_title:bool = False                  # 제목이 따로 적혀 있음(og:title) => <title> 처럼 사이트 이름이 붙지 않은 것
    text:str = ""
    published:datetime | None = None
    is_partial:bool = False
    notice:str = ""                             # 보이는 글 전부 + 저작권 표시 => AI 활용 금지 표시를 찾는 곳
    robots_meta:str = ""                        # <meta name="robots"> 의 값
    has_tdm_reservation:bool = False            # 자료 수집을 유보한다는 표시 (TDM Reservation Protocol)
    feeds:list[FeedLink] = field(default_factory=list)
    links:list[FeedLink] = field(default_factory=list)          # 글 속의 링크들 (새 글 목록을 찾을 때만 씀)


def _is_hidden(node)->bool:
    if node.get("hidden") is not None or node.get("aria-hidden", "").lower() == "true":
        return True
    return HIDDEN_STYLE.search(node.get("style", "")) is not None


# 곁다리인지 (댓글 · 추천 기사 · 광고)
def _is_side(node)->bool:
    return SIDE_NAMES.search(f'{node.get("class", "")} {node.get("id", "")}') is not None


#----------------------------------------------------------------------
# 보이는 글 모으기 => 칸마다 줄을 바꿈
# -in : is_all = True 면 머리 · 꼬리 · 곁다리도 (저작권 글을 찾을 때)
#----------------------------------------------------------------------
def _visible(node, is_all:bool)->str:
    pieces:list = []
    todo:list = [("open", node)]                # 깊이 겹친 글에서도 멈추지 않게 되부르기 대신 목록으로
    while len(todo) > 0:
        kind, value = todo.pop()
        if kind == "text":
            pieces.append(value)
            continue
        if not isinstance(value.tag, str):      # 주석
            continue
        tag = value.tag.lower()
        is_page = tag in ["html", "body", "article", "main"]
        is_skipped = tag in ["script", "style", "noscript", "template", "head", "iframe", "svg", "object"] if is_all else tag in SKIP_TAGS
        if is_skipped or _is_hidden(value) or (not is_all and not is_page and _is_side(value)):
            continue
        end = "\n" if tag in BLOCK_TAGS else ""
        todo.append(("text", end))
        for child in reversed(value):
            todo.append(("text", child.tail or ""))
            todo.append(("open", child))
        todo.append(("text", re.sub(r"\s+", " ", value.text or "")))
        todo.append(("text", end))
    lines = [" ".join(line.split()) for line in "".join(pieces).split("\n")]
    return remove_hidden_characters("\n".join(line for line in lines if line != ""))


# 링크 글이 거의 전부인지 (메뉴 · 목록)
def _link_rate(node, size:int)->float:
    linked = sum(len("".join(link.itertext()).strip()) for link in node.iter("a"))
    return linked / size if size > 0 else 1.0


#----------------------------------------------------------------------
# 본문이 든 칸 고르기 => 기사 표시(articleBody · article)가 먼저, 없으면 문단 글이 가장 많은 칸
#----------------------------------------------------------------------
def _pick_body(root)->str:
    marked = root.xpath('//*[contains(@itemprop, "articleBody")]') + root.xpath("//article") + root.xpath("//main")
    best = ""
    for node in marked[:20]:
        text = _visible(node, is_all=False)
        if len(text) >= MIN_TEXT_CHARS:
            return text
        best = max(best, text, key=len)
    scores:dict = {}
    for node in root.iter("div", "section", "td"):
        own = sum(len("".join(child.itertext()).strip()) for child in node if child.tag == "p") + len((node.text or "").strip())
        own += sum(len((child.tail or "").strip()) for child in node if child.tag == "br")
        if own > 80 and not _is_hidden(node) and not _is_side(node):
            scores[node] = own * (1 - min(1.0, _link_rate(node, size=own)))
    if len(scores) > 0:
        text = _visible(max(scores, key=scores.get), is_all=False)
        if len(text) > len(best):
            best = text
    if best == "":
        body = root.find("body")
        best = _visible(body if body is not None else root, is_all=False)
    return best


#----------------------------------------------------------------------
# 글 하나 읽기 (망가진 HTML 이면 빈 Page)
# -in : html = 글 전체, url = 상대 주소를 풀 때 쓰는 주소
#----------------------------------------------------------------------
def read_page(html:str, url:str)->Page:
    source = re.sub(r"^\s*<\?xml[^>]*\?>", "", html)
    try:
        root = lxml_html.document_fromstring(source.replace("\x00", ""))
    except (etree.ParserError, etree.XMLSyntaxError, ValueError):
        return Page(is_partial=True)
    # 1) 머리에 적힌 것
    metas:dict = {}
    for meta in root.iter("meta"):
        name = (meta.get("property") or meta.get("name") or meta.get("itemprop") or "").lower()
        if name != "" and name not in metas:
            metas[name] = meta.get("content", "") or ""
    title_node = root.find(".//title")
    title = metas.get("og:title", "") or ("".join(title_node.itertext()) if title_node is not None else "")
    published = None
    for name in TIME_NAMES:
        published = published or read_time(metas.get(name.lower(), ""))
    if published is None:
        stamp = re.search(r'"datePublished"\s*:\s*"([^"]{8,40})"', source)
        published = read_time(stamp[1]) if stamp is not None else None

    # 2) 본문
    text = _pick_body(root)
    body = root.find("body")
    notice = _visible(body if body is not None else root, is_all=True)
    is_walled = NOT_FREE.search(source) is not None or PAYWALL.search(text[-600:]) is not None or (len(text) < 1200 and PAYWALL.search(notice) is not None)

    # 3) 링크들
    feeds:list = []
    for link in root.iter("link"):
        is_feed = "alternate" in (link.get("rel") or "").lower() and (link.get("type") or "").lower() in ["application/rss+xml", "application/atom+xml"]
        if is_feed and link.get("href"):
            feeds.append(FeedLink(url=_join(url, link.get("href")), label=link.get("title") or ""))
    links = [FeedLink(url=_join(url, link.get("href")), label=" ".join("".join(link.itertext()).split())) for link in root.iter("a") if link.get("href")]
    return Page(title=" ".join(remove_hidden_characters(title).split()), text=text[:MAX_TEXT_CHARS], published=published,
                is_partial=is_walled or len(text) < MIN_TEXT_CHARS, notice=notice + "\n" + metas.get("copyright", ""),
                robots_meta=metas.get("robots", "").lower(), has_tdm_reservation=metas.get("tdm-reservation", "").strip() == "1", has_own_title=metas.get("og:title", "").strip() != "",
                feeds=feeds, links=links[:2000])


def _join(base:str, link:str)->str:
    try:
        return urljoin(base, link.strip())
    except ValueError:
        return ""
