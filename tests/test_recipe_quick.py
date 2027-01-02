#----------------------------------------------------------------------
# 레시피 간단히 만들기 · 쓸 때 템플릿 붙이기 시험 (DA-044 US7 · US8)
#----------------------------------------------------------------------
import asyncio
import io
import os
import shutil
import subprocess
from urllib.parse import quote

import pytest
from docx import Document

from da_app.recipes.maker.criteria import Criterion
from da_app.recipes.maker.judge import judge_sample
from da_app.recipes.maker.template import outline_from_text
from da_app.recipes.maker.write import with_fixed_lines
from da_app.recipes.run_template import WRONG_FORMAT, find_templates, is_alike, kind_from_name, with_template
from da_app.recipes.maker.write import plain_steps
from da_app.recipes.store import RecipeError, find_recipe, recipe_settings
from da_app.web.run_template import RunTemplates
from da_tool_document.docx_template import DocxTemplate
from docx_samples import simple_form
from maker_fakes import GOOD, IDEA, STEPS
from test_recipe_maker import make_run
from test_recipe_web import BASE, Site, files_in

ASK = {"text": "출장 결과보고 초안 레시피 만들어줘"}
TOPIC = {"topic": "부산 지사 점검"}


async def quick(site, body=ASK)->dict:
    response = await site.post("/quick", body)
    assert response.status_code == 202, response.text
    return await site.settled()


def recipe_text(tmp_path, name)->str:
    return (tmp_path / "레시피" / name / "SKILL.md").read_text(encoding="utf-8")


# 말 한 줄 → 단계 → 저장. 묻지 않고, 시험하지 않은 것은 그렇게 남음
def test_one_line_makes_recipe(tmp_path):
    async def work():
        async with Site(tmp_path, IDEA, STEPS, "의견") as site:
            state = await quick(site)
            assert state["stage"] == "review" and state["is_quick"] and state["can_save"] and state["questions"] == [] and site.run.calls == []
            assert state["draft"]["plain_steps"] == ["문서 찾기로 찾는다.", "찾은 문서 읽기로 읽는다.", "새 문서 저장으로 저장한다."] and state["outline"]["is_ai"]
            assert files_in(tmp_path / "레시피") == []
            assert (await site.post("/save", {"name": "출장보고", "sha": "0" * 64})).status_code == 409
            assert (await site.post("/save", {"name": "출장보고", "sha": state["draft"]["sha"]})).json()["stage"] == "saved"
            assert sorted(files_in(tmp_path / "레시피")) == ["SKILL.md", "index.md", "시험기준.yaml"]
            assert (await site.client.get(BASE + "/recipes")).json()["recipes"][0]["test_state"] == "시험 안 함"
            # 나중에 목록에서 시험하면 주제만 묻고, 그 주제가 기준에 남음
            state = (await site.post("/retest", {"name": "출장보고"})).json()
            assert state["stage"] == "asking" and [question["id"] for question in state["questions"]] == ["topics", "absent"]
            await site.post("/answers", {"topics": "부산 지사 점검", "absent": "남극 기지 방문"})
            await site.post("/test")
            state = await site.settled()
            assert state["stage"] == "passed", (state["error"], state["samples"])
            assert (await site.client.get(BASE + "/recipes")).json()["recipes"][0]["test_state"].startswith("시험 통과")
            assert (await site.post("/retest", {"name": "출장보고"})).json()["topics"] == ["부산 지사 점검"]
    asyncio.run(work())


def test_only_answering_is_not_made(tmp_path):
    async def work():
        async with Site(tmp_path, {**IDEA, "makes_file": False}) as site:
            state = await quick(site, {"text": "휴가 규정 알려주는 레시피"})
            assert state["stage"] == "idle" and "채팅에서" in state["error"]
    asyncio.run(work())


# 해 보기 : 없는 주제를 확인하는 동안에도 문서는 먼저 보임. 합격하면 시험 결과도 남음
def test_try_topic_shows_document_first(tmp_path):
    async def work():
        async with Site(tmp_path, IDEA, STEPS) as site:
            await quick(site)
            first_run, gate = site.desk.maker.run, asyncio.Event()

            async def slow_absent(sample, **options):
                if sample.role == "absent":
                    await gate.wait()
                return await first_run(sample=sample, **options)
            site.desk.maker.run = slow_absent
            assert (await site.post("/try-topic", TOPIC)).status_code == 202
            while True:
                state = (await site.client.get(BASE)).json()
                if state["samples"][1]["state"] == "run":
                    break
                await asyncio.sleep(0.01)
            assert state["samples"][0]["files"][0]["number"] == 1 and state["is_busy"]
            assert (await site.post("/save", {"name": "가", "sha": state["draft"]["sha"]})).status_code == 409
            gate.set()
            state = await site.settled()
            assert state["stage"] == "passed" and state["is_tested"]
            assert all("부산" not in text for text in site.model.seen)                           # 이번 주제가 레시피에 박히지 않게
            await site.post("/save", {"name": "출장보고", "sha": state["draft"]["sha"]})
            assert sorted(files_in(tmp_path / "레시피")) == ["SKILL.md", "index.md", "시험결과.json", "시험기준.yaml"]
    asyncio.run(work())


