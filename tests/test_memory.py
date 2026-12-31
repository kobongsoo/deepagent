#----------------------------------------------------------------------
# 사용자 지침 메모리 시험 (DA-016) — 임시 폴더의 파일과 가짜 모델로
#----------------------------------------------------------------------
import inspect
import os
import stat
import sys
from types import SimpleNamespace

import pytest
import re
from langchain_core.messages import AIMessage

from da_adapters import JsonlRecorder, read_runs
from da_agent import DocAgent
from da_agent.memory_prompt import memory_section
from da_agent.rag_answer import WRITER_PROMPT, write_rag_answer, writer_prompt
from da_app import cli
from da_app.app import App
from da_app.config import DEFAULT_CONFIG_PATH, EVAL_MEMORY_ENV, load_config
from da_app.doctor import _check_memory
from da_app.history import format_run
from da_app.memory_file import find_secret_lines, load_memory, memory_path, read_memory_file
from da_app.registry import load_blocks
from da_core import AgentResult, ConfigError, Evidence, SearchHit, UserMemory
from fakes import WriteToolBlock, call, scripted


def config_for(folder, **section)->dict:
    return {"memory": {"dir": str(folder), **section}}


def write(folder, text, encoding="utf-8")->str:
    path = folder / "AGENTS.md"
    path.write_bytes(text.encode(encoding))
    return str(path)


#######################################################################################################
# 1. 파일 읽기
#######################################################################################################
def test_plain_text_and_digest(tmp_path):
    write(tmp_path, "## 답 형식\r\n- 표로\r\n\r\n\r\n\r\n- 짧게\r\n")
    memory = load_memory(config_for(tmp_path))
    assert memory.text == "## 답 형식\n- 표로\n\n- 짧게" and len(memory.digest) == 12 and memory.notices == []
    first = memory.digest
    write(tmp_path, "- 다른 지침")
    assert load_memory(config_for(tmp_path)).digest != first


def test_nothing_to_apply(tmp_path):
    assert load_memory(config_for(tmp_path)) == UserMemory()                                 # 파일 없음
    write(tmp_path, "- 표로")
    assert load_memory(config_for(tmp_path, enabled=False)) == UserMemory()                  # 꺼짐
    write(tmp_path, "<!--\n- 예시\n-->\n## 용어\n\n## 답 형식\n")
    assert load_memory(config_for(tmp_path)) == UserMemory()                                 # 견본 그대로


def test_long_text_is_cut_at_line_end(tmp_path):
    write(tmp_path, "- 첫 줄\n- 둘째 줄은 넘침")
    memory = load_memory(config_for(tmp_path, max_chars=10))
    assert memory.text == "- 첫 줄" and "앞 5자만" in memory.notices[0]
    write(tmp_path, "가" * 30)
    assert load_memory(config_for(tmp_path, max_chars=10)).text == "가" * 10


def test_unreadable_files_do_not_raise(tmp_path):
    write(tmp_path, "- 표로", encoding="cp949")
    assert "UTF-8" in load_memory(config_for(tmp_path)).notices[0]
    write(tmp_path, "가" * 400_000)
    memory = load_memory(config_for(tmp_path))
    assert memory.text == "" and "너무 큼" in memory.notices[0]
    if sys.platform == "win32":                             # 윈도우에는 통로 파일이 없음
        return
    os.remove(tmp_path / "AGENTS.md")
    os.mkfifo(tmp_path / "AGENTS.md")                                                        # 읽으면 영영 기다리는 파일
    assert "보통 파일이 아님" in load_memory(config_for(tmp_path)).notices[0]


@pytest.mark.skipif(sys.platform == "win32" or os.geteuid() == 0, reason="윈도우는 권한 방식이 다르고, 관리자는 막히지 않음")
def test_no_permission(tmp_path):
    os.chmod(write(tmp_path, "- 표로"), 0)
    assert "읽지 못했습니다" in load_memory(config_for(tmp_path)).notices[0]


SECRET_LINES = ["password = hunter2", "사내 포털 비밀번호는 봄비1234", "api_key: abc", "ＴＯＫＥＮ=abc", "pass\u200eword = x", "카드 1234-5678-9012-3456",
                "주민번호 9001011234567", "a1B2c3D4e5F6g7H8i9J0k1L2m3N4o5P6q7", "-----BEGIN PRIVATE KEY-----"]


