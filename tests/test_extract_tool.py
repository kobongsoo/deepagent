#----------------------------------------------------------------------
# 서식 문서 항목 추출 시험 (DA-031) — 모델 포트 · 조각 고르기 · extract_fields · save_extracted · 설정
#----------------------------------------------------------------------
import asyncio
import io
import json
import os
import zipfile

import httpx
import pytest
from langchain_core.messages import AIMessage

from da_adapters import JsonlRecorder, LlmFieldReader
from da_adapters.field_reader import parse_json_object
from da_agent import DocAgent
from da_app.app import App
from da_app.config import load_config
from da_app.doctor import _check_extract
from da_app.extract_desk import AppExtractDesk
from da_app.history import format_run
from da_app.registry import load_blocks
from da_core import ConfigError, FieldDef, FieldSchema, ParsedChunk, PortError
from da_index import Indexer
from da_retrieve import Retriever
from da_tool_extract import pick_chunks, read_answer, split_markdown
from fakes import FakeEmbedder, FakeParser, FakeReranker, FakeStore, call, make_link, plain, scripted
from test_media_tool import write_config

SETTINGS = {"max_model_calls": 8, "max_tool_calls": 6, "time_budget_sec": 20}
SCHEMA = FieldSchema(name="", fields=[FieldDef(name="계약금액", kind="money"), FieldDef(name="담당자", kind="person")])


#######################################################################################################
# 1. 모델 포트
#######################################################################################################
# 가짜 모델 서버 -in : answers = 차례로 줄 글, forced_status = 모양 강제 요청에 줄 응답
class FakeServer:
    def __init__(self, answers, forced_status=200, wait_sec=0.0):
        self.answers, self.forced_status, self.wait_sec, self.bodies = list(answers), forced_status, wait_sec, []

    async def __call__(self, request):
        body = json.loads(request.content)
        self.bodies.append(body)
        await asyncio.sleep(self.wait_sec)
        if "response_format" in body and self.forced_status != 200:
            return httpx.Response(self.forced_status, json={"detail": "x"})
        return httpx.Response(200, json={"choices": [{"message": {"content": self.answers.pop(0)}}]})


def make_reader(server, json_mode="auto"):
    return LlmFieldReader(base_url="http://127.0.0.1:1/v1", model="m", json_mode=json_mode, transport=httpx.MockTransport(server))


async def ask(reader, timeout_sec=5):
    return await reader.read(chunks=["[0] 글"], schema={"type": "object"}, rules="규칙", timeout_sec=timeout_sec)


async def test_reader_falls_back_when_server_cannot_force():
    server = FakeServer(['{"가": []}', '{"나": []}'], forced_status=500)
    reader = make_reader(server)
    assert await ask(reader) == {"가": []} and await ask(reader) == {"나": []}
    assert ["response_format" in body for body in server.bodies] == [True, False, False]          # 한 번 거절당하면 다시 묻지 않음
    assert all(body["temperature"] == 0 and body["chat_template_kwargs"] == {"enable_thinking": False} for body in server.bodies)


async def test_reader_asks_again_once_when_json_is_broken():
    server = FakeServer(["계약금액은 …", '```json\n{"가": []}\n```'])
    assert await ask(make_reader(server, "prompt")) == {"가": []} and len(server.bodies) == 2
    server = FakeServer(["깨짐", "또 깨짐", '{"가": []}'])
    with pytest.raises(PortError, match="JSON"):
        await ask(make_reader(server, "prompt"))
    assert len(server.bodies) == 2


async def test_reader_time_limit_and_forced_error():
    with pytest.raises(PortError, match="시간 상한"):
        await ask(make_reader(FakeServer(["{}"], wait_sec=1), "prompt"), timeout_sec=0.05)
    with pytest.raises(PortError, match="500"):                                                  # 강제하라고 정했으면 몰래 바꾸지 않음
        await ask(make_reader(FakeServer(["{}"], forced_status=500), "schema"))


def test_parse_json_object():
    assert parse_json_object('<think>{"a"}</think> {"가": 1} 끝') == {"가": 1}
    assert parse_json_object("[1]") is None and parse_json_object("{깨짐") is None


