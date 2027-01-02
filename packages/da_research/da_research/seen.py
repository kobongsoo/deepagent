#----------------------------------------------------------------------
# 이미 보고한 글 · 같은 글 · 같은 사건 · 지난 글 추리기 · 사용자가 누른 것 (DA-051 T013 · T036 · T037 · T027)
# - 보고한 글은 저장이 끝난 뒤 mark_reported 로 따로 적는다 => 저장에 실패한 글이 내일 빠지지 않게
# - 장부에는 제목 · 링크 · 사이트 · 날짜만. 본문 · 요약은 적지 않는다
# - 지난 글 추리기 : 제목의 이름 · 숫자 낱말이 겹치는 것만 셋까지. 같은 일인지는 모델에 묻는다 (digest.py)
#   AI 활용 금지라 제목만 실은 글은 추리지 않는다 => 그 제목이 모델에 가지 않게 (FR-006b)
# - '한 곳만 보도' : 통신사 글을 그대로 옮긴 곳들은 한 곳으로 센다
#--------------------------------------------------------------------------------
# 호출 예시
# store = SeenStore('~/.deepagent/research.sqlite')
# store.reported_keys(job_id='sch_03', now=now, days=90)            # {'arxiv:2601.00001', 'news.example/a'}
# groups = group_events(rows)                                       # 같은 사건끼리 [[Found, Found], [Found]]
#--------------------------------------------------------------------------------
import os
import re
import sqlite3
import threading
from contextlib import closing
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qsl, urlencode, urlsplit

from .types import Found, PastNews, Taste

