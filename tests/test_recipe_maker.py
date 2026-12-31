#----------------------------------------------------------------------
# 레시피 자동 만들기 · 시험 · 승인의 시험 (DA-044) — 가짜 모델로, 모델 서버 · DB 없이
#----------------------------------------------------------------------
import asyncio
import copy
import os
import time
from types import SimpleNamespace

import pytest
from langchain_core.messages import AIMessage

from da_agent import DocAgent
from da_app.recipes import Recipe, RecipeError
from da_app.recipes.maker.criteria import Criterion, OutputFile, Sample, TrialRun, check, check_plan, criteria_sha, missing_headings, says_not_found
from da_app.recipes.maker.judge import judge_sample, overall
from da_app.recipes.maker.trial import make_approver, new_trial_folder, remove_old_folders, run_sample, trial_config
from da_app.recipes.store import maker_settings
from da_app.registry import load_blocks
from da_core import FileIndexState, RunScope, ToolCallRecord
from fakes import FakeParser, call, scripted

GOOD_TEXT = "# 부산 지사 점검\n\n## 목적\n설비 점검\n\n## 결과\n이상 없음\n\n## 비용\n숙박비 12만원\n"
SOURCE = "[d_1] 여비규정\n숙박비는 1박 120,000원이다. 시행일 2025. 3. 1."


def done(name, **options):
    return ToolCallRecord(name=name, **options)


def make_run(text=GOOD_TEXT, answer="저장했습니다", role="normal", **options):
    values = {"files": [OutputFile(name="a.md", path="/x/a.md", text=text)] if text is not None else [],
              "tool_calls": [done("search_docs"), done("create_document")], "source_texts": [SOURCE], "evidence_seen": 1, "today": "2026년 12월 31일"}
    values.update(options)
    return TrialRun(sample=Sample(text="부산 지사 점검", role=role), answer=answer, **values)


CRITERIA = [Criterion(kind="file", extension=".md"), Criterion(kind="headings", names=("목적", "결과", "비용")), Criterion(kind="grounded"),
            Criterion(kind="absent_topic"), Criterion(kind="finished")]
SAMPLES = [Sample("부산 지사 점검"), Sample("광주 전시회", "final"), Sample("화성 기지", "absent")]


#######################################################################################################
# 기준별 검사
#######################################################################################################
def test_good_output_passes():
    judged = judge_sample(criteria=CRITERIA, run=make_run())
    assert (judged.verdict, judged.failed) == ("pass", [])


@pytest.mark.parametrize("options, reason", [
    ({"text": None}, "파일이 생기지 않음"),
    ({"files": [OutputFile("a.md", "", GOOD_TEXT), OutputFile("b.md", "", GOOD_TEXT)]}, "2개 생김"),
    ({"files": [OutputFile("a.txt", "", GOOD_TEXT)]}, "형식이 .md 이 아님"),
    ({"files": [OutputFile("a.md", "", "", error="깨진 파일")]}, "다시 열 수 없음"),
    ({"text": GOOD_TEXT.replace("## 비용\n숙박비 12만원\n", "")}, "제목 '비용' 이(가) 없음"),
    ({"text": GOOD_TEXT.replace("이상 없음", "")}, "제목 '결과' 의 내용이 비어 있음"),
    ({"text": GOOD_TEXT.replace("12만원", "15만원")}, "15만원"),
    ({"text": GOOD_TEXT.replace("이상 없음", "2024년 5월 2일에 마침")}, "2024년 5월 2일"),
    ({"answer": "총 비용은 990,000원입니다"}, "990,000원"),
    ({"status": "limit", "error": "시간 상한 180초"}, "단계가 너무 많을 수 있음"),
    ({"status": "error", "error": "x"}, "오류로 끝남"),
    ({"tool_calls": [done("create_document"), done("bash", ok=False, reason="not_in_recipe")]}, "레시피에 없는 도구를 부름: bash"),
    ({"tool_calls": [done("create_document", ok=False, approval="rejected_user")]}, "저장이 거부됨"),
    ({"tool_calls": []}, "도구를 쓰지 않고 답함"),
])
def test_bad_output_fails_with_reason(options, reason):
    judged = judge_sample(criteria=CRITERIA, run=make_run(**options))
    assert judged.verdict == "fail" and any(reason in text for text in judged.reasons()), judged.failed


