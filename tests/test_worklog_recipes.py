#----------------------------------------------------------------------
# 한 일을 묻는 레시피 시험 (DA-052 T020 · T028) — 맞는 말에만 불리는지, 도구가 다른 곳에 새지 않는지
#----------------------------------------------------------------------
import shutil
from datetime import datetime, timedelta

import pytest

from da_app.recipes import RecipeError
from da_app.recipes.match import RecipeMatcher
from da_app.recipes.store import check_tools, find_recipe, open_read_only_recipe
from da_app.worklog_setup import WorkDesk, work_store
from da_core import BlockContext
from da_worklog import WorkDraft
from da_worklog.block import WorkToolBlock

ASKS = ["안 끝난 거 있어?", "하던 일 뭐 있어", "어제 하던 거 알려줘", "마무리 안 된 일 있어?", "지난주에 뭐 했지?", "만들다 만 문서 있어?", "내가 어제 너한테 시킨 일이 뭐였지", "이번 주에 내가 뭐 했지",
        "이번 주 한 일 정리해줘", "한 주 정리해줘", "최근에 내가 한 작업 보여줘", "저장 안 한 초안 있어?", "아까 하던 작업 이어서 할래", "덜 끝난 일 알려줘", "지난주에 내가 만든 거 뭐야",
        "오늘 내가 뭐 했어?", "못 끝낸 일 있나", "그제 무슨 작업 했지", "일주일 동안 한 일 모아줘", "월요일에 내가 뭘 부탁했지"]
NOT_ASKS = ["숙박비 한도가 얼마야", "주간보고 만들어줘", "이번 주 회의 일정 알려줘", "지난주 회의록 찾아줘", "출장 계획서 만들어줘", "작년에 체결한 계약서 찾아줘", "경조사 규정 정리해줘", "미완료 계약 목록 찾아줘",
            "재택근무는 일주일에 몇 번까지 돼?", "인수인계서에 적힌 하던 일 목록 찾아줘", "업무 마무리 절차 알려줘", "지난달 매출 정리해줘", "어제 올라온 공지 찾아줘", "한빛재단과 한 일이 뭐야", "출장 뒤에 해야 하는 일이 뭐야",
            "새 메일 왔어?", "최근 개정된 지침 알려줘", "봄 행사 포스터 그려줘", "연차는 언제까지 써야 해", "지난주 뉴스 정리해줘"]


@pytest.fixture
def config(tmp_path):
    for name in ["하던일확인", "한주정리", "문서초안작성"]:
        source = next(folder for folder in ["레시피/" + name, "config/recipes/" + name] if shutil.os.path.isdir(folder))
        shutil.copytree(source, tmp_path / "레시피" / name)
    return {"recipes": {"dirs": [str(tmp_path / "레시피")]}, "worklog": {"enabled": True, "file": str(tmp_path / "w.sqlite")},
            "tools": {"enabled": ["rag", "create"], "rag": {"block": "da_tool_rag:RagToolBlock"}, "create": {"block": "da_tool_document:CreateToolBlock"}}}


async def names_for(config, text)->list[str]:
    return [recipe.name for recipe in await RecipeMatcher(config=config, embedder=None).find(text)]


async def test_asks_call_work_recipes(config):
    missed = [text for text in ASKS if not set(await names_for(config, text)) & {"하던일확인", "한주정리"}]
    assert len(missed) <= 2, missed
    assert await names_for(config, "이번 주 한 일 정리해줘") == ["한주정리"]
    assert await names_for(config, "안 끝난 거 있어?") == ["하던일확인"]


async def test_other_questions_do_not(config):
    wrong = [text for text in NOT_ASKS if set(await names_for(config, text)) & {"하던일확인", "한주정리"}]
    assert wrong == []


async def test_off_means_never(config):
    config["worklog"]["enabled"] = False
    assert await names_for(config, "안 끝난 거 있어?") == []
    with pytest.raises(RecipeError, match="작업 장부를 켜야"):
        check_tools(config=config, recipe=find_recipe(config=config, name="하던일확인"))


def test_no_schedule_and_no_mixing(config, tmp_path):
    with pytest.raises(RecipeError, match="예약에서는"):
        open_read_only_recipe(config, "하던일확인")
    path = tmp_path / "레시피" / "하던일확인" / "SKILL.md"
    path.write_text(path.read_text().replace("allowed-tools: find_my_work", "allowed-tools: find_my_work, create_document"))
    with pytest.raises(RecipeError, match="함께 쓸 수 없습니다"):
        check_tools(config=config, recipe=find_recipe(config=config, name="하던일확인"))


async def test_tool_shows_only_book(config):
    store = work_store(config)
    now = datetime.now().astimezone()
    store.add(WorkDraft(kind="문서", state="rejected", request="부산 출장 계획서 만들어줘"), now=now - timedelta(days=1))
    store.add(WorkDraft(kind="문서", state="done", request="안내문 써줘", files=["/아무/데나/안내문.docx"]), now=now)
    block = WorkToolBlock()
    tool = block.build_tools(BlockContext(settings={}, groups=["all"], ports={"work_desk": WorkDesk(config)}))[0]
    text = await tool.ainvoke({"days": 7})
    assert "모두 2건" in text and "안내문.docx" in text and "/아무/데나" not in text
    text = await tool.ainvoke({"days": 7, "state": "안 끝남"})
    assert "모두 1건" in text and "부산 출장" in text
    assert "장부에 없습니다" in await tool.ainvoke({"words": "없는말"})
    assert [spec.side_effect for spec in block.info().tools] == ["read"]
