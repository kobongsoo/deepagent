#----------------------------------------------------------------------
# UNI-INDEX 색인에서 뽑은 값 저장 · 조건으로 찾기 시험 (DA-035) — 값 파일(SQLite) · 문서 안에서만 찾기 · 문서를 지울 때 함께 지우기
# => 실제 라이브러리를 쓰고 임베딩 · 리랭커만 가짜 서버 (test_uni_store.py 의 준비를 함께 씀)
#----------------------------------------------------------------------
import os

import pytest

from da_adapters import SqliteFieldStore, UniSearch
from da_app.app import App
from da_core import FieldRecord, PortError
from test_uni_store import _needs_library, config                # noqa: F401  (config 는 준비 함수)

# 앞 조항과 한 조각으로 묶이지 않게 길게 => 두 문서에 글이 똑같은 조각이 생김 (라이브러리는 그런 조각을 하나만 남김)
CLAUSE = "## 하자보수\n\n검수가 끝난 날부터 2년 동안 하자를 무상으로 고친다. " + "고치는 데 드는 부품과 사람의 비용은 모두 을이 낸다. " * 40 + "\n"


# 색인 흉내 => 문서 행만 가짐
class Documents:
    def __init__(self, *doc_ids):
        self.rows = {doc_id: {"title": doc_id, "content_hash": "h", "acl_groups": ["all"]} for doc_id in doc_ids}

    async def list_documents(self):
        return self.rows


def record(doc_id="d_1", field="계약금액", number=1, schema_name="계약서"):
    return FieldRecord(doc_id=doc_id, content_hash="h", schema_name=schema_name, field=field, kind="money", value=f'{number}원', norm_num=number, path=["제2조"])


@pytest.fixture
def fields(tmp_path):
    return SqliteFieldStore(path=str(tmp_path / "새 폴더" / "a.fields.sqlite"), documents=Documents("d_1", "d_2"))


#######################################################################################################
# 1. 값 파일
#######################################################################################################
async def test_save_replace_find_remove(fields):
    assert await fields.find_fields() == []
    await fields.remove_fields(doc_id="d_1")
    assert not fields.has_file()                                    # 읽기 · 지우기는 파일을 만들지 않음
    await fields.save_fields([record(), record(number=2), record(doc_id="d_2", number=3), record(field="보증금", number=4)])
    assert (await fields.find_fields(doc_ids=["d_1"], fields=["계약금액"])) == [record(), record(number=2)]          # 값이 여럿인 칸
    await fields.save_fields([record(number=9, schema_name="다른 목록")])                                            # 같은 칸은 목록 이름이 달라도 바꿈
    assert [(one.doc_id, one.field, one.norm_num) for one in await fields.find_fields()] == [("d_2", "계약금액", 3), ("d_1", "보증금", 4), ("d_1", "계약금액", 9)]
    assert await fields.find_fields(fields=[]) == [] and len(await fields.find_fields(doc_ids=[str(no) for no in range(50000)] + ["d_2"])) == 1
    await fields.remove_fields(doc_id="d_1")
    assert [one.doc_id for one in await fields.find_fields()] == ["d_2"]
    assert list(await fields.field_documents(["d_2", "d_9"])) == ["d_2"]


# 도중에 실패하면 앞 값이 그대로 남음
async def test_failed_save_keeps_old_values(fields):
    await fields.save_fields([record(number=1)])
    bad = record(doc_id="d_2", number=5).model_copy(update={"doc_id": None})        # NOT NULL 을 어김
    with pytest.raises(PortError):
        await fields.save_fields([record(number=2), bad])
    assert [one.norm_num for one in await fields.find_fields()] == [1]


async def test_broken_file(fields):
    os.makedirs(os.path.dirname(fields.path))
    with open(fields.path, "w") as f:
        f.write("망가진 파일" * 100)
    for work in [fields.find_fields(), fields.save_fields([record()]), fields.remove_fields("d_1")]:
        with pytest.raises(PortError):
            await work


#######################################################################################################
# 2. 실제 라이브러리
#######################################################################################################
@pytest.fixture
async def app(config, tmp_path):                                    # noqa: F811
    _needs_library(config)
    folder = tmp_path / "계약"
    folder.mkdir()
    for name, extra in [("가", CLAUSE), ("나", CLAUSE), ("다", ""), ("라", CLAUSE)]:
        (folder / f'{name}.md').write_text(f'# {name} 계약서\n\n## 제2조\n\n계약금액은 {name} 문서에 적은 대로 한다.\n\n{extra}', encoding="utf-8")
    made = App(config=config, notify=lambda text: None)
    made.folder = str(folder)
    yield made
    await made.aclose()


async def ids_by_title(app):
    return {row["title"]: doc_id for doc_id, row in (await app.store.list_documents()).items()}


async def save_all(app):
    documents = await app.store.list_documents()
    await app.store.fields.save_fields([record(doc_id=doc_id, number=100).model_copy(update={"content_hash": row["content_hash"]}) for doc_id, row in documents.items()])


