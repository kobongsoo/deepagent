#----------------------------------------------------------------------
# 모델에 한 번 묻기 (DA-051 FR-011) — 도구를 주지 않는다. 생각은 끈다
# - 시험에서는 ask(rules, question, max_tokens) 하나만 있는 가짜를 넣으면 된다
#--------------------------------------------------------------------------------
# 호출 예시
# llm = ResearchLlm(base_url='http://127.0.0.1:8085/v1', model='…')
# answer = llm.ask(rules='…', question='…', max_tokens=300)
# values = read_json(answer)            # 답 속의 첫 JSON (없으면 None)
#--------------------------------------------------------------------------------
import json
import secrets
from typing import Protocol

import httpx

from da_core import PortError

__all__ = ["Llm", "ResearchLlm", "fenced", "read_json"]

TIMEOUT_SEC = 120


class Llm(Protocol):
    def ask(self, rules:str, question:str, max_tokens:int)->str: ...


class ResearchLlm:

    # -in : base_url = 'http://127.0.0.1:8085/v1' (이 컴퓨터 · 사내인지는 부르는 쪽이 먼저 검사), model = 모델 이름
    # -option : transport = 시험에서 바꿔 넣음
    def __init__(self, base_url:str, model:str, api_key:str="", transport=None):
        assert base_url, f'base_url is empty'
        assert model, f'model is empty'
        self.url = base_url.rstrip("/") + "/chat/completions"
        self.model = model
        self.headers = {"Authorization": f'Bearer {api_key}'} if api_key != "" else {}
        self.transport = transport
        self.calls = 0

    # -out: 답 글 (모델 서버 문제면 PortError)
    def ask(self, rules:str, question:str, max_tokens:int)->str:
        self.calls += 1
        body = {"model": self.model, "messages": [{"role": "system", "content": rules}, {"role": "user", "content": question}],
                "temperature": 0, "max_tokens": max_tokens, "chat_template_kwargs": {"enable_thinking": False}}
        try:
            with httpx.Client(timeout=TIMEOUT_SEC, trust_env=False, transport=self.transport) as client:
                response = client.post(self.url, json=body, headers=self.headers)
        except httpx.HTTPError as e:
            raise PortError("llm", f'모델 서버에 연결할 수 없음 ({type(e).__name__})') from None
        if response.status_code != 200:
            raise PortError("llm", f'모델 서버 응답 {response.status_code}')
        try:
            return response.json()["choices"][0]["message"]["content"] or ""
        except (ValueError, KeyError, IndexError, TypeError):
            raise PortError("llm", "모델 서버의 답을 읽을 수 없음") from None


# 남이 쓴 글을 매번 다른 표시로 감싸기 => 글 안에서 끝난 척하지 못하게
def fenced(label:str, text:str)->str:
    mark = secrets.token_hex(4)
    return f'[{label} {mark} 시작]\n{text}\n[{label} {mark} 끝]'


# 답 속의 첫 JSON 묶음 (없거나 묶음이 아니면 None)
def read_json(answer:str)->dict | None:
    decoder = json.JSONDecoder()
    start = answer.find("{")
    while start >= 0:
        try:
            values, _ = decoder.raw_decode(answer, start)
        except ValueError:
            start = answer.find("{", start + 1)
            continue
        return values if isinstance(values, dict) else None
    return None