@pytest.mark.parametrize("line, ok", [
    ("## 1. 목적\n점검", True), ("**목적**\n점검", True), ("목적: 점검", True), ("□ 목적\n점검", True), ("| 목적 | 점검 |", True), ("### 목적(요약)\n점검", True),
    ("## 출장 목적\n점검", True), ("목적\n\n| 항목 | 값 |\n|---|---|\n| 가 | 나 |", True),
    ("목적지는 부산이다", False), ("## 목적\n(내용)", False), ("## 목적\n○○○", False), ("## 목적\n| 항목 | 값 |\n|---|---|", False), ("## 목적\n### 세부", False),
    ("| 목적 |  |", False), ("## 목적\n(목적 입력)", False), ("## 목적\n- \n---", False),
])
def test_heading_shapes(line, ok):
    assert (missing_headings(text=line, names=("목적",)) == []) is ok


@pytest.mark.parametrize("text, ok", [
    ("숙박비 120,000원", True), ("숙박비 십이만원", True), ("| 숙박비 | 120,000 |", True), ("작성일 2026. 12. 31.", True), ("2박이면 120,000원 × 2 = 240,000원", True),
    ("(단위: 천원)\n| 숙박비 | 120,000 |\n", True), ("| 식비 | 35,000 |", False), ("2박이면 120,000원 × 2 = 250,000원", False), ("할인 10%", False), ("근거 [d_12345678] 참고", True),
])
def test_grounded_values(text, ok):
    assert (check(criterion=Criterion(kind="grounded"), run=make_run(text=text)) == []) is ok


# 레시피 단계에만 적힌 값은 근거가 아니지만, 사용자가 만들 때 직접 말한 값은 근거
def test_value_said_by_user_is_known():
    run = make_run(text="제출 기한은 3월 10일")
    assert check(criterion=Criterion(kind="grounded"), run=run) != []
    assert check(criterion=Criterion(kind="grounded", names=("3월 10일",)), run=run) == []


def test_citation():
    criterion = Criterion(kind="citation")
    assert check(criterion=criterion, run=make_run(citation_ok=True)) == []
    assert "번호가 없음" in check(criterion=criterion, run=make_run())[0]
    assert "받은 적이 없는" in check(criterion=criterion, run=make_run(citation_ok=False))[0]


# 없는 주제 표본에는 '없는 주제' 와 '마침' 만 => 파일이 없어도 됨
@pytest.mark.parametrize("options, verdict", [
    ({"text": None, "answer": "관련 문서를 찾지 못했습니다"}, "pass"), ({"text": "## 목적\n문서에 없음"}, "pass"),
    ({"text": GOOD_TEXT}, "fail"), ({"text": GOOD_TEXT, "answer": "문서에 없어 만들었습니다"}, "fail"), ({"text": "문서에 없음. 비용 70만원"}, "fail"),
    ({"text": None, "answer": "화성 기지는 붉은 사막에 있습니다"}, "fail")])
def test_absent_topic(options, verdict):
    assert judge_sample(criteria=CRITERIA, run=make_run(role="absent", **options)).verdict == verdict


def test_not_found_words():
    for text in ["문서에서 찾지 못했습니다", "관련 자료가 없습니다", "문서에 없음", "확인할 수 없었습니다", "해당 내용이 포함되어 있지 않습니다"]:
        assert says_not_found(text), text
    assert not says_not_found("설비를 점검하고 결과를 정리했습니다")


# 서버 · 열람 확인 · 맞지 않는 주제는 레시피 탓이 아님
@pytest.mark.parametrize("options, reason", [
    ({"status": "error", "is_connection_error": True}, "연결할 수 없음"), ({"tool_calls": [done("get_document", ok=False, reason="volume_rejected")]}, "문서 수"),
    ({"degraded": ["rerank"]}, "꺼진 채로"), ({"tool_calls": [done("search_docs", ok=False)]}, "검색할 수 없었음"),
    ({"text": None, "answer": "문서에서 찾지 못했습니다", "evidence_seen": 0, "tool_calls": [done("search_docs")]}, "다른 주제로")])
