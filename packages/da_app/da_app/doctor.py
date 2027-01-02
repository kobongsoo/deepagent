#----------------------------------------------------------------------
# 점검 — 서버 · DB · 파서 · tool calling 이 설정대로 되는지 하나씩 확인
#----------------------------------------------------------------------
import asyncio
import io
import json
import os
import sqlite3
import sys
import wave
from datetime import date

import httpx

from da_adapters import VllmEmbedder, VolumeStore, find_missing_file
from da_core import ConfigError, PortError

from .app import App
from .care_setup import care_store, effective_settings, is_company_allowed, is_practice, make_judge      # [bong][2027-01-02] DA-050
from .config import AUDIO_TOOL, EVAL_BASE_URL_ENV, EVAL_MODEL_ENV, IMAGE_TOOL, av_settings, hooks_settings, media_settings, scan_settings, store_backend, volume_settings
from .grade_setup import check_grade_server
from .memory_file import load_memory, memory_path, memory_settings
from .mpower_setup import check_text_stays_inside, is_internal_address
from .research_setup import audio_reason, research_settings, search_state            # [bong][2027-01-02] DA-051
from .schedule import ScheduleStore
from .schedule_cli import schedule_file
from .worklog_setup import work_now, work_store, worklog_settings       # [bong][2027-01-02] DA-052
from .policy import constraint_lines, policy_report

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
    return await _try_stt(url=av["stt_url"], model=av["stt_model"], language=av.get("language", ""))


# [bong][2027-01-01] 말로 입력하기 (DA-010 US5)
async def _check_voice(app:App)->str:
    from .web import voice_settings

    voice = voice_settings(app.config)
    if voice is None:
        return "꺼짐"
    return await _try_stt(url=voice["url"], model=voice["model"], language=voice["language"])


# [bong][2027-01-01] 회의 녹음 붙이기 (DA-047) — 자르는 프로그램과 받아쓰기 서버
async def _check_recording(app:App)->str:
    from .recording_setup import missing_program, recording_settings

    recording = recording_settings(app.config)
    if recording is None:
        return "꺼짐"
    missing = missing_program(recording)
    if missing != "":
        raise PortError("recording", missing)
    return await _try_stt(url=recording["url"], model=recording["model"], language=recording["language"])


# 조용한 소리 1초를 받아쓰기 서버에 보내 봄 -out: 모델 이름
async def _try_stt(url:str, model:str, language:str)->str:
    sound = io.BytesIO()
    with wave.open(sound, "wb") as f:
        f.setnchannels(1)
        f.setsampwidth(2)
        f.setframerate(16000)
        f.writeframes(b"\0" * 16000)
    async with httpx.AsyncClient(timeout=30, trust_env=False) as client:
        response = await client.post(url, data={"model": model, "language": language, "response_format": "verbose_json"},
                                     files={"file": ("audio.wav", sound.getvalue(), "audio/wav")})
    if response.status_code != 200:
        raise PortError("stt", f'응답 {response.status_code}: {response.text[:200]}')
    return model


# [bong][2026-12-27] 동영상 장면 보기 (DA-030) — ffmpeg 를 쓸 수 있고 모델이 그림을 받는지 (사용자의 동영상은 보내지 않음)
async def _check_look(app:App)->str:
    if "media" not in app.config["tools"]["enabled"]:
        return "꺼짐 (도면 · 사진 찾기가 꺼져 있음)"
    look = app.config["tools"]["media"].get("look", {})
    if look.get("enabled") is not True:
        return f'꺼짐 ({look.get("off_reason", "[tools.media.look].enabled")})'
    ffmpeg = av_settings(app.config)["ffmpeg"]
    if not os.access(ffmpeg, os.X_OK):
        raise PortError("ffmpeg", f'실행할 수 없음: {ffmpeg}')
    detail = await _ask_picture_color(app)
    return f'{detail} · 한 번에 {look["frames"]}장 · 질문 하나에 {look["max_looks"]}번까지'


