#----------------------------------------------------------------------
# 공개 글 읽기 · 목록 읽기 시험 (DA-051 T005 · T007 · T011)
#----------------------------------------------------------------------
import time

import pytest

from da_core import FetchError, SafeOpener
from da_research import PageFetcher, StatusError, find_known, host_of, is_same_site, parse_feed, read_time
from fake_sites import NOW, PAPERS, FakeSites, article_html, rss, zipped


@pytest.fixture
def sites():
    with FakeSites() as made:
        yield made


def make_fetcher(sites, **options):
    return PageFetcher(practice_port=sites.port, is_practice_only=True, default_gap_sec=options.pop("default_gap_sec", 0), sleep=options.pop("sleep", time.sleep), **options)


# 이름 풀기만 바꾼 읽기 => 실제로 접속하려 하면 connected 에 남음
class Resolving(PageFetcher):

    def __init__(self, addresses:dict, **options):
        super().__init__(default_gap_sec=0, **options)
        self.addresses, self.connected = addresses, []

    def _resolve(self, host, port):
        return self.addresses[host] if host in self.addresses else SafeOpener._resolve(host, port)

    def _open_socket(self, ip, port):
        self.connected.append(ip)
        raise OSError("시험에서는 접속하지 않음")


def test_inside_and_disguised_addresses_are_refused():
    fetcher = Resolving({"in.example": ["10.0.0.5"], "mixed.example": ["93.184.216.34", "127.0.0.1"], "six.example": ["::ffff:192.168.0.3"], "nat.example": ["64:ff9b::7f00:1"],
                         "to4.example": ["2002:7f00:1::"], "meta.example": ["169.254.169.254"]})
    for url in ["http://127.0.0.1/", "http://127.1/", "http://0x7f000001/", "http://2130706433/", "http://017700000001/", "http://0/", "http://[::1]/", "http://[::ffff:127.0.0.1]/",
                "http://localhost/", "http://10.0.0.5/", "http://in.example/", "http://mixed.example/", "http://six.example/", "http://nat.example/", "http://to4.example/", "http://meta.example/",
                "ftp://news.example/", "file:///etc/passwd", "http://user:pw@in.example/", "http://in.example:8085/v1", "http://in.example:22/"]:
        with pytest.raises(FetchError):
            fetcher.get(url)
    assert fetcher.connected == [] and fetcher.visited == {}
    # 공개 주소는 본 그 IP 로 접속
    fetcher.addresses["ok.example"] = ["93.184.216.34"]
    with pytest.raises(FetchError, match="접속할 수 없"):
        fetcher.get("https://ok.example/")
    assert fetcher.connected == ["93.184.216.34"]


def test_practice_never_leaves(sites):
    fetcher = make_fetcher(sites)
    with pytest.raises(FetchError, match="연습"):
        fetcher.get("https://news.example/")
    # 연습이 아니면 '.test' 도 보통 이름일 뿐 => 이 컴퓨터로 잇지 않음
    plain = Resolving({"daily.test": ["127.0.0.1"]})
    with pytest.raises(FetchError, match="사내 주소"):
        plain.get("http://daily.test/")


def test_scope_and_redirects(sites):
    fetcher = make_fetcher(sites)
    sites.add("daily.test", "/away", b"", status=302, headers={"Location": "https://econ.test/e/1"})
    sites.add("daily.test", "/inside", b"", status=302, headers={"Location": "http://127.0.0.1/secret"})
    sites.add("daily.test", "/plain", b"", status=302, headers={"Location": "http://daily.test/eco/1"})
    sites.add("daily.test", "/loop", b"", status=302, headers={"Location": "/loop"})
    assert fetcher.get("https://daily.test/away").url == "https://econ.test/e/1"
    sites.requests.clear()
    with pytest.raises(FetchError, match="고른 사이트"):
        fetcher.get("https://daily.test/away", scope=["daily.test"])
    with pytest.raises(FetchError, match="고른 사이트"):
        fetcher.get("https://econ.test/e/1", scope=["daily.test"])
    with pytest.raises(FetchError):
        fetcher.get("https://daily.test/inside")
    with pytest.raises(FetchError, match="암호화"):
        fetcher.get("https://daily.test/plain")
    with pytest.raises(FetchError, match="여러 번"):
        fetcher.get("https://daily.test/loop")
    assert sites.hosts() == {"daily.test"}
    assert is_same_site("rss.daily.test", "www.daily.test") and not is_same_site("notdaily.test", "daily.test")


