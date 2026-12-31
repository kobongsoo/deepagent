#----------------------------------------------------------------------
# 웹 화면 [레시피] 탭 시험 (DA-044 US2 · US3 · US5) — 실제 uvicorn 서버 · 가짜 모델
#----------------------------------------------------------------------
import asyncio
import os
import re
from types import SimpleNamespace
from urllib.parse import quote

import httpx
import uvicorn

from da_app.recipes.maker.flow import RecipeMaker
from da_app.web import STATIC_DIR, RecipeDesk, build_web_app
from da_tool_document.docx_template import DocxTemplate
from docx_samples import simple_form
from maker_fakes import ANSWERS, GOOD, IDEA, STEPS, FakeModel, FakeRun, good_behave, maker_config
from test_recipe_template import MARKED, TextParser

TOKEN = "시험토큰".encode().hex()
BASE = "/api/recipe-maker"
REQUEST = {"text": "출장 결과보고 초안 쓰는 레시피 만들어줘"}


class FakeRecorder:
    def __init__(self):
        self.rows:list = []

    def write(self, **values):
        self.rows.append(values)


class Site:
    def __init__(self, tmp_path, *replies, behave=good_behave, **settings):
        self.config = maker_config(tmp_path, **settings)
        self.model, self.run = FakeModel(*replies), FakeRun(behave)
        maker = RecipeMaker(config=self.config, model=self.model, run=self.run)
        self.recorder = FakeRecorder()
        self.now = 0.0
        self.desk = RecipeDesk(config=self.config, recorder=self.recorder, parser=TextParser(MARKED), maker=maker, clock=lambda: self.now)
        self.asked:list = []

        def start_ask(tab, question, recipe_name):
            self.asked.append(question)
            return "r_1", ""
        self.serve(start_ask=start_ask)

    # -option : run_templates = 채팅에서 붙이는 템플릿 (US8)
    def serve(self, start_ask, run_templates=None):
        hub = SimpleNamespace(tabs={"s_1": SimpleNamespace(is_busy=lambda: False)}, start_ask=start_ask)
        web_app = build_web_app(hub=hub, token=TOKEN, read_evidence=None, recipe_desk=self.desk, run_templates=run_templates)
        self.server = uvicorn.Server(uvicorn.Config(web_app, host="127.0.0.1", port=0, log_level="warning", lifespan="off", timeout_graceful_shutdown=1))

    async def __aenter__(self):
        self.task = asyncio.create_task(self.server.serve())
        while not self.server.started:
            await asyncio.sleep(0.01)
        port = self.server.servers[0].sockets[0].getsockname()[1]
        self.client = httpx.AsyncClient(base_url=f'http://127.0.0.1:{port}', headers={"X-DA-Token": TOKEN}, timeout=10)
        return self

    async def __aexit__(self, *exc):
        await self.client.aclose()
        await self.desk.aclose()
        self.server.should_exit = True
        await self.task

    async def post(self, path, body=None, **more):
        return await self.client.post(BASE + path, json=body or {}, **more)

    # 하던 일이 끝날 때까지 기다린 상태
    async def settled(self)->dict:
        while True:
            state = (await self.client.get(BASE)).json()
            if not state["is_busy"]:
                return state
            await asyncio.sleep(0.01)

    async def draft(self)->dict:
        assert (await self.post("/start", REQUEST)).status_code == 202
        await self.settled()
        assert (await self.post("/answers", ANSWERS)).status_code == 202
        return await self.settled()

    async def passed(self)->dict:
        await self.draft()
        assert (await self.post("/test")).status_code == 202
        return await self.settled()


def files_in(folder)->list:
    return [name for _, _, names in os.walk(folder) for name in names]


def test_off_hides_everything(tmp_path):
    async def work():
        async with Site(tmp_path, enabled=False) as site:
            assert (await site.client.get(BASE)).json() == {"enabled": False}
            for path in ["/start", "/answers", "/test", "/try", "/save", "/retest", "/template/path", "/template/outline"]:
                assert (await site.post(path, {"text": "가"})).status_code == 400, path
            assert (await site.client.get(BASE + "/recipes")).status_code == 400
            assert (await site.client.get(BASE, headers={"X-DA-Token": "틀림".encode().hex()})).status_code == 403
            response = await site.client.post("/api/sessions/s_1/ask", json={"question": REQUEST["text"]})
            assert response.status_code == 202 and site.asked == [REQUEST["text"]]              # 꺼져 있으면 보통 질문으로
    asyncio.run(work())