@pytest.mark.parametrize("secret", SECRET_LINES)
def test_secret_line_is_dropped(tmp_path, secret):
    write(tmp_path, f'<!-- 주석\n둘째 줄 -->\n- 답은 표로\n- {secret}\n- 짧게')
    memory = load_memory(config_for(tmp_path))
    assert memory.text == "- 답은 표로\n- 짧게" and memory.dropped_lines == [4]              # 파일에서의 줄 번호
    assert "4번째 줄" in memory.notices[0] and secret not in memory.notices[0]


def test_ordinary_lines_are_kept():
    lines = ["- 엠파워 = 문서중앙화(MPower)", "- 내 폴더: ~/업무/2026-12-23 출장/3분기", "- 암호화 규정은 짧게", "- 전화 02-1234-5678", "- /Users/me/Documents/reports/2026/quarterly/summary"]
    assert find_secret_lines(lines) == []


@pytest.mark.parametrize("section", [{"enabled": "true"}, {"max_chars": 0}, {"max_chars": True}, {"max_chars": 99999}])
def test_wrong_settings(tmp_path, section):
    with pytest.raises(ConfigError, match="memory"):
        load_memory(config_for(tmp_path, **section))


@pytest.mark.parametrize("folder", ["", "logs/memory", 3])
def test_folder_must_be_absolute(folder):
    with pytest.raises(ConfigError, match="dir"):
        memory_path({"memory": {"dir": folder}})


#######################################################################################################
# 2. 지시문
#######################################################################################################
RULE = "- 답은 표로"


def make_agent(*script, read_memory=None, notices=None, **settings):
    config = {"enabled": ["write"], "write": {"block": "fakes:WriteToolBlock"}}
    notify = (notices if notices is not None else []).append
    blocks = load_blocks(tools_config=config, ports={}, groups=[], index_groups=[], notify=notify)
    model = scripted(*script)
    agent = DocAgent(model=model, blocks=blocks, settings={"max_model_calls": 6, "max_tool_calls": 3, "time_budget_sec": 20, **settings},
                     notify=notify, approver=lambda name, args, reason: True, read_memory=read_memory)
    return agent, model


def system_text(seen)->str:
    return seen["messages"][0].text


async def test_memory_is_at_the_end_of_prompt():
    plain, plain_model = make_agent(AIMessage(content="답"))
    await plain.ask("질문")
    empty, empty_model = make_agent(AIMessage(content="답"), read_memory=UserMemory)
    result = await empty.ask("질문")
    assert system_text(empty_model.seen[0]) == system_text(plain_model.seen[0])              # 지침이 없으면 지시문이 똑같음
    assert (result.memory_chars, result.memory_hash) == (0, "")

    agent, model = make_agent(call("save_note", text="a"), AIMessage(content="답"), read_memory=lambda: UserMemory(text=RULE, digest="d"))
    result = await agent.ask("질문")
    assert len(model.seen) == 2
    for seen in model.seen:                                                                  # 도구를 부른 뒤에도, 한 번씩만
        assert system_text(seen) == system_text(plain_model.seen[0]) + memory_section(RULE)
    assert (result.memory_chars, result.memory_hash) == (len(RULE), "d")
    WriteToolBlock.written.clear()


# 대화 도중에 고치면 다음 질문부터 새 지침, 대화 기록에는 지침이 남지 않음
async def test_memory_is_read_for_every_question():
    texts = ["- 처음", "- 나중", ""]
    agent, model = make_agent(*[AIMessage(content="답")] * 3, read_memory=lambda: UserMemory(text=texts.pop(0)))
    first = await agent.ask("하나")
    await agent.ask("둘", session_id=first.session_id)
    await agent.ask("셋", session_id=first.session_id)
    assert "- 처음" in system_text(model.seen[0])
    assert "- 나중" in system_text(model.seen[1]) and "- 처음" not in str(model.seen[1]["messages"])
    assert "사용자 지침" not in str(model.seen[2]["messages"])


