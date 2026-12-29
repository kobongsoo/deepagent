#----------------------------------------------------------------------
# 문서 검색에 조건 더하기 시험 (DA-035 US3) — search_docs(filters) · 답 전용 단계 · 넓히지 않음
#----------------------------------------------------------------------
import pytest
from langchain_core.messages import AIMessage

from da_agent import DocAgent, korean_facts
from da_app.registry import load_blocks
from da_core import RUN_SCOPE, FieldRecord, PortError, RunScope
from da_retrieve import Retriever
from da_tool_extract.filters import FieldFinder
from fakes import FakeEmbedder, FakeReranker, FakeStore, call, scripted

SETTINGS = {"max_model_calls": 8, "max_tool_calls": 6, "time_budget_sec": 20}


class Facts:
    value_facts = staticmethod(korean_facts.extract_facts)


class RagSetup:
    def __init__(self):
        self.store, self.options = FakeStore(), {"field_filters": True, "answer_question_search": True}
        for number, (title, end) in enumerate([("가", "2027-06-30"), ("나", "2028-12-31"), ("다", "2027-12-31")]):
            doc_id = f'd_{number}'
            self.store.documents[doc_id] = {"_id": doc_id, "title": title, "content_hash": "h", "acl_groups": ["all"]}
            self.store.chunks[doc_id] = [{"_id": f'{doc_id}:0', "doc_id": doc_id, "doc_title": title, "text": f'하자보수 {title}', "section_id": 0, "body_hash": title, "acl_groups": ["all"]}]
            self.store.fields.append(FieldRecord(doc_id=doc_id, content_hash="h", field="계약기간", kind="period", value=f'{end} 까지', norm_to=end))
        self.finder = FieldFinder(store=self.store, facts=Facts)
        self.retriever = Retriever(store=self.store, embedder=FakeEmbedder(), reranker=FakeReranker())

    def block(self):
        config = {"enabled": ["rag"], "rag": {"block": "da_tool_rag:RagToolBlock", **self.options}}
        ports = {"doc_search": self.retriever, "field_finder": self.finder}
        return load_blocks(tools_config=config, ports=ports, groups=["all"], index_groups=["all"], notify=lambda text: None)

    async def ask(self, *calls):
        self.model = scripted(*calls, AIMessage(content="답"))
        result = await DocAgent(model=self.model, blocks=self.block(), settings=SETTINGS, notify=lambda text: None).ask("하자보수 조항 찾아줘")
        return result, str(self.model.seen[-1]["messages"][-1].content)


@pytest.fixture
def setup():
    return RagSetup()


IN_2027 = "계약기간.끝 between 2027-01-01 2027-12-31"


async def test_only_matching_documents(setup):
    _, text = await setup.ask(call("search_docs", query="하자보수", filters=IN_2027))
    assert "[d_0]" in text and "[d_2]" in text and "[d_1]" not in text
    assert "(이 문서에 저장된 값 — 계약기간: 2027-06-30 까지)" in text and "조건에 맞는 문서 2건 안에서만" in text
    assert setup.store.included_seen == [["d_0", "d_2"]] * 2


# 맞는 문서 수만큼은 가져옴 (상한은 max_top_k)
async def test_top_k_covers_matching_documents(setup):
    _, text = await setup.ask(call("search_docs", query="하자보수", top_k=1, filters=IN_2027))
    assert "[d_0]" in text and "[d_2]" in text
    setup.options["max_top_k"] = 1
    _, text = await setup.ask(call("search_docs", query="하자보수", top_k=1, filters=IN_2027))
    assert text.count("section_id=") == 1


# 똑같은 조항이 든 다른 문서 · 점수가 낮은 문서도 빠지지 않음
@pytest.mark.parametrize("filters,count", [(IN_2027, 2), ("", 1)])
async def test_same_clause_and_low_score_are_kept(setup, filters, count):
    setup.store.chunks["d_2"][0].update(text="보수 다", body_hash="가")
    setup.options.update(keep_ratio=0.9, keep_min=1)
    _, text = await setup.ask(call("search_docs", query="하자보수 가", **({"filters": filters} if filters else {})))
    assert text.count("section_id=") == count


async def test_no_match_does_not_widen(setup):
    _, text = await setup.ask(call("search_docs", query="하자보수", filters="계약기간.끝 >= 2030-01-01"))
    assert text.startswith("조건에 맞는 문서가 없습니다") and setup.store.included_seen == []
    _, text = await setup.ask(call("search_docs", query="하자보수", filters="계약금액 >= 1"))
    assert "저장된 칸: 계약기간" in text and setup.store.included_seen == []


# 조건이 없으면 지금까지와 똑같음
async def test_without_filters(setup):
    _, text = await setup.ask(call("search_docs", query="하자보수"))
    assert "[d_1]" in text and "안에서만" not in text and setup.store.included_seen == [None, None]
    setup.options = {}
    _, off_text = await setup.ask(call("search_docs", query="하자보수"))
    assert off_text == text and "filters" not in str(setup.block()[0].block.info())


def test_tool_schema_when_off(setup):
    def arguments():
        loaded = setup.block()[0]
        return list(next(tool for tool in loaded.tools if tool.name == "search_docs").args)
    assert arguments() == ["query", "top_k", "filters"]
    setup.options = {}
    assert arguments() == ["query", "top_k"]


# 답 전용 단계도 조건에 맞는 문서 안에서만. 조건 없는 검색도 했으면 좁히지 않음
@pytest.mark.parametrize("doc_ids,has_open,expected", [(["d_0"], False, {"d_0"}), ([], False, set()), (["d_0"], True, {"d_0", "d_1", "d_2"}), (None, True, {"d_0", "d_1", "d_2"})])
async def test_answer_step(setup, doc_ids, has_open, expected):
    block = setup.block()[0].block
    scope = RunScope(filtered_doc_ids=doc_ids, has_open_search=has_open, filter_values={"d_0": "계약기간: 끝"})
    token = RUN_SCOPE.set(scope)
    try:
        hits = await block.answer_hits(scope=scope, query="하자보수")
    finally:
        RUN_SCOPE.reset(token)
    assert {hit.doc_id for hit in hits} == expected


async def test_scope_is_recorded(setup):
    block = setup.block()[0]
    search = next(tool for tool in block.tools if tool.name == "search_docs")
    scope = RunScope()
    token = RUN_SCOPE.set(scope)
    try:
        await search.ainvoke({"query": "하자보수", "filters": IN_2027})
        assert scope.filtered_doc_ids == ["d_0", "d_2"] and scope.has_open_search is False
        assert all(hit.text.startswith("(이 문서에 저장된 값") for hit in scope.hits)
        await search.ainvoke({"query": "하자보수"})
        assert scope.has_open_search is True
    finally:
        RUN_SCOPE.reset(token)


async def test_store_error(setup, monkeypatch):
    async def fail(**args):
        raise PortError("mongo", "꺼짐")
    monkeypatch.setattr(setup.store, "find_fields", fail)
    result, text = await setup.ask(call("search_docs", query="하자보수", filters=IN_2027))
    assert "추측해서 답하지 말고" in text and setup.store.included_seen == []
