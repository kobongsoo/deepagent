#----------------------------------------------------------------------
# 조사 보고 하나 만들기 (DA-051 T019 · T026 · T033 · T039) — 허락 확인 → 찾기 · 요약 → .html → 음성 → 기록 → 알림
# - OS 스케줄러 · [지금 해 보기] · "지금 한 번" 이 모두 이 길로 온다
# - 허락한 내용과 한 글자라도 다르면 밖으로 접속하기 전에 멈추고, 다시 확인해 달라고 알린다 (FR-002)
# - 보고서를 먼저 저장하고 음성은 나중에. 음성이 안 되어도 보고서는 남는다
# - 예약 시각의 실행은 한 번 실패하면 잠시 뒤 한 번만 다시. 사흘 이어 실패하면 쉬고 알린다 (FR-032)
#--------------------------------------------------------------------------------
# 호출 예시
# outcome = await run_research(config=config, item=store.get('sch_03'), store=store, recorder=recorder, now=research_now(config), scheduled=True)
# outcome.status   # 'ok' · 'error' · 'stopped' · 'refused' · 'skipped_late' · 'skipped_done' · 'skipped_off' · 'skipped_running'
#--------------------------------------------------------------------------------
import asyncio
import contextlib
import os
import tempfile
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from da_care import CardDraft, show_alert
from da_core import ConfigError, PortError, private_temp_folder
from da_research import Progress, ResearchJob, ResearchStopped, make_html, topic_from_dict
from da_tool_audio import SpeakError, make_audio

from .care_flags import is_practice, is_research_ready
from .recipes import find_recipe
from .research_order import why_not_allowed
from .research_setup import audio_reason, make_parts, research_settings
from .schedule import ScheduleStore, latest_due, parse_every, schedule_lock

