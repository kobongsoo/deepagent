#----------------------------------------------------------------------
# 웹 화면 [비교] 탭 (DA-027) — 그림 받기 · 읽기 시작 · 진행 · 고치기 · 지우기
# - 그림과 상품은 메모리에만 둔다. 파일 · 로그 · 대화 기록에 남기지 않는다 (FR-003)
# - 쇼핑 사이트에 접속하지 않는다. 나가는 요청은 [llm] 모델 서버뿐 (FR-001)
# - 한 번에 하나만 읽는다 => 모델 서버를 채팅과 함께 쓰기 때문
# - 토큰 · Host 검사는 server.py 의 GuardMiddleware 가 먼저 한다
#----------------------------------------------------------------------

#--------------------------------------------------------------------------------
# 호출 예시
# desk = CompareDesk(config=config, recorder=recorder)
# image_id = desk.add_image(data)['image']
# desk.start(); desk.snapshot()['picks']
#--------------------------------------------------------------------------------
import asyncio
import functools
import secrets
import threading
import time
import uuid
from datetime import datetime

from starlette.requests import ClientDisconnect, Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

from da_compare import (CHECK_REASONS, MAX_IMAGE_BYTES, CompareError, ListReader, Product, ReadStopped, compare_products, find_amount,
                        open_image)

from ..compare_setup import CompareRefused, check_compare_allowed, compare_settings, rank_options

