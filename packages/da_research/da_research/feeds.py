#----------------------------------------------------------------------
# 새 글 목록 읽기 (DA-051 T011) — RSS 2.0 · RSS 1.0 · Atom
# - 표준 라이브러리 XML 만 씀. DTD · 엔티티 선언이 있으면 거절한다 (작은 글이 크게 부풀거나 이 컴퓨터의 파일을 읽는 것을 막음)
#--------------------------------------------------------------------------------
# 호출 예시
# feed = parse_feed(text='<rss>…', url='https://news.example.com/rss.xml')
# feed.title · feed.notice(저작권 글) · feed.items[0].title · .url · .published · .summary
#--------------------------------------------------------------------------------
import html
import re
import xml.etree.ElementTree as ElementTree
from dataclasses import dataclass, field
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from urllib.parse import urljoin
from xml.parsers import expat

from da_core import FetchError, remove_hidden_characters

__all__ = ["Feed", "FeedItem", "parse_feed", "plain_text", "read_time"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
MAX_ITEMS = 1000
MAX_SUMMARY_CHARS = 6000
MAX_DEPTH = 60
XML_HEAD = re.compile(r"^\s*<\?xml[^>]*\?>")
BAD_CHARACTERS = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff\ud800-\udfff]")


@dataclass
class FeedItem:
    title:str
    url:str
    published:datetime | None = None
    summary:str = ""
    rights:str = ""
    kind:str = ""                               # arXiv 의 새 글 · 바뀐 글 표시 ('new' · 'replace')


@dataclass
class Feed:
    title:str = ""
    notice:str = ""                             # 목록 전체의 저작권 · 소개 글
    items:list[FeedItem] = field(default_factory=list)


#----------------------------------------------------------------------
# 날짜 글 → 시각 (표준 시각대가 없으면 UTC 로 봄, 못 읽으면 None)
# -in : text = 'Fri, 02 Jan 2027 06:00:00 +0900' | '2027-01-02T06:00:00Z'
#----------------------------------------------------------------------
def read_time(text:str)->datetime | None:
    clean = text.strip()
    if clean == "":
        return None
    for read in [datetime.fromisoformat, parsedate_to_datetime]:
        try:
            found = read(clean)
        except (ValueError, TypeError, IndexError, OverflowError):
            continue
        return found if found.tzinfo is not None else found.replace(tzinfo=timezone.utc)
    return None


# 꼬리표가 든 글 → 보통 글 한 줄 (목록의 소개 글에는 HTML 이 들어 있음)
def plain_text(text:str)->str:
    clean = re.sub(r"<!--.*?-->|<(script|style)\b.*?</\1\s*>", " ", text, flags=re.DOTALL | re.IGNORECASE)
    clean = re.sub(r"<[a-zA-Z/!][^<>]*>", " ", clean)
    return " ".join(remove_hidden_characters(html.unescape(clean)).split())


# DTD 나 엔티티 선언 · 너무 깊이 겹친 글이 있으면 FetchError
def _refuse_dtd(data:bytes):
    depth = 0

    def refuse(*_):
        raise FetchError("새 글 목록에 쓸 수 없는 선언(DTD)이 들어 있어 읽지 않습니다")

    def enter(*_):
        nonlocal depth
        depth += 1
        if depth > MAX_DEPTH:
            raise FetchError("새 글 목록이 너무 깊이 겹쳐 있어 읽지 않습니다")

    def leave(*_):
        nonlocal depth
        depth -= 1
    parser = expat.ParserCreate()
    parser.StartDoctypeDeclHandler = refuse
    parser.EntityDeclHandler = refuse
    parser.StartElementHandler = enter
    parser.EndElementHandler = leave
    parser.Parse(data, True)


def _local(tag)->str:
    return tag.rsplit("}", 1)[-1].lower() if isinstance(tag, str) else ""


# 이름이 같은 바로 아래 칸의 글 (이름 공간은 안 봄)
def _child(node, names:list[str])->str:
    for name in names:
        for child in node:
            if _local(child.tag) == name:
                text = "".join(child.itertext()).strip()
                if text != "":
                    return text
    return ""


def _link(node, base:str)->str:
    found = ""
    for child in node:
        if _local(child.tag) != "link":
            continue
        link = (child.get("href") or child.text or "").strip()
        if link != "" and child.get("rel", "alternate") == "alternate":
            found = link
            break
    if found == "":                             # 링크 칸이 없으면 주소로 된 번호를 씀
        guid = _child(node, ["guid", "id"])
        found = guid if guid.startswith(("http://", "https://")) else ""
    try:
        address = urljoin(base, found) if found != "" else ""
    except ValueError:
        return ""
    return address if address.startswith(("http://", "https://")) else ""


#----------------------------------------------------------------------
# 목록 읽기
# -in : text = 글자로 푼 목록 (글자 표시는 fetch.py 가 이미 봄), url = 상대 주소를 풀 때 쓰는 주소
# -out: Feed (목록이 아니거나 읽을 수 없으면 FetchError)
#----------------------------------------------------------------------
def parse_feed(text:str, url:str)->Feed:
    # 글자 표시를 모두 UTF-8 로 맞춤 => 다른 글자 방식으로 DTD 를 숨기지 못하고, euc-kr 목록도 읽음
    data = BAD_CHARACTERS.sub("", XML_HEAD.sub("", text)).strip().encode("utf-8")
    try:
        _refuse_dtd(data)
        root = ElementTree.fromstring(data)
    except (expat.ExpatError, ElementTree.ParseError) as e:
        raise FetchError("새 글 목록을 읽을 수 없습니다") from e
    if _local(root.tag) not in ["rss", "rdf", "feed"]:
        raise FetchError("새 글 목록이 아닙니다")
    channel = next((node for node in root if _local(node.tag) == "channel"), root)
    notice = " ".join(plain_text(_child(channel, [name])) for name in ["copyright", "rights", "description", "subtitle", "title"])
    feed = Feed(title=plain_text(_child(channel, ["title"])), notice=notice)
    for node in root.iter():
        if _local(node.tag) not in ["item", "entry"]:
            continue
        title = plain_text(_child(node, ["title"]))
        address = _link(node, base=url)
        if title == "" or address == "":
            continue
        feed.items.append(FeedItem(title=title, url=address, published=read_time(_child(node, ["published", "pubdate", "date", "updated"])),
                                   summary=plain_text(_child(node, ["encoded", "content", "description", "summary"]))[:MAX_SUMMARY_CHARS],
                                   rights=plain_text(_child(node, ["rights", "copyright"])), kind=_child(node, ["announce_type"])))
        if len(feed.items) >= MAX_ITEMS:
            break
    return feed
