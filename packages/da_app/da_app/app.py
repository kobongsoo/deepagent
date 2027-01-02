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
import asyncio
import os
from typing import Callable

from da_adapters import (HookRunner, ImageModelChecker, JevJudge, LlmFieldReader, LlmSurveyAsker, MongoDocStore, MongoMpowerStore, MpowerUseLog, StructDocParser, UnavailableGradeChecker, UnavailableImageChecker,
                         SqliteFieldStore, UniIndexer, UniSearch, UniStore, VideoSceneReader, VllmEmbedder, VllmReranker, VolumeStore,
                         drop_mpower_databases, find_mpower_databases)
from da_core import ConfigError, MpowerError, PortError, name_key
from da_index import Indexer, MpowerIndexer, MpowerIndexPlan
from da_retrieve import MpowerRetriever, Retriever

from .worklog_setup import WorkDesk                     # [bong][2027-01-02] DA-052
from .care_setup import MailDesk                       # [bong][2027-01-02] DA-050
from .audio_desk import AppAudioDesk              # [bong][2027-01-02] DA-049
from .image_desk import AppImageDesk              # [bong][2027-01-01] DA-045
from .config import EVAL_MEMORY_ENV, av_settings, check_db_name, check_provenance_settings, hooks_settings, media_settings, scan_settings, store_backend, uni_store_settings, volume_settings
from .grade_setup import make_grade_checker
from .parse_issues import ParseIssueBook
from .scan_record import RecordingScanner
from .memory_file import load_memory, memory_settings, read_memory_file
from .mpower_answer import IndexedReader
from .mpower_reader import ConnectorReader
from .mpower_setup import check_index_addresses, check_index_ready, check_text_stays_inside, index_mongo_uri, is_internal_address
from .policy import arg_constraints
from .registry import block_infos, load_blocks

__all__ = ["App", "PUBLIC_GROUP", "view_groups", "mpower_connection_key", "is_mpower_connection_changed", "next_read_connection", "stream_enabled"]

PUBLIC_GROUP = "all"            # 모두가 볼 수 있는 문서의 그룹


#----------------------------------------------------------------------
# [bong][2026-12-23] 답을 만들어지는 대로 보일지 (DA-019) => 터미널 · 웹 화면만 봄
# -in : config = 설정 ([agent].stream_answer, 적지 않았으면 켬)
# -out: bool (true · false 가 아니면 ConfigError)
#----------------------------------------------------------------------
def stream_enabled(config:dict)->bool:
    value = config.get("agent", {}).get("stream_answer", True)
    if not isinstance(value, bool):
        raise ConfigError(f'[agent].stream_answer 는 true · false 여야 합니다 (지금 값: {value})')
    return value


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