# 똑같은 조항이 든 문서가 모두 나옴. 정한 문서 밖 · 볼 수 없는 문서는 안 나옴
async def test_search_inside_documents(app, monkeypatch):
    await app.indexer.index(app.folder, ["all"])
    ids = await ids_by_title(app)
    wanted = [ids["가"], ids["나"], ids["다"]]
    at_once = await app.store.call("search", {"query": "하자보수 무상", "top_k": 5, "groups": ["all"], "doc_ids": wanted})
    assert len([hit for hit in at_once["hits"] if "무상으로" in hit["text"]]) == 1          # 한 번에 찾으면 하나가 빠짐 => 문서마다 찾는 까닭
    result = await app.retriever.search("하자보수 무상", 5, ["all"], included=wanted)
    found = [hit.doc_id for hit in result.hits if "무상으로" in hit.text]
    assert result.status == "ok" and sorted(found) == sorted([ids["가"], ids["나"]]) and {hit.doc_id for hit in result.hits} <= set(wanted)
    assert [hit.score for hit in result.hits] == sorted([hit.score for hit in result.hits], reverse=True)
    assert len((await app.retriever.search("하자보수 무상", 1, ["all"], included=wanted)).hits) == 1
    assert (await app.retriever.search("하자보수 무상", 5, ["인사팀"], included=wanted)).hits == []
    assert (await app.retriever.search("하자보수 무상", 5, ["all"], included=[])).hits == []
    monkeypatch.setattr("da_adapters.uni_store.MAX_SPLIT_DOCS", 2)  # 문서가 많으면 한 번에
    result = await app.retriever.search("하자보수 무상", 5, ["all"], included=wanted)
    assert len(result.hits) > 0 and {hit.doc_id for hit in result.hits} <= set(wanted)


# 한 문서라도 못 찾으면 나머지로 답하지 않고 오류. 빠진 기능은 합쳐서 알림
async def test_search_failure_and_degraded():
    class Store:
        async def call(self, method, params):
            if params["doc_ids"] == ["d_bad"]:
                raise PortError("uni", "못 읽음")
            is_first = params["doc_ids"] == ["d_1"]
            return {"status": "ok" if is_first else "degraded", "degraded": [] if is_first else ["rerank"], "hits": []}
    search = UniSearch(store=Store())
    result = await search.search("가", 5, ["all"], included=["d_1", "d_bad"])
    assert result.status == "error" and result.hits == []
    result = await search.search("가", 5, ["all"], included=["d_1", "d_2", "d_3"])
    assert (result.status, result.degraded) == ("degraded", ["rerank"])


# 앱이 만든 포트 그대로 : 찾기 · 권한 · 낡음
async def test_find_permission_and_stale(app):
    app.config["tools"]["enabled"] = ["rag", "read", "extract"]
    app.config["tools"]["read"]["read_roots"] = app.config["tools"]["extract"]["read_roots"] = [app.folder]
    app.config["tools"]["extract"]["index"] = {"enabled": True, "max_matches": 200, "off_reason": ""}
    ports = app.make_extract_ports()
    assert ports["field_index"] is app.store.fields and app.store.fields.path.endswith("uni_test.fields.sqlite")
    await app.indexer.index(app.folder, ["all"])
    await save_all(app)
    find = ports["field_finder"].find
    assert [match.title for match in (await find(filters="계약금액 >= 100", groups=["all"])).matches] == ["가", "나", "다", "라"]
    assert (await find(filters="계약금액 >= 101", groups=["all"])).matches == []
    assert "저장된 값이 없습니다" in (await find(filters="계약금액 >= 100", groups=["인사팀"])).error
    with open(f'{app.folder}/나.md', "a", encoding="utf-8") as f:
        f.write("\n덧붙임\n")
    await app.indexer.index(app.folder, ["all"])
    found = await find(filters="계약금액 >= 100", groups=["all"])
    assert [match.title for match in found.matches] == ["가", "다", "라"] and found.stale_titles == ["나"]


# 사라진 파일을 정리하거나 문서를 지우면 값도 지워짐. 그냥 다시 색인하면 남음
async def test_values_go_with_the_document(app):
    await app.indexer.index(app.folder, ["all"])
    await save_all(app)
    ids = await ids_by_title(app)

    async def left():
        return {one.doc_id for one in await app.store.fields.find_fields()}
    os.remove(f'{app.folder}/가.md')
    await app.indexer.index(app.folder, ["all"], force=True)
    assert await left() == set(ids.values())
    report = await app.indexer.index(app.folder, ["all"], prune=True)
    assert report.stopped == "" and await left() == {ids["나"], ids["다"], ids["라"]}
    await app.store.call("remove_document", {"doc_id": ids["나"]})      # 웹의 지우기가 쓰는 길
    assert await left() == {ids["다"], ids["라"]}


# 값을 못 지우면 문서도 지우지 않음
async def test_remove_failure_keeps_document(app):
    await app.indexer.index(app.folder, ["all"])
    ids = await ids_by_title(app)
    with open(app.store.fields.path, "w") as f:
        f.write("망가진 파일" * 100)
    with pytest.raises(PortError):
        await app.store.call("remove_document", {"doc_id": ids["나"]})
    assert ids["나"] in await app.store.list_documents()
    os.remove(f'{app.folder}/가.md')
    report = await app.indexer.index(app.folder, ["all"], prune=True)
    assert "정리하지 못함" in report.stopped and report.removed == 1