def test_quick_refuses_bad_words(tmp_path):
    async def work():
        async with Site(tmp_path, IDEA, STEPS) as site:
            for body in [{"text": " "}, {"text": "가" * 2001}, {"text": 3}, {"text": "password=abcd1234efgh5678 보고서 레시피"}, {}]:
                assert (await site.post("/quick", body)).status_code == 400, body
            assert (await site.client.get(BASE)).json()["stage"] == "idle" and site.model.seen == []
            assert (await site.post("/revise", {"note": "표로"})).status_code == 409
            await quick(site)
            for path, body in [("/try-topic", {"topic": " "}), ("/try-topic", {"topic": "가" * 101}), ("/revise", {"note": ""}), ("/revise", {"note": "가" * 501}), ("/test", {})]:
                assert (await site.post(path, body)).status_code == 400, path
            assert (await site.client.get(BASE)).json()["can_save"]                              # 거절해도 만든 것은 그대로
    asyncio.run(work())


# 해 본 것이 기준에 떨어지면 그 글 그대로는 저장할 수 없고, 고치면 됨 (FR-057)
def test_failed_document_blocks_save_until_changed(tmp_path):
    def behave(recipe, sample):
        return None if sample.role == "absent" else "## 목적\n점검\n## 결과\n비용은 99만원"
    async def work():
        async with Site(tmp_path, IDEA, STEPS, STEPS, STEPS, STEPS + "\n4. 문서의 값만 쓴다.", behave=behave) as site:
            await quick(site)
            await site.post("/try-topic", TOPIC)
            state = await site.settled()
            assert state["stage"] == "failed" and state["round"] == 3 and not state["can_save"]
            assert any("99만원" in reason for reason in state["samples"][0]["reasons"]) and len(state["samples"][0]["files"]) == 1
            assert (await site.post("/save", {"name": "가", "sha": state["draft"]["sha"]})).status_code == 409
            await site.post("/revise", {"note": "문서에 있는 값만"})
            state = await site.settled()
            assert state["stage"] == "review" and state["can_save"] and state["samples"] == [] and "문서의 값만 쓴다" in state["draft"]["steps"]
    asyncio.run(work())


# 고칠 점 · 직접 고친 글이 그대로 저장됨. 합격한 뒤 고친 것은 '시험 안 함'
def test_revise_and_own_edits_are_saved(tmp_path):
    async def work():
        fixed = STEPS + "\n4. 비용은 표로 정리한다."
        async with Site(tmp_path, IDEA, STEPS, fixed) as site:
            old = await quick(site)
            await site.post("/revise", {"note": "비용은 표로 정리해줘"})
            state = await site.settled()
            assert "비용은 표로 정리해줘" in site.model.seen[2] and "비용은 표로 정리한다" in state["draft"]["steps"]
            assert (await site.post("/save", {"name": "가", "sha": old["draft"]["sha"]})).status_code == 409
            await site.post("/try-topic", TOPIC)
            state = await site.settled()
            assert state["stage"] == "passed" and "비용은 표로" in site.run.calls[-1][0]
            edited = state["draft"]["steps"] + "\n5. 직접 더한 줄"
            assert (await site.post("/save", {"name": "출장보고", "sha": state["draft"]["sha"], "steps": edited})).status_code == 200
            assert "직접 더한 줄" in recipe_text(tmp_path, "출장보고") and "시험결과.json" not in files_in(tmp_path / "레시피")
    asyncio.run(work())


# 만들 때 비슷한 워드 문서를 붙이면 묻지 않고 양식으로 (FR-054)
def test_quick_turns_document_into_form(tmp_path):
    async def work():
        async with Site(tmp_path, IDEA, STEPS) as site:
            site.desk.parser.text = "# 보고\n\n## 목적\n\n옛 목적 7만원\n\n## 결과\n\n옛 결과"
            data = simple_form(["시설팀 보고", "목적", "옛 목적 7만원", "결과", "옛 결과"])
            await site.client.post(BASE + "/template/upload", content=data, headers={"X-File-Name": quote("지난_출장보고.docx")})
            state = await quick(site)
            assert state["outline"]["kind"] == "form" and state["kept_lines"] == ["시설팀 보고"]      # 옛 글이 남았는지 사람이 볼 수 있게
            assert "옛 목적" not in str(state) and "7만원" not in str(site.model.seen)
            await site.post("/save", {"name": "출장보고", "sha": state["draft"]["sha"]})
            with open(tmp_path / "레시피" / "출장보고" / "양식.docx", "rb") as f:
                assert DocxTemplate(f.read()).fields == ["목적", "결과"]
            assert files_in(site.desk.uploads.folder) == []
    asyncio.run(work())


