#----------------------------------------------------------------------
# 뽑은 값을 색인에 저장 · 조건으로 찾기 시험 (DA-035) — save_fields_to_index · find_by_fields · 설정 · 권한
#----------------------------------------------------------------------
import json
import os
import sqlite3
from contextlib import closing

import pytest
from langchain_core.messages import AIMessage

from da_adapters import JsonlRecorder, SqliteFieldStore
from da_agent.agent import drop_copied_tables
from da_app.app import App
from da_app.config import load_config
from da_app.history import format_run
from da_app.registry import load_blocks
from da_core import ConfigError, FieldFilter, FieldRecord
from da_tool_extract.filters import FieldFinder, follow_words
from fakes import FakeStore, call
from test_extract_tool import Setup
from test_media_tool import write_config


#######################################################################################################
# 준비 => 지어낸 계약서 셋을 색인해 둔 폴더
#######################################################################################################
class IndexSetup(Setup):
    def __init__(self, tmp_path):
        super().__init__(tmp_path)
        self.write("목록/계약서.yaml", "fields:\n  - name: 계약금액\n    kind: money\n  - name: 계약기간\n    kind: period\n  - name: 담당자\n    kind: person\n")
        self.write("문서/계약서/가.md", "계약금액: 1억 2천만원\n계약기간: 2026. 1. 1. ~ 2027. 6. 30.\n담당자: 김민수")
        self.write("문서/계약서/나.md", "계약금액: 48,000,000원\n계약기간: 2027. 1. 1. ~ 2027. 12. 31.\n담당자: 이서연")
        self.write("문서/계약서/다.md", "계약금액: 2억원\n계약기간: 2028. 1. 1. ~ 2028. 12. 31.")
        self.index_settings = {"enabled": True, "max_matches": 200}
        self.groups = ["all"]

    async def index_all(self, groups=("all",)):
        await self.indexer.index(path=f'{self.root}/계약서', groups=list(groups))

    def doc_id(self, title):
        return next(doc_id for doc_id, document in self.store.documents.items() if document["title"] == title)

    def blocks(self):
        from da_app.extract_desk import AppExtractDesk
        settings = {"block": "da_tool_extract:ExtractToolBlock", "schema_dir": f'{self.base}/목록', "read_roots": [self.root], "extensions": [".md"],
                    "output_dir": self.output_dir, "can_save": True, "index": self.index_settings, **self.options}
        desk = AppExtractDesk(settings=settings, notify=self.notices.append)
        ports = {"doc_search": self.retriever, "doc_parser": self.parser, "field_reader": self.reader, "extract_desk": desk,
                 "field_index": self.store, "field_finder": FieldFinder(store=self.store, facts=desk)}
        return load_blocks(tools_config={"enabled": ["extract"], "extract": settings}, ports=ports, groups=self.groups, index_groups=["all"], notify=self.notices.append)

    # 뽑고 저장 -in : answer = 승인 카드의 대답 -out: (결과, 저장 도구가 돌려준 글)
    async def save(self, answer=True, target="계약서"):
        script = [call("extract_fields", target=target, list_name="계약서"), call("save_fields_to_index"), "했습니다."]
        result = await self.agent(*script, answer=answer).ask("뽑아서 색인에 저장해")
        return result, str(self.model.seen[-1]["messages"][-1].content)

    async def find(self, filters, **args):
        result = await self.agent(call("find_by_fields", filters=filters, **args), "찾았습니다.").ask("찾아 줘")
        return result, str(self.model.seen[-1]["messages"][-1].content)

    def rows(self):
        return {(row.doc_id, row.field): row for row in self.store.fields}


# [bong][2026-12-29] 값을 SQLite 파일에 두는 저장소 (UNI-INDEX 색인일 때) => 같은 시험을 두 방식으로 돌림
class SqliteStore(FakeStore):
    def use_file(self, path):
        self.file = SqliteFieldStore(path=path, documents=self)
        self.find_fields, self.field_documents, self.remove_fields = self.file.find_fields, self.file.field_documents, self.file.remove_fields

    async def save_fields(self, records):
        if self.is_down:                                    # 파일을 쓸 수 없음
            os.makedirs(self.file.path, exist_ok=True)
        await self.file.save_fields(records)

    async def list_documents(self):
        return dict(self.documents)

    @property
    def fields(self):
        if not self.file.has_file():
            return []
        with closing(sqlite3.connect(self.file.path)) as connection:
            return [FieldRecord.model_validate_json(row) for (row,) in connection.execute("SELECT record FROM fields ORDER BY rowid")]

    @fields.setter
    def fields(self, value):
        pass


