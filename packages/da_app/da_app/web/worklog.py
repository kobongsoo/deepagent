#----------------------------------------------------------------------
# 웹 화면 [알림] → [한 일] (DA-052 US2 · US6) — 켜기 · 보기 · 찾기 · 지우기 · 이어서 하기 · 이번 대화는 기억 안 함
# - 허락하기 전에는 아무것도 적지 않고 파일도 만들지 않는다
# - 여는 파일 · 붙이는 파일은 장부에 적힌 것만. 화면에는 파일 이름만 주고 위치는 주지 않는다
# - [이어서 하기]는 입력창에 넣을 글을 돌려줄 뿐이다. 보내는 것은 사용자가 한다 (FR-016)
#--------------------------------------------------------------------------------
# 호출 예시
# page = WorkPage(config=config, hub=hub, attachments=attachments)
# routes += work_routes(page=page, guarded=guarded, body_of=body_of)
#--------------------------------------------------------------------------------
import asyncio
import os
import subprocess
from datetime import date, datetime

from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route

from da_worklog import KINDS, left_text, open_rule, result_paths, state_text, week_sheet, week_title, work_title

from ..care_flags import is_practice
from ..care_work import note_answer
from ..worklog_cli import CONSENT_LINES
from ..worklog_setup import WORK_SOURCE, clear_work, close_work, drop_work, work_key, work_now, work_store, worklog_settings
from .recipe_desk import open_with_app
from .repeats import RepeatPage, repeat_routes
from .saved_files import OPEN_EXTENSIONS
from .uploads import UploadError

