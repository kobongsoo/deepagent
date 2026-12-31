#----------------------------------------------------------------------
# 답변 스트리밍 시험 (DA-019) — 가짜 모델로, 서버 없이
# - 보일 글 고르기 · 답 고르는 길마다 새는 글이 없는지 · 터미널 · 웹 이벤트 · [새 대화]
#----------------------------------------------------------------------
import asyncio
import io
import json
from types import SimpleNamespace

import httpx
import pytest
from langchain_core.messages import AIMessage, AIMessageChunk, HumanMessage
from langchain_core.outputs import ChatGenerationChunk

import fakes
from da_agent import AnswerStream
from da_agent.agent import NO_TOOL_ANSWER_NOTICE, UNFINISHED_ANSWER
from da_agent.answer_stream import HOLD_CHARS, AgentText
from da_agent.chat_model import CuttableChatOpenAI
from da_agent.guard import _is_cut_tool_call
from da_agent.rag_answer import UNGROUNDED_NOTE, _restore_citations, _showable_text
from da_app import cli
from da_app.answer_print import DROPPED_NOTICE, STOPPED_NOTICE, AnswerPrinter
from da_app.app import stream_enabled
from da_core import AgentResult, ConfigError
from fakes import call
from test_agent import setup                                # noqa: F401  (같은 준비를 씀)
from test_rag_answer import LONG, _indexed
from test_web import TOKEN, RunningServer, collect, kinds
from test_web import setup as web_setup                     # noqa: F401

STEP_CHARS = 7                      # 가짜 모델이 한 번에 내는 글자 수


#----------------------------------------------------------------------
# 글을 조금씩 내는 가짜 모델 (on_text 를 받으면 진짜 모델처럼 지금까지의 글을 넘김)
#----------------------------------------------------------------------
@pytest.fixture(autouse=True)
def growing_model(monkeypatch):
    original = fakes.ScriptedModel._agenerate

    async def generate(self, messages, stop=None, run_manager=None, on_text=None, **kwargs):
        reply = await original(self, messages, stop=stop, run_manager=run_manager, **kwargs)
        message = reply.generations[0].message
        if on_text is not None:
            text = str(message.content)
            for end in range(STEP_CHARS, len(text) + STEP_CHARS, STEP_CHARS):
                on_text(text[:end], False)
                await asyncio.sleep(0)                      # 나란히 부른 판정이 돌 틈
            if len(message.tool_calls) > 0:
                on_text(text, True)
        return reply
    monkeypatch.setattr(fakes.ScriptedModel, "_agenerate", generate)


# 화면 흉내 : 이벤트를 모으고, 화면에 남는 글을 셈
class Screen:
    def __init__(self):
        self.events:list = []
        self.text:str = ""
        self.stream = AnswerStream(emit=self._emit)

    def _emit(self, kind, text):
        self.events.append((kind, text))
        self.text = self.text + text if kind == "delta" else ""

    def all_text(self)->str:                                # 한 번이라도 화면에 나온 글 모두
        return "".join(text for _, text in self.events)

    def resets(self)->int:
        return sum(1 for kind, _ in self.events if kind == "reset")


async def ask(agent, question, **options):
    screen = Screen()
    result = await agent.ask(question, stream=screen.stream, **options)
    assert screen.text == (result.answer if result.status != "error" else "")      # 끝난 화면 = 결과 (FR-004)
    return result, screen


#----------------------------------------------------------------------
# 1. 보일 글
#----------------------------------------------------------------------
def test_stream_appends_or_starts_over():
    screen = Screen()
    for text in ["가", "가나", "가나", "다"]:
        screen.stream.show(text)
    assert screen.events == [("delta", "가"), ("delta", "나"), ("reset", ""), ("delta", "다")]
    screen.stream.drop()
    screen.stream.drop()
    assert screen.resets() == 2 and screen.stream.shown == ""