# 준 적 없는 조각 번호 · 모르는 칸 · 빈 값은 버림 (FR-004)
def test_answer_with_unknown_chunk_is_dropped():
    answer = {"계약금액": [{"value": "1원", "chunk": 7}, {"value": "2원", "chunk": 1}, {"value": " ", "chunk": 0}, {"value": "3원", "chunk": True}, {"value": "2원", "chunk": 0}],
              "담당자": {"value": "김\n민수", "chunk": 0}, "모르는칸": [{"value": "x", "chunk": 0}]}
    assert read_answer(answer=answer, schema=SCHEMA, piece_count=2) == {"계약금액": [("2원", 1)], "담당자": [("김 민수", 0)]}
    assert read_answer(answer={"계약금액": "글"}, schema=SCHEMA, piece_count=2) == {"계약금액": [], "담당자": []}


#######################################################################################################
# 2. 조각 고르기
#######################################################################################################
def make_chunks(*texts):
    return [ParsedChunk(no=no, text=text) for no, text in enumerate(texts)]


def test_pick_all_when_short():
    chunks = make_chunks("가", "나")
    assert pick_chunks(chunks=chunks, schema=SCHEMA, max_chars=100) == chunks


def test_pick_related_within_limit():
    filler = "일반 조항이다. " * 40
    chunks = make_chunks(filler, filler, "제3조 계 약 금 액 은 48,000,000원", filler, "| 구분 | 이름 |\n|---|---|\n| 담당자 | 김민수 |", filler)
    picked = pick_chunks(chunks=chunks, schema=SCHEMA, max_chars=800)
    assert {2, 4} <= {chunk.no for chunk in picked} and sum(len(chunk.text) for chunk in picked) <= 800
    assert 3 in {chunk.no for chunk in picked}                                                  # 표 앞의 조각도 함께
    assert [chunk.no for chunk in picked] == sorted(chunk.no for chunk in picked)


# 한 칸의 조각이 많아도 다른 칸의 조각이 빠지지 않음
def test_pick_is_fair_between_fields():
    money = ["계약금액 관련 조항 " + "가" * 280 for _ in range(6)]
    picked = pick_chunks(chunks=make_chunks(*money, "나" * 200 + " 담당자 김민수"), schema=SCHEMA, max_chars=700)
    assert 6 in {chunk.no for chunk in picked}


def test_split_markdown_keeps_heading_path():
    chunks = split_markdown("# 계약서\n앞글\n## 제1장\n### 제1조\n가\n## 제2장\n나\n" + "긴 줄이다. " * 400)
    assert [chunk.path for chunk in chunks[:4]] == [["계약서"], ["계약서", "제1장"], ["계약서", "제1장", "제1조"], ["계약서", "제2장"]]
    assert split_markdown("  \n") == []


#######################################################################################################
# 3. 도구
#######################################################################################################
# 조각의 '칸: 값' 줄을 읽어 답하는 가짜 모델 포트
class FakeFieldReader:
    def __init__(self):
        self.calls:list = []
        self.changes:dict = {}                      # {'48,000,000원': '45,000,000원'} => 모델이 값을 틀리게 옮긴 척

    async def read(self, chunks, schema, rules, timeout_sec):
        self.calls.append({"chunks": chunks, "rules": rules, "timeout_sec": timeout_sec})
        if any("모델실패" in chunk for chunk in chunks):
            raise PortError("extract", "모델 서버 응답 500")
        answer:dict = {name: [] for name in schema["properties"]}
        for index, chunk in enumerate(chunks):
            for line in chunk.split("\n"):
                name, _, value = line.removeprefix(f'[{index}] ').partition(": ")
                if name in answer:
                    answer[name].append({"value": self.changes.get(value, value), "chunk": index})
        return answer