__all__ = ["RESEARCH_SOURCE", "ResearchHands", "ResearchOutcome", "missed_reports", "run_research"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
RESEARCH_SOURCE = "research"                    # 챙김 카드의 자료 이름
RETRY_WAIT_SEC = 300                            # 예약 시각의 실행이 실패하면 이만큼 뒤 한 번 더
MAX_FAIL_DAYS = 3
ON_TIME_MIN = 15                                # '늦어도' 가 없는 예약은 이만큼 늦으면 건너뜀
MISSED_AFTER_MIN = 20                           # OS 가 부르지 못했다고 볼 때까지
MAX_SAME_NAMES = 99


# 밖의 일을 하는 손들 => 시험에서 바꿔 넣음
@dataclass
class ResearchHands:
    parts:object = make_parts
    audio:object = make_audio
    alert:object = show_alert
    sleep:object = asyncio.sleep


@dataclass
class ResearchOutcome:
    status:str
    message:str = ""
    files:dict = field(default_factory=dict)            # {'html': 경로, 'audio': 경로}
    counts:dict = field(default_factory=dict)           # {'경제': 3}
    articles:list = field(default_factory=list)         # 요약한 글들 [{'topic', 'url', 'title', 'shown', 'site'}] => 화면의 [더 물어보기] 등


#----------------------------------------------------------------------
# 지금 돌려도 되는 시각인지 (OS 가 불렀을 때만 봄) -out: ('' | 'skipped_…', 까닭)
#----------------------------------------------------------------------
def _why_skip(item:dict, now:datetime)->tuple[str, str]:
    if not item.get("is_on", True):
        return "skipped_off", "꺼 둔 예약이라 만들지 않음"
    due = latest_due(parse_every(item["every"]), now)
    for result in item.get("results", []):
        # 사람이 미리 눌러 본 것은 세지 않음 => 정한 시각의 것은 그대로 나옴
        if result.get("is_scheduled") and result["status"] in ["ok", "error"] and datetime.fromisoformat(result["time"]) >= due:
            return "skipped_done", "이번 차례의 보고서는 이미 만들었음"
    if now > _last_moment(item, due=due):
        return "skipped_late", f'예정 {due:%m-%d %H:%M} 보다 많이 늦어 건너뜀 (PC 꺼짐 · 잠자기)'
    return "", ""


def _last_moment(item:dict, due:datetime)->datetime:
    clock = item.get("order", {}).get("late_until", "")
    if clock == "":
        return due + timedelta(minutes=ON_TIME_MIN)
    hour, minute = clock.split(":")
    return due.replace(hour=int(hour), minute=int(minute))


#----------------------------------------------------------------------
# OS 가 부르지 못한 예약 번호들 => 챙김 살피기가 대신 부름 (cron · 윈도우는 꺼져 있던 시각의 것을 다시 부르지 않음)
#----------------------------------------------------------------------
def missed_reports(items:list[dict], now:datetime)->list[str]:
    missed:list = []
    for item in items:
        if not isinstance(item.get("order"), dict) or item.get("every", "") == "":
            continue
        is_started = now - latest_due(parse_every(item["every"]), now) >= timedelta(minutes=MISSED_AFTER_MIN)
        created = datetime.fromisoformat(item["created"])
        is_new = created > latest_due(parse_every(item["every"]), now)          # 시각이 지난 뒤에 만든 예약
        if is_started and not is_new and _why_skip(item, now=now)[0] == "":
            missed.append(item["id"])
    return missed


#######################################################################################################
# 파일
#######################################################################################################
# 새 파일로 저장 => 같은 이름이 있으면 -2 · -3 -out: 경로
def _save_new(folder:str, base:str, extension:str, data:bytes)->str:
    from da_tool_document.write_file import save_new_file

    for number in range(1, MAX_SAME_NAMES + 1):
        with contextlib.suppress(FileExistsError):
            return save_new_file(folder, f'{base}{"" if number == 1 else f"-{number}"}{extension}', data)
    raise OSError(0, "같은 이름의 파일이 너무 많습니다")


# 방금 만든 보고서를 듣기 칸이 있는 것으로 바꿔 끼움 (쓰다 꺼져도 앞의 것이 남게)
def _swap(path:str, data:bytes):
    descriptor, temp_path = tempfile.mkstemp(prefix=".report-", suffix=".tmp", dir=os.path.dirname(path))
    try:
        with os.fdopen(descriptor, "wb") as file:
            file.write(data)
        os.chmod(temp_path, 0o644)
        os.replace(temp_path, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(temp_path)
        raise


#######################################################################################################
# 한 번 만들기
#######################################################################################################
class _Run:

    def __init__(self, config:dict, item:dict, store:ScheduleStore, now:datetime, notify, on_progress, is_stopped, hands:ResearchHands):
        self.config, self.item, self.store, self.now = config, item, store, now
        self.notify, self.on_progress, self.is_stopped, self.hands = notify, on_progress, is_stopped, hands
        self.order = item["order"]
        self.files:dict = {}
        self.audio_note = ""                    # 음성을 못 만든 까닭
        self.visited:dict = {}
        self.find_sec = 0.0

    def _tell(self, progress:Progress):
        if self.on_progress is not None:
            self.on_progress(progress)

    # 찾기부터 파일까지 -out: ResearchResult (못 하면 PortError · ResearchStopped · OSError)
    async def make(self):
        from da_tool_document.html_file import markdown_to_html

        settings = research_settings(self.config)
        parts = self.hands.parts(self.config)
        recipe = find_recipe(config=self.config, name=self.order["recipe"]["name"])
        job = ResearchJob(job_id=self.item["id"], name=self.order["name"], topics=[topic_from_dict(topic) for topic in self.order["topics"]], store=parts.store, fetcher=parts.fetcher,
                          search=parts.search, llm=parts.llm, now=self.now, last_reported=self._last_reported(), guide=recipe.steps, minutes=self.order["minutes"],
                          allowed_ranges=settings["allowed_ranges"], admin_sites=settings["sites"], seen_days=settings["seen_days"], max_items=settings["max_items"],
                          timeout_sec=settings["timeout_sec"])
        # 1) 찾기 · 읽기 · 고르기 · 요약
        try:
            result = await asyncio.to_thread(job.run, self._tell, self.is_stopped)
        finally:
            self.visited = dict(parts.fetcher.visited)
        self.find_sec = result.elapsed_sec
        if result.is_failed:
            reasons = dict.fromkeys(topic.error for topic in result.topics)
            raise PortError("research", " · ".join(reasons))

        # 2) 보고서 => 저장한 뒤에만 '보고한 글' 로 적음
        base = f'{self.order["name"]}_{self.now:%Y-%m-%d}'
        path = await asyncio.to_thread(_save_new, self.order["output_dir"], base, ".html", make_html(result, to_html=markdown_to_html))
        self.files["html"] = path
        job.mark_reported(result)
        self.notify(f'[저장] {path}')

        # 3) 음성 => 안 되어도 보고서는 그대로
        if "audio" in self.order["outputs"] and result.script != "":
            await self._add_audio(result=result, path=path, markdown_to_html=markdown_to_html)
        return result

    async def _add_audio(self, result, path:str, markdown_to_html):
        reason = audio_reason(self.config)
        if reason != "":
            self.audio_note = f'음성은 만들지 못했습니다: {reason}'
            return
        self._tell(Progress(stage="음성"))
        try:
            with private_temp_folder() as folder:
                made = os.path.join(folder, "report.m4a")
                work = asyncio.ensure_future(self.hands.audio(settings=self.config["tools"]["audio"], text=result.script, out_path=made, notify=self.notify))
                await self._until_done(work)
                with open(made, "rb") as file:
                    data = file.read()
            base = os.path.splitext(os.path.basename(path))[0]
            audio_path = await asyncio.to_thread(_save_new, self.order["output_dir"], base, ".m4a", data)
            self.files["audio"] = audio_path
            await asyncio.to_thread(_swap, path, make_html(result, to_html=markdown_to_html, audio_name=os.path.basename(audio_path)))
        except ResearchStopped:
            self.audio_note = "음성은 멈춰서 만들지 않았습니다"
        except (SpeakError, PortError, OSError) as e:
            self.audio_note = f'음성은 만들지 못했습니다: {e.strerror or "파일을 저장하지 못함" if isinstance(e, OSError) else str(e)}'

    # 음성을 만드는 동안에도 [멈춤] 을 들음
    async def _until_done(self, work):
        try:
            while not work.done():
                await asyncio.wait([work], timeout=0.5)
                if self.is_stopped is not None and self.is_stopped() and not work.done():
                    raise ResearchStopped("stopped")
            work.result()
        finally:
            if not work.done():
                work.cancel()
                with contextlib.suppress(asyncio.CancelledError, Exception):
                    await work

    # 지난 보고가 끝난 때 => 뉴스는 그 뒤의 글만 봄
    def _last_reported(self)->datetime | None:
        done = [result["time"] for result in self.item.get("results", []) if result["status"] == "ok"]
        return datetime.fromisoformat(done[-1]) if len(done) > 0 else None


#----------------------------------------------------------------------
# 조사 보고 하나 돌리기
# -in : item = 예약(order · consent 가 있는 것), store = ScheduleStore, recorder = 실행 기록, now = 지금 시각
# -option : scheduled = OS 가 불렀음 (늦음 · 이미 만듦을 봄, 실패하면 한 번 더, 채팅 중이면 기다림)
# -option : on_progress(Progress) · is_stopped() = 웹의 진행과 [멈춤], hands = 시험에서 바꿔 넣음
#----------------------------------------------------------------------
async def run_research(config:dict, item:dict, store:ScheduleStore, recorder, now:datetime, scheduled:bool=False, notify=print, on_progress=None, is_stopped=None,
                       hands:ResearchHands | None=None)->ResearchOutcome:
    hands = hands if hands is not None else ResearchHands()
    if not is_research_ready(config):
        return ResearchOutcome(status="refused", message="조사 보고가 꺼져 있습니다 ([research].enabled)")
    with schedule_lock(store, item["id"]) as is_mine:
        if not is_mine:
            return ResearchOutcome(status="skipped_running", message="앞의 것을 아직 만드는 중입니다")
        item = store.get(item["id"])                    # 잠근 뒤 다시 읽음 => 그사이 바뀌었거나 이미 만들었을 수 있음
        if item is None:
            return ResearchOutcome(status="skipped_off", message="지운 예약입니다")

        # 1) 시각
        if scheduled:
            status, message = _why_skip(item, now=now)
            if status != "":
                if status == "skipped_late":
                    store.set_last(item["id"], {"time": now.isoformat(timespec="seconds"), "status": status, "run_id": "", "file": "", "message": message})
                notify(f'[예약] {item["id"]} {message}')
                return ResearchOutcome(status=status, message=message)

        # 2) 허락한 그대로인지 => 아니면 밖으로 접속하기 전에 멈춤
        reason = why_not_allowed(config, item)
        if reason != "":
            return _refuse(config, item=item, store=store, recorder=recorder, now=now, reason=reason, hands=hands)
        if item["every"] == "":                         # '지금 한 번' 의 허락은 그 한 번에만 (FR-025)
            store.change(item["id"], {"consent": None})

        # 3) 만들기
        if scheduled:
            await _wait_while_chatting(config)
        return await _make(config, item=item, store=store, recorder=recorder, now=now, scheduled=scheduled, notify=notify, on_progress=on_progress, is_stopped=is_stopped, hands=hands)


async def _make(config:dict, item:dict, store:ScheduleStore, recorder, now:datetime, scheduled:bool, notify, on_progress, is_stopped, hands:ResearchHands)->ResearchOutcome:
    started = datetime.now().astimezone()
    run_id = uuid.uuid4().hex
    outcome = ResearchOutcome(status="error")
    notify(f'[예약] {item["id"]} 조사 보고: {item["order"]["name"]}')
    for number in range(2 if scheduled else 1):
        if number > 0:
            notify(f'[예약] {item["id"]} 실패해 {RETRY_WAIT_SEC // 60}분 뒤 한 번 더 합니다: {outcome.message}')
            await hands.sleep(RETRY_WAIT_SEC)
        run = _Run(config=config, item=item, store=store, now=now, notify=notify, on_progress=on_progress, is_stopped=is_stopped, hands=hands)
        try:
            result = await run.make()
            outcome = ResearchOutcome(status="ok", message=run.audio_note, files=run.files, counts=result.counts, articles=_article_rows(result))
        except ResearchStopped as e:
            outcome = ResearchOutcome(status="stopped" if e.reason == "stopped" else "timeout", files=run.files,
                                      message="멈췄습니다" if e.reason == "stopped" else "정한 시간 안에 끝나지 않아 멈췄습니다")
        except (PortError, ConfigError) as e:
            outcome = ResearchOutcome(status="error", message=getattr(e, "message", "") or str(e), files=run.files)
        except OSError as e:
            outcome = ResearchOutcome(status="error", message=f'보고서를 저장하지 못했습니다: {e.strerror or "폴더를 확인해 주세요"}', files=run.files)
        if outcome.status in ["ok", "stopped"]:
            break

    # 기록 · 지난 결과
    recorder.write_research(run_id=run_id, schedule_id=item["id"], status=outcome.status, started=started, sites=run.visited, items=sum(outcome.counts.values()),
                            saved=list(outcome.files), find_sec=run.find_sec, is_practice=is_practice(config))
    is_bad = outcome.status in ["error", "timeout"]
    stamp = now.isoformat(timespec="seconds")
    elapsed = round((datetime.now().astimezone() - started).total_seconds(), 1)
    row = {"time": stamp, "status": "error" if is_bad else outcome.status, "message": outcome.message, "files": outcome.files, "counts": outcome.counts, "articles": outcome.articles, "elapsed_sec": elapsed,
           "is_scheduled": scheduled}
    values = {"last": {"time": stamp, "status": row["status"], "run_id": run_id, "file": outcome.files.get("html", ""), "message": outcome.message}}
    if scheduled:
        values["fails"] = item.get("fails", 0) + 1 if is_bad else 0
        if values["fails"] >= MAX_FAIL_DAYS:
            values.update(is_on=False, paused=f'{MAX_FAIL_DAYS}번 이어 실패해 쉽니다: {outcome.message}')
    elif outcome.status == "ok":
        values["fails"] = 0
    kept = store.change(item["id"], values, result=row)
    if outcome.status != "stopped" and kept is not None:
        _tell_end(config, item=kept, outcome=outcome, now=now, scheduled=scheduled, hands=hands)
    return outcome


# 요약한 글의 제목 · 링크만 (요약과 본문은 적지 않음. 제목만 실은 글은 빼서 모델에 갈 길을 만들지 않음)
def _article_rows(result)->list[dict]:
    return [{"topic": outcome.topic.name, "url": digest.row.url, "title": digest.row.title, "shown": digest.title, "site": digest.row.site}
            for outcome in result.topics for digest in outcome.items]


# 허락과 다름 => 꺼 두고 다시 확인해 달라고 알림 (날마다 되풀이해 알리지 않게 꺼 둠)
def _refuse(config:dict, item:dict, store:ScheduleStore, recorder, now:datetime, reason:str, hands:ResearchHands)->ResearchOutcome:
    stamp = now.isoformat(timespec="seconds")
    recorder.write_research(run_id=uuid.uuid4().hex, schedule_id=item["id"], status="refused", started=datetime.now().astimezone(), is_practice=is_practice(config))
    store.change(item["id"], {"is_on": False, "needs_consent": True, "paused": reason, "last": {"time": stamp, "status": "refused", "run_id": "", "file": "", "message": reason}},
                 result={"time": stamp, "status": "refused", "message": reason, "files": {}, "counts": {}, "elapsed_sec": 0, "is_scheduled": True})
    _put_notice(config, key=f'{item["id"]}:stop', title=f'조사 보고를 만들지 않고 멈췄습니다: {_name_of(item)}', text=f'{reason}. [예약]에서 내용을 확인하고 다시 허락해 주세요', level="notice", now=now, hands=hands)
    return ResearchOutcome(status="refused", message=reason)


def _name_of(item:dict)->str:
    order = item.get("order")
    return str(order.get("name", item["id"]))[:40] if isinstance(order, dict) else item["id"]


#----------------------------------------------------------------------
# 끝난 것 알리기 => 사람이 보고 있던 [지금 해 보기] 는 PC 알림 없이
#----------------------------------------------------------------------
def _tell_end(config:dict, item:dict, outcome:ResearchOutcome, now:datetime, scheduled:bool, hands:ResearchHands):
    if not scheduled:
        return
    name = _name_of(item)
    if outcome.status == "ok":
        counts = " · ".join(f'{topic} {count}' for topic, count in outcome.counts.items() if count > 0) or "새로 볼 만한 글이 없습니다"
        text = counts if outcome.message == "" else f'{counts} · {outcome.message}'
        _put_notice(config, key=f'{item["id"]}:{now:%Y-%m-%d}', title=f'조사 보고가 나왔습니다: {name}', text=text, level="info", now=now, hands=hands)
        return
    is_paused = not item.get("is_on", True)
    title = f'조사 보고를 쉬게 했습니다: {name}' if is_paused else f'조사 보고를 만들지 못했습니다: {name}'
    text = item["paused"] + ". [예약]에서 다시 켤 수 있습니다" if is_paused else outcome.message
    _put_notice(config, key=f'{item["id"]}:stop', title=title, text=text, level="notice", now=now, hands=hands)


#----------------------------------------------------------------------
# 챙김 카드 + PC 알림 => 밤 시간이어도 알림 (사용자가 정한 시각), 메일의 하루 상한에는 세지 않음 (FR-020)
#----------------------------------------------------------------------
def _put_notice(config:dict, key:str, title:str, text:str, level:str, now:datetime, hands:ResearchHands):
    from .care_setup import care_settings, care_store

    practice = "[연습] " if is_practice(config) else ""
    has_cards = care_settings(config)["care"]["enabled"]
    cards = care_store(config) if has_cards else None
    if has_cards and level != "notice" and cards.is_muted(RESEARCH_SOURCE, "kind", level):          # [알림] 에서 그만하라고 함 => 결과는 [예약] 에 그대로 있음
        return
    hands.alert(title=practice + title, text=text)
    if not has_cards:
        return
    card_id, _ = cards.put_card(CardDraft(source=RESEARCH_SOURCE, key=key, title=title, level=level, sender="deepagent", summary=text, ref=key.split(":")[0],
                                          reason="예약한 조사 보고라서", actions=["report"]), now=now)
    cards.set_place([card_id], "now")
    cards.add_alert([card_id], now=now, is_counted=False)


# 채팅이 모델을 쓰고 있으면 최대 10분 기다림 (챙김 살피기와 같은 표시를 봄)
async def _wait_while_chatting(config:dict):
    from .care_setup import care_store
    from .care_tick import wait_for_chat

    await asyncio.to_thread(wait_for_chat, care_store(config))
