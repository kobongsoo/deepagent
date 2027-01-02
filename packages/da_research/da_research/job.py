#----------------------------------------------------------------------
# 조사 보고 한 번 (DA-051) — 찾기 → 거르기 → 읽기 → 고르기 → 요약 → 보고서 재료
# - 여기서는 저장 · 예약 · 알림을 하지 않는다. 결과(ResearchResult)를 받은 쪽이 허락한 폴더에 저장한 뒤
#   mark_reported 를 따로 부른다 (저장에 실패한 글이 다음에 빠지지 않게)
# - 주제마다 따로 한다. 한 주제 · 한 사이트가 실패해도 나머지는 나온다
# - 읽어도 되는지(permit)를 모델에 보내기 전에 본다. 읽지 못한 글은 모델에 주지 않고 제목만 싣는다
#--------------------------------------------------------------------------------
# 호출 예시
# store = SeenStore('~/.deepagent/research.sqlite')
# fetcher = PageFetcher()
# search = make_search(kind='brave', fetcher=fetcher, store=store, monthly_limit=300, read_key=read_key)        # kind='' 이면 None
# job = ResearchJob(job_id='sch_03', name='아침소식', topics=[Topic('경제', ['한국 경제'])], store=store, fetcher=fetcher, search=search, llm=llm)
# result = job.run(on_progress=print, is_stopped=lambda: False)     # 멈추면 ResearchStopped
# data = make_html(result, to_html=markdown_to_html)                                          # 저장은 부른 쪽이
# job.mark_reported(result)                                         # 저장이 끝난 뒤
#--------------------------------------------------------------------------------
import re
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Callable

from da_core import FetchError, PortError

from .digest import Digest, find_past, make_audio_script, make_headlines, summarize
from .fetch import PageFetcher, host_of, is_same_site
from .llm import Llm
from .orders import has_order, remove_orders
from .page import read_page
from .permit import Permit, page_ban
from .pick import pick_by_taste
from .seen import SeenStore, article_key, count_origins, group_events
from .site import find_in_site, site_host, site_label
from .sources import find_known, is_known_source, known_label
from .types import RANGES, Found, Progress, Related, ResearchStopped, Topic, TopicResult
from .websearch import WebSearch

