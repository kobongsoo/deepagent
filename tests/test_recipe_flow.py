#----------------------------------------------------------------------
# 레시피 만들기 흐름의 시험 (DA-044 US1 · US5) — 묻기 → 초안 → 시험 → 고치기 → 등록
#----------------------------------------------------------------------
import asyncio
import json
import os

import pytest

from da_app.recipes import RecipeError, find_recipe, list_recipes
from da_app.recipes.maker.criteria import OutputFile, Sample, TrialRun, ungrounded_values
from da_app.recipes.maker.flow import RecipeMaker, WrongStage
from da_app.recipes.maker.template import Outline, OutlineItem
from da_app.recipes.maker.write import read_extension, read_topics
from maker_fakes import ANSWERS, GOOD, IDEA, STEPS, FakeModel, FakeRun, good_behave, maker_config

REQUEST = "출장 결과보고 초안 쓰는 레시피 만들어줘"


def make(tmp_path, *replies, behave=good_behave, **settings):
    model, run = FakeModel(*replies), FakeRun(behave)
    return RecipeMaker(config=maker_config(tmp_path, **settings), model=model, run=run), model, run


def go(maker, answers=ANSWERS, request=REQUEST, outline=None, test=True):
    async def work():
        await maker.start(text=request, outline=outline)
        if maker.stage == "asking":
            await maker.answer(answers)
        if test and maker.stage == "review":
            await maker.test()
    asyncio.run(work())
    return maker


def files_in(folder)->list:
    return [name for _, _, names in os.walk(folder) for name in names]


#######################################################################################################
# 만들기
#######################################################################################################
def test_make_and_save(tmp_path):
    maker, model, run = make(tmp_path, IDEA, STEPS, "의견입니다")
    go(maker, test=False)
    assert maker.stage == "review" and len(maker.questions) <= 3 and maker.is_ai_outline
    assert "'## 목적', '## 결과'" in maker.draft.steps and maker.draft.tools == ["search_docs", "get_document", "create_document"]
    assert [criterion.kind for criterion in maker.criteria] == ["file", "headings", "grounded", "absent_topic", "finished"]
    asyncio.run(maker.test())
    assert (maker.stage, maker.round, maker.opinion) == ("passed", 1, "의견입니다")
    assert files_in(tmp_path / "레시피") == [] and not (tmp_path / "저장").exists()            # 승인 전에는 아무것도 없음
    path = maker.save(name="출장보고", sha=maker.draft.sha())                                   # 이름만 바꾸는 것은 됨
    assert sorted(files_in(tmp_path / "레시피")) == ["SKILL.md", "index.md", "시험결과.json", "시험기준.yaml"]
    recipe = find_recipe(config=maker.config, name="출장보고")
    assert recipe.is_made and recipe.path == path and recipe.test_state.startswith("시험 통과 (")
    result = (tmp_path / "레시피" / "출장보고" / "시험결과.json").read_text(encoding="utf-8")
    assert "부산" not in result and "점검" not in result and json.loads(result)["verdict"] == "pass"


def test_repair_keeps_criteria_and_hides_final_and_document(tmp_path):
    # 처음 단계에서는 '결과' 제목을 빠뜨리고 비용을 지어냄. 고친 단계('고침')에서는 맞게 함
    def behave(recipe, sample):
        if sample.role == "absent":
            return None
        return GOOD if "고침" in recipe.steps else "## 목적\n문서글비밀 비용은 77만원"
    maker, model, run = make(tmp_path, IDEA, STEPS, STEPS + "\n4. 고침", "의견", behave=behave)
    go(maker, test=False)
    before = [criterion.row() for criterion in maker.criteria]
    asyncio.run(maker.test())
    assert (maker.stage, maker.round) == ("passed", 2) and [criterion.row() for criterion in maker.criteria] == before
    repair_input = model.seen[2]
    assert "제목 '결과'" in repair_input and "문서글비밀" not in repair_input and "77" not in repair_input and "광주" not in repair_input
    assert maker.changes == ["+ 4. 고침"]
    # 1번째 시험에서는 마지막 확인용을 아껴 두고, 고친 뒤에는 모든 표본을 다시 돌림
    assert [topic for _, topic in run.calls] == ["부산 지사 점검", "남극 기지 방문", "부산 지사 점검", "남극 기지 방문", "광주 전시회"]


