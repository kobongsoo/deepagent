#----------------------------------------------------------------------
# 공개 글 읽기 (DA-051 T007) — 범위 · 접속 간격 · 크기를 지키며 GET 만 한다
# - 주소 · IP 검사는 da_core/safe_url.py (사내 주소 · 숫자로 위장한 주소 · 옮겨 간 뒤의 주소까지 거절)
# - 한 번에 하나씩만 접속한다. 사이트마다 간격을 두고, arXiv 는 이름이 달라도(rss · export) 한 곳으로 보고 3초에 한 번
# - 쿠키 · 로그인 없음. 우리 프로그램의 이름을 숨기지 않는다 (FR-006c)
#--------------------------------------------------------------------------------
# 호출 예시
# fetcher = PageFetcher()
# page = fetcher.get('https://news.example.com/a', scope=['news.example.com'])        # scope=None 이면 공개된 곳 어디나
# page.text · page.url(옮겨 간 뒤) · page.headers
# fetcher.visited                       # {'news.example.com': 1} 실행 기록에 남길 접속한 곳과 횟수
#--------------------------------------------------------------------------------
import http.client
import re
import threading
import time
import zlib
from dataclasses import dataclass, field
from urllib.parse import urlsplit

from da_core import FetchError, SafeOpener

__all__ = ["USER_AGENT", "Fetched", "PageFetcher", "StatusError", "host_of", "is_same_site"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
USER_AGENT = "deepagent-research/0.1"           # 연락처는 적지 않음 (사용자의 정보가 나가지 않게)
ROBOT_NAME = "deepagent-research"               # robots.txt 에서 찾는 이름
MAX_BYTES = 3_000_000                           # 글 하나의 상한 (압축을 푼 뒤)
TIMEOUT_SEC = 20                                # 글 하나의 시간 상한
SOCKET_TIMEOUT_SEC = 8
DEFAULT_GAP_SEC = 1.0                           # 같은 사이트에 다시 가기까지
SITE_GAPS = {"arxiv.org": 3.0}                  # 이용 조건: 3초에 한 번, 연결 하나
READ_SIZE = 65536
CHARSET = re.compile(rb"""(?:charset|encoding)\s*=\s*["']?\s*([\w-]+)""", re.IGNORECASE)


# 200 이 아닌 답 => 까닭마다 다르게 다룸
class StatusError(FetchError):
    def __init__(self, status:int, message:str):
        super().__init__(message)
        self.status = status


@dataclass
class Fetched:
    url:str                                     # 옮겨 간 뒤의 주소
    data:bytes
    text:str
    content_type:str                            # 'text/html'
    headers:dict = field(default_factory=dict)  # 이름은 소문자


# 'https://www.News.example/a' → 'news.example'
def host_of(url:str)->str:
    try:
        host = (urlsplit(url).hostname or "").lower()
    except ValueError:
        return ""
    return host.removeprefix("www.")


# host 가 site 이거나 그 아래 이름인지 -in : host = 'rss.news.example', site = 'news.example'
def is_same_site(host:str, site:str)->bool:
    host = host.lower().removeprefix("www.")
    site = site.lower().removeprefix("www.")
    return host == site or host.endswith("." + site)


# 글자 표시를 보고 풀기 => 모르는 이름이면 utf-8
def _decode(data:bytes, content_type:str)->str:
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return data.decode("utf-16", errors="replace")
    found = CHARSET.search(content_type.encode("latin-1", errors="ignore")) or CHARSET.search(data[:2048])
    name = found[1].decode("ascii").lower() if found is not None else "utf-8"
    if name in ["euc-kr", "ks_c_5601-1987", "ksc5601", "euckr"]:
        name = "cp949"                          # euc-kr 이라 적고 더 넓은 글자를 쓰는 곳이 많음
    try:
        return data.decode(name, errors="replace").removeprefix("\ufeff")
    except (LookupError, ValueError):
        return data.decode("utf-8", errors="replace").removeprefix("\ufeff")


class PageFetcher(SafeOpener):

    #------------------------------------------------------------------
    # -option : private_nets = 허락한 사내 대역 (default=[] → 사내 주소는 모두 거절)
    # -option : gaps = 사이트마다의 간격 {'arxiv.org': 3.0}, default_gap_sec = 그 밖의 간격
    # -option : practice_port = 연습 · 시험용. 0 보다 크면 '.test' 로 끝나는 이름만 이 컴퓨터의 그 포트로 잇는다
    #           ('.test' 는 실제로 쓰이지 않게 정해 둔 이름이라 진짜 사이트와 섞이지 않음)
    # -option : is_practice_only = True 면 '.test' 밖으로는 나가지 않음
    # -option : is_stopped = 기다리는 동안 멈출지 물을 함수
    #------------------------------------------------------------------
    def __init__(self, private_nets:list | None=None, timeout_sec:float=TIMEOUT_SEC, max_bytes:int=MAX_BYTES, gaps:dict | None=None,
                 default_gap_sec:float=DEFAULT_GAP_SEC, practice_port:int=0, is_practice_only:bool=False, sleep=time.sleep):
        super().__init__(private_nets=private_nets if private_nets is not None else [], timeout_sec=timeout_sec, socket_timeout_sec=min(SOCKET_TIMEOUT_SEC, timeout_sec))
        self.max_bytes = max_bytes
        self.gaps = {**SITE_GAPS, **(gaps or {})}
        self.default_gap_sec = default_gap_sec
        self.practice_port = practice_port
        self.is_practice_only = is_practice_only
        self.sleep = sleep
        self.visited:dict[str, int] = {}
        self._last:dict[str, float] = {}        # 사이트 → 마지막으로 접속이 끝난 때
        self._lock = threading.Lock()           # 한 번에 하나
        self._scope:list[str] | None = None     # 지금 읽는 글에 허락한 사이트
        self._service:tuple | None = None       # 지금 부르는 검색 서비스 (scheme, host, port)

    #------------------------------------------------------------------
    # 글 하나 읽기
    # -in : url = 'https://news.example.com/a'
    # -option : scope = 갈 수 있는 사이트들 (그 아래 이름 포함). None 이면 공개된 곳 어디나. 옮겨 간 주소에도 같게 적용
    # -option : types = 받을 종류의 앞부분 ['text/', 'application/xml'] (None 이면 안 봄)
    # -out: Fetched (안 되면 FetchError, 200 이 아니면 StatusError)
    #------------------------------------------------------------------
    def get(self, url:str, scope:list[str] | None=None, types:list[str] | None=None)->Fetched:
        with self._lock:
            self._scope = scope
            self._service = None
            return self._read(url=url, headers={}, types=types, max_redirects=5)

    #------------------------------------------------------------------
    # 설정에 적은 검색 서비스 부르기 => 옮겨 가지 않음(열쇠가 다른 곳으로 가지 않게)
    # -in : url = 'https://api.search.example/…?q=…', headers = {'X-Key': …}
    # -option : is_inside = True 면 관리자가 적은 사내 · 이 컴퓨터의 서버 (SearXNG)
    #------------------------------------------------------------------
    def get_service(self, url:str, headers:dict, is_inside:bool=False)->Fetched:
        with self._lock:
            parts = urlsplit(url)
            port = parts.port if parts.port is not None else {"http": 80, "https": 443}.get(parts.scheme, 0)
            self._scope = None
            self._service = (parts.scheme, parts.hostname, port) if is_inside else None
            try:
                return self._read(url=url, headers=headers, types=None, max_redirects=0)
            finally:
                self._service = None

    #------------------------------------------------------------------
    # 어디까지 갈지 (옮겨 갈 때마다 불림)
    #------------------------------------------------------------------
    def check_host(self, scheme:str, host:str, port:int):
        if self._service is not None:
            if (scheme, host, port) != self._service:
                raise FetchError(f'검색 서비스가 아닌 곳입니다: {host}')
            return
        is_practice = self._is_practice(host)
        if self.is_practice_only and not is_practice:
            raise FetchError(f'연습에서는 실제 인터넷에 접속하지 않습니다: {host}')
        if not is_practice:
            super().check_host(scheme=scheme, host=host, port=port)
        if self._scope is not None and not any(is_same_site(host, site) for site in self._scope):
            raise FetchError(f'고른 사이트가 아니라서 접속하지 않습니다: {host}')

    def _is_practice(self, host:str)->bool:
        return self.practice_port > 0 and host.endswith(".test")

    def check_ip(self, host:str, port:int)->str:
        if self._service is not None:           # 관리자가 적은 주소 그대로
            return self._resolve_first(host, port)
        if self._is_practice(host):
            return "127.0.0.1"
        return super().check_ip(host=host, port=port)

    def _resolve_first(self, host:str, port:int)->str:
        try:
            return self._resolve(host, port)[0]
        except (OSError, IndexError) as e:
            raise FetchError(f'검색 서비스를 찾을 수 없습니다: {host}') from e

    # 접속 전에 간격 지키기
    def _connect(self, scheme:str, host:str, port:int, ip:str):
        group = next((site for site in self.gaps if is_same_site(host, site)), host.removeprefix("www."))
        gap = self.gaps.get(group, self.default_gap_sec)
        waited = time.monotonic() - self._last.get(group, -1e9)
        if waited < gap:
            self.sleep(gap - waited)
        self._last[group] = time.monotonic()
        self.visited[host] = self.visited.get(host, 0) + 1          # 검사를 모두 지난 접속만 셈
        if self._service is None and self._is_practice(host):
            port = self.practice_port
            scheme = "http"                     # 연습 서버에는 인증서가 없음
        return super()._connect(scheme=scheme, host=host, port=port, ip=ip)

    #------------------------------------------------------------------
    # 열고 · 크기와 시간을 지키며 받고 · 글로 풀기
    #------------------------------------------------------------------
    def _read(self, url:str, headers:dict, types:list[str] | None, max_redirects:int)->Fetched:
        deadline = time.monotonic() + self.timeout_sec
        sent = {"User-Agent": USER_AGENT, "Accept-Language": "ko, en;q=0.8", "Accept-Encoding": "gzip", "Connection": "close", **headers}
        connection, response, _, final_url = self.open_response(url=url, headers=sent, max_redirects=max_redirects)
        host = host_of(final_url)
        try:
            self._check_status(response.status, host)
            received = {name.lower(): value for name, value in response.getheaders()}
            content_type = received.get("content-type", "").split(";")[0].strip().lower()
            if types is not None and content_type != "" and not content_type.startswith(tuple(types)):
                raise FetchError(f'글이 아닌 파일이라서 읽지 않습니다: {host}')
            data = self._body(response=response, packing=received.get("content-encoding", "identity").strip().lower(), deadline=deadline, host=host)
        finally:
            connection.close()
            self._mark_end(host)
        return Fetched(url=final_url, data=data, text=_decode(data, received.get("content-type", "")), content_type=content_type, headers=received)

    # 간격은 접속이 끝난 때부터 셈
    def _mark_end(self, host:str):
        group = next((site for site in self.gaps if is_same_site(host, site)), host)
        self._last[group] = time.monotonic()

    @staticmethod
    def _check_status(status:int, host:str):
        if status == 200:
            return
        if status in [401, 402, 403, 407, 451]:
            raise StatusError(status, f'로그인이나 허락이 필요해 읽지 않습니다: {host}')
        if status in [404, 410]:
            raise StatusError(status, f'글이 없습니다: {host}')
        if status in [429, 503]:
            raise StatusError(status, f'사이트가 잠시 쉬어 달라고 했습니다: {host}')
        raise StatusError(status, f'사이트가 글을 주지 않았습니다 (응답 {status}): {host}')

    def _body(self, response, packing:str, deadline:float, host:str)->bytes:
        if packing not in ["identity", "", "gzip", "x-gzip"]:
            raise FetchError(f'읽을 수 없는 방식으로 압축해 보냈습니다: {host}')
        opener = zlib.decompressobj(wbits=31) if packing in ["gzip", "x-gzip"] else None
        body = bytearray()
        while True:
            if time.monotonic() > deadline:
                raise FetchError(f'받는 시간이 상한을 넘었습니다: {host}')
            try:
                piece = response.read1(READ_SIZE)
                is_end = piece == b""
                if opener is not None and not is_end:
                    piece = opener.decompress(piece, self.max_bytes + 1 - len(body))        # 작은 압축 파일이 크게 부푸는 것을 막음
            except (OSError, http.client.HTTPException, zlib.error) as e:
                raise FetchError(f'받는 도중에 끊겼습니다: {host}') from e
            body += piece
            if len(body) > self.max_bytes:
                raise FetchError(f'글이 너무 큽니다: {host}')
            if is_end:
                return bytes(body)