# [bong][2026-12-28] 서식 문서 항목 추출 (DA-031 FR-013) — 칸 목록 수와 틀린 파일
async def _check_extract(app:App)->str:
    if "extract" not in app.config["tools"]["enabled"]:
        reason = app.config["tools"].get("extract", {}).get("off_reason", '[tools].enabled 에 "extract" 가 없음')
        return f'꺼짐 ({reason})'
    for loaded in app.load_blocks():
        if loaded.info.name == "extract":
            names = " · ".join(loaded.block.schemas)
            saves = "엑셀 저장 됨" if loaded.block.can_save else "엑셀 저장 꺼짐 ([tools.create])"
            index = app.config["tools"]["extract"]["index"]         # [bong][2026-12-29] DA-035
            index_text = "색인에 저장 · 조건으로 찾기 켜짐" if index["enabled"] else f'색인에 저장 꺼짐 ({index["off_reason"]})'
            return f'칸 목록 {len(loaded.block.schemas)}개{f" ({names})" if names else ""} · {saves} · {index_text}'
    return "꺼짐"


# [bong][2027-01-02] 문서 전체 훑기 (DA-053)
async def _check_survey(app:App)->str:
    settings = app.config["tools"].get("survey", {})
    if "survey" not in app.config["tools"]["enabled"]:
        reason = settings.get("off_reason", '[tools].enabled 에 "survey" 가 없거나 관리자 정책이 막음')
        return f'꺼짐 ({reason})'
    speed = app.make_survey_ports()["survey_desk"].speed()
    words = "낱말로 먼저 찾음 · " if settings["words_first"] else ""
    return f'켜짐 · {words}1초에 약 {speed:,.0f}자로 어림 · {settings["ask_over_sec"]}초 넘으면 먼저 물음 · 한 번에 {settings["max_total_sec"] // 60}분 · {settings["max_documents"]:,}건까지'


# [bong][2027-01-01] 말로 그림 만들기 (DA-045) => 기본이 켜짐이라, 모델이 없어 못 쓰는 것은 오류가 아니라 까닭만 알림. 그림을 그려 보지는 않음 (메모리를 많이 씀)
async def _check_image(app:App)->str:
    from da_tool_image import free_memory_gb

    settings = app.config["tools"].get(IMAGE_TOOL, {})
    if settings.get("enabled") is not True:
        return "꺼짐 ([tools.image].enabled)"
    if IMAGE_TOOL not in app.config["tools"]["enabled"]:
        reason = settings.get("off_reason", '[tools].enabled 에 "image" 가 없거나 관리자 정책이 막음')
        return f'쓸 수 없음 — {reason}'
    free_gb = await free_memory_gb()
    detail = f'{os.path.basename(settings["model_path"])} · 지금 남은 메모리 {free_gb:.0f}GB'
    if free_gb < settings["min_free_gb"]:
        detail += f' — 주의: {settings["min_free_gb"]:g}GB 보다 적어 지금은 그리지 않음'
    checker = app.make_image_checker()                  # 살펴보기 (US5)
    if checker is not None:
        detail += f' · 살펴보기 {getattr(checker, "reason", "켜짐")}'
    return detail


# [bong][2027-01-02] 글을 음성 파일로 만들기 (DA-049) => 소리를 만들어 보지는 않음 (메모리를 많이 씀)
async def _check_audio(app:App)->str:
    from da_core import free_memory_gb

    settings = app.config["tools"].get(AUDIO_TOOL, {})
    if settings.get("enabled") is not True:
        return "꺼짐 ([tools.audio].enabled)"
    if AUDIO_TOOL not in app.config["tools"]["enabled"]:
        reason = settings.get("off_reason", '[tools].enabled 에 "audio" 가 없거나 관리자 정책이 막음')
        return f'쓸 수 없음 — {reason}'
    free_gb = await free_memory_gb()
    detail = f'정상 · {settings["voice_female"]}(여자) · {settings["voice_male"]}(남자) · 지금 남은 메모리 {free_gb:.0f}GB'
    if free_gb < settings["min_free_gb"]:
        detail += f' — 주의: {settings["min_free_gb"]:g}GB 보다 적어 지금은 만들지 않음'
    return detail + (" · 살펴보기 켜짐" if settings["check"] else " · 살펴보기 꺼짐")


async def _check_parser(app:App)->str:
    return f'struct_docparse {app.parser.version()}'