# 번호로만, 이번 임시 폴더의 정한 형식만 엶 (FR-056)
def test_open_file_only_from_trial_folder(tmp_path):
    async def work():
        async with Site(tmp_path, IDEA, STEPS) as site:
            await quick(site)
            opened:list = []
            site.desk.opener = opened.append
            await site.post("/try-topic", TOPIC)
            await site.settled()
            file = site.desk.maker.output_files()[0]
            assert (await site.post("/files/1/open")).status_code == 204 and opened == [os.path.realpath(file.path)]
            for wrong in ["0", "9", "..%2F1"]:
                assert (await site.post(f'/files/{wrong}/open')).status_code in [400, 404, 405], wrong
            # 폴더 밖 · 링크 · 다른 형식 · 없어진 파일
            good_path, outside = file.path, tmp_path / "밖.md"
            outside.write_text("밖", encoding="utf-8")
            link, script = good_path + ".link.md", good_path + ".command"
            os.symlink(good_path, link)
            with open(script, "w", encoding="utf-8") as f:
                f.write("echo")
            for path in [str(outside), link, script, good_path + ".없음.md"]:
                file.path = path
                assert (await site.post("/files/1/open")).status_code == 400, path
            assert len(opened) == 1
            # 열 프로그램이 없으면 경로를 알려 줌
            file.path = good_path

            def broken(path):
                raise subprocess.CalledProcessError(1, "open")
            site.desk.opener = broken
            response = await site.post("/files/1/open")
            assert response.status_code == 400 and good_path.split("/")[-1] in response.json()["error"]
            assert (await site.client.post(BASE + "/files/1/open", headers={"X-DA-Token": "틀림".encode().hex()})).status_code == 403
    asyncio.run(work())


# 색인이 비어 있으면 다른 주제로 하라고 하지 않고 색인부터 하라고 알림
def test_empty_index_is_told():
    text = "색인된 문서가 하나도 없습니다. 사용자에게 문서나 폴더 경로를 말해 먼저 인덱싱하라고 알리세요."
    judged = judge_sample(criteria=[Criterion(kind="file")], run=make_run(answer="찾지 못했습니다", files=[], evidence_seen=0, source_texts=[text]))
    assert judged.verdict == "unknown" and "[색인] 탭" in judged.reasons()[0]
    judged = judge_sample(criteria=[], run=make_run(degraded=["embed", "rerank"]))
    assert judged.verdict == "unknown" and "뜻으로 문서 찾기" in judged.reasons()[0]


# 고치는 모델이 프로그램이 붙인 줄을 바꿔 써도 항목 목록은 한 줄만 남음
def test_fixed_lines_are_not_doubled():
    outline = outline_from_text("목적, 결과")
    steps = with_fixed_lines(steps="1. 찾는다", outline=outline, extension=".docx")
    changed = steps.replace("'## 결과'", "'## 비용', '## 결과'")
    again = with_fixed_lines(steps=changed, outline=outline, extension=".docx")
    assert again.count("글의 제목은 '##") == 1 and "비용" not in again and again.count("찾은 문서가 덧붙인 말의") == 1
    assert with_fixed_lines(steps=again, outline=outline, extension=".docx") == again


#######################################################################################################
# 쓸 때 템플릿 붙이기 (US8)
#######################################################################################################
def test_alike_names():
    for title in ["부산_출장보고서.docx", "출장 결과보고 양식.hwpx", "2025_출장결과보고(최종).docx"]:
        assert is_alike(kind=kind_from_name("출장결과보고초안"), title=title), title
    for title in ["교육신청서.docx", "광주전시회참관_출장메모.md", "여비규정.md", "보고.docx", "3월.docx", "회의실 예약.docx", "교육결과보고서.docx", "점검결과보고.docx"]:
        assert not is_alike(kind=kind_from_name("출장결과보고초안"), title=title), title
    assert is_alike(kind="주간업무보고", title="12월_주간보고.docx") and not is_alike(kind="주간업무보고", title="월간업무보고.docx")
    assert is_alike(kind="교육 보고서", title="신입_교육보고서.hwpx") and not is_alike(kind="교육 보고서", title="교육신청서.hwpx")


# 레시피 폴더에 만들어 둔 것처럼
def saved_recipe(tmp_path, config, steps=STEPS + "\n- 글의 제목은 '## 개요' 이고 이 순서대로 모두 쓴다.\n- 파일은 .md 로 저장한다.", tools="search_docs, get_document, create_document"):
    folder = tmp_path / "레시피" / "출장결과보고초안"
    folder.mkdir(parents=True)
    (folder / "SKILL.md").write_text(f"---\nname: 출장결과보고초안\ndescription: 초안\nallowed-tools: {tools}\n---\n{steps}\n", encoding="utf-8")
    return find_recipe(config=config, name="출장결과보고초안")


class FakeIndex:
    def __init__(self, documents):
        self.documents = documents

    async def list_documents(self):
        return self.documents