async def test_reader_failure_does_not_stop_question():
    def broken():
        raise RuntimeError("고장")
    notices:list = []
    agent, _ = make_agent(AIMessage(content="답"), AIMessage(content="답"), read_memory=broken, notices=notices)
    assert (await agent.ask("질문")).answer == "답" and (await agent.ask("질문")).status == "ok"
    assert len([text for text in notices if "지침을 읽지 못했" in text]) == 1                 # 같은 알림은 한 번만


async def test_subagent_does_not_get_memory():
    from da_agent.guard import RunGuard
    from da_core import RUN_SCOPE, RunScope
    import asyncio
    seen:list = []

    class Request:
        system_prompt, tools, messages, model_settings = "기본", [], [], {}

        def override(self, **changes):
            seen.append(changes)
            return self

    async def handler(request):
        return SimpleNamespace(result=[AIMessage(content="답")])
    token = RUN_SCOPE.set(RunScope(memory_text=RULE))
    for name in ["researcher", "main"]:
        guard = RunGuard(agent_name=name, max_model_calls=5, max_tool_calls=5, specs={}, notify=print, model_slots=asyncio.Semaphore(1))
        await guard.awrap_model_call(Request(), handler)
        assert len(seen) == (1 if name == "main" else 0)
    RUN_SCOPE.reset(token)


async def test_rag_answer_prompt():
    hit = SearchHit(chunk_id="c", doc_id="d_1", title="규정", text="7만원", score=1.0)
    assert memory_section("") == ""
    for memory_text in ["", RULE]:
        model = scripted(AIMessage(content="7만원 [E1]"))
        await write_rag_answer(model=model, question="한도는?", hits=[hit], messages=[], memory_text=memory_text)
        nonce = re.search(r"\[E1-([0-9a-f]{4})\]", model.seen[0]["messages"][-1].content).group(1)       # [bong][2026-12-25] DA-020
        assert "{mark_example}" in WRITER_PROMPT and system_text(model.seen[0]) == writer_prompt(nonce) + memory_section(memory_text)


# 에이전트가 검색만 한 질문이면 답 전용 단계까지 지침이 감
async def test_memory_reaches_rag_stage(monkeypatch):
    got:list = []

    async def fake_writer(memory_text, **others):
        got.append(memory_text)
        return "", {"input": 0, "output": 0}
    monkeypatch.setattr("da_agent.agent.write_rag_answer", fake_writer)
    monkeypatch.setattr("da_agent.agent.goes_to_writer", lambda **others: True)
    agent, _ = make_agent(call("save_note", text="a"), AIMessage(content="답"), read_memory=lambda: UserMemory(text=RULE), rag_answer=True)

    async def hits(scope, query):
        return [SearchHit(chunk_id="c", doc_id="d_1", title="규정", text="7만원", score=1.0)]
    monkeypatch.setattr(agent.blocks[0], "answer_hits", hits)
    await agent.ask("질문")
    assert got == [RULE]
    WriteToolBlock.written.clear()


# 기억해 달라는 말에 직접 적으라고 안내한 답은 문서 답으로 덮지 않음 (지침이 없을 때는 전과 같이 찾아봄)
@pytest.mark.parametrize("memory_text, is_checked", [(RULE, False), ("", True)])
async def test_memory_guide_is_kept(monkeypatch, memory_text, is_checked):
    checked:list = []

    async def fake_check(**others):
        checked.append(True)
        return False, {"input": 0, "output": 0}
    monkeypatch.setattr("da_agent.agent.needs_search", fake_check)
    agent, _ = make_agent(AIMessage(content="deepagent memory edit 로 직접 적어 주세요"), read_memory=lambda: UserMemory(text=memory_text),
                          rag_answer=True, search_first=True)
    result = await agent.ask("이거 기억해 둬")
    assert "memory edit" in result.answer and (len(checked) == 1) == is_checked