def test_size_time_type_and_packing(sites):
    fetcher = make_fetcher(sites, max_bytes=50_000, timeout_sec=1)
    sites.add("daily.test", "/big", "가" * 60_000)
    sites.add("daily.test", "/bomb", zipped("0" * 5_000_000), headers={"Content-Encoding": "gzip"})
    sites.add("daily.test", "/gz", zipped("안녕"), headers={"Content-Encoding": "gzip"})
    sites.add("daily.test", "/br", b"xx", headers={"Content-Encoding": "br"})
    sites.add("daily.test", "/slow", "느림" * 200, headers={"X-Slow": "1"})
    sites.add("daily.test", "/kr", "경제 소식".encode("cp949"), kind="text/html; charset=euc-kr")
    sites.add("daily.test", "/meta", '<meta charset="euc-kr">경제'.encode("cp949"), kind="text/html")
    sites.add("daily.test", "/file", b"%PDF", kind="application/pdf")
    for path, reason in [("/big", "큽니다"), ("/bomb", "큽니다"), ("/br", "압축"), ("/slow", "시간")]:
        with pytest.raises(FetchError, match=reason):
            fetcher.get(f'https://daily.test{path}')
    assert fetcher.get("https://daily.test/gz").text == "안녕" and fetcher.get("https://daily.test/kr").text == "경제 소식" and "경제" in fetcher.get("https://daily.test/meta").text
    with pytest.raises(FetchError, match="글이 아닌"):
        fetcher.get("https://daily.test/file", types=["text/html"])
    sites.add("daily.test", "/no", "x", status=403)
    with pytest.raises(StatusError) as caught:
        fetcher.get("https://daily.test/no")
    assert caught.value.status == 403


def test_gap_and_name(sites):
    waits:list = []
    fetcher = make_fetcher(sites, gaps={"daily.test": 3.0}, sleep=waits.append)
    for url in ["https://daily.test/eco/1", "https://rss.daily.test/none", "https://econ.test/e/1"]:
        try:
            fetcher.get(url)
        except StatusError:
            pass
    assert len(waits) == 1 and 2.5 < waits[0] <= 3.0                     # 이름이 달라도 한 곳
    headers = sites.requests[0][2]
    assert headers["User-Agent"].startswith("deepagent-research") and "Cookie" not in headers and "@" not in str(headers)
    assert headers["Host"] == "daily.test" and fetcher.visited["daily.test"] == 1
    assert PageFetcher().gaps["arxiv.org"] == 3.0


def test_feeds():
    feed = parse_feed(text=rss([("a.test", "/1", "제목 <b>하나</b>", 1, "본문")], notice="무단 전재 금지", base="https://a.test"), url="https://a.test/rss")
    assert (feed.items[0].title, feed.items[0].url, feed.items[0].summary) == ("제목 하나", "https://a.test/1", "본문") and "무단" in feed.notice
    assert (NOW - feed.items[0].published).total_seconds() == 3600
    atom = ('<feed xmlns="http://www.w3.org/2005/Atom"><title>t</title><entry><title>둘</title><link rel="self" href="/no"/><link href="/2"/>'
            '<updated>2027-01-02T00:00:00Z</updated><summary type="html">&lt;p&gt;가 &amp;amp; 나&lt;/p&gt;</summary></entry></feed>')
    item = parse_feed(text=atom, url="https://a.test/atom").items[0]
    assert (item.url, item.summary) == ("https://a.test/2", "가 & 나")
    rdf = ('<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#" xmlns="http://purl.org/rss/1.0/" xmlns:dc="http://purl.org/dc/elements/1.1/"><channel><title>t</title></channel>'
           '<item><title>셋</title><link>javascript:alert(1)</link></item><item><title>넷</title><link>https://a.test/4</link><dc:date>2027-01-01</dc:date></item></rdf:RDF>')
    assert [row.title for row in parse_feed(text=rdf, url="https://a.test/").items] == ["넷"]
    assert read_time("엉터리") is None