#----------------------------------------------------------------------
# [bong][2027-01-01] 차트 · 그림 · 도식까지 넣는 변환 만들기 (문서중앙화 저장용, DA-009 US17)
# => 내 PC에 저장할 때(create_document)와 같은 그림 폴더 · 파워포인트 양식을 씀
# -in : create = 설정 [tools.create] (레시피의 양식을 더한 사본일 수 있음), notify = 알림 함수
# -out: 함수 (이름, Markdown 글) → 파일 내용
#----------------------------------------------------------------------
def _make_rich_writer(create:dict, notify:Callable[[str], None]):

    def write_rich_file(name:str, text:str)->bytes:
        from da_tool_document.create_block import _made_pictures   # 저장할 때만 필요해 여기서 import
        from da_tool_document.office_writer import ContentError, write_file
        from da_tool_document.pptx_extras import TURN_PICTURES, PictureFinder
        # 1) 이 대화에 붙인 그림 · 방금 만든 그림 · 설정한 폴더의 그림만
        finder = PictureFinder(pictures={**_made_pictures(), **TURN_PICTURES.get()}, folders=create.get("picture_dirs", []))
        # 2) 파워포인트 양식 (못 쓰면 알리고 기본 디자인)
        design = None
        setting = create.get("pptx_design", "")
        if setting != "" and name.lower().endswith(".pptx"):
            from da_tool_document.pptx_design import open_design
            values = {"file": setting} if isinstance(setting, str) else setting
            try:
                design = open_design(path=os.path.expanduser(values["file"]), body=values.get("body", 0))
            except ContentError as e:
                notify(f'[주의] 파워포인트 양식을 쓸 수 없어 기본 모양으로 만듭니다: {e}')
        return write_file(name=name, text=text, finder=finder, design=design)

    return write_rich_file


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
        # [bong][2026-12-24] 저장 방식 고르기 (UI-001 1단계) => "uni" 면 색인 · 검색을 UNI-INDEX 라이브러리가 함
        self.is_uni = store_backend(config) == "uni"
        if self.is_uni:
            self.store = self._make_uni_store()
            place = uni_store_settings(config)
            if place["type"] == "sqlite":                   # [bong][2026-12-29] 뽑아 저장한 값은 색인 파일 옆에. 기능을 꺼도 문서를 지우면 값도 지워지게 늘 이어 둠 (DA-035)
                self.store.fields = SqliteFieldStore(path=place["path"].removesuffix(".db") + ".fields.sqlite", documents=self.store)
        else:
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

        self.survey_lock = asyncio.Lock()                              # [bong][2027-01-02] 문서 훑기는 한 번에 하나 (DA-053)
        self.hooks_settings = hooks_settings(config)                   # [bong][2026-12-30] 도구 호출 훅 (DA-037)
        self.volume_settings = volume_settings(config)                 # [bong][2026-12-29] 대량 열람 확인 (DA-036)
        self.check_provenance = check_provenance_settings(config)      # [bong][2026-12-25] 저장할 이름 · 폴더의 출처를 볼지 (DA-023)
        self.grade_checker = make_grade_checker(config)     # [bong][2026-12-23] 저장 전 등급 검사 (꺼져 있으면 None, DA-015)
        # [bong][2026-12-23] 이미 있는 문서의 등급 확인 도구가 쓸 검사기 => 주소 · 키는 같고 더 길게 봄 (DA-018)
        grade_tool = config["tools"].get("grade", {})
        self.document_grade_checker = make_grade_checker(config, max_chunks=grade_tool.get("max_chunks", 20),
                                                         total_timeout_sec=grade_tool.get("total_timeout_sec", 20))
        if self.document_grade_checker is None:
            self.document_grade_checker = UnavailableGradeChecker(reason="등급 검사가 꺼져 있음")

        # [bong][2026-12-30] 파일 안전 검사 (꺼져 있으면 None, DA-039)
        self.scan_settings = scan_settings(config)
        self.file_scanner = None
        if self.scan_settings["enabled"]:
            from da_scan import LocalFileScanner            # 켰을 때만 olefile 이 필요

            self.file_scanner = LocalFileScanner(settings=self.scan_settings)

        # 2) 블록
        if self.is_uni:                                     # [bong][2026-12-24] UI-001 1단계
            self.indexer = UniIndexer(store=self.store, scanner=self.scanner_for("index"))
        else:
            self.indexer = Indexer(parser=self.parser, embedder=self.embedder, store=self.store,
                                   extensions=config["index"]["extensions"], scanner=self.scanner_for("index"))
        # [bong][2026-12-21] 관련 판정 서버 (DA-001 T020c) => 주소가 비었으면 만들지 않음
        jev = config.get("jev", {})
        self.judge = None
        if jev.get("url", ""):
            self.judge = JevJudge(url=jev["url"], timeout_sec=jev.get("timeout_sec", 10))
        if self.is_uni:                                     # [bong][2026-12-24] UI-001 1단계
            self.retriever = UniSearch(store=self.store, judge=self.judge)
        else:
            self.retriever = Retriever(store=self.store, embedder=self.embedder, reranker=self.reranker,
                                       branch_limit=retrieve.get("branch_limit", 30), rrf_k=retrieve.get("rrf_k", 60),
                                       candidates=retrieve.get("candidates", 30), judge=self.judge)

    #------------------------------------------------------------------
    # [bong][2026-12-24] UNI-INDEX 저장소 만들기 (UI-001 1단계) => 서버 주소 · 파서 · 검색 값은 지금 설정을 그대로 넘김
    # -out: UniStore (저장할 곳은 uni_store_settings 가 정함. 이름은 [mongo].db 를 따르므로 --db 로 바꾸는 것도 그대로 됨)
    #------------------------------------------------------------------
    def _make_uni_store(self)->UniStore:
        config = self.config
        uni = config["store"]["uni"]
        embed = config["embed"]
        rerank = config["rerank"]
        parser = config["parser"]
        retrieve = config.get("retrieve", {})
        options = {
            "embed": {"url": embed["url"], "model": embed["model"], "dim": embed["dim"],
                      "batch": embed.get("batch", 32), "timeout_sec": embed.get("timeout_sec", 120)},
            "rerank": {"url": rerank["url"], "model": rerank["model"], "timeout_sec": rerank.get("timeout_sec", 30)},
            "parser": {"lib_path": parser["lib_path"], "min_version": parser["min_version"], "chunk": parser.get("chunk", {})},
            "extensions": config["index"]["extensions"],
            "search": {"branch_limit": retrieve.get("branch_limit", 30), "rrf_k": retrieve.get("rrf_k", 60),
                       "candidates": retrieve.get("candidates", 30)}}
        # 도면 · 사진 (2단계). 꺼져 있으면 넘기지 않음 => 문서만 색인
        media = media_settings(config)
        if media is not None:
            command = [media["worker_python"], media["worker"]]
            if media.get("dwg2dxf", ""):
                command += ["--dwg2dxf", media["dwg2dxf"]]
            options["media"] = {
                "embed": {"url": media["url"], "model": media["model"], "dim": media["dim"], "batch": media.get("batch", 8),
                          "timeout_sec": media.get("embed_timeout_sec", 120)},
                "worker": {"command": command, "timeout_sec": media.get("timeout_sec", 120)},
                "extensions": media.get("extensions", [])}
        # [bong][2026-12-24] 음성 · 동영상 (3단계)
        av = av_settings(config)
        if av is not None:
            options["media"]["av"] = {
                "worker": {"command": [media["worker_python"], av["worker"], "--ffmpeg", av["ffmpeg"]], "timeout_sec": av.get("timeout_sec", 1800)},
                "transcribe": {"url": av["stt_url"], "model": av["stt_model"], "language": av.get("language", ""), "timeout_sec": av.get("stt_timeout_sec", 120)},
                "extensions": av.get("extensions", [])}
        # [bong][2026-12-24] 파일 하나 말고 MongoDB · Qdrant 서버에도 둘 수 있음 (UI-002)
        return UniStore(lib_path=uni["lib_path"], db_name=config["mongo"]["db"], store=uni_store_settings(config), options=options)

    #------------------------------------------------------------------
    # [bong][2026-12-27] 동영상 장면 읽개 (DA-030) => 켜 두었을 때만 만듦
    # -out: VideoSceneReader | None
    #------------------------------------------------------------------
    def make_scene_reader(self)->VideoSceneReader | None:
        look = self.config["tools"].get("media", {}).get("look", {})
        if not self.is_uni or look.get("enabled") is not True:
            return None
        llm = self.config["llm"]
        return VideoSceneReader(ffmpeg=av_settings(self.config)["ffmpeg"], base_url=llm["base_url"], model=llm["model"], api_key=llm.get("api_key", ""),
                                frames=look["frames"], max_side=look["max_side"], span_sec=look["around_sec"], timeout_sec=look["timeout_sec"])

    #------------------------------------------------------------------
    # [bong][2027-01-02] 만든 음성을 되받아 적어 살펴보기 (DA-049 US3) => 주소가 사내인지는 config.py 가 이미 봄
    # -out: 되받아 적는 것 | None = 꺼짐
    #------------------------------------------------------------------
    def make_audio_hearer(self):
        settings = self.config["tools"].get("audio", {})
        if "audio" not in self.config["tools"]["enabled"] or settings.get("check") is not True:
            return None
        from da_tool_audio import Hearer
        return Hearer(url=settings["stt_url"], model=settings["stt_model"], ffmpeg=settings["ffmpeg"])

    #------------------------------------------------------------------
    # [bong][2027-01-01] 다 그린 그림 살펴보기 (DA-045 US5) => 그림은 이 컴퓨터나 사내 주소의 모델로만 보냄 (FR-019)
    # -out: 살펴보개 | None = 꺼짐
    #------------------------------------------------------------------
    def make_image_checker(self)->ImageModelChecker | UnavailableImageChecker | None:
        is_on = "image" in self.config["tools"]["enabled"] and self.config["tools"].get("image", {}).get("check") is True
        if not is_on:
            return None
        llm = self.config["llm"]
        if not is_internal_address(url=llm["base_url"], internal_hosts=self.config.get("mpower", {}).get("internal_hosts", [])):
            return UnavailableImageChecker(reason="모델 주소가 이 컴퓨터나 사내가 아니라 그림을 보내지 않음")
        return ImageModelChecker(base_url=llm["base_url"], model=llm["model"], api_key=llm.get("api_key", ""))

    #------------------------------------------------------------------
    # [bong][2026-12-28] 서식 문서 항목 추출에 줄 포트 (DA-031) => 켜져 있을 때만. 주소가 사내인지는 config.py 가 이미 봄
    # -out: {'field_reader': …, 'extract_desk': …} | {}
    #------------------------------------------------------------------
    def make_extract_ports(self)->dict:
        if "extract" not in self.config["tools"]["enabled"]:
            return {}
        from da_tool_extract.filters import FieldFinder         # [bong][2026-12-29] DA-035
        from .extract_desk import AppExtractDesk
        settings = self.config["tools"]["extract"]
        llm = self.config["llm"]
        reader = LlmFieldReader(base_url=llm["base_url"], model=llm["model"], api_key=llm.get("api_key", ""),
                                json_mode=settings.get("json_mode", "auto"))
        ports = {"field_reader": reader, "extract_desk": AppExtractDesk(settings=settings, notify=self.notify)}
        # [bong][2026-12-29] 뽑은 값을 색인에 저장 · 조건으로 찾기 (DA-035)
        if settings["index"]["enabled"]:
            ports["field_index"] = self.store.fields if self.is_uni else self.store
            ports["field_finder"] = FieldFinder(store=ports["field_index"], facts=ports["extract_desk"])
        return ports

    #------------------------------------------------------------------
    # [bong][2027-01-02] 문서 전체 훑기에 줄 포트 (DA-053). 주소가 사내인지는 config.py 가 이미 봄
    # => 읽는 자리(turn_lock)는 에이전트가 달라도 하나 : 한 번에 하나만 훑음
    #------------------------------------------------------------------
    def make_survey_ports(self)->dict:
        from .survey_desk import AppSurveyDesk

        settings = self.config["tools"]["survey"]
        llm = self.config["llm"]
        desk = AppSurveyDesk(settings=settings, notify=self.notify, parser=self.parser, doc_search=self.retriever, store=self.store,
                             groups=view_groups(self.config.get("acl", {}).get("groups", [PUBLIC_GROUP])), turn_lock=self.survey_lock,
                             file_scanner=self.scanner_for("read"))
        return {"survey_desk": desk, "survey_asker": LlmSurveyAsker(base_url=llm["base_url"], model=llm["model"], api_key=llm.get("api_key", ""))}

    # 켜진 도구 블록 불러오기
    # [bong][2026-12-21] -option : without = 빼고 불러올 블록 이름 (예약 실행에서 문서중앙화 빼기, DA-011)
    # [bong][2026-12-31] -option : tools_config = 바꿔 쓸 [tools] 사본 (레시피의 양식을 더한 것, DA-044)
    def load_blocks(self, without:list[str] | None=None, read_only:bool=False, tools_config:dict | None=None, mail_desk=None, work_desk=None)->list:      # [bong][2027-01-02] mail_desk = 메일 레시피일 때만 (DA-050)
        if tools_config is None:
            tools_config = self.config["tools"]
        if read_only:                                       # [bong][2027-01-02] 예약 실행 · MCP 서버에는 문서 훑기를 주지 않음 (DA-053 FR-020)
            without = [*(without or []), "survey"]
        if without:
            enabled:list = []
            for name in tools_config.get("enabled", []):
                if name not in without:
                    enabled.append(name)
            tools_config = {**tools_config, "enabled": enabled}            # 설정 사본만 바꿈 (원래 설정은 그대로)
        # [bong][2026-12-27] 예약 실행 · MCP 서버에는 동영상 장면 보기를 주지 않음 (DA-030 FR-014)
        if read_only and "media" in tools_config:
            tools_config = {**tools_config, "media": {**tools_config["media"], "look": {"enabled": False}}}
        # [bong][2026-12-28] 표 저장 도구도 주지 않음 (DA-031 FR-012)
        if read_only and "extract" in tools_config:
            tools_config = {**tools_config, "extract": {**tools_config["extract"], "can_save": False, "can_save_fields": False}}      # [bong][2026-12-29] 색인에 저장도 (DA-035)
        ports = {"doc_search": self.retriever, "doc_indexer": self.indexer, "doc_parser": self.parser,
                 "mpower": self.mpower_reader, "mpower_saver": self.mpower, "file_writer": _write_file,
                 "rich_file_writer": _make_rich_writer(create=tools_config.get("create", {}), notify=self.notify),       # [bong][2027-01-01] DA-009 US17
                 "audio_desk": AppAudioDesk(doc_search=self.retriever), "audio_hearer": self.make_audio_hearer(),      # [bong][2027-01-02] DA-049
                 "image_desk": AppImageDesk(), "image_checker": self.make_image_checker(),      # [bong][2027-01-01] DA-045
                 "grade_checker": self.document_grade_checker,
                 "file_scanner": self.scanner_for("read") if self.scan_settings["check_read"] else None}      # [bong][2026-12-30] DA-039
        if mail_desk is not None:
            ports["mail_desk"] = mail_desk
        if work_desk is not None:                           # [bong][2027-01-02] DA-052
            ports["work_desk"] = work_desk
        if self.is_uni:                                     # [bong][2026-12-24] 도면 · 사진 찾기 (UI-001 2단계)
            ports["media_search"] = self.retriever
            ports["scene_reader"] = self.make_scene_reader()        # [bong][2026-12-27] DA-030
        if "survey" in tools_config.get("enabled", []):     # [bong][2027-01-02] DA-053
            ports.update(self.make_survey_ports())
        if "extract" in self.config["tools"]["enabled"]:    # [bong][2026-12-28] DA-031. [bong][2026-12-29] 추출 블록을 빼고 불러도 검색 도구의 조건 인자가 씀 (DA-035)
            ports.update(self.make_extract_ports())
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
    # [bong][2026-12-23] -option : use_memory = True 면 사용자 지침 파일을 질문마다 읽음 (DA-016)
    #           => 기본은 끔 : 평가 스크립트가 이 함수를 부르므로, 재는 사람의 지침이 점수에 섞이지 않게. 사람이 쓰는 명령만 켬
    # [bong][2026-12-23] -option : recipe = Recipe (DA-013) => 그 레시피에 적힌 도구만 가진 에이전트
    def make_agent(self, approver=None, read_only:bool=False, without:list[str] | None=None, checkpointer=None,
                   use_memory:bool=False, recipe=None, model_slots=None, shows_pictures:bool=False, collect_tool_texts:bool=False):
        from da_agent import DocAgent, make_chat_model      # 불러오는 데 시간이 걸려 질문할 때만 import
        from da_agent.rag_answer import RAG_TOOLS

        llm = self.config["llm"]
        settings = dict(self.config.get("agent", {}))
        tools_config = self._with_recipe_form(recipe)           # [bong][2026-12-31] 레시피 폴더의 양식을 더한 설정 사본 (DA-044 FR-045)
        # [bong][2026-12-29] 정책의 저장 인자 제약 (DA-034, 정책이 없으면 {}) => 레시피의 양식도 실제 형식으로 검사하게 같은 사본을 봄
        settings["arg_constraints"] = arg_constraints({**self.config, "tools": tools_config})
        if read_only:
            settings["read_only"] = True                        # [bong][2026-12-21] DA-011
        if collect_tool_texts:
            settings["collect_tool_texts"] = True              # [bong][2026-12-31] 레시피 시험 때만 : 읽기 도구가 돌려준 글을 결과에 담음 (DA-044)
        settings["shows_pictures"] = shows_pictures             # [bong][2026-12-29] 답 아래에 미리보기 그림을 붙이는 화면인지 (DA-024 FR-025)
        if recipe is not None:
            from .recipes.store import fit_optional_tools, is_mail_recipe, is_work_recipe
            recipe = fit_optional_tools(config=self.config, recipe=recipe, is_usable=not read_only)      # [bong][2027-01-01] DA-045 US6
            settings["recipe"] = {"name": recipe.name, "steps": recipe.steps, "allowed_tools": recipe.allowed_tools,
                                  "needs_source": recipe.needs_source, "cover_picture": recipe.cover_picture}              # [bong][2027-01-01] DA-009 US15 · US16
            # 답 전용 단계는 검색 도구만 쓰는 레시피에만 (저장 · 다른 도구를 쓰는 레시피는 에이전트가 끝까지 함)
            is_search_recipe = set(recipe.allowed_tools) <= RAG_TOOLS
            uses_writer = settings.get("rag_answer", False) and settings.get("recipe_rag_answer", False) and is_search_recipe
            # 끊기(cut_draft)는 끔 => 도구를 부르기 전에 말이 긴 레시피에서 남은 단계를 건너뛰지 않게
            settings.update({"rag_answer": uses_writer, "revise_answer": False, "cut_draft": False})
            # 쓸 도구가 없는 블록은 만들지 않음
            without = list(without or [])
            for name, info in block_infos(self.config["tools"]).items():
                if not any(spec.name in recipe.allowed_tools for spec in info.tools):
                    without.append(name)
        # [bong][2027-01-02] 메일을 읽는 레시피 (DA-050) => 메일 도구 둘만 있는 에이전트. 보통 설정의 [tools].enabled 에는 넣지 않음
        mail_desk = None
        if recipe is not None and is_mail_recipe(recipe):
            mail_desk, without, tools_config = MailDesk(self.config), [], {"enabled": ["mail"], "mail": {"block": "da_mail.block:MailToolBlock"}}
        work_desk = None                                    # [bong][2027-01-02] 장부를 읽는 레시피 (DA-052) => 장부 도구 하나만
        if recipe is not None and is_work_recipe(recipe):
            work_desk, without, tools_config = WorkDesk(self.config), [], {"enabled": ["worklog"], "worklog": {"block": "da_worklog.block:WorkToolBlock"}}
        blocks = self.load_blocks(without=without, read_only=read_only, tools_config=tools_config, mail_desk=mail_desk, work_desk=work_desk)
        volume = self._make_volume_guard()
        agent = DocAgent(model=make_chat_model(llm), blocks=blocks, settings=settings,
                        notify=self.notify, approver=approver, concurrency=llm.get("concurrency", 2),
                        checkpointer=checkpointer, grade_checker=self.grade_checker,
                        read_memory=self._memory_reader(use_memory=use_memory),
                        check_provenance=self.check_provenance,          # [bong][2026-12-25] DA-023
                        hooks=self.make_hook_gate(),                     # [bong][2026-12-30] DA-037
                        volume=volume,                                   # [bong][2026-12-29] DA-036
                        model_slots=model_slots)                # [bong][2026-12-24] 함께 쓸 동시 호출 자리 (DA-013 2단계)
        for loaded in blocks:                               # [bong][2027-01-02] 훑기는 대량 열람 확인과 모델 자리도 봄 (DA-053)
            if loaded.info.name == "survey":
                loaded.block.desk.join(volume=volume, slots=agent.model_slots)
        return agent

    #------------------------------------------------------------------
    # [bong][2026-12-31] 레시피의 양식을 더한 [tools] 사본 (DA-044 FR-045) => 사용자가 설정 파일을 고치지 않아도 되게
    # => 양식을 쓰는 레시피에는 그 양식만 보임 (다른 등록 양식으로 새지 않게)
    # => 만들기로 생긴 레시피는 고르지 않은 등록 양식을 아예 못 봄. 손으로 쓴 레시피는 설정 그대로
    #------------------------------------------------------------------
    def _with_recipe_form(self, recipe)->dict:
        tools = self.config["tools"]
        if recipe is None or "create" not in tools:
            return tools
        if recipe.strips_citations:                      # [bong][2026-12-31] 저장하는 글에서 근거 번호를 뺌
            tools = {**tools, "create": {**tools["create"], "strip_citations": True}}
        if len(recipe.design) > 0:                       # [bong][2026-12-31] 고른 파워포인트 양식 (DA-009 US9) => 다른 형식으로 저장되지 않게
            return {**tools, "create": {**tools["create"], "templates": {}, "pptx_design": recipe.design, "extensions": [".pptx"]}}
        if recipe.form_path == "":
            hides_registered = recipe.is_made and len(tools["create"].get("templates", {})) > 0
            return {**tools, "create": {**tools["create"], "templates": {}}} if hides_registered else tools
        templates = {"양식": {"file": recipe.form_path, "required": recipe.form_required}}
        if len(recipe.form_layout) > 0:                  # [bong][2026-12-31] 표 · 고르기가 있는 빈 양식 (US9)
            templates["양식"]["layout"] = recipe.form_layout
        return {**tools, "create": {**tools["create"], "templates": templates}}

    # [bong][2026-12-30] 도구 호출 훅 만들기 (DA-037) => 꺼져 있거나 적힌 훅이 없으면 None (외부 명령을 하나도 돌리지 않음)
    def make_hook_gate(self):
        from da_agent.hooks import HookGate

        settings = self.hooks_settings
        if not settings["enabled"] or len(settings["specs"]) == 0:
            return None
        return HookGate(specs=settings["specs"], runner=HookRunner(folder=settings["folder"]), max_arg_chars=settings["max_arg_chars"], notify=self.notify)

    #------------------------------------------------------------------
    # [bong][2026-12-29] 대량 열람 확인 만들기 (DA-036) => 꺼져 있으면 None (집계 파일도 생기지 않음)
    #------------------------------------------------------------------
    def _make_volume_guard(self):
        from da_agent import VolumeGuard

        settings = self.volume_settings
        if not settings["enabled"]:
            return None
        store = VolumeStore(folder=self.config.get("trace", {}).get("dir", "logs"))
        return VolumeGuard(store=store, daily_reads=settings["daily_reads"], count_tools=settings["count_tools"], work_hours=settings["hours"],
                           allow_scheduled_off_hours=settings["allow_scheduled_off_hours"])

    # 지침을 읽는 함수 고르기 (읽지 않을 때는 None)
    def _memory_reader(self, use_memory:bool):
        settings = memory_settings(self.config)                     # 설정이 틀렸으면 시작할 때 알림
        eval_path = os.environ.get(EVAL_MEMORY_ENV, "")
        if use_memory:
            return lambda: load_memory(self.config)
        if eval_path != "":                                         # deepagent eval --memory 파일
            return lambda: read_memory_file(path=eval_path, max_chars=settings["max_chars"])
        return None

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

    # [bong][2026-12-29] 지금 로그인한 사람의 색인 문서들 (DA-033) => 색인을 허락한 연결에서만. 허용 화면을 열지 않음
    async def my_mpower_documents(self)->dict[str, dict]:
        await self._open_my_index()
        return await self.mpower_store.list_documents()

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

    # [bong][2026-12-30] 기록까지 하는 검사기 (꺼져 있으면 None, DA-039) -in : source = 'index' | 'read' | 'web'
    def scanner_for(self, source:str):
        if self.file_scanner is None:
            return None
        return RecordingScanner(scanner=self.file_scanner, book=ParseIssueBook(self.config), source=source, notify=self.notify)

    async def aclose(self):
        if self.file_scanner is not None:               # [bong][2026-12-30] DA-039
            self.file_scanner.close()
        await self.mpower.disconnect()                  # 로그아웃하고 세션을 버림
        self.parser.close()
        if self.grade_checker is not None:
            await self.grade_checker.aclose()
        await self.document_grade_checker.aclose()
        await self.embedder.aclose()
        await self.reranker.aclose()
        await self.store.aclose()
        if self.mpower_store is not None:
            await self.mpower_store.aclose()