@pytest.fixture(params=["mongo", "sqlite"])
def setup(tmp_path, request):
    made = IndexSetup(tmp_path)
    if request.param == "sqlite":
        made.store.__class__ = SqliteStore
        made.store.use_file(str(tmp_path / "값" / "a.fields.sqlite"))
    return made


#######################################################################################################
# 1. 저장
#######################################################################################################
async def test_save_only_ok_values(setup):
    await setup.index_all()
    setup.reader.changes = {"김민수": "김민석"}                            # 원문에 없는 값 => 확인 필요
    result, text = await setup.save()
    assert setup.approvals == ["색인에 저장: 문서 3건 · 7칸 (바꿈 0칸) · 저장 안 함: 확인 필요 1칸 · 찾지 못함 1칸 · 색인 안 됨(색인한 뒤 바뀐 것 포함) 문서 0건 · 칸: 계약금액 · 계약기간 · 담당자"]
    assert "저장했습니다: 문서 3건 · 7칸 (바꿈 0칸)" in text and "확인 필요 1칸은 저장하지 않았습니다" in text
    rows, doc_id = setup.rows(), setup.doc_id("가")
    money, period = rows[(doc_id, "계약금액")], rows[(doc_id, "계약기간")]
    assert (doc_id, "담당자") not in rows and len(rows) == 7
    assert (money.value, money.norm_num, money.kind, money.schema_name, money.chunk_no) == ("1억 2천만원", 120000000, "money", "계약서", 0)
    assert (period.norm_from, period.norm_to) == ("2026-01-01", "2027-06-30")
    assert money.content_hash == setup.store.documents[doc_id]["content_hash"] and money.acl_groups == ["all"] and money.saved_at != ""
    assert result.tool_calls[1].approval == "approved" and result.tool_calls[1].extraction["saved"] == 7


@pytest.mark.parametrize("answer", [False, None])                          # 거절 · 물을 사람이 없음
async def test_rejected_saves_nothing(setup, answer):
    await setup.index_all()
    result, _ = await setup.save(answer=answer)
    assert setup.store.fields == [] and result.tool_calls[1].approval.startswith("rejected")


async def test_not_indexed_or_changed_documents(setup):
    result, text = await setup.save()
    assert setup.approvals == [] and "문서 3건" in text and "먼저 색인하세요" in text and setup.store.fields == []
    await setup.index_all()
    setup.write("문서/계약서/나.md", "계약금액: 1원")                        # 색인한 뒤 바뀐 파일
    setup.write("문서/계약서/라.md", "계약금액: 2원")
    _, text = await setup.save()
    assert "문서 2건은 저장할 수 없습니다. 먼저 색인하세요" in text and {row.doc_id for row in setup.store.fields} == {setup.doc_id("가"), setup.doc_id("다")}


# 같은 칸을 다시 저장하면 바꿈, 다른 칸은 그대로
async def test_save_again_replaces(setup):
    await setup.index_all()
    await setup.save()
    await setup.save()
    assert "8칸 (바꿈 8칸)" in setup.approvals[1] and len(setup.store.fields) == 8
    script = [call("extract_fields", target="가", fields="담당자"), call("save_fields_to_index"), "했습니다."]
    await setup.agent(*script, answer=True).ask("저장")
    assert "1칸 (바꿈 1칸)" in setup.approvals[2] and len(setup.store.fields) == 8


# d_ 번호로 뽑은 것도 저장. 뽑은 뒤 다시 색인되면 저장하지 않음
async def test_indexed_source_and_changed_after_extract(setup):
    await setup.index_all()
    ids = f'{setup.doc_id("가")}, {setup.doc_id("나")}'
    agent = setup.agent(call("extract_fields", target=ids, fields="계약금액"), "뽑음", call("save_fields_to_index"), "끝", answer=True)
    await agent.ask("뽑아 줘", session_id="s")
    setup.store.documents[setup.doc_id("나")]["content_hash"] = "새 지문"
    await agent.ask("저장해", session_id="s")
    assert "문서 1건은 저장하지 않았습니다" in str(setup.model.seen[-1]["messages"][-1].content)
    assert [row.doc_id for row in setup.store.fields] == [setup.doc_id("가")]