class Setup:
    def __init__(self, tmp_path):
        self.base = plain(os.path.realpath(str(tmp_path)))
        self.root, self.output_dir = f'{self.base}/문서', f'{self.base}/저장'
        for folder in ["문서/계약서", "밖", "목록"]:
            (tmp_path / folder).mkdir(parents=True)
        self.write("문서/계약서/가.md", "계약금액: 48,000,000원\n담당자: 김민수\n\n제3조 대금은 금 사천팔백만원정으로 한다")
        self.write("문서/계약서/나.md", "계약금액: 1,200만원\n\n기타 조항")
        self.write("문서/계약서/.숨김.md", "계약금액: 9원")
        self.write("밖/비밀.md", "계약금액: 7원")
        self.write("목록/계약서.yaml", "fields:\n  - name: 계약금액\n    kind: money\n    required: true\n  - name: 담당자\n    kind: person\n    required: true\n")
        self.store, self.parser = FakeStore(), FakeParser()
        self.indexer = Indexer(parser=self.parser, embedder=FakeEmbedder(), store=self.store, extensions=[".md"])
        self.retriever = Retriever(store=self.store, embedder=FakeEmbedder(), reranker=FakeReranker())
        self.reader, self.notices, self.approvals, self.can_save, self.options = FakeFieldReader(), [], [], True, {}

    def write(self, name, text):
        with open(f'{self.base}/{name}', "w", encoding="utf-8") as f:
            f.write(text)

    def blocks(self):
        settings = {"block": "da_tool_extract:ExtractToolBlock", "schema_dir": f'{self.base}/목록', "read_roots": [self.root], "extensions": [".md"],
                    "output_dir": self.output_dir, "can_save": self.can_save, **self.options}
        ports = {"doc_search": self.retriever, "doc_parser": self.parser, "field_reader": self.reader,
                 "extract_desk": AppExtractDesk(settings=settings, notify=self.notices.append)}
        return load_blocks(tools_config={"enabled": ["extract"], "extract": settings}, ports=ports, groups=["all"], index_groups=["all"], notify=self.notices.append)

    def agent(self, *script, answer=None, **settings):
        approver = None
        if answer is not None:
            def approver(name, args, reason):
                self.approvals.append(plain(reason))
                return answer
        self.model = scripted(*[AIMessage(content=item) if isinstance(item, str) else item for item in script])
        return DocAgent(model=self.model, blocks=self.blocks(), settings={**SETTINGS, **settings}, notify=self.notices.append, approver=approver)

    # 도구를 한 번 부르고 (결과, 모델에 돌아간 글)
    async def extract(self, target="계약서", **args):
        result = await self.agent(call("extract_fields", target=target, **args), "뽑았습니다.").ask("뽑아 줘")
        return result, str(self.model.seen[-1]["messages"][-1].content)


@pytest.fixture
def setup(tmp_path):
    return Setup(tmp_path)


# 폴더 → 문서마다 한 줄, 값 · 찾지 못함 · 확인할 것, 답 아래에 표가 그대로
async def test_folder_becomes_table(setup):
    result, text = await setup.extract(list_name="계약서")
    assert "| 가 | 48,000,000원 | 김민수 |  |" in text and "| 나 | 1,200만원 | (찾지 못함) | 담당자: 꼭 필요한 칸인데 찾지 못함 |" in text
    assert "문서 2건 · 맞음 3 · 확인 필요 0 · 찾지 못함 1" in text and "숨김" not in text
    assert result.answer.startswith("뽑았습니다.") and "| 가 | 48,000,000원 | 김민수 |  |" in result.answer
    assert "다시 쓰지 말고" in text and "프로그램이" not in result.answer
    assert result.tool_calls[0].extraction == {"fields": ["계약금액", "담당자"], "docs": 2, "ok": 3, "check": 0, "missing": 1, "failed": 0}
    assert result.evidence_seen == 2


@pytest.mark.parametrize("target", ["계약서 폴더", "문서/계약서", "가.md, 나.md", "가,나"])
async def test_target_forms(setup, target, monkeypatch):
    monkeypatch.chdir(setup.base)
    _, text = await setup.extract(target=target, fields="계약금액")
    assert "문서 2건 · 맞음 2" in text and "말씀하신 칸: 계약금액" in text


# 쪽 · 절 경로가 근거로 붙음
async def test_place_is_shown(setup, monkeypatch):
    parse = setup.parser.parse

    async def with_pages(path):
        parsed = await parse(path)
        for chunk in parsed.chunks:
            chunk.page_from, chunk.page_to, chunk.path = 3, 4, ["제2장 대금", "제3조"]
        parsed.warnings = ["OCR 부분 10/37쪽 (상한)", "글꼴 없음"]
        return parsed
    monkeypatch.setattr(setup.parser, "parse", with_pages)
    _, text = await setup.extract(target="가.md", fields="계약금액")
    assert "- 가 — 계약금액: 3~4쪽 · 제2장 대금 > 제3조" in text and "OCR 부분 10/37쪽" in text and "글꼴" not in text


# 파서가 붙인 '[문서 이름 > 절]' 줄은 모델에 주지 않음 => 파일 이름을 값으로 뽑지 못하게
async def test_head_line_is_removed(setup):
    setup.write("문서/공문_04.md", "[공문_04 > 제1조]\n문서번호: 인사-4\n[공문_04]\n[붙임]")
    await setup.extract(target="공문_04", fields="문서번호")
    assert setup.reader.calls[0]["chunks"] == ["[0] 문서번호: 인사-4", "[1] [붙임]"]