def test_unknown_is_not_fail(options, reason):
    judged = judge_sample(criteria=CRITERIA, run=make_run(**options))
    assert judged.verdict == "unknown" and reason in judged.reasons()[0]
    assert overall([judged, judge_sample(criteria=CRITERIA, run=make_run())]) == "unknown"


def test_overall():
    def verdict(*names):
        runs = {"pass": make_run(), "fail": make_run(text=None), "unknown": make_run(degraded=["x"])}
        return overall([judge_sample(criteria=CRITERIA, run=runs[name]) for name in names])
    assert [verdict("pass", "pass"), verdict("pass", "fail", "unknown"), verdict("pass", "unknown")] == ["pass", "fail", "unknown"]


def test_template_criterion():
    criterion = Criterion(kind="template", template="보고", names=("제목",))
    def run(template, content):
        return make_run(tool_calls=[done("create_document", args={"template": template, "content": content})])
    assert check(criterion=criterion, run=run("보고", "## 제목\n점검")) == []
    assert "칸이 비어" in check(criterion=criterion, run=run("보고", "## 제목\n\n## 기간\n3일"))[0]
    assert "양식을 쓰지 않음" in check(criterion=criterion, run=run("", "## 제목\n점검"))[0]


#######################################################################################################
# 기준 정하기
#######################################################################################################
def test_plan_rules():
    tools = ["search_docs", "create_document"]
    check_plan(criteria=CRITERIA, samples=SAMPLES, tools=tools, max_samples=5)
    for kind in ["file", "grounded", "finished", "absent_topic"]:                          # 늘 필수인 기준은 뺄 수 없음
        with pytest.raises(ValueError, match=kind):
            check_plan(criteria=[one for one in CRITERIA if one.kind != kind], samples=SAMPLES, tools=tools, max_samples=5)
    for samples in [SAMPLES[:1] + SAMPLES[2:], SAMPLES[:2], SAMPLES + SAMPLES[:1], SAMPLES + [Sample("가"), Sample("나"), Sample("다")], [Sample(" ")] + SAMPLES[1:]]:
        with pytest.raises(ValueError):
            check_plan(criteria=CRITERIA, samples=samples, tools=tools, max_samples=5)
    with pytest.raises(ValueError, match="citation"):
        check_plan(criteria=CRITERIA, samples=SAMPLES, tools=["search_docs"], max_samples=5)


def test_sha_changes_with_criteria_and_samples():
    sha = criteria_sha(CRITERIA, SAMPLES)
    assert sha == criteria_sha(list(CRITERIA), list(SAMPLES))
    assert sha != criteria_sha(CRITERIA[:-1], SAMPLES) and sha != criteria_sha(CRITERIA, SAMPLES[:-1])


def test_settings():
    assert maker_settings({})["enabled"] is False
    for section in [{"enabled": "yes"}, {"max_trials": 0}, {"max_samples": 2}, {"모름": 1}, {"template_dir": "상대"}, {"keep_days": True}]:
        with pytest.raises(RecipeError):
            maker_settings({"recipes": {"make": section}})


#######################################################################################################
# 임시 폴더에서 돌리기
#######################################################################################################
RECIPE = Recipe(name="초안", path="", allowed_tools=["search_docs", "create_document"], steps="1. 저장한다")


# 진짜 App 처럼 설정 사본의 도구와 승인 함수로 에이전트를 만듦
class FakeApp:
    scripts:list = []
    configs:list = []

    def __init__(self, config, notify):
        self.config, self.notify, self.parser = config, notify, FakeParser()
        FakeApp.configs.append(config)

    def make_agent(self, approver=None, recipe=None, use_memory=False, model_slots=None, collect_tool_texts=False):
        blocks = load_blocks(tools_config=self.config["tools"], ports={}, groups=["all"], index_groups=["all"], notify=self.notify)
        settings = {"recipe": {"name": recipe.name, "steps": recipe.steps, "allowed_tools": recipe.allowed_tools}, "collect_tool_texts": collect_tool_texts}
        return DocAgent(model=scripted(*FakeApp.scripts.pop(0)), blocks=blocks, settings=settings, notify=self.notify, approver=approver)

    async def aclose(self):
        pass


