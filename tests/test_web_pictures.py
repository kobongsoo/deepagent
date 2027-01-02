#----------------------------------------------------------------------
# 웹에서 만든 그림 보기 시험 (DA-045 US3) — 그림 보기 · 다시 그리기 · 폴더 열기
# - 이 대화에서 만든 그림만 열리고, 화면이 경로를 보낼 길이 없는지 (FR-016)
# - 모델 · 그리는 프로그램은 가짜 (test_image_tool.py 의 것)
#----------------------------------------------------------------------
import os
import sys

import httpx
import pytest
from langchain_core.messages import AIMessage

from da_agent import DocAgent
from da_app.image_desk import AppImageDesk
from da_app.registry import LoadedBlock
from da_app.web import SavedFiles, redraw_question
from da_core import BlockContext
from da_tool_image import ImageToolBlock
from fakes import call, scripted
from test_image_tool import GOOD, SETTINGS, studio          # noqa: F401 (studio 는 시험 준비)
from test_web import TOKEN, RunningServer, _static_texts, collect, setup        # noqa: F401

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="그림 만들기는 맥에서만 켜짐")


# 그림 도구만 있는 웹 화면 -out: (hub, opened = 열어 본 폴더들, folder = 그림 폴더)
def picture_hub(setup, studio, *script):
    folder = f'{setup.root}/그림'
    hub = setup.hub()
    block = ImageToolBlock()
    settings = {"output_dir": folder, "max_images": 3, "python": sys.executable, "model_path": "/모델", "steps": 4, "min_free_gb": 10, "timeout_sec": 15, "visible_mark": True}
    tools = block.build_tools(BlockContext(settings=settings, ports={"image_desk": AppImageDesk()}, groups=["all"], notify=setup.notify))
    block.painter = studio.painter()
    hub.model = scripted(*script)
    hub.agent = DocAgent(model=hub.model, blocks=[LoadedBlock(info=block.info(), block=block, tools=tools)], settings=SETTINGS, notify=setup.notify, approver=hub.approve)
    opened:list = []
    hub.saved_files = SavedFiles(opener=opened.append)
    return hub, opened, folder


# 승인 카드가 오면 누르고 답까지 기다림 -out: (승인 요청, 답)
async def approve_and_wait(hub, tab)->tuple:
    asked = (await collect(tab, until="approval"))[-1]["data"]
    hub.decide(approval_id=asked["id"], decision="approve")
    return asked, (await collect(tab, until="answer"))[-1]["data"]


def client_of(running):
    return httpx.AsyncClient(base_url=running.base, headers={"X-DA-Token": TOKEN})


async def test_picture_is_shown_only_in_its_chat(setup, studio):
    hub, opened, folder = picture_hub(setup, studio, call("create_image", **GOOD), AIMessage(content="저장했습니다"))
    async with RunningServer(hub) as running, client_of(running) as client:
        tab, other = hub.new_tab(), hub.new_tab()
        hub.start_ask(tab=tab, question="보안 교육 표지 그림 그려줘")
        _, data = await approve_and_wait(hub, tab)
        assert data["saved_files"] == [{"number": 1, "name": "보안교육_표지_AI생성.png", "folder": folder, "is_picture": True}]
        base = f'/api/sessions/{tab.tab_id}/files'
        shown = await client.get(f'{base}/1/picture')
        with open(f'{folder}/보안교육_표지_AI생성.png', "rb") as f:
            assert shown.status_code == 200 and shown.headers["content-type"] == "image/png" and shown.content == f.read()
        assert (await client.post(f'{base}/1/folder')).status_code == 204 and opened == [folder]
        # 이 대화에서 저장했어도 그림이 아닌 파일(문서)은 그림 길로 열리지 않음
        tab.saved.append({key: value for key, value in tab.saved[0].items() if key != "picture"})
        # 다른 대화 · 없는 번호 · 경로 · 토큰 없음
        for path in [f'/api/sessions/{other.tab_id}/files/1', f'{base}/0', f'{base}/2', f'{base}/3']:
            assert (await client.get(f'{path}/picture')).status_code == 404
            assert (await client.post(f'{path}/folder')).status_code == 404 and (await client.post(f'{path}/again')).status_code == 404
        assert (await client.get(f'{base}/..%2F..%2Fetc%2Fpasswd/picture')).status_code == 404
        assert (await client.get(f'{base}/1/picture', headers={"X-DA-Token": "no"})).status_code == 403
        assert (await client.post(f'{base}/1/open')).status_code == 409          # 문서를 여는 길로는 열리지 않음
        assert opened == [folder] and "saved_files" not in setup.recorder.rows[0][1].model_dump_json()


