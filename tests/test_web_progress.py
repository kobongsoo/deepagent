#----------------------------------------------------------------------
# 웹 화면의 진행 줄 시험 (DA-010 FR-027) — 가짜 모델로, 모델 서버 · DB 없이
# - 모델이 도구에 넘길 글을 쓰는 동안 글자 수가 화면까지 가는지 (글 내용은 가지 않음)
# - 화면 파일 : 도구마다 쉬운 말이 있는지, 시간 없이 '…중' 만 적는 자리가 다시 생기지 않았는지
# - 1초마다 바뀌는 모습은 브라우저로 따로 확인함 (이 시험은 자바스크립트를 돌리지 않음)
#----------------------------------------------------------------------
import glob
import os
import re

from langchain_core.messages import AIMessage, AIMessageChunk, HumanMessage
from langchain_core.outputs import ChatGenerationChunk

import fakes
from da_agent import AnswerStream
from da_agent.chat_model import CuttableChatOpenAI
from da_app.web import STATIC_DIR
from fakes import call
from test_web import collect
from test_web import setup as web_setup                     # noqa: F401

PACKAGES = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "packages")


def _script(name:str)->str:
    with open(os.path.join(STATIC_DIR, name), encoding="utf-8") as f:
        return f.read()


#----------------------------------------------------------------------
# 1. 쓰고 있는 글자 수
#----------------------------------------------------------------------
async def test_model_counts_written_arguments(monkeypatch):
    def piece(name, args, index=0):
        return AIMessageChunk(content="", tool_call_chunks=[{"name": name, "args": args, "id": "c" if name else None, "index": index}])

    async def stream(self, messages, stop=None, **kwargs):
        assert "on_call" not in kwargs                      # 서버로 보내는 값에 섞이지 않음
        for message in [AIMessageChunk(content="저장합니다"), piece("create_document", '{"a": "'), piece(None, "가나다"), piece(None, '"}'),
                        piece("search_docs", "{}", 1), AIMessageChunk(content="")]:
            yield ChatGenerationChunk(message=message)
        yield ChatGenerationChunk(message=AIMessageChunk(content=""), generation_info={"finish_reason": "tool_calls"})
    monkeypatch.setattr(CuttableChatOpenAI, "_astream", stream)
    seen:list = []
    model = CuttableChatOpenAI(base_url="http://fake/v1", model="m", api_key="x")
    message = await model.ainvoke([HumanMessage(content="질문")], on_call=lambda name, chars: seen.append((name, chars)))
    assert seen == [("create_document", 7), ("create_document", 10), ("create_document", 12), ("search_docs", 2)]      # 도구가 바뀌면 다시 셈
    assert [tool_call["args"] for tool_call in message.tool_calls] == [{"a": "가나다"}, {}]       # 조각으로 받아도 인자는 온전함
    assert message.response_metadata["finish_reason"] == "tool_calls"


def test_stream_tells_twice_a_second(monkeypatch):
    clock = [100.0]
    monkeypatch.setattr("da_agent.answer_stream.time.monotonic", lambda: clock[0])
    seen:list = []
    stream = AnswerStream(emit=lambda kind, text: None, on_work=lambda name, chars: seen.append((name, chars)))
    for chars in range(1, 11):                              # 0.1초마다 1초 동안
        stream.work("create_document", chars)
        clock[0] += 0.1
    stream.work("search_docs", 1)                           # 다른 도구로 바뀌면 바로
    assert len(seen) == 3 and seen[0] == ("create_document", 1) and seen[-1] == ("search_docs", 1)


async def test_writing_event_reaches_screen_without_text(web_setup, monkeypatch):        # noqa: F811
    original = fakes.ScriptedModel._agenerate

    async def generate(self, messages, stop=None, run_manager=None, on_text=None, on_call=None, **kwargs):
        reply = await original(self, messages, stop=stop, run_manager=run_manager, **kwargs)
        for tool_call in reply.generations[0].message.tool_calls:
            on_call(tool_call["name"], 820)                 # None 이면 여기서 죽음 => 이어지지 않은 것
        return reply
    monkeypatch.setattr(fakes.ScriptedModel, "_agenerate", generate)
    script = [call("search_docs", query="비밀말"), AIMessage(content="찾지 못했습니다")]
    hub = web_setup.hub(*script)
    hub.stream_answer = True
    tab = hub.new_tab()
    hub.start_ask(tab=tab, question="숙박비?")
    events = await collect(tab, until="answer")
    writing = [event["data"] for event in events if event["kind"] == "writing"]
    assert writing == [{"tool": "search_docs", "chars": 820}]           # 이름과 글자 수만
    names = [event["kind"] for event in events]
    assert names.index("writing") < names.index("tool_start")


#----------------------------------------------------------------------
# 2. 화면 파일
#----------------------------------------------------------------------
# 도구가 늘면 '무엇을 하는 중' 말도 더해야 함
def test_every_tool_has_plain_words():
    words = set(re.findall(r"(\w+): \"", _script("progress.js").split("const TOOL_WORK = {")[1].split("};")[0]))
    names:set = set()
    for path in glob.glob(f'{PACKAGES}/da_tool_*/da_tool_*/*.py'):
        with open(path, encoding="utf-8") as f:
            names.update(re.findall(r'ToolSpec\(\s*name="(\w+)"', f.read()))
    assert len(names) > 10 and names - {"echo"} <= words, names - words


# 화면을 만드는 어떤 파일도 시간 없이 '…중…' 만 적지 않음 (마이크 허락을 기다리는 말 · 음성 듣기는 따로 시간을 보임)
def test_no_waiting_text_without_time():
    for path in glob.glob(f'{STATIC_DIR}/*.js'):
        name = os.path.basename(path)
        lines = [line for line in _script(name).splitlines() if not line.strip().startswith("//")]
        waiting = [line.strip() for line in lines if re.search(r"중…[\"']", line) and "마이크" not in line]
        assert waiting == [], (name, waiting)


def test_progress_line_loads_first_and_stops():
    page = _script("index.html")
    assert page.index("/static/progress.js") < page.index("/static/run_template.js")
    app = _script("app.js")
    for event in ["answer", "failed", "stopped", "form_done"]:          # 끝나는 길은 모두 finishTurn 을 지나며, 거기서 멈춤
        assert re.search(rf'on\("{event}"[\s\S]{{0,700}}?finishTurn', app), event
    finish = app.split("function finishTurn() {")[1][:120]
    assert "work.stop()" in finish
    assert "isConnected" in _script("progress.js")           # 결과로 바뀐 자리의 시계가 남아 돌지 않음


# [bong][2027-01-02] 녹음을 글로 바꾸는 줄에 퍼센트와 막대 (DA-047 FR-004) => 실제 모양은 브라우저로 확인함
def test_recording_line_has_bar():
    progress = _script("progress.js")
    assert 'make("progress", "work-bar")' in progress and "Math.min(99" in progress        # 마무리가 남았는데 100% 로 보이지 않게
    assert "showRecordingWork(attachHint, listening)" in _script("attach.js")
    watching = _script("recording.js").split("async function watchRecording")[1]
    assert watching.index("one.doneSec = data.done_sec") < watching.index("drawRecordingWork(one)")
