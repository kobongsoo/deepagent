#----------------------------------------------------------------------
# 문서중앙화 색인 시험 — 가짜 커넥터 · 메모리 저장소로 (DA-006 US1, FR-001 · 002 · 010 · 011 · 016 · 019)
# - 무엇을 볼 수 있고 읽을 수 있는지 서버에 묻는 일은 커넥터 프로젝트에서 시험한다 (DA-007)
#----------------------------------------------------------------------
import asyncio
import os
import tempfile
import unicodedata

import pytest

from da_adapters import ConnectorHome, is_local_mongo
from da_app import app as app_module
from da_app import cli, mpower_reader, mpower_setup
from da_app.config import load_config
from da_app.mpower_reader import ConnectorReader
from da_core import MpowerError
from da_index import MpowerIndexer
from fake_connector import DirectSource, FakeConnector, Person, file, make_scope
from fakes import FakeEmbedder, FakeParser, FakeStore


# 가짜 커넥터 (로그인까지 된 상태)
@pytest.fixture
def server(tmp_path):
    fake = FakeConnector(tmp_path / "home")
    fake.user = "hong"
    yield fake
    fake.close()


# 시험이 끝났을 때 받은 원본이 하나도 남지 않았는지 늘 확인
@pytest.fixture(autouse=True)
def no_temp_left(tmp_path, monkeypatch):
    temp_root = tmp_path / "temp"
    temp_root.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(temp_root))
    yield
    assert os.listdir(temp_root) == []


#######################################################################################################
# 색인기 — 가짜 커넥터에서 바로 받는 포트로
#######################################################################################################
class Work:
    def __init__(self, server):
        self.source = DirectSource(server)
        self.store = FakeStore(allow_field="folder_key")
        self.embedder = FakeEmbedder()
        self.lines:list = []
        self.indexer = MpowerIndexer(source=self.source, parser=FakeParser(), embedder=self.embedder, store=self.store,
                                     extensions=[".txt"], max_file_mb=1)

    async def plan(self, text="신제품 기획"):
        return await self.indexer.make_plan(await self.source.index_list(text))

    async def run(self, text="신제품 기획"):
        return await self.indexer.run(plan=await self.plan(text), on_progress=self.lines.append)


    async def sync(self):
        plan = await self.indexer.plan_sync()
        return None if plan is None else await self.indexer.run(plan=plan, on_progress=self.lines.append)


@pytest.fixture
def work(server):
    return Work(server)


async def test_index_then_skip(server, work):
    plan = await work.plan()
    assert (len(plan.todo), plan.done_count, plan.excluded) == (3, 0, {"지원하지 않는 형식": 1})
    assert work.store.documents == {} and server.downloads() == []       # 계획만으로는 아무것도 받거나 저장하지 않음
    report = await work.run()
    assert (report.total, report.added, report.stopped, report.failed) == (3, 3, "", [])
    assert sorted(server.downloads()) == ["F1", "F11", "F2"] and len(work.lines) == 3
    assert work.store.lock_owner == ""

    server.reset_count()
    report = await work.run()
    assert (report.skipped, report.added, server.downloads()) == (3, 0, [])


# [bong][2026-12-24] 이름이 자모로 풀려(NFD) 와도 파서가 받는 임시 파일 이름은 합친 글자 => 60자 자르기에서 제목이 일찍 잘리지 않게
async def test_decomposed_name_is_not_cut_early(server, work, monkeypatch):
    long_name = "신제품기획원가분석결과보고서" * 2            # 28자, 자모로 풀면 60자가 넘음
    server.file("F1").change(name=unicodedata.normalize("NFD", f'{long_name}.txt'))
    parsed_names:list = []
    original_parse = work.indexer.parser.parse

    async def remember_name(path):
        parsed_names.append(os.path.basename(path))
        return await original_parse(path)
    monkeypatch.setattr(work.indexer.parser, "parse", remember_name)
    await work.run()
    assert f'{long_name}.txt' in parsed_names


