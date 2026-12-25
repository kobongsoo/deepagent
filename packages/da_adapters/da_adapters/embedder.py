#----------------------------------------------------------------------
# 임베딩 서버(vLLM, OpenAI 호환 /v1/embeddings) 연결 — Embedder 포트 구현
# - 설치 : pip install httpx
#----------------------------------------------------------------------
import asyncio

import httpx

from da_core import PortError

__all__ = ["VllmEmbedder"]

CONNECT_SEC = 3                             # [bong][2026-12-25] 서버에 붙기를 기다리는 시간 (사내망 밖에서 오래 멈춰 있지 않게)
INPUT_ERROR_CODES = [400, 413, 422]         # 서버는 멀쩡하고 보낸 글이 문제인 응답 코드


class VllmEmbedder:

    #------------------------------------------------------------------
    # 클래스 초기화
    # -in : url = 'http://127.0.0.1:18002/v1/embeddings', model = 'bge-m3-ko', dim = 1024
    # -option : batch = 한 번에 보낼 글 수 (default=32), retries = 시도 횟수 (default=3)
    #------------------------------------------------------------------
    def __init__(self, url:str, model:str, dim:int, batch:int=32, timeout_sec:float=120, retries:int=3):
        self.url = url
        self.model_name = model
        self.dim = dim
        self.batch = batch
        self.retries = retries
        self.client = httpx.AsyncClient(timeout=httpx.Timeout(timeout_sec, connect=min(CONNECT_SEC, timeout_sec)))

    #------------------------------------------------------------------
    # 글 목록 → 벡터 목록 (같은 순서). 실패하면 PortError('embed', …)
    #------------------------------------------------------------------
    async def embed(self, texts:list[str])->list[list[float]]:
        vectors:list = []
        for start in range(0, len(texts), self.batch):
            batch_texts = texts[start:start + self.batch]
            batch_vectors = await self._embed_batch(batch_texts)
            vectors.extend(batch_vectors)
        return vectors

    async def _embed_batch(self, batch_texts:list[str])->list[list[float]]:
        last_error:str = ""
        for attempt in range(self.retries):
            if attempt > 0:
                await asyncio.sleep(attempt)            # 1초, 2초 … 기다렸다가 다시
            try:
                response = await self.client.post(self.url, json={"model": self.model_name, "input": batch_texts})
                response.raise_for_status()
                items = response.json()["data"]
                items_sorted = sorted(items, key=lambda item: item["index"])     # 응답 순서가 바뀔 수 있음
                vectors = [item["embedding"] for item in items_sorted]           # 벡터만 뽑음
            except httpx.HTTPStatusError as e:
                last_error = f'{e.response.status_code}: {e.response.text[:300]}'
                if e.response.status_code in INPUT_ERROR_CODES:
                    # 글이 잘못된 것이라 다시 해도 같다 => 서버 장애('embed')와 구분해서 알림
                    raise PortError("embed_input", last_error) from e
                continue
            except Exception as e:
                last_error = f'{type(e).__name__}: {e}'
                continue

            # 개수 · 차원 확인 => 서버에 다른 모델이 떠 있으면 여기서 잡힌다 (다시 해도 같으므로 바로 실패)
            if len(vectors) != len(batch_texts):
                raise PortError("embed", f'개수가 다름: 보냄 {len(batch_texts)}, 받음 {len(vectors)}')
            if len(vectors[0]) != self.dim:
                raise PortError("embed", f'차원이 다름: 설정 {self.dim}, 받음 {len(vectors[0])}')
            return vectors
        raise PortError("embed", last_error)

    async def aclose(self):
        await self.client.aclose()
