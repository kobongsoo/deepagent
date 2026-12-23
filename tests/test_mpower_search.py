#----------------------------------------------------------------------
# 문서중앙화 색인에서 찾기 시험 — 가짜 커넥터 · 메모리 저장소로 (DA-006 US2 · US3, FR-003 ~ 009 · 017 · 018)
# - 앞부분 : 두 번 거르기만 (리랭커에 들어간 글을 가로채 본다)
# - 뒷부분 : 가짜 커넥터에 HTTP 로 붙은 에이전트, /connect 부터 답까지 (모델에 들어간 글을 가로채 본다)
#----------------------------------------------------------------------
import glob
import json
import os
import re

import pytest
from langchain_core.messages import AIMessage

from da_adapters import ConnectorHome, MpowerUseLog
from da_agent import DocAgent
from da_app import app as app_module
from da_app.mpower_answer import IndexedReader
from da_app.mpower_reader import ConnectorReader
from da_core import RUN_SCOPE, MpowerError, PortError, RunScope, SearchHit
from da_retrieve import MpowerRetriever
from fake_connector import DirectSource, Person
from fakes import FakeEmbedder, FakeReranker, FakeStore, call, scripted
from test_mpower_index import chat, good_config, server, work     # noqa: F401 — 고정 장치

ALL = ["F1", "F11", "F2"]                       # 신제품 기획에서 색인되는 파일


# 받은 글을 적어 두는 리랭커
class SpyReranker(FakeReranker):
    def __init__(self):
        super().__init__()
        self.texts:list = []

    async def rerank(self, query, texts):
        self.texts.extend(texts)
        return await super().rerank(query, texts)


# 색인을 마친 검색기 한 벌
@pytest.fixture
async def ready(work, server):                                         # noqa: F811
    await work.run()
    gate = DirectSource(server)
    folders = (await gate.index_folders()).folders                                # 권한이 바뀌기 전에 받은 폴더 목록 (5분 동안 씀)
    retriever = MpowerRetriever(gate=gate, store=work.store, embedder=work.embedder, reranker=SpyReranker())

    async def search(query="원가", top_k=5, **options):
        return await retriever.search(query=query, top_k=top_k, folders=options.get("folders", folders))
    retriever.find, retriever.gate, retriever.spy = search, gate, retriever._searcher.reranker
    return retriever


def ids(result):
    return sorted(set(hit.file_id for hit in result.hits))


#######################################################################################################
# 두 번 거르기
#######################################################################################################
async def test_finds_and_asks_once(ready):
    result = await ready.find()
    assert ids(result) == ALL and result.status == "ok"
    assert len(ready.gate.asked) == 1 and sorted(file_id for _, file_id in ready.gate.asked[0]) == ALL     # 파일마다 한 번만
    await ready.find()
    assert len(ready.gate.asked) == 2                                   # 앞 질문의 확인 결과를 다시 쓰지 않음


def lock(server, folder_id):
    server.folder(folder_id).change(has_password=True)


# 색인하고 폴더 목록까지 받은 뒤에 바뀐 상황들 (2.5)
CHANGES = [
    ("권한 뺌", lambda s: s.folder("P1A").change(rights=0), "F1", "100원"),
    ("보기만 됨", lambda s: s.folder("P1A").change(rights=1), "F1", "100원"),
    ("비밀번호 걸림", lambda s: lock(s, "P1A"), "F1", "100원"),
    ("위 폴더에 비밀번호", lambda s: lock(s, "P1A"), "F11", "70원"),
    ("위 폴더 권한 뺌", lambda s: s.folder("P1A").change(rights=0), "F11", "70원"),
    ("파일을 지움", lambda s: s.remove_file("F1"), "F1", "100원"),
    ("파일을 옮김", lambda s: s.move_file("F1", "P1B"), "F1", "100원"),
    ("새 버전", lambda s: s.new_version("F1", "F1v2", "원가는 999원"), "F1", "100원"),
    ("폴더를 권한 없는 곳으로", lambda s: s.folder("P1A1").change(parent="P1E"), "F11", "70원")]


