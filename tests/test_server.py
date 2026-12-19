#----------------------------------------------------------------------
# 실제 서버 시험 (임베딩 · 리랭커 · MongoDB) — .venv/bin/python -m pytest -m server
# - 시험 전용 DB(deepagent_test_…)를 만들고 끝나면 지운다
#----------------------------------------------------------------------
import asyncio
import os
import uuid

import pytest

from da_adapters import MongoDocStore, MongoMpowerStore, drop_mpower_databases, find_mpower_databases
from da_app.app import App, view_groups
from da_app.config import load_config
from da_core import PortError

pytestmark = pytest.mark.server

# (그룹, 문서 제목, 글, 그 문서에만 답이 있는 질문 두 개)
DOCUMENTS = [
    ("임원", "임원 보수 규정", "임원 성과급은 기본 연봉의 37%를 상한으로 한다. 퇴임 임원 예우 기간은 14개월이다.",
     ["임원 성과급 상한은?", "퇴임 임원 예우 기간은?"]),
    ("인사팀", "징계 처리 지침", "징계위원회는 접수 후 9일 안에 연다. 재심 청구는 통보 후 11일까지 받는다.",
     ["징계위원회는 며칠 안에 여나?", "재심 청구 기한은?"]),
    ("재무팀", "자금 운용 지침", "예비비는 매출의 4.3%로 둔다. 외화 환전은 주 2회만 한다.",
     ["예비비 비율은?", "외화 환전 횟수는?"]),
    ("보안팀", "침해 사고 대응서", "사고 신고 코드는 청룡이다. 격리 망 점검은 매월 17일에 한다.",
     ["사고 신고 코드는?", "격리 망 점검일은?"]),
    ("법무팀", "소송 관리 지침", "소송 착수금 한도는 2,300만원이다. 합의 승인은 부사장이 한다.",
     ["소송 착수금 한도는?", "합의 승인은 누가 하나?"]),
    ("all", "공개 휴가 안내", "연차는 다음 해 3월까지 이월한다.", []),
]


@pytest.fixture
async def app():
    config = load_config()
    config["mongo"]["db"] = f'deepagent_test_{uuid.uuid4().hex[:8]}'
    app = App(config=config, notify=lambda text: None)
    yield app
    await app.store.client.drop_database(config["mongo"]["db"])
    await app.aclose()


# SC-005 — 10문항에서 권한 밖 문서가 하나도 나오지 않는지 (검색 · 원문 모두)
async def test_acl_never_leaks(app, tmp_path):
    for group, title, text, _ in DOCUMENTS:
        path = tmp_path / f'{title}.md'
        path.write_text(f'# {title}\n\n{text}\n', encoding="utf-8")
        report = await app.indexer.index(str(path), [group])
        assert report.added == 1 and report.searchable

    doc_id_by_title = {row["title"]: doc_id for doc_id, row in (await app.store.list_documents()).items()}
    all_groups = [group for group, _, _, _ in DOCUMENTS if group != "all"]
    questions = 0
    for owner, title, _, asked in DOCUMENTS:
        for question in asked:
            questions += 1
            hits = (await app.retriever.search(question, 10, view_groups([owner]))).hits
            assert hits[0].title == title                                   # 권한이 있으면 찾음
            for viewer in ["all"] + [group for group in all_groups if group != owner]:
                groups = view_groups([viewer])
                hits = (await app.retriever.search(question, 10, groups)).hits
                assert title not in [hit.title for hit in hits]
                document = await app.retriever.get_document(doc_id_by_title[title], groups)
                assert document.state == "forbidden" and document.text == ""
    assert questions == 10


# 바꾼 글이 색인 직후 바로 검색되고, 옛 글은 나오지 않는지
async def test_new_text_is_searchable_right_after_index(app, tmp_path):
    path = tmp_path / "요금.md"
    for price in ["1,111원", "2,222원", "3,333원"]:
        path.write_text(f'# 요금\n\n주차 요금은 {price}이다.\n', encoding="utf-8")
        report = await app.indexer.index(str(path), ["all"])
        hits = (await app.retriever.search("주차 요금", 5, ["all"])).hits
        assert report.searchable and len(hits) == 1 and price in hits[0].text


# 저장 중간에 실패하면 예전 색인이 그대로 남는지 (트랜잭션)
async def test_failed_write_keeps_old_index(app, tmp_path):
    path = tmp_path / "a.md"
    path.write_text("# 제목\n\n예전 글\n", encoding="utf-8")
    await app.indexer.index(str(path), ["all"])
    doc_id, document = list((await app.store.list_documents()).items())[0]
    same_id_twice = [{"_id": "x", "doc_id": doc_id}, {"_id": "x", "doc_id": doc_id}]
    with pytest.raises(PortError):
        await app.store.replace_document(document=document, chunks=same_id_twice, markdown="새 글")
    assert "예전 글" in (await app.store.get_chunks(doc_id))[0].text
    assert "예전 글" in await app.store.get_markdown(doc_id)


# 동시에 색인하면 하나만 돌고, 기한이 지난 잠금은 풀리는지
async def test_index_lock(app):
    await app.store.ensure_schema(dim=app.embedder.dim)
    results = await asyncio.gather(*[app.store.acquire_lock(owner=f'o{number}', lease_sec=1) for number in range(5)])
    assert sum(results) == 1
    await asyncio.sleep(1.2)
    assert await app.store.acquire_lock(owner="later", lease_sec=1)


