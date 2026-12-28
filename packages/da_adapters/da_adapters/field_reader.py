#----------------------------------------------------------------------
# 문서 조각에서 칸의 값을 JSON 으로 받기 (DA-031)
# - 설치 : pip install httpx
# - 모델 서버(OpenAI 호환)에 한 번 묻는다. JSON 이 깨지면 한 번만 다시 묻고, 또 깨지면 PortError
# - json_mode : 'schema' = 서버에 모양을 강제시킴(response_format json_schema), 'prompt' = 지시문만, 'auto' = 강제를 해 보고 안 되면 지시문만
#   => mlx_vlm 서버(8085)는 모양 강제에 500 을 준다 (2026-12-28 확인). vLLM 은 됨
# - 주소가 사내인지는 부르는 쪽(da_app 의 config)이 먼저 본다
# - 출처 : https://platform.openai.com/docs/guides/structured-outputs
#----------------------------------------------------------------------

#--------------------------------------------------------------------------------
# 호출 예시
# reader = LlmFieldReader(base_url='http://127.0.0.1:8085/v1', model='qwen4')
# answer = await reader.read(chunks=['[0] 계약금액 …'], schema={…}, rules='너는 문서에서 …', timeout_sec=60)
# => {'계약금액': [{'value': '48,000,000원', 'chunk': 0}]}
#--------------------------------------------------------------------------------
import asyncio
import json
import re

import httpx

from da_core import PortError

__all__ = ["LlmFieldReader", "parse_json_object", "JSON_MODES"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
SERVICE = "extract"
JSON_MODES = ["auto", "schema", "prompt"]
MAX_TOKENS = 2000                               # 칸 20개의 값이면 넉넉함. 같은 말을 되풀이하면 여기서 끊김
RETRY_TEXT = "방금 답은 JSON 으로 읽을 수 없었다. 설명 없이 정해진 모양의 JSON 하나만 다시 써라."
UNSUPPORTED = [400, 404, 415, 422, 500, 501]    # 모양 강제를 모르는 서버가 주는 응답


#----------------------------------------------------------------------
# 모델의 글 → JSON 객체 (``` 로 감쌌거나 앞뒤에 말이 붙어도 읽음)
# -out: dict | None (읽을 수 없으면 None)
#----------------------------------------------------------------------
def parse_json_object(text:str)->dict | None:
    cleaned = re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL)
    start, end = cleaned.find("{"), cleaned.rfind("}")
    if start < 0 or end <= start:
        return None
    try:
        value = json.loads(cleaned[start:end + 1])
    except ValueError:
        return None
    if not isinstance(value, dict):
        return None
    return value


class LlmFieldReader:

    #------------------------------------------------------------------
    # 클래스 초기화
    # -in : base_url = 'http://127.0.0.1:8085/v1', model = 모델 이름
    # -option : json_mode = 'auto' | 'schema' | 'prompt', transport = 시험에서 바꿔 넣음
    #------------------------------------------------------------------
    def __init__(self, base_url:str, model:str, api_key:str="", json_mode:str="auto", transport=None):
        assert base_url, f'base_url is empty'
        assert model, f'model is empty'
        assert json_mode in JSON_MODES, f'json_mode is wrong'
        self.url = base_url.rstrip("/") + "/chat/completions"
        self.model = model
        self.headers = {}
        if api_key != "":
            self.headers["Authorization"] = f'Bearer {api_key}'
        self.json_mode = json_mode
        self.transport = transport
        self.can_force = json_mode != "prompt"          # 모양 강제를 쓸지 (auto 에서 한 번 거절당하면 False)

    #------------------------------------------------------------------
    # 값 받기
    # -in : chunks = 번호 붙인 조각들, schema = 받을 모양, rules = 지시문, timeout_sec = 다시 묻는 것까지 합친 시간 상한
    # -out: dict (서버 오류 · 시간 초과 · JSON 이 두 번 깨지면 PortError)
    #------------------------------------------------------------------
    async def read(self, chunks:list[str], schema:dict, rules:str, timeout_sec:float)->dict:
        assert len(chunks) > 0, f'chunks is empty'
        try:
            return await asyncio.wait_for(self._read(chunks=chunks, schema=schema, rules=rules), timeout=timeout_sec)
        except TimeoutError as e:
            raise PortError(SERVICE, f'시간 상한 {timeout_sec:g}초를 넘음') from e

    async def _read(self, chunks:list[str], schema:dict, rules:str)->dict:
        document = "문서 조각:\n\n" + "\n\n".join(chunks) + "\n\n위 조각에서 칸의 값을 찾아 JSON 으로만 답하라."
        messages = [{"role": "system", "content": rules}, {"role": "user", "content": document}]
        # 1) 처음 묻기
        text = await self._ask(messages=messages, schema=schema)
        answer = parse_json_object(text)
        if answer is not None:
            return answer
        # 2) 깨졌으면 한 번만 다시
        messages = messages + [{"role": "assistant", "content": text}, {"role": "user", "content": RETRY_TEXT}]
        answer = parse_json_object(await self._ask(messages=messages, schema=schema))
        if answer is None:
            raise PortError(SERVICE, "모델의 답을 JSON 으로 읽을 수 없음")
        return answer

    # 모델에 한 번 묻기 -out: text:str
    async def _ask(self, messages:list, schema:dict)->str:
        body = {"model": self.model, "messages": messages, "temperature": 0, "max_tokens": MAX_TOKENS,
                "chat_template_kwargs": {"enable_thinking": False}}
        if self.can_force:
            forced = {**body, "response_format": {"type": "json_schema", "json_schema": {"name": "fields", "strict": True, "schema": schema}}}
            response = await self._post(forced)
            is_refused = response.status_code in UNSUPPORTED
            if self.json_mode == "auto" and is_refused:     # 모양 강제를 못 하는 서버 => 다음부터는 묻지 않음
                self.can_force = False
                response = await self._post(body)
        else:
            response = await self._post(body)
        if response.status_code != 200:
            raise PortError(SERVICE, f'모델 서버 응답 {response.status_code}')
        try:
            text = response.json()["choices"][0]["message"]["content"]
        except (ValueError, KeyError, IndexError, TypeError) as e:
            raise PortError(SERVICE, "모델 서버의 답을 읽을 수 없음") from e
        return text if isinstance(text, str) else ""

    async def _post(self, body:dict)->httpx.Response:
        try:
            # timeout=None => 시간은 read 의 상한이 잼. trust_env=False => 환경변수의 프록시로 문서 글이 나가지 않게
            async with httpx.AsyncClient(timeout=None, trust_env=False, transport=self.transport) as client:
                return await client.post(self.url, json=body, headers=self.headers)
        except httpx.HTTPError as e:
            raise PortError(SERVICE, f'모델 서버에 연결할 수 없음 ({type(e).__name__})') from e