# 뽑은 뒤 권한이 바뀌어 볼 수 없게 된 문서도 저장하지 않음 (지문은 그대로)
async def test_forbidden_after_extract(setup):
    await setup.index_all()
    agent = setup.agent(call("extract_fields", target="계약서", fields="계약금액"), "뽑음", call("save_fields_to_index"), "끝", answer=True)
    await agent.ask("뽑아 줘", session_id="s")
    setup.store.documents[setup.doc_id("나")]["acl_groups"] = ["인사팀"]
    await agent.ask("저장해", session_id="s")
    assert "볼 수 없게 된 문서 1건" in str(setup.model.seen[-1]["messages"][-1].content)
    assert {row.doc_id for row in setup.store.fields} == {setup.doc_id("가"), setup.doc_id("다")}


# 뽑기와 저장을 한꺼번에 부르거나, 표가 없으면 저장하지 않음 => 사용자가 보지 못한 값이 들어가지 않게
async def test_needs_shown_table(setup):
    await setup.index_all()
    both = AIMessage(content="", tool_calls=[{"name": "extract_fields", "args": {"target": "계약서", "list_name": "계약서"}, "id": "a"}, {"name": "save_fields_to_index", "args": {}, "id": "b"}])
    await setup.agent(both, "끝", answer=True).ask("한꺼번에")
    assert setup.store.fields == [] and setup.approvals == []
    agent = setup.agent(call("extract_fields", target="가", fields="계약금액"), "뽑음", "끝")
    await agent.ask("뽑아 줘", session_id="s")
    block = agent.blocks[0]
    from da_core import RUN_SCOPE, RunScope
    token = RUN_SCOPE.set(RunScope(session_id="s"))
    try:
        assert "승인받은 표가 아니라서" in await block._save_fields()
    finally:
        RUN_SCOPE.reset(token)
    assert setup.store.fields == []


# [bong][2026-12-29] 견적서처럼 '원' 없이 적힌 금액 => 조건으로 찾음. 문서 어딘가에 천원 단위 표시가 있으면 찾지 않고 '확인하지 못함' 으로 알림
async def test_amount_without_won(setup):
    setup.write("문서/계약서/가.md", "계약금액: 119999999.999999999\n계약기간: 2026. 1. 1. ~ 2027. 6. 30.\n담당자: 김민수")
    setup.write("문서/계약서/나.md", "계약금액: 48,000,000\n계약기간: 2027. 1. 1. ~ 2027. 12. 31.\n담당자: 이서연\n\n# 붙임\n\n(단위: 천원)")
    setup.write("문서/계약서/다.md", "계약금액: 200,000,000\n계약기간: 2028. 1. 1. ~ 2028. 12. 31.")
    await setup.index_all()
    await setup.save()
    rows = setup.rows()
    row = rows[(setup.doc_id("가"), "계약금액")]
    assert (row.value, row.norm_num) == ("120,000,000", 120000000)
    assert rows[(setup.doc_id("나"), "계약금액")].norm_num is None
    assert rows[(setup.doc_id("다"), "계약금액")].norm_num == 200000000


async def test_several_values(setup):
    setup.write("목록/여럿.yaml", "fields:\n  - name: 계약금액\n    kind: money\n    multiple: true\n")
    setup.write("문서/계약서/가.md", "계약금액: 5,000원\n\n계약금액: 1억원")
    await setup.index_all()
    script = [call("extract_fields", target="가", list_name="여럿"), call("save_fields_to_index"), "끝"]
    await setup.agent(*script, answer=True).ask("저장")
    assert [row.norm_num for row in setup.store.fields] == [5000, 100000000] and "1칸" in setup.approvals[0]
    _, text = await setup.find("계약금액 >= 1억")
    assert "5,000원 / 1억원" in text and "하나라도" in text
    script[0] = call("extract_fields", target="가", fields="계약금액")
    await setup.agent(*script, answer=True).ask("저장")
    assert "첫 값만 1칸" in setup.approvals[1] and [row.norm_num for row in setup.store.fields] == [5000]


