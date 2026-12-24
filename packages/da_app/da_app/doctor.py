#----------------------------------------------------------------------
# 점검 — 서버 · DB · 파서 · tool calling 이 설정대로 되는지 하나씩 확인
#----------------------------------------------------------------------
import io
import json
import os
import wave

import httpx

from da_adapters import VllmEmbedder
from da_core import PortError

from .app import App
from .config import EVAL_BASE_URL_ENV, EVAL_MODEL_ENV, av_settings, media_settings, store_backend
from .grade_setup import check_grade_server
from .memory_file import load_memory, memory_path, memory_settings
from .mpower_setup import check_text_stays_inside
from .policy import policy_report

__all__ = ["run_doctor", "check_search_servers"]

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


# [bong][2026-12-24] 점검 줄에 보일 저장 방식 이름 (UI-001)
def _store_label(app:App)->str:
    if store_backend(app.config) == "uni":
        store_type = app.config["store"]["uni"].get("type", "sqlite")
        return f'UNI-INDEX({store_type})'                   # [bong][2026-12-24] 어디에 두는지까지 (UI-002)
    return "MongoDB"


# [bong][2026-12-24] 도면 · 사진 찾기 (UI-001 2단계) — 임베딩 서버가 켜져 있고 설정과 같은 모델인지
async def _check_media(app:App)->str:
    media = media_settings(app.config)
    if media is None:
        return "꺼짐"
    embedder = VllmEmbedder(url=media["url"], model=media["model"], dim=media["dim"], batch=1, timeout_sec=30)
    await embedder.embed(["점검"])
    return f'{media["model"]} — {media["dim"]}차원'


# [bong][2026-12-24] 음성 · 동영상 (UI-001 3단계) — 아주 짧은 조용한 소리를 받아쓰기 서버에 보내 봄
async def _check_av(app:App)->str:
    av = av_settings(app.config)
    if av is None:
        return "꺼짐"
    if not os.access(av["ffmpeg"], os.X_OK):
        raise PortError("ffmpeg", f'실행할 수 없음: {av["ffmpeg"]}')
    sound = io.BytesIO()
    with wave.open(sound, "wb") as f:
        f.setnchannels(1)
        f.setsampwidth(2)
        f.setframerate(16000)
        f.writeframes(b"\0" * 16000)
    async with httpx.AsyncClient(timeout=30, trust_env=False) as client:
        response = await client.post(av["stt_url"], data={"model": av["stt_model"], "language": av.get("language", ""), "response_format": "verbose_json"},
                                     files={"file": ("audio.wav", sound.getvalue(), "audio/wav")})
    if response.status_code != 200:
        raise PortError("stt", f'응답 {response.status_code}: {response.text[:200]}')
    return av["stt_model"]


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


# [bong][2026-12-23] 저장 전 등급 검사 (DA-015 FR-009)
async def _check_grade(app:App)->str:
    return await check_grade_server(config=app.config, checker=app.grade_checker)


# [bong][2026-12-23] 사용자 지침 (DA-016 FR-009) => 지침 글은 보이지 않음
async def _check_memory(app:App)->str:
    if not memory_settings(app.config)["enabled"]:
        return "꺼짐 ([memory].enabled = false)"
    memory = load_memory(app.config)
    detail = f'{len(memory.text):,}자 적용 · {memory_path(app.config)}' if memory.text != "" else "없음 (deepagent memory edit 로 적음)"
    for notice in memory.notices:
        detail += f'\n      주의: {notice}'
    return detail


# 점검 함수들을 차례로 부르고 결과를 모음 (하나가 실패해도 계속)
async def _run_checks(app:App, checks:list)->list[dict]:
    rows:list = []
    for name, check in checks:
        try:
            detail = await check(app)
            rows.append({"name": name, "ok": True, "detail": detail})
        except Exception as e:
            rows.append({"name": name, "ok": False, "detail": f'{type(e).__name__}: {e}'})
    return rows


