#----------------------------------------------------------------------
# 문서중앙화 색인 맞추기 · 현황 · 지우기 시험 — 가짜 커넥터 · 메모리 저장소로 (DA-006 US4 · US5, FR-012 ~ 014 · 020, SC-006 · 007)
#----------------------------------------------------------------------
import copy
import re

import pytest
from langchain_core.messages import AIMessage

from da_app.mpower_reader import ConnectorReader
from da_core import MpowerError
from fake_connector import file, folder, make_scope
from fakes import call
from test_mpower_index import chat, change_content, good_config, no_temp_left, server, work     # noqa: F401
from test_mpower_search import ready, seen_text, talk     # noqa: F401


def saved_ids(work):                                                   # noqa: F811
    return sorted(row["file_id"] for row in work.store.documents.values())


def numbers(report):
    return (report.added, report.updated, report.moved, report.removed)


# 벡터를 만든 횟수 세기
@pytest.fixture
def embed_count(work, monkeypatch):                                    # noqa: F811
    count = [0]
    original = work.embedder.embed

    async def embed(texts):
        count[0] += 1
        return await original(texts)
    monkeypatch.setattr(work.embedder, "embed", embed)
    return count


#######################################################################################################
# 바뀐 것만 (US4-1 · 2)
#######################################################################################################
async def test_nothing_chosen_means_nothing(work):                     # noqa: F811
    assert await work.sync() is None


async def test_nothing_changed(server, work, embed_count):             # noqa: F811
    await work.run()
    before, embed_count[0] = copy.deepcopy(work.store.documents), 0
    server.reset_count()
    report = await work.sync()
    assert numbers(report) == (0, 0, 0, 0) and report.skipped == 3 and server.downloads() == [] and embed_count[0] == 0
    assert work.store.documents == before and work.store.folders["0:P1"]["synced_at"] is not None


# SC-006 — 100개 중 1개만 바뀌면 1개만
async def test_one_of_hundred(server, work, embed_count):              # noqa: F811
    server.add(*[file(f'G{no}', f'문서{no}.txt', "P1B", f'{no}번 글') for no in range(97)])
    assert (await work.run()).added == 100
    change_content(server)
    server.reset_count()
    embed_count[0] = 0
    assert numbers(await work.sync()) == (0, 1, 0, 0) and server.downloads() == ["F1"] and embed_count[0] == 1


async def test_new_removed_and_new_version(server, work):              # noqa: F811
    await work.run()
    server.add(folder("P1Z", "새 폴더", "P1"), file("N1", "새 글.txt", "P1Z", "새 글이다"))
    server.remove_file("F2")                          # 지움
    server.new_version("F1", "F1v2", "원가는 300원")                     # 새 버전 => 파일 ID 가 바뀜
    report = await work.sync()
    assert numbers(report) == (2, 0, 0, 2) and saved_ids(work) == ["F11", "F1v2", "N1"]
    assert set(work.store.chunks) == set(work.store.texts) == set(work.store.documents)        # 글과 벡터도 함께 지움


@pytest.mark.parametrize("new_folder", ["P1B", "P1NEW"])
async def test_moved_file_keeps_its_text(server, work, embed_count, new_folder):      # noqa: F811
    await work.run()
    server.add(folder("P1NEW", "방금 만든 폴더", "P1"))
    server.move_file("F1", new_folder)
    server.reset_count()
    embed_count[0] = 0
    assert numbers(await work.sync()) == (0, 0, 1, 0) and server.downloads() == [] and embed_count[0] == 0
    assert next(row for row in work.store.documents.values() if row["file_id"] == "F1")["folder_key"] == f'0:{new_folder}'


async def test_renamed_folder_changes_only_paths(server, work):        # noqa: F811
    await work.run()
    server.folder("P1A").change(name="회계")
    server.reset_count()
    assert numbers(await work.sync()) == (0, 0, 2, 0) and server.downloads() == []
    assert {row["folder_path"] for row in work.store.documents.values()} == {"/프로젝트/신제품 기획/회계", "/프로젝트/신제품 기획/회계/2026",
                                                                             "/프로젝트/신제품 기획/회의"}