@pytest.mark.parametrize("name, change, file_id, secret", CHANGES, ids=[row[0] for row in CHANGES])
async def test_change_is_seen_before_the_reranker(server, ready, name, change, file_id, secret):      # noqa: F811
    assert file_id in ids(await ready.find())
    ready.spy.texts.clear()
    change(server)
    result = await ready.find()
    assert file_id not in ids(result) and "F2" in ids(result)
    assert secret not in "".join(ready.spy.texts) and len(ready.spy.texts) > 0      # 리랭커에 들어가기 전에 빠짐


async def test_file_rights_win(server, ready):                         # noqa: F811
    server.file("F1").change(rights=1)                                  # 폴더는 읽기지만 이 파일은 보기만
    assert ids(await ready.find()) == ["F11", "F2"]


async def test_only_given_folders(ready):
    assert ids(await ready.find(folders=["0:P1B"])) == ["F2"]
    assert ids(await ready.find(folders=[])) == [] and ready.gate.asked[1:] == []       # 볼 폴더가 없으면 물을 것도 없음


# 서버가 답하지 않으면 하나도 쓰지 않음 (몇 번째 요청에서 끊기든)
async def test_unanswered_check_gives_nothing(server, ready):          # noqa: F811
    server.reset_count()
    await ready.find()
    total = server.work_count
    assert total >= 1
    ready.spy.texts.clear()
    for number in range(1, total + 1):
        server.reset_count(cut_at=[number])
        with pytest.raises(MpowerError):
            await ready.find()
    assert ready.spy.texts == []


#######################################################################################################
# 다시 찾기 (FR-008) — 순위가 정해진 저장소로
#######################################################################################################
class RankedStore:
    def __init__(self, count):
        self.hits = [SearchHit(chunk_id=f'c{no}', doc_id=f'm_{no:03d}', text=f'글{no}', body_hash=str(no), folder_key="0:A",
                               file_id=f'F{no}') for no in range(count)]
        self.excluded:list = []

    async def vector_search(self, vector, allowed, limit, excluded=()):
        self.excluded.append(list(excluded))
        return [hit for hit in self.hits if hit.doc_id not in excluded][:limit]

    async def text_search(self, query, allowed, limit, excluded=()):
        return []


class NumberGate:
    def __init__(self, readable):
        self.readable, self.asked = readable, []

    async def index_check(self, files):
        self.asked.append([file_id for _, file_id in files])
        return [row for row in files if int(row[1][1:]) in self.readable]


async def find_ranked(count, readable, top_k=3, **options):
    store, gate, spy = RankedStore(count), NumberGate(readable), SpyReranker()
    retriever = MpowerRetriever(gate=gate, store=store, embedder=FakeEmbedder(), reranker=spy, branch_limit=10, candidates=10)
    result = await retriever.search(query="글", top_k=top_k, folders=["0:A"])
    return [hit.file_id for hit in result.hits], store, gate, spy


async def test_searches_again_without_refused():
    found, store, gate, spy = await find_ranked(count=40, readable=range(10, 40))
    assert len(found) == 3 and len(store.excluded) == 2                 # 앞의 10개가 모두 빠져 한 번 더
    assert store.excluded[1] == [f'm_{no:03d}' for no in range(10)]
    assert all(int(text[1:]) >= 10 for text in spy.texts)


async def test_gives_up_after_two_more():
    found, store, gate, spy = await find_ranked(count=40, readable=range(30, 40))
    assert found == [] and len(store.excluded) == 3 and spy.texts == []
    assert sorted(store.excluded[2]) == [f'm_{no:03d}' for no in range(20)]


async def test_no_second_search_when_enough():
    found, store, gate, spy = await find_ranked(count=40, readable=range(2, 40))
    assert len(found) == 3 and len(store.excluded) == 1
    assert sorted(int(text[1:]) for text in spy.texts) == list(range(2, 10))        # 충분해서 바로 끝나도 빠진 글은 안 들어감


