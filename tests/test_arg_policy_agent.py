#----------------------------------------------------------------------
# 저장 도구의 인자 제약 — 에이전트까지 이어 본 시험 (DA-034). 가짜 모델이 진짜 저장 도구를 부른다
# - 실행 : .venv/bin/python -m pytest -q tests/test_arg_policy_agent.py
#----------------------------------------------------------------------
import os

import pytest
from langchain_core.messages import AIMessage

from da_adapters import JsonlRecorder, read_runs
from da_agent import DocAgent
from da_app.app import _write_file
from da_app.history import format_run
from da_app.registry import load_blocks
from da_core import ArgConstraint
from da_core.arg_policy import saved_extension
from da_tool_document.write_file import clean_file_name
from fakes import call, scripted
from test_mpower_save import FakeSaver

EXTENSIONS = [".hwpx", ".docx", ".xlsx"]
CONSTRAINTS = {"create_document": ArgConstraint(tool="create_document", extensions=EXTENSIONS, max_chars=20000, default_extension=".md"),
               "mpower_save": ArgConstraint(tool="mpower_save", extensions=[".hwpx", ".docx"], max_chars=20000, folder_prefix=["내 폴더/보고서"],
                                            default_extension=".docx")}
LONG = "가" * 20001


#----------------------------------------------------------------------
# 저장 도구 두 개를 켠 에이전트를 한 번 돌림
# -out: go(부를 것들…) → (결과, 승인 물은 도구들, 저장 요청들, 알림들, 저장 폴더의 파일들)
#----------------------------------------------------------------------
@pytest.fixture
def run(tmp_path):
    async def go(*calls, constraints=CONSTRAINTS, answer=True):
        saver, notices, asked = FakeSaver(), [], []
        tools_config = {"enabled": ["create", "mpower_save"], "create": {"block": "da_tool_document:CreateToolBlock", "output_dir": str(tmp_path / "out")},
                        "mpower_save": {"block": "da_tool_mpower.save_block:MpowerSaveBlock"}}
        blocks = load_blocks(tools_config=tools_config, ports={"mpower_saver": saver, "file_writer": _write_file}, groups=[], index_groups=[],
                             notify=notices.append)

        def approver(name, args, reason):
            asked.append(name)
            return answer
        settings = {"max_model_calls": 30, "max_tool_calls": 30, "time_budget_sec": 30, "arg_constraints": constraints}
        model = scripted(*calls, AIMessage(content="끝"))
        agent = DocAgent(model=model, blocks=blocks, settings=settings, notify=notices.append, approver=approver)
        result = await agent.ask("회의록을 저장해줘")
        files = os.listdir(tmp_path / "out") if (tmp_path / "out").exists() else []
        go.model = model
        return result, asked, saver.calls, notices, files
    return go


# SC-001 : 어기는 저장 20건 => 승인을 묻지 않고, 저장 요청도 0건
CREATE_BAD = [{"file_name": "회의록.exe", "content": "글"}, {"file_name": "회의록", "content": "글"}, {"file_name": "회의록.md", "content": "글"},
              {"file_name": "회의록.TXT ", "content": "글"}, {"file_name": "회의록.docx.exe", "content": "글"}, {"file_name": "보고서.hwpx", "content": LONG},
              {"file_name": "보고서.docx", "content": LONG + "[m_"}, {"file_name": "1.2 안내", "content": "글"}]
SAVE_BAD = [{"file_name": "인사평가.docx", "folder": "공유 폴더/인사"}, {"file_name": "a.docx", "folder": "내 폴더/보고서/../인사"}, {"file_name": "a.docx"},
            {"file_name": "a.docx", "folder": "내 폴더/보고서2"}, {"file_name": "a.docx", "folder": "내 폴더//보고서"},
            {"file_name": "a.docx", "folder": " 내 폴더/보고서"}, {"file_name": "a.docx", "folder": "내 폴더/보고서/"},
            {"file_name": "a.docx", "folder": "내 폴더\\보고서"}, {"file_name": "a.exe", "folder": "내 폴더/보고서"},
            {"file_name": "a.xlsx", "folder": "내 폴더/보고서"}, {"file_name": "a", "folder": "내 폴더/보고서", "content": LONG},
            {"file_name": "a.md", "folder": "내 폴더/인사", "content": LONG}]