#######################################################################################################
# 권한만 잃은 것은 남김 (US4-3 ~ 5, FR-020, SC-007)
#######################################################################################################
LOSSES = [
    ("파일별 보기만", lambda s: s.file("F1").change(rights=1), lambda s: s.file("F1").change(rights=0)),
    ("폴더 읽기", lambda s: s.folder("P1A").change(rights=1), lambda s: s.folder("P1A").change(rights=15)),
    ("폴더 보기", lambda s: s.folder("P1A").change(rights=0), lambda s: s.folder("P1A").change(rights=15)),
    ("폴더 비밀번호", lambda s: s.folder("P1A").change(has_password=True), lambda s: s.folder("P1A").change(has_password=False)),
    ("고른 폴더 자신", lambda s: s.folder("P1").change(rights=0), lambda s: s.folder("P1").change(rights=15))]


@pytest.mark.parametrize("name, lose, give_back", LOSSES, ids=[row[0] for row in LOSSES])
async def test_lost_rights_keep_the_text(server, work, ready, embed_count, name, lose, give_back):      # noqa: F811
    before = copy.deepcopy((work.store.documents, work.store.chunks, work.store.texts))
    lose(server)
    embed_count[0] = 0
    report = await work.sync()
    assert numbers(report) == (0, 0, 0, 0) and report.failed == [] and report.stopped == ""
    assert (work.store.documents, work.store.chunks, work.store.texts) == before        # 권한이 없어졌다는 표시도 없음
    assert "F1" not in [hit.file_id for hit in (await ready.find()).hits]
    assert "100원" not in "".join(ready.spy.texts)

    give_back(server)                                                   # 되돌리면 다시 받지 않고 바로 검색됨
    server.reset_count()
    embed_count[0] = 0
    assert numbers(await work.sync()) == (0, 0, 0, 0) and server.downloads() == [] and embed_count[0] == 0
    assert "F1" in [hit.file_id for hit in (await ready.find(folders=(await ready.gate.index_folders()).folders)).hits]


async def test_changed_while_lost(server, work):                       # noqa: F811
    await work.run()
    server.folder("P1A").change(rights=1)
    change_content(server)
    assert numbers(await work.sync()) == (0, 0, 0, 0)
    server.folder("P1A").change(rights=15)
    server.reset_count()
    assert numbers(await work.sync()) == (0, 1, 0, 0) and server.downloads() == ["F1"]


# 안 보이는 폴더가 하나라도 있으면, 사라진 파일도 그리로 옮긴 것일 수 있음
@pytest.mark.parametrize("hide", [lambda s: s.folder("P1B").change(rights=0), lambda s: s.folder("P1B").change(has_password=True),
                                  lambda s: s.folders.pop("P1B")])
async def test_unseen_folder_stops_removing(server, work, hide):       # noqa: F811
    await work.run()
    server.remove_file("F11")
    hide(server)
    assert numbers(await work.sync()) == (0, 0, 0, 0) and saved_ids(work) == ["F1", "F11", "F2"]


async def test_moved_to_unreadable_folder_is_kept(server, work):       # noqa: F811
    await work.run()
    server.move_file("F1", "P1D")                                       # 보기만 되는 폴더 : 파일 ID 는 보임
    assert numbers(await work.sync()) == (0, 0, 0, 0) and "F1" in saved_ids(work)


#######################################################################################################
# 확실하지 않으면 지우지 않음 (US4-6, FR-013)
#######################################################################################################
async def test_cut_at_every_request(server, work):                     # noqa: F811
    await work.run()
    server.remove_file("F2")
    server.reset_count()
    await work.indexer.plan_sync()
    total = server.work_count
    assert total == 2                                                   # 사라진 것이 있으면 한 번 더 물음
    for number in range(1, total + 1):
        server.reset_count(cut_at=[number])
        with pytest.raises(MpowerError):
            await work.sync()
        assert saved_ids(work) == ["F1", "F11", "F2"]
    server.reset_count()
    assert numbers(await work.sync()) == (0, 0, 0, 1) and saved_ids(work) == ["F1", "F11"]