def test_agent_text_holds_short_talk_and_call_text():
    screen = Screen()
    text = AgentText(stream=screen.stream)
    text.on_text("가" * HOLD_CHARS, False)
    assert screen.events == []                              # 도구를 부르기 전의 말일 수 있음
    text.on_text("가" * 70 + " <tool_c", False)
    text.on_text("가" * 70 + " <tool_call>{", False)
    assert screen.text == "가" * 70
    text.on_text("가" * 70, True)
    assert screen.text == "" and screen.resets() == 1


def test_showable_text_is_prefix_of_final():
    # [bong][2026-12-25] 표지에 무작위 값이 붙음 (DA-020) => 한 글자씩 흘려도 표지 조각이 보이지 않아야 함
    docs = {"E1-7f3a": "d_aaaaaaaaaaaaaaaa", "E2-7f3a": "d_aaaaaaaaaaaaaaaa", "E3-7f3a": "d_bbbbbbbbbbbbbbbb"}
    raw = ("한도는 7만원(세금 별도)이다 [E1-7f3a] [E2-7f3a]. 서울은 (10,000원) 더 [E1-7f3a, E3-7f3a](E3-7f3a).\n\n"
           "- 예외 [주의] [E9-7f3a] 끝 [E3-7f3a]")
    final = _restore_citations(raw, docs, nonce="7f3a")
    shown = [_showable_text(raw[:end], docs, nonce="7f3a") for end in range(len(raw) + 1)]
    assert all(final.startswith(text) for text in shown)    # 버리고 다시 쓰는 일이 없음
    assert "[E" not in "".join(shown) and "(E" not in "".join(shown) and "7f" not in "".join(shown) and shown[-2] != ""
    assert _showable_text("근거 없는 글 " * 10, docs, "7f3a") == ""
    assert _showable_text("| 표 | 칸 |\n" * 20, docs, "7f3a") != ""      # 표처럼 근거가 맨 끝에만 붙는 긴 답
    assert _showable_text("문서에서 찾지 못했습니다 [E1-7f3a]. 끝", docs, "7f3a") == ""


#----------------------------------------------------------------------
# 2. 답을 고르는 길마다
#----------------------------------------------------------------------
async def test_writer_answer_grows_and_draft_never_shows(setup):
    doc_id = await _indexed(setup)
    written = "7만원입니다 [E1]. " + "서울은 조금 다릅니다. " * 5 + "[E1]"
    for cut_draft in (True, False):
        agent = setup.agent(call("search_docs", query="숙박비"), AIMessage(content=LONG), AIMessage(content=written),
                            rag_answer=True, cut_draft=cut_draft)
        result, screen = await ask(agent, "숙박비 한도는?")
        assert result.route == "rag" and f'[{doc_id}]' in result.answer
        assert len(screen.events) > 5 and screen.resets() == 0
        assert "초안입니다" not in screen.all_text() and "[E1" not in screen.all_text()


async def test_same_result_with_and_without_stream(setup):
    doc_id = await _indexed(setup)
    scripts = [(True, [call("search_docs", query="숙박비"), LONG, "7만원 [E1]"]), (True, [call("search_docs", query="숙박비"), LONG, "인용 없음", LONG]),
               (True, [LONG, "아니요"]), (True, [LONG, "예", "7만원 [E1]"]), (True, [LONG, "예", "문서에서 찾지 못했습니다."]), (False, [LONG])]
    for rag_answer, script in scripts:
        results = []
        for use_stream in (False, True):
            steps = [AIMessage(content=step) if isinstance(step, str) else call("search_docs", query="숙박비") for step in script]
            agent = setup.agent(*steps, rag_answer=rag_answer, cut_draft=True, search_first=True)
            result = (await ask(agent, "숙박비 한도는?"))[0] if use_stream else await agent.ask("숙박비 한도는?")
            assert setup.model.script == []
            results.append((result.answer, result.route, result.model_calls, result.status, result.citation_ok))
        assert results[0] == results[1], script