async def _check_tools(app:App)->str:
    names:list = []
    problems:list = []
    for loaded in app.load_blocks():
        for spec in loaded.info.tools:
            names.append(spec.name)
        problems.extend(loaded.block.problems())
    detail = ", ".join(names)
    for problem in problems:                            # [bong][2026-12-25] 못 쓰는 한글 양식 등 (DA-009 US4)
        detail += f'\n      주의: {problem}'
    return detail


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
# [bong][2026-12-30] 파일 안전 검사 한 줄 (DA-039 FR-015)
#----------------------------------------------------------------------
async def _scan_row(app:App)->dict:
    settings = scan_settings(app.config)
    row:dict = {"name": "파일 안전 검사", "ok": True, "detail": "꺼짐 ([index.scan].enabled)"}
    if not settings["enabled"]:
        return row
    state = await app.file_scanner.describe()
    names = {"macro": "매크로" if settings["macro"] == "any" else "매크로(의심스러운 것만)", "encrypted": "암호", "clamav": "ClamAV"}
    parts:list = []
    for engine in state["engines"]:
        inside = " · ".join(text for text in [engine["version"], engine["detail"]] if text != "")
        parts.append(f'{names[engine["name"]]}({inside})')
        is_optional_missing = engine["version"] == "" and state["stop"] == ""       # 없어도 되는 백신이 없음 => 알리기만
        if not engine["ok"] and not is_optional_missing:
            row["ok"] = False
    action = "걸리면 건너뜀" if settings["on_detect"] == "skip" else "걸려도 색인하고 기록만"
    read_text = "바로 읽기도 검사" if settings["check_read"] else "바로 읽기는 검사 안 함"
    row["detail"] = f'켜짐 · {" · ".join(parts)} · {action} · {read_text} · hwp 매크로는 보지 않음'
    return row


#----------------------------------------------------------------------
# [bong][2026-12-30] 도구 호출 훅 한 줄 (DA-037 FR-015) => 켜짐 · 훅마다 걸린 도구 · 글을 보내는지 · 명령 파일이 있는지 · 잠김
#----------------------------------------------------------------------
def _hooks_row(app:App)->dict:
    settings = hooks_settings(app.config)
    report = policy_report(app.config)
    locked = [key for key in report.locked if key.startswith("hooks.")] if report is not None else []
    locked_text = f' · 관리자 정책으로 잠김({", ".join(locked)})' if len(locked) > 0 else ""
    row:dict = {"name": "도구 호출 훅", "ok": True, "detail": f'꺼짐 ([hooks].enabled){locked_text}'}
    if not settings["enabled"]:
        return row
    parts:list = []
    for spec in settings["specs"]:
        tools_text = "모든 도구" if "*" in spec.match else ", ".join(spec.match)
        sent_text = f' · {", ".join(spec.send_args)} 의 값을 보냄 ·' if len(spec.send_args) > 0 else ""
        missing = find_missing_file(command=spec.command, folder=settings["folder"])
        if missing != "":
            row["ok"] = False
        state_text = "준비됨" if missing == "" else f'명령 없음: {missing} — 걸린 도구는 모두 거부됩니다'
        parts.append(f'{spec.name}({tools_text}){sent_text} {state_text}')
    if len(parts) == 0:
        parts.append("걸린 훅이 없음 ([[hooks.pre_tool]] 을 적으세요)")
    row["detail"] = f'켜짐 · pre_tool {len(settings["specs"])}개 · {" · ".join(parts)}{locked_text}'
    if locked_text == "":
        row["detail"] += " · 정책 잠금 없음(사용자가 끌 수 있음)"
    return row


#----------------------------------------------------------------------
# [bong][2027-01-02] 챙김 · 메일 한 줄 (DA-050) => 켜짐 · 간격 · 마지막 살핌 · 메일 연결. 보관함은 열지 않음
#----------------------------------------------------------------------
def _care_row(app:App)->dict:
    row:dict = {"name": "메일 · 알림 살피기", "ok": True, "detail": ""}      # [bong][2027-01-02] 탭 이름을 [알림] 으로
    try:
        store = care_store(app.config)
        settings = effective_settings(config=app.config, store=store)
        is_on = store.memo("on", False)
        last = str((store.memo("last_tick") or {}).get("at", ""))[:16].replace("T", " ")
        is_connected = store.memo("mail_connected", False)
        is_lost = store.memo("mail.login_lost", False)
        has_company = is_company_allowed(app.config) and store.memo("mail_imap_connected", False)           # [bong][2027-01-02] 회사 메일 (US4)
        is_company_lost = has_company and store.memo("mail_imap.login_lost", False)
        make_judge(app.config)                              # 모델 주소가 이 컴퓨터 · 사내인지 (접속하지 않음)
    except (ConfigError, PortError, sqlite3.Error, OSError) as e:
        row["ok"] = False
        row["detail"] = getattr(e, "message", "") or str(e)
        return row
    power_text = f'켜짐 · {settings["care"]["every_min"]}분마다' if is_on else "꺼짐 (deepagent care on)"
    mail_text = "메일 연결됨" if is_connected else "메일 연결 안 됨"
    if is_practice(app.config):
        mail_text = "연습 메일함"
    if is_lost:
        row["ok"] = False
        mail_text = "메일 연결이 풀림 — deepagent mail connect"
    if has_company:
        mail_text += " · 회사 메일 연결됨"
    if is_company_lost:
        row["ok"] = False
        mail_text += " · 회사 메일 연결이 풀림 — deepagent mail connect --company"
    row["detail"] = f'{power_text} · 마지막 살핌 {last or "없음"} · {mail_text}'
    return row


