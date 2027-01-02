#----------------------------------------------------------------------
# 문서중앙화 커넥터에 시키는 쪽 — MpowerReader 포트 구현 (DA-005 2단계)
# - deepagent 는 연결 키만 메모리에 가진다. 비밀번호 · 서버 세션 · 서버 주소는 커넥터 안에만 있다
# - 결과 글은 커넥터가 만든 것을 그대로 쓴다
# - 색인할 파일도 여기로 받는다 — MpowerSource 포트 (DA-006). 색인을 따로 허락받은 연결만 된다
#----------------------------------------------------------------------
import asyncio
import contextlib
import threading
from typing import Callable

from da_adapters import EVIDENCE_KEY, ConnectorHome, ConnectorLink, LinkError
from da_core import Evidence, MpowerError, MpowerFolders, MpowerListing, MpowerSnapshot, MpowerState, current_scope

__all__ = ["ConnectorReader"]

NOT_CONNECTED = "오류: 문서중앙화에 연결되어 있지 않습니다. 문서 내용을 지어내지 말고, 사용자에게 '/connect mpower' 를 입력해 연결하라고 안내하세요"
# [bong][2026-12-20] 새 파일 저장 (커넥터의 MC-001)
NO_SAVE_RIGHT = ("오류: 새 파일 저장을 허락받지 않은 연결이라 저장하지 않았습니다. 저장했다고 말하지 말고, 사용자에게 '/connect mpower' 를 다시 입력해 "
                 "허용 화면에서 '새 파일 저장도 허락' 칸을 고르라고 안내하세요")
SAVE_POLL_SEC = 1.0                     # 사용자가 정했는지 묻는 간격
LINK_CODES = {"not_running": "not_connected", "wrong_contract": "not_connected", "no_server": "not_connected", "not_approved": "session",
              "denied": "denied", "refused": "refused", "failed": "network"}                      # 커넥터 연결의 오류 이름 → 포트의 오류 이름


#----------------------------------------------------------------------
# 기다리는 함수를 따로 도는 스레드에서 실행 => 사용자가 멈추면 바로 빠져나온다
# => asyncio.to_thread 와 차이점은 프로그램이 끝날 때 이 스레드를 기다리지 않는 것
#----------------------------------------------------------------------
async def _run_in_thread(function, **values):
    loop = asyncio.get_running_loop()
    future = loop.create_future()

    def finish(result, error):
        if future.done():                               # 사용자가 벌써 멈춤
            return
        if error is not None:
            future.set_exception(error)
        else:
            future.set_result(result)

    def work():
        result = None
        error = None
        try:
            result = function(**values)
        except Exception as e:
            error = e
        if not loop.is_closed():
            loop.call_soon_threadsafe(finish, result, error)

    threading.Thread(target=work, daemon=True).start()
    return await future


