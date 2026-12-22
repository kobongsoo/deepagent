#----------------------------------------------------------------------
# 조립기 — 설정을 보고 어댑터 → 블록 → 에이전트를 만들어 잇는다
#----------------------------------------------------------------------
#--------------------------------------------------------------------------------
# 호출 예시
# app = App(config=load_config(), notify=print)
# agent = app.make_agent(approver=None)
# result = await agent.ask(question='숙박비 한도는?')
# await app.aclose()
#--------------------------------------------------------------------------------
from typing import Callable

from da_adapters import (JevJudge, MongoDocStore, MongoMpowerStore, MpowerUseLog, StructDocParser, VllmEmbedder, VllmReranker,
                         drop_mpower_databases, find_mpower_databases)
from da_core import MpowerError, PortError, name_key
from da_index import Indexer, MpowerIndexer, MpowerIndexPlan
from da_retrieve import MpowerRetriever, Retriever

from .config import check_db_name
from .mpower_answer import IndexedReader
from .mpower_reader import ConnectorReader
from .mpower_setup import check_index_addresses, check_index_ready, check_text_stays_inside, index_mongo_uri
from .registry import load_blocks

__all__ = ["App", "PUBLIC_GROUP", "view_groups", "mpower_connection_key", "is_mpower_connection_changed", "next_read_connection"]

PUBLIC_GROUP = "all"            # 모두가 볼 수 있는 문서의 그룹


#----------------------------------------------------------------------
# 보기 범위 => 공개 문서(all)는 늘 함께 본다
# -in : groups = ['인사팀']  → -out: ['인사팀', 'all']
#----------------------------------------------------------------------
def view_groups(groups:list[str])->list[str]:
    result = list(groups)
    if PUBLIC_GROUP not in result:
        result.append(PUBLIC_GROUP)
    return result


#======================================================================
# [bong][2026-12-21] 문서중앙화 연결이 바뀌면 대화를 버리는 규칙 (DA-006 2.5) — chat 과 웹 화면이 함께 씀 (DA-010 T012)
# => 문서중앙화 글을 읽은 연결이 끝났거나 바뀌었으면, 그 글이 남은 대화를 버리고 새로 시작한다
#======================================================================
#----------------------------------------------------------------------
# 지금 문서중앙화 연결을 가리키는 값
# -in : mpower = App.mpower (ConnectorReader)
# -out: key:str = '연결 3' (연결이 없으면 '')
#----------------------------------------------------------------------
def mpower_connection_key(mpower)->str:
    if not mpower.state().is_connected:
        return ""
    return f'연결 {mpower.connection_no}'


#----------------------------------------------------------------------
# 질문하기 바로 앞에서 보기 => 명령으로 끊었든, 커넥터 화면에서 끊었든, 시간이 다 됐든 모두 걸리게
# -in : read_connection = 이 대화에서 문서중앙화 글을 읽은 연결 ('' 이면 안 읽음), connection = 지금 연결
# -out: changed:bool = True 면 대화를 버려야 함
#----------------------------------------------------------------------
def is_mpower_connection_changed(read_connection:str, connection:str)->bool:
    return read_connection not in ["", connection]


#----------------------------------------------------------------------
# 질문이 끝난 뒤 '글을 읽은 연결' 고치기
# -in : read_connection = 앞 값, connection = 질문할 때의 연결, tool_names = 이번에 부른 도구 이름들
# -option : stopped = True 면 멈춘 질문 => 멈추기 전에 글을 읽었을 수 있어 연결이 있으면 읽은 것으로 침
# -out: read_connection:str = 새 값
#----------------------------------------------------------------------
def next_read_connection(read_connection:str, connection:str, tool_names:list[str], stopped:bool=False)->str:
    if connection == "":
        return read_connection
    if stopped:
        return connection
    used_mpower = False
    for name in tool_names:
        if name.startswith("mpower_"):
            used_mpower = True
    if used_mpower:
        return connection
    return read_connection


#----------------------------------------------------------------------
# [bong][2026-12-20] Markdown 글 → 워드 파일 내용 (문서 만들기 도구의 것을 문서중앙화 저장 도구에도 이어 줌)
# => 블록끼리는 서로 import 하지 않으므로 조립기가 넘긴다
#----------------------------------------------------------------------
# [bong][2026-12-21] 워드만 만들던 것을 확장자로 형식을 고르게 바꿈 (.hwpx · .xlsx 추가, DA-009)
# -in : name = '출장비.xlsx', text = Markdown 글
# -out: data:bytes (만들 수 없으면 ValueError)
def _write_file(name:str, text:str)->bytes:
    from da_tool_document.office_writer import write_file      # 저장할 때만 필요해 여기서 import
    return write_file(name=name, text=text)


