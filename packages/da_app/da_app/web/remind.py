#----------------------------------------------------------------------
# 채팅에서 미리 알림 만들기 · 지우기 (DA-052 US7 T034) — 질문을 보내기 전에 화면이 먼저 물어봄
# - POST   /api/reminders/read  {'text'}                  : 미리 알림 부탁인지 읽기만. 지우라는 말이고 맞는 것이 하나면 지움
# - POST   /api/reminders       {'task', 'date', 'time'}  : 확인 카드의 [알림 만들기]
# - DELETE /api/reminders/{번호}
# - 사용자가 채팅 칸에 쓴 글만 받는다. 메일 · 문서 · 웹 글과 모델의 답은 이 길로 오지 않음 (FR-025)
#----------------------------------------------------------------------
from datetime import datetime

from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route

from ..care_setup import effective_settings, is_practice
from ..remind import add_reminder, check_moment, drop_reminder, find_reminders, reminders, window_text
from ..remind_words import read_drop, read_order, say_when

__all__ = ["pick_moment", "remind_routes"]


# '2027-01-03' , '15:00' → 시각 (틀리면 ValueError) => 시간대는 지금 것
def pick_moment(day, clock, now:datetime)->datetime:
    if not isinstance(day, str) or not isinstance(clock, str):
        raise ValueError("날짜와 시각을 골라 주세요")
    try:
        at = datetime.strptime(f'{day} {clock}', "%Y-%m-%d %H:%M").replace(tzinfo=now.tzinfo)
    except ValueError:
        raise ValueError("날짜와 시각을 골라 주세요") from None
    check_moment(at=at, now=now)
    return at


def remind_routes(desk, guarded, body_of)->list[Route]:

    def every_min()->int:
        return effective_settings(config=desk.config, store=desk.store)["care"]["every_min"]

    # 켜 두지 않으면 정한 때에 아무도 살피지 않음
    def is_on()->bool:
        return is_practice(desk.config) or desk.store.memo("on", False) is True

    def row_of(card:dict, now:datetime)->dict:
        return {"id": card["id"], "task": card["title"], "when": say_when(datetime.fromisoformat(card["until"]), now=now)}

    async def read(request:Request):
        desk._check()
        text = (await body_of(request)).get("text")
        if not isinstance(text, str):
            raise ValueError("text 는 글이어야 합니다")
        now = desk.now()
        # 1) 지우라는 말
        drop = read_drop(text=text, now=now)
        if drop is not None:
            found = find_reminders(store=desk.store, drop=drop)
            is_named = len(drop.words) > 0 or drop.day is not None or len(drop.times) > 0
            if len(found) == 1 and is_named:
                row = row_of(found[0], now=now)
                drop_reminder(store=desk.store, card_id=found[0]["id"])
                desk.recorder.write_care(event="remind", button="drop", is_practice=is_practice(desk.config))
                return JSONResponse({"kind": "dropped", "item": row})
            return JSONResponse({"kind": "drop", "items": [row_of(card, now=now) for card in found], "others": len(reminders(desk.store)) - len(found)})
        # 2) 알려 달라는 말
        order = read_order(text=text, now=now)
        if not order.is_asked:
            return JSONResponse({"kind": "none"})
        return JSONResponse({"kind": "add", "task": order.task, "date": "" if order.day is None else order.day.isoformat(), "time": order.clock, "question": order.question, "is_today_assumed": order.is_today_assumed,
                             "choices": [{"label": say_when(at, now=now), "date": f'{at:%Y-%m-%d}', "time": f'{at:%H:%M}'} for at in order.choices],
                             "today": f'{now:%Y-%m-%d}', "every_min": every_min(), "is_on": is_on()})

    async def add(request:Request):
        desk._check()
        body = await body_of(request)
        if not is_on():
            raise ValueError("알림 살피기가 꺼져 있어 알려 드릴 수 없습니다. [알림] 탭에서 [켜기]를 먼저 눌러 주세요")      # [bong][2027-01-02] 탭 이름을 [알림] 으로
        if not isinstance(body.get("task"), str):
            raise ValueError("무엇을 알려 드릴지 적어 주세요")
        now = desk.now()
        at = pick_moment(day=body.get("date"), clock=body.get("time"), now=now)
        card_id = add_reminder(store=desk.store, task=body["task"], at=at, now=now)
        desk.recorder.write_care(event="remind", button="add", is_practice=is_practice(desk.config))
        return JSONResponse({"item": row_of(desk.store.card(card_id), now=now), "window": window_text(at=at, every_min=every_min())})

    async def drop(request:Request):
        desk._check()
        now = desk.now()
        card = desk.store.card(request.path_params["card"])
        if card is None or card["until"] == "" or drop_reminder(store=desk.store, card_id=card["id"]) is None:
            return JSONResponse({"error": "이미 지웠거나 알린 것입니다"}, status_code=404)
        desk.recorder.write_care(event="remind", button="drop", is_practice=is_practice(desk.config))
        return JSONResponse({"item": row_of(card, now=now)})

    return [Route("/api/reminders/read", guarded(read), methods=["POST"]), Route("/api/reminders", guarded(add), methods=["POST"]),
            Route("/api/reminders/{card:int}", guarded(drop), methods=["DELETE"])]