@pytest.mark.parametrize("text", [
    '<!DOCTYPE rss [<!ENTITY a "aaaa"><!ENTITY b "&a;&a;&a;">]><rss><channel><title>&b;</title></channel></rss>',
    '<!DOCTYPE rss SYSTEM "file:///etc/passwd"><rss><channel/></rss>',
    "<html><body>목록 아님</body></html>", "<rss><channel>", "", "<a>" * 500,
])
def test_bad_feeds_are_refused(text):
    with pytest.raises(FetchError):
        parse_feed(text='<?xml version="1.0"?>' + text, url="https://a.test/")


#----------------------------------------------------------------------
# 이름난 곳 => 실제 이름이지만 접속은 이 컴퓨터의 시험 서버로만
#----------------------------------------------------------------------
class Rerouted(PageFetcher):
    def check_ip(self, host, port):
        return "127.0.0.1"

    def _connect(self, scheme, host, port, ip):
        return super()._connect(scheme="http", host=host, port=port, ip=ip)

    def _open_socket(self, ip, port):
        return super()._open_socket("127.0.0.1", self.server_port)


def test_known_sources(sites):
    fetcher = Rerouted(default_gap_sec=0, gaps={"arxiv.org": 0}, sleep=lambda seconds: None)
    fetcher.server_port = sites.port
    sites.add("rss.arxiv.org", "/rss/cs.AI", sites.papers_xml, kind="text/xml")
    sites.add("huggingface.co", "/api/daily_papers", '[{"paper": {"id": "2701.00011", "title": "Agent Memory", "summary": "text"}, "publishedAt": "2027-01-01T00:00:00Z"}, {"paper": {"id": "../x", "title": "bad", "summary": "t"}}]')
    sites.add("hn.algolia.com", "/api/v1/search", '{"hits": [{"title": "Agent post", "url": "https://blog.test/1", "created_at": "2027-01-01T00:00:00Z"}, {"title": "Ask", "url": null}]}')
    rows = find_known("arxiv:cs.AI", keywords=["AI agent"], fetcher=fetcher, now=NOW, days=7)
    assert [row.title for row in rows] == [title for _, title, _, kind in PAPERS if kind != "replace"]
    assert rows[0].text.startswith("We present") and rows[0].url == "https://arxiv.org/abs/2701.00011" and rows[0].is_ready and rows[0].is_paper
    assert [row.url for row in find_known("hf_papers", keywords=[], fetcher=fetcher, now=NOW, days=7)] == ["https://huggingface.co/papers/2701.00011"]
    found = find_known("hn", keywords=["AI agent"], fetcher=fetcher, now=NOW, days=7)
    assert [(row.site, row.is_ready) for row in found] == [("blog.test", False)]
    # 바쁘다고 하면 한 번만 다시
    sites.add("rss.arxiv.org", "/rss/cs.AI", "busy", status=503)
    sites.requests.clear()
    with pytest.raises(FetchError):
        find_known("arxiv:cs.AI", keywords=[], fetcher=fetcher, now=NOW, days=7)
    assert len(sites.requests) == 2


def test_host_header_has_no_plain_port(sites):
    make_fetcher(sites).get("https://daily.test/eco/1")
    assert sites.requests[-1][2]["Host"] == "daily.test"
    assert host_of("https://WWW.Daily.test/a") == "daily.test" and "ⓒ" in article_html("가", 1, "나")