__all__ = ["ResearchJob", "ResearchResult", "read_article"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
PAPER_DAYS = 7                                  # 논문 · 기술 글은 최근 7일까지 (FR-010)
FIRST_DAYS = 2                                  # 처음 돌릴 때 보는 날수
MAX_NEWS_DAYS = 7                               # 오래 쉬었어도 이보다 앞은 안 봄
MAX_QUERIES = 3                                 # 주제 하나에 검색하는 횟수
READ_PER_PICK = 4                               # 고를 수의 몇 배까지 읽을지
MIN_READS, MAX_READS = 8, 24
MAX_READY = 60                                  # 이미 글이 있는 논문은 이만큼까지 고르기에 보임
MAX_TITLE_ONLY = 5                              # 주제마다 제목만 싣는 글
MAX_SHOWN_DISLIKED = 5                          # 주제마다 보일 '관심 없음과 비슷해 뺀 글'
FUTURE_HOURS = 24                               # 이보다 앞날로 적힌 날짜는 믿지 않음
ARTICLE_TYPES = ["text/html", "application/xhtml"]


@dataclass
class ResearchResult:
    name:str
    now:datetime
    topics:list[TopicResult] = field(default_factory=list)
    headlines:list[str] = field(default_factory=list)                   # 오늘의 요점 (3줄까지)
    script:str = ""                                                     # 음성 대본 (실을 글이 없으면 빈칸)
    seen_places:list[str] = field(default_factory=list)
    failed_places:dict[str, str] = field(default_factory=dict)          # 이름 → 까닭
    left_out_sites:list[str] = field(default_factory=list)              # 사용자가 [이 사이트 빼기] 로 뺀 곳
    visited:dict[str, int] = field(default_factory=dict)                # 접속한 서버 → 횟수 (실행 기록용)
    elapsed_sec:float = 0.0

    @property
    def item_count(self)->int:
        return sum(len(topic.items) for topic in self.topics)

    # 실을 것이 하나도 없음 => '새로 볼 만한 글이 없습니다'
    @property
    def is_empty(self)->bool:
        return self.item_count == 0 and all(len(topic.title_only) == 0 for topic in self.topics)

    # 모든 주제가 실패 => 새 글이 없는 날과 다름 (FR-032 의 실패로 셈)
    @property
    def is_failed(self)->bool:
        return len(self.topics) > 0 and all(topic.error != "" for topic in self.topics)

    # 주제마다의 수 {'경제': 3}
    @property
    def counts(self)->dict[str, int]:
        return {topic.topic.name: len(topic.items) for topic in self.topics}


class ResearchJob:

    #------------------------------------------------------------------
    # -in : job_id = 예약 번호 (본 글을 예약마다 따로 셈), name = 보고서 이름, topics = [Topic]
    # -in : store = SeenStore, fetcher = PageFetcher, search = WebSearch 나 None, llm = ask(rules, question, max_tokens) 가 있는 것
    # -option : now = 지금 (시각대가 있는 값. 보고서의 날짜도 이 시각대로), last_reported = 지난 보고가 끝난 때
    # -option : guide = 레시피 본문 (고르는 기준), minutes = 음성 길이
    # -option : allowed_ranges = 관리자가 허락한 범위, admin_sites = 관리자가 정한 사이트 (비면 사용자가 고름)
    # -option : confirmed_sites = 이용 조건을 확인했다고 고른 사이트, blocked_sites = [이 사이트 빼기] (장부에 적힌 것에 더함)
    # -option : seen_days = 다시 싣지 않는 날수, max_items = 한 번에 볼 글, timeout_sec = 전체 상한
    #------------------------------------------------------------------
    def __init__(self, job_id:str, name:str, topics:list[Topic], store:SeenStore, fetcher:PageFetcher, search:WebSearch | None, llm:Llm, now:datetime | None=None,
                 last_reported:datetime | None=None, guide:str="", minutes:int=3, allowed_ranges:list[str]=RANGES, admin_sites:list[str]=(), confirmed_sites:list[str]=(),
                 blocked_sites:list[str]=(), seen_days:int=90, max_items:int=400, timeout_sec:float=900):
        assert job_id, f'job_id is empty'
        assert len(topics) > 0, f'topics is empty'
        self.job_id = job_id
        self.name = name
        self.topics = topics
        self.store = store
        self.fetcher = fetcher
        self.search = search
        self.llm = llm
        self.now = now if now is not None else datetime.now().astimezone()
        assert self.now.tzinfo is not None, f'now is wrong'
        self.last_reported = last_reported
        self.guide = guide
        self.minutes = minutes
        self.allowed_ranges = allowed_ranges
        self.admin_sites = admin_sites
        self.blocked_sites = [site_host(site) or site for site in blocked_sites] + [row["site"] for row in store.blocked_sites(job_id)]
        self.permit = Permit(fetcher=fetcher, confirmed_sites=[site_host(site) or site for site in confirmed_sites])
        self.seen_days = seen_days
        self.max_items = max_items
        self.timeout_sec = timeout_sec

    #------------------------------------------------------------------
    # 처음부터 보고서 재료까지 (오래 걸림 → 웹에서는 asyncio.to_thread 로)
    # -option : on_progress = Progress 를 받는 함수, is_stopped = 멈춤을 눌렀는지
    # -out: ResearchResult (멈추거나 시간이 다 되면 ResearchStopped)
    #------------------------------------------------------------------
    def run(self, on_progress:Callable[[Progress], None] | None=None, is_stopped:Callable[[], bool] | None=None)->ResearchResult:
        started = time.monotonic()
        self._deadline = started + self.timeout_sec
        self._tell = on_progress if on_progress is not None else lambda progress: None
        self._is_stopped = is_stopped if is_stopped is not None else lambda: False
        self._result = ResearchResult(name=self.name, now=self.now, left_out_sites=list(self.blocked_sites))
        reported = self.store.reported_keys(job_id=self.job_id, now=self.now, days=self.seen_days)
        self._reported = reported
        taken:set = set()                       # 앞 주제에 이미 실은 글 => 한 보고서에 두 번 싣지 않음

        # 1) 주제마다 찾기 · 읽기 · 고르기
        picked:list = []                        # [(TopicResult, [Found])]
        for topic in self.topics:
            self._check()
            outcome = TopicResult(topic=topic)
            self._result.topics.append(outcome)
            try:
                picked.append((outcome, self._choose(topic, outcome=outcome, reported=reported, taken=taken)))
            except PortError as e:
                outcome.error = e.message

        # 2) 요약 => '요약 2/9' 처럼 전체에서 몇 번째인지 알림
        total = sum(len(rows) for _, rows in picked)
        done = 0
        for outcome, rows in picked:
            try:
                for row in rows:
                    self._check()
                    done += 1
                    self._tell(Progress(stage="요약", topic=outcome.topic.name, done=done, total=total))
                    self._summarize(row, outcome=outcome)
            except PortError as e:
                outcome.error = e.message if len(outcome.items) == 0 else ""
                outcome.notes.append(f'일부만 요약했습니다 ({e.message})')

        # 3) 오늘의 요점 · 음성 대본
        self._check()
        self._tell(Progress(stage="정리"))
        digests = [digest for outcome in self._result.topics for digest in outcome.items]
        try:
            # 주제마다 첫 글이 앞에 오게 => 첫 주제의 글로만 요점이 채워지지 않게
            ordered = sorted(enumerate(digests), key=lambda pair: (self._place(pair[1]), pair[0]))
            self._result.headlines = make_headlines(llm=self.llm, digests=[digest for _, digest in ordered])
        except PortError:
            self._result.headlines = [digest.points[0] for digest in digests[:3]]
        self._result.script = make_audio_script(name=self.name, day=self.now, headlines=self._result.headlines,
                                                topics=[(outcome.topic.name, outcome.items) for outcome in self._result.topics], minutes=self.minutes)
        self._result.visited = dict(self.fetcher.visited)
        self._result.elapsed_sec = time.monotonic() - started
        return self._result

    #------------------------------------------------------------------
    # 보고했다고 적기 => 보고서 파일을 저장한 뒤에만 부름
    #------------------------------------------------------------------
    def mark_reported(self, result:ResearchResult):
        rows:list = []
        picked_urls = {digest.row.url for outcome in result.topics for digest in outcome.items}
        for outcome in result.topics:
            name = outcome.topic.name
            for row in [digest.row for digest in outcome.items] + outcome.title_only:
                rows.append((name, row.title, row.url, row.site))
                rows += [(name, one.title, one.url, one.site) for one in row.related]
        self.store.mark_reported(job_id=self.job_id, rows=rows, now=self.now, days=self.seen_days, picked_urls=picked_urls)

    # 그 주제에서 몇 번째 글인지
    def _place(self, digest:Digest)->int:
        return next(outcome.items.index(digest) for outcome in self._result.topics if digest in outcome.items)

    def _check(self):
        if self._is_stopped():
            raise ResearchStopped("stopped")
        if time.monotonic() > self._deadline:
            raise ResearchStopped("timeout")

    #######################################################################################################
    # 주제 하나
    #######################################################################################################
    def _choose(self, topic:Topic, outcome:TopicResult, reported:set, taken:set)->list[Found]:
        # 1) 찾기
        self._tell(Progress(stage="찾기", topic=topic.name))
        rows = self._find(topic, outcome=outcome)
        outcome.found_count = len(rows)

        # 2) 겹친 글 · 본 글 · 오래된 글 · 시키는 제목 빼기
        rows = self._filter(rows, topic=topic, outcome=outcome, reported=reported, taken=taken)
        rows = self._rank(rows, topic=topic)[:self.max_items]

        # 3) 읽어도 되는 글만 읽기 => 안 되는 글은 제목만
        ready = self._read(rows, topic=topic, outcome=outcome, taken=taken)
        outcome.title_only = [row for row in rows if row.is_title_only][:MAX_TITLE_ONLY]
        taken.update(article_key(row.url) for row in outcome.title_only)

        # 4) 같은 사건 묶기 => 가장 긴 글이 대표, 나머지는 관련 기사
        candidates:list = []
        for group in group_events(ready):
            lead = max(group, key=lambda row: (not row.is_partial, len(row.text)))
            lead.site_count = count_origins(group)
            lead.related = [Related(title=row.title, url=row.url, site=row.site) for row in group if row is not lead]
            candidates.append(lead)

        # 5) 모델이 번호로 고르기
        self._check()
        self._tell(Progress(stage="고르기", topic=topic.name, total=len(candidates)))
        taste = self.store.taste(job_id=self.job_id, topic=topic.name)
        numbers, is_fallback, disliked = pick_by_taste(llm=self.llm, topic=topic, rows=candidates, guide=self.guide, taste=taste)
        if taste.count > 0:
            outcome.notes.append(f'전에 누른 것을 보고 골랐습니다 (좋아요 {len(taste.likes)} · 관심 없음 {len(taste.dislikes)})')
        for number in disliked[:MAX_SHOWN_DISLIKED]:        # 무엇이 빠졌는지 보여 주어, 잘못 뺐으면 되돌릴 수 있게
            outcome.notes.append(f'관심 없음과 비슷해 뺀 글: {candidates[number].title}')
        if len(disliked) > MAX_SHOWN_DISLIKED:
            outcome.notes.append(f'관심 없음과 비슷해 뺀 글이 {len(disliked) - MAX_SHOWN_DISLIKED}개 더 있습니다')
        if is_fallback:
            outcome.notes.append("AI 가 고르지 못해 프로그램이 정한 차례로 골랐습니다")
        picked = [candidates[number] for number in numbers]
        for row in picked:
            taken.add(article_key(row.url))
            taken.update(article_key(one.url) for one in row.related)
        return picked

    def _summarize(self, row:Found, outcome:TopicResult):
        digest = summarize(llm=self.llm, row=row)
        if len(digest.points) > 0:
            if not row.is_paper:                # 논문은 저마다 다른 글이라 잇지 않음
                past = self.store.past_news(job_id=self.job_id, topic=outcome.topic.name, now=self.now, days=self.seen_days)
                digest.past = find_past(llm=self.llm, digest=digest, past=past, topic_words=[outcome.topic.name] + outcome.topic.keywords)
            outcome.items.append(digest)
            return
        row.is_title_only, row.reason = True, "원문과 맞는 요약을 만들지 못함"
        outcome.title_only.append(row)

    #------------------------------------------------------------------
    # 며칠 안의 글을 볼지 -out: (이때부터, 검색에 줄 날수)
    #------------------------------------------------------------------
    def _since(self, topic:Topic, is_paper:bool)->tuple[datetime, int]:
        if topic.recent_days > 0:
            days = topic.recent_days
        elif is_paper:
            days = PAPER_DAYS
        elif self.last_reported is not None:
            since = max(self.last_reported, self.now - timedelta(days=MAX_NEWS_DAYS))
            return since, max(1, (self.now - since).days + 1)
        else:
            days = FIRST_DAYS
        return self.now - timedelta(days=days), days

    #------------------------------------------------------------------
    # 찾기 => 곳마다 따로 실패. 하나도 못 보았으면 PortError
    #------------------------------------------------------------------
    def _find(self, topic:Topic, outcome:TopicResult)->list[Found]:
        if topic.range not in self.allowed_ranges:
            raise PortError("research", "관리자가 허락하지 않은 찾을 범위입니다")
        rows:list = []
        failures:list = []
        success = 0
        # 1) 웹 전체 검색
        if topic.range != "sites":
            if self.search is None:
                failures.append("검색 서비스가 정해지지 않아 웹에서 찾지 못했습니다")
            else:
                _, days = self._since(topic, is_paper=False)
                for word in topic.keywords[:MAX_QUERIES]:
                    self._check()
                    try:
                        rows += self.search.find(words=word, days=days)
                        success += 1
                        self._mark_seen("웹 검색")
                    except PortError as e:
                        failures.append(e.message)
                        self._result.failed_places["웹 검색"] = e.message
                        break
        # 2) 꼭 볼 사이트
        admin_hosts = [site_host(site) or site for site in self.admin_sites]
        for site in topic.sites if topic.range != "web" else []:
            self._check()
            is_known = is_known_source(site)
            label = known_label(site) if is_known else site_label(site_host(site) or site)
            is_admin_ok = len(admin_hosts) == 0 or site in self.admin_sites or any(is_same_site(site_host(site), host) for host in admin_hosts)
            if not is_admin_ok:
                self._result.failed_places[label] = "관리자가 정한 사이트가 아닙니다"
                failures.append(f'{label}: 관리자가 정한 사이트가 아닙니다')
                continue
            try:
                if is_known:
                    _, days = self._since(topic, is_paper=True)
                    rows += find_known(site, keywords=topic.keywords, fetcher=self.fetcher, now=self.now, days=days)
                else:
                    _, days = self._since(topic, is_paper=False)
                    found, ban = find_in_site(site, keywords=topic.keywords, fetcher=self.fetcher, permit=self.permit, search=self.search, days=days, hint=topic.name)
                    for row in found:
                        if ban != "" and is_same_site(row.site, site_host(site)):
                            row.is_title_only, row.reason = True, ban
                    # '이 사이트만' 이면 목록에 걸린 바깥 글은 뺌
                    rows += [row for row in found if topic.range != "sites" or is_same_site(row.site, site_host(site))]
                success += 1
                self._mark_seen(label)
            except (FetchError, PortError) as e:
                reason = e.message if isinstance(e, PortError) else str(e)
                failures.append(f'{label}: {reason}')
                self._result.failed_places[label] = reason
        if success == 0:
            raise PortError("research", " · ".join(dict.fromkeys(failures)) or "볼 곳이 없습니다")
        outcome.notes += [failure for failure in dict.fromkeys(failures) if "검색" in failure]
        return rows

    def _mark_seen(self, label:str):
        if label not in self._result.seen_places:
            self._result.seen_places.append(label)

    def _filter(self, rows:list[Found], topic:Topic, outcome:TopicResult, reported:set, taken:set)->list[Found]:
        kept:dict = {}                          # 열쇠 → Found
        order_count = 0
        for row in rows:
            key = article_key(row.url)
            if any(is_same_site(host_of(row.url), site) for site in self.blocked_sites) or key in taken:
                continue
            if key in reported:
                outcome.seen_count += 1
                continue
            if not self._is_recent(row, topic=topic):
                continue
            if has_order(row.title):            # 제목으로 시키는 글은 싣지도 않음
                order_count += 1
                continue
            before = kept.get(key)
            # 같은 글이면 내용이 더 든 것을 남김. 한쪽이라도 금지면 금지
            if before is not None:
                is_better = len(row.text) > len(before.text)
                is_banned, reason = before.is_title_only or row.is_title_only, before.reason or row.reason
                keep = row if is_better else before
                keep.is_title_only, keep.reason = is_banned, reason
                kept[key] = keep
                continue
            kept[key] = row
        if order_count > 0:
            outcome.notes.append(f'AI 에게 시키는 제목의 글 {order_count}개를 뺐습니다')
        return list(kept.values())

    def _is_recent(self, row:Found, topic:Topic)->bool:
        if row.published is None:               # 날짜를 모르면 읽은 뒤에 다시 봄
            return True
        since, _ = self._since(topic, is_paper=row.is_paper or row.is_tech)
        return since <= row.published <= self.now + timedelta(hours=FUTURE_HOURS)

    #------------------------------------------------------------------
    # 프로그램이 매기는 차례 => 찾는 말이 많이 든 글, 그다음 새 글
    #------------------------------------------------------------------
    def _rank(self, rows:list[Found], topic:Topic)->list[Found]:
        def score(row:Found)->float:
            title, text = row.title.lower(), row.text[:1500].lower()
            points = 0.0
            for keyword in topic.keywords + [topic.name]:
                words = [word for word in re.split(r"\s+", keyword.lower()) if len(word) >= 2]
                if len(words) > 0:
                    points += 2 * sum(word in title for word in words) / len(words) + sum(word in text for word in words) / len(words)
            return points
        rated = [(score(row), row.published.timestamp() if row.published is not None else 0.0, row) for row in rows]
        # 논문 목록은 분야 전체라 찾는 말이 든 것만 (하나도 없으면 그대로)
        matched = {id(row) for points, _, row in rated if points > 0}
        has_match = any(id(row) in matched for row in rows if row.is_paper)
        rated = [one for one in rated if not (one[2].is_paper and has_match and id(one[2]) not in matched)]
        return [row for _, _, row in sorted(rated, key=lambda one: (-one[0], -one[1]))]

    #------------------------------------------------------------------
    # 글 읽기 => 읽어도 되는지 본 뒤에만. 못 읽으면 제목만 싣는 쪽으로 표시
    # -out: 모델에 보여도 되는 글들
    #------------------------------------------------------------------
    def _read(self, rows:list[Found], topic:Topic, outcome:TopicResult, taken:set)->list[Found]:
        ready = [row for row in rows if row.is_ready and not row.is_title_only][:MAX_READY]
        limit = min(MAX_READS, max(MIN_READS, topic.pick * READ_PER_PICK))
        unread = [row for row in rows if not row.is_ready and not row.is_title_only][:limit]
        scope = [site_host(site) for site in topic.sites if not is_known_source(site)] if topic.range == "sites" else None
        if scope is not None and "hn" in topic.sites:
            scope = None                        # Hacker News 를 고른 것은 거기 걸린 바깥 글을 보겠다는 뜻
        opened:list = []
        opened_keys:set = set()
        for number, row in enumerate(unread, start=1):
            self._check()
            self._tell(Progress(stage="읽기", topic=topic.name, done=number, total=len(unread)))
            reason = read_article(row, fetcher=self.fetcher, permit=self.permit, scope=scope)
            if reason != "":
                row.is_title_only, row.reason = True, reason
                continue
            # 옮겨 간 뒤의 주소가 이미 본 글이거나 방금 읽은 글일 수 있음 => 읽은 뒤에 한 번 더 봄
            key = article_key(row.url)
            if key in self._reported:
                outcome.seen_count += 1
            elif key not in taken and key not in opened_keys and self._is_recent(row, topic=topic):
                opened_keys.add(key)
                opened.append(row)
        for row in ready:
            row.text, _ = remove_orders(row.text)
        outcome.read_count = len(ready) + len(opened)
        return opened + ready if len(ready) == 0 else self._rank(opened + ready, topic=topic)


#----------------------------------------------------------------------
# 글 하나 읽기 => 읽어도 되는지 본 뒤에만. 보고서를 만들 때와 [더 물어보기] 가 함께 씀
# -in : row = 찾은 글 (읽으면 본문 · 날짜 · 제목을 채움), scope = 이 사이트들 밖으로는 나가지 않음 (None 이면 어디든)
# -out: '' = 읽음, 아니면 제목만 싣는 까닭
#----------------------------------------------------------------------
def read_article(row:Found, fetcher:PageFetcher, permit:Permit, scope:list[str] | None)->str:
    reason = permit.why_not(row.url, scope=scope)
    if reason != "":
        return reason
    try:
        opened = fetcher.get(row.url, scope=scope, types=ARTICLE_TYPES)
    except FetchError:
        return "글을 열지 못함"
    if host_of(opened.url) != host_of(row.url):                         # 다른 사이트로 옮겨 갔으면 그곳의 규칙도
        reason = permit.why_not(opened.url, scope=scope)
        if reason != "":
            return reason
    page = read_page(html=opened.text, url=opened.url)
    reason = page_ban(page, headers=opened.headers)
    if reason != "":
        return reason
    text, _ = remove_orders(page.text)
    excerpt, _ = remove_orders(row.text)
    row.text = text if len(text) >= len(excerpt) else excerpt
    if len(row.text) < 40:
        return "읽을 글이 없음"
    row.is_partial = page.is_partial
    row.published = row.published or page.published
    is_cut = row.title.endswith(("…", "..."))
    if page.title != "" and (page.has_own_title or is_cut) and not has_order(page.title):
        row.title = page.title              # 검색 결과의 제목은 잘리는 일이 있음
    row.site = host_of(opened.url)
    row.url = opened.url if article_key(opened.url) != article_key(row.url) else row.url
    return ""
