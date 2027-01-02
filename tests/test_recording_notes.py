#----------------------------------------------------------------------
# 긴 녹음을 끝까지 읽어 메모로 (DA-047 US2) — 구간 나누기 · 들은 말 확인 · 못 읽은 시간대 · 자리에 맞추기
#----------------------------------------------------------------------
import asyncio

import httpx
import pytest
from langchain_core.messages import AIMessage

from da_adapters import LlmNoteReader, parse_rows
from da_agent.attachment import ATTACHED_TEXT, attachment_message, make_attachment, pick_all_hits
from da_app.recording_setup import NoteDesk
from da_core import PortError
from da_recording import Line, NoteMaker, Transcript, clock_text, make_sheet, read_transcript, split_parts, write_numbers
from da_recording.notes import Note, NotePart
from fakes import call
from test_rag_answer import _indexed, setup      # noqa: F401  (setup 은 시험 도구)


def script(count:int=40)->Transcript:
    return Transcript(lines=[Line(start_ms=number * 10_000, text=f'{number}번 안건은 하기로 했습니다') for number in range(count)], duration_ms=count * 10_000)


def row(quote:str, kind:str="결정", **changes)->dict:
    return {"kind": kind, "text": f'{quote} 정리', "who": "", "due": "", "quote": quote, **changes}


# 구간의 줄마다 메모 하나. fails = {읽은 차례: 예외}
class Reader:
    def __init__(self, fails=(), make=None):
        self.texts:list = []
        self.fails = fails
        self.make = make

    async def read(self, text, timeout_sec):
        self.texts.append(text)
        await asyncio.sleep(0)
        if any(word in text for word in self.fails):
            raise PortError("recording", "모델 서버 응답 500")
        return self.make(text) if self.make else [row(line) for line in text.split("\n")]


def test_read_transcript():
    found = read_transcript("회의 제목\n[00:00] 시작합니다\n[00:05] 네\n이어지는 말\n(01:10) 다음\n1:03:10 - 끝으로\n1:03:20 마칩니다")
    assert [(line.start_ms, line.text) for line in found.lines][1:4] == [(5000, "네 이어지는 말"), (70000, "다음"), (3790000, "끝으로")]
    assert clock_text(3790000) == "1:03:10" and read_transcript(found.to_text()).lines[3].text == "끝으로"
    assert read_transcript("그냥 글입니다\n09:00 출근") is None
    assert read_transcript("\n".join(["09:00 조회", "18:00 퇴근"] * 5)) is None            # 시각이 거꾸로 가는 표


def test_split_keeps_every_line():
    lines = script(50).lines
    parts = split_parts(lines=lines, part_chars=100)
    assert parts[0][0] == 0 and parts[-1][1] == 50 and all(a[1] == b[0] for a, b in zip(parts, parts[1:])) and len(parts) > 5
    assert split_parts(lines=[Line(0, "가" * 500)], part_chars=100) == [(0, 1)] and split_parts(lines=[], part_chars=100) == []


async def test_reads_all_parts_and_reuses():
    transcript, reader, notices = script(), Reader(), []
    maker = NoteMaker(reader=reader, part_chars=100)
    parts = await maker.read_all(transcript=transcript, notify=notices.append)
    sheet = make_sheet(parts=parts, room_chars=100_000)
    assert all(f'{number}번 안건' in sheet.text for number in range(40)) and sheet.missed == "" and not sheet.is_cut
    assert sheet.text.count("- (") == 40                            # 겹쳐 읽은 줄은 하나로
    assert notices[-1] == f'[녹음] 받아쓴 글을 끝까지 읽는 중… ({len(parts)} / {len(parts)})'
    asked = len(reader.texts)
    await maker.read_all(transcript=transcript, notify=notices.append)
    assert len(reader.texts) == asked                               # 이어서 부탁하면 다시 읽지 않음


async def test_made_up_rows_are_dropped():
    lines = [Line(0, "일단 백업 장비는 교체를"), Line(7000, "하기로 했고 서지안 대리가 맡아 주세요")]
    rows = [row("교체를 하기로 했고", who="서지안 대리"), row("교체를 하기로 했고", kind="할 일", who="김철수", due="2월 3일"),
            row("예산은 천만 원으로"), row("교체를 하기로 했고", kind="소감"), row("네"), {"kind": "결정"}, "글자"]
    maker = NoteMaker(reader=Reader(make=lambda text: rows))
    parts = await maker.read_all(transcript=Transcript(lines=lines, duration_ms=9000), notify=lambda text: None)
    assert [(note.kind, note.who, note.start_ms) for note in parts[0].notes] == [("결정", "서지안 대리", 0), ("할 일", "", 0)]


