#----------------------------------------------------------------------
# 모델이 옮긴 문장이 원문에 정말 있는지 (DA-053 FR-006)
# - 빈칸 · 따옴표 · 표 기호처럼 뜻이 없는 글자는 빼고 견준다. 글자 · 숫자가 하나라도 다르면 없는 것으로 본다
#----------------------------------------------------------------------
import re
import unicodedata

from .survey import SurveyDoc

__all__ = ["compact", "find_place", "find_quote", "text_around"]

MIN_QUOTE_CHARS = 5                                     # 이보다 짧으면 어디에나 있을 수 있어 근거로 보지 않음
IGNORED = set("|*#\"'`“”‘’「」『』<>-–—·…_")
ELLIPSIS = re.compile(r"\.{3,}|…")
HEADING = re.compile(r"^(?:#{1,6}\s+(.+)|((?:제\s*\d+\s*[조장절관]|\d+\.)[^\n]*))$", re.MULTILINE)
MAX_PLACE_CHARS = 24


# 뜻 없는 글자를 뺀 글 + 글자마다 원래 자리 -out: ('납기를지키지', [0, 1, 2, 4, …])
def compact(text:str)->tuple[str, list[int]]:
    letters:list = []
    places:list = []
    for index, letter in enumerate(text):
        if letter.isspace() or letter in IGNORED:
            continue
        for changed in unicodedata.normalize("NFKC", letter):           # 전각 '％' → '%'
            letters.append(changed)
            places.append(index)
    return "".join(letters), places


#----------------------------------------------------------------------
# 옮긴 문장의 자리 찾기 => 가운데를 '…' 로 줄였으면 나뉜 것이 모두 차례대로 있어야 함
# -out: (시작, 끝) | None (원문에 없음)
#----------------------------------------------------------------------
def find_quote(text:str, quote:str)->tuple[int, int] | None:
    source, places = compact(unicodedata.normalize("NFC", text))
    parts = [compact(unicodedata.normalize("NFC", part))[0] for part in ELLIPSIS.split(quote)]
    parts = [part for part in parts if part != ""]
    if sum(len(part) for part in parts) < MIN_QUOTE_CHARS:
        return None
    start, cursor = -1, 0
    for part in parts:
        found = source.find(part, cursor)
        if found < 0:
            return None
        if start < 0:
            start = found
        cursor = found + len(part)
    return places[start], places[cursor - 1] + 1


# 문장의 앞뒤 글 => 한 번 더 확인할 때 함께 보임
def text_around(text:str, span:tuple[int, int], chars:int)->str:
    return text[max(0, span[0] - chars):span[1] + chars].strip()


#----------------------------------------------------------------------
# 문장이 있는 자리를 사람이 찾을 수 있게 -out: '3쪽 · 제5조(지체상금)' | ''
#----------------------------------------------------------------------
def find_place(doc:SurveyDoc, quote:str)->str:
    parts:list = []
    # 1) 쪽 (파일을 바로 읽었을 때만 앎)
    for page, page_text in doc.pages:
        if page is not None and find_quote(text=page_text, quote=quote) is not None:
            parts.append(f'{page}쪽')
            break
    # 2) 바로 앞 제목
    span = find_quote(text=doc.text or "", quote=quote)
    if span is not None:
        heading = ""
        for matched in HEADING.finditer(doc.text):
            if matched.start() > span[0]:
                break
            heading = (matched.group(1) or matched.group(2)).strip()
        if len(heading) > MAX_PLACE_CHARS:                # 제목과 본문이 한 줄이면 '제5조(지체상금)' 만
            short = re.match(r"제\s*\d+\s*[조장절관](?:\s*\([^)\n]{1,20}\))?", heading)
            heading = short.group(0) if short is not None else ""
        if heading != "":
            parts.append(heading)
    return " · ".join(parts)