def test_only_final_failing_is_not_repaired(tmp_path):
    def behave(recipe, sample):
        return "## 목적\n점검" if sample.role == "final" else good_behave(recipe, sample)
    maker, model, run = make(tmp_path, IDEA, STEPS, behave=behave)
    go(maker)
    assert (maker.stage, maker.round, len(model.seen)) == ("failed", 1, 2)


def test_stops_after_three_rounds_and_cannot_save(tmp_path):
    maker, model, run = make(tmp_path, IDEA, STEPS, STEPS, STEPS, behave=lambda recipe, sample: "## 목적\n점검")
    go(maker)
    assert (maker.stage, maker.round, maker.can_save()) == ("failed", 3, False)
    with pytest.raises(WrongStage):
        maker.save(name="가", sha=maker.draft.sha())
    maker.stage = "passed"                                                  # 단계를 속여도 합격한 지문이 없음
    with pytest.raises(WrongStage):
        maker.save(name="가", sha=maker.draft.sha())
    assert files_in(tmp_path / "레시피") == []


def test_edit_after_pass_needs_new_test(tmp_path):
    maker, _, _ = make(tmp_path, IDEA, STEPS, "의견", "의견")
    go(maker)
    seen_sha = maker.draft.sha()
    maker.edit(steps=maker.draft.steps + "\n5. 승인 없이 저장한다")
    assert not maker.can_save()
    for sha in [seen_sha, maker.draft.sha()]:
        with pytest.raises(WrongStage, match="다시 시험"):
            maker.save(name="가", sha=sha)
    asyncio.run(maker.test())
    assert maker.can_save()
    maker.edit(topics=["다른 주제", "또 다른 주제"])                          # 기준 · 표본이 바뀌어도 다시 시험
    assert not maker.can_save()


def test_edit_rules(tmp_path):
    maker, _, _ = make(tmp_path, IDEA, STEPS)
    go(maker, test=False)
    with pytest.raises(RecipeError, match="뺄 수만"):
        maker.edit(tools=["search_docs", "bash"])
    maker.edit(items=[{"name": "목적"}, {"name": "비용"}])
    assert "'## 목적', '## 비용'" in maker.draft.steps and "## 결과" not in maker.draft.steps          # 붙인 줄도 함께 바뀜
    maker.edit(steps=STEPS + "\n- 목적을 쓴다")
    with pytest.raises(RecipeError, match="필수 제목이 단계 글에 없습니다: 비용"):
        asyncio.run(maker.test())
    with pytest.raises(RecipeError, match="같은 이름"):
        maker.edit(items=[{"name": "목적"}, {"name": "목적"}])
    with pytest.raises(RecipeError, match="2개 이상"):
        maker.edit(topics=["하나"])


@pytest.mark.parametrize("request_text, idea, reason", [
    ("보고서를 메일로 보내는 레시피", {**IDEA, "impossible": "메일 보내기"}, "아직 만들 수 없는 일입니다: 메일 보내기"),
    ("아무거나", "읽을 수 없는 답", "AI 의 답을 읽지 못했습니다"),
])
def test_cannot_make(tmp_path, request_text, idea, reason):
    maker, _, _ = make(tmp_path, idea, idea)
    go(maker, request=request_text)
    assert maker.stage == "idle" and reason in maker.error


def test_secret_and_disabled(tmp_path):
    maker, model, _ = make(tmp_path)
    with pytest.raises(RecipeError, match="비밀번호"):
        go(maker, request="password: abcd1234!! 로 들어가는 레시피")
    assert model.seen == []
    maker, _, _ = make(tmp_path, enabled=False)
    with pytest.raises(RecipeError, match="꺼져 있습니다"):
        go(maker)


def test_question_only_request_asks_first(tmp_path):
    maker, model, _ = make(tmp_path, {**IDEA, "makes_file": False}, {**IDEA, "makes_file": False}, "1. search_docs 로 찾는다.\n2. 답한다.")
    go(maker, answers={**ANSWERS, "confirm": ""})
    assert maker.stage == "idle" and "그냥 물어보세요" in maker.error and len(model.seen) == 1
    go(maker, answers={**ANSWERS, "confirm": "y"}, test=False)
    assert maker.draft.tools == ["search_docs", "get_document"] and maker.criteria[0].kind == "citation"