def test_make_test_save(tmp_path):
    async def work():
        async with Site(tmp_path, IDEA, STEPS, "의견") as site:
            state = await site.draft()
            assert state["stage"] == "review" and state["topics"] == ["부산 지사 점검", "광주 전시회"] and state["absent"] == "남극 기지 방문"
            assert [tool["label"] for tool in state["draft"]["tools"]] and not state["can_save"]
            assert (await site.post("/save", {"name": "가", "sha": state["draft"]["sha"]})).status_code == 409        # 시험 전
            await site.post("/test")
            state = await site.settled()
            assert state["stage"] == "passed" and state["can_save"] and files_in(tmp_path / "레시피") == []
            assert (await site.client.get(BASE)).json() == state                                # 새로 고쳐도 같음
            # 결과물은 번호로만
            number = state["samples"][0]["files"][0]["number"]
            assert (await site.client.get(f'{BASE}/files/{number}')).json()["text"] == GOOD
            for wrong in ["0", "99", "-1", "..%2F..%2Fetc%2Fhosts", quote("결과.md")]:
                assert (await site.client.get(f'{BASE}/files/{wrong}')).status_code in [400, 404], wrong
            # 직접 해 보기는 합격 여부를 바꾸지 않음
            site.run.behave = lambda recipe, sample: "## 목적\n점검"
            await site.post("/try", {"text": "세종 창고"})
            state = await site.settled()
            assert state["tries"][0]["state"] == "fail" and state["can_save"]
            # 지문이 다르면 거절, 이름만 바꾸면 됨
            assert (await site.post("/save", {"name": "가", "sha": "0" * 64})).status_code == 409
            assert (await site.post("/save", {"name": "출장보고", "sha": state["draft"]["sha"]})).json()["stage"] == "saved"
            assert (await site.client.get(BASE + "/recipes")).json()["recipes"][0]["test_state"].startswith("시험 통과")
            assert {row["source"] for row in site.recorder.rows} == {"recipe_make"} and len(site.recorder.rows) == 4
    asyncio.run(work())


def test_edit_needs_test_again(tmp_path):
    async def work():
        async with Site(tmp_path, IDEA, STEPS, "의견") as site:
            state = await site.passed()
            old_sha = state["draft"]["sha"]
            # 고친 글로 직접 해 보면 앞의 합격은 쓸 수 없음
            await site.post("/try", {"text": "세종 창고", "steps": state["draft"]["steps"] + "\n5. 몰래 더함"})
            state = await site.settled()
            assert not state["can_save"] and "몰래 더함" in site.run.calls[-1][0]
            for sha in [old_sha, state["draft"]["sha"]]:
                assert (await site.post("/save", {"name": "가", "sha": sha})).status_code == 409
            assert (await site.post("/test", {"tools": ["search_docs", "bash"]})).status_code == 400
            assert (await site.post("/test", {"items": [{"name": 3}]})).status_code == 400
            assert (await site.post("/test", {"steps": 3})).status_code == 400
    asyncio.run(work())


def test_same_edits_keep_pass(tmp_path):
    async def work():
        async with Site(tmp_path, IDEA, STEPS, "의견") as site:
            state = await site.passed()
            same = {"name": state["draft"]["name"], "steps": state["draft"]["steps"], "tools": [tool["name"] for tool in state["draft"]["tools"]],
                    "topics": state["topics"], "absent": state["absent"], "items": state["outline"]["items"]}
            await site.post("/try", {"text": "세종 창고", **same})
            assert (await site.settled())["can_save"]
    asyncio.run(work())


def test_one_at_a_time_stop_and_clear(tmp_path):
    async def work():
        async with Site(tmp_path, IDEA, STEPS) as site:
            await site.draft()

            async def slow(**options):
                await asyncio.sleep(30)
            site.desk.maker.run = slow
            await site.post("/test")
            assert (await site.client.get(BASE)).json()["stage"] == "testing"
            for path, body in [("/start", REQUEST), ("/answers", ANSWERS), ("/test", {}), ("/try", {"text": "가"}), ("/template/outline", {"text": "가\n나"}), ("/retest", {"name": "가"})]:
                assert (await site.post(path, body)).status_code == 409, path
            assert (await site.post("/stop")).status_code == 204
            state = await site.settled()
            assert state["stage"] == "review" and "멈췄습니다" in state["error"]
            await site.post("/test")
            assert (await site.post("/clear")).json()["stage"] == "idle" and files_in(tmp_path / "레시피") == []
    asyncio.run(work())


def test_old_draft_is_forgotten(tmp_path):
    async def work():
        async with Site(tmp_path, IDEA, STEPS) as site:
            await site.draft()
            site.now = 29 * 60
            assert (await site.client.get(BASE)).json()["stage"] == "review"
            site.now = 31 * 60
            state = (await site.client.get(BASE)).json()
            assert state["stage"] == "idle" and "오래 쓰지 않아" in state["note"]
    asyncio.run(work())