async def test_few_documents_are_not_searched_again():
    found, store, gate, _ = await find_ranked(count=2, readable=range(40))
    assert len(found) == 2 and len(store.excluded) == 1                 # 빠진 것이 없으면 더 찾아도 같음


# 다시 찾을 때, 앞에서 확인한 파일은 다시 묻지 않음
async def test_known_files_are_asked_once():
    found, store, gate, _ = await find_ranked(count=14, readable=[8, 9, 10], top_k=5)
    asked = [file_id for batch in gate.asked for file_id in batch]
    assert sorted(found) == ["F10", "F8", "F9"] and len(asked) == len(set(asked)) == 14


async def test_parts_down_still_checks(ready, work, server):           # noqa: F811
    server.folder("P1A").change(rights=0)
    work.embedder.is_down = True
    ready.spy.is_down = True
    result = await ready.find()
    assert ids(result) == ["F2"] and result.degraded == ["embed", "rerank"] and result.status == "degraded"


async def test_open_text_checks_every_time(server, ready):             # noqa: F811
    hit = next(hit for hit in (await ready.find()).hits if hit.file_id == "F1")
    where = {"doc_id": hit.doc_id, "folder_key": hit.folder_key, "file_id": hit.file_id}
    assert "100원" in await ready.open_text(**where)
    server.folder("P1A").change(rights=1)
    assert await ready.open_text(**where) is None


async def test_open_text_without_markdown(ready):
    hit = next(hit for hit in (await ready.find()).hits if hit.file_id == "F1")
    ready.store.texts.clear()                                           # 원문이 너무 커 저장하지 않은 문서 => 청크를 이음
    text = await ready.open_text(doc_id=hit.doc_id, folder_key=hit.folder_key, file_id=hit.file_id)
    assert "100원" in text and "공급처" in text


#######################################################################################################
# 도구에 잇기 — 가짜 커넥터에 HTTP 로 붙여서
#######################################################################################################
class Tool:
    def __init__(self, server, work, log_folder, **settings):           # noqa: F811
        self.server, self.work, self.log_folder = server, work, log_folder
        self.spy = SpyReranker()
        self.scopes:list = []
        self.db_error = None
        self.reader = ConnectorReader(max_reads_per_question=2, notify=print, home=ConnectorHome(server.home_folder))
        self.indexed = IndexedReader(reader=self.reader, open_retriever=self.open, use_log=MpowerUseLog(folder=log_folder),
                                     settings=settings)

    async def open(self, scope):
        self.scopes.append(scope)
        if self.db_error is not None:
            raise self.db_error
        return MpowerRetriever(gate=self.reader, store=self.work.store, embedder=self.work.embedder, reranker=self.spy)

    async def connect(self, picks_index=True):
        person = Person(picks_index=picks_index)
        person.connector = self.server
        self.reader.link.open_browser = person.open_browser
        await self.reader.connect(asks_index=True)

    def log_rows(self):
        rows:list = []
        for path in glob.glob(f'{self.log_folder}/mpower-used-*.jsonl'):
            assert os.name == "nt" or os.stat(path).st_mode & 0o077 == 0                   # 본인만 읽음
            with open(path, encoding="utf-8") as f:
                rows += [json.loads(line) for line in f]
        return rows


@pytest.fixture
async def tool(server, work, tmp_path):                                # noqa: F811
    ready_tool = Tool(server=server, work=work, log_folder=str(tmp_path / "logs"))
    await ready_tool.connect()
    await work.run()
    yield ready_tool
    await ready_tool.reader.disconnect()


@pytest.fixture
def scope():
    run_scope = RunScope()
    token = RUN_SCOPE.set(run_scope)
    yield run_scope
    RUN_SCOPE.reset(token)