async def test_changed_or_deleted_picture(setup, studio):
    hub, opened, folder = picture_hub(setup, studio, call("create_image", **GOOD), AIMessage(content="저장했습니다"))
    async with RunningServer(hub) as running, client_of(running) as client:
        tab = hub.new_tab()
        hub.start_ask(tab=tab, question="그림 그려줘")
        await approve_and_wait(hub, tab)
        path, address = f'{folder}/보안교육_표지_AI생성.png', f'/api/sessions/{tab.tab_id}/files/1'
        secret = f'{setup.root}/규정/출장비.md'
        # 내용 · 시각이 똑같아도 다른 곳을 가리키는 링크면 열지 않음
        os.rename(path, f'{setup.root}/옮긴그림.png')
        os.symlink(f'{setup.root}/옮긴그림.png', path)
        assert "바뀐 파일" in (await client.get(f'{address}/picture')).json().get("error", "")
        os.remove(path)
        os.rename(f'{setup.root}/옮긴그림.png', path)
        assert (await client.get(f'{address}/picture')).status_code == 200
        with open(path, "ab") as f:
            f.write(b"x")
        assert "바뀐 파일" in (await client.get(f'{address}/picture')).json()["error"]
        os.remove(path)
        response = await client.get(f'{address}/picture')
        assert response.status_code == 409 and "그림 파일이 없습니다" in response.json()["error"]
        os.symlink(secret, path)
        assert (await client.get(f'{address}/picture')).status_code == 409
        os.remove(path)
        os.rmdir(folder)
        assert (await client.post(f'{address}/folder')).status_code == 409 and opened == []


# 같은 설명으로 다시 승인을 묻고 새 파일로. 설명은 화면 · 기록에 남지 않음
async def test_draw_again(setup, studio):
    again = {**GOOD, "file_name": "보안교육_표지_2", "shape": "가로"}
    hub, _, folder = picture_hub(setup, studio, call("create_image", **GOOD), AIMessage(content="저장했습니다"), call("create_image", **again), AIMessage(content="다시 저장했습니다"))
    async with RunningServer(hub) as running, client_of(running) as client:
        tab = hub.new_tab()
        hub.start_ask(tab=tab, question="그림 그려줘")
        await approve_and_wait(hub, tab)
        response = await client.post(f'/api/sessions/{tab.tab_id}/files/1/again')
        assert response.status_code == 202 and response.json()["question"] == "보안교육_표지_AI생성.png 그림을 같은 설명으로 다시 그려 줘"
        busy = await client.post(f'/api/sessions/{tab.tab_id}/files/1/again')
        assert busy.status_code == 409 and "답하는 중" in busy.json()["error"]
        asked, data = await approve_and_wait(hub, tab)
        assert asked["args"]["description"] == GOOD["description"] and asked["args"]["prompt_en"] == GOOD["prompt_en"]
        assert data["saved_files"][0]["number"] == 2 and sorted(os.listdir(folder)) == ["보안교육_표지_2_AI생성.png", "보안교육_표지_AI생성.png"]
        seeds = [row["request"]["seed"] for row in studio.seen()]
        assert seeds[0] != seeds[1]
        assert setup.recorder.rows[1][0] == "보안교육_표지_AI생성.png 그림을 같은 설명으로 다시 그려 줘"


def test_redraw_question_carries_same_values_and_free_name(tmp_path):
    picture = {"description": "방패", "prompt_en": "a shield", "shape": "세로"}
    for made, taken, expected in [("표지", [], "표지_2"), ("표지_2", ["표지_2"], "표지_3"), ("보고서_2027", [], "보고서_2027_2")]:
        for name in taken:
            (tmp_path / f'{name}_AI생성.png').write_bytes(b"x")
        ask = redraw_question({"path": str(tmp_path / f'{made}_AI생성.png'), "picture": picture})
        assert ask["question"].endswith(f"asked_kind: 꾸밈 그림\nfile_name: {expected}\ndescription: 방패\nprompt_en: a shield\nshape: 세로")
        assert "방패" not in ask["shown"]


def test_screen_code_is_connected():
    texts = _static_texts()
    assert texts["index.html"].index("/picture.js") < texts["index.html"].index("/app.js")
    assert "showMadePicture(container, file)" in texts["doc_preview.js"] and "dropMadePictures()" in texts["app.js"]
    for dangerous in ["innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval(", "DOMParser"]:
        assert dangerous not in texts["picture.js"]
