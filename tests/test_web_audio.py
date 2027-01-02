#----------------------------------------------------------------------
# 웹에서 만든 음성 듣기 시험 (DA-049 US4) — 이 대화에서 만든 음성만 들리는지 (FR-019)
# - 모델 · 만드는 프로그램은 가짜 (test_audio_tool.py 의 것)
#----------------------------------------------------------------------
import os
import sys

import pytest

from langchain_core.messages import AIMessage

from da_agent import DocAgent
from da_agent.attachment import make_attachment
from da_app.audio_desk import AppAudioDesk
from da_app.registry import LoadedBlock
from da_app.web import SavedFiles
from da_core import BlockContext
from da_tool_audio import AudioToolBlock
from fakes import call, scripted
from test_audio_tool import FFMPEG, SETTINGS, pytestmark, studio          # noqa: F401 (studio 는 시험 준비)
from test_mask_approve import FakeChecker
from test_web import TOKEN, RunningServer, _static_texts, collect, setup        # noqa: F401
from test_web_pictures import approve_and_wait, client_of


def audio_hub(setup, studio, *script, grade_checker=None):
    folder = f'{setup.root}/음성'
    hub = setup.hub()
    block = AudioToolBlock()
    settings = {"output_dir": folder, "python": sys.executable, "model_path": "/모델", "ffmpeg": FFMPEG, "voice_female": "sohee", "voice_male": "aiden",
                "max_chars": 12000, "min_free_gb": 14, "timeout_sec": 15, "spoken_notice": False}
    tools = block.build_tools(BlockContext(settings=settings, ports={"audio_desk": AppAudioDesk()}, groups=["all"], notify=setup.notify))
    block.speaker = studio.speaker()
    hub.model = scripted(*script)
    hub.agent = DocAgent(model=hub.model, blocks=[LoadedBlock(info=block.info(), block=block, tools=tools)], settings=SETTINGS, notify=setup.notify, approver=hub.approve, grade_checker=grade_checker)
    opened:list = []
    hub.saved_files = SavedFiles(opener=opened.append)
    return hub, opened, folder


async def test_audio_is_heard_only_in_its_chat(setup, studio):
    hub, opened, folder = audio_hub(setup, studio, call("create_audio", file_name="안내", script="안녕하세요. 안내입니다."), AIMessage(content="저장했습니다"))
    async with RunningServer(hub) as running, client_of(running) as client:
        tab, other = hub.new_tab(), hub.new_tab()
        hub.start_ask(tab=tab, question="음성으로 만들어줘")
        asked, data = await approve_and_wait(hub, tab)
        assert "읽을 글" in asked["reason"]
        assert data["saved_files"] == [{"number": 1, "name": "안내_AI음성.m4a", "folder": folder, "audio_sec": 1.0}]
        base = f'/api/sessions/{tab.tab_id}/files'
        heard = await client.get(f'{base}/1/audio')
        with open(f'{folder}/안내_AI음성.m4a', "rb") as f:
            assert heard.status_code == 200 and heard.headers["content-type"] == "audio/mp4" and heard.content == f.read()
        assert "media-src blob:;" in heard.headers["content-security-policy"]          # 없으면 브라우저가 소리를 막음 (실제로 그랬음)
        assert (await client.post(f'{base}/1/audio-folder')).status_code == 204 and opened == [folder]
        tab.saved.append({key: value for key, value in tab.saved[0].items() if key != "audio"})      # 음성이 아닌 파일
        for path in [f'/api/sessions/{other.tab_id}/files/1', f'{base}/0', f'{base}/2', f'{base}/9']:
            assert (await client.get(f'{path}/audio')).status_code == 404 and (await client.post(f'{path}/audio-folder')).status_code == 404
        assert (await client.get(f'{base}/1/audio', headers={"X-DA-Token": "no"})).status_code == 403
        # 바뀌었거나 지운 파일
        path = f'{folder}/안내_AI음성.m4a'
        with open(path, "ab") as f:
            f.write(b"x")
        assert "바뀐 파일" in (await client.get(f'{base}/1/audio')).json()["error"]
        os.remove(path)
        assert "없습니다" in (await client.get(f'{base}/1/audio')).json()["error"]


# [bong][2027-01-02] 읽을 글의 개인정보를 보이고, 가린 글로 만듦 => 자료 번호만 받은 때(전체 읽기)도 (DA-048 FR-011)
@pytest.mark.parametrize("is_source", [True, False])
async def test_private_values_are_shown_and_masked(setup, studio, is_source):
    attachment = make_attachment(name="회의.txt", text="# 회의\n담당자: 홍길동 010-1234-5678. 홍길동 과장이 안내합니다.")
    args = {"source": attachment.file_id} if is_source else {"script": "담당자: 홍길동 010-1234-5678. 홍길동 과장이 안내합니다."}
    hub, _, folder = audio_hub(setup, studio, call("create_audio", file_name="회의", **args), AIMessage(content="저장했습니다"), grade_checker=FakeChecker("S", "S"))
    tab = hub.new_tab()
    hub.start_ask(tab=tab, question="음성으로 만들어줘", files=[attachment])
    card = (await collect(tab, until="approval"))[-1]["data"]
    assert [(row["type"], row["values"]) for row in card["mask"]["types"]] == [("phone", [{"value": "010-1234-5678", "count": 1}]), ("person", [{"value": "홍길동", "count": 2}])]
    made, _ = await hub.make_masked(approval_id=card["id"], types=None)
    assert made["review_arg"] == "script" and "홍○○" in made["args"]["script"] and "홍길동" not in str(made["args"]) and not made["args"].get("source")
    hub.decide(approval_id=card["id"], decision="approve_masked", mask_id=made["id"])
    await collect(tab, until="answer")
    spoken = " ".join(studio.seen()[0]["request"]["pieces"].values())
    assert "홍 모 과장이" in spoken and "가린 번호" in spoken and "길동" not in spoken and len(os.listdir(folder)) == 1


def test_screen_code_is_connected():
    texts = _static_texts()
    # [bong][2027-01-02] 가린 글은 도구마다 다른 칸(문서 content · 음성 script)에서 읽고, 가린 글로 승인하면 찾은 원래 값도 지움 (DA-048 FR-011)
    mask = texts["mask_card.js"]
    assert "masked.args[masked.review_arg]" in mask and "masked.args.content" not in mask
    assert all(name in mask.split("function closeMaskPanel")[1] for name in [".original-text", ".mask-found", ".approval-reason", ".mask-types"])
    assert texts["index.html"].index("/audio.js") < texts["index.html"].index("/app.js")
    assert "showMadeAudio(container, file)" in texts["doc_preview.js"] and "dropMadeAudios()" in texts["app.js"]
    for dangerous in ["innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval(", "DOMParser"]:
        assert dangerous not in texts["audio.js"]