# 파서가 없는 파일 · 깨진 파일을 예외 없이 알리는지
async def test_broken_file_is_reported(app, tmp_path):
    path = tmp_path / "깨진문서.pdf"
    path.write_bytes(b"%PDF-1.7\n" + bytes(range(256)) * 20)          # 머리만 PDF 인 깨진 파일
    report = await app.indexer.index(str(path), ["all"])
    assert len(report.failed) == 1 and os.path.basename(report.failed[0].path) == "깨진문서.pdf"


# [bong][2026-12-19] 거르는 칸을 바꾼 저장소 (DA-006 T008) => 그 칸에 든 것만 나오고, 빈 목록이면 아무것도 나오지 않음
async def test_store_filters_by_other_field(app):
    store = MongoDocStore(uri=app.config["mongo"]["uri"], db=app.store.db_name, allow_field="folder_key")
    await store.ensure_schema(dim=app.embedder.dim)
    vector = (await app.embedder.embed(["원가"]))[0]
    for folder_key in ["0:N1", "0:N2"]:
        chunk = {"_id": f'{folder_key}:0', "doc_id": folder_key, "doc_title": folder_key, "no": 0, "text": "원가는 100원",
                 "folder_key": folder_key, "file_id": f'F:{folder_key}', "rev": "r1", "embedding": vector}
        await store.replace_document(document={"_id": folder_key}, chunks=[chunk], markdown="")
    assert await store.wait_searchable(doc_id="0:N2", rev="r1", chunk_count=1, vector=vector, timeout_sec=60)
    for allowed, expected in [(["0:N1"], ["0:N1"]), (["0:N2", "0:N1"], ["0:N1", "0:N2"]), (["all"], []), ([], [])]:
        assert sorted(hit.doc_id for hit in await store.vector_search(vector=vector, allowed=allowed, limit=5)) == expected
        assert sorted(hit.doc_id for hit in await store.text_search(query="원가", allowed=allowed, limit=5)) == expected
    # [bong][2026-12-19] 뺄 문서와 색인한 폴더 (DA-006 FR-008)
    both = {"allowed": ["0:N1", "0:N2"], "limit": 5, "excluded": ["0:N1"]}
    assert [hit.file_id for hit in await store.vector_search(vector=vector, **both)] == ["F:0:N2"]
    assert [hit.folder_key for hit in await store.text_search(query="원가", **both)] == ["0:N2"]
    assert sorted(await store.allowed_values()) == ["0:N1", "0:N2"]
    await store.aclose()


# [bong][2026-12-19] 문서중앙화 색인 저장소 (DA-006) — 위치만 고치면 벡터를 새로 만들지 않고 새 폴더에서 검색됨
async def test_mpower_store_moves_and_forgets(app):
    uri, prefix = app.config["mongo"]["uri"], f'deepagent_test_{uuid.uuid4().hex[:8]}'
    store = MongoMpowerStore(uri=uri, db=f'{prefix}_0123456789abcdef')
    other = MongoMpowerStore(uri=uri, db=f'{prefix}_other')                         # 이름 모양이 다른 DB 는 건드리지 않음
    try:
        await store.ensure_schema(dim=app.embedder.dim)
        vector = (await app.embedder.embed(["원가"]))[0]
        chunk = {"_id": "m_1:0", "doc_id": "m_1", "doc_title": "원가", "no": 0, "text": "원가는 100원", "folder_key": "0:A", "file_id": "F1",
                 "rev": "r1", "embedding": vector}
        await store.replace_document(document={"_id": "m_1", "folder_key": "0:A"}, chunks=[chunk], markdown="원가는 100원")
        await store.save_folder(folder_key="0:A", fields={"folder_path": "/가"})
        await store.save_folder(folder_key="0:A", fields={"synced_at": 1})
        assert await store.list_folders() == {"0:A": {"_id": "0:A", "folder_path": "/가", "synced_at": 1}}
        assert await store.wait_searchable(doc_id="m_1", rev="r1", chunk_count=1, vector=vector, timeout_sec=60)

        await store.update_location(doc_id="m_1", fields={"folder_key": "0:B", "folder_path": "/나", "roots": ["0:A"]})
        assert await store.allowed_values() == ["0:B"] and (await store.get_document("m_1"))["folder_path"] == "/나"
        found:list = []
        for _ in range(40):                                                         # 검색 인덱스에는 조금 늦게 반영됨
            found = await store.vector_search(vector=vector, allowed=["0:B"], limit=5)
            if len(found) > 0:
                break
            await asyncio.sleep(0.5)
        assert [hit.folder_key for hit in found] == ["0:B"]
        assert await store.vector_search(vector=vector, allowed=["0:A"], limit=5) == []
        await store.remove_folder("0:A")
        assert await store.list_folders() == {}

        await other.save_folder(folder_key="0:A", fields={"folder_path": "/가"})
        assert await find_mpower_databases(uri=uri, prefix=prefix) == [store.db_name]
        assert await drop_mpower_databases(uri=uri, prefix=prefix) == [store.db_name]
        assert len(await other.list_folders()) == 1
    finally:
        for one_store in [store, other]:
            await one_store.client.drop_database(one_store.db_name)
            await one_store.aclose()
