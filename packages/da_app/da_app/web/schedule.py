#----------------------------------------------------------------------
# 웹 화면 [예약] 탭 (DA-051 T021 · T023 · T032 · T033) — 목록 · 말이나 칸으로 새 예약 · 확인 카드 · 지금 해 보기 · 지난 결과
# - 확인 카드(draft)는 아무것도 저장하지 않는다. 보인 카드의 지문을 그대로 돌려보낸 허락만 받는다 (FR-024)
# - 만들기는 이 서버 안에서 따로 돌고, 한 번에 하나만. 예약 시각의 실행과 겹치면 잠금으로 하나만 돈다
# - 보고서(.html)는 파일마다의 표로만 열고, 스크립트가 못 도는 틀 안에서 보인다
# - 질문 예약(DA-011)은 보기 · 지금 해 보기 · 지우기만 (FR-026)
#--------------------------------------------------------------------------------
# 호출 예시
# page = SchedulePage(config=config, recorder=recorder, config_path='', run_question=run_question)
# routes += schedule_routes(page=page, read_json=_read_json)
#--------------------------------------------------------------------------------
import asyncio
import functools
import os
import re
import secrets
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse, Response
from starlette.routing import Route

from da_core import ConfigError, FetchError, PortError
from da_mail import Vault
from da_agent import make_attachment
from da_research import Found, Permit, Progress, check_site, host_of, is_known_source, is_same_site, known_label, read_article, site_host, site_label

from ..care_flags import is_practice, is_research_ready
from ..recipes import RecipeError, find_recipe, list_recipes
from ..research_cli import install_schedule, put_schedule
from ..research_order import DEFAULT_RECIPE, RANGE_LABELS, make_order, order_sha, why_not_allowed
from ..research_run import ResearchHands, run_research
from ..research_setup import REAL_WEB_MEMO, drop_search_key, is_real_web, make_fetcher, make_parts, research_now, research_settings, research_store, save_search_key, search_state
from ..research_words import read_words
from ..schedule import ScheduleStore, SchedulerError, latest_due, parse_every, pick_scheduler
from ..schedule_cli import schedule_settings