class App:

    #------------------------------------------------------------------
    # 클래스 초기화 => 서버에 접속하지 않고 부품만 만든다
    # -in : config = load_config 결과, notify = 진행 알림 함수
    #------------------------------------------------------------------
    def __init__(self, config:dict, notify:Callable[[str], None]):
        self.config = config
        self.notify = notify

        # 1) 어댑터
        embed = config["embed"]
        rerank = config["rerank"]
        parser = config["parser"]
        retrieve = config.get("retrieve", {})
        self.store = MongoDocStore(uri=config["mongo"]["uri"], db=config["mongo"]["db"],
                                   num_candidates=retrieve.get("num_candidates", 300))
        self.embedder = VllmEmbedder(url=embed["url"], model=embed["model"], dim=embed["dim"],
                                     batch=embed.get("batch", 32), timeout_sec=embed.get("timeout_sec", 120))
        self.reranker = VllmReranker(url=rerank["url"], model=rerank["model"],
                                     timeout_sec=rerank.get("timeout_sec", 30))
        self.parser = StructDocParser(lib_path=parser["lib_path"], min_version=parser["min_version"], chunk_options=parser.get("chunk", {}))

        # [bong][2026-12-19] 문서중앙화 서버 (DA-005) => /connect mpower 를 하기 전에는 접속하지 않는다
        # 늘 커넥터 프로그램을 거친다. 서버에 바로 묻는 길은 없앴다 (DA-007)
        max_reads = config["tools"].get("mpower", {}).get("max_reads_per_question", 5)
        asks_save = "mpower_save" in config["tools"]["enabled"]         # [bong][2026-12-20] 저장 도구를 켰을 때만 저장 칸을 보임 (커넥터의 MC-001)
        self.mpower = ConnectorReader(max_reads_per_question=max_reads, notify=notify, asks_save=asks_save)

        self.mpower_store:MongoDocStore | None = None   # 문서중앙화 색인의 DB (누구의 것인지 안 뒤에 만듦, DA-006)

        # 도구에 줄 것 (색인에서 찾기까지 더한 것)
        trace = config.get("trace", {})
        use_log = MpowerUseLog(folder=trace.get("dir", "logs"), save_text=trace.get("save_text", False))
        self.mpower_reader = IndexedReader(reader=self.mpower, open_retriever=self.open_mpower_retriever, use_log=use_log,
                                           settings=config["tools"].get("mpower", {}))

        # 2) 블록
        self.indexer = Indexer(parser=self.parser, embedder=self.embedder, store=self.store,
                               extensions=config["index"]["extensions"])
        # [bong][2026-12-21] 관련 판정 서버 (DA-001 T020c) => 주소가 비었으면 만들지 않음
        jev = config.get("jev", {})
        self.judge = None
        if jev.get("url", ""):
            self.judge = JevJudge(url=jev["url"], timeout_sec=jev.get("timeout_sec", 10))
        self.retriever = Retriever(store=self.store, embedder=self.embedder, reranker=self.reranker,
                                   branch_limit=retrieve.get("branch_limit", 30), rrf_k=retrieve.get("rrf_k", 60),
                                   candidates=retrieve.get("candidates", 30), judge=self.judge)

    # 켜진 도구 블록 불러오기
    # [bong][2026-12-21] -option : without = 빼고 불러올 블록 이름 (예약 실행에서 문서중앙화 빼기, DA-011)
    def load_blocks(self, without:list[str] | None=None, read_only:bool=False)->list:
        tools_config = self.config["tools"]
        if without:
            enabled:list = []
            for name in tools_config.get("enabled", []):
                if name not in without:
                    enabled.append(name)
            tools_config = {**tools_config, "enabled": enabled}            # 설정 사본만 바꿈 (원래 설정은 그대로)
        ports = {"doc_search": self.retriever, "doc_indexer": self.indexer, "doc_parser": self.parser,
                 "mpower": self.mpower_reader, "mpower_saver": self.mpower, "file_writer": _write_file}
        groups = view_groups(self.config.get("acl", {}).get("groups", [PUBLIC_GROUP]))
        index_groups = self.config["index"].get("groups", [PUBLIC_GROUP])
        return load_blocks(tools_config=tools_config, ports=ports, groups=groups, index_groups=index_groups,
                           notify=self.notify, read_only=read_only)

    #------------------------------------------------------------------
    # 에이전트 만들기
    # -option : approver = 승인 묻는 함수 (default=None → 승인이 필요한 일은 모두 거절)
    # -option : read_only = True 면 읽기 도구만 모델에 줌 (예약 실행, DA-011)
    # -option : without = 빼고 불러올 블록 이름 ['mpower', 'mpower_save']
    #------------------------------------------------------------------
    # [bong][2026-12-21] -option : checkpointer = 대화 기록 저장소 (이름 붙인 대화, DA-001 T016. 기본은 메모리)
    def make_agent(self, approver=None, read_only:bool=False, without:list[str] | None=None, checkpointer=None):
        from da_agent import DocAgent, make_chat_model      # 불러오는 데 시간이 걸려 질문할 때만 import

        llm = self.config["llm"]
        settings = dict(self.config.get("agent", {}))
        if read_only:
            settings["read_only"] = True                        # [bong][2026-12-21] DA-011
        blocks = self.load_blocks(without=without, read_only=read_only)
        return DocAgent(model=make_chat_model(llm), blocks=blocks, settings=settings,
                        notify=self.notify, approver=approver, concurrency=llm.get("concurrency", 2),
                        checkpointer=checkpointer)

    # [bong][2026-12-19] 커넥터로 연결 (2단계) => 브라우저에서 허용받는다. 여기에는 비밀번호가 오지 않는다
    async def approve_mpower(self)->str:
        check_text_stays_inside(self.config)
        await self.mpower.connect(asks_index=await self.has_mpower_index())     # 색인한 적이 있으면 색인 칸도 보임 (DA-006)
        return await self.mpower.places()

    #==================================================================
    # [bong][2026-12-19] 문서중앙화 폴더 색인 (DA-006 US1) => CLI 가 사용자에게 물은 뒤에 이어서 부른다
    #==================================================================
    #------------------------------------------------------------------
    # 1) 색인해도 되는 컴퓨터인지 확인하고, 색인까지 허락받고, 무엇을 받을지 정함 (아직 저장하지 않음)
    # -in : folder = '프로젝트/신제품 기획'
    #------------------------------------------------------------------
    async def plan_mpower_index(self, folder:str)->tuple[MpowerIndexer, MpowerIndexPlan]:
        check_text_stays_inside(self.config)
        await check_index_ready(self.config)
        await self.mpower.connect_for_index()
        self.notify("폴더 목록과 권한을 확인하는 중…")
        listing = await self.mpower.index_list(folder=folder)
        await self._open_mpower_store(scope=listing.scope)
        indexer = self._make_mpower_indexer()
        return indexer, await indexer.make_plan(listing)

    def _make_mpower_indexer(self)->MpowerIndexer:
        return MpowerIndexer(source=self.mpower, parser=self.parser, embedder=self.embedder, store=self.mpower_store,
                             extensions=self.config["index"]["extensions"],
                             max_file_mb=self.config["mpower"].get("index_max_file_mb", 50))

    #------------------------------------------------------------------
    # 색인한 폴더에서 바뀐 것 보기 (US4) => 색인을 허락한 연결에서만. 실행은 CLI 가 indexer.run 으로
    # -out: (indexer, plan) (색인한 폴더가 없으면 plan 은 None)
    #------------------------------------------------------------------
    async def plan_mpower_sync(self)->tuple[MpowerIndexer | None, MpowerIndexPlan | None]:
        check_text_stays_inside(self.config)
        await self._open_my_index()
        if len(await self.mpower_store.list_folders()) == 0:
            return None, None
        await check_index_ready(self.config)            # 그사이 디스크 암호화나 DB 로그인이 풀렸으면 더 저장하지 않음
        indexer = self._make_mpower_indexer()
        return indexer, await indexer.plan_sync()

    # 지금 로그인한 사람의 색인 DB 열기 (누구인지는 커넥터만 안다)
    async def _open_my_index(self):
        visible = await self.mpower.index_folders()
        await self._open_mpower_store(scope=visible.scope)

    #------------------------------------------------------------------
    # 색인 현황 (US5)
    # => 실패한 파일은 지금 읽을 수 있는 것만 이름을 보인다. 못 읽게 된 파일이 있다는 것은 알리지 않는다 (FR-007)
    # -out: {'folders': [{'folder_path', 'synced_at'}], 'files': 120, 'failed': [{'name', 'folder_path', 'error'}]}
    #------------------------------------------------------------------
    async def mpower_index_status(self)->dict:
        await self.mpower.connect_for_index()
        await self._open_my_index()
        folders = await self.mpower_store.list_folders()
        documents = await self.mpower_store.list_documents()
        failed = [document for document in documents.values() if document.get("status") == "failed"]       # 실패한 것만
        alive:list = []
        if len(failed) > 0:
            alive = await self.mpower.index_check([(document["folder_key"], document["file_id"]) for document in failed])
        readable_failed = [document for document in failed if (document["folder_key"], document["file_id"]) in alive]
        indexed_count = sum(1 for document in documents.values() if document.get("indexed_at") is not None)
        return {"folders": sorted(folders.values(), key=lambda row: row["folder_path"]), "files": indexed_count, "failed": readable_failed}

    #------------------------------------------------------------------
    # 잊을 폴더 찾기 (US5) => 서버가 아니라 색인 기록에서 찾으므로 권한을 잃은 폴더도 지울 수 있다
    # -in : folder = '프로젝트/신제품 기획' | '신제품 기획' | '' (전체)
    # -out: folders:list = [{'_id', 'folder_path'}]
    #------------------------------------------------------------------
    async def find_indexed_folders(self, folder:str)->list[dict]:
        await self.mpower.connect_for_index()
        await self._open_my_index()
        wanted = [name_key(name) for name in folder.split("/") if name.strip() != ""]       # 빈칸 · 대소문자 차이를 없앤 이름들
        found:list = []
        for row in (await self.mpower_store.list_folders()).values():
            names = [name_key(name) for name in row["folder_path"].split("/") if name != ""]
            if len(wanted) == 0 or wanted in [names, names[1:]]:
                found.append(row)
        return found

    async def forget_mpower_folder(self, row:dict):
        return await self._make_mpower_indexer().forget(folder_key=row["_id"], folder_path=row["folder_path"])

    # 이 컴퓨터의 문서중앙화 색인을 통째로 지우기 => 로그인할 수 없게 된 뒤에도 지울 수 있어야 함 (모든 사용자의 것)
    async def drop_all_mpower_indexes(self)->int:
        names = await drop_mpower_databases(uri=index_mongo_uri(self.config), prefix=self._index_db_prefix())
        return len(names)

    # 이 컴퓨터에 문서중앙화 색인이 있는지 (DB 가 답하지 않으면 없는 것으로 => 이름으로 찾기는 그대로 됨)
    async def has_mpower_index(self)->bool:
        try:
            return len(await find_mpower_databases(uri=index_mongo_uri(self.config), prefix=self._index_db_prefix())) > 0
        except PortError:
            return False

    #------------------------------------------------------------------
    # 그 사람의 색인에서 찾는 검색기 (DA-006 US2)
    # -in : scope = 커넥터가 질문할 때마다 주는 값 => 다른 사람으로 로그인했으면 그 사람의 DB 가 열린다
    #------------------------------------------------------------------
    async def open_mpower_retriever(self, scope:str)->MpowerRetriever:
        try:
            check_index_addresses(self.config)
        except MpowerError as e:
            raise PortError("config", e.message) from None      # 색인만 쓰지 않음 (이름으로 찾기는 그대로)
        await self._open_mpower_store(scope=scope)
        retrieve = self.config.get("retrieve", {})
        return MpowerRetriever(gate=self.mpower, store=self.mpower_store, embedder=self.embedder, reranker=self.reranker,
                               branch_limit=retrieve.get("branch_limit", 30), rrf_k=retrieve.get("rrf_k", 60),
                               candidates=retrieve.get("candidates", 30))

    def _mpower_db_name(self, scope:str)->str:
        return f'{self._index_db_prefix()}_{scope}'

    def _index_db_prefix(self)->str:
        return self.config.get("mpower", {}).get("index_db", "deepagent_mpower")

    #------------------------------------------------------------------
    # 사용자마다 다른 DB (FR-010) => 거르는 조건을 빠뜨려도 다른 사람의 색인이 섞일 수 없다
    # -in : scope = 'a1b2c3d4e5f60718' (커넥터가 준, 서버 + 사용자를 가리키는 값)
    #------------------------------------------------------------------
    async def _open_mpower_store(self, scope:str):
        db_name = self._mpower_db_name(scope=scope)
        check_db_name(db_name)
        if self.mpower_store is not None:
            if self.mpower_store.db_name == db_name:
                return
            await self.mpower_store.aclose()
        self.mpower_store = MongoMpowerStore(uri=index_mongo_uri(self.config), db=db_name,
                                             num_candidates=self.config.get("retrieve", {}).get("num_candidates", 300))

    async def aclose(self):
        await self.mpower.disconnect()                  # 로그아웃하고 세션을 버림
        self.parser.close()
        await self.embedder.aclose()
        await self.reranker.aclose()
        await self.store.aclose()
        if self.mpower_store is not None:
            await self.mpower_store.aclose()