# [bong][2027-01-01] 다시 쓸 거절은 화면에 나왔다 사라지지 않음 (DA-001 T020k)
async def test_half_refusal_never_shows(setup):
    await _indexed(setup)
    half = "문서에서 찾지 못했습니다. [E1] " + "표에는 서울과 그 밖의 지역만 있습니다. " * 12
    agent = setup.agent(call("search_docs", query="숙박비"), AIMessage(content=LONG), AIMessage(content=half),
                        AIMessage(content="뜻: 숙박비\n근거 줄: 7만원 [E1]\n답: 7만원입니다. [E1]"), rag_answer=True)
    result, screen = await ask(agent, "모텔비 한도는?")
    assert result.answer.startswith("7만원입니다.") and "찾지 못했" not in screen.all_text() and screen.resets() == 0


async def test_uncited_writer_answer_never_shows(setup):
    doc_id = await _indexed(setup)
    full = LONG + f'[{doc_id}]'
    agent = setup.agent(call("search_docs", query="숙박비"), AIMessage(content=LONG), AIMessage(content="근거 없는 답. " * 10),
                        AIMessage(content=full), rag_answer=True, cut_draft=True)
    result, screen = await ask(agent, "숙박비 한도는?")
    assert result.answer == full and screen.resets() == 0 and "근거 없는" not in screen.all_text()
    assert len(screen.events) > 5                           # 마저 쓴 답도 이어서 보임
    # 길어서 이미 보였으면 버렸다고 알린 뒤 최종 답
    agent = setup.agent(call("search_docs", query="숙박비"), AIMessage(content=LONG), AIMessage(content="근거 없는 답. " * 40),
                        AIMessage(content=full), rag_answer=True, cut_draft=True)
    result, screen = await ask(agent, "숙박비 한도는?")
    assert result.answer == full and screen.resets() == 1


async def test_answer_without_tool_waits_for_check(setup):
    await _indexed(setup)
    # 찾아볼 질문이 아님 => 판정 뒤부터 이어서 보임
    agent = setup.agent(AIMessage(content=LONG), AIMessage(content="아니요"), rag_answer=True, search_first=True)
    result, screen = await ask(agent, "인사말 써 줘")
    assert result.model_calls == 2 and len(screen.events) > 5 and screen.resets() == 0
    # 찾아볼 질문 => 추측한 답은 보이지 않음
    agent = setup.agent(AIMessage(content=LONG), AIMessage(content="예"), AIMessage(content="7만원 [E1]"), rag_answer=True, search_first=True)
    result, screen = await ask(agent, "숙박비 한도는?")
    assert result.route == "rag_after_check" and "초안입니다" not in screen.all_text()
    # 찾아도 없음 => 원래 답 + 문서에 근거한 답이 아니라는 말
    agent = setup.agent(AIMessage(content=LONG), AIMessage(content="예"), AIMessage(content="문서에서 찾지 못했습니다."), rag_answer=True, search_first=True)
    assert (await ask(agent, "숙박비 한도는?"))[0].answer.endswith(UNGROUNDED_NOTE)


async def test_talk_before_tool_is_dropped(setup):
    long_talk = AIMessage(content="먼저 메모를 저장하겠습니다. " * 6, tool_calls=call("save_note", text="x").tool_calls)
    agent = setup.agent(long_talk, AIMessage(content="저장했습니다"), answer=True)
    result, screen = await ask(agent, "메모 적어 둬")
    assert result.answer == "저장했습니다" and screen.resets() == 1
    short_talk = AIMessage(content="저장하겠습니다.", tool_calls=call("save_note", text="x").tool_calls)
    agent = setup.agent(short_talk, AIMessage(content="저장했습니다"), answer=True)
    _, screen = await ask(agent, "메모 적어 둬")
    assert screen.events == [("delta", "저장했습니다")]


async def test_subagent_and_revise_draft_never_show(setup):
    agent = setup.agent(call("task", description="조사", subagent_type="researcher"), AIMessage(content="조사원의 글 " * 20),
                        AIMessage(content="정리한 답 " * 20))
    _, screen = await ask(agent, "깊게 조사해 줘")
    assert "조사원" not in screen.all_text() and len(screen.events) > 5
    await _indexed(setup)
    agent = setup.agent(call("search_docs", query="숙박비"), AIMessage(content=LONG), AIMessage(content="고친 답"), revise_answer=True)
    result, screen = await ask(agent, "숙박비 한도는?")
    assert screen.events == [("delta", result.answer)]


