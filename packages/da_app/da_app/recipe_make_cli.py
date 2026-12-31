#----------------------------------------------------------------------
# 레시피 만들기 · 시험 명령 (DA-044) — deepagent recipe make · test, chat 의 /recipe make · test
# - 흐름과 판정은 recipes/maker/flow.py (웹과 같은 코드). 여기는 묻고 보이는 일만
# - 등록은 터미널에서 [y] 를 눌렀을 때만. 파이프로 넣은 y 는 받지 않음
#
# 호출 예시
# code = run_make(config=config, text='출장 결과보고 초안 쓰는 레시피 만들어줘', template='', recorder=recorder)
#----------------------------------------------------------------------
import asyncio
import json
import os
import re
import sys

from da_core import remove_hidden_characters

from .recipes import RecipeError
from .recipes.maker.flow import ROLE_LABELS, RecipeMaker, check_maker_enabled
from .recipes.maker.template import Outline, list_templates, locate_template, open_named_template, outline_from_file
from .recipes.maker.write import TOOL_LABELS, ask_items

__all__ = ["looks_like_make_request", "run_make", "run_test", "write_history"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
EXIT_DONE, EXIT_NOT_DONE, EXIT_CANNOT = 0, 1, 2
STATE_MARKS = {"pass": "✓", "fail": "✗", "unknown": "?"}
# '주간보고 초안 레시피 만들어줘' => 묻고 나서 시작하므로 넉넉히 봐도 됨. '레시피 만드는 법 알려줘' 는 질문
MAKE_REQUEST = re.compile(r"레시피\s*(?:를|을|하나|좀|도)?\s*(?:새로\s*)?(?:하나\s*)?(?:만들어|추가해|생성해|만들자|만들래|만들고\s*싶)")
ASKING_HOW = re.compile(r"(?:방법|어떻게|뭐야|무엇|만들어져|만들어진)")


# 레시피를 만들어 달라는 말로 보이는지 (맞으면 만들지 묻는다)
def looks_like_make_request(text:str)->bool:
    return MAKE_REQUEST.search(text) is not None and ASKING_HOW.search(text) is None


def _say(text:str=""):
    print(remove_hidden_characters(text), file=sys.stderr, flush=True)


def _read_line(prompt:str)->str:
    print(prompt, end="", file=sys.stderr, flush=True)
    line = sys.stdin.readline()
    if line == "":                                      # 입력이 끝남 (Ctrl+D · 파이프)
        _say()
    return line.strip()


def _is_yes(text:str)->bool:
    return text.lower() in ["y", "yes", "예", "네"]


# 시험이 도는 동안 표본이 끝날 때마다 한 줄
class _Progress:
    def __init__(self):
        self.shown:set = set()
        self.round = 0
        self.stage = ""

    def __call__(self, maker):
        if maker.stage == "fixing" and self.stage != "fixing":
            _say("단계를 고쳐 다시 시험합니다")
        self.stage = maker.stage
        if maker.round != self.round and maker.round > 0:
            self.round, self.shown = maker.round, set()
            _say(f'시험 {maker.round}번째')
            for line in maker.changes:
                _say(f'  바뀐 단계 {line}')
        for index, state in enumerate(maker.states):
            if index in self.shown or state.state not in STATE_MARKS or maker.round == 0:
                continue
            self.shown.add(index)
            _say(sample_line(state))


# 표본 하나의 결과 줄 '  ✗ 대전 협력사 교육 (12초) — 제목 '비용' 이(가) 없음'
def sample_line(state)->str:
    label = f' ({ROLE_LABELS[state.role]})' if ROLE_LABELS[state.role] != "" else ""
    reason = f' — {" · ".join(state.reasons)}' if len(state.reasons) > 0 else ""
    return f'  {STATE_MARKS.get(state.state, "·")} {state.text}{label} {state.elapsed_sec:.0f}초{reason}'


#----------------------------------------------------------------------
# --template 값 → 구성 => 등록된 이름 · 내 템플릿 이름 · 파일 경로 차례로
#----------------------------------------------------------------------
async def _open_template(config:dict, maker:RecipeMaker, template:str)->Outline:
    from .app import App

    app = App(config=config, notify=lambda text: None)
    try:
        for row in list_templates(config):
            if row["name"] == template:
                return await open_named_template(config=config, parser=app.parser, template_id=row["id"])
        path, names = locate_template(config=config, path_text=template)
        if os.path.isdir(path):
            raise RecipeError(f'폴더입니다. 문서 하나를 적어 주세요: {" · ".join(names) if len(names) > 0 else "(문서 없음)"}')

        async def ask(text:str)->list:
            return await ask_items(model=maker.get_inside_model(), text=text)
        return await outline_from_file(parser=app.parser, path=path, source="path", ask_items=ask)
    finally:
        await app.aclose()


# 초안과 기준 보이기
def _show_draft(maker:RecipeMaker):
    _say(f'\n── 레시피 초안: {maker.draft.name} ──')
    _say("쓸 도구: " + " · ".join(f'{name}({TOOL_LABELS[name]})' for name in maker.draft.tools))
    _say(maker.draft.steps)
    _say("── 합격 기준 (확인하면 바뀌지 않습니다) ──")
    for row in maker.criteria_rows():
        _say(f' [필수] {row["text"]}')


#----------------------------------------------------------------------
# 실행 이력에 남기기 (FR-023) => 표본 실행마다 한 줄. 글은 지금 규칙(save_text)대로
# -in : source = 'recipe_make' | 'recipe_test'
#----------------------------------------------------------------------
def write_history(maker:RecipeMaker, recorder, source:str):
    records, maker.run_records = maker.run_records, []
    for run in records:
        if run.result is not None:
            recorder.write(question=run.sample.text, result=run.result, source=source, recipe={"name": maker.draft.name, "sha": maker.draft.sha()})


#----------------------------------------------------------------------
# recipe make
# -in : text = '출장 결과보고 초안 쓰는 레시피 만들어줘', template = 양식 이름이나 경로 ('' 이면 없음)
# -option : run_async = async 함수를 돌리는 함수 (chat 은 이미 있는 것을 씀. None 이면 여기서 하나를 만들어 끝까지 씀)
#   => 단계마다 asyncio.run 을 부르면 모델 연결이 앞 단계의 닫힌 루프에 묶여 두 번째 부름부터 실패함
# -out: 종료 코드 (등록 0 · 등록 안 함 1 · 시작 못 함 2)
#----------------------------------------------------------------------
def run_make(config:dict, text:str, template:str, recorder, run_async=None)->int:
    if run_async is None:
        with asyncio.Runner() as runner:
            return run_make(config=config, text=text, template=template, recorder=recorder, run_async=runner.run)
    maker = RecipeMaker(config=config, notify=_Progress())
    try:
        check_maker_enabled(config)
        outline = None
        # 1) 템플릿 => 뽑은 구성을 보이고 확인
        if template != "":
            outline = run_async(_open_template(config=config, maker=maker, template=template))
            _say("가져온 구성: " + " · ".join(outline.names()))
            for note in outline.notes:
                _say(f'  알림: {note}')
            if not _is_yes(_read_line("이 구성으로 할까요? [y/N] ")):
                _say("만들지 않았습니다. 항목을 고치려면 --template 없이 시작해 직접 적어 주세요")
                return EXIT_NOT_DONE

        # 2) 물음
        _say("물을 것을 고르는 중…")
        run_async(maker.start(text=text, outline=outline))
        if maker.stage != "asking":
            raise RecipeError(maker.error)
        if not _ask_and_write(maker=maker, run_async=run_async):
            return EXIT_NOT_DONE

        # 3) 기준 확인 → 시험
        _show_draft(maker)
        if not _is_yes(_read_line("이 기준으로 시험할까요? [y/N] ")):
            _say("만들지 않았습니다")
            return EXIT_NOT_DONE
        run_async(maker.test())
        write_history(maker=maker, recorder=recorder, source="recipe_make")
        return _finish(maker)
    except KeyboardInterrupt:
        write_history(maker=maker, recorder=recorder, source="recipe_make")
        _say("\n멈췄습니다. 등록한 것은 없습니다" + (f'\n시험 결과물: {maker.folder}' if maker.folder != "" else ""))
        return EXIT_NOT_DONE


# 물음마다 묻고 초안까지 -out: 초안이 나왔으면 True
def _ask_and_write(maker:RecipeMaker, run_async)->bool:
    questions = maker.questions
    _say(f'물어볼 것 {len(questions)}개')
    while maker.stage == "asking":
        answers:dict = {}
        for number, question in enumerate(questions, start=1):
            suggestion = f' [Enter = {question["value"]}]' if question["value"] != "" else ""
            answer = _read_line(f'  {number}) {question["text"]}{suggestion}\n     > ')
            answers[question["id"]] = answer if answer != "" else question["value"]
            if question["id"] == "confirm" and not _is_yes(answer):
                break
        if sys.stdin.closed or all(value == "" for value in answers.values()):
            _say("만들지 않았습니다")
            return False
        try:
            _say("단계를 쓰는 중…")
            run_async(maker.answer(answers))
        except RecipeError as e:                        # 주제가 모자람 등 => 터미널이면 다시 물음
            if not sys.stdin.isatty():
                raise
            _say(f'  {e}')
            continue
        if maker.stage == "asking" and maker.error != "":
            raise RecipeError(maker.error)
    if maker.stage != "review":
        _say(maker.error)
        return False
    return True


# 결과를 보이고 등록을 묻기
def _finish(maker:RecipeMaker)->int:
    if maker.error != "":
        _say(maker.error)
    if maker.folder != "":
        _say(f'\n결과물: {maker.folder}  (열어 보세요)')
    if maker.stage != "passed":
        verdict = "통과하지 못했습니다" if maker.stage == "failed" else "판정하지 못했습니다"
        _say(f'{verdict}. 등록하지 않습니다. 고쳐 쓰려면 아래 초안을 가져다 쓰세요\n\n{maker.draft.text()}')
        return EXIT_NOT_DONE
    if maker.opinion != "":
        _say(f'참고(AI 의견): {maker.opinion}')
    _say("합격 — 시험한 주제에서만 확인한 것입니다. 문장 내용이 맞는지는 결과물을 직접 보세요")
    _say(f'\n{maker.draft.text()}')
    if not sys.stdin.isatty():
        _say("터미널이 아니라 등록하지 않았습니다")
        return EXIT_NOT_DONE
    if not _is_yes(_read_line(f"'{maker.draft.name}' 레시피로 등록할까요? [y/N] ")):
        _say("등록하지 않았습니다")
        return EXIT_NOT_DONE
    path = maker.save(name=maker.draft.name, sha=maker.draft.sha())
    _say(f'등록했습니다: {path}\n실행: deepagent recipe run {maker.draft.name} "덧붙일 말"')
    return EXIT_DONE


#----------------------------------------------------------------------
# recipe test => 레시피를 고치지 않고 맞는지만 (US5)
# -out: 합격 0 · 불합격 1 · 판정 못 함 · 시작 못 함 2
#----------------------------------------------------------------------
def run_test(config:dict, name:str, recorder, as_json:bool=False, run_async=asyncio.run)->int:
    maker = RecipeMaker(config=config, notify=None if as_json else _Progress())
    try:
        maker.open_saved(name)
        if maker.stage == "asking":                     # 손으로 쓴 레시피 => 주제와 제목을 처음 한 번 정함
            _say(f'{maker.draft.name} 은(는) 시험한 적이 없습니다. 시험할 것을 정합니다')
            answers = {question["id"]: _read_line(f'  {question["text"]}\n     > ') for question in maker.questions}
            maker.answer_saved(answers)
        if not as_json:
            _say("── 합격 기준 ──")
            for row in maker.criteria_rows():
                _say(f' [필수] {row["text"]}')
        run_async(maker.test())
    except KeyboardInterrupt:
        _say("\n멈췄습니다")
        return EXIT_CANNOT
    finally:
        write_history(maker=maker, recorder=recorder, source="recipe_test")
    if as_json:
        rows = [{"text": state.text, "role": state.role, "verdict": state.state, "reasons": state.reasons, "elapsed_sec": state.elapsed_sec}
                for state in maker.states]
        print(json.dumps({"name": maker.draft.name, "verdict": maker.verdict, "error": maker.error, "folder": maker.folder, "samples": rows},
                         ensure_ascii=False, indent=2))
    else:
        texts = {"passed": "합격", "failed": "불합격"}
        _say(f'{maker.draft.name}: {texts.get(maker.stage, "판정 못 함")}' + (f' — {maker.error}' if maker.error != "" else ""))
        _say(f'결과물: {maker.folder}')
    return {"passed": EXIT_DONE, "failed": EXIT_NOT_DONE}.get(maker.stage, EXIT_CANNOT)