def index_of(tmp_path)->dict:
    documents:dict = {}
    rows = [("d_1", "부산_출장보고서.docx", ["all"]), ("d_2", "출장결과보고 양식.docx", ["all"]), ("d_3", "임원_출장보고서.docx", ["임원"]),
            ("d_4", "출장보고_메모.md", ["all"]), ("d_5", "여비규정.docx", ["all"]), ("d_6", "없어진_출장보고서.docx", ["all"])]
    for doc_id, name, groups in rows:
        path = tmp_path / "문서" / name
        if doc_id != "d_6":
            path.write_bytes(simple_form(["시설팀 보고", "목적", "옛 목적 7만원", "결과", "옛 결과"]))
        documents[doc_id] = {"title": name, "path": str(path), "acl_groups": groups}
    return documents


def test_find_templates_asks_only_what_user_can_see(tmp_path):
    config = Site(tmp_path).config
    recipe = saved_recipe(tmp_path, config)
    rows = find_templates(config=config, recipe=recipe, documents=index_of(tmp_path), groups=["all"])
    assert [row["name"] for row in rows] == ["출장결과보고 양식.docx", "부산_출장보고서.docx"] and str(tmp_path) not in str(rows)


def test_with_template_replaces_old_shape(tmp_path):
    config = Site(tmp_path).config
    recipe = saved_recipe(tmp_path, config)
    form = outline_from_text("목적, 결과")
    form.kind, form.form_path, form.name = "form", "/tmp/양식.docx", "지난보고.docx"
    changed = with_template(recipe=recipe, outline=form)
    assert "'## 개요'" not in changed.steps and ".md 로" not in changed.steps and "칸: 목적, 결과" in changed.steps and "파일은 .docx 로 저장한다" in changed.steps
    assert changed.form_path == "/tmp/양식.docx" and changed.sha == recipe.sha and "'## 개요'" in recipe.steps and recipe.form_path == ""
    # 양식 레시피에 다른 항목 구성을 붙이면 양식을 쓰지 않음
    back = with_template(recipe=changed, outline=outline_from_text("배경, 의견"))
    assert back.form_path == "" and "template 에" not in back.steps and "'## 배경', '## 의견'" in back.steps


def test_attach_choose_upload_and_send(tmp_path):
    async def work():
        site = Site(tmp_path)
        saved_recipe(tmp_path, site.config)
        site.desk.parser.text = "# 보고\n\n## 목적\n\n옛 목적 7만원\n\n## 결과\n\n옛 결과"
        templates = RunTemplates(config=site.config, parser=site.desk.parser, store=FakeIndex(index_of(tmp_path)), groups=["all"])
        given:list = []

        def start_ask(tab, question, recipe_name, template=None):
            given.append(template)
            return ("", "바쁨") if question == "거절" else ("r_1", "")
        site.serve(start_ask=start_ask, run_templates=templates)
        base = "/api/recipe-template"
        async with site:
            async def send(path, body):
                return await site.client.post(path, json=body)
            rows = (await send(base + "/suggest", {"recipe": "출장결과보고초안"})).json()["templates"]
            assert [row["id"] for row in rows] == ["doc:d_2", "doc:d_1"]
            # 볼 수 없는 문서 · 없는 문서는 id 를 알아도 못 씀
            for wrong in ["doc:d_3", "doc:d_6", "doc:d_9", "mine:없음", "/etc/hosts"]:
                assert (await send(base + "/choose", {"id": wrong})).status_code == 400, wrong
            state = (await send(base + "/choose", {"id": "doc:d_1"})).json()["template"]
            assert state["keeps_form"] and state["items"] == ["목적", "결과"] and state["kept_lines"] == ["시설팀 보고"] and "옛 목적" not in str(state)
            ask = {"question": "부산 지사 점검", "recipe": "출장결과보고초안", "template": state["key"]}
            assert (await send("/api/sessions/s_1/ask", ask)).status_code == 202
            outline, folder = given[0]
            with open(outline.form_path, "rb") as f:
                assert DocxTemplate(f.read()).fields == ["목적", "결과"]
            assert outline.form_path.startswith(folder) and (tmp_path / "문서" / "부산_출장보고서.docx").exists()
            # 다른 것을 붙이면 앞 번호표는 못 씀. 앞에서 꺼낸 양식은 그대로
            # [bong][2027-01-01] 템플릿은 pptx · hwpx · docx 만 (DA-010 FR-036) => 거절해도 먼저 정한 것은 그대로 쓸 수 있음
            for name in ["지난보고.pdf", "지난보고.xlsx", "지난보고.hwp", "지난보고.txt", "지난보고"]:
                response = await site.client.post(base + "/upload", content=b"%PDF", headers={"X-File-Name": quote(name)})
                assert response.status_code == 400 and response.json()["error"] == WRONG_FORMAT, name
            assert (await send("/api/sessions/s_1/ask", ask)).status_code == 202
            shutil.rmtree(given[-1][1])
            plain_docx = (tmp_path / "문서" / "부산_출장보고서.docx").read_bytes()
            response = await site.client.post(base + "/upload", content=plain_docx, headers={"X-File-Name": quote("지난보고.docx")})
            assert response.status_code == 200 and response.json()["template"]["name"] == "지난보고.docx"
            assert (await send("/api/sessions/s_1/ask", ask)).status_code == 400 and os.path.isfile(outline.form_path)
            assert (await send("/api/sessions/s_1/ask", {"question": "가", "template": response.json()["template"]["key"]})).status_code == 400       # 레시피 없이
            # 시작하지 못하면 사본을 바로 지움
            assert (await send("/api/sessions/s_1/ask", {**ask, "question": "거절", "template": response.json()["template"]["key"]})).status_code == 400
            assert not os.path.exists(given[-1][1])
            assert (await send(base + "/drop", {})).json()["template"] is None
            shutil.rmtree(folder)
        await templates.aclose()
    asyncio.run(work())