async def test_recipe_answer_without_tool_never_shows(setup):
    recipe = {"name": "가", "steps": "1. 찾는다", "allowed_tools": ["search_docs"]}
    agent = setup.agent(AIMessage(content=LONG), AIMessage(content="그래도 그냥 답"), recipe=recipe)
    result, screen = await ask(agent, "레시피를 실행해 줘", topic="숙박비")
    assert result.answer.endswith(NO_TOOL_ANSWER_NOTICE) and "초안입니다" not in screen.all_text()


async def test_error_while_writing_leaves_nothing(setup):
    def broken(messages):
        raise RuntimeError("끊김")
    result, screen = await ask(setup.agent(broken), "안녕")
    assert result.status == "error" and screen.events == []


async def test_stop_while_writing_forgets_draft(setup):
    await _indexed(setup)
    screen = Screen()

    async def stop_when_shown(task):
        while screen.text == "":
            await asyncio.sleep(0)
        task.cancel()
    written = AIMessage(content="7만원입니다 [E1]. " + "그리고 " * 50)
    agent = setup.agent(call("search_docs", query="숙박비"), AIMessage(content=LONG), written, rag_answer=True, cut_draft=True)
    task = asyncio.create_task(agent.ask("숙박비 한도는?", session_id="s", stream=screen.stream))
    with pytest.raises(asyncio.CancelledError):
        await asyncio.gather(task, stop_when_shown(task))
    state = await agent.graph.aget_state({"configurable": {"thread_id": "s"}})
    assert state.values["messages"][-1].content == UNFINISHED_ANSWER       # 버릴 초안이 다음 질문의 앞 대화가 되지 않음
    # 멈춘 뒤에도 대화는 이어짐
    setup.model.script[:] = [AIMessage(content="이어진 답")]
    assert (await agent.ask("다시", session_id="s")).answer == "이어진 답"
    assert "숙박비 한도는?" in str(setup.model.seen[-1]["messages"])


#----------------------------------------------------------------------
# 3. 진짜 모델 클래스 : 글과 도구 호출을 넘기는지
#----------------------------------------------------------------------
async def test_model_passes_growing_text(monkeypatch):
    pieces = [AIMessageChunk(content="가"), AIMessageChunk(content="나"),
              AIMessageChunk(content="", tool_call_chunks=[{"name": "f", "args": "{}", "id": "c", "index": 0}])]

    async def stream(self, messages, stop=None, **kwargs):
        assert "on_text" not in kwargs                      # 서버로 보내는 값에 섞이지 않음
        for piece in pieces:
            yield ChatGenerationChunk(message=piece)
        yield ChatGenerationChunk(message=AIMessageChunk(content=""), generation_info={"finish_reason": "length"})
    monkeypatch.setattr(CuttableChatOpenAI, "_astream", stream)
    seen:list = []
    model = CuttableChatOpenAI(base_url="http://fake/v1", model="m", api_key="x")
    message = await model.ainvoke([HumanMessage(content="질문")], on_text=lambda text, has_call: seen.append((text, has_call)))
    assert seen == [("가", False), ("가나", False), ("가나", True), ("가나", True)] and message.tool_calls[0]["name"] == "f"
    assert _is_cut_tool_call(message)                       # 끊긴 도구 호출임을 알아봄 => 반만 쓴 문서를 저장하지 않게