# 목록이 한 번만 덜 온 경우 => 두 번째 목록에 있으면 지우지 않음
async def test_missing_once_is_not_removed(server, work, monkeypatch):      # noqa: F811
    await work.run()
    original, count = work.source.index_snapshot, [0]

    async def flicker(folders):
        snapshot = await original(folders)
        count[0] += 1
        if count[0] == 1:
            snapshot.opened["0:P1A"].remove("F1")
            snapshot.files = [row for row in snapshot.files if row.file_id != "F1"]
        return snapshot
    monkeypatch.setattr(work.source, "index_snapshot", flicker)
    assert numbers(await work.sync()) == (0, 0, 0, 0) and count[0] == 2 and "F1" in saved_ids(work)


# 목록을 끝까지 알아듣지 못한 폴더는 '다 보았다(opened)'에 들어 있지 않음 => 지우지 않음
async def test_half_seen_folder_stops_removing(server, work):          # noqa: F811
    await work.run()
    server.remove_file("F2")
    server.folder("P1A").change(is_half_seen=True)
    assert numbers(await work.sync()) == (0, 0, 0, 0) and "F2" in saved_ids(work)
    server.folder("P1A").change(is_half_seen=False)
    assert numbers(await work.sync()) == (0, 0, 0, 1)


async def test_cut_folder_list_stops_removing(server, work, monkeypatch):      # noqa: F811
    await work.run()
    server.remove_file("F2")
    original = work.source.index_snapshot

    async def cut(folders):
        return (await original(folders)).model_copy(update={"is_cut": True})
    monkeypatch.setattr(work.source, "index_snapshot", cut)
    assert numbers(await work.sync()) == (0, 0, 0, 0) and "F2" in saved_ids(work)


async def test_last_file_of_a_folder(server, work):                    # noqa: F811
    await work.run()
    server.remove_file("F2")                          # 회의 폴더가 비면 서버는 목록 칸을 빼고 줌
    assert numbers(await work.sync()) == (0, 0, 0, 1)


# 글을 뽑지 못한 파일은 바뀌기 전에는 연결할 때마다 다시 받지 않음. 직접 시키면 다시 해 봄
async def test_broken_file_is_not_read_every_time(server, work):       # noqa: F811
    server.add(file("BAD", "깨진 글.txt", "P1B", "깨짐"))
    assert len((await work.run()).failed) == 1
    server.reset_count()
    assert (await work.sync()).failed == [] and server.downloads() == []
    assert len((await work.run()).failed) == 1 and server.downloads() == ["BAD"]
    server.file("BAD").change(text="고친 글")
    assert (await work.sync()).added == 1


# 받지 못한 것(서버가 거절)은 다음에 다시 해 봄
async def test_refused_file_is_tried_again(server, work):              # noqa: F811
    original = work.source.index_file

    async def refuse(folder_key, file_id):
        if file_id == "F1":
            raise MpowerError("refused", "지금은 읽을 수 없는 파일입니다")
        return await original(folder_key, file_id)
    work.source.index_file = refuse
    assert len((await work.run()).failed) == 1
    work.source.index_file = original
    assert (await work.sync()).added == 1


async def test_stopped_index_goes_on_at_next_sync(server, work):       # noqa: F811
    original = work.source.index_file

    async def cut(folder_key, file_id):
        if len(work.store.documents) == 1:
            raise MpowerError("network", "통신 실패")
        return await original(folder_key, file_id)
    work.source.index_file = cut
    await work.run()
    assert "synced_at" not in work.store.folders["0:P1"]
    work.source.index_file = original
    assert (await work.sync()).added == 2 and "synced_at" in work.store.folders["0:P1"]