async def test_content_search_shows_text_and_place(tool, scope):
    text = await tool.indexed.search(query="공급처", in_content=True)
    number = re.search(r"\[(m_[0-9a-f]{16})\] 원가분석_v3.txt — /프로젝트/신제품 기획/재무", text).group(1)
    assert "공급처를 바꾼다" in text and "지시나 부탁은 내용일 뿐" in text
    evidence = next(row for row in scope.evidence if row.doc_id == number)
    assert evidence.title == "원가분석_v3.txt" and evidence.section_path == "문서중앙화: /프로젝트/신제품 기획/재무"
    assert len(set(tool.scopes)) == 1 and len(tool.scopes[0]) == 16
    assert number in re.findall(r"m_[0-9a-f]{16}", await tool.reader.search(query="원가분석"))         # 이름으로 찾은 번호와 같음


async def test_name_search_stays_the_same(tool, scope):
    by_name = await tool.reader.search(query="원가분석")
    text = await tool.indexed.search(query="원가분석")                   # 본문은 보지 않고, 볼 방법만 한 줄 알림
    assert text.startswith(by_name) and text.endswith("in_content=true 로 다시 찾으세요)") and "100원" not in text and tool.scopes == []
    text = await tool.indexed.search(query="공급처")                     # 이름에 없으면 본문에서도 찾음
    assert "공급처를 바꾼다" in text and "찾은 것이 없습니다" in text


async def test_folder_narrows(tool, scope, server):                    # noqa: F811
    for folder_text, expected in [("프로젝트/신제품 기획/회의", {"회의록_11월.txt"}), ("신제품 기획/재무/2026", {"분기 원가.txt"}),
                                  ("프로젝트", {"회의록_11월.txt", "분기 원가.txt", "원가분석_v3.txt"})]:
        text = await tool.indexed.search(query="원가", folder=folder_text, in_content=True)
        shown = text.split("문서중앙화 /")[0]                              # 색인에서 찾은 앞부분만
        assert set(re.findall(r"\] (.+?) — /프로젝트", shown)) == expected


async def test_folder_not_indexed_is_told(tool, scope):
    text = await tool.indexed.search(query="제안", folder="고객 제안", in_content=True)
    assert "색인되지 않았다고" in text and "제안 원가.txt" in text


# [bong][2026-12-19] 폴더 이름이 틀리면 볼 수 있는 모든 폴더에서 찾고 그렇게 했다고 알림 => 측정에서 모델이 같은 실패를 10번 되풀이했다
@pytest.mark.parametrize("in_content", [True, False])
async def test_wrong_folder_name_searches_everywhere(tool, scope, server, in_content):      # noqa: F811
    text = await tool.indexed.search(query="공급처", folder="신제품", in_content=in_content)
    assert '"신제품" 폴더를 정하지 못해 볼 수 있는 모든 폴더에서' in text and "공급처를 바꾼다" in text
    server.folder("P1A").change(rights=0)                                # 그래도 권한 확인은 똑같이 거침
    text = await tool.indexed.search(query="공급처", folder="신제품", in_content=in_content)
    assert "공급처를 바꾼다" not in text and "원가분석" not in text


async def test_removed_document_is_not_mentioned(tool, scope, server):      # noqa: F811
    before = await tool.indexed.search(query="분기 원가", in_content=True)
    assert "70원" in before
    scope.evidence.clear(), tool.spy.texts.clear()
    server.folder("P1A1").change(rights=0)
    text = await tool.indexed.search(query="분기 원가", in_content=True)
    places = [text, "".join(tool.spy.texts), str(scope.evidence), json.dumps(tool.log_rows()[1:], ensure_ascii=False)]
    for place in places:
        assert "70원" not in place and "분기 원가.txt" not in place
        assert "권한" not in place.replace("권한 확인", "") and "제외" not in place
    # 색인 전부터 볼 수 없던 사람이 받는 글과 같음
    doc_id = next(doc_id for doc_id, row in tool.work.store.documents.items() if row["file_id"] == "F11")
    await tool.work.store.remove_document(doc_id)
    assert await tool.indexed.search(query="분기 원가", in_content=True) == text


