#----------------------------------------------------------------------
# 측정할 때 모델 입력 고정 시험 (DA-001 T020g) — tests/eval/fixed_input.py
# - 실행 : .venv/bin/python -m pytest -q tests/test_fixed_input.py
# - 다른 시험의 도구 설명을 바꾸지 않게, 고친 함수는 monkeypatch 로 되돌린다
#----------------------------------------------------------------------
import os
import re

import pytest

EVAL_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "eval")
if not os.path.isfile(os.path.join(EVAL_DIR, "fixed_input.py")):
    pytest.skip("측정 스크립트가 없는 저장소 (공개판)", allow_module_level=True)


@pytest.fixture
def fixed(monkeypatch):
    from da_agent import agent as agent_module
    from da_tool_shell import block as shell_block
    monkeypatch.syspath_prepend(EVAL_DIR)
    monkeypatch.setattr(shell_block, "_list_top_folders", shell_block._list_top_folders)      # 끝나면 되돌리게
    monkeypatch.setattr(agent_module, "create_deep_agent", lambda **options: options)
    import fixed_input
    monkeypatch.setattr(fixed_input, "g_last_parts", [])
    return fixed_input, shell_block, agent_module


# 폴더가 새로 생겨도 설명에 적는 이름은 그대로, 다른 범위는 실제 목록
def test_folder_names_do_not_follow_disk(fixed, monkeypatch, tmp_path):
    fixed_input, shell_block, _ = fixed
    monkeypatch.setattr(fixed_input, "DATASET_ROOT", str(tmp_path))
    fixed_input.fix_folder_names()
    fixed_input.fix_folder_names()                                          # 두 번 불러도 같음
    before = shell_block._list_top_folders([str(tmp_path)])
    os.makedirs(tmp_path / "새 폴더" / "안쪽")
    assert shell_block._list_top_folders([str(tmp_path)]) == before
    assert [os.path.basename(path) for path in before] == fixed_input.FOLDER_NAMES
    assert shell_block._list_top_folders([str(tmp_path / "새 폴더")]) == [str(tmp_path / "새 폴더" / "안쪽")]


# 도구 설명이 한 글자라도 다르면 지문이 다름
def test_fingerprint_follows_text(fixed):
    from langchain_core.tools import tool
    fixed_input, _, agent_module = fixed

    @tool
    def look(name:str)->str:
        """찾는다"""
        return name

    fixed_input.fix_folder_names()
    prints:list = []
    for description in ["찾는다", "찾는다", "찾는다."]:
        look.description = description
        agent_module.create_deep_agent(system_prompt="규칙", tools=[look])
        prints.append(fixed_input.input_fingerprint())
    assert prints[0] == prints[1] and prints[0] != prints[2]


# 에이전트를 만드는 측정 스크립트는 모두 고정을 거침 (새 스크립트에서 빠뜨리지 않게)
def test_every_measure_script_fixes_folders():
    missing:list = []
    for name in sorted(os.listdir(EVAL_DIR)):
        if name.startswith("measure_") and name.endswith(".py"):
            with open(os.path.join(EVAL_DIR, name), encoding="utf-8") as f:
                code = f.read()
            asks_agent = re.search(r"make_agent\(|DocAgent\(", code) is not None
            uses_fake_model = "DocAgent(model=scripted(" in code            # 정해진 답만 하는 모델은 설명을 읽지 않음
            if asks_agent and not uses_fake_model and "fix_folder_names()" not in code:
                missing.append(name)
    assert missing == []