class ConnectorReader:

    #------------------------------------------------------------------
    # 클래스 초기화 (아직 커넥터를 찾지 않음)
    # -in : max_reads_per_question = 5, notify = 안내 글을 낼 함수
    # -option : home = 커넥터의 자료 폴더 (default=None → 운영체제의 기본 위치)
    # -option : asks_save = 허용 화면에 저장 칸도 보일지 (default=False, 저장 도구를 켰을 때만 True)     [bong][2026-12-20]
    #------------------------------------------------------------------
    def __init__(self, max_reads_per_question:int, notify:Callable[[str], None], home:ConnectorHome | None=None,
                 asks_save:bool=False):
        self.home = home if home is not None else ConnectorHome()
        self.max_reads_per_question = max_reads_per_question
        self.connection_no:int = 0                      # [bong][2026-12-19] 연결이 바뀔 때마다 1씩 늘어남 (DA-006)
        self.link = ConnectorLink(home=self.home, program="deepagent", notify=notify, asks_save=asks_save)
        self.notify = notify

    def state(self)->MpowerState:
        return MpowerState(is_connected=self.link.has_key())

    #------------------------------------------------------------------
    # 브라우저에서 허용받기 (실패하면 MpowerError)
    # -option : asks_index = 색인 칸도 보일지 (default=False)     [bong][2026-12-19]
    #------------------------------------------------------------------
    async def connect(self, asks_index:bool=False):
        await self.disconnect()
        self.link.asks_index = asks_index
        try:
            await self._approve()
        finally:
            self.link.asks_index = False

    async def _approve(self):
        try:
            await _run_in_thread(self.link.request_approval)
        except asyncio.CancelledError:
            self.link.cancel()
            raise
        except LinkError as e:
            raise MpowerError(LINK_CODES[e.code], e.message) from None
        self.connection_no += 1

    async def disconnect(self):
        self.connection_no += 1
        if self.link.has_key():
            await _run_in_thread(self.link.revoke)

    #==================================================================
    # [bong][2026-12-19] 색인할 파일 받기 (DA-006)
    #==================================================================
    #------------------------------------------------------------------
    # 색인까지 허락받기 (벌써 받았으면 그대로)
    # => 새 허용을 받은 뒤에 앞의 연결을 끊는다. 사용자가 거절하면 앞의 연결은 그대로 남는다
    #------------------------------------------------------------------
    async def connect_for_index(self):
        if self.link.can_index():
            return
        old_keys = self.link.keys
        self.link.asks_index = True
        try:
            await self._approve()
        finally:
            self.link.asks_index = False                # 다음 /connect 는 다시 읽기만
        await _run_in_thread(self.link.revoke_keys, keys=old_keys)
        if not self.link.can_index():
            raise MpowerError("denied", "색인은 허락받지 못했습니다. 다시 하면서 허용 화면의 '색인도 허락' 칸을 고르세요 (읽기는 됩니다)")

    async def _ask_source(self, function, **values):
        try:
            return await _run_in_thread(function, **values)
        except LinkError as e:
            raise MpowerError(LINK_CODES[e.code], e.message) from None

    # 지금 볼 수 있는 폴더 · 읽어도 되는 파일 — MpowerGate 포트
    async def index_folders(self, folder:str="")->MpowerFolders:
        return MpowerFolders.model_validate(await self._ask_source(self.link.index_folders, folder=folder))

    async def index_check(self, files:list[tuple[str, str]])->list[tuple[str, str]]:
        return await self._ask_source(self.link.index_check, files=files)

    async def index_list(self, folder:str)->MpowerListing:
        return MpowerListing.model_validate(await self._ask_source(self.link.index_list, folder=folder))

    async def index_snapshot(self, folders:list[str])->MpowerSnapshot:
        return MpowerSnapshot.model_validate(await self._ask_source(self.link.index_snapshot, folders=folders))

    async def index_file(self, folder_key:str, file_id:str)->bytes:
        return await self._ask_source(self.link.index_file, folder_key=folder_key, file_id=file_id)

    #------------------------------------------------------------------
    # [bong][2026-12-20] 내 폴더에 새 파일 저장 — MpowerSaver 포트 (커넥터의 MC-001)
    # => 확인 화면을 열고 사용자가 정할 때까지 기다린다 (커넥터가 10분 뒤 스스로 그만둠)
    # => 다시 올리지 않는다. 결과를 모르면 모른다고 알린다
    # -in : folder = '내 폴더/보고서', name = '정리.docx', data = 파일 내용
    # -out: text:str = 모델이 읽을 글
    #------------------------------------------------------------------
    # [bong][2027-01-01] 차트 · 그림 · 도식이 든 파일을 받는 커넥터인지 (DA-009 US17) => 모르면 False, 까닭은 저장할 때 알림
    async def takes_pictures(self)->bool:
        try:
            return self.link.has_key() and await _run_in_thread(self.link.takes_pictures)
        except LinkError:
            return False

    async def save_new(self, folder:str, name:str, data:bytes)->str:
        if not self.link.has_key():
            return NOT_CONNECTED.replace("문서 내용을 지어내지 말고", "저장했다고 말하지 말고")
        if not self.link.can_save():
            return NO_SAVE_RIGHT
        try:
            started = await _run_in_thread(self.link.save_start, folder=folder, name=name, data=data)
        except LinkError as e:
            return f'오류: 저장하지 않았습니다. {e.message}'

        # 사용자가 정할 때까지 물어봄
        answer = {"state": "waiting", "message": ""}
        try:
            while answer["state"] in ["waiting", "saving"]:
                await asyncio.sleep(SAVE_POLL_SEC)
                answer = await _run_in_thread(self.link.save_result, request=started["request"])
        except asyncio.CancelledError:                      # 사용자가 질문을 멈춤 => 확인 화면도 쓸모없게
            with contextlib.suppress(LinkError):
                await _run_in_thread(self.link.save_cancel, request=started["request"])
            raise
        except LinkError as e:
            return f'오류: 저장됐는지 확인하지 못했습니다 ({e.message}). 다시 저장하지 말고, 사용자에게 문서중앙화 웹에서 확인하라고 안내하세요.'
        if answer["state"] == "saved":
            self.notify(f'[저장] 문서중앙화 {started["path"]}')       # 실제 경로는 프로그램이 직접 보여 줌
            return f'저장했습니다: 문서중앙화 {started["path"]} — 사용자에게 저장한 위치를 알려 주세요.'
        return f'오류: {answer["message"].rstrip(".")}. 저장했다고 말하지 말고, 다시 저장하려면 먼저 사용자에게 물어보세요.'

    # 맨 위 폴더 이름들 → '내 폴더 · 프로젝트'
    async def places(self)->str:
        text = await self._call(name="mpower_list", arguments={})
        if text.startswith("오류:"):
            raise MpowerError("network", text.removeprefix("오류:").strip())
        names:list = []
        for line in text.split("\n"):
            if "(폴더) " in line:
                names.append(line.split("(폴더) ", 1)[1])
        return " · ".join(names)

    async def status_text(self)->str:
        try:
            status = await _run_in_thread(self.link.control, action="status")
        except LinkError as e:
            if e.code == "wrong_contract":              # [bong][2026-12-19] 약속 번호가 다름 => 점검에서 '실패'로 보임 (DA-007)
                raise MpowerError(LINK_CODES[e.code], e.message) from None
            return f'{e.message} (/connect mpower 를 하면 켭니다)'
        login_text = "로그인됨" if status["logged_in"] else "로그인 안 함"
        return (f'켜져 있음 — 판 {status["version"]} · 약속 번호 {status["contract"]} · 서버 {status["server"] or "등록 안 함"} · {login_text}')

    #==================================================================
    # 도구 세 개
    #==================================================================
    async def _call(self, name:str, arguments:dict)->str:
        if not self.link.has_key():
            return NOT_CONNECTED
        try:
            result = await _run_in_thread(self.link.call_tool, name=name, arguments=arguments)
        except LinkError as e:
            if e.code in ["not_approved", "not_running"]:
                return f'{NOT_CONNECTED} ({e.message})'
            return f'오류: {e.message}. 추측해서 답하지 마세요.'
        for row in (result.get("_meta") or {}).get(EVIDENCE_KEY, []):       # 인용 확인용 출처
            current_scope().add_evidence(Evidence.model_validate(row))
        return "\n".join(part.get("text", "") for part in result.get("content", []))

    async def list_folder(self, folder:str="", offset:int=0)->str:
        return await self._call(name="mpower_list", arguments={"folder": folder, "offset": offset})

    async def search(self, query:str, folder:str="", in_content:bool=False)->str:
        return await self._call(name="mpower_search", arguments={"query": query, "folder": folder, "in_content": in_content})

    async def read(self, file:str, offset:int=0)->str:
        file_number = file.strip().strip("[]")
        limit_text = self.read_limit_text(file_number)
        if limit_text != "":
            return limit_text
        text = await self._call(name="mpower_read", arguments={"file": file_number, "offset": offset})
        if not text.startswith("오류:"):
            current_scope().mpower_files.add(file_number)
        return text

    #------------------------------------------------------------------
    # 질문 하나에 읽을 파일 수를 넘었으면 그 안내 (아니면 '')
    # => 커넥터는 질문의 처음과 끝을 모르므로 여기서 센다 (이어 읽기는 세지 않음)
    #------------------------------------------------------------------
    def read_limit_text(self, file_number:str)->str:
        read_files = current_scope().mpower_files
        if file_number in read_files or len(read_files) < self.max_reads_per_question:
            return ""
        return f'오류: 질문 하나에 파일은 {self.max_reads_per_question}개까지만 읽습니다. 지금까지 읽은 것으로 답하고 나머지는 읽지 못했다고 밝히세요.'