__all__ = ["SeenStore", "article_key", "count_origins", "group_events", "is_same_event", "past_candidates"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
TRACKING = re.compile(r"^(?:utm_\w+|fbclid|gclid|igshid|ref|ref_src|spm|cmpid|from|source|mc_cid|mc_eid)$", re.IGNORECASE)
PAPER_NUMBER = re.compile(r"(?:arxiv\.org/(?:abs|pdf|html)/|huggingface\.co/papers/)(\d{4}\.\d{4,5})", re.IGNORECASE)
AGENCY = re.compile(r"[(\[][^()\[\]\n]{0,12}=\s*([가-힣A-Za-z]{2,12})\s*[)\]]")           # '(서울=○○통신)'
STOP_WORDS = {"속보", "단독", "종합", "영상", "포토", "인터뷰", "오늘", "내일", "어제", "관련", "대한", "위해", "the", "and", "for", "with", "from", "of", "in", "on", "to", "a", "an", "is"}
ENDINGS = re.compile(r"(?<=[가-힣]{2})(?:에서는|에서|으로|에게|까지|부터|이라고|라고|은|는|이|가|을|를|에|의|로|와|과|도|만)$")
MARKS = ["like", "dislike"]                     # [좋아요] · [관심 없음]
JOB_TABLES = ["reported", "marks", "blocked"]    # 예약마다 적는 표 => 예약을 옮기거나 지울 때 함께
EVENT_HOURS = 48                                # 이보다 떨어진 날의 글은 다른 사건으로 봄
SAME_BODY = 0.8                                 # 본문 앞부분이 이만큼 겹치면 옮긴 글
BODY_CHARS = 500
MAX_MARKS = 10                                  # 고를 때 모델에 보일 [좋아요] · [관심 없음] 수 (각각, 주제마다)
MAX_PAST = 3                                    # 글 하나에 모델에 물어볼 지난 글 수
PAST_BODY_CHARS = 1200                          # 지난 제목의 낱말을 찾아볼 새 글의 앞부분
MIN_PAST_WORDS = 2                              # 지난 제목의 낱말이 이만큼은 나와야 물어봄


#----------------------------------------------------------------------
# 글의 열쇠 => 같은 글이면 같은 값 (논문은 번호, 그 밖에는 꼬리표를 뗀 주소)
# -in : url = 'https://www.news.example/a/?utm_source=x#top' -out: 'news.example/a'
#----------------------------------------------------------------------
def article_key(url:str)->str:
    paper = PAPER_NUMBER.search(url)
    if paper is not None:
        return f'arxiv:{paper[1]}'
    parts = urlsplit(url)
    host = (parts.hostname or "").lower()
    host = re.sub(r"^(?:www|m|mobile)\.(?=.+\.)", "", host)
    query = urlencode(sorted((name, value) for name, value in parse_qsl(parts.query) if TRACKING.match(name) is None))
    return f'{host}{parts.path.rstrip("/")}' + (f'?{query}' if query != "" else "")


#######################################################################################################
# 보고한 글 장부
#######################################################################################################
class SeenStore:

    # -in : path = '~/.deepagent/research.sqlite'
    def __init__(self, path:str):
        self.path = os.path.expanduser(path)
        self._lock = threading.Lock()
        os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
        if not os.path.exists(self.path):
            os.close(os.open(self.path, os.O_CREAT | os.O_WRONLY, 0o600))       # 나만 읽게
        with closing(self._open()) as db, db:
            db.execute("CREATE TABLE IF NOT EXISTS reported (job_id TEXT, topic TEXT, key TEXT, url TEXT, title TEXT, site TEXT, reported_at TEXT, PRIMARY KEY (job_id, key))")
            # 골라서 요약한 글인지 => 이 칸이 없던 때의 글은 0 (제목만 실은 금지 글인지 알 수 없으므로 잇지 않음)
            columns = [row[1] for row in db.execute("PRAGMA table_info(reported)")]
            if "is_picked" not in columns:
                db.execute("ALTER TABLE reported ADD COLUMN is_picked INTEGER NOT NULL DEFAULT 0")
            db.execute("CREATE TABLE IF NOT EXISTS marks (job_id TEXT, key TEXT, topic TEXT, url TEXT, title TEXT, shown TEXT, mark TEXT, marked_at TEXT, PRIMARY KEY (job_id, key))")
            db.execute("CREATE TABLE IF NOT EXISTS blocked (job_id TEXT, site TEXT, blocked_at TEXT, PRIMARY KEY (job_id, site))")
            db.execute("CREATE TABLE IF NOT EXISTS searches (month TEXT PRIMARY KEY, count INTEGER)")

    def _open(self)->sqlite3.Connection:
        return sqlite3.connect(self.path, timeout=10)

    # 아직 쉬는 기간인 글의 열쇠들 -in : job_id = 예약 번호
    def reported_keys(self, job_id:str, now:datetime, days:int)->set[str]:
        limit = (now - timedelta(days=days)).astimezone(timezone.utc).isoformat()
        with self._lock, closing(self._open()) as db:
            return {row[0] for row in db.execute("SELECT key FROM reported WHERE job_id = ? AND reported_at >= ?", (job_id, limit))}

    #------------------------------------------------------------------
    # 보고했다고 적기 => 보고서를 저장한 뒤에만 부름. 기간이 지난 것은 함께 지움
    # -in : rows = [(주제 이름, 제목, 주소, 사이트)]
    # -option : picked_urls = 그 가운데 골라서 요약한 글의 주소들 => 다음에 '이어진 소식' 으로 이을 수 있음
    #------------------------------------------------------------------
    def mark_reported(self, job_id:str, rows:list[tuple[str, str, str, str]], now:datetime, days:int, picked_urls:set[str]=frozenset()):
        stamp = now.astimezone(timezone.utc).isoformat()
        limit = (now - timedelta(days=days)).astimezone(timezone.utc).isoformat()
        with self._lock, closing(self._open()) as db, db:
            for topic, title, url, site in rows:
                db.execute("INSERT OR REPLACE INTO reported (job_id, topic, key, url, title, site, reported_at, is_picked) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                           (job_id, topic, article_key(url), url, title, site, stamp, int(url in picked_urls)))
            db.execute("DELETE FROM reported WHERE reported_at < ?", (limit,))

    #------------------------------------------------------------------
    # 같은 예약 · 같은 주제로 보고한 글 (FR-030) -out: [PastNews …] 새것부터
    #------------------------------------------------------------------
    def past_news(self, job_id:str, topic:str, now:datetime, days:int)->list[PastNews]:
        limit = (now - timedelta(days=days)).astimezone(timezone.utc).isoformat()
        with self._lock, closing(self._open()) as db:
            rows = db.execute("SELECT title, url, reported_at FROM reported WHERE job_id = ? AND topic = ? AND is_picked = 1 AND reported_at >= ? ORDER BY reported_at DESC, rowid", (job_id, topic, limit)).fetchall()
        return [PastNews(title=title, url=url, reported_at=datetime.fromisoformat(stamp)) for title, url, stamp in rows]

    # 예약 번호 바꾸기 => '지금 한 번 해 보기' 에서 본 글을, 그대로 허락한 예약이 이어받음
    def move_job(self, old_id:str, new_id:str):
        with self._lock, closing(self._open()) as db, db:
            for table in JOB_TABLES:
                db.execute(f'UPDATE OR REPLACE {table} SET job_id = ? WHERE job_id = ?', (new_id, old_id))

    # 예약을 지울 때
    def forget_job(self, job_id:str):
        with self._lock, closing(self._open()) as db, db:
            for table in JOB_TABLES:
                db.execute(f'DELETE FROM {table} WHERE job_id = ?', (job_id,))

    #==================================================================
    # 사용자가 누른 것 (US5) => 예약마다 따로. 언제든 보고 지울 수 있음
    #==================================================================
    #------------------------------------------------------------------
    # [좋아요] · [관심 없음] -in : title = 원래 제목 (모델에 보일 것), shown = 보고서에 적힌 제목 (화면에 보일 것)
    # -in : mark = 'like' | 'dislike' | '' (지움)
    #------------------------------------------------------------------
    def put_mark(self, job_id:str, topic:str, url:str, title:str, shown:str, mark:str, now:datetime):
        assert mark in MARKS + [""], f'mark is wrong'
        with self._lock, closing(self._open()) as db, db:
            db.execute("DELETE FROM marks WHERE job_id = ? AND key = ?", (job_id, article_key(url)))
            if mark != "":
                db.execute("INSERT INTO marks VALUES (?, ?, ?, ?, ?, ?, ?, ?)", (job_id, article_key(url), topic, url, title, shown, mark, now.astimezone(timezone.utc).isoformat()))

    # -out: [{'url', 'topic', 'title', 'mark'}] 새것부터 (화면용)
    def marks(self, job_id:str)->list[dict]:
        with self._lock, closing(self._open()) as db:
            rows = db.execute("SELECT url, topic, shown, mark FROM marks WHERE job_id = ? ORDER BY marked_at DESC, rowid DESC", (job_id,)).fetchall()
        return [{"url": url, "topic": topic, "title": shown, "mark": mark} for url, topic, shown, mark in rows]

    # 다음 고르기에 쓸 것 => 같은 주제의 최근 것만
    def taste(self, job_id:str, topic:str)->Taste:
        found:dict = {}
        with self._lock, closing(self._open()) as db:
            for mark in MARKS:
                rows = db.execute("SELECT title FROM marks WHERE job_id = ? AND topic = ? AND mark = ? ORDER BY marked_at DESC, rowid DESC LIMIT ?", (job_id, topic, mark, MAX_MARKS)).fetchall()
                found[mark] = [row[0] for row in rows]
        return Taste(likes=found["like"], dislikes=found["dislike"])

    # [이 사이트 빼기] -in : site = 'news.example'
    def block_site(self, job_id:str, site:str, now:datetime):
        assert site, f'site is empty'
        with self._lock, closing(self._open()) as db, db:
            db.execute("INSERT OR REPLACE INTO blocked VALUES (?, ?, ?)", (job_id, site, now.astimezone(timezone.utc).isoformat()))

    def blocked_sites(self, job_id:str)->list[dict]:
        with self._lock, closing(self._open()) as db:
            return [{"site": row[0]} for row in db.execute("SELECT site FROM blocked WHERE job_id = ? ORDER BY blocked_at DESC, rowid DESC", (job_id,))]

    # 지우기 -option : site = 이 사이트만 되돌림 (빈칸이면 누른 것 모두)
    def drop_choices(self, job_id:str, site:str=""):
        with self._lock, closing(self._open()) as db, db:
            if site != "":
                db.execute("DELETE FROM blocked WHERE job_id = ? AND site = ?", (job_id, site))
                return
            db.execute("DELETE FROM marks WHERE job_id = ?", (job_id,))
            db.execute("DELETE FROM blocked WHERE job_id = ?", (job_id,))

    # 검색 한 번 쓰기 -out: False = 이번 달 상한에 닿아 쓰지 못함
    def take_search(self, month:str, limit:int)->bool:
        with self._lock, closing(self._open()) as db, db:
            db.execute("INSERT OR IGNORE INTO searches VALUES (?, 0)", (month,))
            changed = db.execute("UPDATE searches SET count = count + 1 WHERE month = ? AND count < ?", (month, limit)).rowcount
            return changed == 1

    def search_count(self, month:str)->int:
        with self._lock, closing(self._open()) as db:
            row = db.execute("SELECT count FROM searches WHERE month = ?", (month,)).fetchone()
            return row[0] if row is not None else 0


#######################################################################################################
# 같은 사건 묶기
#######################################################################################################
# 같은 낱말인지 => '늘어' 와 '늘어난' 처럼 앞이 같으면 같은 것으로 봄. 숫자는 똑같아야
def _is_same_word(one:str, other:str)->bool:
    is_short = min(len(one), len(other)) < 2 or one[0].isdigit() or other[0].isdigit()
    return one == other or (not is_short and (one.startswith(other) or other.startswith(one)))


#----------------------------------------------------------------------
# 이 글이 뒷소식일지도 모르는 지난 글 => 지난 제목의 낱말이 새 글에 얼마나 나오는지로 추림
# -in : title · text = 새 글의 제목과 본문, past = [PastNews …] 새것부터
# -option : topic_words = 주제 이름과 찾는 말 => 그 주제의 글이면 다 들어 있으므로 겹친 것으로 세지 않음
# -out: 많이 겹치는 차례로 MAX_PAST 개까지 (없으면 빈 목록 → 모델에 묻지 않음)
#----------------------------------------------------------------------
def past_candidates(title:str, text:str, past:list[PastNews], topic_words:list[str]=())->list[PastNews]:
    title_words = _title_words(title)
    body_words = _title_words(text[:PAST_BODY_CHARS])
    common = _title_words(" ".join(topic_words))
    rated:list = []
    for spot, one in enumerate(past):
        # 한 자리 숫자도 뺌 => '3월' 과 '3-1 승리' 가 겹친 것이 되지 않게
        old_words = {word for word in _title_words(one.title) if len(word) >= 2 and not any(_is_same_word(word, other) for other in common)}
        if len(old_words) == 0:
            continue
        in_title = {word for word in old_words if any(_is_same_word(word, new_word) for new_word in title_words)}
        in_body = {word for word in old_words - in_title if any(_is_same_word(word, new_word) for new_word in body_words)}
        if len(in_title) + len(in_body) >= MIN_PAST_WORDS:
            rated.append(((2 * len(in_title) + len(in_body)) / len(old_words), -spot, one))
    rated.sort(key=lambda row: (row[0], row[1]), reverse=True)
    return [one for _, _, one in rated[:MAX_PAST]]


# 제목 → 뜻이 있는 낱말들 (조사 · 꾸밈말을 뺌)
def _title_words(title:str)->set[str]:
    clean = re.sub(r"[\[(<【][^\])>】]{1,12}[\])>】]", " ", title.lower())
    words:set = set()
    for word in re.findall(r"[가-힣]+|[a-z][a-z\-]+|\d+(?:\.\d+)?", clean):
        word = ENDINGS.sub("", word)
        if (len(word) >= 2 or word.isdigit()) and word not in STOP_WORDS:
            words.add(word)
    return words


# 겹친 글자 짝의 비율 (0 ~ 1)
def _overlap(left:str, right:str, size:int)->float:
    left, right = re.sub(r"[\W_]+", "", left.lower()), re.sub(r"[\W_]+", "", right.lower())
    left_set = {left[spot:spot + size] for spot in range(len(left) - size + 1)}
    right_set = {right[spot:spot + size] for spot in range(len(right) - size + 1)}
    if len(left_set) == 0 or len(right_set) == 0:
        return 0.0
    return 2 * len(left_set & right_set) / (len(left_set) + len(right_set))


#----------------------------------------------------------------------
# 같은 사건인지 => 헷갈리면 묶지 않음 (다른 일을 하나로 만들면 글이 사라지므로)
#----------------------------------------------------------------------
def is_same_event(one:Found, other:Found)->bool:
    if one.is_paper or other.is_paper:
        return article_key(one.url) == article_key(other.url)
    if one.published is not None and other.published is not None and abs(one.published - other.published) > timedelta(hours=EVENT_HOURS):
        return False
    if is_same_body(one, other):
        return True
    words, other_words = _title_words(one.title), _title_words(other.title)
    numbers, other_numbers = {word for word in words if word[0].isdigit()}, {word for word in other_words if word[0].isdigit()}
    if len(numbers - other_numbers) > 0 and len(other_numbers - numbers) > 0:       # '3일 경기' 와 '4일 경기' => 서로 없는 숫자가 있음
        return False
    shared = {word for word in words if any(word == other_word or (min(len(word), len(other_word)) >= 2 and (word.startswith(other_word) or other_word.startswith(word)))
                                            for other_word in other_words)}
    rate = len(shared) / max(1, min(len(words), len(other_words)))
    return (len(shared) >= 3 and rate >= 0.6) or _overlap(one.title, other.title, size=2) >= 0.65


# 본문을 그대로 옮긴 글인지
def is_same_body(one:Found, other:Found)->bool:
    left, right = one.text[:BODY_CHARS], other.text[:BODY_CHARS]
    return min(len(left), len(right)) >= 80 and _overlap(left, right, size=4) >= SAME_BODY


#----------------------------------------------------------------------
# 같은 사건끼리 묶기 => 묶음의 모든 글과 맞을 때만 넣음 (꼬리를 물고 커지지 않게)
# -out: [[Found …] …] 들어온 차례 그대로
#----------------------------------------------------------------------
def group_events(rows:list[Found])->list[list[Found]]:
    groups:list = []
    for row in rows:
        home = next((group for group in groups if all(is_same_event(row, member) for member in group)), None)
        if home is None:
            groups.append([row])
        else:
            home.append(row)
    return groups


# 통신사 표시 '(서울=○○통신)' (없으면 빈칸)
def _agency(row:Found)->str:
    found = AGENCY.search(row.text[:300])
    return found[1] if found is not None else ""


def _is_same_origin(one:Found, other:Found)->bool:
    is_same_agency = _agency(one) != "" and _agency(one) == _agency(other)
    return one.site == other.site or is_same_body(one, other) or is_same_agency


#----------------------------------------------------------------------
# 따로 취재한 곳의 수 => 같은 사이트 · 옮긴 글 · 같은 통신사 글은 한 곳
#----------------------------------------------------------------------
def count_origins(rows:list[Found])->int:
    origins:list = []                           # [[같은 곳에서 나온 글들]]
    for row in rows:
        home = next((origin for origin in origins if any(_is_same_origin(row, member) for member in origin)), None)
        if home is None:
            origins.append([row])
        else:
            home.append(row)
    return len(origins)
