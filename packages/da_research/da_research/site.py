#----------------------------------------------------------------------
# 사용자가 더한 사이트 → 새 글 목록 찾기 (DA-051 T022)
# - 머리에 적힌 목록 → 흔한 자리(/rss · /feed …) → 목록을 모아 둔 쪽의 링크, 차례로 몇 곳만 본다
# - 목록이 없으면 검색 서비스로 그 사이트 안만 찾는다
#--------------------------------------------------------------------------------
# 호출 예시
# info = check_site('https://www.news.example/', fetcher=fetcher, permit=permit, hint='경제')
# info.feed_url · info.ban('' = 요약 가능, 아니면 제목만 싣는 까닭) · info.error
# rows, ban = find_in_site('https://www.news.example/', keywords=['한국 경제'], fetcher=fetcher, permit=permit, search=None, days=1)
#--------------------------------------------------------------------------------
import re
from dataclasses import dataclass
from urllib.parse import urljoin, urlsplit

from da_core import FetchError

from .feeds import Feed, parse_feed
from .fetch import PageFetcher, host_of, is_same_site
from .page import Page, read_page
from .permit import AI_BAN_REASON, Permit, has_ai_ban, page_ban
from .types import Found

__all__ = ["SiteInfo", "check_site", "find_in_site", "site_address", "site_host", "site_label"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
# 이름만 말해도 아는 곳 (2027-01-02 에 새 글 목록이 열리는 것을 본 곳들). 나머지는 주소를 물음
KNOWN_SITES = {"연합뉴스": "https://www.yna.co.kr/", "매일경제": "https://www.mk.co.kr/", "한국경제": "https://www.hankyung.com/", "한겨레": "https://www.hani.co.kr/",
               "경향신문": "https://www.khan.co.kr/", "동아일보": "https://www.donga.com/", "sbs": "https://news.sbs.co.kr/", "긱뉴스": "https://news.hada.io/", "geeknews": "https://news.hada.io/"}
USUAL_PATHS = ["/rss", "/feed", "/rss.xml", "/feed.xml", "/atom.xml", "/index.xml"]
MAX_TRIES = 8                                   # 목록을 찾으려고 여는 쪽의 상한
FEED_LINK = re.compile(r"rss|atom|feed|\.xml(?:$|\?)", re.IGNORECASE)
HOST_TEXT = re.compile(r"^(?:[\w가-힣](?:[\w가-힣\-]*[\w가-힣])?\.)+[a-z가-힣]{2,}(?:/\S*)?$", re.IGNORECASE)


@dataclass
class SiteInfo:
    address:str
    host:str
    feed_url:str = ""                           # 새 글 목록 (없으면 빈칸 → 검색 서비스로 그 사이트 안만)
    ban:str = ""                                # 제목만 싣는 까닭 ('' = 요약 가능)
    error:str = ""
    feed:Feed | None = None


#----------------------------------------------------------------------
# 말한 이름 · 주소 → 주소 (모르는 이름이면 빈칸 → 주소를 물어야 함)
# -in : text = '매일경제' | 'www.mk.co.kr' | 'https://www.mk.co.kr/'
#----------------------------------------------------------------------
def site_address(text:str)->str:
    clean = text.strip()
    known = KNOWN_SITES.get(clean.replace(" ", "").lower())
    if known is not None:
        return known
    if clean.startswith(("http://", "https://")):
        return clean if host_of(clean) != "" else ""
    return f'https://{clean}' if HOST_TEXT.match(clean) is not None else ""


def site_host(text:str)->str:
    return host_of(site_address(text))


# 보고서에 보일 이름 'mk.co.kr' → '매일경제'
def site_label(host:str)->str:
    for name, address in KNOWN_SITES.items():
        if is_same_site(host, host_of(address)) and name not in ["geeknews"]:
            return name.upper() if name.isascii() else name
    return host


#----------------------------------------------------------------------
# 사이트 하나 살펴보기 => 등록 카드의 [확인] 과 실행이 함께 씀
# -option : hint = 주제 이름이나 찾는 말 '경제' (목록이 여럿이면 이름이 맞는 것을 고름)
#----------------------------------------------------------------------
def check_site(text:str, fetcher:PageFetcher, permit:Permit, hint:str="")->SiteInfo:
    address = site_address(text)
    if address == "":
        return SiteInfo(address="", host="", error=f'사이트 주소를 알 수 없습니다: {text}. https:// 로 시작하는 주소를 적어 주세요')
    host = host_of(address)
    info = SiteInfo(address=address, host=host)
    scope = [host]
    info.ban = permit.why_not(address, scope=scope)

    # 1) 적은 주소 자체가 목록이거나, 그 쪽의 머리에 목록이 적혀 있음
    page:Page | None = None
    try:
        opened = fetcher.get(address, scope=scope)
        info.feed = _as_feed(opened)
        if info.feed is not None:
            info.feed_url = opened.url
        else:
            page = read_page(html=opened.text, url=opened.url)
            if info.ban == "":
                info.ban = page_ban(page, headers=opened.headers)
    except FetchError as e:
        info.error = str(e)
    if info.feed is None:
        _search_feed(info=info, page=page, fetcher=fetcher, scope=scope, hint=hint)
    if info.feed is not None:
        info.error = ""
        if has_ai_ban(info.feed.notice):        # 금지 표시는 다른 까닭보다 먼저 (사용자가 풀 수 없음)
            info.ban = AI_BAN_REASON
    return info


# 열린 것이 목록이면 Feed, 아니면 None (DTD 든 목록도 None)
def _as_feed(opened)->Feed | None:
    if "html" in opened.content_type and "<rss" not in opened.text[:500].lower():
        return None
    try:
        return parse_feed(text=opened.text, url=opened.url)
    except FetchError:
        return None


# 이름이 주제와 맞는 것을 앞으로
def _sorted_links(links:list, hint:str)->list[str]:
    words = [word for word in re.split(r"[\s·,/]+", hint.lower()) if len(word) >= 2]
    rated = [(-sum(word in f'{link.label} {link.url}'.lower() for word in words), order, link.url) for order, link in enumerate(links)]
    return [url for _, _, url in sorted(rated)]


def _search_feed(info:SiteInfo, page:Page | None, fetcher:PageFetcher, scope:list[str], hint:str):
    todo:list = _sorted_links(page.feeds, hint) if page is not None else []
    if page is not None:
        todo += _sorted_links([link for link in page.links if FEED_LINK.search(urlsplit(link.url).path) is not None], hint)[:3]
    todo += [urljoin(info.address, path) for path in USUAL_PATHS]
    tried:set = set()
    while len(todo) > 0 and len(tried) < MAX_TRIES:
        url = todo.pop(0)
        if url in tried or url == info.address or not is_same_site(host_of(url), info.host):
            continue
        tried.add(url)
        try:
            opened = fetcher.get(url, scope=scope)
        except FetchError:
            continue
        feed = _as_feed(opened)
        if feed is not None and len(feed.items) > 0:
            info.feed, info.feed_url = feed, opened.url
            return
        if feed is None and "html" in opened.content_type:          # 목록들을 모아 둔 쪽
            links = [link for link in read_page(html=opened.text, url=opened.url).links if FEED_LINK.search(link.url) is not None]
            todo = _sorted_links(links, hint)[:4] + todo


#----------------------------------------------------------------------
# 사이트의 새 글 -out: (글들, 제목만 싣는 까닭) (목록도 검색도 안 되면 FetchError · PortError)
#----------------------------------------------------------------------
def find_in_site(text:str, keywords:list[str], fetcher:PageFetcher, permit:Permit, search, days:int, hint:str="")->tuple[list[Found], str]:
    info = check_site(text, fetcher=fetcher, permit=permit, hint=hint or " ".join(keywords))
    if info.host == "":
        raise FetchError(info.error)
    rows:list = []
    if info.feed is not None:
        for item in info.feed.items:
            row_ban = AI_BAN_REASON if has_ai_ban(item.rights) else ""
            rows.append(Found(title=item.title, url=item.url, site=host_of(item.url), published=item.published, text=item.summary, is_title_only=row_ban != "", reason=row_ban))
        return rows, info.ban
    if search is None:
        raise FetchError(info.error or f'새 글 목록을 찾지 못했습니다: {info.host}')
    for word in keywords[:2] if len(keywords) > 0 else [hint or info.host]:
        rows += search.find(words=word, site=info.host, days=days)
    return rows, info.ban