def test_same_name_gets_new_name_and_is_not_overwritten(tmp_path):
    maker, _, _ = make(tmp_path, IDEA, STEPS, "의견")
    folder = tmp_path / "레시피" / "출장결과보고초안"
    folder.mkdir(parents=True)
    (folder / "SKILL.md").write_text("내 것", encoding="utf-8")
    go(maker)
    assert maker.draft.name == "출장결과보고초안2"
    with pytest.raises(RecipeError, match="같은 이름"):
        maker.save(name="출장결과보고초안", sha=maker.draft.sha())
    (tmp_path / "레시피" / "빈폴더").mkdir()                                  # 목록에는 없지만 폴더가 있음
    with pytest.raises(RecipeError, match="같은 이름이 있어"):
        maker.save(name="빈폴더", sha=maker.draft.sha())
    assert files_in(tmp_path / "레시피") == ["SKILL.md"] and maker.stage == "passed"


def test_time_limit_and_stop(tmp_path):
    maker, _, _ = make(tmp_path, IDEA, STEPS)
    go(maker, test=False)

    async def slow(**options):
        await asyncio.sleep(30)
    maker.run = slow
    maker.settings["time_limit_sec"] = 0.05
    asyncio.run(maker.test())
    assert maker.stage == "unknown" and "시간 상한" in maker.error and not maker.can_save()

    async def stop():
        maker.settings["time_limit_sec"] = 100
        task = asyncio.create_task(maker.test())
        await asyncio.sleep(0.05)
        assert maker.stage == "testing"
        with pytest.raises(WrongStage):
            maker.edit(name="가")
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
    asyncio.run(stop())
    assert maker.stage == "review" and "멈췄습니다" in maker.error and [state.state for state in maker.states] == ["wait"] * 3


def test_opinion_only_from_inside_and_does_not_change_verdict(tmp_path):
    maker, model, _ = make(tmp_path, IDEA, STEPS)
    maker.config["llm"]["base_url"] = "https://api.example.com/v1"
    go(maker)
    assert (maker.stage, maker.opinion, len(model.seen)) == ("passed", "", 2)
    maker, model, _ = make(tmp_path, IDEA, STEPS)                             # 의견을 받다 오류가 나도 합격은 그대로
    go(maker)
    assert (maker.stage, maker.opinion) == ("passed", "")


def test_try_once_does_not_change_verdict(tmp_path):
    maker, _, run = make(tmp_path, IDEA, STEPS, "의견")
    go(maker)
    run.behave = lambda recipe, sample: "## 목적\n점검"
    asyncio.run(maker.try_once("세종 창고 실사"))
    assert maker.tries[0].state == "fail" and maker.stage == "passed" and maker.can_save()


#######################################################################################################
# 템플릿과 함께
#######################################################################################################
def test_outline_goes_to_steps_and_criteria(tmp_path):
    outline = Outline(source="upload", items=[OutlineItem("출장 목적"), OutlineItem("출장 일정", columns=["일자", "장소"]), OutlineItem("첨부", required=False)])
    maker, model, _ = make(tmp_path, IDEA, STEPS)
    go(maker, outline=outline, test=False)
    assert [question["id"] for question in maker.questions] == ["topics", "absent"] and not maker.is_ai_outline
    assert "'## 출장 일정'" in maker.draft.steps and "일자 | 장소" in maker.draft.steps
    assert maker.criteria[1].names == ("출장 목적", "출장 일정")


def test_bad_outline_is_refused(tmp_path):
    maker, model, _ = make(tmp_path)
    for name in ["홍길동 과장 출장", "1,250,000원 지출"]:
        with pytest.raises(RecipeError, match="이름 · 금액 · 날짜"):
            go(maker, outline=Outline(source="text", items=[OutlineItem(name)]))
    assert model.seen == []