async def test_store_down(setup):
    await setup.index_all()
    agent = setup.agent(call("extract_fields", target="가", fields="계약금액"), "뽑음", call("save_fields_to_index"), "끝", call("find_by_fields", filters="계약금액 >= 1"), "끝", answer=True)
    await agent.ask("뽑아 줘", session_id="s")
    setup.store.is_down = True
    await agent.ask("저장", session_id="s")
    assert "저장했다고 말하지 마세요" in str(setup.model.seen[-1]["messages"][-1].content)
    await agent.ask("찾아", session_id="s")
    assert "추측해서 답하지 말고" in str(setup.model.seen[-1]["messages"][-1].content)


# 색인에서 지우면 저장한 값도 (prune 포함)
async def test_removed_with_document(setup):
    await setup.index_all()
    await setup.save()
    doc_id = setup.doc_id("가")
    os.remove(f'{setup.root}/계약서/가.md')
    await setup.indexer.index(path=f'{setup.root}/계약서', groups=["all"], prune=True)
    assert doc_id not in {row.doc_id for row in setup.store.fields} and len(setup.store.fields) > 0


#######################################################################################################
# 2. 조건으로 찾기
#######################################################################################################
async def saved(setup):
    await setup.index_all()
    await setup.save()


async def test_find_all_and_only(setup):
    await saved(setup)
    result, text = await setup.find("계약금액 >= 100000000; 계약기간.끝 between 2027-01-01 2027-12-31")
    assert "문서 1건" in text and f'| 가 [{setup.doc_id("가")}] | 1억 2천만원 | 2026. 1. 1. ~ 2027. 6. 30. | 계약금액: 청크 0 / 계약기간: 청크 0 |' in text
    assert "| 나 " not in text and "| 다 " not in text
    assert result.answer.startswith("찾았습니다.") and "1억 2천만원" in result.answer and "프로그램이" not in result.answer
    assert result.tool_calls[0].extraction == {"index": "find", "fields": ["계약금액", "계약기간"], "docs": 1, "stale": 0, "unknown": 0}


# 모델이 표를 옮겨 적어도 한 번만 보임. 값을 바꿔 적은 줄도 남지 않고, 모델이 따로 만든 표 · 글은 그대로
def test_copied_table_is_dropped():
    table = "**조건으로 찾은 문서** — 계약금액\n문서 1건\n\n| 문서 | 계약금액 |\n| --- | --- |\n| 가 [d_1] | 1억 |"
    assert drop_copied_tables(answer="1건입니다.\n\n" + table, tables=[table]) == "1건입니다."
    assert drop_copied_tables(answer="1건입니다.\n" + table.replace("| 1억 |", "| 2억 |") + "\n끝", tables=[table]) == "1건입니다.\n\n끝"
    assert drop_copied_tables(answer=table, tables=[table]) == ""
    other = "비교\n\n| 회사 | 값 |\n| --- | --- |\n| 나 | 3 |"
    assert drop_copied_tables(answer=other, tables=[table]) == other
    # [bong][2027-01-02] 칸 이름을 바꿔 다시 쓴 표 (DA-053) => 줄마다 붙일 표의 근거 번호가 있으면 지우고, 하나라도 다르면 남김
    shown = "| 문서 | 원문 |\n|---|---|\n| 가 | [d_0000000000000001] |\n| 나 | [d_0000000000000002] |"
    again = "| 계약 | 방식 |\n|---|---|\n| 가 | 1년씩 [d_0000000000000001] |"
    assert drop_copied_tables(answer=f"찾았습니다.\n\n{again}\n\n끝", tables=[shown]) == "찾았습니다.\n\n끝"
    assert "방식" in drop_copied_tables(answer=again + "\n| 다 | 없음 |", tables=[shown])