async def test_failed_part_is_told():
    transcript = script()
    maker = NoteMaker(reader=Reader(fails=["39번"]), part_chars=100)
    parts = await maker.read_all(transcript=transcript, notify=lambda text: None)
    sheet = make_sheet(parts=parts, room_chars=100_000)
    assert sheet.missed.endswith(" ~ 06:40") and "39번" not in sheet.text
    assert sum("39번" in text for text in maker.reader.texts) == 2      # 한 번 더 해 봄
    maker.reader.fails = ()                                             # 다음에는 못 읽은 곳만
    maker.reader.texts.clear()
    parts = await maker.read_all(transcript=transcript, notify=lambda text: None)
    assert len(maker.reader.texts) == 1 and make_sheet(parts=parts, room_chars=100_000).missed == ""


async def test_mostly_failed_and_time_limit():
    with pytest.raises(PortError, match="절반 넘게"):
        await NoteMaker(reader=Reader(fails=["안건"]), part_chars=100).read_all(transcript=script(), notify=lambda text: None)
    with pytest.raises(PortError, match="상한"):
        await NoteMaker(reader=Reader(), part_chars=100, timeout_sec=0).read_all(transcript=script(), notify=lambda text: None)


async def test_stop_stops_all():
    started, ended = [], []

    class Slow:
        async def read(self, text, timeout_sec):
            started.append(text)
            try:
                await asyncio.sleep(60)
            finally:
                ended.append(text)

    task = asyncio.create_task(NoteMaker(reader=Slow(), slots=asyncio.Semaphore(2), part_chars=100).read_all(transcript=script(), notify=lambda text: None))
    await asyncio.sleep(0.05)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert len(started) == 2 == len(ended)


def note(kind:str, number:int)->Note:
    return Note(kind=kind, text=f'{kind} {number}번 내용', who="", due="", start_ms=number * 1000, quote=f'{number}번에 대해 들은 말입니다')


def test_sheet_drops_talk_first():
    notes = [note(kind, number) for number in range(30) for kind in ["결정", "논의", "할 일"]]
    full = make_sheet(parts=[NotePart(0, 30000, notes)], room_chars=100_000)
    assert full.text.index("## 결정") < full.text.index("## 할 일") < full.text.index("## 논의") and "담당: 말하지 않음" in full.text
    small = make_sheet(parts=[NotePart(0, 30000, notes)], room_chars=len(full.text) - 2600)
    talks = [number for number in range(30) if f'논의 {number}번' in small.text]
    assert small.is_cut and 0 < len(talks) < 30 and talks[-1] - talks[0] > 15          # 회의 전체에서 고르게 남음
    assert all(f'{kind} {number}번' in small.text for kind in ["결정", "할 일"] for number in range(30))
    with pytest.raises(PortError, match="나눠"):
        make_sheet(parts=[NotePart(0, 1, [note("결정", number) for number in range(900)])], room_chars=8000)


def test_parse_rows():
    text = '<think>{"a": 1}</think>```\n{"kind": "결정", "text": "가"}\n글\n{"kind": "숫자", "text": "나"}\n{"kind": "결정", "te'
    assert [found["text"] for found in parse_rows(text)] == ["가", "나"]


async def test_note_reader():
    async def ask(content, status=200):
        transport = httpx.MockTransport(lambda request: httpx.Response(status, json={"choices": [{"message": {"content": content}}]}))
        return await LlmNoteReader(base_url="http://127.0.0.1:1/v1", model="m", transport=transport).read(text="말", timeout_sec=5)
    assert await ask('{"kind": "결정"}') == [{"kind": "결정"}] and await ask("없음") == []
    for content, status in [("잘 모르겠습니다", 200), ("", 500)]:
        with pytest.raises(PortError):
            await ask(content, status)


#----------------------------------------------------------------------
# 붙인 파일에 메모 붙이기
#----------------------------------------------------------------------
def recorded(count:int=400, name:str="회의.m4a"):
    transcript = script(count)
    attachment = make_attachment(name=name, text=transcript.to_text())
    attachment.recording = transcript
    return attachment


