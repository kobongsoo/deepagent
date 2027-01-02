#----------------------------------------------------------------------
# 저장 전 등급 검사 — moai_decide 서버의 POST /classify/text 를 부른다 (DA-015)
# - 설치 : pip install httpx
# - 서버가 한 번에 앞 1,500자만 판정하므로, 긴 글은 나눠서 앞에서부터 차례로 보내고 가장 높은 등급(C > S > O)을 쓴다
# - 어떤 실패도 예외로 내지 않는다 => 검사가 안 돼도 저장 승인은 평소처럼 진행돼야 함 (FR-004)
#
# 호출 예시
# checker = MoaiGradeChecker(base_url='http://127.0.0.1:9100', warn_grades=['C'])
# note = await checker.check(text='협력사 단가표…', client_ref='deepagent:3fa1…')     # note.grade = 'S'
#----------------------------------------------------------------------
import asyncio
import math
import time

import httpx

from da_core import GradeNote, remove_hidden_characters

__all__ = ["MoaiGradeChecker", "UnavailableGradeChecker", "split_text"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
GRADE_RANK = {"O": 0, "S": 1, "C": 2}           # 클수록 높은 등급
MAX_KEYWORDS = 5                                # 화면에 보일 근거 낱말 수
MAX_KEYWORD_CHARS = 30
# 서버 오류 코드 → 사용자에게 보일 이유
ERROR_TEXTS = {"BUSY": "등급 서버가 바쁨", "MODEL_TIMEOUT": "등급 서버의 판정이 늦음", "MODEL_ERROR": "등급 서버의 모델 오류",
               "TEXT_API_DISABLED": "등급 서버의 텍스트 판정이 꺼져 있음"}


# [bong][2027-01-01] 이 오류면 한 번 더 물음 => 쉬던 모델은 첫 답만 늦음 (실제로 3.3초, 바로 다음은 0.5초). 다른 오류는 다시 물어도 같음
RETRY_CODES = ["MODEL_TIMEOUT", "BUSY"]


# 조각 하나를 판정하지 못함 (이 파일 안에서만 씀)
class _GradeError(Exception):

    # -option : can_retry = 한 번 더 물어볼 만한 오류인지
    def __init__(self, text:str, can_retry:bool=False):
        super().__init__(text)
        self.can_retry = can_retry


#----------------------------------------------------------------------
# 긴 글 나누기 => 문단 끝 → 줄 끝 → 글자 수 순으로 자를 곳을 찾는다. 이어 붙이면 원래 글과 같다 (빠지는 글 없음)
# => 문단에서 자르느라 조각이 늘어 max_chunks 를 넘기면 끝이 검사에서 빠지므로, 다 들어갈 수 있는 글은 넘기지 않는 곳에서만 자름
# -in : text = 글, chunk_chars = 1500 (조각 하나의 최대 글자 수), max_chunks = 4 (보낼 조각 수)
# -out: chunks:list = ['첫 조각', …]
#----------------------------------------------------------------------
def split_text(text:str, chunk_chars:int, max_chunks:int)->list[str]:
    assert chunk_chars > 0, f'chunk_chars is wrong'
    chunks:list = []
    start = 0
    fits_all = len(text) <= chunk_chars * max_chunks                # 끝까지 다 볼 수 있는 글인지
    while len(text) - start > chunk_chars:
        window = text[start:start + chunk_chars]
        size = chunk_chars
        min_size = chunk_chars // 2                                 # 너무 앞에서 자르면 조각 수만 늘어남
        if fits_all:
            capacity_after = chunk_chars * (max_chunks - len(chunks) - 1)       # 남은 조각들에 담을 수 있는 글자 수
            min_size = max(min_size, len(text) - start - capacity_after)
        for mark in ["\n\n", "\n"]:
            found = window.rfind(mark)
            if found >= 0 and found + len(mark) >= min_size:
                size = found + len(mark)
                break
        chunks.append(text[start:start + size])
        start += size
    if start < len(text):
        chunks.append(text[start:])
    return chunks


#######################################################################################################
# 등급 검사기
#######################################################################################################
class MoaiGradeChecker:

    #------------------------------------------------------------------
    # 클래스 초기화
    # -in : base_url = 'http://127.0.0.1:9100' (사내 주소인지는 만드는 쪽이 먼저 확인한다)
    # -option : api_key = 서버 키 (default='' → 헤더를 보내지 않음)
    # -option : chunk_chars = 조각 글자 수, max_chunks = 앞에서부터 보낼 조각 수
    # -option : total_timeout_sec = 조각을 모두 합친 제한 시간
    # -option : warn_grades = 경고할 등급들, transport = 시험용 가짜 연결
    # [bong][2027-01-01] -option : auto_approve = 공개(O) 등급이면 묻지 않고 진행할 도구들 ['create_image'] (DA-045 US7)
    #------------------------------------------------------------------
    def __init__(self, base_url:str, api_key:str="", chunk_chars:int=1500, max_chunks:int=4, total_timeout_sec:float=8.0,
                 warn_grades:list[str]=("C",), transport=None, auto_approve:list[str]=()):
        assert base_url, f'base_url is empty'
        self.url = base_url.rstrip("/") + "/classify/text"
        self.api_key = api_key
        self.chunk_chars = chunk_chars
        self.max_chunks = max_chunks
        self.total_timeout_sec = total_timeout_sec
        self.warn_grades = list(warn_grades)
        self.auto_approve = list(auto_approve)
        # trust_env=False : HTTP_PROXY 환경변수가 있으면 글이 프록시를 거쳐 나가므로 쓰지 않음. 다른 주소로 넘기는 응답(redirect)도 따라가지 않음
        self.client = httpx.AsyncClient(timeout=total_timeout_sec, trust_env=False, follow_redirects=False, transport=transport)

    #------------------------------------------------------------------
    # 글의 등급
    # -in : text = 저장할 글 전체, client_ref = 'deepagent:실행번호' (서버 로그에 남는 추적 값)
    # -out: GradeNote (실패하면 grade='unknown' + 이유, 빈 글이면 'skipped')
    #------------------------------------------------------------------
    async def check(self, text:str, client_ref:str="")->GradeNote:
        start_time = time.monotonic()
        body = text.strip()
        if body == "":
            return GradeNote(grade="skipped", reason="검사할 글 없음")

        # 1) 앞에서부터 차례로 => 하나라도 실패하면 멈추고, 그때까지 받은 것만 씀
        # [bong][2027-01-01] 모델이 늦거나 바쁠 때만, 글 하나에 한 번 더 물음 (전체 제한 시간 안에서)
        retries_left = 1
        note = GradeNote(grade="unknown", total_chars=len(body))
        try:
            async with asyncio.timeout(self.total_timeout_sec):
                for chunk in split_text(text=body, chunk_chars=self.chunk_chars, max_chunks=self.max_chunks)[:self.max_chunks]:
                    try:
                        result = await self._classify(text=chunk, client_ref=client_ref)
                    except _GradeError as e:
                        if not e.can_retry or retries_left == 0:
                            raise
                        retries_left -= 1
                        result = await self._classify(text=chunk, client_ref=client_ref)
                    self._merge(note=note, chunk=chunk, result=result)
        except TimeoutError:
            note.reason = f'{self.total_timeout_sec:g}초 안에 답이 없음'
        except _GradeError as e:
            note.reason = str(e)
        except Exception as e:                          # 사용자가 멈춘 것(CancelledError)은 여기 걸리지 않고 그대로 올라감
            note.reason = f'등급 서버 응답을 읽지 못함 ({type(e).__name__})'

        # 2) 마무리
        note.elapsed_ms = round((time.monotonic() - start_time) * 1000)
        note.warn = note.grade in self.warn_grades
        return note

    #------------------------------------------------------------------
    # 조각 하나 보내기 -out: 응답 전체(dict). 안 되면 _GradeError(이유)
    #------------------------------------------------------------------
    async def _classify(self, text:str, client_ref:str)->dict:
        headers = {"X-API-Key": self.api_key} if self.api_key != "" else {}
        request = {"text": text, "context": "other", "include_spans": False, "client_ref": client_ref[:128]}
        try:
            response = await self.client.post(self.url, json=request, headers=headers)
        except httpx.TimeoutException:
            raise _GradeError(f'{self.total_timeout_sec:g}초 안에 답이 없음') from None
        except httpx.TransportError:
            raise _GradeError("등급 서버에 연결할 수 없음") from None
        if response.status_code == 401:
            raise _GradeError("등급 서버의 API 키가 없거나 틀림")
        if response.status_code != 200:
            raise self._response_error(response)
        return response.json()

    # 오류 응답 → 이유 (서버가 준 글은 화면에 그대로 옮기지 않음)
    def _response_error(self, response)->_GradeError:
        code = ""
        try:
            code = str((response.json().get("error") or {}).get("code", ""))
        except (ValueError, AttributeError):
            pass                                        # JSON 이 아닌 응답 (주소가 다른 서버를 가리킬 때)
        return _GradeError(ERROR_TEXTS.get(code, f'등급 서버 오류 {response.status_code}'), can_retry=code in RETRY_CODES)

    # 조각 결과 합치기 => 더 높은 등급이면 그 조각의 확률 · 낱말로 바꿈 (같은 등급이면 확률이 큰 쪽)
    def _merge(self, note:GradeNote, chunk:str, result:dict):
        row = result["result"]
        grade = row["code"]
        confidence = float(row["confidence"])
        if grade not in GRADE_RANK or not math.isfinite(confidence):
            raise ValueError("모르는 등급이나 확률")
        judged_chars = len(chunk)
        if row.get("truncated", False):                 # 서버의 상한이 조각보다 작음 => 다 본 것처럼 말하지 않게
            judged_chars = min(judged_chars, int(row.get("judged_chars", 0)))
        note.checked_chars += judged_chars
        note.chunks_sent += 1

        is_higher = note.grade == "unknown" or (GRADE_RANK[grade], confidence) > (GRADE_RANK[note.grade], note.confidence)
        if not is_higher:
            return
        note.grade = grade
        note.confidence = confidence
        note.keywords = []
        for keyword in list(row.get("keywords") or [])[:MAX_KEYWORDS]:
            cleaned = " ".join(remove_hidden_characters(str(keyword)).split())       # 줄바꿈 · 화면 제어 글자 빼기
            note.keywords.append(cleaned[:MAX_KEYWORD_CHARS])

    async def aclose(self):
        await self.client.aclose()


#######################################################################################################
# 켰지만 쓸 수 없는 설정일 때 => 글을 어디에도 보내지 않고 이유만 알린다 (조용히 꺼진 채 두면 검사한 줄 앎)
#######################################################################################################
class UnavailableGradeChecker:

    # -in : reason = '주소가 이 컴퓨터나 사내가 아님'
    def __init__(self, reason:str):
        self.reason = reason

    async def check(self, text:str, client_ref:str="")->GradeNote:
        return GradeNote(grade="unknown", reason=self.reason, total_chars=len(text.strip()))

    async def aclose(self):
        return None
