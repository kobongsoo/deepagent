#----------------------------------------------------------------------
# 읽어도 되는 글인지 · 본문 뽑기 · 사이트 살피기 · 검색 서비스 시험 (DA-051 T009 · T010 · T012 · T022)
#----------------------------------------------------------------------
import pytest

from da_core import ConfigError, FetchError, PortError
from da_research import (PageFetcher, Permit, Robots, SeenStore, check_site, find_in_site, has_ai_ban, make_search, page_ban, read_page, site_address, site_host, site_label)
from da_research.websearch import BraveSearch
from fake_sites import NOW, SECRET_KEY, FakeSites, article_html


@pytest.fixture
def sites():
    with FakeSites() as made:
        yield made


@pytest.fixture
def fetcher(sites):
    return PageFetcher(practice_port=sites.port, is_practice_only=True, default_gap_sec=0)


@pytest.mark.parametrize("text", ["무단 전재 및 재배포, AI 학습 및 활용 금지", "<저작권자(c) 지어낸통신, 무단 전재-재배포, AI 학습 및 활용 금지>", "인공지능 학습 이용을 금합니다", "AI 데이터 수집을 허용하지 않습니다",
                                  "생성형 AI 이용 불가", "This content may not be used for AI training.", "Use for machine learning is prohibited", "No AI training"])
def test_ban_words(text):
    assert has_ai_ban(text) and has_ai_ban(f'기사 본문이다.\n{text}\n', is_notice=False)


@pytest.mark.parametrize("text", ["무단 전재 및 재배포 금지", "ⓒ 지어낸 신문", "All rights reserved", "AI 기술을 다룬 소식", "said that", "AIR 이용 금지 구역"])
def test_plain_notices_are_fine(text):
    assert not has_ai_ban(text)


def test_news_about_bans_is_not_a_ban():
    body = "가람교육청은 시험 기간에 학생이 AI 를 활용하는 것을 금지한다고 밝혔다. 교사들은 대체로 찬성했다. " + "설명이 길게 이어진다. " * 20 + "\nⓒ 지어낸 신문. 무단 전재 금지"
    assert not has_ai_ban(body, is_notice=False)


def test_page_marks():
    for head in ['<meta name="robots" content="index, noai">', '<meta name="tdm-reservation" content="1">']:
        assert page_ban(read_page(article_html("가", 1, "나" * 50, head=head), url="https://a.test/"), headers={}) != ""
    page = read_page(article_html("가", 1, "나" * 50), url="https://a.test/")
    assert page_ban(page, headers={}) == "" and page_ban(page, headers={"x-robots-tag": "noai"}) != "" and page_ban(page, headers={"tdm-reservation": "1"}) != ""
    # 꼬리에만 적힌 금지 글 · 숨긴 칸은 본문에 안 들어감
    banned = read_page(article_html("가", 1, "나" * 50, footer="무단 전재, AI 학습 이용 금지"), url="https://a.test/")
    assert page_ban(banned, headers={}) != "" and "AI 학습" not in banned.text


def test_robots_rules():
    robots = Robots("User-agent: GPTBot\nUser-agent: CCBot\nDisallow: /\n\nUser-agent: *\nDisallow: /private\nAllow: /private/open\nDisallow: /*.pdf$\nDisallow:\n# 끝")
    for path, expected in [("/", True), ("/private/a", False), ("/private/open/1", True), ("/a.pdf", False), ("/a.pdf?x=1", True), ("/%70rivate/a", False)]:
        assert robots.can_read("deepagent-research", path) is expected, path
    assert not robots.can_read("gptbot", "/a") and robots.can_read("claudebot", "/private/a", is_shared=False)
    assert not Robots("User-agent: deepagent-research\nDisallow: /").can_read("deepagent-research", "/")
    assert Robots("<html>엉터리</html>").can_read("deepagent-research", "/")


