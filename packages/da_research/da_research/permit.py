#----------------------------------------------------------------------
# 읽어도 되는 글인지 보기 (DA-051 T009 · 결정 3-1)
# 1) robots.txt 가 우리 프로그램이나 모두를 막으면 읽지 않는다 → 제목 · 링크만
# 2) 저작권 글에 'AI 활용 금지' 같은 말이 있으면 → 제목 · 링크만 (사용자가 풀 수 없음)
# 3) 이름난 AI 로봇을 막은 사이트는 사용자가 이용 조건을 확인했다고 고르기 전까지 → 제목 · 링크만
# - 표시를 모두 알아낼 수는 없다. 헷갈리면 제목만 싣는 쪽으로 둔다
#--------------------------------------------------------------------------------
# 호출 예시
# permit = Permit(fetcher=fetcher, confirmed_sites=['news-c.example'])
# permit.why_not('https://news.example.com/a', scope=None)          # '' = 읽어도 됨, 아니면 까닭
# has_ai_ban('ⓒ 무단 전재 및 AI 학습 이용 금지')                    # True
#--------------------------------------------------------------------------------
import re
from urllib.parse import unquote, urlsplit

from da_core import FetchError

from .fetch import ROBOT_NAME, PageFetcher, StatusError, is_same_site
from .page import Page