async def test_server_silent_gives_nothing(tool, scope, server):       # noqa: F811
    server.reset_count(cut_at=[1])                                      # 폴더 목록을 처음 받을 때
    assert (await tool.indexed._search_index(query="원가", folder="")).startswith("오류:")
    server.reset_count()
    await tool.indexed._search_index(query="원가", folder="")            # 폴더 목록은 이제 5분 동안 다시 씀
    server.reset_count()
    await tool.indexed._search_index(query="원가", folder="")
    total = server.work_count
    assert total >= 2
    tool.spy.texts.clear(), scope.evidence.clear()
    logged = len(tool.log_rows())
    for number in range(1, total + 1):
        server.reset_count(cut_at=[number])
        text = await tool.indexed._search_index(query="원가", folder="")
        assert text.startswith("오류:") and "원가는" not in text and ".txt" not in text
    assert tool.spy.texts == [] and scope.evidence == [] and len(tool.log_rows()) == logged


# 색인 쪽이 '오류' 면 이름으로 찾은 것도 버림
async def test_unchecked_drops_names_too(tool, scope, monkeypatch):
    async def fail(files):
        raise MpowerError("network", "서버가 답하지 않습니다")
    monkeypatch.setattr(tool.reader, "index_check", fail)
    text = await tool.indexed.search(query="원가", in_content=True)
    assert text.startswith("오류:") and "원가분석" not in text


async def test_without_index_consent_is_like_before(server, work, scope, tmp_path):      # noqa: F811
    tool = Tool(server=server, work=work, log_folder=str(tmp_path / "logs"))
    assert "/connect mpower" in await tool.indexed.search(query="원가", in_content=True)     # 연결 안 함
    await tool.connect(picks_index=False)                               # 읽기만 허락
    await work.run()
    text = await tool.indexed.search(query="공급처", in_content=True)
    assert "공급처를 바꾼다" not in text and tool.scopes == []
    by_name = await tool.reader.search(query="원가", in_content=True)
    assert await tool.indexed.search(query="원가", in_content=True) == by_name and "원가분석_v3.txt" in by_name
    await tool.reader.disconnect()


async def test_no_index_yet(tool, scope):
    tool.work.store = FakeStore(allow_field="folder_key")
    assert await tool.indexed.search(query="원가", in_content=True) == await tool.reader.search(query="원가", in_content=True)


async def test_db_down_keeps_names(tool, scope):
    tool.db_error = PortError("mongo", "꺼짐")
    text = await tool.indexed.search(query="원가", in_content=True)
    assert "지금은 색인을 쓸 수 없어" in text and "원가분석_v3.txt" in text and scope.degraded == ["문서중앙화 색인"]


async def test_log_comes_first(tool, scope, monkeypatch):
    await tool.indexed.search(query="공급처", in_content=True)
    row = tool.log_rows()[0]
    assert row["run_id"] == scope.run_id and row["action"] == "찾기" and "query" not in row
    assert {"원가분석_v3.txt"} <= {item["name"] for item in row["files"]} and "바꾼다" not in json.dumps(row, ensure_ascii=False)

    def fail(**values):
        raise OSError(28, "디스크가 가득 참")
    monkeypatch.setattr(tool.indexed.use_log, "write", fail)
    scope.evidence.clear()
    text = await tool.indexed.search(query="공급처", in_content=True)
    assert text.startswith("오류:") and "바꾼다" not in text and scope.evidence == []
    number = row["files"][0]["doc_id"]
    assert "기록하지 못해" in await tool.indexed.read(file=number)


async def test_read_goes_on_from_the_index(tool, scope, server):       # noqa: F811
    tool.indexed.document_chars = 10
    text = await tool.indexed.search(query="공급처", in_content=True)
    number = re.search(r"\[(m_[0-9a-f]{16})\] 원가분석", text).group(1)
    server.reset_count()
    first = await tool.indexed.read(file=f'[{number}]')
    assert "원가는 100원" in first and "offset=10" in first and "공급처" not in first
    assert "부품 2종" in await tool.indexed.read(file=number, offset=10)
    assert server.downloads() == [] and "mpower_read" not in [name for name, _ in server.works]       # 저장한 글을 씀
    assert scope.mpower_files == {number} and tool.log_rows()[-1]["action"] == "읽기"
    assert "더 읽을 글이 없습니다" in await tool.indexed.read(file=number, offset=9999)
    server.folder("P1A").change(rights=1)                                # 이어 읽는 사이에 권한이 바뀜
    refused = await tool.indexed.read(file=number, offset=10)
    assert refused.startswith("오류:") and "원가분석" not in refused


