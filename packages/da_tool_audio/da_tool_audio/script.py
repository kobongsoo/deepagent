#----------------------------------------------------------------------
# 문서의 글 → 읽을 대본 (DA-049)
# - 읽지 않을 것(링크 · 근거 번호 · 쪽 번호 · 그림 · 차트)을 빼고, 표는 '항목, 값' 으로 풀어 적는다
# - 긴 글은 문단으로 나눈다 => 통째로 만들면 메모리를 두 배로 쓰고(10.7 → 18.8GB), 틀린 곳만 다시 만들 수 없음
#
# 호출 예시
# script = make_script('# 안내\n예산은 42,000,000원입니다.')
# script.pieces[1].spoken                 # '예산은 사천이백만 원입니다.'
#----------------------------------------------------------------------
import re
from dataclasses import dataclass, field

from .reading import sino_number, to_spoken

__all__ = ["MADE_RATIO", "Piece", "Script", "clean_text", "make_script"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
MAX_PIECE_CHARS = 260                         # 조각 하나의 글자 수 (읽는 말 기준)
MAX_TABLE_ROWS = 10                           # 이보다 긴 표는 읽지 않음
SPOKEN_CHARS_PER_SEC = 6.3                    # 읽는 말 1초에 읽는 글자 수 (빈칸 포함)
MADE_RATIO = 0.45                             # 만드는 시간 = 소리 길이 × 이 값 (잰 값 0.38 에 여유)
GAP_SEC = 0.5                                 # 문단 사이의 쉼

EVIDENCE = re.compile(r"\s?\[(?:[df]_[0-9a-z]+(?:\s?[,·]\s?)?)+\]")
IMAGE = re.compile(r"!\[[^\]]*\]\([^)]*\)")
LINK = re.compile(r"\[([^\]]*)\]\((?:https?:|/|\.|#|mailto:)[^)]*\)")
ADDRESS = re.compile(r"(?:https?://|www\.)[^\s)>\]가-힣]+")
VISUAL = re.compile(r"^\s*\[(?:차트|도식|그림|이미지|카드)\s*[:：].*\]\s*$")
PAGE_NUMBER = re.compile(r"^\s*(?:[-–]\s*\d{1,4}\s*[-–]|\d{1,4}\s*/\s*\d{1,4}|(?:페이지|쪽|[Pp]age)\s*\d{1,4}|\d{1,4}\s*쪽?)\s*$")
RULE_LINE = re.compile(r"^\s*(?:[-*_=─━]\s*){3,}$")
TABLE_RULE = re.compile(r"^\s*\|?\s*:?-{2,}:?\s*(?:\|\s*:?-{2,}:?\s*)*\|?\s*$")
NEEDS_CHECK = re.compile(r"\[\s*확인\s*필요\s*(?::\s*([^\]]*))?\]")
BULLET = re.compile(r"^\s*(?:[-*+•▪■□●○◆◇▶▷❍◦ㅇ]|[oO](?=\s))\s+")
NUMBERED = re.compile(r"^\s*(\d{1,2})[.)]\s+")
SENTENCE_END = re.compile(r"(?<=[.!?。])\s+")


@dataclass
class Piece:
    text:str                                  # 적힌 글
    spoken:str                                # 읽는 말
    numbers:list = field(default_factory=list)      # 이 조각에서 읽는 말로 바꾼 수들


@dataclass
class Script:
    pieces:list = field(default_factory=list)
    notes:list = field(default_factory=list)  # 승인 화면에 알릴 것 ['12줄짜리 표 1개는 읽지 않음']

    def spoken(self)->str:
        return "\n".join(piece.spoken for piece in self.pieces)

    def text(self)->str:
        return "\n".join(piece.text for piece in self.pieces)

    # 어림한 소리 길이(초)
    def seconds(self)->float:
        chars = sum(len(piece.spoken) for piece in self.pieces)
        return chars / SPOKEN_CHARS_PER_SEC + GAP_SEC * max(0, len(self.pieces) - 1)


# '| 가 | 나 |' → ['가', '나']
def _cells(line:str)->list[str]:
    return [cell.strip() for cell in line.strip().strip("|").split("|")]


#----------------------------------------------------------------------
# 표 → 읽을 줄들 -in : ['| 항목 | 금액 |', '|---|---|', '| 여비 | 3만 원 |'] -out: (['여비, 금액 3만 원.'], note)
# => 제목 줄이 있으면 둘째 칸부터 제목을 앞에 붙임. 빈 칸은 건너뜀
#----------------------------------------------------------------------
def _read_table(lines:list[str])->tuple[list[str], str]:
    has_head = len(lines) > 1 and TABLE_RULE.match(lines[1]) is not None
    rows = [_cells(line) for line in lines if TABLE_RULE.match(line) is None]
    head = rows[0] if has_head else []
    body = rows[1:] if has_head else rows
    if len(body) > MAX_TABLE_ROWS:
        return [f'{len(body)}줄짜리 표가 있습니다. 표는 문서에서 보세요.'], f'{len(body)}줄짜리 표는 읽지 않음'
    spoken:list = []
    for row in body:
        words:list = []
        for number, cell in enumerate(row):
            if cell == "":
                continue
            cell = "없음" if cell in ("-", "–", "—") else cell
            name = head[number] if 0 < number < len(head) else ""
            words.append(f'{name} {cell}'.strip() if name != cell else cell)
        if len(words) > 0:
            spoken.append(", ".join(words) + ".")
    return spoken, ""


#----------------------------------------------------------------------
# 읽지 않을 것 빼기 -in : text = 문서의 글 (마크다운) -out: (lines:list = [(줄, 제목인지)], notes:list)
#----------------------------------------------------------------------
def clean_text(text:str)->tuple[list, list]:
    checks = len(NEEDS_CHECK.findall(text))
    text = re.sub(r"<br\s*/?>", ", ", text)
    text = re.sub(r"<!--.*?-->|</?[a-zA-Z][^<>]*>", "", text, flags=re.DOTALL)
    text = re.sub(r"^```.*?^```\s*$", "", text, flags=re.DOTALL | re.MULTILINE)
    text = EVIDENCE.sub("", text)
    text = IMAGE.sub("", text)
    text = LINK.sub(r"\1", text)
    text = ADDRESS.sub("", text)
    text = NEEDS_CHECK.sub(lambda found: f'확인 필요 {found.group(1)}'.strip() if found.group(1) else "확인 필요", text)

    lines:list = []
    notes:list = []
    visuals = 0
    table:list = []
    for line in text.replace("\r\n", "\n").split("\n") + [""]:
        if line.count("|") >= 2 and line.strip().startswith("|"):
            table.append(line)
            continue
        if len(table) > 0:                          # 표가 끝남
            read_lines, note = _read_table(table)
            lines += [(row, False) for row in read_lines]
            notes += [note] if note != "" else []
            table = []
        if VISUAL.match(line) is not None:
            visuals += 1
            continue
        if line.strip() == "" or PAGE_NUMBER.match(line) is not None or RULE_LINE.match(line) is not None:
            continue
        is_heading = re.match(r"^\s*#{1,6}\s", line) is not None
        clean = re.sub(r"^\s*#{1,6}\s+", "", re.sub(r"^\s*>\s?", "", line))
        clean = BULLET.sub("", clean)
        clean = NUMBERED.sub(lambda found: sino_number(int(found.group(1))) + " 번, ", clean) if not is_heading else clean
        clean = re.sub(r"\*\*|__|`", "", clean).strip()
        if re.search(r"[가-힣A-Za-z0-9]", clean) is None:
            continue
        lines.append((clean, is_heading))
    if visuals > 0:
        notes.append(f'그림 · 차트 {visuals}개는 읽지 않음')
    if checks > 0:
        notes.append(f'[확인 필요] 가 {checks}곳 있음 (그대로 "확인 필요"라고 읽음)')
    return lines, notes


# 끝에 마침표가 없으면 붙임 => 제목 · 목록의 줄이 다음 줄과 이어져 읽히지 않게
def _with_end(text:str)->str:
    return text if re.search(r"[.!?,:;。]$", text) is not None else text + "."


# 긴 줄을 문장 끝에서, 그래도 길면 쉼표 · 빈칸에서 나눔
def _split_long(text:str)->list[str]:
    parts:list = []
    for sentence in SENTENCE_END.split(text):
        while len(sentence) > MAX_PIECE_CHARS:
            cut = max(sentence.rfind(", ", 0, MAX_PIECE_CHARS) + 1, 0) or sentence.rfind(" ", 0, MAX_PIECE_CHARS)
            cut = cut if cut > MAX_PIECE_CHARS // 3 else MAX_PIECE_CHARS
            parts.append(sentence[:cut].strip())
            sentence = sentence[cut:].strip()
        if sentence.strip() != "":
            parts.append(sentence.strip())
    return parts


#----------------------------------------------------------------------
# 글 → 대본 (문단 조각들)
# -in : text = 문서의 글이나 모델이 쓴 대본
# -option : readings = 사용자가 정한 읽는 법, opening = 맨 앞에 붙일 말 ('AI 음성입니다.')
# -out: Script (읽을 것이 없으면 pieces 가 빔)
#----------------------------------------------------------------------
def make_script(text:str, readings:dict | None=None, opening:str="")->Script:
    lines, notes = clean_text(text)
    if opening != "" and len(lines) > 0:
        lines = [(opening, True)] + lines
    script = Script(notes=notes)
    for line, is_heading in lines:
        for sentence in _split_long(_with_end(line)):
            spoken, numbers = to_spoken(sentence, readings=readings)
            if re.search(r"[가-힣A-Za-z]", spoken) is None:
                continue
            last = script.pieces[-1] if len(script.pieces) > 0 else None
            # 짧은 줄은 앞 조각에 이어 붙임. 제목은 새 조각에서 시작
            if last is not None and not is_heading and len(last.spoken) + len(spoken) + 1 <= MAX_PIECE_CHARS:
                last.text += " " + sentence
                last.spoken += " " + spoken
                last.numbers += numbers
            else:
                script.pieces.append(Piece(text=sentence, spoken=spoken, numbers=numbers))
    return script
