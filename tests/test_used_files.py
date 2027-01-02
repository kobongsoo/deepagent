#----------------------------------------------------------------------
# 붙인 파일이 여럿일 때 문서에 모두 넣기 (DA-010 US7) 시험
# - 실행 : .venv/bin/python -m pytest tests/test_used_files.py -q
# - 이름 · 번호는 모두 지어낸 값
#----------------------------------------------------------------------
import pytest
from langchain_core.messages import AIMessage

from da_agent.attachment import make_attachment, pick_all_hits
from da_agent.used_files import MANY_FILES_MAX_TOKENS, has_many_files, missing_file_lines, missing_files
from da_core import RunScope
from fakes import call
from test_mask_approve import FakeChecker, Kit
from test_recipes import Setup, setup      # noqa: F401  (setup 은 시험 도구)
from test_web import collect

FEE = make_attachment(name="강사료 지급 신청서.pdf", text="강사료 지급 신청서\n강사 성명 정가나\n주민등록번호 900101-1234567\n강의 주제 문서 보안 기초\n강의일 2026-10-15\n지급액 400,000원")
OFFER = make_attachment(name="제안 공문.pdf", text="고객정보 전송시스템 유지보수 제안의 건\n수신 나라손해보험 대표이사\n주민등록번호 800101-1234567\n붙임 비밀유지 협약서 1부, 청렴계약 이행서약서 1부")
NOTE = make_attachment(name="메모.txt", text="짧은 글")
FEE_TEXT = "# 강사료 보고서\n\n## 강의\n- 주제: 문서 보안 기초 (2026-10-15)\n- 지급액: 400,000원\n- 주민등록번호: 900101-1234567\n"
BOTH_TEXT = FEE_TEXT + "\n## 제안 공문\n- 고객정보 전송시스템 유지보수 제안\n- 붙임: 비밀유지 협약서, 청렴계약 이행서약서\n"
RECIPE = {"name": "초안", "steps": "1. 저장한다", "allowed_tools": ["search_docs", "create_document"]}
DONE = AIMessage(content="저장했습니다")
ASK = "위 문서를 바탕으로 보고서 만들어줘"


def scope_of(files, question=ASK):
    scope = RunScope(question=question)
    scope.attachments = files
    for hits in pick_all_hits(attachments=files, question=question):
        scope.attached_hits += hits
    return scope


def save(text, **args):
    return call("create_document", file_name="보고서.docx", content=text, **args)


#######################################################################################################
# 1. 빠진 파일 찾기
#######################################################################################################
@pytest.mark.parametrize("files, text, missing", [
    ([FEE, OFFER], FEE_TEXT, ["제안 공문.pdf"]), ([FEE, OFFER], BOTH_TEXT, []), ([FEE, OFFER], "# 안내\n다른 이야기", ["강사료 지급 신청서.pdf", "제안 공문.pdf"]),
    ([FEE], "다른 이야기", []), ([FEE, NOTE], FEE_TEXT, [])])
def test_missing_files(files, text, missing):
    assert missing_files(scope=scope_of(files), text=text) == missing


# 사용자가 골라 쓰라고 했으면 빠진 것이 아님
@pytest.mark.parametrize("question, is_many", [
    (ASK, True), ("공문만으로 보고서 만들어줘", False), ("강사료 신청서는 빼고 만들어줘", False), ("첫 번째 파일로 만들어줘", False),
    ("10만 원이 넘는 것을 정리해 보고서로", True), ("하지만 짧게 만들어줘", True), ("다만 표로 만들어줘", True)])
def test_choosing_words(question, is_many):
    assert has_many_files(scope_of([FEE, OFFER], question=question)) == is_many


def test_recording_is_not_judged():
    meeting = make_attachment(name="회의.m4a", text="신제품 출시 일정을 다음 달로 미루기로 했습니다 모두 동의했습니다")
    meeting.notes = ["결정: 출시 연기"]
    assert missing_files(scope=scope_of([FEE, meeting]), text=FEE_TEXT) == []


def test_lines():
    [line] = missing_file_lines(scope=scope_of([FEE, OFFER]), args={"content": FEE_TEXT})
    assert "제안 공문.pdf" in line and missing_file_lines(scope=scope_of([FEE, OFFER]), args={"command": "ls"}) == []


#######################################################################################################
# 2. 다시 쓰게 하기
#######################################################################################################
def told(setup, number)->str:
    return str(setup.model.seen[number]["messages"][-1].content)


# 하나만 쓴 글은 승인을 묻기 전에 한 번 다시 쓰게 함
async def test_writes_again(setup):
    result = await setup.agent(save(FEE_TEXT), save(BOTH_TEXT), DONE, recipe=RECIPE).ask(ASK, attachments=[FEE, OFFER])
    assert [record.name for record in result.tool_calls] == ["create_document"] and setup.approvals == ["create_document"]
    assert "파일 2개를 붙였다" in told(setup, 0) and "제안 공문.pdf" in told(setup, 1) and setup.model.seen[1]["tools"] == ["create_document"]
    assert "전송시스템" in str(result.tool_calls[0].args["content"])


# 다시 써도 그대로거나 저장을 부르지 않으면 처음 글로 이어 감 => 질문마다 한 번만
@pytest.mark.parametrize("second", [save(FEE_TEXT), AIMessage(content="못 하겠습니다")])
async def test_goes_on_when_not_better(setup, second):
    result = await setup.agent(save(FEE_TEXT), second, DONE, recipe=RECIPE).ask(ASK, attachments=[FEE, OFFER])
    assert result.tool_calls[0].args["content"] == FEE_TEXT and len(setup.model.seen) == 3


@pytest.mark.parametrize("files, question, text", [
    ([FEE, OFFER], ASK, BOTH_TEXT), ([FEE, OFFER], "강사료만 써서 보고서 만들어줘", FEE_TEXT), ([FEE], ASK, FEE_TEXT)])
async def test_leaves_others_alone(setup, files, question, text):
    await setup.agent(save(text), DONE, recipe=RECIPE).ask(question, attachments=files)
    assert len(setup.model.seen) == 2


# 그냥 묻는 질문에는 안내를 붙이지 않음
async def test_plain_question_is_unchanged(setup):
    await setup.agent(AIMessage(content="40만원입니다")).ask("강사료가 얼마야?", attachments=[FEE, OFFER])
    assert not any("파일 2개를 붙였다" in str(message.content) for seen in setup.model.seen for message in seen["messages"])


def test_limits(setup):
    agent = setup.agent(DONE, recipe=RECIPE)
    assert agent._budget_sec(scope_of([FEE, OFFER])) == 2 * agent._budget_sec(scope_of([FEE])) and MANY_FILES_MAX_TOKENS > 2000


#######################################################################################################
# 3. 승인 카드
#######################################################################################################
async def test_card_tells_missing_file(tmp_path):
    kit = Kit(tmp_path, FakeChecker("O"), file_name="보고서.docx", content=FEE_TEXT)
    kit.model.script.insert(1, save(FEE_TEXT))              # 다시 써도 그대로인 경우
    kit.hub.start_ask(tab=kit.tab, question=ASK, files=[FEE, OFFER])
    card = (await collect(kit.tab, until="approval"))[-1]["data"]
    assert any("제안 공문.pdf" in line for line in card["provenance"]["lines"])
    kit.hub.decide(approval_id=card["id"], decision="reject")
    await collect(kit.tab, until="answer")