# [bong][2027-01-01] 색인된 PDF 는 후보로 나오지 않고, 번호를 직접 보내도 막음. 까닭은 쉬운 말로 (DA-010 FR-036 · FR-037)
def test_only_three_formats_are_templates(tmp_path):
    async def work():
        site = Site(tmp_path)
        saved_recipe(tmp_path, site.config)
        documents = index_of(tmp_path)
        pdf_path = tmp_path / "문서" / "출장결과보고서.pdf"
        pdf_path.write_bytes(b"%PDF")
        documents["d_pdf"] = {**documents["d_1"], "title": pdf_path.name, "path": str(pdf_path)}
        desk = RunTemplates(config=site.config, parser=site.desk.parser, store=FakeIndex(documents), groups=["all"])
        assert "doc:d_pdf" not in [row["id"] for row in await desk.suggest("출장결과보고초안")]
        for ask in [desk.choose, desk.preview, desk.look]:
            with pytest.raises(RecipeError, match=WRONG_FORMAT):
                await ask("doc:d_pdf")
        assert desk.snapshot()["extensions"] == [".pptx", ".hwpx", ".docx"]
        assert ".pdf" in site.desk.template_extensions()                 # [레시피] 탭의 본보기 문서는 예전 그대로

        # 제목도 표도 없는 워드 문서
        site.desk.parser.text = "인사말 한 줄"

        async def find_nothing(text):                                     # 모델도 항목을 못 찾음
            return []
        desk.picker._ask_items = find_nothing
        document = Document()
        document.add_paragraph("인사말 한 줄")
        buffer = io.BytesIO()
        document.save(buffer)

        async def chunks():
            yield buffer.getvalue()
        with pytest.raises(RecipeError) as caught:
            await desk.upload(chunks=chunks(), name="인사말.docx", size_hint=0)
        assert "직접 적기" not in str(caught.value) and "제목이나 빈칸" in str(caught.value)

        async def broken():
            yield b"not a pptx"
        with pytest.raises(RecipeError, match="^파워포인트 파일을 읽을 수 없습니다"):
            await desk.upload(chunks=broken(), name="깨진.pptx", size_hint=0)
        await desk.aclose()
    asyncio.run(work())


# 레시피 이름에 문서 종류가 없으면 적은 말로 찾음 ('문서초안작성')
def test_generic_recipe_uses_said_words(tmp_path):
    config = Site(tmp_path).config
    folder = tmp_path / "레시피" / "문서초안작성"
    folder.mkdir(parents=True)
    (folder / "SKILL.md").write_text("---\nname: 문서초안작성\ndescription: 초안\nallowed-tools: search_docs, create_document\n---\n1. 찾아서 .docx 로 저장\n", encoding="utf-8")
    recipe = find_recipe(config=config, name="문서초안작성")
    documents = index_of(tmp_path)

    def found(text)->list:
        return [row["name"] for row in find_templates(config=config, recipe=recipe, documents=documents, groups=["all"], text=text)]
    assert found("부산 지사 점검 출장 결과보고서 초안 써줘") == ["출장결과보고 양식.docx", "부산_출장보고서.docx"]
    for text in ["", "문서 초안 작성해줘", "보고서 써줘", "부산 출장 신청서 써줘", "교육 결과보고서 만들어줘", "주간 회의록 정리"]:
        assert found(text) == [], text
    # '못 찾으면 만들지 않음' 이 없던 레시피에는 그 줄을 더하지 않음. 구성만 붙이면 파일 형식은 레시피대로
    steps = with_template(recipe=recipe, outline=outline_from_text("목적, 결과")).steps
    assert "파일을 만들지 말고" not in steps and "파일 형식은 쓰지 말고" not in steps and "'## 목적'" in steps


# 레시피 만들기가 꺼져 있어도 쓸 때 템플릿은 붙일 수 있음
def test_attach_works_when_maker_is_off(tmp_path):
    config = Site(tmp_path).config
    config = {**config, "recipes": {**config["recipes"], "make": {**config["recipes"]["make"], "enabled": False}}}
    templates = RunTemplates(config=config, parser=None, store=FakeIndex(index_of(tmp_path)), groups=["all"])
    saved_recipe(tmp_path, config)
    assert templates.snapshot()["enabled"] and len(asyncio.run(templates.suggest("출장결과보고초안"))) == 2
    assert config["recipes"]["make"]["enabled"] is False


