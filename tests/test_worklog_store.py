#----------------------------------------------------------------------
# 작업 장부 시험 (DA-052 T003 · T005 · T014) — 무엇을 적고 무엇을 안 적는지, 지운 뒤 파일에 안 남는지
#----------------------------------------------------------------------
import os
import sqlite3
import stat
from datetime import datetime, timedelta

import pytest

from da_app.worklog_setup import WorkLog, clear_work, worklog_settings
from da_core import AgentResult, ConfigError, ToolCallRecord
from da_worklog import WorkDraft, WorkStore, wants_forget, work_of_result, work_of_screen

NOW = datetime(2027, 1, 7, 15, 0).astimezone()


def result_of(*calls, status="ok", saved=None, answer="비밀답변글")->AgentResult:
    records = [ToolCallRecord(name=name, args={"content": "문서본문글", "file_name": "계획서.docx"}, ok=ok, approval=approval) for name, ok, approval in calls]
    return AgentResult(run_id="r1", status=status, answer=answer, tool_calls=records, saved_files=saved or [])


def log_of(tmp_path, **values)->WorkLog:
    worklog = WorkLog({"worklog": {"enabled": True, "file": str(tmp_path / "한일" / "w.sqlite"), **values}})
    worklog.store.turn_on(NOW)
    return worklog


def test_nothing_before_consent(tmp_path):
    path = tmp_path / "없음" / "w.sqlite"
    for enabled in [True, False]:
        worklog = WorkLog({"worklog": {"enabled": enabled, "file": str(path)}})
        assert worklog.note_result(request="출장 계획서 만들어줘", result=result_of()) is None
        assert worklog.note_screen(request="연차", end="done", kind="화면 채우기", recipe_name="연차") is None
    assert not path.parent.exists()                                         # 파일도 폴더도 만들지 않음


def test_off_keeps_old_ones(tmp_path):
    worklog = log_of(tmp_path)
    worklog.note_result(request="하나", result=result_of())
    worklog.store.turn_off()
    assert worklog.note_result(request="둘", result=result_of()) is None
    assert [work["request"] for work in worklog.store.find(now=NOW)] == ["하나"]


# SC-004 : 답 · 문서 글 · 가리지 않은 개인정보 · 화면에 넣은 값이 파일의 바이트에 없음
def test_file_has_no_private_text(tmp_path):
    worklog = log_of(tmp_path)
    worklog.note_result(request="홍길동 010-1234-5678 에게 보낼 안내문 써줘 (900101-1234567)", result=result_of(("create_document", True, "approved")))
    worklog.note_result(request="password = hunter2secret99 로 접속해서 정리해줘", result=result_of())
    path = worklog.store.path
    raw = open(path, "rb").read()
    for hidden in ["비밀답변글", "문서본문글", "010-1234-5678", "900101-1234567", "hunter2secret99"]:
        assert hidden.encode() not in raw, hidden
    assert stat.S_IMODE(os.stat(path).st_mode) == 0o600
    works = worklog.store.find(now=NOW)
    assert works[0]["request"] == "" and "안내문" in works[1]["request"]


# SC-005 : 지운 뒤 파일에 남은 글 0
def test_cleared_text_is_gone(tmp_path):
    worklog = log_of(tmp_path)
    for number in range(40):
        worklog.note_result(request=f'지울글자{number} 보고서 만들어줘', result=result_of())
    first = worklog.store.find(now=NOW)[0]
    worklog.store.drop(first["id"])
    assert first["request"].encode() not in open(worklog.store.path, "rb").read()
    clear_work(worklog.config)
    assert "지울글자".encode() not in open(worklog.store.path, "rb").read()
    assert worklog.is_on() and worklog.store.find(now=NOW) == []