# [bong][2026-12-22] 검색에 쓰는 것만 점검 (평가를 시작하기 전에, DA-012). 마지막 줄이 MongoDB
async def check_search_servers(app:App)->list[dict]:
    return await _run_checks(app=app, checks=[("임베딩", _check_embed), ("리랭커", _check_rerank), (_store_label(app), _check_mongo)])


#----------------------------------------------------------------------
# [bong][2026-12-23] 관리자 정책 한 줄 (DA-014) => 무엇이 잠겼고 어떤 사용자 값이 무시됐는지
# -out: {"name", "ok", "detail", "policy": 잠금 보고 | None}
#----------------------------------------------------------------------
def _policy_row(config:dict)->dict:
    report = policy_report(config)
    if report is None:
        return {"name": "관리자 정책", "ok": True, "detail": "없음 (사용자 설정만 씀)", "policy": None}
    lines:list = []
    title = f' · {report.name}' if report.name != "" else ""
    lines.append(f'{report.path} (sha256:{report.short_sha()}){title} · 잠긴 항목 {len(report.locked)}')
    ignored = [f'{item["key"]} {_value_text(item["user"])} → {_value_text(item["policy"])}' for item in report.overridden + report.capped]
    if len(ignored) > 0:
        lines.append(f'무시한 사용자 값 {len(ignored)}: {", ".join(ignored)}')
    if len(report.removed_tools) > 0:
        lines.append("빠진 도구: " + ", ".join(f'{item["name"]} ({item["reason"]})' for item in report.removed_tools))
    if len(report.removed_roots) > 0:
        lines.append("빠진 읽기 폴더: " + ", ".join(f'{item["path"]} ([{item["section"]}])' for item in report.removed_roots))
    for warning in report.warnings:
        lines.append(f'주의: {warning}')
    return {"name": "관리자 정책", "ok": True, "detail": "\n      ".join(lines), "policy": report.as_dict()}


# 설정 파일에 적는 모양으로 (True → true)
def _value_text(value)->str:
    if value is None:
        return "(없음)"
    return json.dumps(value, ensure_ascii=False)


#----------------------------------------------------------------------
# 모두 점검
# -in : tracing_before = 시작할 때 켜져 있던 외부 추적 환경변수 이름들
# -out: rows:list = [{"name", "ok", "detail"}]
#----------------------------------------------------------------------
async def run_doctor(app:App, tracing_before:list[str])->list[dict]:
    checks = [("생성 모델", _check_llm), ("임베딩", _check_embed), ("리랭커", _check_rerank),
              (_store_label(app), _check_mongo), ("도면 · 사진 찾기", _check_media), ("녹음 · 동영상 찾기", _check_av), ("문서 파서", _check_parser), ("도구 블록", _check_tools), ("저장 전 등급 검사", _check_grade),
              ("사용자 지침", _check_memory)]
    if "mpower" in app.config["tools"]["enabled"]:      # 쓰지 않는 사람에게는 보이지 않음
        checks.append(("문서중앙화 커넥터", _check_connector))
    rows = await _run_checks(app=app, checks=checks)

    # [bong][2026-12-22] 평가용 환경변수가 남아 있으면 설정과 다른 모델을 쓰게 됨 (DA-012)
    left_names = [name for name in [EVAL_MODEL_ENV, EVAL_BASE_URL_ENV] if os.environ.get(name, "") != ""]
    if len(left_names) > 0:
        rows.append({"name": "평가용 환경변수", "ok": True, "detail": f'주의: 켜져 있음 — 설정의 모델 대신 이 값을 씁니다 ({", ".join(left_names)})'})

    rows.append(_policy_row(app.config))                # [bong][2026-12-23] DA-014 FR-011

    detail = "외부로 보내지 않음"
    if len(tracing_before) > 0:
        is_still_on = any(os.environ.get(name) == "true" for name in TRACING_VARIABLES)     # [trace].allow_external 로 켠 경우
        if is_still_on:
            detail = "주의: 켜져 있음 — 질문과 문서 글이 밖으로 나갑니다"
        else:
            detail = f'환경변수가 켜져 있었지만 껐음 ({", ".join(tracing_before)})'
    rows.append({"name": "외부 추적", "ok": True, "detail": detail})
    return rows