@pytest.mark.parametrize("filters,titles", [
    ("계약금액 = 48,000,000", "나"), ("계약금액 <= 48000000", "나"), ("계약금액≥1억", "가다"), ("계약금액 between 100000000 200000000", "가다"), ("계약금액 between 1억 ~ 2억", "가다"),
    ("계약금액 between 48,000,000, 120,000,000", "가나"), ("계약기간.시작 >= 2027-01-01", "나다"), ("계약기간.끝 <= 2027-06-30", "가"), ("계약금액 >= 200000001", ""),
    # [bong][2026-12-29] 해 · 달까지만 적은 날짜 => 이하 · 범위 뒤쪽은 끝날, 이상 · 앞쪽은 첫날
    ("계약기간.끝 <= 2027", "가나"), ("계약기간.끝 <= 2027년", "가나"), ("계약기간.끝 <= 2026", ""), ("계약기간.끝 between 2027 2027", "가나"), ("계약기간.끝 <= 2027-06", "가"), ("계약기간.끝 <= 2027년 6월", "가"),
    ("계약기간.끝 >= 2028", "다"), ("계약기간.시작 >= 2027", "나다"), ("계약기간.시작 >= 2026-02", "나다"),
    ("계약기간.끝 < 2028", "가나"), ("계약기간.끝 < 2027", ""), ("계약기간.끝 > 2027", "다"), ("계약기간.끝 > 2027-06", "나다"), ("계약기간.끝 < 2027-06-30", ""), ("계약금액 < 1억 2천만", "나"), ("계약금액 > 120000000", "다")])
async def test_operators(setup, filters, titles):
    await saved(setup)
    found = await FieldFinder(store=setup.store, facts=setup.blocks()[0].block.desk).find(filters=filters, groups=["all"])
    assert found.error == "" and "".join(match.title for match in found.matches) == titles


# [bong][2026-12-29] '이전' · '까지' 는 그 해도 들어가고 '전' 은 안 들어감 => 모델이 거꾸로 읽은 끝 날짜만 고침
@pytest.mark.parametrize("question,written,answer", [
    ("2020년 이전 견적서", "2019-12-31", "2020-12-31"), ("2020년 이전 견적서", "2020-12-31", "2020-12-31"), ("2020년 까지 쓴 것", "2019-12-31", "2020-12-31"), ("2022년 3월 이전", "2022-02-28", "2022-03-31"),
    ("2020년 전에 쓴 것", "2020-12-31", "2019-12-31"), ("2024년 되기 전에", "2024-12-31", "2023-12-31"), ("2020년 전에 쓴 것", "2019-12-31", "2019-12-31"),
    ("2020년 전체 견적서", "2020-12-31", "2020-12-31"), ("2020년 전산 장비", "2020-12-31", "2020-12-31"), ("2020년 이전 견적서", "2018-12-31", "2018-12-31"), ("견적서 찾아줘", "2019-12-31", "2019-12-31"),
    ("2019년까지는 가, 2020년 이전은 나", "2019-12-31", "2019-12-31"), ("2020년 13월 이전", "2019-12-31", "2019-12-31")])
def test_follow_words(question, written, answer):
    until = FieldFilter(field="견적일자", kind="date", side="", op="lte", values=[written])
    assert follow_words(filters=[until], question=question)[0].values == [answer]
    since = FieldFilter(field="견적일자", kind="date", side="", op="gte", values=[written])
    assert follow_words(filters=[since], question=question) == [since]
    between = FieldFilter(field="견적일자", kind="date", side="", op="between", values=["2015-01-01", written])
    assert follow_words(filters=[between], question=question)[0].values == ["2015-01-01", answer]


async def test_question_words_reach_the_finder(setup):
    await saved(setup)
    result = await setup.agent(call("find_by_fields", filters="계약기간.끝 < 2027"), "찾았습니다.").ask("2027년 이전에 끝나는 계약 찾아 줘")
    assert "2027-12-31" in result.answer and "문서 2건" in result.answer


