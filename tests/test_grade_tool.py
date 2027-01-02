#----------------------------------------------------------------------
# 문서 등급 확인 도구 시험 — check_grade (DA-018)
#----------------------------------------------------------------------
import os

import pytest
from langchain_core.messages import AIMessage

from da_adapters import JsonlRecorder, read_runs
from da_agent import DocAgent
from da_app.app import App
from da_app.config import DEFAULT_CONFIG_PATH, load_config
from da_app.grade_setup import make_grade_checker
from da_app.registry import load_blocks
from da_core import RUN_SCOPE, FileText, GradeNote, RunScope, canonical_path
from da_index import Indexer
from da_retrieve import Retriever
from fakes import FakeEmbedder, FakeParser, FakeReranker, FakeStore, call, make_link, plain, scripted


# 받은 글을 적어 두고 정해진 결과를 돌려주는 가짜 검사기
class FakeChecker:
    def __init__(self):
        self.texts:list = []
        self.changes:dict = {}

    async def check(self, text, client_ref=""):
        self.texts.append(text)
        assert client_ref.startswith("deepagent:")
        values = {"grade": "S", "confidence": 0.91, "keywords": ["단가"], "checked_chars": len(text), "total_chars": len(text)}
        return GradeNote(**{**values, **self.changes})


class Setup:
    def __init__(self, tmp_path):
        self.base = plain(canonical_path(str(tmp_path)))
        for folder in ["문서/공개", "문서/새판", "밖"]:
            (tmp_path / folder).mkdir(parents=True)
        self.write("문서/공개/여비.md", "숙박비 한도는 7만원")
        self.write("밖/비밀.md", "밖 비밀")
        self.store, embedder = FakeStore(), FakeEmbedder()
        self.parser = FakeParser()
        self.indexer = Indexer(parser=self.parser, embedder=embedder, store=self.store, extensions=[".md"])
        self.retriever = Retriever(store=self.store, embedder=embedder, reranker=FakeReranker())
        self.checker = FakeChecker()
        self.groups = ["all"]

    def write(self, name, text):
        with open(f'{self.base}/{name}', "w", encoding="utf-8") as f:
            f.write(text)

    def blocks(self):
        config = {"enabled": ["rag", "grade"], "rag": {"block": "da_tool_rag:RagToolBlock"},
                  "grade": {"block": "da_tool_document:GradeToolBlock", "read_roots": [f'{self.base}/문서'], "extensions": [".md"]}}
        ports = {"doc_search": self.retriever, "doc_parser": self.parser, "grade_checker": self.checker}
        return load_blocks(tools_config=config, ports=ports, groups=self.groups, index_groups=["all"], notify=lambda text: None)

    # 도구 하나를 바로 부름 -out: (돌려준 글, 장부)
    async def check(self, target):
        scope = RunScope(question="등급?")
        token = RUN_SCOPE.set(scope)
        try:
            return plain(await self.blocks()[1].tools[0].ainvoke({"target": target})), scope
        finally:
            RUN_SCOPE.reset(token)


@pytest.fixture
def setup(tmp_path):
    return Setup(tmp_path)


#######################################################################################################
# 1. 등급 묻기
#######################################################################################################
async def test_indexed_document(setup):
    await setup.indexer.index(f'{setup.base}/문서', ["all"])
    doc_id = list(setup.store.documents)[0]
    text, scope = await setup.check(f'[{doc_id}]')
    assert len(setup.checker.texts) == 1 and "숙박비 한도는 7만원" in setup.checker.texts[0]
    assert "예상 등급: S (민감) · 확률 0.91" in text and f'[{doc_id}]' in text and "모두" in text and "공식 등급은 아니" in text
    assert "7만원" not in text                                      # 문서 글은 모델에 가지 않음
    assert [evidence.doc_id for evidence in scope.evidence] == [doc_id]


async def test_long_indexed_document_is_sent_whole(setup):
    setup.write("문서/공개/여비.md", "가" * 30000 + "끝글자")
    await setup.indexer.index(f'{setup.base}/문서', ["all"])
    await setup.check(list(setup.store.documents)[0])
    assert setup.checker.texts[0].endswith("끝글자")


@pytest.mark.parametrize("target", ["여비.md", "여비"])
async def test_plain_file(setup, target):
    text, scope = await setup.check(target)
    assert setup.checker.texts == ["숙박비 한도는 7만원"] and "예상 등급: S" in text and "7만원" not in text
    assert scope.evidence[0].doc_id.startswith("f_") and f'[{scope.evidence[0].doc_id}]' in text


async def test_same_name_files_are_asked(setup):
    setup.write("문서/새판/여비.md", "다른 글")
    text, _ = await setup.check("여비.md")
    assert setup.checker.texts == [] and "2. " in text and "짐작하지 말고" in text


