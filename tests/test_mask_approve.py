#----------------------------------------------------------------------
# 개인정보 가리고 승인 시험 (DA-048) — 가짜 등급 검사기와 가짜 모델로
# - 실행 : pytest tests/test_mask_approve.py
# - 이름 · 번호는 모두 지어낸 값
#----------------------------------------------------------------------
import io
import zipfile

import httpx
import pytest
from langchain_core.messages import AIMessage

from da_adapters import JsonlRecorder, read_runs
from da_agent import DocAgent
from da_agent.mask_offer import make_mask_offer
from da_app.history import APPROVAL_TEXTS, format_run
from da_app.registry import LoadedBlock
from da_app.web.session import WebHub
from da_core import (APPROVAL_VALUES, BlockContext, GradeNote, RunScope, ToolSpec, count_private, grade_change_lines, mask_private)
from da_tool_document import CreateToolBlock
from da_tool_document.source_check import fix_miscopied
from fakes import call, scripted
from test_web import SETTINGS, TOKEN, RunningServer, collect

LETTER = """# 출장 안내

담당자: 홍길동 (010-1234-5678, hong@example.com)

| 성명 | 계좌번호 |
|---|---|
| 김철 | 110-123-456789 |
| 이영희 | 220-12-345678 |

- 날짜 2027-01-01, 금액 1,234,567원, 사업자번호 123-45-67890
- 문의는 홍길동에게
"""
SECRETS = ["홍길동", "1234-5678", "hong@", "김철", "이영희", "110-123", "220-12"]


#######################################################################################################
# 1. 찾기 · 가리기
#######################################################################################################
# spec.md FR-004 의 표
@pytest.mark.parametrize("text, masked", [
    ("900101-1234567", "900101-○○○○○○○"), ("900101-5234567", "900101-○○○○○○○"),
    ("4111-1111-1111-1111", "4111-○○○○-○○○○-1111"), ("010-1234-5678", "010-○○○○-5678"), ("02-123-4567", "02-○○○-4567"),
    ("110-123-456789", "○○○-○○○-○○6789"), ("hong@example.com", "h○○○@example.com"), ("성명: 홍길동", "성명: 홍○○"), ("홍길동 과장", "홍○○ 과장"), ("출장자: 홍길동 (부산)", "출장자: 홍○○ (부산)"), ("참석자 전원이", "참석자 전원이")])
def test_mask_shapes(text, masked):
    assert mask_private(text)[0] == masked
    assert count_private(masked) == {}                  # 이미 가린 것은 다시 세지 않음


def test_whole_letter():
    text, marks, counts = mask_private(LETTER)
    assert not any(secret in text for secret in SECRETS)
    assert counts == {"phone": 1, "account": 2, "biz_no": 1, "email": 1, "person": 4}
    assert "날짜 2027-01-01, 금액 1,234,567원, 사업자번호 123-○○-○○○○○" in text and "홍○○에게" in text
    assert "| 성명 | 계좌번호 |" in text and "김○" in marks


# [bong][2027-01-01] 공문의 머리 · 꼬리에 있는 것들 (실제 공문에서 모두 놓쳤음)
OFFICIAL = "## 본문\n(주)가나시스\n대표이사 김가나\n## 연락처\n전화: 2141-4141 / 팩스: 2141-4119 / 담당: 김나라\n## 주소\n서울시 마포구 가나로76 ABC 뉴스퀘어 14층"


def test_official_letter():
    text, _, counts = mask_private(OFFICIAL)
    assert counts == {"phone": 2, "address": 1, "person": 2}
    assert text == ("## 본문\n(주)가나시스\n대표이사 김○○\n## 연락처\n전화: ○○○○-4141 / 팩스: ○○○○-4119 / 담당: 김○○\n## 주소\n서울시 마포구 ○○○")
    assert count_private(text) == {} and offer("unknown", args={"content": OFFICIAL}) is not None      # 등급을 못 봐도 권함


@pytest.mark.parametrize("text, masked", [
    ("사업자등록번호: 1234567890", "사업자등록번호: 123○○○○○○○"), ("FAX 2141-4119", "FAX ○○○○-4119"),
    ("주소: 제주시 가나로 52, 3층", "주소: 제주시 ○○○"), ("경기도 성남시 분당구 가나로25길 9-9 (나동, 다빌딩) 7층", "경기도 성남시 분당구 ○○○")])
def test_more_shapes(text, masked):
    assert mask_private(text)[0] == masked


@pytest.mark.parametrize("text", [
    "대표이사 승인을 받아", "대표이사 사장님", "담당: 인사팀", "2016-2017 회계연도", "서울시 마포구 창업로 3개 기업", "주소지 변경은 신청서로 3일 전까지",
    "문서번호 ABC-2017-250"])
def test_lookalikes_stay(text):
    assert mask_private(text)[0] == text