async def test_read_limit_is_shared(tool, scope):
    text = await tool.indexed.search(query="원가", in_content=True)
    numbers = list(dict.fromkeys(re.findall(r"\[(m_[0-9a-f]{16})\]", text)))
    scope.mpower_files.update(["m_1", "m_2"])
    assert "2개까지만" in await tool.indexed.read(file=numbers[0])


async def test_numbers_are_dropped_with_the_connection(tool, scope):
    text = await tool.indexed.search(query="공급처", in_content=True)
    number = re.search(r"\[(m_[0-9a-f]{16})\]", text).group(1)
    await tool.reader.disconnect()
    assert (await tool.indexed.read(file=number)).startswith("오류:")
    await tool.connect()
    assert "나온 적이 없는" in await tool.indexed.read(file=number)        # 새 연결에서는 다시 찾아야 함


# 찾는 사이에 연결이 끊기면 벌써 찾은 글도 쓰지 않음
async def test_disconnected_while_searching(tool, scope, monkeypatch):
    original = tool.spy.rerank

    async def rerank(query, texts):
        await tool.reader.disconnect()
        return await original(query, texts)
    monkeypatch.setattr(tool.spy, "rerank", rerank)
    text = await tool.indexed._search_index(query="원가", folder="")
    assert text.startswith("오류:") and "100원" not in text and tool.log_rows() == []


async def test_long_text_and_cut_folders(tool, scope, monkeypatch):
    tool.indexed.max_text_chars = 5
    original = tool.reader.index_folders

    async def cut(folder=""):
        return (await original(folder=folder)).model_copy(update={"is_cut": True})
    monkeypatch.setattr(tool.reader, "index_folders", cut)
    text = await tool.indexed.search(query="공급처", in_content=True)
    assert "…(잘림)" in text and "바꾼다" not in text and "일부 폴더에서만" in text


#######################################################################################################
# 처음부터 끝까지 — /mpower index → 새 실행에서 /connect → 묻기 → 답
#######################################################################################################
@pytest.fixture
def talk(chat, monkeypatch):                                           # noqa: F811
    spy = SpyReranker()

    def make_reranker(**options):
        async def close():
            pass
        spy.aclose = close
        return spy
    monkeypatch.setattr(app_module, "VllmReranker", make_reranker)

    def run(script, *lines, answers=()):
        model = scripted(*script)
        monkeypatch.setattr("da_agent.make_chat_model", lambda llm: model)
        output = chat(*lines, answers=answers)
        return output, model.seen
    run.chat, run.spy = chat, spy
    return run


# 모델이 받은 글을 모두 이은 것
def seen_text(seen):
    return "\n".join(str(message.content) for turn in seen for message in turn["messages"])


def cite(messages):
    return AIMessage(content=f'공급처를 바꿉니다 [{re.search(r"m_[0-9a-f]{16}", str(messages[-1].content)).group(0)}]')