# 저장하는 글의 근거 번호는 프로그램이 뺌 => 머리말에 적은 레시피와 템플릿을 붙인 실행만
def test_citations_are_stripped_only_when_asked(tmp_path):
    from types import SimpleNamespace
    from da_app.app import App
    from da_app.recipes.store import parse_recipe
    from da_tool_document.create_block import CreateToolBlock, strip_citations
    text = "# 요청서\n\n- 총무팀 [d_162c5bc9]\n[d_162c5bc9, d_2a]\n| 단가 | 7만원 [d_1] |\n\n[확인 필요] [d_로 시작]"
    assert strip_citations(text) == ("# 요청서\n\n- 총무팀\n| 단가 | 7만원 |\n\n[확인 필요] [d_로 시작]", 3)

    head = "---\nname: 초안\ndescription: 초안\nallowed-tools: create_document\n{0}---\n1. 저장"
    plain = parse_recipe(name="초안", data=head.format("").encode(), path="")
    marked = parse_recipe(name="초안", data=head.format("strip-citations: true\n").encode(), path="")
    config = {"tools": {"create": {"output_dir": str(tmp_path)}}}
    for recipe, is_stripped in [(plain, False), (marked, True), (with_template(recipe=plain, outline=outline_from_text("목적, 결과")), True)]:
        settings = App._with_recipe_form(SimpleNamespace(config=config), recipe)["create"]
        block = CreateToolBlock()
        block.build_tools(SimpleNamespace(settings=settings, notify=print))
        data = block._prepare(file_name="가.md", content=text)[1].decode()
        reason = block.approval_reason("create_document", {"file_name": "가.md", "content": text}, [])
        assert ("d_162c5bc9" not in data) is is_stripped and ("근거 번호 3개는 빼고 저장" in reason) is is_stripped
    assert "strip_citations" not in config["tools"]["create"]


# 양식 폴더 (US10) => 색인하지 않아도 이름을 말한 양식을 찾아 구성을 보여 줌. 경로는 내보내지 않고, 폴더 밖 · 바로가기는 안 됨
def test_form_folder_is_searched_and_previewed(tmp_path):
    from test_blank_form import FIELDS, training_docx, training_hwpx
    folder = tmp_path / "양식모음"
    (folder / "한글").mkdir(parents=True)
    for name in ["거래명세서.docx", "급여명세서.docx", "~$거래명세서.docx", "거래처방문보고서.docx"]:
        (folder / name).write_bytes(training_docx())
    (folder / "한글" / "거래명세서.hwpx").write_bytes(training_hwpx())
    original = (folder / "거래명세서.docx").read_bytes()
    (tmp_path / "밖_거래명세서.docx").write_bytes(training_docx())
    (folder / "거래명세서 바로가기.docx").symlink_to(tmp_path / "밖_거래명세서.docx")

    async def work():
        site = Site(tmp_path)
        site.config["recipes"]["form_dirs"] = [str(folder)]
        saved = tmp_path / "레시피" / "문서초안작성"
        saved.mkdir(parents=True)
        (saved / "SKILL.md").write_text("---\nname: 문서초안작성\ndescription: 초안\nallowed-tools: search_docs, get_document, create_document\n---\n1. 쓴다\n", encoding="utf-8")
        desk = RunTemplates(config=site.config, parser=FormParser(), store=FakeIndex({}), groups=["all"])
        rows = await desk.suggest("문서초안작성", text="거래명세서 템플릿에 거래대상: 가온테크, 담당자: 홍길동 작성해줘")
        assert [(row["name"], row["place"]) for row in rows] == [("거래명세서.docx", "양식 폴더"), ("거래명세서.hwpx", "양식 폴더")] and str(tmp_path) not in str(rows)
        assert [row["name"] for row in await desk.suggest("문서초안작성", text="거래명세서 한글로 써줘")][0] == "거래명세서.hwpx"
        assert await desk.suggest("문서초안작성", text="체육대회 안내문 써줘") == []
        shown = await desk.preview(rows[0]["id"])
        assert shown["items"] == FIELDS and shown["text"].endswith("\n…") and len(shown["text"]) <= 1502 and desk.key == ""
        for wrong in ["file:0000000000000000", "file:/etc/hosts", "doc:d_9"]:
            for ask in [desk.preview, desk.choose]:
                with pytest.raises(RecipeError):
                    await ask(wrong)
        await desk.choose(rows[0]["id"])
        assert desk.snapshot()["template"]["keeps_form"] and desk.snapshot()["template"]["items"] == FIELDS
        await desk.aclose()
        assert (folder / "거래명세서.docx").read_bytes() == original                       # 원래 양식은 읽기만
    asyncio.run(work())
    for wrong in ["폴더", [3], [""]]:
        with pytest.raises(RecipeError, match="form_dirs"):
            recipe_settings({"recipes": {"form_dirs": wrong}})


class FormParser:
    async def read_text(self, path, timeout_sec, max_ocr_pages):
        from da_core import FileText
        return FileText(text="| 거래일시 |  |\n" * 200, warnings=[])