@pytest.mark.parametrize("calls, status, recipe_tools, kind, state", [
    ([("create_document", True, "approved")], "ok", [], "문서", "done"),
    ([("create_document", True, "approved_masked")], "ok", [], "문서", "done"),
    ([("create_document", False, "rejected_user")], "ok", [], "문서", "rejected"),
    ([("create_document", False, "rejected_user"), ("create_document", True, "approved")], "ok", [], "문서", "done"),
    ([("create_document", False, "none")], "error", [], "문서", "failed"),
    ([("create_image", True, "auto_grade"), ("create_document", False, "rejected_user")], "ok", [], "문서", "rejected"),       # 그림을 넣은 문서
    ([("create_audio", True, "approved")], "ok", [], "음성", "done"),
    ([("search_docs", True, "none")], "limit", ["search_docs", "create_document"], "문서", "failed"),                           # 만들기 전에 상한
    ([("search_docs", True, "none")], "ok", ["search_docs", "create_document"], "문서", "answered"),                            # 자료가 없어 말로 답함
    ([("search_docs", True, "none")], "ok", [], "찾기", "done"),
    ([], "error", [], "찾기", "failed"),
    ([("index_documents", True, "none")], "ok", [], "색인", "done"),
])
def test_kind_and_state(calls, status, recipe_tools, kind, state):
    work = work_of_result(request="일", result=result_of(*calls, status=status), recipe_tools=recipe_tools)
    assert (work.kind, work.state) == (kind, state)


def test_mail_keeps_only_kind():
    work = work_of_result(request="김대리 메일에 답장 써 줘", result=result_of(("read_mail", True, "none")), recipe_name="메일답장초안", is_mail=True)
    assert (work.kind, work.request, work.tools) == ("메일", "", [])


@pytest.mark.parametrize("end, state", [("done", "handed"), ("different", "handed"), ("stopped", "failed"), ("error", "failed"), ("cancelled", "stopped"), ("closed", "stopped")])
def test_screen_end(end, state):
    assert work_of_screen(request="연차", end=end, kind="화면 채우기", recipe_name="연차신청").state == state


def test_request_is_cut_and_can_be_off(tmp_path):
    long_text = "가" * 500
    assert len(work_of_result(request=long_text, result=result_of()).request) == 200
    worklog = log_of(tmp_path, save_request=False)
    worklog.note_result(request="출장 계획서", result=result_of())
    assert worklog.store.find(now=NOW)[0]["request"] == ""


# 장부가 망가지거나 잠겨도 일은 그대로 (FR-007)
def test_broken_file_does_not_stop_work(tmp_path):
    worklog = log_of(tmp_path)
    with open(worklog.store.path, "wb") as file:
        file.write(b"not a database" * 100)
    assert worklog.is_on() is False
    assert worklog.note_result(request="일", result=result_of()) is None
    worklog.forget([1])


def test_find_and_purge(tmp_path):
    store = WorkStore(str(tmp_path / "w.sqlite"))
    for days, words in [(0, "부산 출장"), (3, "대전 출장"), (100, "오래된 출장")]:
        store.add(WorkDraft(kind="문서", state="done", request=words), now=NOW - timedelta(days=days))
    assert len(store.find(now=NOW)) == 3
    assert [work["request"] for work in store.find(now=NOW, days=1)] == ["부산 출장"]
    assert [work["request"] for work in store.find(now=NOW, words="대전")] == ["대전 출장"]
    assert store.purge(now=NOW, keep_days=90) == 1 and len(store.find(now=NOW)) == 2


@pytest.mark.parametrize("text, wanted", [("이번 대화는 기억하지 마", True), ("지금 대화는 기록하지 말아줘", True), ("이 대화는 장부에 적지 마", True), ("이거 기억하지 마", True),
                                           ("기억에 남는 인사말 써줘", False), ("이번 출장 기록 정리해줘", False), ("회의 내용을 기억하기 쉽게 정리해줘", False)])
def test_forget_words(text, wanted):
    assert wants_forget(text) is wanted


@pytest.mark.parametrize("values", [{"keep_days": 0}, {"enabled": "예"}, {"check_at": "25:00"}, {"max_unfinished": 0}])
def test_wrong_settings(values):
    with pytest.raises(ConfigError, match="worklog"):
        worklog_settings({"worklog": values})