# [bong][2027-01-01] 글을 쓴 시간 · 서버가 알려 준 모델 이름을 답에 붙임. 도구 호출에는 안 붙임 (FR-011)
async def test_model_notes_speed_and_name(monkeypatch):
    clock = [100.0]
    monkeypatch.setattr("da_agent.chat_model.time.monotonic", lambda: clock[0])
    calls = [[]]

    async def stream(self, messages, stop=None, **kwargs):
        clock[0] += 5                                       # 근거를 읽는 시간 => 속도에 들지 않음
        yield ChatGenerationChunk(message=AIMessageChunk(content=""), generation_info={"model_name": "/모델/qwen4"})
        for _ in range(21):
            yield ChatGenerationChunk(message=AIMessageChunk(content="가"))
            clock[0] += 0.1
        yield ChatGenerationChunk(message=AIMessageChunk(content="", tool_call_chunks=calls[0]))
        clock[0] += 5
        yield ChatGenerationChunk(message=AIMessageChunk(content="", usage_metadata={"input_tokens": 5, "output_tokens": 21, "total_tokens": 26}))
    monkeypatch.setattr(CuttableChatOpenAI, "_astream", stream)
    model = CuttableChatOpenAI(base_url="http://fake/v1", model="m", api_key="x")
    message = await model.ainvoke([HumanMessage(content="질문")], on_text=lambda text, has_call: None)
    noted = AnswerStream(emit=lambda kind, text: None)
    noted.note(message)
    assert (noted.model, noted.tokens_per_sec) == ("/모델/qwen4", 10.0)
    calls[0] = [{"name": "f", "args": "{}", "id": "c", "index": 0}]
    message = await model.ainvoke([HumanMessage(content="질문")], on_text=lambda text, has_call: None)
    noted = AnswerStream(emit=lambda kind, text: None)
    noted.note(message)
    assert (noted.model, noted.tokens_per_sec) == ("", None)


# 짧은 답은 이름만, 조각으로 받지 않은 답은 아무것도
def test_note_skips_what_it_cannot_measure():
    noted = AnswerStream(emit=lambda kind, text: None)
    noted.note(AIMessage(content="네"))
    assert (noted.model, noted.tokens_per_sec) == ("", None)
    usage = {"input_tokens": 5, "output_tokens": 3, "total_tokens": 8}
    noted.note(AIMessage(content="네", response_metadata={"writing": {"model": "m", "sec": 0.1}}, usage_metadata=usage))
    assert (noted.model, noted.tokens_per_sec) == ("m", None)


# 첫 글자 시간은 버린 글이 아니라 남은 답의 것
def test_first_text_time_follows_final_answer(monkeypatch):
    clock = [1.0]
    monkeypatch.setattr("da_agent.answer_stream.time.monotonic", lambda: clock[0])
    stream = AnswerStream(emit=lambda kind, text: None)
    stream.show("찾아보겠습니다")
    clock[0] = 2.0
    stream.drop()
    assert stream.first_at is None
    stream.show("답")
    clock[0] = 3.0
    stream.show("답입니다")
    assert stream.first_at == 2.0


#----------------------------------------------------------------------
# 4. 터미널
#----------------------------------------------------------------------
def test_printer():
    output = io.StringIO()
    printer = AnswerPrinter(output=output)
    printer.stream.show("버릴 글")
    printer.stream.show("답입니다")
    assert printer.finish("답입니다") and not printer.finish("다른 답") and not printer.finish("")
    assert output.getvalue() == f'버릴 글\n{DROPPED_NOTICE}\n\n답입니다\n'
    printer.stopped()
    assert output.getvalue().endswith(f'{STOPPED_NOTICE}\n')


class Terminal(io.StringIO):                                # 터미널인 척하는 출력
    def isatty(self):
        return True


# 답을 두 번에 나눠 내는 가짜 에이전트
class TwoStepAgent:
    def __init__(self, stops=False):
        self.stops = stops
        self.got_stream:list = []

    async def ask(self, question, stream=None):
        self.got_stream.append(stream is not None)
        if stream is not None:
            stream.show("답입")
            if self.stops:
                raise KeyboardInterrupt
            stream.show("답입니다")
        return AgentResult(answer="답입니다")


@pytest.mark.parametrize("output,as_json,enabled,streams", [
    (Terminal, False, True, True), (Terminal, False, False, False), (Terminal, True, True, False), (io.StringIO, False, True, False)])
def test_cli_streams_only_for_person(monkeypatch, output, as_json, enabled, streams):
    out = output()
    monkeypatch.setattr("sys.stdout", out)
    commands = cli.Commands(config={"agent": {"stream_answer": enabled}}, args=SimpleNamespace(json=as_json), notify=print, tracing_before=[])
    agent = TwoStepAgent()
    with commands.runner:
        result, printer = commands._ask_agent(agent, question="질문")
    cli._print_answer(result=result, as_json=as_json, printer=printer)
    assert agent.got_stream == [streams]
    if as_json:
        assert json.loads(out.getvalue())["answer"] == "답입니다"
    else:
        assert out.getvalue() == "답입니다\n"               # 두 번 찍히지 않음, 끈 때와 같은 글