#----------------------------------------------------------------------
# [bong][2027-01-02] 작업 장부 한 줄 (DA-052) => 허락했는지 · 몇 건인지만. 부탁한 말은 보이지 않음
#----------------------------------------------------------------------
def _work_row(app:App)->dict:
    row:dict = {"name": "작업 장부", "ok": True, "detail": ""}
    try:
        settings = worklog_settings(app.config)
        store = work_store(app.config)
        is_on = store.is_on()
        count = len(store.find(now=work_now(app.config), days=0)) if is_on or os.path.exists(store.path) else 0
    except (ConfigError, PortError, sqlite3.Error, OSError) as e:
        row["ok"] = False
        row["detail"] = getattr(e, "message", "") or str(e)
        return row
    power_text = "기억함" if is_on else "기억하지 않음 (deepagent work on)"
    request_text = "부탁한 말도 적음(가린 뒤)" if settings["save_request"] else "부탁한 말은 안 적음"
    row["detail"] = f'{power_text} · {count}건 · {request_text} · {settings["keep_days"]}일 보관'
    return row


#----------------------------------------------------------------------
# [bong][2027-01-02] 조사 보고 한 줄 (DA-051) => 검색 서비스 · 예약 수 · 이번 달 검색 수. 밖으로 접속하지는 않음
#----------------------------------------------------------------------
def _research_row(app:App)->dict:
    row:dict = {"name": "조사 보고", "ok": True, "detail": ""}
    try:
        settings = research_settings(app.config)
        search = search_state(app.config)
        items = [item for item in ScheduleStore(schedule_file(app.config)).items() if "order" in item and item.get("every") != ""]
        is_inside = is_internal_address(url=app.config["llm"]["base_url"], internal_hosts=app.config.get("mpower", {}).get("internal_hosts", []))
    except (ConfigError, PortError, sqlite3.Error, OSError) as e:
        row["ok"] = False
        row["detail"] = getattr(e, "message", "") or str(e)
        return row
    if not is_inside:
        row["ok"] = False
        row["detail"] = "생성 모델이 이 컴퓨터나 사내에 있지 않아 만들지 않음 ([mpower].internal_hosts)"
        return row
    stopped = sum(1 for item in items if not item.get("is_on", True))
    search_text = f'검색 서비스 {search["kind"]}' if search["reason"] == "" else "검색 서비스 없음(고른 사이트만)"
    audio = "음성도 만듦" if audio_reason(app.config) == "" else "음성은 꺼짐"
    row["detail"] = f'예약 {len(items)}개(쉬는 것 {stopped}개) · {search_text} · {audio} · 한 번에 최대 {settings["timeout_sec"] // 60}분'
    return row