__all__ = ["AI_BAN_REASON", "Permit", "Robots", "has_ai_ban", "page_ban"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
AI_BAN_REASON = "AI 활용을 금지한 글"
ROBOT_REASON = "자동으로 읽는 것을 막은 사이트"
AI_ROBOT_REASON = "AI 프로그램을 막은 사이트 (이용 조건을 확인하기 전)"
UNKNOWN_REASON = "자동으로 읽어도 되는지 확인하지 못함"
AI_ROBOTS = ["gptbot", "chatgpt-user", "oai-searchbot", "claudebot", "claude-web", "claude-user", "anthropic-ai", "ccbot", "google-extended", "perplexitybot",
             "bytespider", "meta-externalagent", "applebot-extended", "amazonbot", "cohere-ai"]
AI_WORDS = r"(?:(?<![A-Za-z])A\.?\s?I\.?(?![A-Za-z])|인공\s*지능|생성형|machine\s+learning|artificial\s+intelligence|text\s+and\s+data\s+mining|(?<![A-Za-z])TDM(?![A-Za-z]))"
USE_WORDS = r"(?:학습|활용|이용|사용|수집|크롤링|데이터|재가공|요약|train\w*|scrap\w*|min(?:e|ing)|develop\w*|us(?:e|ing)|input)"
BAN_WORDS = r"(?:금지|금합니다|금함|불허|불가|허용하지\s*않|허락하지\s*않|할\s*수\s*없)"
BANS = [re.compile(pattern, re.IGNORECASE) for pattern in [
    rf"{AI_WORDS}[^.\n]{{0,40}}{USE_WORDS}[^.\n]{{0,40}}{BAN_WORDS}",
    rf"{USE_WORDS}[^.\n]{{0,20}}{AI_WORDS}[^.\n]{{0,40}}{BAN_WORDS}",
    rf"(?:may\s+not|must\s+not|not\s+(?:be\s+)?(?:permitted|allowed|used?)|prohibit\w*|forbidden|without\s+(?:prior\s+)?(?:written\s+)?(?:permission|consent)|reserv\w+)[^.\n]{{0,120}}{AI_WORDS}",
    rf"{AI_WORDS}[^.\n]{{0,80}}(?:prohibited|forbidden|not\s+(?:permitted|allowed)|reserved)",
    r"(?<![A-Za-z])no\s*-?\s*ai\b(?:\s*-?\s*(?:training|use))?",
]]
RIGHTS = re.compile(r"저작권|무단|전재|재배포|이용\s*약관|ⓒ|©|\(c\)|copyright|all\s+rights|licen[sc]e|terms\s+of|(?:this|our)\s+(?:content|site|website|article|work)", re.IGNORECASE)
NEAR_CHARS = 120                                # 기사 글에서는 저작권 낱말이 이만큼 가까이 있을 때만
MAX_RULES = 5000


#----------------------------------------------------------------------
# AI 활용 금지 표시가 있는지
# -in : text = 저작권 글이나 글 전체
# -option : is_notice = True 면 저작권 칸의 글 (말이 있으면 바로 금지).
#           False 면 글 전체 => '학교가 AI 활용을 금지했다' 같은 기사와 헷갈리지 않게, 저작권 낱말이 가까이 있거나 그 줄이 거의 그 말뿐일 때만
#----------------------------------------------------------------------
def has_ai_ban(text:str, is_notice:bool=True)->bool:
    for ban in BANS:
        for found in ban.finditer(text):
            if is_notice:
                return True
            around = text[max(0, found.start() - NEAR_CHARS):found.end() + NEAR_CHARS]
            line_start = text.rfind("\n", 0, found.start()) + 1
            line_end = text.find("\n", found.end())
            line = text[line_start:line_end if line_end >= 0 else len(text)].strip()
            if RIGHTS.search(around) is not None or len(found[0]) >= 0.7 * len(line):
                return True
    return False


# 글 하나의 표시 -in : headers = 답의 머리 (이름은 소문자) -out: '' = 써도 됨
def page_ban(page:Page, headers:dict)->str:
    marks = f'{page.robots_meta},{headers.get("x-robots-tag", "").lower()}'
    is_marked = re.search(r"\bnoai\b|\bnoimageai\b", marks) is not None or page.has_tdm_reservation or headers.get("tdm-reservation", "").strip() == "1"
    return AI_BAN_REASON if is_marked or has_ai_ban(page.notice, is_notice=False) else ""


#######################################################################################################
# robots.txt => 표준(RFC 9309)대로 가장 길게 맞는 규칙을 따름 (표준 라이브러리 것은 * 와 길이를 안 봄)
#######################################################################################################
class Robots:

    def __init__(self, text:str):
        self.groups:dict[str, list] = {}        # 로봇 이름(소문자) → [(허락인지, 경로 무늬)]
        names:list = []
        is_rule_before = False
        for line in text.splitlines()[:MAX_RULES]:
            key, colon, value = line.split("#", 1)[0].partition(":")
            key, value = key.strip().lower(), value.strip()
            if colon == "":
                continue
            if key == "user-agent":
                if is_rule_before:              # 앞 묶음이 끝남
                    names = []
                names.append(value.lower())
                self.groups.setdefault(value.lower(), [])
                is_rule_before = False
            elif key in ["allow", "disallow"]:
                is_rule_before = True
                if value != "":                 # 빈 Disallow 는 모두 허락
                    for name in names:
                        self.groups[name].append((key == "allow", value))

    # 이 이름으로 읽어도 되는지 -in : name = 'deepagent-research', path = '/a?b=1'
    # -option : is_shared = False 면 그 이름이 따로 적혔을 때만 봄 (없으면 허락)
    def can_read(self, name:str, path:str, is_shared:bool=True)->bool:
        rules = self.groups.get(name.lower())
        if rules is None:
            rules = self.groups.get("*", []) if is_shared else []
        best_size, is_allowed = -1, True
        for is_allow, pattern in rules:
            if self._matches(pattern, path) and (len(pattern) > best_size or (len(pattern) == best_size and is_allow)):
                best_size, is_allowed = len(pattern), is_allow
        return is_allowed

    # '*' 는 아무 글자나, 끝의 '$' 는 끝. 정규식 대신 차례로 찾음 => 일부러 느리게 만든 무늬에 걸리지 않게
    @staticmethod
    def _matches(pattern:str, path:str)->bool:
        is_end = pattern.endswith("$")
        pieces = [unquote(piece) for piece in pattern.removesuffix("$").split("*")]
        text = unquote(path)
        if not text.startswith(pieces[0]):
            return False
        spot = len(pieces[0])
        for piece in pieces[1:]:
            found = text.find(piece, spot)
            if found < 0:
                return False
            spot = found + len(piece)
        if not is_end:
            return True
        return text.endswith(pieces[-1]) if len(pieces) > 1 else spot == len(text)


class Permit:

    # -in : confirmed_sites = 사용자가 이용 조건을 확인했다고 고른 사이트 (3번만 풀림. 1 · 2번은 그대로)
    def __init__(self, fetcher:PageFetcher, confirmed_sites:list[str] | None=None):
        self.fetcher = fetcher
        self.confirmed_sites = confirmed_sites if confirmed_sites is not None else []
        self._robots:dict[str, Robots | None] = {}          # 'https://news.example' → 규칙 (None = 확인 못 함)

    #------------------------------------------------------------------
    # robots.txt 로 보기 -out: '' = 읽어도 됨, 아니면 까닭
    #------------------------------------------------------------------
    def why_not(self, url:str, scope:list[str] | None=None)->str:
        parts = urlsplit(url)
        origin = f'{parts.scheme}://{parts.netloc}'
        if origin not in self._robots:
            self._robots[origin] = self._load(origin, scope=scope)
        robots = self._robots[origin]
        if robots is None:
            return UNKNOWN_REASON
        path = (parts.path or "/") + (f'?{parts.query}' if parts.query != "" else "")
        if not robots.can_read(ROBOT_NAME, path):
            return ROBOT_REASON
        is_confirmed = any(is_same_site(parts.hostname or "", site) for site in self.confirmed_sites)
        if not is_confirmed and any(not robots.can_read(name, path, is_shared=False) for name in AI_ROBOTS):
            return AI_ROBOT_REASON
        return ""

    # 없으면(404) 규칙 없음, 막거나 답이 없으면 확인 못 함
    def _load(self, origin:str, scope:list[str] | None)->Robots | None:
        try:
            return Robots(self.fetcher.get(f'{origin}/robots.txt', scope=scope).text)
        except StatusError as e:
            return Robots("") if e.status in [400, 404, 410] else None
        except FetchError:
            return None