async def test_twenty_wrong_saves_are_refused(run):
    calls = [call("create_document", **args) for args in CREATE_BAD] + [call("mpower_save", **{"content": "글", **args}) for args in SAVE_BAD]
    assert len(calls) == 20
    result, asked, saved, notices, files = await run(*calls)
    assert (asked, saved, files) == ([], [], [])
    assert len(result.tool_calls) == 20
    for record in result.tool_calls:
        assert not record.ok and record.reason == "policy_constraint" and len(record.violations) > 0 and record.approval == "none"
    assert result.tool_calls[-1].violations == ["extensions", "max_chars", "folder_prefix"]
    assert sum(text.startswith("[정책] ") for text in notices) == 20
    assert not any(text.startswith("[도구]") for text in notices)
    # 모델이 받은 글 : 다시 시도하지 말라는 말
    assert "같은 값으로 다시 시도하지 말고" in run.model.seen[1]["messages"][-1].content


# SC-002 : 지키는 저장 10건 => 전과 같은 승인 길
async def test_ten_right_saves_are_not_touched(run):
    creates = [{"file_name": f'보고서{no}{extension}', "content": "가" * 19000 if no == 0 else "글"} for no, extension in enumerate([".hwpx", ".docx", ".DOCX", ".xlsx", ".docx"])]
    saves = [{"file_name": "출장비", "folder": "내 폴더/보고서/2027"}, {"file_name": "a.hwpx", "folder": "내 폴더/보고서"}, {"file_name": "b.docx", "folder": "내 폴더/보고서"},
             {"file_name": "c.DOCX", "folder": "내 폴더/보고서/가/나"}, {"file_name": "d", "folder": "내 폴더/보고서"}]
    calls = [call("create_document", **args) for args in creates] + [call("mpower_save", content="글", **args) for args in saves]
    result, asked, saved, notices, files = await run(*calls)
    assert asked == ["create_document"] * 5 and len(files) == 5 and len(saved) == 5
    assert saved[0][:2] == ("내 폴더/보고서/2027", "출장비.docx")
    assert not any("[정책]" in text for text in notices) and all(record.reason == "" for record in result.tool_calls)
    assert all("violations" not in row for row in result.model_dump()["tool_calls"])


async def test_without_policy_nothing_changes(run):
    result, asked, saved, _, files = await run(call("create_document", file_name="회의록", content=LONG), call("mpower_save", file_name="a.md", content="글"), constraints={})
    assert asked == ["create_document"] and files == ["회의록.md"] and len(saved) == 1


# 거부 뒤 바꿔 부르면 처음부터 다시 검사
async def test_fixed_call_is_accepted(run):
    result, asked, _, _, files = await run(call("create_document", file_name="회의록.md", content="글"), call("create_document", file_name="회의록.docx", content="글"))
    assert asked == ["create_document"] and files == ["회의록.docx"] and [record.ok for record in result.tool_calls] == [False, True]


# T011 : 판정에 쓰는 확장자 = 도구가 실제로 만드는 이름의 확장자
@pytest.mark.parametrize("name", ["회의록", "회의록.DOCX", " 회의록.hwpx ", "1.2 안내", "회의록.긴확장자", "v1.123456", "회의록.geojson"])
@pytest.mark.parametrize("template, default", [("", ".md"), ("공문", ".hwpx")])
def test_same_extension_as_the_tool(name, template, default):
    all_extensions = [default] + [".md", ".txt", ".docx", ".hwpx", ".xlsx", ".pptx", ".html"]
    real_name, error = clean_file_name(file_name=name, extensions=all_extensions)
    assert error == ""
    constraint = ArgConstraint(tool="create_document", default_extension=".md")
    assert saved_extension(constraint=constraint, args={"file_name": name, "template": template}) == os.path.splitext(real_name)[1].lower()


# 표 저장(save_extracted) : 확장자를 빼면 .xlsx
def test_save_extracted():
    constraint = ArgConstraint(tool="save_extracted", extensions=[".xlsx"], default_extension=".xlsx")
    assert [saved_extension(constraint=constraint, args={"file_name": name}) for name in ["계약목록", "계약목록.xlsx", "계약목록.csv"]] == [".xlsx", ".xlsx", ".csv"]


# 이력 : 정책으로 거부(확장자)
async def test_history(run, tmp_path):
    result, *_ = await run(call("create_document", file_name="비밀이름.exe", content="글"))
    JsonlRecorder(folder=str(tmp_path / "logs")).write(question="q", result=result)
    [row], _ = read_runs(str(tmp_path / "logs"))
    assert row["tool_calls"][0]["violations"] == ["extensions"] and "비밀이름" not in str(row["tool_calls"])
    assert "정책으로 거부(확장자)" in format_run(row, uses=[])
