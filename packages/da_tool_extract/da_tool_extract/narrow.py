#----------------------------------------------------------------------
# 모델에 줄 조각 고르기 (DA-031 FR-003)
# - 글자 수 상한 안에 다 들어가면 모두 준다. 넘으면 칸 이름 · 다른 이름 · 설명 낱말이 든 조각부터 고른다
# - 칸마다 가장 맞는 조각을 하나씩 먼저 넣는다 => 한 칸의 조각이 자리를 다 차지해 다른 칸이 빠지지 않게
# - 표 조각은 앞 조각도 함께 준다 => 표의 제목 · 단위가 앞 조각에 있을 수 있음
#----------------------------------------------------------------------
#--------------------------------------------------------------------------------
# 호출 예시
# pieces = pick_chunks(chunks=parsed.chunks, schema=schema, max_chars=6000)     # 문서 순서대로 [ParsedChunk, …]
# chunks = split_markdown('# 계약서\n## 제1조\n…')                               # 색인 문서의 글 → 조각
#--------------------------------------------------------------------------------
import re

from da_core import FieldDef, FieldSchema, ParsedChunk

__all__ = ["pick_chunks", "split_markdown", "score_chunk"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
NAME_SCORE = 3.0                                # 칸 이름 · 다른 이름이 글에 있음
PATH_SCORE = 2.0                                # 절 제목에도 있음
WORD_SCORE = 0.5                                # 설명의 낱말이 있음
KIND_SCORE = 1.0                                # 값처럼 생긴 글이 있음 (금액 칸인데 '원' 이 있음)
MIN_PIECE_CHARS = 200                           # 남은 자리가 이보다 적으면 조각을 잘라 넣지 않음
MAX_SPLIT_CHARS = 1500                          # 색인 문서를 나눌 때 조각 하나의 글자 수

KIND_PATTERNS = {"money": re.compile(r"\d[\d,]*\s*[십백천만억]*\s*원|[₩￦]\s*\d|금\s*[일이삼사오육칠팔구]"),
                 "date": re.compile(r"\d{2,4}\s*[.년/-]\s*\d{1,2}\s*[.월/-]\s*\d{1,2}"),
                 "period": re.compile(r"\d{2,4}\s*[.년/-]\s*\d{1,2}\s*[.월/-]\s*\d{1,2}|\d+\s*(?:개월|년간|일간)")}
HEADING = re.compile(r"^(#{1,6})\s+(\S.*)$")


# 빈칸을 뺀 글 => '계 약 금 액' 도 찾게
def _squeeze(text:str)->str:
    return re.sub(r"\s+", "", text)


# 표 줄이 있는지
def _has_table(text:str)->bool:
    for line in text.split("\n"):
        stripped = line.strip()
        if len(stripped) > 2 and stripped.startswith("|") and stripped.endswith("|"):
            return True
    return False


#----------------------------------------------------------------------
# 조각 하나가 칸 하나와 얼마나 맞는지
# -out: score:float (0 = 관련 없음)
#----------------------------------------------------------------------
def score_chunk(chunk:ParsedChunk, field:FieldDef)->float:
    text = _squeeze(chunk.text)
    path = _squeeze(" ".join(chunk.path))
    score:float = 0.0
    # 1) 이름 => 여러 이름 가운데 하나만 맞아도 됨
    names = [_squeeze(name) for name in [field.name] + field.aliases]
    if any(name in text for name in names):
        score += NAME_SCORE
    if any(name in path for name in names):
        score += PATH_SCORE
    # 2) 설명의 낱말
    for word in re.findall(r"[가-힣A-Za-z]{2,}", field.description):
        if word in text:
            score += WORD_SCORE
    # 3) 값처럼 생긴 글
    pattern = KIND_PATTERNS.get(field.kind)
    if pattern is not None and pattern.search(chunk.text):
        score += KIND_SCORE
    return score


#----------------------------------------------------------------------
# 모델에 줄 조각 고르기
# -in : chunks = 문서의 모든 조각, max_chars = 글자 수 상한
# -out: picked:list[ParsedChunk] = 문서 순서대로 (자리가 모자라면 마지막에 고른 조각은 앞부분만)
#----------------------------------------------------------------------
def pick_chunks(chunks:list[ParsedChunk], schema:FieldSchema, max_chars:int)->list[ParsedChunk]:
    assert max_chars > 0, f'max_chars is wrong'

    # 1) 다 들어가면 모두
    total_chars = sum(len(chunk.text) for chunk in chunks)
    if total_chars <= max_chars:
        return list(chunks)

    # 2) 칸마다 점수 높은 순서
    ranked_by_field:list = []
    for field in schema.fields:
        scored:list = []
        for index, chunk in enumerate(chunks):
            score = score_chunk(chunk=chunk, field=field)
            if score > 0:
                scored.append((-score, index))          # 점수가 같으면 문서 앞쪽부터
        ranked_by_field.append([index for _, index in sorted(scored)])

    # 3) 넣을 순서 => 1등끼리, 2등끼리 … 차례로. 관련 조각이 모자라면 문서 앞부터
    order:list = []
    longest = max(len(ranked) for ranked in ranked_by_field)
    for rank in range(longest):
        for ranked in ranked_by_field:
            if rank < len(ranked):
                index = ranked[rank]
                order.append(index)
                if _has_table(chunks[index].text) and index > 0:
                    order.append(index - 1)
    order.extend(range(len(chunks)))

    # 4) 상한까지 담기
    picked:dict = {}                                    # 조각 자리 → 조각
    left_chars = max_chars
    for index in order:
        if index in picked:
            continue
        chunk = chunks[index]
        if len(chunk.text) <= left_chars:
            picked[index] = chunk
            left_chars -= len(chunk.text)
        elif left_chars >= MIN_PIECE_CHARS:
            picked[index] = chunk.model_copy(update={"text": chunk.text[:left_chars]})
            left_chars = 0
        if left_chars < MIN_PIECE_CHARS:
            break
    return [picked[index] for index in sorted(picked)]


#----------------------------------------------------------------------
# Markdown 글 → 조각 (색인 문서는 글만 오므로 제목 줄로 나눔. 쪽 번호는 알 수 없음)
# -in : markdown = '# 계약서\n\n## 제3조\n…'
# -out: chunks:list[ParsedChunk]
#----------------------------------------------------------------------
def split_markdown(markdown:str)->list[ParsedChunk]:
    chunks:list = []
    path:list = []                                      # [(제목 단계, 제목 글)]
    lines:list = []

    # 모은 줄을 조각 하나로
    def flush():
        text = "\n".join(lines).strip()
        lines.clear()
        if text != "":
            chunks.append(ParsedChunk(no=len(chunks), path=[title for _, title in path], text=text))

    for line in markdown.split("\n"):
        heading = HEADING.match(line)
        if heading is not None:
            flush()
            level = len(heading.group(1))
            path = [(old_level, title) for old_level, title in path if old_level < level]
            path.append((level, heading.group(2).strip()))
        is_table_line = line.strip().startswith("|")
        is_full = sum(len(kept) + 1 for kept in lines) + len(line) > MAX_SPLIT_CHARS
        if is_full and not is_table_line and len(lines) > 0:         # 표는 가운데서 나누지 않음
            flush()
        lines.append(line)
    flush()
    return chunks