# 번호 · 날짜만 다른 파일이 하나면 그 파일
@pytest.mark.parametrize("target", ["주차운영안내", "주차 운영안내.md", "주차운영안내_22.01.25"])
async def test_number_and_date_are_ignored(setup, target):
    setup.write("문서/새판/16.주차운영안내_22.01.25.md", "주차 글")
    setup.write("문서/새판/주차운영안내해설.md", "다른 글")
    setup.write("밖/17.주차운영안내_23.01.25.md", "밖 글")
    text, _ = await setup.check(target)
    assert setup.checker.texts == ["주차 글"] and "16.주차운영안내_22.01.25" in text


# 비슷한 것뿐이거나 여럿이면 보내지 않고 물음 / 너무 짧은 말은 찾지 않음
@pytest.mark.parametrize("files, target, shown", [(["해외여비규정"], "여비규정", True), (["1.여비규정", "2.여비규정"], "여비규정", True),
                                                  (["해외여비규정"], "규", False), (["여비규정"], "문서/새판/여비", False)])
async def test_similar_names_are_asked(setup, files, target, shown):
    for name in files:
        setup.write(f'문서/새판/{name}.md', f'{name} 글')
    text, _ = await setup.check(target)
    assert setup.checker.texts == [] and "짐작하지 말고" in text
    assert all((f'/{name}.md' in text) is shown for name in files)


# 내용이 똑같은 사본은 묻지 않고 하나로, 하나라도 다르면 다른 것끼리만 보이며 물음
@pytest.mark.parametrize("names", [["여비.md", "여비.md"], ["1.휴가규정_22.01.25.md", "2.휴가규정.md"]])
async def test_same_content_copies(setup, names):
    target = "여비.md" if names[0] == "여비.md" else "휴가규정"
    setup.write(f'문서/공개/{names[0]}', "같은 글")
    setup.write(f'문서/새판/{names[1]}', "같은 글")
    text, _ = await setup.check(target)
    assert setup.checker.texts == ["같은 글"] and "예상 등급: S" in text
    (setup.checker.texts).clear()
    os.mkdir(f'{setup.base}/문서/셋')
    setup.write(f'문서/셋/{names[1]}', "다른 글")
    text, _ = await setup.check(target)
    assert setup.checker.texts == [] and "1. " in text and "2. " in text and "3. " not in text


# 폴더 밖을 가리키는 바로가기는 목록에도 보이지 않음
async def test_outside_link_is_hidden(setup):
    setup.write("밖/해외여비규정.md", "밖 글")
    make_link(f'{setup.base}/밖/해외여비규정.md', f'{setup.base}/문서/새판/국내여비규정.md')
    assert make_link(f'{setup.base}/밖', f'{setup.base}/문서/새판/바깥폴더')      # [bong][2026-12-23] 폴더 바로가기도
    text, _ = await setup.check("여비규정")
    assert setup.checker.texts == [] and "해외여비규정" not in text and "국내여비규정" not in text


async def test_partial_is_told(setup):
    setup.checker.changes = {"grade": "O", "checked_chars": 5}
    text, _ = await setup.check("여비.md")
    assert "앞 5자만" in text and "더 높은 등급" in text


async def test_partly_scanned_is_told(setup):
    async def read_text(**kwargs):
        return FileText(text="일부 글", warnings=["OCR 쪽 상한"])
    setup.parser.read_text = read_text
    text, _ = await setup.check("여비.md")
    assert "일부만 읽었습니다" in text


#######################################################################################################
# 2. 모르면 모른다고 · 보내면 안 되는 글
#######################################################################################################
@pytest.mark.parametrize("grade", ["unknown", "skipped"])
async def test_no_grade_no_guess(setup, grade):
    setup.checker.changes = {"grade": grade, "confidence": 0.99, "reason": "등급 서버에 연결할 수 없음"}
    text, scope = await setup.check("여비.md")
    assert text.startswith("오류") and "연결할 수 없음" in text and "짐작하지 말고" in text
    assert "예상 등급" not in text and scope.evidence == []


@pytest.mark.parametrize("target, reason", [("없는파일.md", "오류"), ("밖/비밀.md", "오류"), ("d_0000000000000000", "문서 없음"),
                                            (" ", "비어 있습니다"), ("f_0123456789abcdef", "파일 이름이나 경로로")])
async def test_nothing_is_sent(setup, target, reason):
    if target.startswith("밖"):
        target = f'{setup.base}/{target}'
    text, _ = await setup.check(target)
    assert setup.checker.texts == [] and "예상 등급" not in text and "오류" in text and reason in text


