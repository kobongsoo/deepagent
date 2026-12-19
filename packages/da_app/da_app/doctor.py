#----------------------------------------------------------------------
# 점검 — 서버 · DB · 파서 · tool calling 이 설정대로 되는지 하나씩 확인
#----------------------------------------------------------------------
import os

import httpx

from .app import App
from .mpower_setup import check_text_stays_inside

__all__ = ["run_doctor"]

TRACING_VARIABLES = ["LANGSMITH_TRACING", "LANGSMITH_TRACING_V2", "LANGCHAIN_TRACING_V2"]


# 생성 모델 — 작은 도구를 주고 실제로 부르는지
async def _check_llm(app:App)->str:
    llm = app.config["llm"]
    test_tool = {"type": "function", "function": {
        "name": "get_weather", "description": "도시의 날씨를 알려준다",
        "parameters": {"type": "object", "properties": {"city": {"type": "string"}}, "required": ["city"]}}}
    body = {"model": llm["model"], "messages": [{"role": "user", "content": "서울 날씨를 도구로 확인해줘"}],
            "tools": [test_tool], "max_tokens": 200, "temperature": 0,
            "chat_template_kwargs": {"enable_thinking": False}}
    headers:dict = {}
    if llm.get("api_key"):
        headers["Authorization"] = f'Bearer {llm["api_key"]}'
    async with httpx.AsyncClient(timeout=120) as client:
        response = await client.post(llm["base_url"].rstrip("/") + "/chat/completions", json=body, headers=headers)
        response.raise_for_status()
    tool_calls = response.json()["choices"][0]["message"].get("tool_calls") or []
    if len(tool_calls) == 0:
        raise RuntimeError("응답은 오지만 도구를 호출하지 않음 (tool calling 지원 확인 필요)")
    return f'{llm["model"]} — tool calling 됨'


async def _check_embed(app:App)->str:
    vectors = await app.embedder.embed(["점검"])
    return f'{app.embedder.model_name} — {len(vectors[0])}차원'


async def _check_rerank(app:App)->str:
    scores = await app.reranker.rerank("연차 이월", ["연차는 다음 해로 이월한다", "점심 메뉴"])
    if scores[0] <= scores[1]:
        raise RuntimeError(f'점수 순서가 이상함:{scores}')
    return f'{app.reranker.model_name}'


async def _check_mongo(app:App)->str:
    await app.store.ping()
    documents = await app.store.list_documents()
    return f'DB {app.store.db_name} — 문서 {len(documents)}건'


async def _check_parser(app:App)->str:
    return f'struct_docparse {app.parser.version()}'


async def _check_tools(app:App)->str:
    names:list = []
    for loaded in app.load_blocks():
        for spec in loaded.info.tools:
            names.append(spec.name)
    return ", ".join(names)


# 커넥터 프로그램 — 판과 약속 번호까지 보임. 꺼져 있어도 /connect 할 때 켜지므로 실패로 보지 않음
async def _check_connector(app:App)->str:
    check_text_stays_inside(app.config)
    return await app.mpower.status_text()


#----------------------------------------------------------------------
# 모두 점검
# -in : tracing_before = 시작할 때 켜져 있던 외부 추적 환경변수 이름들
# -out: rows:list = [{"name", "ok", "detail"}]
#----------------------------------------------------------------------
async def run_doctor(app:App, tracing_before:list[str])->list[dict]:
    checks = [("생성 모델", _check_llm), ("임베딩", _check_embed), ("리랭커", _check_rerank),
              ("MongoDB", _check_mongo), ("문서 파서", _check_parser), ("도구 블록", _check_tools)]
    if "mpower" in app.config["tools"]["enabled"]:      # 쓰지 않는 사람에게는 보이지 않음
        checks.append(("문서중앙화 커넥터", _check_connector))
    rows:list = []
    for name, check in checks:
        try:
            detail = await check(app)
            rows.append({"name": name, "ok": True, "detail": detail})
        except Exception as e:
            rows.append({"name": name, "ok": False, "detail": f'{type(e).__name__}: {e}'})

    detail = "외부로 보내지 않음"
    if len(tracing_before) > 0:
        is_still_on = any(os.environ.get(name) == "true" for name in TRACING_VARIABLES)     # [trace].allow_external 로 켠 경우
        if is_still_on:
            detail = "주의: 켜져 있음 — 질문과 문서 글이 밖으로 나갑니다"
        else:
            detail = f'환경변수가 켜져 있었지만 껐음 ({", ".join(tracing_before)})'
    rows.append({"name": "외부 추적", "ok": True, "detail": detail})
    return rows
