#----------------------------------------------------------------------
# 검색 서비스 (DA-051 T010) — brave | searxng 를 설정으로 갈아 끼움
# - 밖으로 나가는 것은 찾는 말(과 사이트 이름)뿐. 열쇠는 머리로만 보내고 오류 · 기록에 적지 않는다
# - 한 달 상한을 넘으면 부르지 않는다. 부르기 전에 먼저 센다 (실패해도 값이 나갈 수 있으므로)
# - Brave 의 주소와 답 모양은 공개 문서에서 아는 대로 적은 것. 실제 열쇠로는 확인하지 않음 (2027-01-02)
#--------------------------------------------------------------------------------
# 호출 예시
# search = make_search(kind='brave', fetcher=fetcher, store=store, monthly_limit=300, read_key=lambda: vault.get('search')['key'])
# rows = search.find(words='프로야구 경기 결과', days=1)            # [Found(title, url, site, published)]
# rows = search.find(words='한국 경제', site='news.example.com')    # 그 사이트 안만
#--------------------------------------------------------------------------------
import json
from datetime import datetime, timedelta, timezone
from typing import Callable
from urllib.parse import urlencode, urlsplit

from da_core import ConfigError, FetchError, PortError

from .feeds import plain_text, read_time
from .fetch import PageFetcher, StatusError, host_of, is_same_site
from .types import Found

__all__ = ["BraveSearch", "SearxSearch", "WebSearch", "make_search"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
BRAVE_URL = "https://api.search.brave.com/res/v1/web/search"
MAX_ROWS = 20
MAX_WORDS_CHARS = 200


class WebSearch:
    name = ""

    #------------------------------------------------------------------
    # -in : store = SeenStore (한 달 횟수를 셈), monthly_limit = 한 달 상한
    # -option : read_key = 열쇠를 꺼내는 함수 (부를 때만 꺼내고 들고 있지 않음)
    # -option : url = 검색 서비스 주소 (searxng 는 꼭 있어야 함. brave 는 시험에서만 바꿈)
    #------------------------------------------------------------------
    def __init__(self, fetcher:PageFetcher, store, monthly_limit:int, read_key:Callable[[], str] | None=None, url:str="", now=lambda: datetime.now(timezone.utc)):
        self.fetcher = fetcher
        self.store = store
        self.monthly_limit = monthly_limit
        self.read_key = read_key
        self.url = url
        self.now = now

    #------------------------------------------------------------------
    # 찾기 -in : words = 허락한 찾는 말
    # -option : site = 이 사이트 안만, days = 며칠 안의 글 (0 = 안 가림)
    # -out: [Found] (안 되면 PortError('search', 까닭))
    #------------------------------------------------------------------
    def find(self, words:str, site:str="", days:int=0)->list[Found]:
        assert words, f'words is empty'
        query = " ".join(words.split())[:MAX_WORDS_CHARS]
        if site != "":
            query += f' site:{site}'
        if not self.store.take_search(month=f'{self.now():%Y-%m}', limit=self.monthly_limit):
            raise PortError("search", f'이번 달 검색 횟수({self.monthly_limit}번)를 다 썼습니다')
        try:
            rows = self._rows(self._ask(query=query, days=days))
        except StatusError as e:
            reason = {401: "검색 서비스가 열쇠를 거절했습니다", 403: "검색 서비스가 열쇠를 거절했습니다", 422: "검색 서비스가 찾는 말을 받지 않았습니다",
                      429: "검색 서비스의 사용 한도에 닿았습니다"}.get(e.status, f'검색 서비스가 답하지 않습니다 (응답 {e.status})')
            raise PortError("search", reason) from None
        except FetchError as e:
            raise PortError("search", f'검색 서비스를 부르지 못했습니다 ({e})') from None
        except (ValueError, AttributeError, TypeError, KeyError):
            raise PortError("search", "검색 서비스의 답을 읽을 수 없습니다") from None
        found:list = []
        for title, url, text, stamp in rows[:MAX_ROWS]:
            title, host = plain_text(str(title or "")), host_of(str(url or ""))
            is_web = urlsplit(str(url or "")).scheme in ["http", "https"]
            if title == "" or host == "" or not is_web or (site != "" and not is_same_site(host, site)):
                continue
            found.append(Found(title=title, url=str(url), site=host, published=read_time(str(stamp or "")), text=plain_text(str(text or ""))))
        return found

    def _ask(self, query:str, days:int)->dict: ...
    def _rows(self, answer:dict)->list[tuple]: ...


class BraveSearch(WebSearch):
    name = "brave"

    def _ask(self, query:str, days:int)->dict:
        key = self.read_key() if self.read_key is not None else ""
        if not key:
            raise PortError("search", "검색 서비스의 열쇠가 없습니다")
        params = {"q": query, "count": MAX_ROWS, "country": "KR", "search_lang": "ko", "safesearch": "moderate"}
        if days > 0:
            today = self.now().date()
            params["freshness"] = f'{today - timedelta(days=days)}to{today}'
        address = self.url if self.url != "" else BRAVE_URL
        page = self.fetcher.get_service(f'{address}?{urlencode(params)}', headers={"X-Subscription-Token": key, "Accept": "application/json"}, is_inside=self.url != "")
        return json.loads(page.text)

    def _rows(self, answer:dict)->list[tuple]:
        rows = ((answer.get("news") or {}).get("results") or []) + ((answer.get("web") or {}).get("results") or [])
        return [(row.get("title"), row.get("url"), row.get("description"), row.get("page_age")) for row in rows]


class SearxSearch(WebSearch):
    name = "searxng"

    def _ask(self, query:str, days:int)->dict:
        params = {"q": query, "format": "json", "language": "ko"}
        if days > 0:                            # SearXNG 는 하루 · 한 달 · 한 해만 받음. 나머지는 부르는 쪽이 날짜로 거름
            params["time_range"] = "day" if days <= 1 else "month" if days <= 31 else "year"
        page = self.fetcher.get_service(f'{self.url.rstrip("/")}/search?{urlencode(params)}', headers={"Accept": "application/json"}, is_inside=True)
        return json.loads(page.text)

    def _rows(self, answer:dict)->list[tuple]:
        return [(row.get("title"), row.get("url"), row.get("content"), row.get("publishedDate")) for row in answer.get("results") or []]


#----------------------------------------------------------------------
# 설정값 → 검색 서비스 -in : kind = '' | 'brave' | 'searxng' -out: None = 검색 없음
#----------------------------------------------------------------------
def make_search(kind:str, fetcher:PageFetcher, store, monthly_limit:int, read_key:Callable[[], str] | None=None, url:str="")->WebSearch | None:
    if kind == "":
        return None
    if kind not in ["brave", "searxng"]:
        raise ConfigError(f'[research].search 는 brave · searxng 가운데 하나입니다: {kind}')
    if kind == "searxng" and not url.startswith(("http://", "https://")):
        raise ConfigError("[research].search = \"searxng\" 이면 search_url 에 그 서버 주소를 적어야 합니다")
    maker = BraveSearch if kind == "brave" else SearxSearch
    return maker(fetcher=fetcher, store=store, monthly_limit=monthly_limit, read_key=read_key, url=url if kind == "searxng" else "")
