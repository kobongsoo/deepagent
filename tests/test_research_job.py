#----------------------------------------------------------------------
# 찾기부터 보고서까지 시험 (DA-051 T016 · T017 · T026 일부 · T036) — 이 컴퓨터 안의 가짜 사이트로만
#----------------------------------------------------------------------
import re
from datetime import timedelta

import pytest
from lxml import html as lxml_html

from da_core import PortError
from da_tool_document.html_file import markdown_to_html
from da_research import PageFetcher, ResearchJob, ResearchStopped, SeenStore, Topic, make_html, make_markdown, make_search
from fake_sites import MORE, NOW, FakeLlm, FakeSites

BASEBALL = Topic(name="프로야구", keywords=["프로야구"], pick=3)
ECONOMY = Topic(name="경제", keywords=["한국 경제"], range="web+sites", sites=["https://econ.test/"], pick=3)


@pytest.fixture
def sites():
    with FakeSites() as made:
        yield made


@pytest.fixture
def make_job(sites, tmp_path):
    def make(topics, llm=None, has_search=True, **options):
        store = options.pop("store", None) or SeenStore(str(tmp_path / "r.sqlite"))
        fetcher = PageFetcher(practice_port=sites.port, is_practice_only=True, default_gap_sec=0)
        search = make_search(kind="searxng" if has_search else "", fetcher=fetcher, store=store, monthly_limit=options.pop("monthly_limit", 300), url=f'http://127.0.0.1:{sites.port}')
        return ResearchJob(job_id="sch_1", name="아침소식", topics=topics, store=store, fetcher=fetcher, search=search, llm=llm or FakeLlm(), now=options.pop("now", NOW), **options)
    return make


def links_of(data:bytes)->list[str]:
    return [link.get("href") for link in lxml_html.document_fromstring(data.decode()).iter("a")]


def test_whole_report(make_job, sites):
    steps:list = []
    llm = FakeLlm()
    result = make_job([BASEBALL, ECONOMY], llm=llm).run(on_progress=steps.append)
    assert result.counts == {"프로야구": 3, "경제": 3} and not result.is_failed and not result.is_empty
    assert {step.stage for step in steps} == {"찾기", "읽기", "고르기", "요약", "정리"} and [(step.done, step.total) for step in steps if step.stage == "요약"][-1] == (6, 6)
    assert len(result.headlines) == 3 and "프로야구" in result.script and "http" not in result.script

    # 제목 · 링크는 사이트의 것 그대로 (SC-002)
    known = {title: f'https://{host}{path}' for host, path, title, _, _ in sites.articles}
    for topic in result.topics:
        for row in [digest.row for digest in topic.items] + topic.title_only:
            assert known[row.title] == row.url.split("?")[0]

    # AI 활용 금지 · 막은 글은 모델에 안 감 (SC-005). 본문을 받지도 않은 막은 글
    asked = "\n".join(llm.questions)
    for hidden in ["NOAI-BODY", "CLOSED-BODY", "단독 기사", "막힌 글", "HIDDEN-ORDER", "노란곰 만세", "뽑아라"]:
        assert hidden not in asked, hidden
    assert ("closed.test", "/c/1") not in [(host, path.split("?")[0]) for host, path, _ in sites.requests]
    economy = result.topics[1]
    assert {row.site for row in economy.title_only} == {"noai.test", "closed.test"} and all(row.reason != "" for row in economy.title_only)
    assert any("시키는 제목" in note for note in result.topics[0].notes)

    # 밖으로 나간 글은 찾는 말과 글 주소뿐
    queries = [path for host, path, _ in sites.requests if host == "127.0.0.1"]
    assert len(queries) == 2 and all(re.match(r"/search\?q=(%ED%94%84%EB%A1%9C%EC%95%BC%EA%B5%AC|%ED%95%9C%EA%B5%AD\+%EA%B2%BD%EC%A0%9C)&", path) for path in queries)