# 저장하는 칸은 정해진 것뿐 => 권한 · 사용자 · 서버 주소가 들어가면 실패 (FR-002)
async def test_saved_columns(server, work):
    await work.run()
    document = next(iter(work.store.documents.values()))
    chunk = next(iter(work.store.chunks.values()))[0]
    assert set(document) == {"_id", "title", "name", "folder_path", "folder_key", "file_id", "size", "format", "status", "error",
                             "fingerprint", "index_hash", "chunks", "warnings", "indexed_at", "roots"}
    assert set(chunk) == {"_id", "doc_id", "doc_title", "no", "section_id", "path", "page_from", "page_to", "tokens", "text",
                          "body_hash", "folder_key", "file_id", "rev", "embedding"}
    saved = repr(work.store.documents) + repr(work.store.chunks) + repr(work.store.texts)
    for word in ["SECRET", "hong", "홍길동", "김철수", "127.0.0.1", "ACL"]:
        assert word not in saved


def change_content(server):
    server.file("F1").change(text="원가는 200원이다.")


@pytest.mark.parametrize("change", [
    change_content,
    lambda server: server.file("F1").change(updated="2026-12-19"),
    lambda server: server.file("F1").change(name="원가분석_최종.txt")])
async def test_only_changed_file_is_read_again(server, work, change):
    await work.run()
    change(server)
    server.reset_count()
    report = await work.run()
    assert (report.updated, report.added, report.skipped, server.downloads()) == (1, 0, 2, ["F1"])
    document = next(row for row in work.store.documents.values() if row["file_id"] == "F1")
    assert document["folder_key"] == f'0:{server.file("F1").folder_id}'
    assert len(work.store.documents) == 3


# [bong][2026-12-19] 위치만 바뀌었으면 받지 않고 폴더만 고침 (T012)
async def test_moved_file_is_not_read_again(server, work):
    await work.run()
    server.move_file("F1", "P1B")
    server.reset_count()
    report = await work.run()
    assert (report.moved, report.updated, report.skipped, server.downloads()) == (1, 0, 3, [])
    doc_id, document = next((key, row) for key, row in work.store.documents.items() if row["file_id"] == "F1")
    assert (document["folder_key"], document["folder_path"]) == ("0:P1B", "/프로젝트/신제품 기획/회의")
    assert set(row["folder_key"] for row in work.store.chunks[doc_id]) == {"0:P1B"}


async def test_other_index_method_reads_again(work):
    await work.run()
    work.indexer.parser.options = "v2"
    assert (await work.run()).updated == 3


# 끊긴 곳부터 이어서 (tasks T009)
async def test_resume_after_cut(server, work):
    original = work.source.index_file
    count = [0]

    async def cut(folder_key, file_id):
        count[0] += 1
        if count[0] == 2:
            raise MpowerError("network", "통신 실패")
        return await original(folder_key, file_id)
    work.source.index_file = cut
    report = await work.run()
    assert report.added == 1 and "1/3건까지" in report.stopped and "이어서" in report.stopped
    assert work.store.lock_owner == "" and all(row["status"] == "ok" for row in work.store.documents.values())
    work.source.index_file = original
    server.reset_count()
    report = await work.run()
    assert (report.skipped, report.added, len(server.downloads()), report.stopped) == (1, 2, 2, "")


@pytest.mark.parametrize("code", ["session", "denied", "not_connected", "server", "login"])
async def test_connection_problem_stops_all(work, code):
    async def refuse(folder_key, file_id):
        raise MpowerError(code, "안 됨")
    work.source.index_file = refuse
    report = await work.run()
    assert report.stopped != "" and report.failed == [] and work.store.documents == {}


