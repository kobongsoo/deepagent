#----------------------------------------------------------------------
# 예약 조사 보고에서 오가는 것들의 모양 (DA-051)
# - Topic : 주제 하나 (예약에 적힌 것) · Found : 찾은 글 하나 · TopicResult · ResearchResult : 나온 것
# - 찾은 글의 제목 · 링크 · 날짜는 프로그램이 넣은 것만 쓴다 (모델이 쓴 것은 담지 않음)
#--------------------------------------------------------------------------------
# 호출 예시
# topic = Topic(name='프로야구', keywords=['프로야구 경기 결과'], range='web', pick=3)
# topic = topic_from_dict({'name': '논문', 'keywords': ['AI agent'], 'range': 'sites', 'sites': ['arxiv:cs.AI'], 'pick': 5})
#--------------------------------------------------------------------------------
from dataclasses import dataclass, field
from datetime import datetime

from da_core import ConfigError

__all__ = ["RANGES", "Found", "PastNews", "Progress", "Related", "ResearchStopped", "Taste", "Topic", "TopicResult", "topic_from_dict"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
RANGES = ["web", "web+sites", "sites"]          # 웹 전체 | 웹 전체 + 꼭 볼 사이트 | 고른 사이트만
MAX_PICK = 10
MAX_KEYWORDS = 5
MAX_SITES = 10


# 사용자가 멈췄거나 시간이 다 됨
class ResearchStopped(Exception):

    # -in : reason = 'stopped' 사용자가 멈춤 | 'timeout' 시간 상한
    def __init__(self, reason:str):
        super().__init__({"stopped": "멈췄습니다", "timeout": "정한 시간을 넘어 멈췄습니다"}[reason])
        self.reason = reason


@dataclass
class Topic:
    name:str                                    # 보고서에 보일 이름 '프로야구'
    keywords:list[str]                          # 밖으로 나가는 찾는 말
    range:str = "web"                           # RANGES
    sites:list[str] = field(default_factory=list)       # 'https://…' · 'arxiv:cs.AI' · 'hf_papers' · 'hn'
    pick:int = 3                                # 고를 수
    recent_days:int = 0                         # 며칠 안의 글까지 (0 = 저절로: 논문은 7일, 그 밖에는 지난 보고 뒤)


# 같은 사건을 다룬 다른 글 (보고서의 '관련 기사')
@dataclass
class Related:
    title:str
    url:str
    site:str


@dataclass
class Found:
    title:str
    url:str
    site:str                                    # 사이트 이름이나 주소 'news-a.example'
    published:datetime | None = None
    text:str = ""                               # 초록이나 본문 (메모리에만 둠)
    is_paper:bool = False                       # 논문 => '한 곳만 보도'를 적지 않고 최근 7일까지 봄
    is_tech:bool = False                        # 기술 글 (Hacker News) => 최근 7일까지 봄
    is_ready:bool = False                       # 글이 이미 다 있음 (논문 초록) => 사이트에 다시 가지 않음
    is_partial:bool = False                     # 앞부분만 읽음
    is_title_only:bool = False                  # 모델에 주지 않고 제목 · 링크만 (FR-006b)
    reason:str = ""                             # 제목만 싣는 까닭
    site_count:int = 1                          # 같은 사건을 따로 다룬 곳의 수
    related:list[Related] = field(default_factory=list)


# 전에 보고한 글 (장부의 것) => '이어진 소식' 에 보일 그날 제목 · 날짜
@dataclass
class PastNews:
    title:str
    url:str
    reported_at:datetime


# 사용자가 글마다 누른 것 => 다음에 고를 때 모델에 보일 제목들 (새것부터)
@dataclass
class Taste:
    likes:list[str] = field(default_factory=list)
    dislikes:list[str] = field(default_factory=list)

    @property
    def count(self)->int:
        return len(self.likes) + len(self.dislikes)


@dataclass
class TopicResult:
    topic:Topic
    items:list = field(default_factory=list)            # 고른 글 [Digest] (digest.py)
    title_only:list[Found] = field(default_factory=list)
    found_count:int = 0                         # 찾은 글
    seen_count:int = 0                          # 이미 보고해서 뺀 글
    read_count:int = 0                          # 읽은 글
    error:str = ""                              # 이 주제를 만들지 못한 까닭
    notes:list[str] = field(default_factory=list)       # 검색 상한 등


# 어디까지 했는지 => 화면에 '요약 2/9' 처럼 보이게
@dataclass
class Progress:
    stage:str                                   # '찾기' | '읽기' | '고르기' | '요약' | '정리' | '음성' (앱이 만듦)
    topic:str = ""
    done:int = 0
    total:int = 0

    # 사용자에게 보일 말 '요약 2/9' · '프로야구 읽기 3/8'
    def text(self)->str:
        words = {"찾기": "새 글 찾기", "읽기": "글 읽기", "고르기": "글 고르기", "정리": "요점 정리", "음성": "음성 만들기"}.get(self.stage, self.stage)
        front = f'{self.topic} · {words}' if self.topic != "" else words
        return f'{front} {self.done}/{self.total}' if self.done > 0 and self.total > 0 else front


#----------------------------------------------------------------------
# 예약 · 레시피에 적힌 주제 → Topic (잘못 적었으면 ConfigError)
# -in : values = {'name': '경제', 'keywords': ['한국 경제'], 'range': 'web+sites', 'sites': ['https://…'], 'pick': 3}
#----------------------------------------------------------------------
def topic_from_dict(values:dict)->Topic:
    if not isinstance(values, dict):
        raise ConfigError("주제는 이름과 찾는 말로 적어야 합니다")
    name = str(values.get("name", "")).strip()
    keywords = values.get("keywords", [])
    sites = values.get("sites", [])
    search_range = values.get("range", "web")
    pick = values.get("pick", 3)
    recent_days = values.get("recent_days", 0)
    if name == "":
        raise ConfigError("주제의 이름이 비었습니다")
    for label, rows, limit in [("찾는 말", keywords, MAX_KEYWORDS), ("사이트", sites, MAX_SITES)]:
        is_texts = isinstance(rows, list) and all(isinstance(row, str) and row.strip() != "" for row in rows)
        if not is_texts or len(rows) > limit:
            raise ConfigError(f'{name}: {label}은 빈칸이 아닌 글로 {limit}개까지 적습니다')
    if search_range not in RANGES:
        raise ConfigError(f'{name}: range 는 {" · ".join(RANGES)} 가운데 하나입니다')
    if search_range != "sites" and len(keywords) == 0:
        raise ConfigError(f'{name}: 웹에서 찾으려면 찾는 말이 있어야 합니다')
    if search_range != "web" and len(sites) == 0:
        raise ConfigError(f'{name}: 볼 사이트가 비었습니다')
    if type(pick) is not int or not 1 <= pick <= MAX_PICK:
        raise ConfigError(f'{name}: 고를 수는 1 ~ {MAX_PICK} 입니다')
    if type(recent_days) is not int or not 0 <= recent_days <= 90:
        raise ConfigError(f'{name}: recent_days 는 0 ~ 90 입니다')
    return Topic(name=name, keywords=[" ".join(word.split()) for word in keywords], range=search_range, sites=[site.strip() for site in sites],
                 pick=pick, recent_days=recent_days)