__all__ = ["WorkPage", "work_routes"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
MAX_SHOWN = 200                         # 한 번에 보이는 수
DAY_CHOICES = [1, 7, 30, 0]             # 오늘 · 일주일 · 한 달 · 모두
MAX_WORDS_CHARS = 100
CHUNK_BYTES = 1024 * 1024
MEDIA_EXTENSIONS = [".png", ".wav", ".m4a", ".mp3"]         # 만든 그림 · 음성


class WorkPage:

    # -in : hub = WebHub (이번 대화 빼기), attachments = Attachments (만든 문서 붙이기) — 없으면 그 기능만 빠짐
    # -option : config_path · scheduler = 되풀이를 예약할 때, cards = CareStore (챙김 카드도 함께 닫음), opener = 시험에서 바꿔 넣음
    def __init__(self, config:dict, hub=None, attachments=None, cards=None, opener=open_with_app, config_path:str="", scheduler=None):
        self.config, self.hub, self.attachments, self.cards, self.opener = config, hub, attachments, cards, opener
        self.settings = worklog_settings(config)
        self.store = work_store(config)
        self.repeats = RepeatPage(config=config, store=self.store, cards=cards, now_of=self.now, config_path=config_path, scheduler=scheduler)        # 되풀이하는 일 (US3)

    def is_on(self)->bool:
        return self.store.is_on()

    def now(self)->datetime:
        return work_now(self.config)

    #------------------------------------------------------------------
    # 목록 -in : days = DAY_CHOICES, state = 'open' | '', kind = KINDS | '', words = 찾을 말
    #------------------------------------------------------------------
    def snapshot(self, days:int=7, state:str="", kind:str="", words:str="")->dict:
        if days not in DAY_CHOICES or state not in ["", "open"] or kind not in [""] + KINDS or len(words) > MAX_WORDS_CHARS:
            raise ValueError("찾는 조건이 맞지 않습니다")
        consent = [line.format(days=self.settings["keep_days"]) for line in CONSENT_LINES]
        found = [work for work in self.store.find(now=self.now(), days=days, state=state, words=words) if kind in ["", work["kind"]]]
        open_count = len(self.store.find(now=self.now(), state="open"))
        return {"is_on": self.is_on(), "consent": consent, "kinds": KINDS, "total": len(found), "open_count": open_count, "works": [self._row(work) for work in found[:MAX_SHOWN]],
                "repeats": self.repeats.rows(), "is_practice": is_practice(self.config)}

    def _row(self, work:dict)->dict:
        moment = datetime.fromisoformat(work["time"])
        # 이 컴퓨터에 아직 있는 파일만 열 수 있음. 문서중앙화에 저장한 것은 이름만
        files = [{"index": index, "name": os.path.basename(path), "is_here": path in result_paths(work["files"]) and os.path.isfile(path)} for index, path in enumerate(work["files"])]
        return {"id": work["id"], "time_text": f'{moment:%m-%d}({"월화수목금토일"[moment.weekday()]}) {moment:%H:%M}', "kind": work["kind"], "title": work["request"] or work_title(work),
                "recipe": work["recipe"], "state": state_text(work), "is_open": work["is_open"], "files": files, "can_resume": self._can_resume(work), "source": {"web": "웹", "cli": "터미널"}.get(work["source"], "")}

    #------------------------------------------------------------------
    # 한 주 모음 (US5) -in : day = 보고 싶은 주의 아무 날 (None = 이번 주)
    # -out: {'title', 'made': [줄], 'left': [줄], 'nexts': [{'when', 'clock', 'name', 'is_scheduled'}], 'others': '찾기 12번 · 색인 1번'}
    #------------------------------------------------------------------
    def week(self, day:date | None=None)->dict:
        now = self.now()
        sheet = week_sheet(store=self.store, day=day or now.date(), now=now)
        nexts = [{name: one[name] for name in ["when", "clock", "name", "is_scheduled"]} for one in sheet.nexts]
        return {"title": week_title(sheet), "made": [self._row(work) for work in sheet.made], "left": [{**self._row(work), "state": left_text(work)} for work in sheet.left], "nexts": nexts,
                "others": " · ".join(f'{kind} {count}번' for kind, count in sheet.others.items())}

    def _can_resume(self, work:dict)->bool:
        return work["is_open"] and (work["request"] != "" or len(work["files"]) > 0)

    def work(self, work_id:int)->dict:
        work = self.store.get(work_id) if self.store.exists() else None
        if work is None:
            raise LookupError("없는 기록입니다. 이미 지웠을 수 있습니다")
        return work

    def clear(self):
        clear_work(self.config)
        if self.hub is not None:
            for tab in self.hub.tabs.values():
                tab.work_ids.clear()

    # 장부에 적힌 파일 하나 -out: 경로 (없어졌으면 까닭)
    def _file(self, work:dict, index)->str:
        if not isinstance(index, int) or isinstance(index, bool) or not 0 <= index < len(work["files"]):
            raise LookupError("없는 파일입니다")
        path = work["files"][index]
        if path not in result_paths(work["files"]) or not os.path.isfile(path):
            raise LookupError("파일이 그 자리에 없습니다. 옮기거나 지웠을 수 있습니다")
        return path

    async def open_file(self, work_id:int, index):
        path = self._file(work=self.work(work_id), index=index)
        if os.path.splitext(path)[1].lower() not in OPEN_EXTENSIONS + MEDIA_EXTENSIONS:
            raise ValueError("여기서 열 수 없는 형식입니다")
        try:
            await asyncio.to_thread(self.opener, path)
        except (OSError, subprocess.SubprocessError):
            raise ValueError("파일을 열지 못했습니다") from None

    #------------------------------------------------------------------
    # 이어서 하기 => 입력창에 넣을 글과, 만든 문서를 붙인 번호표
    # -out: {'text', 'files': [{'key', 'name', 'chars'}], 'note'}
    #------------------------------------------------------------------
    async def resume(self, work_id:int)->dict:
        work = self.work(work_id)
        text, files, note = work["request"], [], ""
        rule = open_rule(work)
        if rule == "marks":
            text = "붙인 문서의 [확인 필요] 자리를 채워서 다시 만들어 줘. 채울 내용: "
        for path in result_paths(work["files"])[:1]:
            if self.attachments is None or not os.path.isfile(path):
                continue
            try:
                attached = await self.attachments.receive(chunks=_chunks_of(path), name=os.path.basename(path), size_hint=os.path.getsize(path))
            except (UploadError, OSError) as e:             # 글을 뽑을 수 없는 파일(그림 · 음성) => 부탁한 말만
                note = f'만든 파일은 붙이지 못했습니다: {e}'
                continue
            if not attached.get("is_picture"):
                files.append({"key": attached["key"], "name": attached["name"], "chars": attached["chars"]})
        if self.cards is not None:
            card = self.cards.card_by_key(source=WORK_SOURCE, key=work_key(work_id))
            if card is not None:
                if card["state"] == "new":
                    self.cards.set_state(card_id=card["id"], state="seen")
                self.cards.mark_pressed(card_id=card["id"], now=self.now())
                note_answer(cards=self.cards, rule=card["sender_key"], is_wanted=True, now=self.now())
        return {"text": text, "files": files, "note": note}


async def _chunks_of(path:str):
    with open(path, "rb") as file:
        while chunk := file.read(CHUNK_BYTES):
            yield chunk


#######################################################################################################
# 길 => 설정에서 켰을 때만 생김
#######################################################################################################
def work_routes(page:WorkPage, guarded, body_of)->list[Route]:

    # 없는 기록 => 404
    def found(handler):
        async def run(request:Request):
            try:
                return await handler(request)
            except LookupError as e:
                return JSONResponse({"error": str(e)}, status_code=404)
        return guarded(run)

    def show(request:Request)->JSONResponse:
        query = request.query_params
        try:
            days = int(query.get("days", "7"))
        except ValueError:
            raise ValueError("찾는 조건이 맞지 않습니다") from None
        return JSONResponse(page.snapshot(days=days, state=query.get("state", ""), kind=query.get("kind", ""), words=query.get("words", "")))

    async def status(request:Request):
        return show(request)

    async def week(request:Request):
        return JSONResponse(page.week())

    async def turn_on(request:Request):
        page.store.turn_on(page.now())
        return show(request)

    async def turn_off(request:Request):
        page.store.turn_off()
        return show(request)

    async def done(request:Request):
        if not close_work(page.config, request.path_params["work"], page.now()):
            raise LookupError("없는 기록입니다. 이미 지웠을 수 있습니다")
        return show(request)

    async def drop(request:Request):
        if not drop_work(page.config, request.path_params["work"]):
            raise LookupError("없는 기록입니다. 이미 지웠을 수 있습니다")
        return show(request)

    async def clear(request:Request):
        page.clear()
        return show(request)

    async def open_file(request:Request):
        await page.open_file(work_id=request.path_params["work"], index=(await body_of(request)).get("index"))
        return show(request)

    async def resume(request:Request):
        return JSONResponse(await page.resume(request.path_params["work"]))

    # 이번 대화는 기억 안 함
    async def forget(request:Request):
        tab = page.hub.tabs.get(request.path_params["session"]) if page.hub is not None else None
        if tab is None:
            raise LookupError("대화가 없습니다")
        return JSONResponse({"is_forgotten": page.hub.forget_work(tab)})

    return [Route("/api/work", found(status), methods=["GET"]), Route("/api/work", found(clear), methods=["DELETE"]),
            Route("/api/work/week", found(week), methods=["GET"]), Route("/api/work/on", found(turn_on), methods=["POST"]), Route("/api/work/off", found(turn_off), methods=["POST"]),
            Route("/api/work/{work:int}/done", found(done), methods=["POST"]), Route("/api/work/{work:int}/open", found(open_file), methods=["POST"]),
            Route("/api/work/{work:int}/resume", found(resume), methods=["POST"]), Route("/api/work/{work:int}", found(drop), methods=["DELETE"]),
            Route("/api/sessions/{session}/forget-this", found(forget), methods=["POST"])] + repeat_routes(page=page.repeats, found=found, body_of=body_of)