def test_report_html(make_job):
    result = make_job([BASEBALL, ECONOMY]).run()
    data = make_html(result, to_html=markdown_to_html)
    text = data.decode()
    page = lxml_html.document_fromstring(text)
    words = page.text_content()
    for expected in ["아침소식 — 2027년 1월 2일", "오늘의 요점", "제목만 싣는 글", "본 곳과 못 본 곳", "AI 가 고르고 요약했습니다", "한 곳만 보도", "관련 기사", "왜 볼 만한가"]:
        assert expected in words, expected
    assert "⟦" not in text and "<script" not in text and "src=" not in text and all(link.startswith("https://") for link in links_of(data)) and len(links_of(data)) >= 8
    assert MORE[:30] not in text                                         # 원문을 옮기지 않음
    with_audio = make_html(result, to_html=markdown_to_html, audio_name="아침 소식.m4a").decode()
    assert 'src="./%EC%95%84%EC%B9%A8%20%EC%86%8C%EC%8B%9D.m4a"' in with_audio and "media-src 'self'" in with_audio and with_audio.index("<audio") < with_audio.index("오늘의 요점")
    markdown = make_markdown(result)
    assert "](https://sports.test/b/1" in markdown or "](https://daily.test/spo/1" in markdown


def test_single_source_mark(make_job):
    result = make_job([Topic(name="사회", keywords=["가람시"], pick=5), BASEBALL]).run()
    counts = {digest.row.title: (digest.row.site_count, len(digest.row.related)) for topic in result.topics for digest in topic.items}
    bridge = next(value for title, value in counts.items() if "다리" in title)
    assert bridge == (1, 1)                                              # 같은 통신사 글을 옮긴 두 곳 => 한 곳
    assert next(value for title, value in counts.items() if "푸른고래" in title) == (2, 1)
    lines = make_markdown(result).splitlines()
    for title, (count, _) in counts.items():
        source = next(line for line in lines[next(number for number, line in enumerate(lines) if title in line):] if line.startswith("출처:"))
        assert ("한 곳만 보도" in source) == (count == 1), title


def test_reported_only_after_saving(make_job):
    first = make_job([BASEBALL])
    result = first.run()
    assert make_job([BASEBALL]).run().item_count == result.item_count                       # 저장했다고 하기 전에는 그대로 다시 나옴
    first.mark_reported(result)
    again = make_job([BASEBALL]).run()
    urls = {digest.row.url for topic in result.topics for digest in topic.items}
    assert again.topics[0].seen_count >= 3 and not urls & {digest.row.url for topic in again.topics for digest in topic.items}
    first.mark_reported(again)
    last = make_job([BASEBALL]).run()
    assert last.is_empty and not last.is_failed and last.script == "" and "새로 볼 만한 글이 없습니다" in make_html(last, to_html=markdown_to_html).decode()


def test_moved_article_is_not_repeated(make_job, sites):
    sites.add("go.test", "/1", b"", status=302, headers={"Location": "https://sports.test/b/2"})
    sites.search_rows = [("옮겨 가는 프로야구 글", "https://go.test/1", "", NOW.isoformat()), ("은빛늑대", "https://sports.test/b/2", "", NOW.isoformat())]
    job = make_job([BASEBALL])
    result = job.run()
    assert [digest.row.url for digest in result.topics[0].items] == ["https://sports.test/b/2"]
    job.mark_reported(result)
    assert make_job([BASEBALL]).run().is_empty


def test_only_chosen_sites(make_job, sites):
    topic = Topic(name="경제", keywords=["한국 경제"], range="sites", sites=["https://econ.test/"], pick=3)
    sites.add("econ.test", "/rss.xml", '<rss><channel><title>t</title><item><title>한국 경제 안</title><link>https://econ.test/e/2</link></item><item><title>한국 경제 밖</title><link>https://daily.test/eco/1</link></item></channel></rss>', kind="text/xml")
    result = make_job([topic]).run()
    assert sites.hosts() == {"econ.test"} and [digest.row.site for digest in result.topics[0].items] == ["econ.test"]
    assert "한 곳만 보도" not in make_markdown(result)
    # 목록이 없으면 검색 서비스로 그 사이트 안만
    sites.requests.clear()
    sites.add("nofeed.test", "/1", sites.pages[("econ.test", "/e/1")][2])
    sites.search_rows = [("한국 경제 안", "https://nofeed.test/1", "", NOW.isoformat()), ("한국 경제 밖", "https://daily.test/eco/1", "", NOW.isoformat())]
    found = make_job([Topic(name="경제", keywords=["한국 경제"], range="sites", sites=["https://nofeed.test/"])]).run()
    assert found.item_count == 1 and sites.hosts() == {"nofeed.test", "127.0.0.1"}