# 지침이 근거 번호를 없애면 지침을 빼고 다시 씀 => 지침만 보고 쓴 초안(99만원)이 답으로 남지 않음
@pytest.mark.parametrize("first, expected_calls", [("7만원", [RULE, ""]), ("7만원 [d_1]", [RULE])])
async def test_memory_cannot_remove_citation(monkeypatch, first, expected_calls):
    got:list = []

    async def fake_writer(memory_text="", **others):
        got.append(memory_text)
        return first if memory_text != "" else "7만원 [d_1]", {"input": 0, "output": 0}
    monkeypatch.setattr("da_agent.agent.write_rag_answer", fake_writer)
    monkeypatch.setattr("da_agent.agent.goes_to_writer", lambda **others: True)
    agent, _ = make_agent(call("save_note", text="a"), AIMessage(content="99만원"), read_memory=lambda: UserMemory(text=RULE), rag_answer=True)

    async def hits(scope, query):
        scope.evidence.append(Evidence(doc_id="d_1", title="규정"))
        return [SearchHit(chunk_id="c", doc_id="d_1", title="규정", text="7만원", score=1.0)]
    monkeypatch.setattr(agent.blocks[0], "answer_hits", hits)
    result = await agent.ask("질문")
    assert got == expected_calls and "7만원" in result.answer and "99만원" not in result.answer
    WriteToolBlock.written.clear()


#######################################################################################################
# 3. 앱 · 기록 · 점검
#######################################################################################################
# 평가 스크립트는 make_agent() 를 그냥 부름 => 사용자의 지침이 섞이면 안 됨
def test_memory_reader_is_off_unless_asked(tmp_path, monkeypatch):
    monkeypatch.delenv(EVAL_MEMORY_ENV, raising=False)
    write(tmp_path, "- 내 지침")
    app = SimpleNamespace(config=config_for(tmp_path))
    assert inspect.signature(App.make_agent).parameters["use_memory"].default is False
    assert App._memory_reader(app, use_memory=False) is None
    assert App._memory_reader(app, use_memory=True)().text == "- 내 지침"
    other = tmp_path / "eval.md"
    other.write_text("- 평가 지침", encoding="utf-8")
    monkeypatch.setenv(EVAL_MEMORY_ENV, str(other))
    assert App._memory_reader(app, use_memory=False)().text == "- 평가 지침"
    assert App._memory_reader(app, use_memory=True)().text == "- 내 지침"                     # 환경변수가 남아 있어도 평소 실행은 내 지침


# 사람이 쓰는 네 길이 지침을 켜는지, --no-memory 로 끄는지
@pytest.mark.parametrize("options, expected", [([], True), (["--no-memory"], False)])
def test_ask_turns_memory_on(monkeypatch, options, expected):
    seen:list = []

    class FakeApp:
        def __init__(self, config, notify):
            pass

        def make_agent(self, **settings):
            seen.append(settings["use_memory"])
            raise ConfigError("여기까지")

        async def aclose(self):
            pass
    monkeypatch.setattr(cli, "App", FakeApp)
    cli.main(["ask", "질문", "--config", DEFAULT_CONFIG_PATH] + options)
    assert seen == [expected]


def test_schedule_and_web_turn_memory_on():
    text = open(cli.__file__, encoding="utf-8").read()
    assert "functools.partial(self.app.make_agent, use_memory=True)" in text
    assert "hub.agent = self.app.make_agent(approver=hub.approve, use_memory=not self.args.no_memory," in text      # [bong][2026-12-29] 뒤에 인자가 더 있음 (DA-024 FR-025)


def test_record_has_only_size_and_hash(tmp_path):
    for save_text in [False, True]:
        folder = tmp_path / str(save_text)
        recorder = JsonlRecorder(folder=str(folder), save_text=save_text)
        recorder.write(question="q", result=AgentResult(run_id="r1", memory_chars=6, memory_hash="abc"))
        recorder.write(question="q", result=AgentResult(run_id="r2"))
        [used, unused], _ = read_runs(str(folder))
        assert (used["memory_chars"], used["memory_hash"]) == (6, "abc") and "memory_text" not in used
        assert "memory_chars" not in unused and "memory_hash" not in unused
        assert "사용자 지침 6자 abc" in format_run(used, uses=[]) and "지침" not in format_run(unused, uses=[])


async def test_doctor_line(tmp_path):
    app = SimpleNamespace(config=config_for(tmp_path))
    assert "없음" in await _check_memory(app)
    write(tmp_path, "- 표로\n- password=abc")
    detail = await _check_memory(app)
    assert "4자 적용" in detail and "2번째 줄" in detail and "abc" not in detail and "표로" not in detail
    app.config["memory"]["enabled"] = False
    assert "꺼짐" in await _check_memory(app)