async def test_acl_is_checked(setup):
    await setup.indexer.index(f'{setup.base}/문서', ["hr"])
    for target in [list(setup.store.documents)[0], "여비.md"]:
        text, _ = await setup.check(target)
        assert setup.checker.texts == [] and text.startswith("오류") and "짐작하지 말고" in text


#######################################################################################################
# 3. 에이전트 · 기록
#######################################################################################################
async def test_record_has_grade(setup, tmp_path):
    model = scripted(call("check_grade", target="여비.md"), AIMessage(content="예상 등급은 S 입니다."))
    agent = DocAgent(model=model, blocks=setup.blocks(), notify=lambda text: None,
                     settings={"max_model_calls": 8, "max_tool_calls": 6, "time_budget_sec": 20, "subagents": ["researcher"]})
    result = await agent.ask("여비.md 보안등급이 뭐야?")
    record = result.tool_calls[0]
    assert (record.name, record.ok, record.grade, record.grade_confidence, record.approval) == ("check_grade", True, "S", 0.91, "none")
    JsonlRecorder(folder=str(tmp_path / "logs")).write(question="질문", result=result)
    rows, _ = read_runs(str(tmp_path / "logs"))
    assert rows[0]["tool_calls"][0]["grade"] == "S"


def test_rule_names_the_tool(setup):
    rules = setup.blocks()[1].block.prompt_rules()
    assert "먼저 search_docs" in rules and "check_grade 를 불러 확인한 것만" in rules and "이름을 check_grade 에 그대로" in rules


def test_not_for_subagents(setup):
    spec = setup.blocks()[1].info.tools[0]
    assert spec.for_subagents is False and spec.side_effect == "read"


#######################################################################################################
# 4. 설정
#######################################################################################################
# -in : extra = 이 컴퓨터 설정에 더할 글 -out: load_config 결과
def make_config(tmp_path, extra:str="", policy:str="")->dict:
    folder = plain(str(tmp_path))                           # 윈도우 경로의 역슬래시는 큰따옴표 글에서 다른 뜻
    with open(DEFAULT_CONFIG_PATH, encoding="utf-8") as f:
        (tmp_path / "config.toml").write_text(f.read(), encoding="utf-8")
    local = f'[llm]\nmodel = "m"\nbase_url = "http://127.0.0.1:1/v1"\n[tools.read]\nread_roots = ["{folder}/가", "{folder}/나"]\nmax_file_mb = 3\n{extra}'
    (tmp_path / "config.local.toml").write_text(local, encoding="utf-8")
    (tmp_path / "policy.toml").write_text(policy, encoding="utf-8")
    return load_config(path=str(tmp_path / "config.toml"), policy_path=str(tmp_path / ("policy.toml" if policy else "없음.toml")))


ON = '[guard.classify]\nenabled = true\nbase_url = "http://127.0.0.1:9100"\n'


def test_off_by_default(tmp_path):
    # [bong][2027-01-01] image 는 기본 켜짐이라 그림 모델이 있는 컴퓨터에만 있음 (DA-045)
    # [bong][2027-01-02] audio 도 기본 켜짐이라 음성 모델이 있는 컴퓨터에만 있음 (DA-049)
    assert [name for name in make_config(tmp_path)["tools"]["enabled"] if name not in ["image", "audio"]] == ["rag", "index", "shell", "read", "create", "survey"]


def test_on_shares_read_settings(tmp_path):
    tools = make_config(tmp_path, extra=ON)["tools"]
    assert "grade" in tools["enabled"] and tools["grade"]["read_roots"] == tools["read"]["read_roots"]
    assert tools["grade"]["max_file_mb"] == 3 and tools["grade"]["block"] == "da_tool_document:GradeToolBlock"


def test_off_when_read_is_off(tmp_path):
    assert make_config(tmp_path, extra=ON + '[tools]\nenabled = ["rag", "grade"]\n')["tools"]["enabled"] == ["rag"]


def test_policy_limits_folders(tmp_path):
    for name in ["가", "나"]:
        (tmp_path / name).mkdir()
    tools = make_config(tmp_path, extra=ON, policy=f'version = 1\nname = "시험"\n[read_roots]\nwithin = ["{plain(str(tmp_path))}/나"]\n')["tools"]
    assert len(tools["read"]["read_roots"]) == 1 and tools["grade"]["read_roots"] == tools["read"]["read_roots"]


async def test_longer_than_save_check(tmp_path):
    config = make_config(tmp_path, extra=ON)
    app = App(config=config, notify=lambda text: None)
    assert (app.grade_checker.max_chunks, app.grade_checker.total_timeout_sec) == (4, 8.0)
    assert (app.document_grade_checker.max_chunks, app.document_grade_checker.total_timeout_sec) == (20, 20.0)
    assert make_grade_checker(config).max_chunks == 4               # 덮어쓴 값이 설정에 남지 않음
    await app.aclose()