#----------------------------------------------------------------------
# [bong][2026-12-29] 대량 열람 확인 한 줄 (DA-036 FR-011) => 문턱 · 근무 시간 · 오늘 수 · 세기 시작한 때 · 잠김
#----------------------------------------------------------------------
def _volume_row(app:App)->dict:
    settings = volume_settings(app.config)
    report = policy_report(app.config)
    is_locked = report is not None and any(key.startswith("guard.volume.") for key in report.locked)
    locked_text = " · 관리자 정책으로 잠김" if is_locked else ""
    row:dict = {"name": "대량 열람 확인", "ok": True, "detail": f'꺼짐 ([guard.volume].enabled){locked_text}'}
    if not settings["enabled"]:
        return row
    limit_text = f'하루 {settings["daily_reads"]}건' if settings["daily_reads"] > 0 else "하루 수는 보지 않음"
    hours_text = f'근무 {settings["hours"].text}' if settings["hours"] is not None else "근무 시간은 보지 않음"
    try:
        store = VolumeStore(folder=app.config.get("trace", {}).get("dir", "logs"))
        count, created_at = store.summary(day=date.today().isoformat())
        count_text = f'오늘 {count}건' + (f' ({created_at[:16].replace("T", " ")} 부터 셈)' if created_at != "" else " (아직 센 적 없음)")
    except (sqlite3.Error, OSError) as e:
        row["ok"] = False
        count_text = f'오늘 수를 읽지 못함 ({type(e).__name__}) — 문서를 열 때마다 확인을 물음'
    row["detail"] = f'켜짐 · {limit_text} · {hours_text} · {count_text}{locked_text}'
    return row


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
    for tool, text in constraint_lines(config).items():        # [bong][2026-12-29] DA-034
        lines.append(f'{tool} {text}')
    for warning in report.warnings:
        lines.append(f'주의: {warning}')
    return {"name": "관리자 정책", "ok": True, "detail": "\n      ".join(lines), "policy": report.as_dict()}


# 설정 파일에 적는 모양으로 (True → true)
def _value_text(value)->str:
    if value is None:
        return "(없음)"
    return json.dumps(value, ensure_ascii=False)


#######################################################################################################
# [bong][2026-12-25] 화면 안내 점검 세 가지 (DA-025 FR-019) — 꺼져 있으면 '꺼짐' 한 줄만
#######################################################################################################
# 모델이 그림을 받는지 => 지어낸 작은 그림의 색을 물음 (사용자의 화면은 보내지 않음)
async def _check_guide_model(app:App)->str:
    from .guide_cli import check_guide_allowed, guide_settings
    settings = guide_settings(app.config)
    if not settings["enabled"]:
        return "꺼짐 ([guide].enabled)"
    check_guide_allowed(config=app.config, settings=settings)       # 밖의 주소면 그림을 보내기 전에 멈춤
    return await _ask_picture_color(app)


# [bong][2026-12-25] 상품 비교 (DA-027) => 화면 안내와 같은 방법으로 확인
async def _check_compare_model(app:App)->str:
    from .compare_setup import check_compare_allowed, compare_settings
    settings = compare_settings(app.config)
    if not settings["enabled"]:
        return "꺼짐 ([compare].enabled)"
    check_compare_allowed(app.config)
    return await _ask_picture_color(app)


# [bong][2026-12-25] _check_guide_model 에서 떼어 냄
async def _ask_picture_color(app:App)->str:
    from da_guide.picker import ModelPicker, to_data_url
    from PIL import Image

    llm = app.config["llm"]
    picker = ModelPicker(base_url=llm["base_url"], model=llm["model"], api_key=llm.get("api_key", ""), caution_words=())
    content = [{"type": "text", "text": "이 그림은 무슨 색인가? 한 낱말로만 답하라."},
               {"type": "image_url", "image_url": {"url": to_data_url(Image.new("RGB", (64, 64), "red"))}}]
    try:
        answer = await asyncio.to_thread(picker.ask, [{"role": "user", "content": content}])
    finally:
        picker.close()
    if not any(word in answer.lower() for word in ["빨", "적색", "red"]):
        raise RuntimeError("모델이 그림을 알아보지 못함 (그림을 받는 모델이어야 함)")
    return f'{llm["model"]} — 그림을 받음'


# [bong][2026-12-25] 화면 레시피 (DA-026 FR-029) => 브라우저는 따로 도는 스레드에서 (이 루프 안에서는 동기 방식을 쓸 수 없음)
async def _check_web_form(app:App)->str:
    from .web_form_cli import check_web_form
    return await asyncio.to_thread(check_web_form, app.config)


# [bong][2026-12-25] 프로그램 레시피 (DA-029) => 권한과 허락한 프로그램만 봄. 프로그램을 띄우지 않음
async def _check_app_recipe(app:App)->str:
    from .app_recipe_cli import check_app_recipe
    return await asyncio.to_thread(check_app_recipe, app.config)


