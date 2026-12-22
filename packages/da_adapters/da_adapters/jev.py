#----------------------------------------------------------------------
# 관련 판정 서버(jev_server /v1/decide/batch) 연결 — 검색 조각이 질문과 관련 있는지 확률로 받음
# - 설치 : pip install httpx
# - 요청 : {"items":[{"state": "질문: …\n\n문서 조각:\n…", "question": "…", "options": null}, …]}
#   응답 : {"results":[{"probabilities": {"true": 0.98, "false": 0.02}, …}, …]}
# - 요청 모양 · 판정 질문은 AgenticRAG 설정의 값만 참고함 (코드는 가져오지 않음, DA-001 T020c)
#----------------------------------------------------------------------

#--------------------------------------------------------------------------------
# 호출 예시
# judge = JevJudge(url='http://127.0.0.1:18012')
# probs = await judge.judge(question='주차증 신청은 어디에?', texts=['주차증은 총무팀에 신청…', '사내 식당 운영 시간은…'])
# => [0.99, 0.03]
#--------------------------------------------------------------------------------
import asyncio

import httpx

from da_core import PortError

__all__ = ["JevJudge", "RELEVANCE_QUESTION"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
# 판정 질문 (AgenticRAG [analyze] j2_question 값 — 단어가 달라도 관련 조항을 잡도록 고른 문장)
RELEVANCE_QUESTION = "이 문서 조각이 질문과 관련된 규정이나 내용을 담고 있는가?"
STATE_MAX_CHARS = 1200              # 판정 입력에 넣을 조각 글 상한 (길면 앞부분만)


#######################################################################################################
# 관련 판정기
#######################################################################################################
class JevJudge:

    #------------------------------------------------------------------
    # 클래스 초기화
    # -in : url = 'http://127.0.0.1:18012' (경로 없이 서버 주소만)
    # -option : timeout_sec = 요청 하나 제한 시간 (default=10), retries = 시도 횟수 (default=2)
    #------------------------------------------------------------------
    def __init__(self, url:str, timeout_sec:float=10, retries:int=2):
        assert url, f'url is empty'
        self.url = url.rstrip("/") + "/v1/decide/batch"
        self.retries = retries
        self.client = httpx.AsyncClient(timeout=timeout_sec)

    #------------------------------------------------------------------
    # 조각마다 '질문과 관련 있나' 확률
    # -in : question = '주차증 신청은 어디에?', texts = ['조각 글1', …]
    # -out: probs:list = [0.99, …] (texts 와 같은 순서). 실패하면 PortError('jev', …)
    #------------------------------------------------------------------
    async def judge(self, question:str, texts:list[str])->list[float]:
        if len(texts) == 0:
            return []

        # 1) 요청 만들기 (조각마다 한 건, 한 번에 묶어 보냄)
        items:list = []
        for text in texts:
            state = f'질문: {question}\n\n문서 조각:\n{text[:STATE_MAX_CHARS]}'
            items.append({"state": state, "question": RELEVANCE_QUESTION, "options": None})
        body = {"items": items}

        # 2) 보내기 (실패하면 잠깐 쉬고 다시)
        last_error:str = ""
        for attempt in range(self.retries):
            if attempt > 0:
                await asyncio.sleep(0.5)
            try:
                response = await self.client.post(self.url, json=body)
                response.raise_for_status()
                results = response.json()["results"]
                if len(results) != len(texts):
                    raise ValueError(f'결과 수가 다름: {len(results)} != {len(texts)}')
                probs:list = []
                for result in results:
                    probs.append(float(result["probabilities"]["true"]))
                return probs
            except Exception as e:
                last_error = f'{type(e).__name__}: {e}'
                continue
        raise PortError("jev", last_error)

    async def aclose(self):
        await self.client.aclose()