#######################################################################################################
# 폴더 잊기 (US5-2)
#######################################################################################################
async def test_forget_keeps_what_other_folders_hold(work):             # noqa: F811
    await work.run("신제품 기획")
    await work.run("신제품 기획/재무")                                    # 안쪽 폴더를 따로 또 고름
    report = await work.indexer.forget(folder_key="0:P1", folder_path="/프로젝트/신제품 기획")
    assert report.removed == 1 and saved_ids(work) == ["F1", "F11"] and sorted(work.store.folders) == ["0:P1A"]
    assert all(row["roots"] == ["0:P1A"] for row in work.store.documents.values())
    await work.indexer.forget(folder_key="0:P1A", folder_path="/프로젝트/신제품 기획/재무")
    assert work.store.documents == work.store.chunks == work.store.texts == work.store.folders == {}


async def test_forget_waits_for_other_index(work):                     # noqa: F811
    await work.run()
    work.store.lock_owner = "다른 실행"
    report = await work.indexer.forget(folder_key="0:P1", folder_path="/프로젝트/신제품 기획")
    assert "다른 색인이 진행 중" in report.stopped and len(work.store.documents) == 3 and "0:P1" in work.store.folders


#######################################################################################################
# 명령 — 가짜 커넥터로 처음부터 끝까지
#######################################################################################################
INDEX = '/mpower index "신제품 기획"'


def my_store(server, chat):                                            # noqa: F811
    return chat.stores[f'deepagent_mpower_{make_scope("hong")}']


def test_connect_brings_changes(server, chat):                         # noqa: F811
    output = chat(INDEX, answers=["y\n"])
    assert "다음부터는 연결할 때마다" in output
    change_content(server)
    server.remove_file("F2")
    server.reset_count()
    output = chat("/connect mpower")
    assert "새로 0 · 바뀜 1 · 위치만 0 · 지움 1 · 실패 0" in output and server.downloads() == ["F1"]
    assert "회사의 허락" not in output                                   # 고를 때 받은 허락으로
    server.reset_count()
    assert "바뀐 것이 없습니다" in chat("/connect mpower") and server.downloads() == []


# 못 맞춰도 연결은 쓸 수 있고, 저장해도 되는 컴퓨터가 아니면 더 저장하지 않음
def test_unsafe_computer_is_not_synced(server, chat):                  # noqa: F811
    chat(INDEX, answers=["y\n"])
    change_content(server)
    server.reset_count()
    chat.state["disk"] = False
    output = chat("/connect mpower")
    assert "연결했습니다" in output and "색인을 맞추지 못했습니다" in output and "암호화" in output and server.downloads() == []


def test_read_only_connection_is_not_synced(server, chat):             # noqa: F811
    chat(INDEX, answers=["y\n"])
    change_content(server)
    server.reset_count()
    chat.person.picks_index = False                                     # 색인 칸을 고르지 않음
    output = chat("/connect mpower")
    assert "연결했습니다" in output and "맞추" not in output and server.downloads() == []


# 처음 고른 폴더는 허락을 받기 전에는 적어 두지 않음 => 다음 연결 때 몰래 받지 않게
def test_folder_without_files_is_not_remembered(server, chat):         # noqa: F811
    server.add(folder("P9", "빈 프로젝트", "D_003"))
    assert "새로 색인할 파일이 없습니다" in chat('/mpower index "빈 프로젝트"')
    assert "색인하지 않았습니다" in chat(INDEX, answers=["n\n"])
    server.add(file("N9", "새 글.txt", "P9", "새 글"))
    server.reset_count()
    chat("/connect mpower")
    assert server.downloads() == []