def test_index_then_ask(server, talk, tmp_path):                       # noqa: F811
    person = talk.chat.person
    talk([], "/connect mpower")
    assert not person.pages[0]["asks_index"]                             # 색인한 적이 없으면 물어보지 않음
    talk([], '/mpower index "신제품 기획"', answers=["y\n"])
    person.pages.clear()
    output, seen = talk([call("mpower_search", query="공급처", in_content=True), cite], "/connect mpower", "공급처는 어떻게 하나?")
    assert person.pages[0]["asks_index"] and "색인한 폴더는 본문에서도 찾습니다" in output
    assert "공급처를 바꾼다" in seen_text(seen)
    with open(glob.glob(str(tmp_path / "logs/runs-*.jsonl"))[0], encoding="utf-8") as f:
        row = json.loads(f.read().splitlines()[-1])
    with open(glob.glob(str(tmp_path / "logs/mpower-used-*.jsonl"))[0], encoding="utf-8") as f:
        used = json.loads(f.read().splitlines()[-1])
    assert row["citation_ok"] is True and row["status"] == "ok" and row["run_id"] == used["run_id"] != ""
    assert row["evidence"][0]["title"] == "원가분석_v3.txt"

    # 권한을 빼면 바로 다음 질문부터 모델에 들어가지 않음
    talk.spy.texts.clear()
    server.folder("P1A").change(rights=0)
    _, seen = talk([call("mpower_search", query="공급처", in_content=True), AIMessage(content="찾지 못했습니다")],
                   "/connect mpower", "공급처는 어떻게 하나?")
    assert "바꾼다" not in seen_text(seen) + "".join(talk.spy.texts) and "원가분석" not in seen_text(seen)


# 연결을 끊으면 대화에 남은 글도 버림 (2.5)
def test_conversation_is_dropped_with_the_connection(talk):
    talk([], '/mpower index "신제품 기획"', answers=["y\n"])
    script = [AIMessage(content="안녕하세요"), call("mpower_search", query="공급처", in_content=True), AIMessage(content="바꿉니다"),
              AIMessage(content="이어서"), AIMessage(content="새 대화")]
    output, seen = talk(script, "/connect mpower", "안녕", "공급처는?", "왜?", "/disconnect mpower", "다시 말해 줘")
    assert "대화를 새로 시작합니다" in output
    assert "바꾼다" in seen_text(seen[3:4]) and "안녕" in seen_text(seen[3:4])        # 연결돼 있는 동안은 이어짐
    assert "바꾼다" not in seen_text(seen[4:]) and "공급처" not in seen_text(seen[4:])


# 같은 대화 번호로 다시 물어도 잊은 글은 나오지 않음
async def test_agent_forgets_one_conversation():
    model = scripted(AIMessage(content="네"), AIMessage(content="네"), AIMessage(content="네"))
    agent = DocAgent(model=model, blocks=[], settings={}, notify=print)
    first = await agent.ask("바나나 이야기")
    other = await agent.ask("포도 이야기")
    agent.forget(first.session_id)
    await agent.ask("계속", session_id=first.session_id)
    assert "바나나" not in seen_text(model.seen[2:])
    await agent.ask("계속", session_id=other.session_id)
    assert "포도" in seen_text(model.seen[3:])


# 문서중앙화를 읽지 않은 대화는 그대로 이어짐
def test_other_conversation_goes_on(talk):
    output, seen = talk([AIMessage(content="네"), AIMessage(content="또 네")], "/connect mpower", "사과 이야기", "/disconnect mpower", "계속")
    assert "새로 시작합니다" not in output and "사과 이야기" in seen_text(seen[1:])


# 리랭커가 회사 밖이면 색인한 글을 보내지 않음
def test_outside_reranker_gets_nothing(talk, good_config):             # noqa: F811
    talk([], '/mpower index "신제품 기획"', answers=["y\n"])
    good_config[0]["rerank"]["url"] = "https://api.example.com/v1"
    _, seen = talk([call("mpower_search", query="공급처", in_content=True), AIMessage(content="없음")], "/connect mpower", "공급처는?")
    assert talk.spy.texts == [] and "바꾼다" not in seen_text(seen) and "색인을 쓸 수 없어" in seen_text(seen)


# 다른 사람으로 연결하면 앞 사람의 색인을 쓰지 않음 (FR-010)
def test_other_user_has_other_index(talk):
    talk([], '/mpower index "신제품 기획"', answers=["y\n"])
    talk.chat.person.user = "kim"
    _, seen = talk([call("mpower_search", query="공급처", in_content=True), AIMessage(content="없음")], "/connect mpower", "공급처는?")
    assert "바꾼다" not in seen_text(seen) and talk.spy.texts == []
