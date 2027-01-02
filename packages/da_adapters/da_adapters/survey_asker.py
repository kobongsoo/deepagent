#----------------------------------------------------------------------
# 모델에 한 번 묻고 글만 받기 (DA-053 문서 전체 훑기)
# - 설치 : pip install httpx
# - 생각 끔 · 온도 0. 답이 길이 상한에서 끊겨도 그대로 돌려준다 (읽는 쪽이 못 읽으면 나눠서 다시 물음)
# - 주소가 사내인지는 부르는 쪽(da_app 의 config)이 먼저 본다
#----------------------------------------------------------------------
#--------------------------------------------------------------------------------
# 호출 예시
# asker = LlmSurveyAsker(base_url='http://127.0.0.1:8085/v1', model='qwen4')
# text = await asker.ask(rules='너는 …', text='문서 …', max_tokens=2500, timeout_sec=120)
#--------------------------------------------------------------------------------
import asyncio

import httpx

from da_core import PortError

__all__ = ["LlmSurveyAsker"]

SERVICE = "survey"


class LlmSurveyAsker:

    # -option : transport = 시험에서 바꿔 넣음
    def __init__(self, base_url:str, model:str, api_key:str="", transport=None):
        assert base_url, f'base_url is empty'
        assert model, f'model is empty'
        self.url = base_url.rstrip("/") + "/chat/completions"
        self.model = model
        self.headers = {"Authorization": f'Bearer {api_key}'} if api_key != "" else {}
        self.transport = transport

    # -out: text:str (서버 오류 · 시간 초과 · 이상한 답이면 PortError)
    async def ask(self, rules:str, text:str, max_tokens:int, timeout_sec:float)->str:
        body = {"model": self.model, "temperature": 0, "max_tokens": max_tokens, "chat_template_kwargs": {"enable_thinking": False},
                "messages": [{"role": "system", "content": rules}, {"role": "user", "content": text}]}
        try:
            # trust_env=False => 환경변수의 프록시로 문서 글이 나가지 않게. 시간은 바깥의 wait_for 가 잼
            async with httpx.AsyncClient(timeout=None, trust_env=False, transport=self.transport) as client:
                response = await asyncio.wait_for(client.post(self.url, json=body, headers=self.headers), timeout=timeout_sec)
        except TimeoutError as e:
            raise PortError(SERVICE, f'시간 상한 {timeout_sec:g}초를 넘음') from e
        except httpx.HTTPError as e:
            raise PortError(SERVICE, f'모델 서버에 연결할 수 없음 ({type(e).__name__})') from e
        if response.status_code != 200:
            raise PortError(SERVICE, f'모델 서버 응답 {response.status_code}')
        try:
            answer = response.json()["choices"][0]["message"]["content"]
        except (ValueError, KeyError, IndexError, TypeError) as e:
            raise PortError(SERVICE, "모델 서버의 답을 읽을 수 없음") from e
        return answer if isinstance(answer, str) else ""