@pytest.mark.parametrize("text", [
    "| 성명 | 서약일 |\n|---|---|\n| - | 2027-01-02 |",                     # 머리글은 이름이 아님
    "한도는 7만원 [d_0101234567812345] 입니다", "![담당자: 홍길동](홍길동.png)", "인사 담당자 확인 필요", "| 성명 |\n|---|\n| 합계 |"])
def test_things_that_stay(text):
    assert mask_private(text)[0] == text


def test_only_chosen_types():
    text, _, counts = mask_private(LETTER, types=["phone"])
    assert counts == {"phone": 1} and "홍길동" in text and "hong@example.com" in text and "010-○○○○-5678" in text


# 첨부와 견주어 글자를 고치는 단계가 가린 이름을 되돌리지 않음 (FR-008)
def test_source_check_does_not_bring_back():
    source = "| 부서 | 이름 | 금액 | 비고 |\n|---|---|---|---|\n| 총무팀 | 김철수 | 30,000 20,000 | 지급 완료 |"
    masked = "| 부서 | 이름 | 금액 | 비고 |\n|---|---|---|---|\n| 총무팀 담당 | 김영수 과○ | 30,000 | 지급 완료 |\n- 김○(총무팀)"
    assert fix_miscopied(text=masked, source=source.replace("총무팀 |", "총무팀 담당 |").replace("김철수", "김영수 과장"))[0].count("○") == 2


#######################################################################################################
# 2. 권할지 · 앞뒤 등급
#######################################################################################################
class FakeChecker:
    auto_approve:list = []

    # -in : grades = 부를 때마다 차례로 줄 등급 (예외면 냄)
    def __init__(self, *grades):
        self.grades = list(grades)
        self.texts:list = []

    async def check(self, text, client_ref=""):
        self.texts.append(text)
        grade = self.grades.pop(0)
        if isinstance(grade, Exception):
            raise grade
        return GradeNote(grade=grade, confidence=0.9, checked_chars=len(text), total_chars=len(text), warn=grade == "C")


SPEC = ToolSpec(name="create_document", side_effect="write", review_arg="content")


def offer(grade, args=None, spec=SPEC, checker=None):
    note = GradeNote(grade=grade) if grade is not None else None
    return make_mask_offer(checker=checker or FakeChecker("O"), spec=spec, args=args or {"content": LETTER}, note=note, client_ref="t")


def test_when_to_offer():
    assert [offer(grade) is not None for grade in ["C", "S", "unknown", "O", "skipped", None]] == [True, True, True, True, False, False]
    assert offer("S", args={"content": "개인정보 없는 글"}) is None
    assert offer("S", spec=ToolSpec(name="create_image", review_arg="content", auto_args=["prompt_en"])) is None      # 그림 설명은 결과물이 아님


# [bong][2027-01-02] 찾은 값이 나온 횟수와 함께, 종류별 개수와 같게 (FR-011)
def test_found_values():
    made = offer("S", args={"file_name": "홍길동 안내.docx", "content": LETTER, "template": "홍길동 양식"})
    assert made.values["person"] == {"홍길동": 3, "김철": 1, "이영희": 1} and made.values["phone"] == {"010-1234-5678": 1}
    assert made.values["email"] == {"hong@example.com": 1} and list(made.values["account"]) == ["110-123-456789", "220-12-345678"]
    assert {name: sum(times.values()) for name, times in made.values.items()} == made.counts


# 공개 등급도 개인정보가 하나라도 있으면 (2027-01-01 사용자 결정)
@pytest.mark.parametrize("text, offered", [
    ("작성 예: 900101-1234567", True), ("900101-5234567", True), ("카드 4111-1111-1111-1111", True), ("입금 110-123-456789", True),
    ("담당자: 홍길동 010-1234-5678, hong@example.com", True), ("사업자번호 123-45-67890", True),
    ("주소: 서울시 마포구 가나로76", True), ("개인정보 없는 안내문", False)])
def test_public_grade(text, offered):
    assert (offer("O", args={"content": text}) is not None) == offered


async def test_file_name_is_masked_and_template_name_stays():
    checker = FakeChecker("O")
    made = offer("S", args={"file_name": "홍길동_경위서.docx", "content": "성명: 홍길동", "template": "홍길동 양식"}, checker=checker)
    draft = await made.make()
    assert draft.args == {"file_name": "홍○○_경위서.docx", "content": "성명: 홍○○", "template": "홍길동 양식"}
    assert checker.texts == ["성명: 홍○○"] and made.args["content"] == "성명: 홍길동"      # 등급은 가린 글로, 원래 인자는 그대로


async def test_check_failure_still_gives_draft():
    draft = await offer("S", checker=FakeChecker(ValueError("x"))).make()
    assert draft.after.grade == "unknown" and "홍○○" in draft.args["content"]