#######################################################################################################
# 4. 명령
#######################################################################################################
@pytest.fixture
def command(tmp_path, monkeypatch, capsys):
    folder = tmp_path / "memory"
    config_file = tmp_path / "config.toml"
    base = open(DEFAULT_CONFIG_PATH, encoding="utf-8").read()
    config_file.write_text(base.replace('dir = "~/.deepagent/memory"', f"dir = '{folder}'"), encoding="utf-8")

    def run(*words):
        code = cli.main(["memory", *words, "--config", str(config_file)])
        shown = capsys.readouterr()
        return code, shown.out + shown.err
    run.path = folder / "AGENTS.md"
    return run


def fake_editor(tmp_path, monkeypatch, body:str):
    script = tmp_path / "editor with space.py"
    script.write_text(body, encoding="utf-8")
    monkeypatch.setenv("EDITOR", f'"{sys.executable}" "{script}"')


def test_commands(command, tmp_path, monkeypatch):
    assert command("path") == (0, f'{command.path}\n')
    assert "아직 적어 둔 지침이 없습니다" in command()[1]
    assert "지울 지침이 없습니다" in command("rm")[1]

    # 고치기 : 편집기가 파일을 새로 만들며 권한을 넓혀도 다시 좁힘
    fake_editor(tmp_path, monkeypatch, "import os, sys\nassert '예시' in open(sys.argv[1], encoding='utf-8').read()\n"
                "os.remove(sys.argv[1]); open(sys.argv[1], 'w', encoding='utf-8').write('- 표로\\n- password=zzz\\n'); os.chmod(sys.argv[1], 0o644)")
    code, shown = command("edit")
    assert code == 0 and "- 표로" in shown and "2번째 줄" in shown and "zzz" not in shown
    if os.name != "nt":                                     # 윈도우는 사용자 폴더의 권한을 따름
        assert stat.S_IMODE(os.stat(command.path).st_mode) == 0o600 and stat.S_IMODE(os.stat(command.path.parent).st_mode) == 0o700

    # 다시 열어도 덮어쓰지 않음, 지우기는 y 일 때만
    fake_editor(tmp_path, monkeypatch, "")
    command("edit")
    assert command.path.read_text(encoding="utf-8") == "- 표로\n- password=zzz\n"
    monkeypatch.setattr(cli, "_read_yes", lambda prompt: False)
    assert "그대로" in command("rm")[1] and command.path.exists()
    monkeypatch.setattr(cli, "_read_yes", lambda prompt: True)
    assert "지웠습니다" in command("rm")[1] and not command.path.exists()


def test_editor_problems(command, tmp_path, monkeypatch):
    monkeypatch.setenv("EDITOR", "no-such-editor-xyz")
    code, shown = command("edit")
    assert code == 1 and str(command.path) in shown
    fake_editor(tmp_path, monkeypatch, "raise SystemExit(3)")
    assert command("edit")[0] == 1


def test_template_applies_nothing(command, monkeypatch, tmp_path):
    fake_editor(tmp_path, monkeypatch, "")
    assert "적용되는 지침이 없습니다" in command("edit")[1]
    assert read_memory_file(path=str(command.path), max_chars=2000).text == ""


# 에이전트에는 이 파일을 쓰는 도구가 없음 (FR-004)
async def test_agent_cannot_write_memory(tmp_path):
    path = write(tmp_path, RULE)
    agent, model = make_agent(AIMessage(content="직접 적어 주세요"), read_memory=lambda: load_memory(config_for(tmp_path)))
    await agent.ask("이거 기억해 둬")
    assert model.seen[0]["tools"] == ["save_note"] and open(path, encoding="utf-8").read() == RULE
    assert "deepagent memory edit" in system_text(model.seen[0])


def test_policy_can_lock(tmp_path):
    path = tmp_path / "policy.toml"
    path.write_text('version = 1\n[fixed]\n"memory.enabled" = false\n', encoding="utf-8")
    assert load_memory(load_config(DEFAULT_CONFIG_PATH, policy_path=str(path))) == UserMemory()
