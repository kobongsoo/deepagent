#----------------------------------------------------------------------
# 웹 화면 [알림] 탭 (DA-050 US6) — 카드 보기 · 단추 · 지금 살펴보기 · 메일 연결 · 설정
# - 탭은 [care].enabled 일 때만 보인다. 실제로 살피는 것은 탭 안의 켜기(또는 deepagent care on)로 따로 켠다
# - 웹에서 바꾼 설정은 챙김 파일에만 적는다. config.toml 은 고치지 않고, 관리자가 잠근 값은 바꾸지 못한다
# - 화면에는 카드에 적힌 것만 준다. 메일 본문 · 열쇠는 어느 길로도 나가지 않는다
#--------------------------------------------------------------------------------
# 호출 예시
# desk = CareDesk(config=config, recorder=recorder, config_path='')
# routes += care_routes(desk=desk, read_json=_read_json)
#--------------------------------------------------------------------------------
import asyncio
import functools
import time
import webbrowser
from datetime import datetime, timedelta

from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

from da_care import next_clock, parse_clock, show_alert
from da_core import ConfigError, PortError
from da_mail import REVOKE_PAGE

from ..care_cli import turn_off, turn_on
from ..care_setup import (COMPANY_BOX, CONNECTED_MEMOS, EDITABLE_KEYS, MAIL_BOX, care_now, care_settings, care_store, effective_settings, is_company_allowed, is_practice,
                           locked_keys, make_judge, make_login, save_settings)
from ..care_tick import TickReport, due_text, mark_chat_busy, run_tick
from ..mail_cli import connect_company, connect_mail, disconnect_company, disconnect_mail
from ..policy import locked_mark
from ..schedule import SchedulerError
from ..schedule.timing import MINUTE_STEPS
from .practice import practice_routes, practice_state
from ..research_run import RESEARCH_SOURCE             # [bong][2027-01-02] DA-051
from ..care_repeat import answer_repeat, note_done
from ..care_work import note_answer, stop_rule          # [bong][2027-01-02] 하던 일 카드 (DA-052)
from ..worklog_setup import WORK_SOURCE, close_work, work_store
from .worklog import work_routes
from ..remind import REMIND_SOURCE                    # [bong][2027-01-02] 미리 알림 (DA-052 US7)
from ..care_week import is_week_key, week_day                # [bong][2027-01-02] 한 주 모음 (DA-052 US5)
from .remind import pick_moment, remind_routes
from da_worklog import RULE_LABELS

