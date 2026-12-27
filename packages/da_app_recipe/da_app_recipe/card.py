#----------------------------------------------------------------------
# 시작 앞에 보일 확인 카드 (DA-029 FR-006) — 할 일을 차례대로, 넣을 글은 그대로 모두 보인다
#----------------------------------------------------------------------
from .recipe_file import put_values
from .types import AppRecipe, Program, Step

__all__ = ["app_card_lines", "step_text"]


# 단계 한 줄 -in : texts = {'상대': '김민지'} -out: "'김민지' 누르기"
def step_text(step:Step, texts:dict[str, str])->str:
    if step.kind == "open":
        paths = [put_values(path, texts) for path in step.paths]
        return "프로그램 열기" + (f': {" · ".join(paths)}' if len(paths) > 0 else "")
    if step.kind == "new_file":
        return f'새 파일 만들기: {put_values(step.path, texts)}\n        내용: {put_values(step.value, texts)}'
    if step.kind == "look":
        return f'캡처로 확인: {put_values(step.value, texts)}'
    if step.kind == "hand_over":
        return "사람에게 넘기기"
    text = put_values(step.shown(), texts)
    if step.when != "":
        text += f" ('{step.when}' 칸이 있을 때만)"
    if step.unless != "":
        text += f" ('{step.unless}' 칸이 없을 때만)"
    if step.kind in ("fill", "select"):
        text += f': {put_values(step.value, texts)}'
    return text


#----------------------------------------------------------------------
# 카드의 줄들
# -option : how_to_stop = 시작한 곳에서 멈추는 방법 [bong][2026-12-27]
# -in : texts = 정한 값, said = 값이 나온 말 {'상대': '김민지'} (되물은 것은 빠짐), model_place = '이 컴퓨터' | '사내'
#----------------------------------------------------------------------
def app_card_lines(recipe:AppRecipe, program:Program, texts:dict[str, str], said:dict[str, str], model_place:str,
                   how_to_stop:str="이 터미널에서 Ctrl+C")->list[str]:
    lines = [f'{program.name} 에서 이렇게 합니다. 보내기 · 저장 · 제출은 누르지 않습니다.']
    for number, step in enumerate(recipe.steps[:-1], start=1):
        lines.append(f'  {number}. {step_text(step, texts)}')
    if len(texts) > 0:
        lines.append("  값이 나온 곳:")
        lines += [f'    {name}: ' + (f'"{said[name]}"' if name in said else "되물음") for name in texts]
    count = recipe.picture_steps()
    if count > 0:
        lines.append(f'  화면 캡처: {program.name} 창만 {count}번, {model_place} 모델에만 보이고 남기지 않음')
    lines.append(f'  자동 조작 허락 확인: {program.terms_checked}')
    lines.append("  직접 할 것:")
    lines += [f'    {number}. {line}' for number, line in enumerate(recipe.steps[-1].lines, start=1)]
    lines.append(f'  멈추려면: 다른 창을 누르거나 {how_to_stop}')
    return lines