async def test_one_bad_file_does_not_stop(server, work):
    server.file("F1").change(text="깨짐")
    plan = await work.plan()
    server.folder("P1B").change(rights=1)                                # 목록을 받은 뒤 회의 폴더의 읽기 권한이 빠짐
    report = await work.indexer.run(plan=plan)
    assert sorted(row.path.rsplit("/", 1)[1] for row in report.failed) == ["원가분석_v3.txt", "회의록_11월.txt"]
    assert (report.added, report.stopped) == (1, "") and len(work.store.chunks) == 1
    server.folder("P1B").change(rights=15)
    assert (await work.run()).added == 1                                # 다시 하면 안 됐던 것을 새로 해 봄


# 실패했던 파일이 예전 내용으로 돌아와도 다시 해서 '실패' 표시를 지움
async def test_failed_mark_is_cleared(server, work):
    await work.run()
    old_text = server.file("F1").text
    server.file("F1").change(text="깨짐")
    assert len((await work.run()).failed) == 1
    document = next(row for row in work.store.documents.values() if row["file_id"] == "F1")
    assert document["status"] == "failed" and len(work.store.chunks[document["_id"]]) == 2      # 예전 글은 그대로
    server.file("F1").change(text=old_text)
    assert (await work.run()).updated == 1
    document = next(row for row in work.store.documents.values() if row["file_id"] == "F1")
    assert (document["status"], document["error"]) == ("ok", None)


async def test_embedding_down_stops(work):
    work.embedder.is_down = True
    report = await work.run()
    assert "멈춤" in report.stopped and work.store.documents == {} and work.store.lock_owner == ""


async def test_stopping_by_user_leaves_nothing_behind(work):
    started = asyncio.Event()

    async def slow_parse(path):
        assert os.path.isfile(path)
        started.set()
        await asyncio.sleep(60)
    work.indexer.parser.parse = slow_parse
    task = asyncio.create_task(work.run())
    await started.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert work.store.lock_owner == "" and work.store.documents == {}     # 원본이 지워졌는지는 no_temp_left 가 봄


async def test_size_limit_and_temp_files(server, work):
    server.file("F1").change(size=2 * 1024 * 1024)
    server.file("F2").change(name="~$회의록.txt")
    plan = await work.plan()
    assert plan.excluded == {"1MB 보다 큼": 1, "지원하지 않는 형식": 2} and [item.file_id for item in plan.todo] == ["F11"]


# 저장소는 정한 칸으로만 거른다 (T008)
async def test_store_filters_by_folder(work):
    await work.run()
    assert len(await work.store.vector_search(vector=[1.0, 1.0], allowed=["0:P1A", "0:P1A1", "0:P1B"], limit=50)) == 5
    assert await work.store.text_search(query="원가", allowed=["all", "0:P2"], limit=50) == []


#######################################################################################################
# 저장해도 되는 컴퓨터인지 (FR-016 · 019)
#######################################################################################################
@pytest.mark.parametrize("uri, expected", [
    ("mongodb://127.0.0.1:27017/?directConnection=true", True), ("mongodb://u:p%40x@localhost:27018", True), ("mongodb://[::1]:27017", True),
    ("mongodb://10.0.0.5:27017", False), ("mongodb://127.0.0.1:1,10.0.0.5:2/", False), ("mongodb+srv://localhost/", False),
    ("mongodb://127.0.0.1@evil.example/", False), ("", False)])
def test_local_mongo(uri, expected):
    assert is_local_mongo(uri) is expected


# 모두 갖춘 설정
@pytest.fixture
def good_config(monkeypatch):
    config = load_config()
    config["store"]["backend"] = "mongo"        # [bong][2026-12-24] 이 컴퓨터의 설정이 "uni" 여도 가짜 MongoDB 로 시험 (UI-002)
    config["mongo"]["db"] = "deepagent"                                 # 이 컴퓨터 설정의 DB 이름과 관계없이
    config["mpower"].update(index_mongo_uri="mongodb://u:p@127.0.0.1:27018/", internal_hosts=[])
    config["embed"]["url"], config["rerank"]["url"] = "http://10.1.1.1:1/v1", "http://10.1.1.1:2/v1"
    state = {"open": False, "disk": True}

    async def opens(uri):
        assert uri == config["mpower"]["index_mongo_uri"]
        return state["open"]
    monkeypatch.setattr(mpower_setup, "opens_without_login", opens)
    monkeypatch.setattr(mpower_setup, "is_disk_encrypted", lambda path: state["disk"])
    return config, state


