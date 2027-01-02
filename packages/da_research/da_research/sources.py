#----------------------------------------------------------------------
# 검색 서비스 없이 되는 곳 (DA-051 T011) — arxiv · hf_papers · hn
# - 사이트 주소(https://…)는 site.py 가 맡는다
# - arXiv 는 3초에 한 번, 한 줄로 (fetch.py 가 지킴). 바쁘다고 하면 한 번만 다시 하고 넘어간다
#--------------------------------------------------------------------------------
# 호출 예시
# rows = find_known('arxiv:cs.AI', keywords=['AI agent'], fetcher=fetcher, now=now, days=7)       # [Found(is_ready=True …)]
#--------------------------------------------------------------------------------
import json
import re
from datetime import datetime, timedelta
from urllib.parse import urlencode

from da_core import FetchError

from .feeds import parse_feed, plain_text, read_time
from .fetch import PageFetcher, StatusError, host_of
from .types import Found

__all__ = ["KNOWN_LABELS", "find_known", "is_known_source", "known_label"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
ARXIV = re.compile(r"^arxiv:([a-z][a-z\-]*(?:\.[A-Za-z\-]{2,20})?)$")
KNOWN_LABELS = {"hf_papers": "Hugging Face 오늘의 논문", "hn": "Hacker News", "arxiv_search": "arXiv 검색"}
RETRY_WAIT_SEC = 10
MAX_ROWS = 400


def is_known_source(name:str)->bool:
    return name in KNOWN_LABELS or ARXIV.match(name) is not None


def known_label(name:str)->str:
    found = ARXIV.match(name)
    return f'arXiv {found[1]}' if found is not None else KNOWN_LABELS[name]


# 바쁘다는 답(429 · 503)이면 잠시 뒤 한 번만 다시
def _get(fetcher:PageFetcher, url:str, scope:list[str]):
    try:
        return fetcher.get(url, scope=scope)
    except StatusError as e:
        if e.status not in [429, 503]:
            raise
    fetcher.sleep(RETRY_WAIT_SEC)
    return fetcher.get(url, scope=scope)


# 'http://arxiv.org/abs/2601.00001v2' → 'https://arxiv.org/abs/2601.00001v2'
def _arxiv_rows(text:str, url:str)->list[Found]:
    rows:list = []
    for item in parse_feed(text=text, url=url).items:
        if item.kind.startswith("replace"):     # 전에 나온 논문을 고친 것
            continue
        abstract = re.sub(r"^arXiv:\S+\s+Announce Type:\s*\S+\s+(?:Abstract:\s*)?", "", item.summary)
        rows.append(Found(title=item.title, url=item.url.replace("http://arxiv.org", "https://arxiv.org"), site="arXiv", published=item.published, text=abstract,
                          is_paper=True, is_ready=abstract != ""))
    return rows


#----------------------------------------------------------------------
# 이름난 곳에서 찾기 (안 열리면 FetchError)
# -in : name = 'arxiv:cs.AI' | 'arxiv_search' | 'hf_papers' | 'hn', keywords = 찾는 말, days = 며칠 안의 글
#----------------------------------------------------------------------
def find_known(name:str, keywords:list[str], fetcher:PageFetcher, now:datetime, days:int)->list[Found]:
    category = ARXIV.match(name)
    if category is not None:
        url = f'https://rss.arxiv.org/rss/{category[1]}'
        return _arxiv_rows(text=_get(fetcher, url, scope=["arxiv.org"]).text, url=url)[:MAX_ROWS]
    if name == "arxiv_search":
        query = " OR ".join(f'all:"{word}"' for word in keywords)
        url = "https://export.arxiv.org/api/query?" + urlencode({"search_query": query, "sortBy": "submittedDate", "sortOrder": "descending", "max_results": 50})
        return _arxiv_rows(text=_get(fetcher, url, scope=["arxiv.org"]).text, url=url)
    try:
        if name == "hf_papers":
            return _hf_rows(json.loads(_get(fetcher, "https://huggingface.co/api/daily_papers", scope=["huggingface.co"]).text))
        if name == "hn":
            return _hn_rows(fetcher=fetcher, keywords=keywords, now=now, days=days)
    except (ValueError, KeyError, TypeError, AttributeError):
        raise FetchError(f'{known_label(name)} 의 답을 읽을 수 없습니다') from None
    raise FetchError(f'모르는 곳입니다: {name}')


def _hf_rows(answer:list)->list[Found]:
    rows:list = []
    for row in answer[:MAX_ROWS]:
        paper = row["paper"]
        number, title = str(paper["id"]), plain_text(str(paper.get("title") or row.get("title") or ""))
        text = plain_text(str(paper.get("summary") or row.get("summary") or ""))
        if title == "" or re.fullmatch(r"\d{4}\.\d{4,5}", number) is None:
            continue
        rows.append(Found(title=title, url=f'https://huggingface.co/papers/{number}', site="Hugging Face", published=read_time(str(row.get("publishedAt") or paper.get("publishedAt") or "")),
                          text=text, is_paper=True, is_ready=text != ""))
    return rows


# Hacker News 는 글의 링크만 얻음 => 본문은 그 사이트에서 읽음 (거기의 표시를 다시 봄)
def _hn_rows(fetcher:PageFetcher, keywords:list[str], now:datetime, days:int)->list[Found]:
    rows:list = []
    since = int((now - timedelta(days=max(1, days))).timestamp())
    for word in keywords[:3]:
        params = {"query": word, "tags": "story", "hitsPerPage": 30, "numericFilters": f'created_at_i>{since}'}
        answer = json.loads(_get(fetcher, "https://hn.algolia.com/api/v1/search?" + urlencode(params), scope=["hn.algolia.com"]).text)
        for hit in answer["hits"]:
            title, url = plain_text(str(hit.get("title") or "")), str(hit.get("url") or "")
            if title != "" and url.startswith(("http://", "https://")):
                rows.append(Found(title=title, url=url, site=host_of(url), published=read_time(str(hit.get("created_at") or "")), is_tech=True))
    return rows