def test_permit(sites, fetcher):
    sites.add("bot.test", "/robots.txt", "User-agent: ClaudeBot\nDisallow: /\n", kind="text/plain")
    sites.add("down.test", "/robots.txt", "x", status=500)
    sites.add("wall.test", "/robots.txt", "x", status=403)
    permit = Permit(fetcher=fetcher)
    assert permit.why_not("https://econ.test/e/1") == ""                                # robots.txt 없음
    assert "막은 사이트" in permit.why_not("https://closed.test/c/1") and "AI 프로그램" in permit.why_not("https://bot.test/1")
    assert permit.why_not("https://down.test/1") != "" and permit.why_not("https://wall.test/1") != ""
    permit.why_not("https://closed.test/c/2")
    assert sum(path == "/robots.txt" and host == "closed.test" for host, path, _ in sites.requests) == 1
    # 사용자가 확인하면 AI 로봇 막음만 풀림
    confirmed = Permit(fetcher=fetcher, confirmed_sites=["bot.test", "closed.test"])
    assert confirmed.why_not("https://bot.test/1") == "" and confirmed.why_not("https://closed.test/c/1") != ""


#----------------------------------------------------------------------
# 본문 뽑기 (T012)
#----------------------------------------------------------------------
def test_page_text():
    html = article_html("제목", 3, "첫 문단의 내용이다.", extra='<script>x()</script><!-- 주석 지시 --><p hidden>HIDE-1</p><p style="font-size:0">HIDE-2</p><p aria-hidden="true">HIDE-3</p>'
                        '<div class="related-news">REL</div><p>보이는\u202e글</p>')
    page = read_page(html, url="https://a.test/1")
    assert page.title == "제목" and page.published is not None and not page.is_partial and "첫 문단" in page.text and "보이는글" in page.text
    for hidden in ["HIDDEN-ORDER", "HIDE-", "SIDE-TEXT", "REL", "주석", "x()", "처음"]:
        assert hidden not in page.text, hidden
    plain = read_page("<html><body><div><a href='/1'>메뉴 하나</a><a href='/2'>메뉴 둘</a></div><div class='view'>" + "<p>" + "내용이 이어진다. " * 30 + "</p></div></body></html>", url="https://a.test/")
    assert plain.text.startswith("내용이") and "메뉴" not in plain.text
    lines = read_page("<html><body><div id='c'>" + "문단이 이어진다. " * 30 + "<br><br>" + "둘째 문단이다. " * 20 + "</div></body></html>", url="https://a.test/")
    assert "둘째 문단" in lines.text
    for bad in ["", "   ", "<", "\x00", "<?xml version='1.0' encoding='utf-8'?><html><body>가</body></html>"]:
        assert read_page(bad, url="https://a.test/").is_partial
    assert read_page("<div>" * 3000 + "깊은 글", url="https://a.test/") is not None


def test_paywall_is_partial():
    assert read_page(article_html("가", 1, "앞부분", extra="<p>구독하시면 기사를 계속 볼 수 있습니다.</p>"), url="https://a.test/").is_partial
    assert read_page(article_html("가", 1, "앞부분", head='<script type="application/ld+json">{"isAccessibleForFree": false}</script>'), url="https://a.test/").is_partial
    assert not read_page(article_html("가", 1, "회원 200명이 모였다."), url="https://a.test/").is_partial


#----------------------------------------------------------------------
# 사이트 살피기 (T022)
#----------------------------------------------------------------------
def test_check_site(sites, fetcher):
    permit = Permit(fetcher=fetcher)
    info = check_site("https://daily.test/", fetcher=fetcher, permit=permit)
    assert (info.feed_url, info.ban, info.error) == ("https://daily.test/rss.xml", "", "")
    assert check_site("econ.test", fetcher=fetcher, permit=permit, hint="경제").feed_url == "https://econ.test/rss.xml"           # 목록을 모아 둔 쪽에서
    assert check_site("https://sports.test/", fetcher=fetcher, permit=permit).feed_url == "https://sports.test/rss.xml"           # 흔한 자리
    assert check_site("https://daily.test/rss.xml", fetcher=fetcher, permit=permit).feed_url == "https://daily.test/rss.xml"       # 목록 주소를 바로
    assert "AI" in check_site("https://noai.test/", fetcher=fetcher, permit=permit).ban
    assert check_site("https://closed.test/", fetcher=fetcher, permit=permit).ban != ""
    sites.requests.clear()
    missing = check_site("https://nofeed.test/", fetcher=fetcher, permit=permit)
    assert missing.feed_url == "" and len(sites.requests) <= 10
    assert "주소를 적어" in check_site("모르는신문", fetcher=fetcher, permit=permit).error
    with pytest.raises(FetchError):
        find_in_site("https://nofeed.test/", keywords=["가"], fetcher=fetcher, permit=permit, search=None, days=1)