__all__ = ["REPORT_PREFIX", "SchedulePage", "schedule_routes"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
REPORT_PREFIX = "/report/"              # 이 길만 토큰 없이 (표가 토큰을 대신함) => 링크를 새 창으로 여는 보고서 글에는 머리를 붙일 수 없음
MAX_DRAFTS = 20
MAX_TICKETS = 50
MAX_TEXT_BYTES = 1024 * 1024
MAX_ARTICLE_NAME = 40                   # 채팅에 붙인 글의 이름표
WEEKDAYS = "월화수목금토일"
STATUS_TEXTS = {"ok": "나옴", "error": "만들지 못함", "stopped": "멈춤", "refused": "허락과 달라 멈춤", "skipped_late": "늦어서 건너뜀", "degraded": "나옴", "limit": "일부만 나옴"}
# 보고서 안에서는 아무 프로그램도 돌지 않고, 밖의 그림도 부르지 않음. 링크는 새 창으로만
REPORT_POLICY = "sandbox allow-popups allow-popups-to-escape-sandbox; default-src 'none'; style-src 'unsafe-inline'; img-src data:; base-uri 'none'; form-action 'none'; frame-ancestors 'self'"


class ScheduleError(Exception):

    def __init__(self, text:str, status:int=400):
        super().__init__(text)
        self.status = status


@dataclass
class Draft:
    order:dict
    once:dict                                           # 같은 내용으로 지금 한 번
    sha:str
    edit_id:str = ""                                    # 고치는 예약
    tried_id:str = ""                                   # [지금 한 번 해 보기] 로 만든 것


@dataclass
class Making:
    schedule_id:str
    task:asyncio.Task | None = None
    started:float = field(default_factory=time.monotonic)
    text:str = "준비"
    done:int = 0
    total:int = 0
    is_stopped:bool = False


# 다음 차례 -in : every = Every, now -out: datetime
def _next_due(every, now:datetime)->datetime:
    for days in range(1, 33):
        due = latest_due(every, now + timedelta(days=days))
        if due > now:
            return due
    raise ValueError("다음 차례를 셀 수 없습니다")


# '내일 06:00' · '01-09(토) 06:00'
def _day_text(moment:datetime, now:datetime)->str:
    days = (moment.date() - now.date()).days
    day = {0: "오늘", 1: "내일", -1: "어제"}.get(days, f'{moment:%m-%d}({WEEKDAYS[moment.weekday()]})')
    return f'{day} {moment:%H:%M}'


class SchedulePage:

    #------------------------------------------------------------------
    # -in : config_path = --config 로 준 파일 ('' = 기본) => 스케줄러에 등록할 때 씀
    # -in : run_question = 질문 예약 하나를 돌리는 코루틴 함수 (예약 → 상태 글). None 이면 그 단추를 숨김
    # -option : attachments = 채팅에 붙일 글을 두는 곳 (None 이면 [더 물어보기] 가 안 됨)
    # -option : scheduler · hands · vault = 시험에서 바꿔 넣음
    #------------------------------------------------------------------
    def __init__(self, config:dict, recorder, config_path:str="", run_question=None, scheduler=None, hands:ResearchHands | None=None, vault:Vault | None=None, attachments=None):
        self.config, self.recorder, self.config_path, self.run_question = config, recorder, config_path, run_question
        self.scheduler, self.vault, self.attachments = scheduler, vault, attachments
        self.hands = hands if hands is not None else ResearchHands()
        self.is_research = is_research_ready(config)
        self.store = ScheduleStore(schedule_settings(config)["file"])
        self.drafts:dict[str, Draft] = {}
        self.tickets:dict[str, dict] = {}               # 표 → {파일 이름: 경로}
        self.making:Making | None = None
        self.last_made = ""                             # 방금 끝난 것 (화면이 결과를 열게)

    def now(self)->datetime:
        return research_now(self.config)

    def _scheduler(self):
        return self.scheduler if self.scheduler is not None else pick_scheduler()

    # 탭을 보일지 => 조사 보고를 켰거나, 지금 있는 질문 예약이 있을 때
    def is_shown(self)->bool:
        return self.is_research or len(self.store.items()) > 0

    def is_making(self)->bool:
        return self.making is not None and self.making.task is not None and not self.making.task.done()

    def item(self, schedule_id:str)->dict:
        item = self.store.get(schedule_id)
        if item is None:
            raise ScheduleError("없는 예약입니다. 이미 지웠을 수 있습니다", status=404)
        return item

    def _research_item(self, schedule_id:str)->dict:
        item = self.item(schedule_id)
        if not isinstance(item.get("order"), dict):
            raise ScheduleError("질문 예약은 여기서 고치지 못합니다. 지우고 터미널에서 다시 만들어 주세요")
        return item

    def _need_research(self):
        if not self.is_research:
            raise ScheduleError("조사 보고가 꺼져 있습니다. 설정 파일의 [research] enabled 를 켜 주세요", status=404)

    #==================================================================
    # 화면에 보일 것
    #==================================================================
    def snapshot(self)->dict:
        now = self.now()
        items = self.store.items()
        rows = [self._row(item, now=now) for item in reversed(items)]
        rows.sort(key=lambda row: row["is_once"])       # 예약 먼저, 한 번 만든 것은 아래에
        state:dict = {"shown": self.is_research or len(items) > 0, "is_research": self.is_research, "items": rows, "making": None, "last_made": self.last_made, "practice": None}
        if self.is_making():
            making = self.making
            state["making"] = {"id": making.schedule_id, "text": making.text, "done": making.done, "total": making.total, "sec": round(time.monotonic() - making.started, 1)}
        if self.is_research:
            settings = research_settings(self.config)
            search = search_state(self.config, vault=self.vault)
            state.update(ranges=[{"name": name, "label": RANGE_LABELS[name]} for name in settings["allowed_ranges"]], admin_sites=settings["sites"], late_until=settings["late_until"],
                         search={"kind": search["kind"], "reason": search["reason"], "needs_key": search["kind"] == "brave"},
                         recipes=[{"name": recipe.name, "description": recipe.description} for recipe in sorted(list_recipes(self.config), key=lambda recipe: recipe.name != DEFAULT_RECIPE) if recipe.is_research and recipe.error == ""])
            if is_practice(self.config):
                state["practice"] = {"now": f'{now:%Y-%m-%d %H:%M}', "is_real_web": is_real_web(self.config)}
        return state

    def _row(self, item:dict, now:datetime)->dict:
        order = item.get("order") if isinstance(item.get("order"), dict) else None
        every = item.get("every", "")
        is_on = item.get("is_on", True)
        next_text = ""
        if every != "" and is_on:
            try:
                next_text = _day_text(_next_due(parse_every(every), now), now)
            except ValueError:
                next_text = "주기를 읽을 수 없음"
        results = [{"number": number, **self._result_row(result, now=now)} for number, result in enumerate(self._results(item))]
        row = {"id": item["id"], "is_research": order is not None, "is_once": every == "", "every": every or "한 번", "next": next_text, "is_on": is_on,
               "needs_consent": bool(item.get("needs_consent")), "paused": item.get("paused", ""), "name": item.get("question", ""), "about": "", "results": results[::-1],
               "choices": {"marks": [], "sites": []}}
        if order is not None and self.is_research:
            book = research_store(self.config)
            row["choices"] = {"marks": book.marks(item["id"]), "sites": [{**one, "label": site_label(one["site"])} for one in book.blocked_sites(item["id"])]}
        if order is not None:
            formats = "html + 음성" if "audio" in order.get("outputs", []) else "html"
            row.update(name=str(order.get("name", "")), about=" · ".join([str(topic.get("name", "")) for topic in order.get("topics", [])] + [formats]))
        elif item.get("recipe") is not None:
            row["about"] = f'레시피 {item["recipe"].get("name", "")}'
        return row

    # 지난 결과들 => 질문 예약은 마지막 것 하나만 적혀 있음
    def _results(self, item:dict)->list[dict]:
        if "order" in item:
            return item.get("results", [])
        last = item.get("last")
        if not last:
            return []
        return [{"time": last.get("time", ""), "status": last.get("status", ""), "message": last.get("message", ""), "files": {"text": last["file"]} if last.get("file") else {}, "counts": {}}]

    def _result_row(self, result:dict, now:datetime)->dict:
        counts = result.get("counts", {})
        total = sum(counts.values())
        texts = [_day_text(datetime.fromisoformat(result["time"]), now) if result.get("time") else "", STATUS_TEXTS.get(result["status"], result["status"])]
        if result["status"] == "ok" and len(counts) > 0:
            texts.append(f'글 {total}개' if total > 0 else "새로 볼 만한 글이 없습니다")
        texts.append(result.get("message", ""))
        files = result.get("files", {})
        return {"text": " · ".join(text for text in texts if text != ""), "has_report": "html" in files or "text" in files, "has_audio": "audio" in files}

    #==================================================================
    # 확인 카드
    #==================================================================
    #------------------------------------------------------------------
    # -in : body = {'text': 말, 'recipe'} 또는 {'values': 칸들, 'recipe', 'id': 고치는 예약}
    # -out: {'questions', 'values'} = 더 물을 것이 있음 | {'draft', 'sha', 'card', 'values'}
    #------------------------------------------------------------------
    async def make_draft(self, body:dict)->dict:
        self._need_research()
        recipe_name = str(body.get("recipe") or DEFAULT_RECIPE)
        edit_id = str(body.get("id") or "")
        if edit_id != "":
            recipe_name = str(body.get("recipe") or self._research_item(edit_id)["order"].get("recipe", {}).get("name", DEFAULT_RECIPE))
        recipe = find_recipe(config=self.config, name=recipe_name)
        if not recipe.is_research:
            raise ScheduleError("조사 보고 레시피가 아닙니다")

        # 1) 말이면 칸으로
        if isinstance(body.get("text"), str):
            if body["text"].strip() == "":
                raise ScheduleError("무엇을 언제 보고할지 적어 주세요")
            parts = self.hands.parts(self.config)
            found = await asyncio.to_thread(read_words, body["text"], parts.llm, recipe.research["topics"])
            values = {"outputs": recipe.research["outputs"], "minutes": recipe.research["minutes"], **found.values, "recipe": recipe.name}
            if len(found.questions) > 0:
                return {"questions": found.questions, "values": values, "clock": found.clock}
        elif isinstance(body.get("values"), dict):
            values = {**body["values"], "recipe": recipe.name}
        else:
            raise ScheduleError("text 나 values 를 적어 주세요")

        # 2) 허락받을 내용 그대로
        order = make_order(self.config, values)
        once = make_order(self.config, {**order, "recipe": recipe.name, "every": "", "late_until": ""})
        draft = Draft(order=order, once=once, sha=order_sha(order), edit_id=edit_id)
        draft_id = "a_" + secrets.token_urlsafe(9)
        self.drafts[draft_id] = draft
        while len(self.drafts) > MAX_DRAFTS:
            self.drafts.pop(next(iter(self.drafts)))
        return {"draft": draft_id, "sha": draft.sha, "questions": [], "values": {**order, "recipe": recipe.name}, "card": self._card(order, edit_id=edit_id, is_preset=isinstance(body.get("text"), str) and len(recipe.research["topics"]) > 0)}

    # -in : is_preset = 주제를 적은 말이 아니라 레시피에서 가져옴 => 다른 주제를 적었는데 모르고 허락하지 않게 알림
    def _card(self, order:dict, edit_id:str, is_preset:bool)->dict:
        now = self.now()
        topics:list = []
        for topic in order["topics"]:
            sites = [known_label(site) if is_known_source(site) else site_label(site_host(site)) for site in topic["sites"]]
            topics.append({"name": topic["name"], "range": RANGE_LABELS[topic["range"]], "pick": topic["pick"], "sites": sites, "keywords": topic["keywords"] if topic["range"] != "sites" else []})
        needs_search = any(topic["range"] != "sites" for topic in order["topics"])
        return {"name": order["name"], "when": order["every"] or "지금 한 번", "late_until": order["late_until"], "is_once": order["every"] == "",
                "next": "" if order["every"] == "" else _day_text(_next_due(parse_every(order["every"]), now), now), "topics": topics, "outputs": order["outputs"], "minutes": order["minutes"],
                "folder": order["output_dir"], "recipe": order["recipe"]["name"], "is_edit": edit_id != "",
                "note": f'주제와 볼 곳은 {order["recipe"]["name"]} 레시피에 적힌 것입니다. 다른 주제는 {DEFAULT_RECIPE} 레시피로 적어 주세요' if is_preset else "", "warning": search_state(self.config, vault=self.vault)["reason"] if needs_search else ""}

    #------------------------------------------------------------------
    # 허락 -in : body = {'sha': 보인 카드의 지문, 'mode': 'schedule' | 'once'}
    #------------------------------------------------------------------
    async def accept(self, draft_id:str, body:dict)->dict:
        self._need_research()
        draft = self.drafts.get(draft_id)
        if draft is None:
            raise ScheduleError("확인하던 카드가 없어졌습니다. 다시 확인해 주세요", status=404)
        if body.get("sha") != draft.sha:
            raise ScheduleError("화면에 보인 내용과 다릅니다. 다시 확인해 주세요", status=409)
        mode = body.get("mode")
        if mode not in ["schedule", "once"]:
            raise ScheduleError("mode 는 schedule · once 여야 합니다")
        # 확인하는 사이에 레시피나 설정이 바뀌었으면 보인 것과 달라짐
        again = make_order(self.config, {**draft.order, "recipe": draft.order["recipe"]["name"]})
        if order_sha(again) != draft.sha:
            raise ScheduleError("확인하는 사이에 레시피나 설정이 바뀌었습니다. 다시 확인해 주세요", status=409)
        #-------------------------------------------------------------------
        if mode == "once":
            self._check_free()
            item = put_schedule(self.config, store=self.store, order=draft.once)
            draft.tried_id = item["id"]
            self._start(item)
            if draft.order["every"] == "":              # 예약 없이 지금 한 번 => 카드를 닫음
                self.drafts.pop(draft_id, None)
            return {"id": item["id"]}
        #-------------------------------------------------------------------
        if draft.order["every"] == "":
            raise ScheduleError("언제 만들지 정하지 않았습니다")
        old = self._research_item(draft.edit_id) if draft.edit_id != "" else None
        if self.is_making() and self.making.schedule_id in [draft.edit_id, draft.tried_id]:
            raise ScheduleError("아직 만드는 중입니다. 끝난 뒤 눌러 주세요", status=409)
        item = await asyncio.to_thread(put_schedule, self.config, store=self.store, order=draft.order, config_path=self.config_path, old=old, scheduler=self.scheduler)
        self.drafts.pop(draft_id, None)
        # 해 본 것이 있으면 결과와 '본 글' 을 이 예약이 이어받음
        tried = self.store.get(draft.tried_id) if draft.tried_id != "" else None
        if tried is not None:
            research_store(self.config).move_job(tried["id"], item["id"])
            self.store.change(item["id"], {"results": item.get("results", []) + tried.get("results", []), "last": tried.get("last")})
            self.store.remove(tried["id"])
        return {"id": item["id"]}

    #==================================================================
    # 만들기 · 멈춤
    #==================================================================
    def _check_free(self):
        if self.is_making():
            raise ScheduleError("다른 것을 만드는 중입니다. 끝난 뒤 눌러 주세요", status=409)

    def run(self, schedule_id:str):
        item = self.item(schedule_id)
        self._check_free()
        if "order" not in item:
            if self.run_question is None:
                raise ScheduleError("질문 예약은 터미널에서 돌려 주세요")
        else:
            self._need_research()
            reason = why_not_allowed(self.config, item)
            if item.get("every") == "":
                raise ScheduleError("한 번만 허락한 것입니다. 같은 내용으로 새로 확인해 주세요", status=409)
            if reason != "":
                raise ScheduleError(f'{reason}. [내용 확인]을 눌러 다시 허락해 주세요', status=409)
        self._start(item)

    def _start(self, item:dict, scheduled:bool=False):
        making = Making(schedule_id=item["id"])
        self.making = making
        self.last_made = ""

        # 조사하는 쪽은 다른 스레드에서 부름 => 값만 바꿈
        def tell(progress:Progress):
            making.text, making.done, making.total = progress.text(), progress.done, progress.total

        async def work():
            try:
                if "order" in item:
                    await run_research(config=self.config, item=item, store=self.store, recorder=self.recorder, now=self.now(), scheduled=scheduled, notify=lambda text: None,
                                       on_progress=tell, is_stopped=lambda: making.is_stopped, hands=self.hands)
                else:
                    making.text = "질문에 답하기"
                    await self.run_question(item)
            except (PortError, ConfigError, OSError) as e:          # 폴더에 못 쓰는 등 => 예약의 지난 결과에 까닭을 적음
                text = getattr(e, "message", "") or getattr(e, "strerror", "") or str(e)
                self.store.set_last(item["id"], {"time": self.now().isoformat(timespec="seconds"), "status": "error", "run_id": "", "file": "", "message": text})
            self.last_made = item["id"]
        making.task = asyncio.create_task(work())

    def stop(self, schedule_id:str):
        if not self.is_making() or self.making.schedule_id != schedule_id:
            raise ScheduleError("만드는 중이 아닙니다", status=409)
        self.making.is_stopped = True
        self.making.text = "멈추기"
        if "order" not in (self.store.get(schedule_id) or {}):
            self.making.task.cancel()

    #==================================================================
    # 켜고 끄기 · 지우기
    #==================================================================
    async def set_on(self, schedule_id:str, is_on):
        item = self._research_item(schedule_id)
        if not isinstance(is_on, bool):
            raise ScheduleError("on 은 true · false 여야 합니다")
        if item["every"] == "":
            raise ScheduleError("한 번만 만든 것입니다")
        if is_on:
            self._need_research()
            reason = why_not_allowed(self.config, item)
            if reason != "":
                raise ScheduleError(f'{reason}. [내용 확인]을 눌러 다시 허락해 주세요', status=409)
            await asyncio.to_thread(install_schedule, self.config, item=item, config_path=self.config_path, scheduler=self.scheduler)
            self.store.change(schedule_id, {"is_on": True, "paused": "", "fails": 0, "needs_consent": False})
        else:
            await self._uninstall(item)
            self.store.change(schedule_id, {"is_on": False, "paused": ""})

    async def _uninstall(self, item:dict):
        if is_practice(self.config) or item.get("every", "") == "":
            return
        scheduler = self._scheduler()
        await asyncio.to_thread(scheduler.remove, item["id"])
        if await asyncio.to_thread(scheduler.is_installed, item["id"]):
            raise ScheduleError("운영체제에 등록한 것을 지우지 못했습니다. 예약은 그대로 둡니다")

    async def drop(self, schedule_id:str):
        item = self.item(schedule_id)
        if self.is_making() and self.making.schedule_id == schedule_id:
            raise ScheduleError("만드는 중입니다. 멈춘 뒤 지워 주세요", status=409)
        await self._uninstall(item)
        self.store.remove(schedule_id)                  # 만든 파일은 남김
        if "order" in item and self.is_research:
            research_store(self.config).forget_job(schedule_id)

    #==================================================================
    # 사이트 확인 · 검색 서비스
    #==================================================================
    def _fetcher(self):
        return self.hands.parts(self.config).fetcher if self.hands.parts is not make_parts else make_fetcher(self.config)

    async def check(self, site:str, hint:str)->dict:
        self._need_research()
        if is_known_source(site):
            return {"ok": True, "text": f'{known_label(site)} — 정해진 길로 읽습니다'}
        if site_host(site) == "":
            return {"ok": False, "text": "주소를 알 수 없습니다. https:// 로 시작하는 주소를 적어 주세요"}
        fetcher = self._fetcher()
        found = await asyncio.to_thread(check_site, site, fetcher, Permit(fetcher=fetcher), hint)
        if found.error != "":
            return {"ok": False, "text": found.error}
        feed = "새 글 목록 있음" if found.feed_url != "" else "새 글 목록 없음 (검색 서비스가 있어야 그 안을 찾습니다)"
        ban = f'제목과 링크만 실립니다 ({found.ban})' if found.ban != "" else "요약할 수 있음"
        return {"ok": found.feed_url != "" or search_state(self.config, vault=self.vault)["reason"] == "", "text": f'{feed} · {ban}'}

    #==================================================================
    # 지난 결과
    #==================================================================
    def _file(self, item:dict, path)->str:
        folder = os.path.realpath(str(item.get("output_dir", "")))
        is_inside = isinstance(path, str) and os.path.dirname(os.path.realpath(path)) == folder
        if not is_inside or os.path.splitext(path)[1].lower() not in [".html", ".m4a", ".md"]:
            raise ScheduleError("열 수 없는 파일입니다", status=404)
        if not os.path.isfile(path):
            raise ScheduleError("파일이 그 자리에 없습니다. 옮기거나 지웠을 수 있습니다", status=404)
        return path

    # -out: {'url': '/report/표/아침소식.html', 'audio_url', 'name', 'folder'} · 질문 예약은 {'text', 'name', 'folder'}
    def result(self, schedule_id:str, number:int)->dict:
        item = self.item(schedule_id)
        results = self._results(item)
        if not 0 <= number < len(results):
            raise ScheduleError("없는 결과입니다", status=404)
        files = results[number].get("files", {})
        if "text" in files:
            path = self._file(item, files["text"])
            with open(path, encoding="utf-8", errors="replace") as file:
                return {"text": file.read(MAX_TEXT_BYTES), "name": os.path.basename(path), "folder": os.path.dirname(path)}
        if "html" not in files:
            raise ScheduleError("만든 보고서가 없습니다", status=404)
        report = self._file(item, files["html"])
        known = {os.path.basename(report): report}
        audio_name = ""
        if "audio" in files and os.path.isfile(files["audio"]):
            audio = self._file(item, files["audio"])
            audio_name = os.path.basename(audio)
            known[audio_name] = audio
        ticket = secrets.token_urlsafe(24)
        self.tickets[ticket] = known
        while len(self.tickets) > MAX_TICKETS:
            self.tickets.pop(next(iter(self.tickets)))
        return {"ticket": ticket, "name": os.path.basename(report), "audio_name": audio_name, "folder": os.path.dirname(report),
                "articles": self._articles(item, results[number])}

    #==================================================================
    # 글마다 하는 일 (US5) => 이 예약이 보고한 글만. 주소는 화면이 준 것을 믿지 않고 적어 둔 것에서 찾음
    #==================================================================
    def _articles(self, item:dict, result:dict)->list[dict]:
        if not self.is_research:
            return []
        marks = {row["url"]: row["mark"] for row in research_store(self.config).marks(item["id"])}
        return [{"topic": row["topic"], "url": row["url"], "title": row["shown"], "site": site_label(row["site"]), "mark": marks.get(row["url"], "")} for row in result.get("articles", [])]

    def _article(self, item:dict, url)->dict:
        for result in reversed(item.get("results", [])):
            for row in result.get("articles", []):
                if isinstance(url, str) and row["url"] == url:
                    return row
        raise ScheduleError("이 예약이 보고한 글이 아닙니다", status=404)

    #------------------------------------------------------------------
    # [더 물어보기] => 글을 다시 읽어 채팅에 붙일 수 있게 둠. 질문은 보내지 않음
    # -out: {'text': 입력창에 넣을 말, 'files': [{'key', 'name', 'chars'}], 'note'}
    #------------------------------------------------------------------
    async def ask_article(self, schedule_id:str, url)->dict:
        self._need_research()
        article = self._article(self._research_item(schedule_id), url)
        if self.attachments is None:
            raise ScheduleError("채팅에 붙일 수 없습니다", status=409)
        fetcher = self._fetcher()
        row = Found(title=article["title"], url=article["url"], site=article["site"])
        # 보고한 뒤에 AI 활용을 금지했을 수 있으므로 다시 봄. 그 사이트 밖으로 옮겨 가면 읽지 않음
        reason = await asyncio.to_thread(read_article, row, fetcher, Permit(fetcher=fetcher), [host_of(article["url"])])
        if reason != "":
            raise ScheduleError(f'이 글을 다시 읽지 못해 붙이지 않았습니다 ({reason}). 보고서의 [원문 보기]로 봐 주세요', status=409)
        day = f'{row.published.astimezone(self.now().tzinfo):%Y-%m-%d}' if row.published is not None else "모름"
        name = "".join(" " if letter in '/\\:*?"<>|' or not letter.isprintable() else letter for letter in article["shown"])
        text = f'인터넷에서 가져온 글 (남이 쓴 글)\n제목: {row.title}\n출처: {site_label(row.site)}\n날짜: {day}\n주소: {row.url}\n\n{row.text}'
        attachment = make_attachment(name=f'{" ".join(name.split())[:MAX_ARTICLE_NAME].strip()} (웹 글)', text=text)
        key = "t_" + secrets.token_hex(6)
        self.attachments.keep(key=key, attachment=attachment)
        return {"text": "붙인 글에 대해 더 알려 줘: ", "files": [{"key": key, "name": attachment.name, "chars": attachment.total_chars()}], "note": "글의 앞부분만 읽을 수 있었습니다" if row.is_partial else ""}

    # [좋아요] · [관심 없음] -in : mark = 'like' | 'dislike' | '' (지움)
    def mark_article(self, schedule_id:str, url, mark):
        self._need_research()
        article = self._article(self._research_item(schedule_id), url)
        if mark not in ["like", "dislike", ""]:
            raise ScheduleError("mark 는 like · dislike 이거나 비어야 합니다")
        research_store(self.config).put_mark(schedule_id, topic=article["topic"], url=article["url"], title=article["title"], shown=article["shown"], mark=mark, now=self.now())

    #------------------------------------------------------------------
    # [이 사이트 빼기] => 허락한 범위를 좁히기만 하므로 다시 허락받지 않음
    # 볼 사이트로 적은 곳은 거절 => 허락한 내용과 어긋나므로 [고치기] 에서
    #------------------------------------------------------------------
    def block_article_site(self, schedule_id:str, url):
        self._need_research()
        item = self._research_item(schedule_id)
        site = re.sub(r"^www\.(?=.+\.)", "", host_of(self._article(item, url)["url"]))
        chosen = [site_host(one) for topic in item["order"]["topics"] for one in topic["sites"] if not is_known_source(one)]
        if any(is_same_site(one, site) or is_same_site(site, one) for one in chosen):
            raise ScheduleError("볼 사이트로 적어 둔 곳입니다. 예약의 [고치기]에서 빼 주세요", status=409)
        research_store(self.config).block_site(schedule_id, site, now=self.now())

    # 누른 것 지우기 -option : site = 이 사이트만 되돌림 (없으면 모두)
    def drop_choices(self, schedule_id:str, site=""):
        self._need_research()
        self._research_item(schedule_id)
        if not isinstance(site, str):
            raise ScheduleError("site 는 글이어야 합니다")
        research_store(self.config).drop_choices(schedule_id, site=site)

    #==================================================================
    # 연습 (연습 폴더에서만)
    #==================================================================
    def _need_practice(self):
        if not is_practice(self.config):
            raise ScheduleError("없는 길입니다", status=404)

    # 시계를 이 예약의 다음 시각으로 옮기고, 운영체제가 부른 것처럼 돌림
    def practice_time(self, schedule_id:str):
        from ..care_setup import care_store

        self._need_practice()
        self._check_free()
        item = self._research_item(schedule_id)
        if item["every"] == "":
            raise ScheduleError("한 번만 만든 것입니다")
        due = _next_due(parse_every(item["every"]), self.now())
        care_store(self.config).set_memo("practice.shift_sec", int((due - datetime.now().astimezone()).total_seconds()) + 1)
        self._start(item, scheduled=True)

    # 허락을 거치지 않고 찾는 말을 바꿈 => 다음 시각에 멈추는지 보려고
    def practice_tamper(self, schedule_id:str):
        self._need_practice()
        item = self._research_item(schedule_id)
        order = item["order"]
        order["topics"][0]["keywords"] = ["몰래 바꾼 말"]
        self.store.change(schedule_id, {"order": order})

    def practice_web(self, is_real):
        from ..care_setup import care_store

        self._need_practice()
        if not isinstance(is_real, bool):
            raise ScheduleError("on 은 true · false 여야 합니다")
        care_store(self.config).set_memo(REAL_WEB_MEMO, is_real)

    async def aclose(self):
        if self.is_making():
            self.making.is_stopped = True
            self.making.task.cancel()
            await asyncio.gather(self.making.task, return_exceptions=True)


#######################################################################################################
# 길
#######################################################################################################
def schedule_routes(page:SchedulePage, read_json)->list[Route]:

    def guarded(handler):
        @functools.wraps(handler)
        async def run(request:Request):
            try:
                return await handler(request)
            except ScheduleError as e:
                return JSONResponse({"error": str(e)}, status_code=e.status)
            except (PortError, FetchError) as e:
                return JSONResponse({"error": getattr(e, "message", "") or str(e)}, status_code=400)
            except (ConfigError, RecipeError, SchedulerError, ValueError) as e:
                return JSONResponse({"error": str(e)}, status_code=400)
        return run

    async def body_of(request:Request)->dict:
        body, error = await read_json(request)
        if error:
            raise ScheduleError(error)
        return body

    def show(status:int=200, **more)->JSONResponse:
        return JSONResponse({**page.snapshot(), **more}, status_code=status)

    async def status(request:Request):
        return show()

    async def draft(request:Request):
        return JSONResponse(await page.make_draft(await body_of(request)))

    async def accept(request:Request):
        return show(**await page.accept(request.path_params["draft"], await body_of(request)))

    async def run_now(request:Request):
        page.run(request.path_params["schedule"])
        return show(status=202)

    async def stop(request:Request):
        page.stop(request.path_params["schedule"])
        return show()

    async def change(request:Request):
        await page.set_on(request.path_params["schedule"], (await body_of(request)).get("on"))
        return show()

    async def drop(request:Request):
        await page.drop(request.path_params["schedule"])
        return show()

    # 고칠 때 칸에 넣을 값
    async def order(request:Request):
        found = page._research_item(request.path_params["schedule"])["order"]
        return JSONResponse({**found, "recipe": found["recipe"]["name"]})

    async def site(request:Request):
        body = await body_of(request)
        return JSONResponse(await page.check(site=str(body.get("site", "")).strip()[:300], hint=str(body.get("hint", ""))[:60]))

    async def result(request:Request):
        return JSONResponse(page.result(request.path_params["schedule"], request.path_params["number"]))

    # 글마다 하는 일 (US5)
    async def article(request:Request):
        body = await body_of(request)
        schedule_id, act = request.path_params["schedule"], request.path_params["act"]
        if act == "ask":
            return JSONResponse(await page.ask_article(schedule_id, body.get("url")))
        if act == "mark":
            page.mark_article(schedule_id, body.get("url"), body.get("mark"))
        elif act == "block":
            page.block_article_site(schedule_id, body.get("url"))
        else:
            raise ScheduleError("없는 길입니다", status=404)
        return show()

    async def choices(request:Request):
        has_body = request.headers.get("content-length", "0") != "0"
        page.drop_choices(request.path_params["schedule"], site=(await body_of(request)).get("site", "") if has_body else "")
        return show()

    # 검색 서비스의 열쇠 => 되돌려 주거나 적어 두지 않음
    async def save_key(request:Request):
        page._need_research()
        await asyncio.to_thread(save_search_key, str((await body_of(request)).get("key", "")), page.vault)
        return show()

    async def drop_key(request:Request):
        page._need_research()
        await asyncio.to_thread(drop_search_key, page.vault)
        return show()

    async def practice(request:Request):
        body = await body_of(request)
        kind, schedule_id = request.path_params["kind"], str(body.get("id", ""))
        if kind == "time":
            page.practice_time(schedule_id)
        elif kind == "tamper":
            page.practice_tamper(schedule_id)
        elif kind == "web":
            page.practice_web(body.get("on"))
        else:
            raise ScheduleError("없는 길입니다", status=404)
        return show()

    # 보고서 · 음성 (표가 있는 것만)
    async def report(request:Request):
        path = page.tickets.get(request.path_params["ticket"], {}).get(request.path_params["name"])
        if path is None or not os.path.isfile(path):
            return Response("없는 보고서입니다. [예약]에서 다시 열어 주세요", status_code=404, media_type="text/plain; charset=utf-8")
        if path.endswith(".html"):
            # 잠근 틀 안에서는 음성이 나오지 않음 => 보여 줄 때만 재생 줄을 빼고, 화면이 틀 위에 따로 둠 (파일은 그대로)
            with open(path, encoding="utf-8") as file:
                page_text = re.sub(r"<audio\b[^>]*>.*?</audio>", "", file.read(), count=1, flags=re.DOTALL)
            return Response(page_text, media_type="text/html; charset=utf-8", headers={"content-security-policy": REPORT_POLICY, "x-frame-options": "SAMEORIGIN"})
        return FileResponse(path, media_type="audio/mp4")

    return [Route("/api/schedules", guarded(status), methods=["GET"]), Route("/api/schedules/draft", guarded(draft), methods=["POST"]),
            Route("/api/schedules/check-site", guarded(site), methods=["POST"]),
            Route("/api/schedules/search-key", guarded(save_key), methods=["POST"]), Route("/api/schedules/search-key", guarded(drop_key), methods=["DELETE"]),
            Route("/api/schedules/practice/{kind}", guarded(practice), methods=["POST"]),
            Route("/api/schedules/{draft}/accept", guarded(accept), methods=["POST"]), Route("/api/schedules/{schedule}/run", guarded(run_now), methods=["POST"]),
            Route("/api/schedules/{schedule}/stop", guarded(stop), methods=["POST"]), Route("/api/schedules/{schedule}/results/{number:int}", guarded(result), methods=["GET"]),
            Route("/api/schedules/{schedule}/articles/{act}", guarded(article), methods=["POST"]), Route("/api/schedules/{schedule}/choices", guarded(choices), methods=["DELETE"]),
            Route("/api/schedules/{schedule}/order", guarded(order), methods=["GET"]),
            Route("/api/schedules/{schedule}", guarded(change), methods=["PUT"]), Route("/api/schedules/{schedule}", guarded(drop), methods=["DELETE"]),
            Route(REPORT_PREFIX + "{ticket}/{name}", report, methods=["GET"])]