# 한 조각에 합쳐진 절들을 나눠, 값이 있는 절이 근거로 보임. 절도 쪽도 모르면 청크 번호
async def test_merged_sections_are_split(setup):
    setup.write("문서/합침.md", "[합침 > 제1조]\n목적\n[합침 > 제2장 > 제3조 (대금)]\n계약금액: 5,000원\n\n담당자: 김민수")
    _, text = await setup.extract(target="합침", list_name="계약서")
    assert "- 합침 — 계약금액: 제2장 > 제3조 (대금) / 담당자: 청크 1" in text


# 모델이 옮기다 바꾼 값은 확인 필요 (US2)
async def test_changed_value_needs_check(setup):
    setup.reader.changes = {"48,000,000원": "45,000,000원", "김민수": "김민석"}
    result, text = await setup.extract(target="가", list_name="계약서")
    assert "| 가 | ⚠ 45,000,000원 | ⚠ 김민석 | 계약금액: 원문에서 찾지 못함 / 담당자: 원문에서 찾지 못함 |" in text
    assert result.tool_calls[0].extraction["check"] == 2


async def test_two_values(setup):
    setup.write("문서/둘.md", "계약금액: 5,000원\n\n계약금액: 7,000원\n\n계약금액: 5천원")
    _, text = await setup.extract(target="둘", fields="계약금액")
    assert "| 둘 | 5,000원 | 계약금액: 값이 2개 (다른 값: 7,000원) |" in text
    setup.write("목록/여럿.yaml", "fields:\n  - name: 계약금액\n    kind: money\n    multiple: true\n")
    _, text = await setup.extract(target="둘", list_name="여럿")
    assert "| 둘 | 5,000원 / 7,000원 |  |" in text


# 읽기 폴더 밖 · 밖을 가리키는 링크 · 문서중앙화 · 없는 이름은 읽지 않음
async def test_refuses_outside(setup):
    make_link(f'{setup.base}/밖', f'{setup.root}/링크')
    for target in [f'{setup.base}/밖', f'{setup.base}/밖/비밀.md', "링크", "../밖", "m_12", "없는 폴더", ""]:
        _, text = await setup.extract(target=target, fields="계약금액")
        assert text.startswith("오류"), target
        assert "7원" not in text and "읽을 수 있는 문서가 없습니다" not in text                       # 범위 밖 폴더는 있는지도 알리지 않음
    assert setup.reader.calls == []


# 켜졌을 때만 지시문에 규칙이 붙음
async def test_prompt_rule(setup):
    await setup.extract(target="가", fields="계약금액")
    assert "첫 도구로 extract_fields 를 부른다" in str(setup.model.seen[0]["messages"][0].content)


async def test_asks_for_fields(setup):
    _, text = await setup.extract()
    assert "사용자에게 물어보세요" in text and "계약서" in text
    _, text = await setup.extract(list_name="청구서")
    assert "칸 목록이 없습니다: 청구서" in text


# 권한이 안 맞는 색인 문서는 이름도 보이지 않고 수만 (d_ 번호 · 파일 둘 다)
async def test_hidden_documents_are_counted_only(setup):
    await setup.indexer.index(path=f'{setup.root}/계약서/가.md', groups=["인사팀"])
    await setup.indexer.index(path=f'{setup.root}/계약서/나.md', groups=["all"])
    ids = {document["title"]: doc_id for doc_id, document in setup.store.documents.items()}
    _, text = await setup.extract(target="계약서", fields="계약금액")
    assert "볼 수 없는 문서 1건은 뺐습니다" in text and "| 나 |" in text and "| 가 |" not in text and "48,000,000" not in text
    _, text = await setup.extract(target=f'{ids["가"]}, {ids["나"]}', fields="계약금액")
    assert "볼 수 없는 문서 1건은 뺐습니다" in text and "1,200만원" in text and "48,000,000" not in text


async def test_limits_and_failures(setup, monkeypatch):
    setup.write("문서/계약서/다.md", "깨짐")
    setup.write("문서/계약서/라.md", "모델실패")
    _, text = await setup.extract(fields="계약금액")
    assert "| 다 | 읽기 실패 | 읽기 실패: 깨진 파일 |" in text and "| 라 | 읽기 실패 |" in text and "읽기 실패 2건" in text and "맞음 2" in text
    setup.options = {"max_files": 1}
    _, text = await setup.extract(fields="계약금액")
    assert "문서가 4건이라 앞의 1건만" in text and "나머지 3건" in text and "문서 1건" in text