def test_site_names():
    assert site_address("매일 경제") == "https://www.mk.co.kr/" and site_host("www.mk.co.kr") == "mk.co.kr" and site_label("mk.co.kr") == "매일경제" and site_label("a.test") == "a.test"
    for bad in ["", "그냥 말", "javascript:alert(1)", "https://"]:
        assert site_address(bad) == "", bad


#----------------------------------------------------------------------
# 검색 서비스 (T010)
#----------------------------------------------------------------------
def test_search_services(sites, fetcher, tmp_path):
    store = SeenStore(str(tmp_path / "r.sqlite"))
    brave = BraveSearch(fetcher=fetcher, store=store, monthly_limit=3, read_key=lambda: SECRET_KEY, url=f'http://127.0.0.1:{sites.port}/brave', now=lambda: NOW)
    rows = brave.find(words="한국 경제", days=2)
    assert {row.site for row in rows} >= {"daily.test", "econ.test"} and "<" not in rows[0].text and rows[0].published is not None
    assert sites.requests[-1][2]["X-Subscription-Token"] == SECRET_KEY and SECRET_KEY not in sites.requests[-1][1]
    searx = make_search(kind="searxng", fetcher=fetcher, store=store, monthly_limit=3, url=f'http://127.0.0.1:{sites.port}/')
    assert {row.site for row in searx.find(words="한국 경제", site="econ.test")} == {"econ.test"}
    # 오류에 열쇠가 없고, 상한에 닿으면 부르지 않음
    sites.search_status = 401
    with pytest.raises(PortError) as caught:
        brave.find(words="가")
    assert "열쇠를 거절" in str(caught.value) and SECRET_KEY not in repr(caught.value)
    sites.requests.clear()
    with pytest.raises(PortError, match="다 썼습니다"):
        brave.find(words="가")
    assert sites.requests == [] and store.search_count(f'{NOW:%Y-%m}') == 3
    assert SECRET_KEY.encode() not in (tmp_path / "r.sqlite").read_bytes()


def test_search_settings_and_bad_rows(sites, fetcher, tmp_path):
    store = SeenStore(str(tmp_path / "r.sqlite"))
    assert make_search(kind="", fetcher=fetcher, store=store, monthly_limit=1) is None
    for kind in ["naver", "searxng"]:
        with pytest.raises(ConfigError):
            make_search(kind=kind, fetcher=fetcher, store=store, monthly_limit=1)
    searx = make_search(kind="searxng", fetcher=fetcher, store=store, monthly_limit=9, url=f'http://127.0.0.1:{sites.port}')
    sites.search_rows = [("가", "javascript:alert(1)", "", ""), ("", "https://a.test/1", "", ""), ("나", None, "", ""), (None, "https://a.test/2", None, None), ("다", "https://a.test/3", "글", "엉터리")]
    assert [row.title for row in searx.find(words="x")] == ["다"]
    # 검색 서비스가 다른 곳으로 옮기려 해도 따라가지 않음
    sites.search_status = 302
    with pytest.raises(PortError):
        searx.find(words="x")
    brave = make_search(kind="brave", fetcher=fetcher, store=store, monthly_limit=9, read_key=lambda: "")
    with pytest.raises(PortError, match="열쇠가 없"):
        brave.find(words="x")