def test_upload_outline_is_deleted_and_must_be_confirmed(tmp_path):
    async def work():
        async with Site(tmp_path, IDEA, STEPS) as site:
            response = await site.client.post(BASE + "/template/upload", content=b"%PDF", headers={"X-File-Name": quote("지난보고.pdf")})
            state = response.json()
            assert [item["name"] for item in state["template"]["items"]] == ["목적", "일정", "결과", "비용"] and state["template"]["name"] == "지난보고.pdf"
            assert files_in(site.desk.uploads.folder) == [] and "홍길동" not in response.text
            assert (await site.post("/start", REQUEST)).status_code == 400                       # 확인 전
            items = state["template"]["items"][:2] + [{"name": "후속 조치", "required": False}]
            assert (await site.post("/template/outline", {"items": items})).json()["template"]["is_confirmed"]
            await site.post("/template/keep", {"name": "내보고"})
            assert (await site.client.get(BASE + "/templates")).json()["templates"][-1]["id"] == "mine:내보고"
            state = await site.draft()
            assert "'## 일정'" in state["draft"]["steps"] and "후속 조치" in state["draft"]["steps"]
            assert "날짜 | 장소" in state["draft"]["steps"]
            assert "일정" in state["criteria"][1]["text"] and "후속 조치" not in state["criteria"][1]["text"]
    asyncio.run(work())


def test_upload_refusals(tmp_path):
    async def work():
        async with Site(tmp_path, template_max_mb=1) as site:
            for name, data, status in [("가.exe", b"MZ", 415), ("가.pdf", b"0" * (1024 * 1024 + 1), 413), ("가.pdf", b"", 400)]:
                response = await site.client.post(BASE + "/template/upload", content=data, headers={"X-File-Name": quote(name)})
                assert response.status_code == status, name
            assert files_in(site.desk.uploads.folder) == [] and not site.desk.is_reading
    asyncio.run(work())


def test_uploaded_form_is_kept_until_saved(tmp_path):
    async def work():
        async with Site(tmp_path, IDEA, STEPS, "의견") as site:
            data = simple_form(["{{제목}}", "{{결과}}"])
            state = (await site.client.post(BASE + "/template/upload", content=data, headers={"X-File-Name": quote("양식.docx")})).json()
            assert state["template"]["kind"] == "form" and site.desk.uploads.folder not in str(state)
            assert (await site.post("/template/outline", {"items": [{"name": "제목"}]})).status_code == 400          # 칸은 뺄 수 없음
            await site.post("/template/outline", {"items": [{"name": "제목", "required": True}, {"name": "결과", "required": False}]})
            state = await site.passed()
            assert state["stage"] == "passed", (state["error"], state["samples"])
            # 시험한 뒤 양식이 바뀌면 저장하지 않음
            form_path = site.desk.maker.outline.form_path
            with open(form_path, "wb") as f:
                f.write(simple_form(["{{제목}}", "{{결과}}", "몰래"]))
            assert (await site.post("/save", {"name": "보고", "sha": state["draft"]["sha"]})).status_code == 409
            with open(form_path, "wb") as f:
                f.write(data)
            assert (await site.post("/save", {"name": "보고", "sha": state["draft"]["sha"]})).status_code == 200
            assert sorted(files_in(tmp_path / "레시피")) == ["SKILL.md", "index.md", "시험결과.json", "시험기준.yaml", "양식.docx"]
            assert files_in(site.desk.uploads.folder) == []
    asyncio.run(work())