# 시간이 다 되면 끝난 문서까지만
async def test_total_time_limit(setup, monkeypatch):
    read = setup.reader.read

    async def slow(**args):
        await asyncio.sleep(0.15)
        return await read(**args)
    monkeypatch.setattr(setup.reader, "read", slow)
    setup.options = {"max_total_sec": 0.1}
    _, text = await setup.extract(fields="계약금액")
    assert "문서 1건은 하지 못했습니다" in text and "| 가 |" in text and "| 나 |" not in text


# 글 저장을 끈 기록에는 값이 없고 칸 이름 · 개수만 (FR-011 · SC-006)
@pytest.mark.parametrize("save_text", [False, True])
async def test_record_has_counts_only(setup, tmp_path, save_text):
    result, _ = await setup.extract(list_name="계약서")
    JsonlRecorder(folder=str(tmp_path / "logs"), save_text=save_text).write(question="뽑아 줘", result=result)
    with open(tmp_path / "logs" / os.listdir(tmp_path / "logs")[0], encoding="utf-8") as f:
        line = f.read()
    assert ("48,000,000" in line) is save_text and ("김민수" in line) is save_text
    assert json.loads(line)["tool_calls"][0]["extraction"]["ok"] == 3
    assert "문서 2건 · 맞음 3 · 찾지 못함 1" in format_run(json.loads(line), uses=[])


#######################################################################################################
# 4. 저장
#######################################################################################################
def sheet_text(path):
    with zipfile.ZipFile(io.BytesIO(open(path, "rb").read())) as archive:
        return archive.read("xl/sharedStrings.xml").decode("utf-8")


async def test_save_in_next_question_after_approval(setup):
    setup.reader.changes = {"김민수": "김민석"}
    agent = setup.agent(call("extract_fields", target="계약서", list_name="계약서"), "뽑음", call("save_extracted", file_name="계약목록"), "저장함", answer=True)
    first = await agent.ask("뽑아 줘", session_id="s1")
    result = await agent.ask("엑셀로 저장해 줘", session_id="s1")
    assert len(setup.approvals) == 1
    assert "계약목록.xlsx" in setup.approvals[0] and "문서 2건" in setup.approvals[0] and "확인 필요 1" in setup.approvals[0]
    text = sheet_text(f'{setup.output_dir}/계약목록.xlsx')
    for value in ["48,000,000원", "김민석", "1,200만원"]:
        assert value in text and value in first.answer
    assert "⚠" not in text and "확인 필요" in text and result.tool_calls[0].approval == "approved"
    assert "| 가 |" not in result.answer                                      # 저장한 답에는 표를 또 붙이지 않음


async def test_save_refusals(setup):
    # 1) 거절하면 파일 없음
    script = [call("extract_fields", target="계약서", fields="계약금액"), call("save_extracted", file_name="목록.xlsx"), "끝"]
    await setup.agent(*script, answer=False).ask("뽑아서 저장")
    assert not os.path.exists(setup.output_dir)
    # 2) 같은 이름은 덮어쓰지 않고, 승인도 묻지 않음
    os.mkdir(setup.output_dir)
    setup.write("저장/목록.xlsx", "원래 것")
    setup.approvals.clear()
    await setup.agent(*script, answer=True).ask("뽑아서 저장")
    assert open(f'{setup.output_dir}/목록.xlsx', encoding="utf-8").read() == "원래 것" and setup.approvals == []
    # 3) 다른 대화의 표는 저장하지 않음 · 이름에 폴더를 넣을 수 없음
    agent = setup.agent(call("extract_fields", target="계약서", fields="계약금액"), "뽑음", call("save_extracted", file_name="새.xlsx"), "끝",
                        call("save_extracted", file_name="../새.xlsx"), "끝", answer=True)
    await agent.ask("뽑아 줘", session_id="s1")
    await agent.ask("저장", session_id="s2")
    assert "저장할 표가 없습니다" in str(setup.model.seen[-1]["messages"][-1].content)
    await agent.ask("저장", session_id="s1")
    assert os.listdir(setup.output_dir) == ["목록.xlsx"] and setup.approvals == []