async def test_ready_only_when_everything_is_safe(good_config):
    config, state = good_config
    await mpower_setup.check_index_ready(config)
    cases = [(config["embed"], "url", "https://api.example.com/v1", "임베딩"), (config["rerank"], "url", "https://api.example.com/v1", "리랭커"),
             (config["mpower"], "index_mongo_uri", "mongodb://10.0.0.5/", "이 컴퓨터에 있지 않아"), (state, "open", True, "로그인 없이"),
             (state, "disk", False, "암호화되어 있지 않아"), (state, "disk", None, "알 수 없어")]
    config["mpower"]["allow_external_llm"] = True                       # 모델을 밖에 두는 허락은 색인에는 통하지 않음
    for section, key, bad_value, message in cases:
        good_value = section[key]
        section[key] = bad_value
        with pytest.raises(MpowerError, match=message):
            await mpower_setup.check_index_ready(config)
        section[key] = good_value


#######################################################################################################
# /mpower index — 처음부터 끝까지
#######################################################################################################
class Keyboard:
    def __init__(self, answers):
        self.answers = answers

    def isatty(self):
        return True

    def readline(self):
        return self.answers.pop(0)


@pytest.fixture
def chat(server, good_config, monkeypatch, capsys, tmp_path):
    config, state = good_config
    config["tools"]["enabled"] = ["mpower"]
    config["trace"]["dir"] = str(tmp_path / "logs")
    # [bong][2026-12-22] 정해 둔 응답을 차례로 쓰는 시험이라, 답 전용 단계의 모델 호출이 끼어들지 않게 끔 (DA-001 T020h)
    config["agent"]["rag_answer"] = False
    monkeypatch.setenv("MPOWER_CONNECTOR_HOME", server.home_folder)
    monkeypatch.setattr(cli, "load_config", lambda path: config)
    stores:dict = {}                                                    # DB 이름 → 메모리 저장소
    person = Person()                                                   # 허용 화면 앞의 사람 (색인 칸이 나오면 고름)
    person.connector = server

    def make_store(uri, db, num_candidates=300, allow_field="acl_groups"):
        if db not in stores:
            stores[db] = FakeStore(allow_field=allow_field)
            stores[db].db_name = db

            async def close():
                pass
            stores[db].aclose = close
        return stores[db]
    monkeypatch.setattr(app_module, "MongoDocStore", make_store)
    monkeypatch.setattr(app_module, "MongoMpowerStore",
                        lambda uri, db, num_candidates=300: make_store(uri=uri, db=db, allow_field="folder_key"))

    async def find_databases(uri, prefix):
        return [name for name, store in stores.items() if name.startswith(prefix + "_") and len(store.folders) > 0]
    monkeypatch.setattr(app_module, "find_mpower_databases", find_databases)

    async def drop_databases(uri, prefix):
        names = await find_databases(uri=uri, prefix=prefix)
        for name in names:
            del stores[name]
        return names
    monkeypatch.setattr(app_module, "drop_mpower_databases", drop_databases)

    def make_embedder(**options):
        embedder = FakeEmbedder()

        async def close():
            pass
        embedder.aclose = close
        return embedder
    monkeypatch.setattr(app_module, "VllmEmbedder", make_embedder)

    def make_parser(**options):
        parser = FakeParser()
        parser.close = lambda: None
        return parser
    monkeypatch.setattr(app_module, "StructDocParser", make_parser)
    original_link = mpower_reader.ConnectorLink

    def make_link(**options):
        return original_link(**options, open_browser=person.open_browser)
    monkeypatch.setattr(mpower_reader, "ConnectorLink", make_link)

    def run(*lines, answers=()):
        remaining = list(lines) + ["종료"]
        monkeypatch.setattr("builtins.input", lambda prompt="": remaining.pop(0))
        monkeypatch.setattr("sys.stdin", Keyboard(list(answers)))
        assert cli.main(["chat"]) == 0
        return capsys.readouterr().err
    run.stores, run.person, run.state = stores, person, state
    return run