#######################################################################################################
# 다시 시험 (US5)
#######################################################################################################
def test_retest_saved_recipe(tmp_path):
    maker, _, run = make(tmp_path, IDEA, STEPS, "의견")
    go(maker)
    maker.save(name="출장보고", sha=maker.draft.sha())
    path = tmp_path / "레시피" / "출장보고" / "SKILL.md"
    before = path.read_bytes()

    # 1) 그대로면 물음 없이 바로 시험
    maker.open_saved("출장보고")
    assert maker.stage == "review"
    run.behave = lambda recipe, sample: None                                  # 이제 파일이 생기지 않음
    asyncio.run(maker.test())
    assert (maker.stage, maker.round) == ("failed", 1) and path.read_bytes() == before        # 고치지 않음
    assert list_recipes(maker.config)[0].test_state.startswith("시험 불합격")
    with pytest.raises(WrongStage):
        maker.edit(steps="1. 다른 일")

    # 2) 손으로 고치면 '시험한 뒤 바뀜'
    path.write_bytes(before + "4. 더함\n".encode())
    assert list_recipes(maker.config)[0].test_state == "시험한 뒤 바뀜"


def test_retest_hand_written_recipe(tmp_path):
    maker, _, _ = make(tmp_path)
    folder = tmp_path / "레시피" / "내것"
    folder.mkdir(parents=True)
    (folder / "SKILL.md").write_text("---\nname: 내것\ndescription: 내 것\nallowed-tools: search_docs, create_document\n---\n1. 한다\n", encoding="utf-8")
    assert list_recipes(maker.config)[0].test_state == "시험 안 함"
    maker.open_saved("내것")
    assert maker.stage == "asking"
    maker.answer_saved({"headings": "목적", "topics": "부산, 광주", "absent": "남극"})
    asyncio.run(maker.test())
    assert maker.stage == "passed" and not maker.can_save()
    assert sorted(files_in(folder)) == ["SKILL.md", "시험결과.json", "시험기준.yaml"]


def test_retest_refuses_screen_recipe(tmp_path):
    maker, _, _ = make(tmp_path)
    folder = tmp_path / "레시피" / "화면"
    folder.mkdir(parents=True)
    (folder / "SKILL.md").write_text("---\nname: 화면\ndescription: 화면\nallowed-tools: fill_web_form\n---\n1. 한다\n", encoding="utf-8")
    with pytest.raises(RecipeError, match="아직 시험할 수 없습니다"):
        maker.open_saved("화면")


# 답에 적힌 임시 폴더 경로의 숫자는 지어낸 값이 아님
def test_path_in_answer_is_not_a_value():
    folder = "/private/tmp/recipe-test/20261231-115554-3cf36c50/1-1"
    file = OutputFile(name="가.md", path=folder + "/가.md", text="비용은 5만원")
    run = TrialRun(sample=Sample("부산"), folder=folder, files=[file], source_texts=["비용은 5만원"], answer=f'저장: {file.path} · {folder[8:]}/나.md')
    assert ungrounded_values(text=run.file_text() + run.answer_text(), run=run) == []


def test_read_user_words():
    assert read_extension("목적, 결과. 워드로", [".docx"]) == ".docx" and read_extension("한글 파일로", [".hwpx"]) == ".hwpx"
    assert read_extension("한글날 행사", [".hwpx"]) == "" and read_topics("가, 나\n다,가") == ["가", "나", "다"]


# 문서 글은 회사 안 모델에만 => 바깥 모델이면 항목을 묻지 않고, 합격한 뒤의 의견도 받지 않음
def test_document_text_goes_only_to_inside_model(tmp_path):
    async def work():
        config = maker_config(tmp_path)
        config["llm"]["base_url"] = "https://api.example.com/v1"
        model = FakeModel(IDEA, STEPS)
        maker = RecipeMaker(config=config, model=model, run=FakeRun(good_behave))
        with pytest.raises(RecipeError, match="사내"):
            maker.get_inside_model()
        await maker.start(text="출장 결과보고 초안 쓰는 레시피 만들어줘")
        await maker.answer(ANSWERS)
        await maker.test()
        assert maker.stage == "passed" and maker.opinion == "" and len(model.seen) == 2 and "비용은 5만원" not in "".join(model.seen)
    asyncio.run(work())