# 창을 찍을 수 있는지 · 단추 이름을 읽을 수 있는지 => 작업 표시줄이 아니라 지금 열린 창 하나로 보고, 결과에 제목은 적지 않음
def _guide_windows()->tuple:
    from da_guide.windows.window import WindowsScreen
    source = WindowsScreen()
    return source, source.list_windows()


async def _check_guide_capture(app:App)->str:
    if sys.platform != "win32":
        return "윈도우에서만 씀"
    from da_guide.types import GuideError
    source, windows = _guide_windows()
    for window in windows:
        try:
            source.grab(window)
            return f'창을 찍을 수 있음 (열린 창 {len(windows)}개)'
        except GuideError:                              # 관리자 권한 창일 수 있어 다음 창으로
            continue
    return "열린 창이 없어 확인하지 못함"


async def _check_guide_elements(app:App)->str:
    if sys.platform != "win32":
        return "윈도우에서만 씀"
    source, windows = _guide_windows()
    counts = [len(source.read_elements(window)[0]) for window in windows]
    if len(counts) == 0:
        return "열린 창이 없어 확인하지 못함"
    readable = sum(count > 0 for count in counts)
    if readable == 0:
        raise RuntimeError("열린 창에서 단추 이름을 읽지 못함 (표시 없이 말로만 안내함)")
    return f'창 {len(counts)}개 가운데 {readable}개에서 단추 이름을 읽음'


#----------------------------------------------------------------------
# 모두 점검
# -in : tracing_before = 시작할 때 켜져 있던 외부 추적 환경변수 이름들
# -out: rows:list = [{"name", "ok", "detail"}]
#----------------------------------------------------------------------
async def run_doctor(app:App, tracing_before:list[str])->list[dict]:
    checks = [("생성 모델", _check_llm), ("임베딩", _check_embed), ("리랭커", _check_rerank),
              (_store_label(app), _check_mongo), ("도면 · 사진 찾기", _check_media), ("녹음 · 동영상 찾기", _check_av), ("말로 입력하기", _check_voice), ("회의 녹음 붙이기", _check_recording), ("동영상 장면 보기", _check_look), ("서식 항목 추출", _check_extract), ("문서 전체 훑기", _check_survey), ("그림 만들기", _check_image), ("음성 만들기", _check_audio), ("문서 파서", _check_parser), ("도구 블록", _check_tools), ("저장 전 등급 검사", _check_grade),
              ("사용자 지침", _check_memory), ("화면 안내 모델", _check_guide_model), ("상품 비교 모델", _check_compare_model),
              ("화면 레시피", _check_web_form)]
    checks.append(("프로그램 레시피", _check_app_recipe))       # [bong][2026-12-25] DA-029
    if app.config.get("guide", {}).get("enabled") is True:      # [bong][2026-12-25] DA-025
        checks += [("화면 안내 창 찍기", _check_guide_capture), ("화면 안내 단추 이름", _check_guide_elements)]
    if "mpower" in app.config["tools"]["enabled"]:      # 쓰지 않는 사람에게는 보이지 않음
        checks.append(("문서중앙화 커넥터", _check_connector))
    rows = await _run_checks(app=app, checks=checks)

    # [bong][2026-12-22] 평가용 환경변수가 남아 있으면 설정과 다른 모델을 쓰게 됨 (DA-012)
    left_names = [name for name in [EVAL_MODEL_ENV, EVAL_BASE_URL_ENV] if os.environ.get(name, "") != ""]
    if len(left_names) > 0:
        rows.append({"name": "평가용 환경변수", "ok": True, "detail": f'주의: 켜져 있음 — 설정의 모델 대신 이 값을 씁니다 ({", ".join(left_names)})'})

    rows.append(await _scan_row(app))                   # [bong][2026-12-30] DA-039
    rows.append(_hooks_row(app))                        # [bong][2026-12-30] DA-037
    if app.config.get("care", {}).get("enabled") is True:       # [bong][2027-01-02] DA-050 => 쓰지 않는 사람에게는 보이지 않음
        rows.append(await asyncio.to_thread(_care_row, app))
    if app.config.get("worklog", {}).get("enabled") is True:       # [bong][2027-01-02] DA-052
        rows.append(await asyncio.to_thread(_work_row, app))
    if app.config.get("research", {}).get("enabled") is True:      # [bong][2027-01-02] DA-051
        rows.append(await asyncio.to_thread(_research_row, app))
    rows.append(_volume_row(app))                       # [bong][2026-12-29] DA-036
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