@pytest.mark.parametrize("filters,error", [
    ("용역대금 >= 1", "저장된 칸: 계약금액, 계약기간, 담당자"), ("담당자 = 1", "글자 칸"), ("계약기간 >= 2027-01-01", "계약기간.끝"), ("계약금액.끝 >= 1", "기간이 아니라"), ("계약기간.끝 = 2027-01-01", "between"),
    ("계약금액 <> 1억", "읽을 수 없습니다"), ("계약금액 >= 많이", "값을 읽을 수 없습니다"), ("계약금액 between 5 1", "앞이 뒤보다"), ("계약금액 between 5", "둘이어야"), ("계약기간.끝 >= 2027-13-01", "값을 읽을 수"), ("계약기간.끝 >= 2027-13", "값을 읽을 수"), ("계약기간.끝 <= 27", "값을 읽을 수"),
    ("", "비어"), ("아무 말", "읽을 수 없습니다"), ("계약금액 >= 1 <= 5", "읽을 수 없습니다"), ("계약금액 >= -5", "값을 읽을 수")])
async def test_bad_filters(setup, filters, error):
    await saved(setup)
    _, text = await setup.find(filters)
    assert text.startswith("오류") and error in text


async def test_find_before_saving(setup):
    await setup.index_all()
    _, text = await setup.find("계약금액 >= 1")
    assert "저장된 값이 없습니다" in text


# 저장한 뒤 바뀐 문서는 빼고 알림 (옛 값이 조건에 안 맞아도 알림 => 새 값은 맞을 수 있음)
async def test_stale_is_left_out(setup):
    await saved(setup)
    for title in ["가", "나"]:
        setup.write(f'문서/계약서/{title}.md', "계약금액: 9억원")
    await setup.index_all()
    _, text = await setup.find("계약금액 >= 1억")
    assert "문서 1건" in text and "낡은 2건은 뺐습니다. 다시 뽑아 저장하세요: 가, 나" in text and "| 다 " in text


# 정규화하지 못했거나 그 칸이 저장되지 않은 문서는 '모름' 으로 알림. 다른 조건에서 이미 아니면 알리지 않음
async def test_unknown_is_told(setup):
    setup.write("문서/계약서/라.md", "계약금액: 월 300만원\n계약기간: 2027. 1. 1. ~ 2027. 2. 1.")
    setup.write("문서/계약서/마.md", "계약금액: 5억원")
    setup.write("문서/계약서/바.md", "계약금액: 5원")
    await saved(setup)
    assert "조건으로 못 찾는 값 1개" in setup.approvals[0]
    _, text = await setup.find("계약금액 >= 100000000; 계약기간.끝 between 2027-01-01 2027-12-31")
    assert "모르는 2건은 뺐습니다: 라, 마)" in text and "문서 1건" in text


# 권한 (SC-003) : 못 보는 문서는 결과 · 건수 · 알림 · 칸 이름 어디에도 안 나옴
@pytest.mark.parametrize("filters", ["계약금액 >= 1", "계약금액 >= 100000000", "계약금액 = 120000000", "계약기간.끝 between 2027-01-01 2027-12-31", "비밀칸 >= 1", "없는칸 >= 1"])
async def test_permissions(setup, filters):
    await saved(setup)
    hidden = setup.doc_id("가")
    await setup.store.save_fields([FieldRecord(doc_id=hidden, content_hash="옛 지문", field="비밀칸", kind="money", value="1원", norm_num=1)])
    for groups in [["인사팀"], []]:                                        # 저장한 뒤 권한이 바뀜 · 그룹이 비어 아무에게도 안 보임
        setup.store.documents[hidden]["acl_groups"] = groups
        _, text = await setup.find(filters)
        assert "가 [" not in text and "1억 2천만원" not in text and "뺐습니다" not in text
        if "칸 >=" in filters:
            assert "저장된 칸: 계약금액, 계약기간, 담당자" in text


async def test_limit(setup):
    await saved(setup)
    _, text = await setup.find("계약금액 >= 1", limit=1)
    assert "문서 3건" in text and "앞의 1건만" in text and text.count("| 1억") + text.count("| 2억") + text.count("| 48,") == 1
    setup.index_settings["max_matches"] = 2
    _, text = await setup.find("계약금액 >= 1", limit=500)
    assert "앞의 2건만" in text


