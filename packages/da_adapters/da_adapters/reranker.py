#----------------------------------------------------------------------
# 리랭커 서버(vLLM /v1/rerank) 연결 — Reranker 포트 구현
# - 설치 : pip install httpx
#----------------------------------------------------------------------
import asyncio

import httpx

from da_core import PortError

CONNECT_SEC = 3                             # [bong][2026-12-25] 서버에 붙기를 기다리는 시간 (사내망 밖에서 오래 멈춰 있지 않게)

__all__ = ["VllmReranker"]


class VllmReranker:

    #------------------------------------------------------------------
    # 클래스 초기화
    # -in : url = 'http://127.0.0.1:18003/v1/rerank', model = 'bge-reranker-v2-m3-ko'
    #------------------------------------------------------------------
    def __init__(self, url:str, model:str, timeout_sec:float=30, retries:int=2):
        self.url = url
        self.model_name = model
        self.retries = retries
        self.client = httpx.AsyncClient(timeout=httpx.Timeout(timeout_sec, connect=min(CONNECT_SEC, timeout_sec)))

    #------------------------------------------------------------------
    # 점수 매기기
    # -in : query = '숙박비 한도', texts = ['청크 글1', …]
    # -out: scores:list = [0.91, …] (texts 와 같은 순서). 실패하면 PortError('rerank', …)
    #------------------------------------------------------------------
    async def rerank(self, query:str, texts:list[str])->list[float]:
        if len(texts) == 0:
            return []
        body = {"model": self.model_name, "query": query, "documents": texts}
        last_error:str = ""
        for attempt in range(self.retries):
            if attempt > 0:
                await asyncio.sleep(0.5)
            try:
                response = await self.client.post(self.url, json=body)
                response.raise_for_status()
                scores:list = [0.0] * len(texts)
                for result in response.json()["results"]:
                    # 응답은 점수 높은 순이라 index 로 원래 자리를 찾는다
                    scores[result["index"]] = float(result["relevance_score"])
                return scores
            except httpx.ConnectTimeout as e:       # [bong][2026-12-25] 답이 없는 주소 => 다시 해도 같으므로 바로 포기
                raise PortError("rerank", f'{type(e).__name__}: {e}') from e
            except Exception as e:
                last_error = f'{type(e).__name__}: {e}'
                continue
        raise PortError("rerank", last_error)

    async def aclose(self):
        await self.client.aclose()