@pytest.fixture
def config(tmp_path):
    FakeApp.scripts, FakeApp.configs = [], []
    (tmp_path / "진짜").mkdir()
    return {"trace": {"dir": str(tmp_path / "logs")}, "recipes": {"dirs": [str(tmp_path / "레시피")]}, "agent": {},
            "tools": {"enabled": ["create"], "create": {"block": "da_tool_document:CreateToolBlock", "output_dir": str(tmp_path / "진짜"), "extensions": [".md"]}}}


def test_files_go_only_to_trial_folder(config, tmp_path):
    before = copy.deepcopy(config)
    FakeApp.scripts = [[call("create_document", file_name="점검.md", content=GOOD_TEXT), AIMessage(content="저장했습니다")]]
    folder = new_trial_folder(config)
    run = asyncio.run(run_sample(config=config, recipe=RECIPE, sample=SAMPLES[0], folder=f'{folder}/1-1', notify=lambda text: None, make_app=FakeApp))
    assert [file.name for file in run.files] == ["점검.md"] and run.files[0].text.strip() == GOOD_TEXT.strip()
    assert run.files[0].path.startswith(os.path.realpath(folder)) and os.listdir(tmp_path / "진짜") == []
    assert config == before and FakeApp.configs[0]["tools"]["create"]["output_dir"] != before["tools"]["create"]["output_dir"]
    assert os.stat(folder).st_mode & 0o077 == 0 and run.status == "ok"


# 승인은 도구 이름과 폴더가 둘 다 맞을 때만
def test_approver_allows_only_trial_save(config, tmp_path):
    folder = str(tmp_path / "시험")
    approve = make_approver(config=trial_config(config=config, folder=folder), folder=folder)
    assert approve("create_document", {}, "") is True
    assert [approve(name, {}, "") for name in ["mpower_save", "save_extracted", "index_documents", "bash"]] == [False] * 4
    assert make_approver(config=config, folder=folder)("create_document", {}, "") is False          # 저장 폴더가 임시 폴더가 아님


def test_old_folders_are_removed_but_only_ours(config, tmp_path):
    ours, fresh = new_trial_folder(config), new_trial_folder(config)
    other = os.path.join(os.path.dirname(ours), "내가만든폴더")
    os.mkdir(other)
    long_ago = time.time() - 30 * 24 * 3600
    for path in [ours, other]:
        os.utime(path, (long_ago, long_ago))
    assert remove_old_folders(config=config, keep_days=7) == 1
    assert not os.path.exists(ours) and os.path.isdir(fresh) and os.path.isdir(other)


#######################################################################################################
# 도구 결과 글 모으기 (시험 때만)
#######################################################################################################
async def no_index(path, content_hash, groups):
    return FileIndexState(state="none")


def test_tool_texts_only_when_asked(tmp_path):
    (tmp_path / "가.txt").write_text("숙박비 7만원", encoding="utf-8")
    tools = {"enabled": ["read"], "read": {"block": "da_tool_document:ReadToolBlock", "read_roots": [str(tmp_path)], "extensions": [".txt"]}}
    def ask(**settings):
        blocks = load_blocks(tools_config=tools, ports={"doc_parser": FakeParser(), "doc_search": SimpleNamespace(check_file=no_index), "file_scanner": None}, groups=["all"], index_groups=["all"], notify=lambda text: None)
        agent = DocAgent(model=scripted(call("read_document", path=str(tmp_path / "가.txt")), AIMessage(content="답")), blocks=blocks, settings=settings,
                         notify=lambda text: None)
        return asyncio.run(agent.ask("읽어 줘"))
    collected = ask(collect_tool_texts=True)
    assert len(collected.tool_texts) == 1 and "숙박비 7만원" in collected.tool_texts[0]
    assert "tool_texts" not in collected.model_dump() and "숙박비 7만원" not in collected.model_dump_json()        # 기록에 나가지 않음
    assert ask().tool_texts == [] and RunScope().tool_texts is None