__all__ = ["CompareDesk", "CompareRequestError", "compare_routes"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
MAX_PRODUCTS = 500
EXPIRE_CHECK_SEC = 20                   # 오래된 것을 지울지 이만큼마다 봄
# 표에서 고칠 수 있는 칸 → (가장 작은 값, 가장 큰 값, 정수인지). 용량은 '5kg' 같은 글로 따로
EDIT_FIELDS = {"price": (1, 1_000_000_000, True), "delivery": (0, 1_000_000, True), "rating": (0.1, 5, False), "reviews": (0, 100_000_000, True)}


# 사용자에게 그대로 보일 까닭 (status = HTTP 상태)
class CompareRequestError(Exception):
    def __init__(self, message:str, status:int=400):
        super().__init__(message)
        self.status = status


class CompareDesk:

    # -in : config = 전체 설정, recorder = 실행 기록 (write_compare)
    # -option : reader = 시험에서 바꿔 넣는 ListReader, clock = 시험에서 바꿔 넣는 시계(초)
    def __init__(self, config:dict, recorder, reader=None, clock=time.monotonic):
        self.config = config
        self.settings = compare_settings(config)
        self.recorder = recorder
        self.clock = clock
        self.lock = threading.Lock()                    # 읽는 스레드와 화면 요청이 함께 만짐
        self.stop_event = threading.Event()
        self.images:dict = {}                           # 그림 번호 → Image (넣은 차례대로)
        self.products:list = []
        self.state = "idle"                             # idle · reading · done · stopped · nothing · error
        self.message = ""
        self.reading_image = 0                          # 지금 몇 장째 읽는지
        self.read_images = 0                            # 이번 표를 만든 그림 수
        self.elapsed = 0.0
        self.started_at = 0.0
        self.used_at = clock()
        self.task = None
        self.expire_task = None
        self._reader = reader

    #------------------------------------------------------------------
    # 상태
    #------------------------------------------------------------------
    # 쓸 수 없으면 CompareRequestError
    def _check(self):
        try:
            check_compare_allowed(self.config)
        except CompareRefused as e:
            raise CompareRequestError(str(e), status=403)

    def _touch(self):
        self.used_at = self.clock()
        if self.expire_task is None or self.expire_task.done():
            self.expire_task = asyncio.get_running_loop().create_task(self._expire())

    # 쓰지 않은 지 keep_minutes 가 지나면 지움 => 지울 것이 없으면 끝나고, 다시 쓰면 다시 시작
    async def _expire(self):
        while len(self.images) > 0 or len(self.products) > 0:
            await asyncio.sleep(EXPIRE_CHECK_SEC)
            self.drop_old()

    def drop_old(self):
        is_old = self.clock() - self.used_at >= self.settings["keep_minutes"] * 60
        if is_old and self.state != "reading":
            self._forget()
            self.message = "오래 쓰지 않아 그림과 표를 지웠습니다"

    def _forget(self):
        with self.lock:
            self.images = {}
            self.products = []
            self.state = "idle"
            self.message = ""
            self.reading_image = 0
            self.read_images = 0
            self.elapsed = 0.0

    #------------------------------------------------------------------
    # 화면에 보일 모든 것
    #------------------------------------------------------------------
    def snapshot(self)->dict:
        if not self.settings["enabled"]:
            return {"enabled": False}
        try:
            self._check()
        except CompareRequestError as e:
            return {"enabled": True, "reason": str(e)}
        self.drop_old()
        with self.lock:
            result = compare_products(products=self.products, **rank_options(self.settings))
            rows = [self._row(product=product, result=result) for product in self.products]
            elapsed = self.clock() - self.started_at if self.state == "reading" else self.elapsed
            return {"enabled": True, "reason": "", "state": self.state, "message": self.message, "images": list(self.images), "max_images": self.settings["max_images"],
                    "reading_image": self.reading_image, "read_images": self.read_images, "elapsed_sec": round(elapsed, 1),
                    "unit_text": result.unit_text, "compared": result.compared, "notes": result.notes, "products": rows,
                    # 읽는 중에는 순위가 계속 바뀌므로 후보를 보이지 않음
                    "picks": [] if self.state == "reading" else [{"kind": pick.kind, "no": pick.no, "reason": pick.reason} for pick in result.picks]}

    def _row(self, product:Product, result)->dict:
        cost = result.unit_costs.get(product.no)
        reason = result.excluded.get(product.no, "")
        return {"no": product.no, "image": product.image, "order": product.order, "name": product.name, "price": product.price, "list_price": product.list_price,
                "delivery": product.delivery, "rating": product.rating, "reviews": product.reviews, "ad": product.is_ad,
                "size": "" if product.amount is None else product.amount.text, "cost": None if cost is None else round(cost, 1),
                "reason": reason, "can_confirm": reason in CHECK_REASONS, "warning": result.warnings.get(product.no, ""),
                "edited": sorted(product.edited), "removed": product.is_removed}

    #------------------------------------------------------------------
    # 그림 넣기 · 빼기
    #------------------------------------------------------------------
    # -in : data = 파일 내용  -out: {'image': 'i_…'}
    async def add_image(self, data:bytes)->dict:
        self._check()
        self._check_not_reading()
        if len(self.images) >= self.settings["max_images"]:
            raise CompareRequestError(f'그림은 한 번에 {self.settings["max_images"]}장까지 넣을 수 있습니다')
        image = await asyncio.to_thread(open_image, data)
        # 여는 동안 다른 그림이 들어왔을 수 있어 다시 봄
        self._check_not_reading()
        if len(self.images) >= self.settings["max_images"]:
            raise CompareRequestError(f'그림은 한 번에 {self.settings["max_images"]}장까지 넣을 수 있습니다')
        image_id = "i_" + secrets.token_hex(6)
        with self.lock:
            self.images[image_id] = image
        self._touch()
        return {"image": image_id}

    def drop_image(self, image_id:str):
        self._check_not_reading()
        with self.lock:
            self.images.pop(image_id, None)

    def _check_not_reading(self):
        if self.state == "reading":
            raise CompareRequestError("읽는 중입니다. 끝나거나 멈춘 뒤에 다시 해 주세요", status=409)

    #------------------------------------------------------------------
    # 읽기 시작 · 멈춤 · 지우기
    #------------------------------------------------------------------
    def start(self):
        self._check()
        self._check_not_reading()
        if len(self.images) == 0:
            raise CompareRequestError("먼저 상품 목록 캡처를 넣어 주세요")
        self._touch()
        self.stop_event.clear()
        with self.lock:
            self.products = []
            self.state = "reading"
            self.message = ""
            self.reading_image = 1
            self.read_images = len(self.images)
            self.started_at = self.clock()
        self.task = asyncio.get_running_loop().create_task(self._read())

    async def _read(self):
        started = datetime.now().astimezone()
        images = list(self.images.values())
        try:
            state, message = await asyncio.to_thread(self._read_all, images)
        except CompareError as e:
            state, message = "error", str(e)
        except Exception as e:                            # 모르는 오류의 글에는 그림이나 답이 섞일 수 있어 종류만 보임
            state, message = "error", f'읽다가 오류가 났습니다 ({type(e).__name__})'
        with self.lock:
            self.elapsed = self.clock() - self.started_at
            self.state = state
            self.message = message
            count = len(self.products)
        self.used_at = self.clock()
        self.recorder.write_compare(run_id=uuid.uuid4().hex, end=state, images=len(images), products=count, started=started)

    # 그림을 차례로 읽음 (따로 도는 스레드) -out: (상태, 알림)
    def _read_all(self, images:list)->tuple[str, str]:
        reader = self._reader
        if reader is None:
            llm = self.config["llm"]
            reader = ListReader(base_url=llm["base_url"], model=llm["model"], api_key=llm.get("api_key", ""), timeout_sec=max(llm.get("timeout_sec", 120), 120))
        empty:list = []; unfinished:list = []
        try:
            for number, image in enumerate(images, start=1):
                with self.lock:
                    self.reading_image = number
                count, is_full = reader.read(image=image, on_product=functools.partial(self._add_product, number), should_stop=self.stop_event.is_set)
                if count == 0:
                    empty.append(number)
                if not is_full:
                    unfinished.append(number)
        except ReadStopped:
            return "stopped", "멈췄습니다. 읽은 데까지만 견줬습니다"
        finally:
            if self._reader is None:
                reader.close()
        if len(empty) == len(images):
            return "nothing", "상품 목록을 찾지 못했습니다. 상품 이름과 가격이 보이는 화면인지 확인해 주세요"
        messages:list = []
        if len(empty) > 0:
            messages.append(f'{", ".join(str(number) for number in empty)}번째 그림에서는 상품 목록을 찾지 못했습니다')
        if len(unfinished) > 0:
            messages.append(f'{", ".join(str(number) for number in unfinished)}번째 그림은 상품이 너무 많아 끝까지 읽지 못했습니다. 나누어 캡처해 주세요')
        return "done", ". ".join(messages)

    def _add_product(self, image_number:int, values:dict):
        with self.lock:
            if len(self.products) >= MAX_PRODUCTS:
                return
            order = 1 + sum(product.image == image_number for product in self.products)
            product = Product(no=len(self.products), image=image_number, order=order, **values)
            product.amount = find_amount(product.name)
            self.products.append(product)

    def stop(self):
        self.stop_event.set()

    def clear(self):
        self._check_not_reading()
        self._forget()

    # 서버를 끌 때
    async def aclose(self):
        self.stop_event.set()
        for task in [self.task, self.expire_task]:
            if task is not None and not task.done():
                if task is self.expire_task:
                    task.cancel()
                await asyncio.wait([task], timeout=3)
        self._forget()

    #------------------------------------------------------------------
    # 표 고치기 => 모델을 부르지 않고 다시 계산 (FR-010)
    # -in : no = 상품 번호, field = 'price' · 'delivery' · 'rating' · 'reviews' · 'size' · 'removed' · 'confirmed', value = 새 값 (None · '' = 비움)
    #------------------------------------------------------------------
    def edit(self, no:int, field:str, value):
        self._check_not_reading()
        if no < 0 or no >= len(self.products):
            raise CompareRequestError("없는 상품입니다. 화면을 새로 고쳐 주세요", status=404)
        product = self.products[no]
        if field in ("removed", "confirmed"):
            if not isinstance(value, bool):
                raise CompareRequestError("value 는 true 나 false")
            with self.lock:
                setattr(product, "is_" + field, value)
        elif field == "size":
            amount = None
            if value not in (None, ""):
                amount = find_amount(value) if isinstance(value, str) and len(value) <= 100 else None
                if amount is None:
                    raise CompareRequestError("용량은 5kg, 500ml x 20개, 30롤처럼 적어 주세요")
            with self.lock:
                product.amount = amount
                product.edited.add(field)
        elif field in EDIT_FIELDS:
            number = self._edit_number(field=field, value=value)
            with self.lock:
                setattr(product, field, number)
                product.edited.add(field)
        else:
            raise CompareRequestError("고칠 수 없는 칸입니다")
        self._touch()

    def _edit_number(self, field:str, value):
        if value in (None, "") and value is not False:
            return None
        low, high, is_whole = EDIT_FIELDS[field]
        try:
            number = float(str(value).replace(",", "").removesuffix("원").strip())
        except ValueError:
            raise CompareRequestError("숫자로 적어 주세요")
        if not low <= number <= high or (is_whole and number != int(number)):      # nan 도 여기서 걸림
            raise CompareRequestError(f'{low:,} ~ {high:,} 사이의 {"정수" if is_whole else "숫자"}로 적어 주세요')
        return int(number) if is_whole else number


#----------------------------------------------------------------------
# 길 목록 만들기
# -in : desk = CompareDesk, read_json = 요청 본문을 읽는 함수 (server.py 의 것, 64KB 상한)
#----------------------------------------------------------------------
def compare_routes(desk:CompareDesk, read_json)->list[Route]:

    # 오류를 화면에 보일 글로 바꾸기 (모든 길에 씌움)
    def guarded(handler):
        @functools.wraps(handler)
        async def run(request:Request):
            try:
                return await handler(request)
            except CompareRequestError as e:
                return JSONResponse({"error": str(e)}, status_code=e.status)
            except CompareError as e:
                return JSONResponse({"error": str(e)}, status_code=400)
        return run

    async def status(request:Request):
        return JSONResponse(desk.snapshot())

    # POST /api/compare/images — 본문이 곧 그림. 다 받기 전에 상한에서 끊음
    async def add_image(request:Request):
        desk._check()
        data = bytearray()
        try:
            async for chunk in request.stream():
                data += chunk
                if len(data) > MAX_IMAGE_BYTES:
                    raise CompareRequestError(f'그림 한 장은 {MAX_IMAGE_BYTES // 1024 // 1024}MB 까지입니다', status=413)
        except ClientDisconnect:
            return Response(status_code=400)
        return JSONResponse(await desk.add_image(bytes(data)))

    async def drop_image(request:Request):
        desk.drop_image(request.path_params["image"])
        return JSONResponse(desk.snapshot())

    async def start(request:Request):
        desk.start()
        return JSONResponse(desk.snapshot(), status_code=202)

    async def stop(request:Request):
        desk.stop()
        return Response(status_code=204)

    async def clear(request:Request):
        desk.clear()
        return JSONResponse(desk.snapshot())

    # POST /api/compare/edit — {'no': 3, 'field': 'price', 'value': '12000'}
    async def edit(request:Request):
        body, error = await read_json(request)
        no = body.get("no")
        field = body.get("field")
        if error or not isinstance(no, int) or isinstance(no, bool) or not isinstance(field, str):
            raise CompareRequestError(error or "no 와 field 가 있어야 합니다")
        desk._check()
        desk.edit(no=no, field=field, value=body.get("value"))
        return JSONResponse(desk.snapshot())

    return [
        Route("/api/compare", guarded(status), methods=["GET"]),
        Route("/api/compare/images", guarded(add_image), methods=["POST"]),
        Route("/api/compare/images/{image}", guarded(drop_image), methods=["DELETE"]),
        Route("/api/compare/start", guarded(start), methods=["POST"]),
        Route("/api/compare/stop", guarded(stop), methods=["POST"]),
        Route("/api/compare/clear", guarded(clear), methods=["POST"]),
        Route("/api/compare/edit", guarded(edit), methods=["POST"]),
    ]
