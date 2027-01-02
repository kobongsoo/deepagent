#----------------------------------------------------------------------
# 연습용 메일과 시계 (DA-050 US6 · FR-027) — [알림] 탭의 [연습] 칸
# - 지어낸 메일을 지금 온 것처럼 넣고, 살피기가 보는 시계만 옮긴다 (컴퓨터의 시계는 그대로)
# - 연습 폴더(.deepagent-web-practice)에서 띄웠을 때만 길이 생긴다
#----------------------------------------------------------------------
import os
from datetime import datetime, timedelta

from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route

from da_care import next_clock, parse_clock
from da_worklog import add_practice_works              # [bong][2027-01-02] DA-052
from da_mail import PRACTICE_MAILS, add_practice_mail, clear_practice_mails

from ..care_setup import care_now
from ..care_tick import start_watching
from ..remind import reminders                         # [bong][2027-01-02] DA-052 US7

__all__ = ["practice_routes", "practice_state"]

CLOCKS = {"evening": "21:00", "morning": "08:35", "monday": "16:05", "friday": "16:35"}          # 밤 시간 · 아침 모음을 볼 때


def practice_state(config:dict, store)->dict:
    now = care_now(config, store)
    return {"mails": [{"name": mail["name"], "group": mail["group"]} for mail in PRACTICE_MAILS], "now": f'{now:%Y-%m-%d %H:%M}',
            "is_moved": int(store.memo("practice.shift_sec", 0)) != 0}


def practice_routes(desk, guarded, body_of)->list[Route]:

    # POST /api/care/practice/mail — {'name': '회의 변경 요청'}
    async def mail(request:Request):
        body = await body_of(request)
        folder = desk.config["mail"]["practice_dir"]
        names = [one["name"] for one in PRACTICE_MAILS] if body.get("name") == "모두" else [str(body.get("name", ""))]
        if desk.store.memo("mail.started") is None:         # 넣은 메일이 '켜기 전에 온 것' 으로 빠지지 않게
            start_watching(store=desk.store, now=desk.now() - timedelta(seconds=1))
        for name in names:
            add_practice_mail(folder=folder, name=name, now=desk.now())
        return JSONResponse(desk.snapshot())

    # POST /api/care/practice/clock — {'to': 'evening' | 'morning'} => 살피기가 보는 시계를 다음 21:00 · 08:35 로 (늘 앞으로만)
    async def clock(request:Request):
        to = (await body_of(request)).get("to")
        if to not in CLOCKS and to != "remind":
            raise ValueError("to 는 evening · morning · monday · friday · remind 이어야 합니다")
        if to == "remind":                                  # [bong][2027-01-02] 가장 가까운 미리 알림의 시각으로 (DA-052 US7)
            waiting = reminders(desk.store)
            if len(waiting) == 0:
                raise ValueError("기다리는 미리 알림이 없습니다. 채팅에서 먼저 만들어 주세요")
            target = max(desk.now(), datetime.fromisoformat(waiting[0]["until"]))
        else:
            target = next_clock(now=desk.now(), clock=parse_clock(CLOCKS[to]))
        weekday = {"monday": 0, "friday": 4}.get(to)        # friday = 한 주 모음 (US5)
        while weekday is not None and target.weekday() != weekday:     # [bong][2027-01-02] 되풀이하는 일의 제날 (DA-052 US3)
            target += timedelta(days=1)
        shift_sec = (target - datetime.now().astimezone()).total_seconds()
        desk.store.set_memo("practice.shift_sec", int(shift_sec) + 1)
        return JSONResponse(desk.snapshot())

    # POST /api/care/practice/reset — 연습 메일 · 카드 · 시계를 처음으로
    async def reset(request:Request):
        if desk.is_ticking():
            raise ValueError("살펴보는 중입니다. 끝난 뒤 눌러 주세요")
        clear_practice_mails(desk.config["mail"]["practice_dir"])
        if desk.work is not None:                           # [bong][2027-01-02] 연습 장부도 (DA-052)
            desk.work.clear()
        desk.store.clear_all()
        desk.tick_text = ""
        return JSONResponse(desk.snapshot())

    # [bong][2027-01-02] POST /api/care/practice/work — 지어낸 한 일 석 달치 (DA-052 T029)
    async def work(request:Request):
        if desk.work is None:
            raise ValueError("작업 장부가 꺼져 있습니다")
        add_practice_works(store=desk.work.store, folder=os.path.join(os.path.dirname(desk.work.store.path), "연습문서"), now=desk.now())
        return JSONResponse(desk.snapshot())

    return [Route("/api/care/practice/work", guarded(work), methods=["POST"]), Route("/api/care/practice/mail", guarded(mail), methods=["POST"]), Route("/api/care/practice/clock", guarded(clock), methods=["POST"]),
            Route("/api/care/practice/reset", guarded(reset), methods=["POST"])]
