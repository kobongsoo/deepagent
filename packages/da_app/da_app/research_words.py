#----------------------------------------------------------------------
# 말 → 조사 보고의 칸 (DA-051 T021) — "매일 아침 6시에 프로야구랑 경제 뉴스 html 하고 음성으로 보고해줘"
# - 시각 · '지금' · 형식 · 음성 길이는 프로그램이 읽는다 (when.py 와 아래 규칙)
# - 주제 이름과 찾는 말만 모델이 뽑는다. 말에 없는 사이트는 모델이 적어도 버린다
# - 모자란 것은 지어내지 않고 물을 말로 돌려준다 (FR-004)
#--------------------------------------------------------------------------------
# 호출 예시
# found = read_words(text='매일 아침 6시에 …', llm=parts.llm, defaults=recipe.research)
# found.values      # {'every': '매일 06:00', 'topics': [...], 'outputs': ['html', 'audio'], 'minutes': 3}
# found.questions   # [] 면 바로 확인 카드로
#--------------------------------------------------------------------------------
import json
import re
from dataclasses import dataclass, field

from da_core import PortError
from da_research import RANGES, is_known_source, site_host

from .when import read_when

__all__ = ["WordsFound", "read_words"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
MAX_WORDS_CHARS = 500
MAX_TOPICS = 6
MAX_KEYWORDS = 3
MAX_PICK = 10
TOO_WIDE = {"뉴스", "소식", "기사", "최신뉴스", "오늘뉴스", "주요뉴스", "전체", "인터넷", "새소식", "오늘의뉴스", "헤드라인"}
NO_AUDIO = re.compile(r"(?:음성|소리|오디오)\S*\s*(?:없이|빼|말고|필요\s*없|만들지)|(?:html|문서|보고서|글)\s*(?:로|으로)?\s*만(?=\s|$)", re.IGNORECASE)
AUDIO_MINUTES = re.compile(r"(?:음성|소리|오디오)\S*\s*(?:은|는|을|를|약|한)?\s*(\d{1,2})\s*분|(\d{1,2})\s*분\s*(?:짜리|분량|정도)?\s*(?:의\s*)?(?:음성|소리|오디오)")
LATEST = re.compile(r"늦어도\s*(?:(오전|오후|낮)\s*)?(\d{1,2})\s*시(?:\s*(?:까지|전))?(?:는|에는)?")
ASK_TOPIC = "무엇을 찾을까요? 분야나 이름을 적어 주세요 (예: 경제, 프로야구, 반도체)"

RULES = """사용자의 부탁에서 인터넷으로 찾아볼 주제만 뽑아 JSON 하나로 적는다. 다른 글은 적지 않는다.
{"topics": [{"name": "짧은 주제 이름", "keywords": ["검색할 말"], "range": "web", "sites": [], "pick": 3}]}
- 부탁에 나온 주제마다 하나씩, 말한 차례대로. 부탁에 없는 주제는 더하지 않는다.
- keywords 는 검색창에 넣을 짧은 말 1~2개. 우리나라 소식이면 한국어로, 외국 논문 · 기술이면 영어로.
- range: 사이트를 말하지 않았으면 "web". 어디를 '꼭 · 함께' 보라고 하면 "web+sites". '만 · 에서만' 보라고 하면 "sites".
- sites: 부탁에 적힌 신문사 이름이나 주소를 적힌 그대로. 없으면 [].
- pick: 몇 개라고 말했으면 그 수, 아니면 3.
- 이름에는 '뉴스' '소식' '보고' 를 빼고 분야만 적는다. 예: "골프랑 주식 뉴스 보고해줘" → 골프, 주식 두 개. "철강 소식 html만" → 철강 하나.
- 보고서 · 음성 · 시각은 주제가 아니다."""


@dataclass
class WordsFound:
    values:dict = field(default_factory=dict)           # make_order 에 줄 칸들 (모르는 것은 없음)
    questions:list[str] = field(default_factory=list)   # 사용자에게 물을 말
    clock:str = ""                                      # 시각만 알았을 때 (화면의 칸을 미리 채움)
    is_now:bool = False


# '늦어도 오후 1시' → ('13:00', 나머지 말)
def _read_latest(text:str)->tuple[str, str]:
    found = LATEST.search(text)
    if found is None:
        return "", text
    hour = int(found[2])
    if found[1] in ["오후", "낮"] and hour < 12:
        hour += 12
    rest = text[:found.start()] + " " + text[found.end():]
    return (f'{hour:02d}:00' if hour < 24 else ""), rest


def _read_outputs(text:str)->dict:
    values:dict = {}
    if NO_AUDIO.search(text) is not None:
        values["outputs"] = ["html"]
    elif re.search(r"음성|소리|오디오|읽어|들려|듣", text) is not None:
        values["outputs"] = ["html", "audio"]
    minutes = AUDIO_MINUTES.search(text)
    if minutes is not None and 1 <= int(minutes[1] or minutes[2]) <= 10:
        values["minutes"] = int(minutes[1] or minutes[2])
    return values


#----------------------------------------------------------------------
# 모델의 답 → 주제들 => 모양이 틀린 것 · 말에 없는 사이트 · 너무 넓은 주제는 버림
#----------------------------------------------------------------------
def _clean_topics(answer:str, text:str)->list[dict]:
    found = re.search(r"\{.*\}", answer, re.DOTALL)
    try:
        rows = json.loads(found[0]).get("topics", []) if found is not None else []
    except (ValueError, AttributeError):
        return []
    joined = re.sub(r"\s", "", text).lower()
    topics:list = []
    for row in rows if isinstance(rows, list) else []:
        name = " ".join(str(row.get("name", "")).split())[:30] if isinstance(row, dict) else ""
        if name == "" or name.replace(" ", "") in TOO_WIDE or name in [topic["name"] for topic in topics]:
            continue
        given = row.get("keywords") if isinstance(row.get("keywords"), list) else []
        keywords = [" ".join(str(word).split())[:60] for word in given if str(word).strip() != ""][:MAX_KEYWORDS]
        sites:list = []
        for site in row.get("sites") if isinstance(row.get("sites"), list) else []:
            shown = re.sub(r"\s", "", str(site)).lower()
            is_said = shown != "" and re.sub(r"^https?://|/$", "", shown) in joined
            if is_said and (is_known_source(str(site)) or site_host(str(site)) != ""):
                sites.append(str(site).strip())
        kind = row.get("range") if row.get("range") in RANGES else "web"
        if len(sites) == 0:
            kind = "web"
        elif kind == "web":
            kind = "web+sites"
        pick = row.get("pick")
        topics.append({"name": name, "keywords": keywords or [name], "range": kind, "sites": sites, "pick": pick if type(pick) is int and 1 <= pick <= MAX_PICK else 3})
    return topics[:MAX_TOPICS]


#----------------------------------------------------------------------
# 말 읽기
# -in : text = 부탁한 말, llm = ask(rules, question, max_tokens) 가 있는 것
# -option : topics = 레시피에 적어 둔 주제 => 있으면 모델에 묻지 않음, every = 이미 정해진 주기 (터미널의 --every)
# -out: WordsFound
#----------------------------------------------------------------------
def read_words(text:str, llm, topics:list[dict] | None=None, every:str="")->WordsFound:
    found = WordsFound()
    latest, rest = _read_latest(" ".join(text.split())[:MAX_WORDS_CHARS])
    if latest != "":
        found.values["late_until"] = latest

    # 1) 언제
    if every == "":
        when = read_when(rest)
        rest, found.clock, found.is_now = when.rest, when.clock, when.is_now
        if when.every is not None:
            found.values["every"] = when.every.text()
        elif when.is_now:
            found.values["every"] = ""
        else:
            found.questions.append(when.question)
    else:
        found.values["every"] = every

    # 2) 형식
    found.values.update(_read_outputs(rest))

    # 3) 주제 => 레시피에 적힌 것이 있으면 그대로
    if topics:
        found.values["topics"] = topics
        return found
    try:
        names = _clean_topics(llm.ask(RULES, rest, max_tokens=500), text=rest) if rest != "" else []
        question = ASK_TOPIC
    except PortError as e:
        names, question = [], f'주제를 읽지 못했습니다 ({e.message}). 칸에 직접 적어 주세요'
    if len(names) == 0:
        found.questions.append(question)
    else:
        found.values["topics"] = names
    return found