async def test_no_save_tool_when_read_only(setup):
    agent = setup.agent("끝", read_only=True)
    await agent.ask("안녕")
    assert "extract_fields" in setup.model.seen[0]["tools"] and "save_extracted" not in setup.model.seen[0]["tools"]
    setup.can_save = False
    assert [tool.name for tool in setup.blocks()[0].tools] == ["extract_fields"]


# 표를 깨는 글자가 든 값도 화면 · 엑셀에 그대로
async def test_odd_letters_in_value(setup):
    setup.write("문서/기호.md", "비고: 가|나 =1+1")
    setup.can_save = True
    script = [call("extract_fields", target="기호", fields="비고"), call("save_extracted", file_name="기호.xlsx"), "끝"]
    result = await setup.agent(*script, answer=True).ask("저장")
    assert "가\\|나 =1+1" in result.answer and "가|나 =1+1" in sheet_text(f'{setup.output_dir}/기호.xlsx')


#######################################################################################################
# 5. 설정 · 조립
#######################################################################################################
ON = '[tools]\nenabled = ["read", "create", "extract"]\n'


async def test_config_off_and_external_address(tmp_path):
    config = load_config(path=write_config(tmp_path, ""), policy_path="")
    assert "extract" not in config["tools"]["enabled"]
    (tmp_path / "밖").mkdir()
    config = load_config(path=write_config(tmp_path / "밖", ON + '[llm]\nbase_url = "https://api.example.com/v1"\n'), policy_path="")
    assert "extract" not in config["tools"]["enabled"] and "사내" in config["tools"]["extract"]["off_reason"]
    app = App(config=config, notify=lambda text: None)
    assert "사내" in await _check_extract(app) and app.make_extract_ports() == {}


async def test_config_on(tmp_path):
    (tmp_path / "문서").mkdir()
    extra = ON + f'[tools.read]\nread_roots = ["{plain(str(tmp_path))}/문서"]\n[tools.create]\noutput_dir = "{plain(str(tmp_path))}/저장"\n'
    config = load_config(path=write_config(tmp_path, extra), policy_path="")
    assert config["tools"]["extract"]["read_roots"] == config["tools"]["read"]["read_roots"] and os.path.isabs(config["tools"]["extract"]["schema_dir"])
    os.makedirs(config["tools"]["extract"]["schema_dir"])
    with open(os.path.join(config["tools"]["extract"]["schema_dir"], "틀림.yaml"), "w", encoding="utf-8") as f:
        f.write("fields: 1")
    app = App(config=config, notify=lambda text: None)
    names = {read_only: [tool.name for loaded in app.load_blocks(read_only=read_only) for tool in loaded.tools] for read_only in [False, True]}
    assert "save_extracted" in names[False] and "extract_fields" in names[True] and "save_extracted" not in names[True]
    assert "칸 목록 0개" in await _check_extract(app)
    problems = [problem for loaded in app.load_blocks() for problem in loaded.block.problems()]
    assert any("틀림.yaml" in problem for problem in problems)


@pytest.mark.parametrize("line, enabled", [("max_files = 0", True), ('json_mode = "글"', True)])
def test_config_wrong_value(tmp_path, line, enabled):
    with pytest.raises(ConfigError, match="tools.extract"):
        load_config(path=write_config(tmp_path, ON + f'[tools.extract]\n{line}\n'), policy_path="")


@pytest.mark.parametrize("enabled, has_block, can_save", [('"read"', True, False), ('"create"', False, None)])
def test_config_follows_other_tools(tmp_path, enabled, has_block, can_save):
    config = load_config(path=write_config(tmp_path, f'[tools]\nenabled = [{enabled}, "extract"]\n'), policy_path="")
    assert ("extract" in config["tools"]["enabled"]) is has_block and config["tools"]["extract"].get("can_save") is can_save


# 레시피에 적은 도구만 : extract_fields 만 허용하면 뽑기는 되고 저장 도구는 없음 (US4)
async def test_recipe_can_use_list_by_name(setup):
    recipe = {"name": "계약정리", "steps": "1. 계약서 폴더를 '계약서' 칸 목록으로 뽑는다", "allowed_tools": ["extract_fields"]}
    result = await setup.agent(call("extract_fields", target="계약서", list_name="계약서"), "뽑음", recipe=recipe).ask("해 줘")
    assert "| 가 | 48,000,000원 | 김민수 |  |" in result.answer
    assert "extract_fields" in setup.model.seen[0]["tools"] and "save_extracted" not in setup.model.seen[0]["tools"]