#----------------------------------------------------------------------
# 레시피를 고르지 않은 질문 → 비슷한 레시피 (DA-044 US11)
#----------------------------------------------------------------------
MATCH_RECIPES = {
    "문서초안작성": "description: 초안을 저장\nexamples: 보고서, 회의록, 양식\nallowed-tools: search_docs, get_document, create_document\nfill-blanks: true",
    "숙박비확인": "description: 출장 숙박비 한도\nallowed-tools: search_docs",
    "규정요약저장": "description: 규정을 요약해 저장\nallowed-tools: search_docs, create_document",
}


def match_config(tmp_path)->dict:
    config = Site(tmp_path).config
    for name, head in MATCH_RECIPES.items():
        folder = tmp_path / "레시피" / name
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "SKILL.md").write_text(f"---\nname: {name}\n{head}\n---\n1. 쓴다\n", encoding="utf-8")
    return config


# 뜻 점수 대신 낱말로 정한 벡터 => '요약' 이 있는 글끼리만 가까움
class WordEmbedder:
    def __init__(self, is_down=False):
        self.is_down, self.sent = is_down, []

    async def embed(self, texts):
        from da_core import PortError
        if self.is_down:
            raise PortError("embed", "붙지 못함")
        self.sent.append(texts)
        return [[1.0, 0.0] if "요약" in text else [0.0, 1.0] for text in texts]


@pytest.mark.parametrize("text, expected", [
    ("교육결과보고서 문서초안작성해줘. 교육자는 홍길동", ["문서초안작성"]),
    ("회의록 만들어줘", ["문서초안작성"]),
    ("출장 숙박비 한도 알려줘", ["숙박비확인"]),
    ("휴가 규정 요약해서 한글 파일로 저장해줘", ["규정요약저장"]),
    ("휴가는 며칠이야?", []), ("출장보고서 작성 방법 알려줘", []), ("출장보고서는 언제까지 내야 해?", []), ("이 파일 요약해줘", []),
    ("출장보고 초안 레시피 만들어줘", []), ("/recipe 숙박비확인", []), ("  ", []),
])
def test_similar_recipe_is_found(tmp_path, text, expected):
    from da_app.recipes.match import RecipeMatcher
    matcher = RecipeMatcher(config=match_config(tmp_path), embedder=WordEmbedder())
    assert [recipe.name for recipe in asyncio.run(matcher.find(text))] == expected


# 임베딩 서버가 꺼져 있어도 이름으로 찾고, 레시피의 벡터는 한 번만 셈함
def test_matcher_survives_and_remembers(tmp_path):
    from da_app.recipes.match import RecipeMatcher
    config = match_config(tmp_path)
    text = "휴가 규정 요약해서 한글 파일로 저장해줘"
    assert [recipe.name for recipe in asyncio.run(RecipeMatcher(config=config, embedder=WordEmbedder(is_down=True)).find("숙박비 한도는?"))] == ["숙박비확인"]
    assert [recipe.name for recipe in asyncio.run(RecipeMatcher(config=config).find("숙박비 한도는?"))] == ["숙박비확인"]
    embedder = WordEmbedder()
    matcher = RecipeMatcher(config=config, embedder=embedder)
    asyncio.run(matcher.find(text))
    asyncio.run(matcher.find(text))
    assert len(embedder.sent[0]) > 1 and embedder.sent[1] == [text]


# fill-blanks 를 적은 레시피만 양식의 빈칸을 채우게 함
def test_blanks_are_filled_only_when_asked(tmp_path):
    from da_app.recipes.maker.write import SKIP_BLANK_LINE
    from da_app.recipes.run_template import FILL_BLANK_LINE
    from test_blank_form import training_docx
    config = match_config(tmp_path)
    path = tmp_path / "교육결과보고서.docx"
    path.write_bytes(training_docx())

    async def work():
        desk = RunTemplates(config=config, parser=FormParser(), store=FakeIndex({}), groups=["all"])
        config["recipes"]["form_dirs"] = [str(tmp_path)]
        rows = await desk.suggest("문서초안작성", text="교육결과보고서 작성해줘")
        await desk.choose(rows[0]["id"])
        outline, _ = desk.take(desk.key)
        filled = with_template(recipe=find_recipe(config=config, name="문서초안작성"), outline=outline).steps
        kept = with_template(recipe=find_recipe(config=config, name="규정요약저장"), outline=outline).steps
        await desk.aclose()
        assert FILL_BLANK_LINE in filled and SKIP_BLANK_LINE not in filled
        assert SKIP_BLANK_LINE in kept and FILL_BLANK_LINE not in kept
    asyncio.run(work())


#----------------------------------------------------------------------
# 부르는 말(examples) · 목록 파일(index.md) (DA-044 US12)
#----------------------------------------------------------------------
def add_recipe(tmp_path, name, head):
    folder = tmp_path / "레시피" / name
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "SKILL.md").write_text(f"---\nname: {name}\n{head}\n---\n1. 쓴다\n", encoding="utf-8")


def found_names(config, text)->list:
    from da_app.recipes.match import RecipeMatcher
    return [recipe.name for recipe in asyncio.run(RecipeMatcher(config=config).find(text))]