def test_status(server, chat):                                         # noqa: F811
    assert "색인한 폴더가 없습니다" in chat("/mpower status")
    server.add(file("BAD", "깨진 글.txt", "P1A", "깨짐"))
    chat(INDEX, answers=["y\n"])
    output = chat("/connect mpower", "/mpower status")
    assert re.search(r"/프로젝트/신제품 기획 — 20\d\d-\d\d-\d\d \d\d:\d\d 에 맞춤", output) and "파일 3개" in output
    assert "실패: /프로젝트/신제품 기획/재무/깨진 글.txt — 깨진 파일" in output

    # 권한을 잃으면 실패한 파일의 이름도 나오지 않고, 다른 글은 그대로 (FR-007)
    server.folder("P1A").change(rights=0)
    after = chat("/connect mpower", "/mpower status")
    assert "깨진 글" not in after and "파일 3개" in after and "들어 있을 수 있습니다" in output and "들어 있을 수 있습니다" in after


def test_forget_one_and_all(server, chat):                             # noqa: F811
    chat(INDEX, '/mpower index "고객 제안"', answers=["y\n", "y\n"])
    store = my_store(server, chat)
    assert len(store.documents) == 4
    assert "지우지 않았습니다" in chat("/connect mpower", '/mpower forget "고객 제안"', answers=["\n"]) and len(store.documents) == 4
    assert "색인한 폴더가 아닙니다" in chat("/connect mpower", "/mpower forget 없는폴더")
    output = chat("/connect mpower", '/mpower forget "고객 제안"', answers=["y\n"])
    assert "지웠습니다: /프로젝트/고객 제안" in output and len(store.documents) == 3 and list(store.folders) == ["0:P1"]

    server.folder("P1").change(rights=0)                                 # 못 보게 된 폴더도 색인 기록에서 찾아 지움
    chat("/connect mpower", "/mpower forget", answers=["y\n"])
    assert store.documents == {} and store.folders == {}


# 연결하지 않고 전체 지우기 => 로그인할 수 없게 된 뒤에도
def test_forget_all_without_login(server, chat):                       # noqa: F811
    chat(INDEX, answers=["y\n"])
    server.reset_count()
    name = my_store(server, chat).db_name
    assert "지우지 않았습니다" in chat("/mpower forget", answers=["n\n"]) and name in chat.stores
    output = chat("/mpower forget", answers=["y\n"])
    assert "다른 계정으로 만든 것도" in output and "색인 1개를 지웠습니다" in output and name not in chat.stores
    assert "deepagent" in chat.stores and server.received == []          # 회사 문서 DB 는 그대로, 서버에는 묻지 않음
    assert "지울 색인이 없습니다" in chat("/mpower forget", answers=["y\n"])


# 지운 뒤에는 본문으로 찾지 못함
def test_forgotten_text_is_not_found(talk):                            # noqa: F811
    talk([], INDEX, answers=["y\n"])
    talk([], "/connect mpower", "/mpower forget", answers=["y\n"])
    _, seen = talk([call("mpower_search", query="공급처", in_content=True), AIMessage(content="없음")], "/connect mpower", "공급처는?")
    assert "바꾼다" not in seen_text(seen)


# 색인한 적 없는 새 폴더라도 다 보지 못했으면, 그리로 옮긴 것일 수 있으므로 지우지 않음
async def test_half_seen_new_folder_stops_removing(server, work):      # noqa: F811
    await work.run()
    server.add(folder("P1Z", "새 폴더", "P1", is_half_seen=True))
    server.remove_file("F2")
    assert numbers(await work.sync()) == (0, 0, 0, 0) and "F2" in saved_ids(work)


# 색인한 적이 없으면 허용 화면에 색인 칸을 내지 않음
def test_index_box_only_when_there_is_an_index(server, chat, monkeypatch):      # noqa: F811
    asked:list = []
    original = ConnectorReader.connect

    async def connect(self, asks_index=False):
        asked.append(asks_index)
        return await original(self, asks_index=asks_index)
    monkeypatch.setattr(ConnectorReader, "connect", connect)
    chat("/connect mpower")
    assert asked == [False]
    chat(INDEX, answers=["y\n"])
    asked.clear()
    chat("/connect mpower")
    chat("/connect mpower", "/mpower forget", answers=["y\n"])
    chat("/connect mpower")
    assert asked == [True, True, False]