async def test_notes_only_when_needed():
    desk = NoteDesk(maker=NoteMaker(reader=Reader(make=lambda text: [row(text.split("\n")[0])]), part_chars=2000))
    long, short, plain = recorded(), recorded(20), make_attachment(name="긴글.pdf", text=script(400).to_text())

    async def prepare(files, question, has_recipe=False):
        return await desk.prepare(files=files, question=question, has_recipe=has_recipe, notify=lambda text: None)
    for question, has_recipe in [("회의록 만들어줘", False), ("전체 요약", False), ("", True)]:
        assert len((await prepare([long], question, has_recipe))[0].notes) > 0
    assert (await prepare([long], "예산이 얼마라고 했어?"))[0] is long and long.notes == []      # 한 가지를 물으면 지금처럼 가까운 부분
    assert await prepare([short, plain], "회의록 만들어줘") == [short, plain]                      # 짧은 녹음과 보통 문서는 그대로


async def test_agent_gets_notes_and_tells_gap(setup):
    await _indexed(setup)
    desk = NoteDesk(maker=NoteMaker(reader=Reader(fails=["399번"], make=lambda text: [row(line) for line in text.split("\n")[3:6]]), part_chars=2000))
    files = await desk.prepare(files=[recorded()], question="회의록 만들어줘", has_recipe=True, notify=lambda text: None)
    agent = setup.agent(call("search_docs", query="회의"), AIMessage(content="만들었습니다"), rag_answer=True)
    result = await agent.ask("회의록 만들어줘", attachments=files)
    first = "\n".join(str(message.content) for message in setup.model.seen[0]["messages"])
    assert "처음부터 끝까지 읽고" in first and "## 결정" in first and "가까운 부분만" not in first
    assert result.answer.startswith("만들었습니다") and "[알림] '회의.m4a' 의 " in result.answer and "읽지 못해" in result.answer


# 녹음이 아니면 모델에 가는 글이 전과 한 글자도 다르지 않음 (SC-006)
def test_plain_file_message_is_same():
    plain = make_attachment(name="짧은글.txt", text="숙박비는 12만원")
    hits = pick_all_hits(attachments=[plain], question="숙박비")[0]
    message = attachment_message(attachment=plain, hits=hits)
    assert message.content == ATTACHED_TEXT.format(name="짧은글.txt", file_id=plain.file_id, how=message.content.split("\n")[2], note="", text="숙박비는 12만원")


# 말로 읽은 수 => 모델이 바꾸면 틀리므로 프로그램이 바꿈
def test_write_numbers():
    for said, written in [
            ("예산은 사천이백만 원으로", "예산은 4,200만 원으로"), ("이월 십이일까지", "2월 12일까지"), ("이월 이십일까지", "2월 20일까지"), ("이월 이십일일까지", "2월 21일까지"),
            ("이월 일일은", "2월 1일은"), ("유월 십일까지", "6월 10일까지"), ("시월 삼십일까지", "10월 30일까지"), ("십일월 이십일에", "11월 20일에"), ("십이월 삼십일일", "12월 31일"),
            ("이백십오 켤레입니다", "215 켤레입니다"), ("칠억 사천만 원", "7억 4,000만 원"), ("삼억 이천만 원이고", "3억 2,000만 원이고"), ("백구십만 원", "190만 원"), ("육천오백 원에서 칠천 원으로", "6,500 원에서 7,000 원으로"),
            ("구십오 퍼센트", "95 퍼센트"), ("팔십칠 건", "87 건"), ("구월 사일 금요일", "9월 4일 금요일"), ("이십이일로 확정", "22일로 확정"), ("만 오천 원", "1만 5,000 원"), ("백사십 명", "140 명")]:
        assert write_numbers(said) == written, said
    # 수가 아니거나 헷갈리는 말은 그대로
    for same in ["누리마루 사업 이월 점검 회의", "이삼 명", "이 건은", "일이 많아서", "사원 명단", "제일 중요한 일이", "이사 대상", "4200만원", "오늘 일일 보고", "구이 세트", "만일 그렇다면", "천천히 하시죠", "일주일 안에", "이번 주", "사십시오", "오이 개수", "백 대리", "이월 이사회", "삼일절"]:
        assert write_numbers(same) == same, same