# 소스를 고치지 않고 레시피만 더해도 권하고, 부르는 말을 고치면 바로 따름
def test_new_recipe_needs_no_code_change(tmp_path):
    config = match_config(tmp_path)
    assert found_names(config, "미팅룸 잡아줘 내일 3시") == []
    add_recipe(tmp_path, "회의실예약", "description: 회의실을 예약함\nexamples: 미팅룸 잡아줘, 자리 줘\nallowed-tools: run_app_steps")
    assert found_names(config, "미팅룸 잡아줘 내일 3시") == ["회의실예약"] and found_names(config, "회의실 예약해줘") == ["회의실예약"]
    assert found_names(config, "창가 자리 줘") == ["회의실예약"] and found_names(config, "옆자리 줘") == []       # 짧은 말은 낱말이 시작하는 곳에서만
    assert found_names(config, "미팅룸은 어디에서 잡아?") == []                                                  # 묻는 말에는 권하지 않음
    index = (tmp_path / "레시피" / "index.md").read_text(encoding="utf-8")
    assert "| 회의실예약 | 회의실을 예약함 | 프로그램 다루기 | 미팅룸 잡아줘, 자리 줘 |" in index and "| 숙박비확인 |" in index
    add_recipe(tmp_path, "회의실예약", "description: 회의실을 예약함\nexamples: 공간 빌려줘\nallowed-tools: run_app_steps")
    assert found_names(config, "미팅룸 잡아줘 내일 3시") == [] and found_names(config, "3층 공간 빌려줘") == ["회의실예약"]


# 문서를 쓰는 레시피가 여럿이면 길게 맞은 것만. 요약은 요약하는 레시피만
def test_more_exact_recipe_wins(tmp_path):
    config = match_config(tmp_path)
    add_recipe(tmp_path, "출장보고서초안", "description: 출장 보고서\nexamples: 출장보고서, 출장 보고서 써줘\nallowed-tools: search_docs, create_document")
    assert found_names(config, "부산 출장보고서 써줘") == ["출장보고서초안"] and found_names(config, "점검 보고서 써줘") == ["문서초안작성"]
    assert found_names(config, "보고서 요약해서 파일로 만들어줘") == []


@pytest.mark.parametrize("value, expected, is_readable", [
    (None, [], True), ("카톡, 연차 내줘 ,, 카톡", ["카톡", "연차 내줘"], True), (["카톡", " 연차  내줘"], ["카톡", "연차 내줘"], True),
    (3, [], False), (["카톡", 3], ["카톡"], False), ("가" * 41, [], False), (", ".join(f"말{number}" for number in range(61)), [f"말{number}" for number in range(60)], False),
])
def test_examples_are_read(value, expected, is_readable):
    from da_app.recipes.store import parse_examples
    assert parse_examples(value) == (expected, is_readable)


# 목록 파일 : 달라졌을 때만 쓰고, 사람이 만든 것 · 링크는 건드리지 않고, 표가 깨지지 않음
def test_index_file_is_kept_safely(tmp_path):
    from da_app.recipes.index_file import update_index
    config = match_config(tmp_path)
    path = tmp_path / "레시피" / "index.md"
    assert update_index(config) == str(path) and update_index(config) == ""
    add_recipe(tmp_path, "세로줄", "description: 가 | 나\nallowed-tools: search_docs")
    add_recipe(tmp_path, "깨짐", "description: 도구 없음")
    update_index(config)
    text = path.read_text(encoding="utf-8")
    assert "가 \\| 나" in text and "쓸 수 없음: allowed-tools" in text and [name.name for name in path.parent.glob(".index-*")] == []
    path.write_text("# 내가 쓴 목록\n", encoding="utf-8")
    assert update_index(config) == "" and path.read_text(encoding="utf-8") == "# 내가 쓴 목록\n"
    path.unlink()
    outside = tmp_path / "밖.md"
    outside.write_text("<!-- deepagent 가 만든 목록", encoding="utf-8")
    path.symlink_to(outside)
    assert update_index(config) == "" and outside.read_text(encoding="utf-8") == "<!-- deepagent 가 만든 목록"
    assert update_index({"recipes": {"dirs": [str(tmp_path / "없음")]}}) == "" and not (tmp_path / "없음").exists()


# 새로 만들 때 AI 가 낸 부르는 말도 저장하고 목록에 넣음. 낱말 하나는 아무 데나 걸리므로 뺌
def test_made_recipe_has_examples(tmp_path):
    idea = {**IDEA, "examples": ["출장 다녀온 보고 써줘", "문서", "출장, 결과 정리해줘", 3, "가 " * 40]}

    async def work():
        async with Site(tmp_path, idea, STEPS, "의견") as site:
            state = await quick(site)
            assert state["draft"]["examples"] == ["출장 다녀온 보고 써줘", "출장 결과 정리해줘"]
            await site.post("/save", {"name": "출장보고", "sha": state["draft"]["sha"]})
            assert find_recipe(config=site.config, name="출장보고").examples == state["draft"]["examples"]
            assert "출장 다녀온 보고 써줘" in (tmp_path / "레시피" / "index.md").read_text(encoding="utf-8")
    asyncio.run(work())