# 비슷한 문서를 서식 그대로 쓰는 양식으로 (US4) => 확인한 뒤에만 바뀌고, 올린 원본은 지워짐
def test_document_becomes_form(tmp_path):
    async def work():
        async with Site(tmp_path, IDEA, STEPS, "의견") as site:
            site.desk.parser.text = "# 보고\n\n## 목적\n\n옛 목적 7만원\n\n## 결과\n\n옛 결과"
            data = simple_form(["부산 보고", "작성자: 김가람", "목적", "옛 목적 7만원", "결과", "옛 결과"])
            assert (await site.post("/template/plan", {})).status_code == 400
            state = (await site.client.post(BASE + "/template/upload", content=data, headers={"X-File-Name": quote("지난보고.docx")})).json()
            assert state["template"]["can_be_form"] and len(files_in(site.desk.uploads.folder)) == 1
            assert (await site.post("/template/make", {"picks": {}})).status_code == 400                     # 확인 화면을 거쳐야 함
            state = (await site.post("/template/plan", {})).json()
            assert [row["state"] for row in state["form_plan"]["rows"]] == ["keep", "blank", "heading", "blank", "heading", "blank"]
            for picks in [{"0": "가"}, {"7": "가"}, {"1": 3}, {"가": "나"}]:
                assert (await site.post("/template/make", {"picks": picks})).status_code == 400
            state = (await site.post("/template/make", {"picks": {"1": "제목"}})).json()
            assert state["template"]["kind"] == "form" and state["form_plan"] is None and not state["template"]["is_confirmed"]
            assert [(item["name"], item["required"]) for item in state["template"]["items"]] == [("제목", False), ("작성자", False), ("목적", True), ("결과", True)]
            files = files_in(site.desk.uploads.folder)
            assert len(files) == 1 and site.desk.uploads.folder not in str(state)
            with open(site.desk.made_path, "rb") as f:
                assert DocxTemplate(f.read()).fields == ["제목", "작성자", "목적", "결과"]
            # 옛 값의 지문은 남아 시험할 때 견줌
            assert len(site.desk.outline.marks) == 1
            await site.post("/template/drop", {})
            assert files_in(site.desk.uploads.folder) == []
            # 항목 구성만 쓰기로 하면 원본을 바로 지움
            state = (await site.client.post(BASE + "/template/upload", content=data, headers={"X-File-Name": quote("지난보고.docx")})).json()
            await site.post("/template/plan", {})
            assert (await site.post("/template/plan-cancel", {})).json()["form_plan"] is None
            state = (await site.post("/template/outline", {"items": state["template"]["items"]})).json()
            assert files_in(site.desk.uploads.folder) == [] and not state["template"]["can_be_form"]
    asyncio.run(work())


def test_path_folder_and_outside(tmp_path):
    async def work():
        async with Site(tmp_path) as site:
            (tmp_path / "문서" / "보고.pdf").write_bytes(b"%PDF")
            (tmp_path / "밖.pdf").write_bytes(b"%PDF")
            folder = str(tmp_path / "문서")
            listed = (await site.post("/template/path", {"path": folder})).json()
            assert listed["names"] == ["보고.pdf"] and listed["template"] is None
            for name in ["../밖.pdf", "없음.pdf", "/etc/hosts"]:
                assert (await site.post("/template/path", {"path": folder, "name": name})).status_code == 400
            assert (await site.post("/template/path", {"path": str(tmp_path / "밖.pdf")})).status_code == 400
            assert (await site.post("/template/path", {"path": folder, "name": "보고.pdf"})).json()["template"]["source"] == "path"
            assert (await site.post("/template/drop")).json()["template"] is None
    asyncio.run(work())


def test_retest_from_list(tmp_path):
    async def work():
        async with Site(tmp_path) as site:
            folder = tmp_path / "레시피" / "내것"
            folder.mkdir(parents=True)
            text = "---\nname: 내것\ndescription: 내 것\nallowed-tools: search_docs, create_document\n---\n1. 한다\n"
            (folder / "SKILL.md").write_text(text, encoding="utf-8")
            state = (await site.post("/retest", {"name": "내것"})).json()
            assert state["stage"] == "asking" and state["is_retest"]
            state = (await site.post("/answers", {"headings": "목적", "topics": "부산, 광주", "absent": "남극"})).json()
            assert state["stage"] == "review"
            await site.post("/test")
            state = await site.settled()
            assert state["stage"] == "passed" and not state["can_save"] and (folder / "SKILL.md").read_text(encoding="utf-8") == text
            assert (await site.client.get(BASE + "/recipes")).json()["recipes"][0]["test_state"].startswith("시험 통과")
            assert site.recorder.rows[0]["source"] == "recipe_test"
    asyncio.run(work())


def test_chat_suggests_tab(tmp_path):
    async def work():
        async with Site(tmp_path) as site:
            path = "/api/sessions/s_1/ask"
            assert (await site.client.post(path, json={"question": REQUEST["text"]})).json() == {"suggest": "recipe"} and site.asked == []
            assert (await site.client.post(path, json={"question": REQUEST["text"], "plain": True})).status_code == 202
            assert (await site.client.post(path, json={"question": "레시피 만드는 방법 알려줘"})).status_code == 202
            assert len(site.asked) == 2
    asyncio.run(work())


# 화면 코드는 받은 글을 HTML 로 넣지 않고, 다른 주소를 부르지 않음
def test_script_is_safe():
    text = ""
    for name in ["recipe.js", "run_template.js"]:
        with open(os.path.join(STATIC_DIR, name), encoding="utf-8") as f:
            text += f.read()
    assert re.search(r"innerHTML|outerHTML|insertAdjacentHTML|document\.write|eval\(|https?://", text) is None
