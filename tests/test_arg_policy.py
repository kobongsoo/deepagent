#----------------------------------------------------------------------
# 저장 도구의 인자 제약 시험 (DA-034) — 판정 함수 · 정책 읽기 · 화면 표시 (모델 · 서버 없이)
# - 실행 : .venv/bin/python -m pytest -q tests/test_arg_policy.py
#----------------------------------------------------------------------
import json
import time
import unicodedata

import pytest

from da_app import cli
from da_app.config import load_config
from da_app.doctor import _policy_row
from da_app.policy import arg_constraints, policy_report
from da_app.web.session import progress_kind
from da_core import ArgConstraint, ConfigError, check_constraint, is_policy_line, parse_constraints
from da_core import arg_policy as arg_policy_module
from da_tool_mpower import save_block
from test_policy import setup  # noqa: F401  (임시 설정 · 정책을 만드는 도우미)

CREATE = ArgConstraint(tool="create_document", extensions=[".hwpx", ".docx"], max_chars=20000, default_extension=".md")
SAVE = ArgConstraint(tool="mpower_save", extensions=[".hwpx", ".docx"], max_chars=20, folder_prefix=["내 폴더/보고서"], default_extension=".docx")


# 어긴 제약 이름만 보기
def _violations(constraint, **args)->list[str]:
    return check_constraint(constraint=constraint, args=args).violations


#######################################################################################################
# 1. 판정
#######################################################################################################
@pytest.mark.parametrize("name, is_allowed", [
    ("보고서.hwpx", True), (" 보고서.HWPX ", True), (unicodedata.normalize("NFD", "보고서.docx"), True), ("보고서.exe", False),
    ("보고서", False), ("1.2 안내", False), ("보고서.docx.exe", False), ("", False)])        # 확장자가 없으면 도구가 붙이는 .md 로 봄
def test_extension(name, is_allowed):
    assert _violations(CREATE, file_name=name, content="글") == ([] if is_allowed else ["extensions"])


def test_template_is_always_hwpx():
    only_word = ArgConstraint(tool="create_document", extensions=[".docx"], default_extension=".docx")
    assert _violations(only_word, file_name="공문", content="글", template="공문") == ["extensions"]
    assert _violations(CREATE, file_name="공문", content="글", template="공문") == []


def test_length_boundary():
    assert _violations(CREATE, file_name="a.docx", content="\n " + "가" * 20000 + "\n") == []       # 앞뒤 빈칸은 세지 않음
    verdict = check_constraint(constraint=CREATE, args={"file_name": "a.exe", "content": "가" * 20001})
    assert verdict.violations == ["extensions", "max_chars"]
    assert verdict.message == "저장 확장자는 .hwpx · .docx 만 허용, 저장할 글은 20,000자까지 (지금 20,001자)"
    assert _violations(SAVE, file_name="a", folder="내 폴더/보고서", content="가" * 20 + " [m_605694cf13de6bd5]") == []   # 근거 번호는 빼고 셈


@pytest.mark.parametrize("folder, is_allowed", [
    ("내 폴더/보고서", True), ("내 폴더/보고서/2027", True), (unicodedata.normalize("NFD", "내 폴더/보고서/가"), True),
    ("내 폴더", False), ("내 폴더/보고서2", False), ("공유 폴더/인사", False), ("내 폴더/보고서/../인사", False), ("내 폴더/보고서/./가", False),
    ("내 폴더/보고서/", False), ("내 폴더//보고서", False), (" 내 폴더/보고서", False), ("내 폴더/보고서/ 가", False),
    ("내 폴더/보고서/..\\인사", False), ("내 폴더/보고서/\u200b..", False), ("", False)])
def test_folder(folder, is_allowed):
    assert _violations(SAVE, file_name="a", content="글", folder=folder) == ([] if is_allowed else ["folder_prefix"])


def test_default_folder_and_no_constraint():
    assert _violations(SAVE, file_name="a", content="글") == ["folder_prefix"]          # 폴더를 말하지 않으면 '내 폴더' 바로 아래
    assert _violations(None, file_name="a.exe") == []


def test_source_number_is_same_as_the_tool():
    assert arg_policy_module.SOURCE_NUMBER.pattern == save_block.SOURCE_NUMBER.pattern


def test_message_has_no_document_text():
    message = check_constraint(constraint=SAVE, args={"file_name": "a.exe", "folder": "x", "content": "비밀 " * 30}).message
    assert "비밀" not in message