__all__ = ["CareDesk", "CareRequestError", "care_routes"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
SHOWN = ["id", "title", "sender", "summary", "reason", "level", "state", "place", "tags", "link", "actions"]        # 화면에 주는 칸 (메일 번호 · 주소는 뺌)
PRESS_NAMES = ["open", "draft", "later", "done", "mute", "always", "back", "not"]            # [bong][2027-01-02] not = 하던 일 카드의 [아니에요] (DA-052)
KIND_LABELS = {"reply": "답할 일 알림", "info": "참고 소식"}


# 할 수 없는 부탁 -option : status = HTTP 상태
class CareRequestError(Exception):
    def __init__(self, text:str, status:int=400):
        super().__init__(text)
        self.status = status


class CareDesk:

    # -in : config_path = --config 로 준 파일 ('' = 기본) => 스케줄러에 등록할 때 씀
    # -option : scheduler · login · company_login · alert · tick = 시험에서 바꿔 넣음
    def __init__(self, config:dict, recorder, config_path:str="", scheduler=None, login=None, company_login=None, alert=show_alert, tick=run_tick):
        self.config = config
        self.recorder = recorder
        self.config_path = config_path
        self.scheduler = scheduler
        self.login = login
        self.company_login = company_login                  # [bong][2027-01-02] 회사 메일 (US4)
        self.is_company_busy = False
        self.alert = alert
        self.run_tick = tick
        self.is_enabled = care_settings(config)["care"]["enabled"]
        self.store = care_store(config) if self.is_enabled else None          # 꺼져 있으면 파일도 만들지 않음 (FR-023)
        self.tick_task:asyncio.Task | None = None
        self.tick_started = 0.0
        self.tick_text = ""                                 # 마지막 살피기의 결과 한 줄
        self.login_task:asyncio.Task | None = None
        self.login_text = ""
        self.active_login = None
        self.work = None                                    # [bong][2027-01-02] WorkPage — [한 일] 칸 (DA-052). 꺼져 있으면 None

    def _check(self):
        if not self.is_enabled:
            raise CareRequestError("알림 살피기가 꺼져 있습니다", status=404)      # [bong][2027-01-02] 탭 이름을 [알림] 으로

    def now(self)->datetime:
        return care_now(self.config, self.store)

    def is_ticking(self)->bool:
        return self.tick_task is not None and not self.tick_task.done()

    def is_connecting(self)->bool:
        return self.login_task is not None and not self.login_task.done()

    #------------------------------------------------------------------
    # 화면에 보일 것 모두 -out: {'enabled': False} 또는 카드 · 상태 · 설정
    #------------------------------------------------------------------
    def snapshot(self)->dict:
        if not self.is_enabled:
            return {"enabled": False}
        settings = effective_settings(config=self.config, store=self.store)
        today = self.now().date()
        cards:list = []
        for card in self.store.cards():
            row = {name: card[name] for name in SHOWN}
            row["due_text"] = due_text(due=card["due"], today=today)
            row["until_text"] = "" if card["until"] == "" else f'{datetime.fromisoformat(card["until"]):%m-%d %H:%M}'
            row["time_text"] = f'{datetime.fromisoformat(card["updated"]):%m-%d %H:%M}'
            row["is_late"] = card["due"] != "" and card["due"] <= today.isoformat()
            row["can_mute"] = card["level"] != "notice" and card["source"] != REMIND_SOURCE
            row["can_always"] = card["sender_key"] != "" and card["level"] != "notice" and not self.store.is_muted(card["source"], "always", card["sender_key"])
            row["due"] = card["due"]
            row["source"] = card["source"]                  # [bong][2027-01-02] 단추가 자료마다 다름 (DA-052)
            row["work_id"] = int(card["ref"]) if card["source"] == WORK_SOURCE and card["key"].startswith("work:") else None
            row["repeat_id"] = int(card["ref"]) if card["source"] == WORK_SOURCE and card["key"].startswith(("repeat:", "remind:")) else None          # [bong][2027-01-02] 되풀이하는 일 (DA-052 US3)
            # [bong][2027-01-02] 한 주 모음 => 장부에서 지금 다시 셈 (DA-052 US5). 장부를 껐으면 제목만
            row["week"] = None
            if card["source"] == WORK_SOURCE and is_week_key(card["key"]) and self.work is not None:
                row["week"] = self.work.week(week_day(card["key"]))
                row["title"] = row["week"]["title"]
            row["is_remind"] = card["source"] == WORK_SOURCE and card["key"].startswith("remind:")
            row["can_always"] = row["can_always"] and card["source"] not in [WORK_SOURCE, RESEARCH_SOURCE]
            row["report_id"] = card["ref"] if card["source"] == RESEARCH_SOURCE else ""         # [bong][2027-01-02] 예약 번호 (DA-051)
            cards.append(row)
        # 답할 일 먼저, 그 안에서 기한이 가까운 것부터 (정렬은 앞의 차례를 지킴)
        cards.sort(key=lambda row: ({"notice": 0, "reply": 1, "info": 2}[row["level"]], row["due"] or "9999-12-31"))
        last = self.store.memo("last_tick") or {}
        practice = practice_state(config=self.config, store=self.store) if is_practice(self.config) else None
        return {"enabled": True, "has_work": self.work is not None, "is_work_on": self.work is not None and self.work.is_on(), "is_on": self.store.memo("on", False), "cards": cards, "new_count": sum(row["state"] == "new" for row in cards),
                "last_tick": str(last.get("at", ""))[:16].replace("T", " "), "tick_text": self.tick_text, "is_ticking": self.is_ticking(),
                "tick_sec": round(time.monotonic() - self.tick_started, 1) if self.is_ticking() else 0, "mail": self._mail_state(settings), "company": self._company_state(settings),
                "settings": {full_key: settings[full_key.split(".")[0]][full_key.split(".")[1]] for full_key in EDITABLE_KEYS},
                "locked": locked_keys(self.config), "steps": MINUTE_STEPS,
                "mutes": [{"id": mute["id"], "label": mute["label"], "is_always": mute["kind"] == "always"} for mute in self.store.mutes()], "practice": practice}

    # 메일 연결 상태 => 열쇠 보관함은 열지 않고 적어 둔 것으로 (화면을 열 때마다 보관함을 건드리지 않게)
    def _mail_state(self, settings:dict)->dict:
        state = "off"
        if settings["mail"]["enabled"]:
            state = "connected" if self.store.memo(CONNECTED_MEMOS[MAIL_BOX], False) else "none"
            if self.store.memo("mail.login_lost", False):
                state = "lost"
            if is_practice(self.config):
                state = "practice"
            if self.is_connecting():
                state = "connecting"
        return {"state": state, "text": self.login_text, "has_client": settings["mail"]["client_file"] != ""}

    # [bong][2027-01-02] 회사 메일 연결 상태 => 주소는 주지 않음 (보관함을 열지 않으므로 알지도 못함)
    def _company_state(self, settings:dict)->dict:
        mail = settings["mail"]
        if not mail["enabled"] or not is_company_allowed(self.config):
            return {"state": "off"}
        state = "connected" if self.store.memo(CONNECTED_MEMOS[COMPANY_BOX], False) else "none"
        if self.store.memo(f'{COMPANY_BOX}.login_lost', False):
            state = "lost"
        is_locked = any(locked_mark(config=self.config, full_key=name) != "" for name in ["mail.imap_host", "mail.imap_port"])
        return {"state": state, "host": mail["imap_host"], "port": mail["imap_port"], "is_locked": is_locked}

    #==================================================================
    # 살피기
    #==================================================================
    def start_tick(self):
        self._check()
        if self.is_ticking():
            raise CareRequestError("이미 살펴보는 중입니다", status=409)
        self.tick_started = time.monotonic()
        self.tick_text = ""
        self.tick_task = asyncio.create_task(self._tick())

    async def _tick(self):
        try:
            report:TickReport = await asyncio.to_thread(self.run_tick, config=self.config, alert=self.alert, recorder=self.recorder)
            self.tick_text = report.text()
        except (ConfigError, PortError) as e:
            self.tick_text = getattr(e, "message", "") or str(e)
        except Exception as e:                              # 까닭에 메일 글이 섞이지 않게 종류만
            self.tick_text = f'살펴보지 못했습니다 ({type(e).__name__})'

    # 채팅 중이라는 표시 (웹 대화가 부름)
    def mark_chat(self, is_busy:bool):
        if self.is_enabled:
            mark_chat_busy(store=self.store, is_busy=is_busy)

    # 카드 번호 → 메일을 여는 주소 (답장 초안 아래의 [메일 열기])
    def mail_link(self, card_id)->str:
        card = self.store.card(card_id) if self.is_enabled and isinstance(card_id, int) else None
        return card["link"] if card is not None else ""

    #==================================================================
    # 카드의 단추 -in : name = PRESS_NAMES, body = 더 고른 것
    #==================================================================
    def press(self, card_id:int, name:str, body:dict):
        self._check()
        if name not in PRESS_NAMES:
            raise CareRequestError("없는 단추입니다", status=404)
        card = self.store.card(card_id)
        if card is None:
            raise CareRequestError("없는 카드입니다", status=404)
        now = self.now()
        if name == "later":
            if body.get("until") not in ["hour", "morning", "pick"]:
                raise CareRequestError("until 은 hour · morning · pick 이어야 합니다")
            digest_at = parse_clock(effective_settings(config=self.config, store=self.store)["care"]["digest_at"])
            is_picked = body["until"] == "pick"             # [bong][2027-01-02] 직접 고른 시각 (DA-052 US7 6번)
            until = now + timedelta(hours=1) if body["until"] == "hour" else next_clock(now=now, clock=digest_at)
            if is_picked:
                day, _, clock = str(body.get("at", "")).partition("T")
                until = pick_moment(day=day, clock=clock[:5], now=now)
            self.store.set_state(card_id=card_id, state="later", until=until, is_promised=is_picked)
        if name == "done":
            self.store.set_state(card_id=card_id, state="done")
        if name == "not" and card["source"] != WORK_SOURCE:
            raise CareRequestError("이 카드에는 없는 단추입니다")
        if card["source"] == WORK_SOURCE:                   # [bong][2027-01-02] DA-052
            self._press_work(card=card, name=name, now=now)
        if name == "back":
            self.store.set_state(card_id=card_id, state="seen")
        if name in ["open", "draft"] and card["state"] == "new":
            self.store.set_state(card_id=card_id, state="seen")
        if name == "mute":
            self._mute(card=card, kind=body.get("kind"), now=now)
        if name == "always":
            if card["sender_key"] == "" or card["level"] == "notice":
                raise CareRequestError("보낸 사람을 알 수 없어 정할 수 없습니다")
            self.store.add_mute(source=card["source"], kind="always", value=card["sender_key"], label=f'{card["sender"]} 이(가) 보낸 메일', now=now)
        self.store.mark_pressed(card_id=card_id, now=now)
        self.recorder.write_care(event="press", button=name, is_practice=is_practice(self.config))

    # [bong][2027-01-02] 하던 일 카드 => 끝났어요 · 아니에요는 장부에도 적고, 이어서 세 번 싫다고 하면 그 종류를 멈춤 (DA-052 FR-024)
    def _press_work(self, card:dict, name:str, now:datetime):
        is_work = card["key"].startswith("work:")
        if name in ["done", "not"] and is_work:
            close_work(config=self.config, work_id=int(card["ref"]), now=now)
            self.store.set_state(card_id=card["id"], state="done")
        if is_work and name in ["done", "not", "later", "draft", "open"]:
            note_answer(cards=self.store, rule=card["sender_key"], is_wanted=name != "not", now=now)
        # [bong][2027-01-02] 되풀이하는 일 => 미룬 것은 쓸모 있었던 것. 아니에요는 다시 권하지 않게 장부에도 적음 (US3)
        ledger = self.work.store if self.work is not None else work_store(self.config)
        if card["key"].startswith("remind:") and name == "done":
            note_done(store=ledger, repeat_id=int(card["ref"]), now=now)
        if card["key"].startswith("repeat:"):
            if name == "later":
                note_answer(cards=self.store, rule="repeat", is_wanted=True, now=now)
            if name in ["done", "not"]:
                answer_repeat(store=ledger, cards=self.store, repeat_id=int(card["ref"]), answer="no", now=now)

    # 그만 => 같은 기준의 열린 카드도 함께 닫음
    def _mute(self, card:dict, kind, now:datetime):
        if kind not in ["person", "kind"] or card["level"] == "notice" or card["source"] == REMIND_SOURCE:
            raise CareRequestError("그만할 기준은 person · kind 여야 합니다")
        if card["source"] == WORK_SOURCE:                   # [bong][2027-01-02] 하던 일은 종류(규칙)로만 (DA-052)
            if kind != "kind" or card["sender_key"] not in RULE_LABELS:
                raise CareRequestError("하던 일은 종류로만 그만할 수 있습니다")
            stop_rule(cards=self.store, rule=card["sender_key"], now=now)
            return
        if card["source"] == RESEARCH_SOURCE:               # [bong][2027-01-02] 조사 보고도 종류로만 (DA-051)
            if kind != "kind":
                raise CareRequestError("조사 보고는 종류로만 그만할 수 있습니다")
            self.store.add_mute(source=card["source"], kind="kind", value=card["level"], label="조사 보고 알림", now=now)
            self.store.set_state(card_id=card["id"], state="muted")
            return
        value, label = (card["sender_key"], f'{card["sender"]} 이(가) 보낸 메일') if kind == "person" else (card["level"], KIND_LABELS[card["level"]])
        if value == "":
            raise CareRequestError("보낸 사람을 알 수 없어 그만할 수 없습니다")
        self.store.add_mute(source=card["source"], kind=kind, value=value, label=label, now=now)
        for other in self.store.cards():
            is_same = other["sender_key"] == value if kind == "person" else other["level"] == value
            if other["source"] == card["source"] and is_same and other["level"] != "notice":
                self.store.set_state(card_id=other["id"], state="muted")

    #==================================================================
    # 켜기 · 설정
    #==================================================================
    async def set_power(self, is_on:bool):
        self._check()
        if "care.enabled" in locked_keys(self.config) and not is_on:
            raise CareRequestError("관리자 정책으로 켜져 있어 끌 수 없습니다", status=403)
        if is_on:
            await asyncio.to_thread(turn_on, config=self.config, config_path=self.config_path, scheduler=self.scheduler)
        else:
            await asyncio.to_thread(turn_off, config=self.config, scheduler=self.scheduler)

    async def change_settings(self, values:dict):
        self._check()
        before = effective_settings(config=self.config, store=self.store)["care"]["every_min"]
        save_settings(config=self.config, store=self.store, values=values)
        after = effective_settings(config=self.config, store=self.store)["care"]["every_min"]
        if before != after and self.store.memo("on", False):                 # 새 간격으로 다시 등록 (보던 자리는 그대로)
            await asyncio.to_thread(turn_on, config=self.config, config_path=self.config_path, scheduler=self.scheduler, is_restart=False)

    #==================================================================
    # 메일 연결
    #==================================================================
    def start_connect(self):
        self._check()
        if is_practice(self.config):
            raise CareRequestError("연습 화면에서는 진짜 메일함에 연결하지 않습니다", status=403)
        if self.is_connecting():
            raise CareRequestError("이미 연결하는 중입니다. 브라우저 창을 확인해 주세요", status=409)
        make_judge(self.config)
        self.login_text = ""
        self.active_login = self.login if self.login is not None else make_login(self.config)
        self.login_task = asyncio.create_task(self._connect())

    async def _connect(self):
        try:
            await asyncio.to_thread(connect_mail, config=self.config, open_browser=webbrowser.open, login=self.active_login)
            self.login_text = "연결했습니다. 지금부터 온 메일만 살핍니다"
        except (ConfigError, PortError) as e:
            self.login_text = getattr(e, "message", "") or str(e)
        except Exception as e:
            self.login_text = f'연결하지 못했습니다 ({type(e).__name__})'

    def cancel_connect(self):
        if self.active_login is not None:
            self.active_login.cancel()

    async def disconnect(self):
        self._check()
        if is_practice(self.config):
            raise CareRequestError("연습 화면에는 끊을 연결이 없습니다", status=403)
        is_revoked = await asyncio.to_thread(disconnect_mail, config=self.config, login=self.login)
        self.login_text = "연결을 끊고 이 컴퓨터의 열쇠를 지웠습니다"
        if not is_revoked:
            self.login_text += f'. 구글 쪽 권한은 직접 지워 주세요: {REVOKE_PAGE}'

    #------------------------------------------------------------------
    # [bong][2027-01-02] 회사 메일 연결 (US4) -in : body = {'user', 'password', 'host', 'port'}
    # => 비밀번호는 보관함으로만 넘김. 되돌리는 글 · 기록 · 상태에 담지 않음
    #------------------------------------------------------------------
    async def connect_company(self, body:dict):
        self._check()
        if is_practice(self.config):
            raise CareRequestError("연습 화면에서는 진짜 메일함에 연결하지 않습니다", status=403)
        words = [body.get(name, "") for name in ["user", "password", "host"]]
        port = body.get("port", 0)
        is_right = all(isinstance(word, str) and len(word) <= 300 for word in words) and isinstance(port, int) and not isinstance(port, bool) and 0 <= port <= 65535
        if not is_right:
            raise CareRequestError("서버 주소 · 포트 · 메일 주소 · 비밀번호를 확인해 주세요")
        if self.is_company_busy:
            raise CareRequestError("이미 연결하는 중입니다", status=409)
        self.is_company_busy = True
        try:
            await asyncio.to_thread(connect_company, config=self.config, user=words[0], password=words[1], host=words[2], port=port, login=self.company_login)
        finally:
            self.is_company_busy = False

    async def disconnect_company(self):
        self._check()
        if is_practice(self.config):
            raise CareRequestError("연습 화면에는 끊을 연결이 없습니다", status=403)
        await asyncio.to_thread(disconnect_company, config=self.config, login=self.company_login)

    async def aclose(self):
        self.cancel_connect()
        self.mark_chat(is_busy=False)
        running = [task for task in [self.tick_task, self.login_task] if task is not None and not task.done()]
        if len(running) > 0:                                # 보던 메일까지만 기다림
            await asyncio.wait(running, timeout=5)


#######################################################################################################
# 길
#######################################################################################################
def care_routes(desk:CareDesk, read_json)->list[Route]:

    # 오류를 화면에 보일 글로 (모든 길에 씌움)
    def guarded(handler):
        @functools.wraps(handler)
        async def run(request:Request):
            try:
                return await handler(request)
            except CareRequestError as e:
                return JSONResponse({"error": str(e)}, status_code=e.status)
            except PortError as e:
                return JSONResponse({"error": e.message}, status_code=400)
            except (ConfigError, SchedulerError, ValueError) as e:
                return JSONResponse({"error": str(e)}, status_code=400)
        return run

    async def body_of(request:Request)->dict:
        body, error = await read_json(request)
        if error:
            raise CareRequestError(error)
        return body

    async def status(request:Request):
        return JSONResponse(desk.snapshot())

    async def tick(request:Request):
        desk.start_tick()
        return JSONResponse(desk.snapshot(), status_code=202)

    async def press(request:Request):
        desk.press(card_id=request.path_params["card"], name=request.path_params["name"], body=await body_of(request))
        return JSONResponse(desk.snapshot())

    async def power(request:Request):
        body = await body_of(request)
        if not isinstance(body.get("on"), bool):
            raise CareRequestError("on 은 true · false 여야 합니다")
        await desk.set_power(body["on"])
        return JSONResponse(desk.snapshot())

    async def settings(request:Request):
        await desk.change_settings(await body_of(request))
        return JSONResponse(desk.snapshot())

    async def drop_mute(request:Request):
        desk._check()
        if not desk.store.drop_mute(request.path_params["mute"]):
            raise CareRequestError("이미 풀었습니다", status=404)
        return JSONResponse(desk.snapshot())

    async def connect(request:Request):
        desk.start_connect()
        return JSONResponse(desk.snapshot(), status_code=202)

    async def cancel(request:Request):
        desk.cancel_connect()
        return Response(status_code=204)

    async def disconnect(request:Request):
        await desk.disconnect()
        return JSONResponse(desk.snapshot())

    # [bong][2027-01-02] 회사 메일
    async def company_connect(request:Request):
        await desk.connect_company(await body_of(request))
        return JSONResponse(desk.snapshot())

    async def company_disconnect(request:Request):
        await desk.disconnect_company()
        return JSONResponse(desk.snapshot())

    routes = [
        Route("/api/care", guarded(status), methods=["GET"]),
        Route("/api/care/tick", guarded(tick), methods=["POST"]),
        Route("/api/care/power", guarded(power), methods=["POST"]),
        Route("/api/care/settings", guarded(settings), methods=["PUT"]),
        Route("/api/care/mutes/{mute:int}", guarded(drop_mute), methods=["DELETE"]),
        Route("/api/care/cards/{card:int}/{name}", guarded(press), methods=["POST"]),
        Route("/api/mail/connect", guarded(connect), methods=["POST"]),
        Route("/api/mail/cancel", guarded(cancel), methods=["POST"]),
        Route("/api/mail/disconnect", guarded(disconnect), methods=["POST"]),
        Route("/api/mail/company/connect", guarded(company_connect), methods=["POST"]),
        Route("/api/mail/company/disconnect", guarded(company_disconnect), methods=["POST"]),
    ]
    if desk.is_enabled:                                     # [bong][2027-01-02] 미리 알림 => 장부가 꺼져 있어도 (DA-052 US7)
        routes += remind_routes(desk=desk, guarded=guarded, body_of=body_of)
    if desk.is_enabled and desk.work is not None:           # [bong][2027-01-02] 한 일 (DA-052) => 설정에서 켰을 때만
        routes += work_routes(page=desk.work, guarded=guarded, body_of=body_of)
    if desk.is_enabled and is_practice(desk.config):        # 연습이 아니면 길 자체가 없음 (FR-027)
        routes += practice_routes(desk=desk, guarded=guarded, body_of=body_of)
    return routes