#######################################################################################################
# 3. 기록 · 설정
#######################################################################################################
@pytest.mark.parametrize("save_text", [False, True])
async def test_record_has_no_values(setup, tmp_path, save_text):
    await setup.index_all()
    result, _ = await setup.save()
    found, _ = await setup.find("계약금액 >= 1억")
    recorder = JsonlRecorder(folder=str(tmp_path / "logs"), save_text=save_text)
    recorder.write(question="저장", result=result)
    recorder.write(question="찾기", result=found)
    with open(tmp_path / "logs" / os.listdir(tmp_path / "logs")[0], encoding="utf-8") as f:
        lines = f.read().splitlines()
    assert ("1억 2천만원" in "".join(lines)) is save_text
    assert "8칸 저장" in format_run(json.loads(lines[0]), uses=[]) and "문서 2건" in format_run(json.loads(lines[1]), uses=[])


def tool_names(setup):
    return [spec.name for spec in setup.blocks()[0].info.tools]


async def test_off_means_no_tools(setup):
    setup.index_settings = {"enabled": False}
    assert tool_names(setup) == ["extract_fields", "save_extracted"]
    await setup.extract(target="가", list_name="계약서")
    assert "find_by_fields" not in str(setup.model.seen[0]["messages"][0].content)
    setup.index_settings, setup.options = {"enabled": True}, {"can_save_fields": False}          # 예약 실행 · MCP
    assert tool_names(setup) == ["extract_fields", "save_extracted", "find_by_fields"]


BASE = '[tools]\nenabled = ["rag", "read", "create", "extract"]\n'


def loaded_config(tmp_path, text, policy=None):
    folder = tmp_path / f'설정{len(os.listdir(tmp_path))}'
    folder.mkdir()
    policy_path = ""
    if policy is not None:
        policy_path = str(folder / "policy.toml")
        with open(policy_path, "w", encoding="utf-8") as f:
            f.write(policy)
    return load_config(path=write_config(folder, text), policy_path=policy_path)


def app_tools(config, **options):
    names:list = []
    for loaded in App(config=config, notify=lambda text: None).load_blocks(**options):
        names += [spec.name for spec in loaded.info.tools]
    return names


def test_config(tmp_path):
    index = "[tools.extract.index]\nenabled = true\n"
    config = loaded_config(tmp_path, BASE)
    assert config["tools"]["extract"]["index"]["enabled"] is False and "save_fields_to_index" not in app_tools(config) and "field_filters" not in config["tools"]["rag"]
    config = loaded_config(tmp_path, BASE + index)
    assert {"save_fields_to_index", "find_by_fields"} <= set(app_tools(config)) and config["tools"]["rag"]["field_filters"] is True
    assert "save_fields_to_index" not in app_tools(config, read_only=True) and "find_by_fields" in app_tools(config, read_only=True)
    assert "search_docs" in app_tools(config, without=["extract"])
    config = loaded_config(tmp_path, BASE + index + '[store]\nbackend = "uni"\n[store.uni]\nlib_path = "x"\ndir = "y"\n')
    assert {"save_fields_to_index", "find_by_fields"} <= set(app_tools(config)) and config["tools"]["rag"]["field_filters"] is True      # [bong][2026-12-29] UNI-INDEX 도 됨
    config = loaded_config(tmp_path, BASE + index + '[store]\nbackend = "uni"\n[store.uni]\nlib_path = "x"\ndir = "y"\ntype = "qdrant"\n[store.uni.server]\nurl = "http://127.0.0.1:6333"\nsource = "PC"\n')
    assert config["tools"]["extract"]["index"]["enabled"] is False and "서버에 둠" in config["tools"]["extract"]["index"]["off_reason"]
    config = loaded_config(tmp_path, BASE + index, policy='version = 1\n[fixed]\n"tools.extract.index.enabled" = false\n')        # 관리자 정책 (DA-014)
    assert config["tools"]["extract"]["index"]["enabled"] is False and "find_by_fields" not in app_tools(config)
    config = loaded_config(tmp_path, '[tools]\nenabled = ["rag"]\n[tools.rag]\nfield_filters = true\n' + index)                # 추출이 꺼지면 조건 인자도 없음
    assert "field_filters" not in config["tools"]["rag"]


@pytest.mark.parametrize("line", ['enabled = "yes"', "enabled = 1", "max_matches = 0", "max_matches = true", 'max_matches = "9"'])
def test_bad_config(tmp_path, line):
    with pytest.raises(ConfigError, match="tools.extract.index"):
        loaded_config(tmp_path, f'[tools.extract.index]\n{line}\n')