# SC-005 판정은 1ms 안 (2만 자 글)
def test_speed():
    args = {"file_name": "a.docx", "content": "가나다 [m_605694cf13de6bd5] " * 800, "folder": "내 폴더/보고서"}
    started = time.perf_counter()
    for _ in range(100):
        check_constraint(constraint=SAVE, args=args)
    assert (time.perf_counter() - started) / 100 < 0.001


#######################################################################################################
# 2. 정책 읽기
#######################################################################################################
POLICY = '''
[approval.create_document]
extensions = [".HWPX", ".docx"]
max_chars = 20000
[approval.mpower_save]
mode = "always"
folder_prefix = ["내 폴더/보고서"]
[approval.save_extracted]
extensions = [".xlsx"]
'''


def test_policy_is_read(setup):
    config = load_config(setup(policy=POLICY))
    constraints = arg_constraints(config)
    assert constraints["create_document"].extensions == [".hwpx", ".docx"] and constraints["create_document"].max_chars == 20000
    assert [constraints[name].default_extension for name in ["create_document", "mpower_save", "save_extracted"]] == [".md", ".docx", ".xlsx"]
    assert "approval.mpower_save" in policy_report(config).locked
    assert "create_document 제약: 확장자 .hwpx · .docx, 20,000자까지 (관리자 정책으로 잠김)" in _policy_row(config)["detail"]
    json.dumps(_policy_row(config), ensure_ascii=False)                         # doctor --json 으로 낼 수 있음


# 기본 확장자는 설정의 첫 형식
def test_default_extension_follows_config(setup):
    config = load_config(setup(policy=POLICY, local='[tools.create]\nextensions = [".hwpx", ".md"]\n'))
    assert arg_constraints(config)["create_document"].default_extension == ".hwpx"


# 정책이 없거나 [approval] 이 없으면 전과 같음. 사용자 설정으로는 걸 수 없음
def test_no_policy(setup):
    local = '[approval.create_document]\nmax_chars = 1\n'
    assert arg_constraints(load_config(setup(local=local))) == {}
    assert arg_constraints(load_config(setup(local=local, policy='name = "a"\n'))) == {}


@pytest.mark.parametrize("policy, reason", [
    ("[approval.create_doc]\nmax_chars = 1", "create_doc"), ("[approval.search_docs]\nmax_chars = 1", "읽기 도구에는"),
    ("[approval.create_document]\nmax_size = 1", "max_size"), ('[approval.create_document]\nmode = "when"', "always"),
    ("[approval.create_document]\nextensions = []", "extensions"), ('[approval.create_document]\nextensions = ["docx"]', "점으로"),
    ("[approval.create_document]\nmax_chars = 0", "max_chars"), ('[approval.create_document]\nfolder_prefix = ["a"]', "folder_prefix"),
    ("[approval.save_extracted]\nmax_chars = 10", "max_chars"), ("[approval.create_document]\nmax_chars = true", "max_chars"),
    ('[approval.mpower_save]\nfolder_prefix = ["내 폴더/../a"]', "folder_prefix"), ("[approval.mpower_save]", "하나도"),
    ("approval = 1", "approval"), ("[approval]\ncreate_document = 1", "절이어야"), ("[approval.index_documents]\nmax_chars = 1", "index_documents")])
def test_wrong_policy_refuses_to_run(setup, policy, reason):
    with pytest.raises(ConfigError, match=reason) as error:
        load_config(setup(policy=policy))
    assert "관리자에게" in str(error.value)


def test_parse_directly():
    assert parse_constraints({}) == {}


#######################################################################################################
# 3. 화면
#######################################################################################################
def test_tools_command(setup, capsys):
    path = setup(policy=POLICY, local='[tools]\nenabled = ["create"]\n')
    assert cli.main(["tools", "--config", path]) == 0
    assert "제약: 확장자 .hwpx · .docx, 20,000자까지 (관리자 정책으로 잠김)" in capsys.readouterr().out
    assert cli.main(["tools", "--config", setup(policy="", local='[tools]\nenabled = ["create"]\n')]) == 0
    assert "제약:" not in capsys.readouterr().out


def test_refusal_line_is_not_hidden(setup, monkeypatch, capsys):
    line = "[정책] create_document 거부 — 저장 확장자는 .hwpx 만 허용 (관리자 정책)"
    assert is_policy_line("  " + line) and progress_kind(line) == "grade" and not is_policy_line("[도구] a([정책] )")

    class NoticeApp:
        def __init__(self, config, notify):
            notify("다른 알림")
            notify(line)
            raise ConfigError("여기까지")
    monkeypatch.setattr(cli, "App", NoticeApp)
    cli.main(["tools", "--quiet", "--config", setup()])
    shown = capsys.readouterr().err
    assert line in shown and "다른 알림" not in shown