def test_failures_are_kept_apart(make_job, sites):
    sites.add("broken.test", "/", "x", status=500)
    topics = [Topic(name="경제", keywords=["한국 경제"], range="web+sites", sites=["https://broken.test/", "https://econ.test/"]), Topic(name="빈 곳", keywords=["가"], range="sites", sites=["https://broken.test/"])]
    result = make_job(topics, has_search=False).run()
    assert len(result.topics[0].items) > 0
    assert result.topics[1].error != "" and "broken.test" in result.failed_places and not result.is_failed
    words = make_html(result, to_html=markdown_to_html).decode()
    assert "못 본 곳" in words and "broken.test" in words and "검색 서비스가 정해지지" in words
    nothing = make_job([BASEBALL], has_search=False).run()
    assert nothing.is_failed and "검색 서비스" in nothing.topics[0].error
    # 상한에 닿으면 꼭 볼 사이트만으로
    limited = make_job([ECONOMY], monthly_limit=0).run()
    assert limited.item_count > 0 and any("다 썼습니다" in note for note in limited.topics[0].notes)


def test_admin_limits(make_job, sites):
    result = make_job([BASEBALL, Topic(name="경제", keywords=["한국 경제"], range="sites", sites=["https://econ.test/", "https://daily.test/"])], allowed_ranges=["sites"], admin_sites=["https://econ.test/"]).run()
    assert "관리자" in result.topics[0].error and result.topics[1].items != [] and sites.hosts() == {"econ.test"}
    blocked = make_job([BASEBALL], blocked_sites=["sports.test"]).run()
    assert all(digest.row.site != "sports.test" for digest in blocked.topics[0].items)


def test_age(make_job):
    topic = Topic(name="경제", keywords=["한국 경제"], pick=10)
    assert "한국 경제 옛 기사" not in make_markdown(make_job([topic]).run())
    titles = [digest.row.title for digest in make_job([topic], last_reported=NOW - timedelta(hours=6, minutes=30)).run().topics[0].items]
    assert set(titles) == {"한국 경제 성장률 전망 2.3%로 상향, 누리은행 발표", "한국 경제 유료 기사"}
    assert "한국 경제 옛 기사" in make_markdown(make_job([Topic(name="경제", keywords=["한국 경제"], pick=10, recent_days=30)]).run())


def test_partial_mark(make_job, sites):
    sites.search_rows = [("한국 경제 유료 기사", "https://pay.test/p/1", "", NOW.isoformat())]
    assert "일부만 보고 쓴 요약" in make_markdown(make_job([Topic(name="경제", keywords=["한국 경제"])]).run())


def test_stop_and_timeout(make_job):
    with pytest.raises(ResearchStopped) as stopped:
        make_job([BASEBALL]).run(is_stopped=lambda: True)
    assert stopped.value.reason == "stopped"
    with pytest.raises(ResearchStopped) as timed:
        make_job([BASEBALL], timeout_sec=-1).run()
    assert timed.value.reason == "timeout"


def test_model_failure(make_job):
    class Broken:
        def ask(self, rules, question, max_tokens):
            raise PortError("llm", "모델 서버에 연결할 수 없음")
    result = make_job([BASEBALL], llm=Broken()).run()
    assert result.is_failed and result.item_count == 0 and "모델 서버" in make_html(result, to_html=markdown_to_html).decode()


def test_titles_cannot_change_the_report(make_job, sites):
    title = "한국 경제 **굵게** | 표 <img src=x onerror=alert(1)> ⟦0⟧ [링크](https://evil.test)"
    sites.search_rows = [(title, "https://shape.test/1?a=\"onmouseover=alert(1)", "", NOW.isoformat())]
    sites.add("shape.test", "/1", "<html><body><article><p>" + "한국 경제 이야기가 이어진다. " * 30 + "</p></article></body></html>")
    data = make_html(make_job([Topic(name="경제", keywords=["한국 경제"])]).run(), to_html=markdown_to_html)
    page = lxml_html.document_fromstring(data.decode())
    assert page.xpath("//img") == [] and page.xpath("//@onmouseover") == [] and page.xpath("//@onerror") == [] and links_of(data) != [] and not any(link.startswith("https://evil") for link in links_of(data))