@pytest.mark.parametrize("before, after, change, word", [
    ("S", "O", "S → O", "공개 등급으로 보입니다"), ("S", "S", "S → S", "그대로입니다"), ("C", "S", "C → S", "낮아졌지만 아직 S"),
    ("S", "C", "S → C", "오히려"), ("S", "unknown", "S → 확인 못 함", "확인하지 못했습니다"), ("unknown", "S", "확인 못 함 → S", "가려도 S")])
def test_change_lines(before, after, change, word):
    lines = grade_change_lines(before=before, after=GradeNote(grade=after, reason="시간 초과"))
    assert lines[0] == change and word in lines[1]
    assert ("영업비밀" in lines[1]) == (after == "S")
    partial = GradeNote(grade="O", checked_chars=10, total_chars=20)
    assert "나머지는 검사하지 않았습니다" in grade_change_lines(before="S", after=partial)[1]


#######################################################################################################
# 3. 웹 승인 → 저장 → 기록
#######################################################################################################
class Kit:
    def __init__(self, tmp_path, checker, file_name="안내.docx", content=LETTER):
        block = CreateToolBlock()
        self.folder = tmp_path / "저장"
        tools = block.build_tools(BlockContext(settings={"output_dir": str(self.folder)}, ports={}, groups=["all"]))
        self.log = str(tmp_path / "logs")
        self.hub = WebHub(approval_timeout_sec=20, connection_of=lambda: "", recorder=JsonlRecorder(folder=self.log, save_text=True))      # 글을 남기는 설정에서도 원래 값이 없는지 봄
        self.model = scripted(call("create_document", file_name=file_name, content=content), AIMessage(content="저장했습니다"))
        self.hub.agent = DocAgent(model=self.model, blocks=[LoadedBlock(info=block.info(), block=block, tools=tools)], settings=SETTINGS,
                                  notify=lambda text: None, approver=self.hub.approve, grade_checker=checker)
        self.tab = self.hub.new_tab()

    async def card(self)->dict:
        self.hub.start_ask(tab=self.tab, question="안내문을 저장해줘")
        return (await collect(self.tab, until="approval"))[-1]["data"]


# 저장한 파일 안의 글 모두
def file_text(path)->str:
    data = path.read_bytes()
    if not data.startswith(b"PK"):
        return data.decode("utf-8")
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        return "\n".join(archive.read(name).decode("utf-8", errors="ignore") for name in archive.namelist() if name.endswith((".xml", ".txt", ".rels")))


@pytest.mark.parametrize("extension", [".docx", ".hwpx", ".pptx", ".xlsx", ".md"])
async def test_masked_document_is_saved(tmp_path, extension):
    kit = Kit(tmp_path, FakeChecker("S", "O"), file_name=f'홍길동 안내{extension}')
    card = await kit.card()
    assert card["mask"]["text"] == "전화번호 1 · 계좌번호 2 · 사업자등록번호 1 · 이메일 1 · 이름 5" and "홍길동" in card["args"]["content"]
    data, state = await kit.hub.make_masked(approval_id=card["id"], types=None)
    assert (state, data["change"], data["before"], data["after"]) == ("ok", "S → O", "S", "O")
    assert not kit.folder.exists()                      # 보기만 해서는 저장되지 않음
    assert kit.hub.decide(approval_id=card["id"], decision="approve_masked", mask_id=data["id"]) == "ok"
    events = await collect(kit.tab, until="answer")
    assert events[0]["data"]["decision"] == "approve_masked"

    [path] = list(kit.folder.iterdir())
    assert path.name == f'홍○○ 안내{extension}'
    saved = file_text(path)
    assert "홍○○" in saved and "010-○○○○-5678" in saved and not any(secret in saved for secret in SECRETS)
    told = str(kit.model.seen[-1]["messages"])
    assert "개인정보를 가리고 승인해" in told

    [row] = read_runs(kit.log)[0]
    [tool_call] = row["tool_calls"]
    assert (tool_call["approval"], tool_call["grade"]) == ("approved_masked", "O")
    assert tool_call["masked"] == {"counts": {"phone": 1, "account": 2, "biz_no": 1, "email": 1, "person": 5}, "before": "S"}
    assert not any(secret in str(row) for secret in SECRETS)
    shown = format_run(row, uses=[])
    assert "개인정보 가리고 승인" in shown and "가림 전화번호 1 · 계좌번호 2 · 사업자등록번호 1 · 이메일 1 · 이름 5 (S → O)" in shown


async def test_public_document_with_account_can_be_masked(tmp_path):
    kit = Kit(tmp_path, FakeChecker("O", "O"))
    card = await kit.card()
    data, _ = await kit.hub.make_masked(approval_id=card["id"], types=["account"])      # 연락처는 남기고 계좌만
    assert data["change"] == "O → O" and "공개 등급으로 보입니다" in data["text"]
    kit.hub.decide(approval_id=card["id"], decision="approve_masked", mask_id=data["id"])
    await collect(kit.tab, until="answer")
    saved = file_text(kit.folder / "안내.docx")
    assert "110-123" not in saved and "010-1234-5678" in saved