def test_cli_stop_marks_unfinished_text(monkeypatch):
    out = Terminal()
    monkeypatch.setattr("sys.stdout", out)
    commands = cli.Commands(config={}, args=SimpleNamespace(json=False), notify=print, tracing_before=[])
    with pytest.raises(KeyboardInterrupt), commands.runner:
        commands._ask_agent(TwoStepAgent(stops=True), question="질문")
    assert STOPPED_NOTICE in out.getvalue()


def test_setting():
    assert stream_enabled({}) and not stream_enabled({"agent": {"stream_answer": False}})
    with pytest.raises(ConfigError):
        stream_enabled({"agent": {"stream_answer": "false"}})


#----------------------------------------------------------------------
# 5. 웹
#----------------------------------------------------------------------
async def test_web_sends_growing_answer(web_setup):
    hub = web_setup.hub(AIMessage(content=LONG), AIMessage(content="둘째 답"))
    hub.stream_answer = True
    tab = hub.new_tab()
    hub.start_ask(tab=tab, question="하나")
    events = await collect(tab, until="answer")
    grown = "".join(event["data"]["text"] for event in events if event["kind"] == "answer_delta")
    assert kinds(events).count("answer_delta") > 5 and grown == events[-1]["data"]["answer"]
    assert web_setup.recorder.rows[0][1].answer == grown    # 화면 = 기록
    # [bong][2027-01-01] 첫 글자 시간은 화면에만, 기록에는 안 남음 (FR-011)
    shown = events[-1]["data"]
    assert 0 <= shown["first_text_sec"] <= shown["elapsed_sec"] and shown["model"] == "" and shown["tokens_per_sec"] is None
    assert "first_text_sec" not in web_setup.recorder.rows[0][1].model_dump()
    # 이어 묻기 : 앞 질문이 모델에 함께 감
    hub.start_ask(tab=tab, question="둘")
    await collect(tab, until="answer")
    assert "하나" in str(web_setup.model.seen[-1]["messages"])
    # 끄면 끝난 답만
    hub.stream_answer = False
    hub.start_ask(tab=tab, question="셋")
    events = await collect(tab, until="answer")
    assert "answer_delta" not in kinds(events) and events[-1]["data"]["first_text_sec"] is None


async def test_web_new_chat_forgets_old_one(web_setup):
    hub = web_setup.hub(AIMessage(content="첫 답"), AIMessage(content="새 답"))
    async with RunningServer(hub) as server, httpx.AsyncClient(base_url=server.base, headers={"X-DA-Token": TOKEN}) as client:
        old = hub.new_tab()
        hub.start_ask(tab=old, question="비밀 질문")
        await collect(old, until="answer")
        assert (await client.delete(f'/api/sessions/{old.tab_id}')).status_code == 204
        assert (await client.delete(f'/api/sessions/{old.tab_id}')).status_code == 404
        assert old.tab_id not in hub.tabs
        state = await hub.agent.graph.aget_state({"configurable": {"thread_id": old.agent_session_id}})
        assert state.values == {}                           # 메모리에도 남지 않음
        new = hub.new_tab()
        hub.start_ask(tab=new, question="새 질문")
        await collect(new, until="answer")
        assert "비밀 질문" not in str(web_setup.model.seen[-1]["messages"])


async def test_web_drop_stops_running_question(web_setup):
    hub = web_setup.hub()
    tab = hub.new_tab()

    class Slow:
        async def ask(self, question, session_id=""):
            await asyncio.sleep(30)
    hub.agent = Slow()
    hub.start_ask(tab=tab, question="오래")
    await asyncio.sleep(0.05)
    await asyncio.wait_for(hub.drop_tab(tab), timeout=2)
    assert not tab.is_busy() and hub.tabs == {}