# 다른 앱의 녹취록 꼴
def test_read_other_transcripts():
    clova = "\ufeff12_10_회의\n2026.12.10 목 오후 3:53 ・ 35분 9초\n\n\n" + "".join(f'참석자 {number % 3 + 1} {number // 6:02d}:{number % 6 * 10:02d}\n첫 마디 {number}\n둘째 마디\n\n' for number in range(20))
    found = read_transcript(clova)
    assert len(found.lines) == 40 and found.lines[2].start_ms == 10_000 and found.lines[2].text == "첫 마디 1" and "참석자" not in found.to_text()
    zoom = "\n\n".join(f'[00:{number:02d}:09] uEngine\n이야기 {number}' for number in range(8))
    assert read_transcript(zoom).lines[1].start_ms == 69_000
    assert read_transcript("일정\n조회 09:00\n점심 12:00\n회의 14:00\n정리 17:00\n퇴근 18:00\n저녁 19:00") is None
    captions = "\n\n".join(f'13:{number:02d}:40 --> 13:{number:02d}:42\n홍길동: 이야기 {number}' for number in range(8))
    assert read_transcript(captions).lines[1].text == "홍길동: 이야기 1"


# 한 회의를 끊어 녹음한 여러 파일 => 진행은 하나로 이어 세고, 메모 자리는 길이대로
async def test_many_recordings_share_room():
    def make(text):
        return [row(line, kind="논의") for line in text.split("\n")]
    desk = NoteDesk(maker=NoteMaker(reader=Reader(make=make), part_chars=2000))
    files, notices = [recorded(200, name="1부.m4a"), recorded(600, name="2부.m4a")], []
    prepared = await desk.prepare(files=files, question="회의록 만들어줘", has_recipe=True, notify=notices.append)
    sizes = [file.used_chars() for file in prepared]
    assert sizes[1] > sizes[0] * 2 and sum(sizes) <= 24_000
    counts = [text.split("(")[1] for text in notices if "끝까지 읽는 중" in text]
    total = counts[0].split("/ ")[1]
    assert all(text.endswith(total) for text in counts) and counts[-1] == f'{total[:-1]} / {total}'


# 메모로 문서를 쓸 때만 한 번에 쓰는 상한이 늘어남 (실제 2시간 32분 회의의 회의록이 2,000토큰에서 끊겼음)
async def test_notes_raise_token_limit(setup):
    await _indexed(setup)
    desk = NoteDesk(maker=NoteMaker(reader=Reader(make=lambda text: [row(text.split("\n")[0])]), part_chars=2000))
    limits:list = []
    for files in [await desk.prepare(files=[recorded()], question="회의록 만들어줘", has_recipe=True, notify=lambda text: None), [recorded(20)]]:
        agent = setup.agent(AIMessage(content="만들었습니다"), rag_answer=True)
        real = setup.model._agenerate

        async def spy(messages, *args, _real=real, **kwargs):
            limits.append((kwargs.get("extra_body") or {}).get("max_tokens"))
            return await _real(messages, *args, **{key: value for key, value in kwargs.items() if key != "extra_body"})
        object.__setattr__(setup.model, "_agenerate", spy)
        await agent.ask("회의록 만들어줘", attachments=files)
    assert 6000 in limits and limits[-1] is None


# 짧은 녹음도 회사 문서를 쓸데없이 찾지 않게 하고 시간 상한을 늘림. 보통 파일은 그대로
def test_short_recording_guide_and_budget(setup):
    from types import SimpleNamespace
    short, plain = recorded(20), make_attachment(name="견적서.txt", text="합계 100원")
    assert "문서를 만들 때 회의 내용은 이 글로만" in attachment_message(attachment=short, hits=[]).content
    assert "색인된 회사 문서를 함께 본다" in attachment_message(attachment=plain, hits=[]).content
    agent = setup.agent(AIMessage(content="답"))
    assert agent._budget_sec(SimpleNamespace(attachments=[short])) == 2 * agent._budget_sec(SimpleNamespace(attachments=[plain]))


# 양식 글의 맨 앞 제목 한 줄은 빼고 채움. 그 밖의 글은 지금처럼 돌려보냄
def test_form_ignores_leading_title():
    from da_tool_document.office_parts import ContentError
    from da_tool_document.template_store import split_fields
    assert split_fields("# 영업 회의록\n\n## 안건\n실적", ["안건"]) == {"안건": "실적"}
    for text in ("# 제목\n# 또 제목\n## 안건\n실적", "인사말\n## 안건\n실적"):
        with pytest.raises(ContentError):
            split_fields(text, ["안건"])