def test_chat_index(server, chat):
    output = chat('/mpower index "프로젝트/신제품 기획"', answers=["y\n"])
    assert "색인할 파일 3개 (0.0MB)" in output and "이 컴퓨터에 저장됩니다" in output and "회사의 허락을 받은 폴더입니까?" in output
    assert "새로 3건" in output and "지원하지 않는 형식 1" in output and "SECRET" not in output
    name = f'deepagent_mpower_{make_scope("hong")}'
    assert len(chat.stores[name].documents) == 3 and chat.stores["deepagent"].documents == {}     # 회사 문서 DB 와 나뉨 (FR-010)
    assert chat.stores[name].allow_field == "folder_key"

    # 다른 사람은 다른 DB
    chat.person.user = "kim"
    chat("/mpower index 신제품 기획/재무", answers=["예\n"])
    assert len(chat.stores) == 3 and len(chat.stores[name].documents) == 3


@pytest.mark.parametrize("answer", ["\n", "n\n", "", "아니요\n"])
def test_no_answer_means_no(server, chat, answer):
    output = chat("/mpower index 신제품 기획", answers=[answer])
    assert "색인하지 않았습니다" in output and server.downloads() == []
    assert all(store.documents == {} for store in chat.stores.values())


def test_unsafe_computer_stops_before_the_browser(server, chat):
    chat.state["open"] = True
    output = chat("/mpower index 신제품 기획")
    assert "로그인 없이 열려" in output and "확인 문자" not in output and server.received == []


def test_usage_line(server, chat):
    output = chat("/mpower", "/mpower index", '/mpower index ""', "/mpower 지워줘")
    assert output.count("이렇게 쓰세요: /mpower index") == 4 and server.works == []


# 읽기만 허락했으면 색인하지 않고, 읽기 연결은 살아 있음
def test_index_box_not_chosen(server, chat):
    chat.person.picks_index = False
    output = chat("/mpower index 신제품 기획")
    assert "'색인도 허락' 칸" in output and server.downloads() == []


async def test_old_connection_survives_refusal(server):
    reader = ConnectorReader(max_reads_per_question=5, notify=print, home=ConnectorHome(server.home_folder))
    person = Person()
    person.connector = server
    reader.link.open_browser = person.open_browser
    await reader.connect()
    assert not reader.link.can_index()                                  # /connect 는 색인을 달라고 하지 않음
    person.decision = "deny"
    with pytest.raises(MpowerError, match="거절"):
        await reader.connect_for_index()
    assert "프로젝트" in await reader.list_folder()                        # 앞의 연결은 그대로
    person.decision = "allow"
    await reader.connect_for_index()
    assert reader.link.can_index() and "프로젝트" in await reader.list_folder()
    assert len(server.grants) == 1                                      # 앞의 허용은 치움
    await reader.connect()                                              # 다음 /connect 는 다시 읽기만
    assert not reader.link.can_index()
    await reader.disconnect()
    assert server.grants == {}


# 지난번에 강제로 꺼져 남은 원본은 다음에 색인기를 만들 때 지움 (살아 있는 프로그램의 것은 그대로)
def test_leftovers_of_dead_program_are_removed(server, tmp_path, monkeypatch):
    monkeypatch.setattr("tempfile.tempdir", str(tmp_path))
    dead, alive = tmp_path / "deepagent_mpower_99999999_ab", tmp_path / f'deepagent_mpower_{os.getpid()}_ab'
    for folder in [dead, alive]:
        folder.mkdir()
        (folder / "원가.txt").write_text("원가는 100원", encoding="utf-8")
    Work(server)
    # 윈도우는 살아 있는지 알 수 없어 하루가 지난 것만 지움
    assert dead.exists() is (os.name == "nt") and alive.exists()