async def test_plain_approve_saves_original(tmp_path):
    kit = Kit(tmp_path, FakeChecker("S", "O"))
    card = await kit.card()
    await kit.hub.make_masked(approval_id=card["id"], types=None)      # 가린 글을 봤어도
    assert kit.hub.decide(approval_id=card["id"], decision="approve") == "ok"      # [그대로 승인] 이면 원래 글
    await collect(kit.tab, until="answer")
    assert "홍길동" in file_text(kit.folder / "안내.docx")


# [bong][2027-01-01] 연락처뿐인 공개 글에도 단추가 나옴 (사용자 결정)
async def test_contact_only_public_has_button(tmp_path):
    kit = Kit(tmp_path, FakeChecker("O"), content="# 안내\n\n담당자: 홍길동 010-1234-5678")
    card = await kit.card()
    assert card["mask"]["text"] == "전화번호 1 · 이름 1"
    assert [row["values"] for row in card["mask"]["types"]] == [[{"value": "010-1234-5678", "count": 1}], [{"value": "홍길동", "count": 1}]]
    kit.hub.decide(approval_id=card["id"], decision="reject")
    await collect(kit.tab, until="answer")


async def test_nothing_private_has_no_button(tmp_path):
    kit = Kit(tmp_path, FakeChecker("O"), file_name="안내.docx", content="# 안내\n\n문의는 총무팀으로")
    card = await kit.card()
    assert "mask" not in card
    assert await kit.hub.make_masked(approval_id=card["id"], types=None) == ({}, "gone")
    kit.hub.decide(approval_id=card["id"], decision="reject")
    await collect(kit.tab, until="answer")


# 다시 고르기 · 번호 없음 · 끝난 요청
async def test_choosing_again(tmp_path):
    kit = Kit(tmp_path, FakeChecker("S", "S", "O"))
    card = await kit.card()
    await kit.hub.make_masked(approval_id=card["id"], types=None)
    assert await kit.hub.make_masked(approval_id=card["id"], types=[]) == ({}, "empty")
    second, _ = await kit.hub.make_masked(approval_id=card["id"], types=["phone"])
    assert "홍길동" in second["args"]["content"] and "010-○○○○-5678" in second["args"]["content"]
    assert kit.hub.decide(approval_id=card["id"], decision="approve_masked") == "bad"
    assert kit.hub.decide(approval_id=card["id"], decision="reject") == "ok"
    await collect(kit.tab, until="answer")
    assert not kit.folder.exists()
    assert await kit.hub.make_masked(approval_id=card["id"], types=None) == ({}, "gone")


async def test_http(tmp_path):
    kit = Kit(tmp_path, FakeChecker("S", "S"))
    card = await kit.card()
    address = f'/api/approvals/{card["id"]}'
    async with RunningServer(kit.hub) as running, httpx.AsyncClient(base_url=running.base, headers={"X-DA-Token": TOKEN}, timeout=10) as client:
        assert (await client.post(f'{address}/mask', json={"types": "phone"})).status_code == 400
        assert (await client.post(f'{address}/mask', json={"types": []})).status_code == 400
        assert (await client.post("/api/approvals/a_없음/mask", json={})).status_code == 410
        made = (await client.post(f'{address}/mask', json={})).json()
        assert made["change"] == "S → S" and "영업비밀" in made["text"]
        assert (await client.post(address, json={"decision": "approve_masked", "mask_id": "m_없음"})).status_code == 400
        assert (await client.post(address, json={"decision": "approve_masked", "mask_id": made["id"]})).status_code == 204
        await collect(kit.tab, until="answer")
    assert "홍○○" in file_text(kit.folder / "안내.docx")


# 체크를 빨리 바꿔 초안을 여러 개 함께 만들어도 화면에 보이는 것으로 저장됨 (끝나는 차례와 상관없이)
async def test_shown_draft_wins_even_if_others_finish_later(tmp_path):
    kit = Kit(tmp_path, FakeChecker("S", "S", "S"))
    card = await kit.card()
    shown, _ = await kit.hub.make_masked(approval_id=card["id"], types=None)
    await kit.hub.make_masked(approval_id=card["id"], types=["phone"])
    assert kit.hub.decide(approval_id=card["id"], decision="approve_masked", mask_id=shown["id"]) == "ok"
    await collect(kit.tab, until="answer")
    assert "홍길동" not in file_text(kit.folder / "안내.docx")


def test_every_approval_value_has_text():
    assert set(APPROVAL_VALUES) == set(APPROVAL_TEXTS)
