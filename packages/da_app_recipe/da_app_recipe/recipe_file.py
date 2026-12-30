#----------------------------------------------------------------------
# 프로그램단계.yaml 읽기 · 검사 (DA-029 FR-001 ~ 004)
# - 모르는 칸이나 단계가 하나라도 있으면 읽지 않는다 => 잘못 적은 것을 모르고 돌리지 않게
# - 실행할 파일의 자리나 명령은 적을 수 없다. 프로그램은 설정에 적은 이름으로만 부른다 => 남이 준 레시피가 아무 프로그램이나 켜지 못하게
#
# 호출 예시
# recipe = read_app_recipe(folder='~/deepagent/레시피/메신저글쓰기', name='메신저글쓰기', skill_data=b'…')
#----------------------------------------------------------------------
import hashlib
import os
import re

import yaml                                             # pip install pyyaml

from .blocked import is_blocked_name
from .types import AppRecipe, AppRecipeFileError, Step, Target, ValueRule

__all__ = ["APP_STEPS_FILE_NAME", "read_app_recipe", "parse_app_recipe", "has_app_steps_file", "put_values", "PLACE"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
APP_STEPS_FILE_NAME = "프로그램단계.yaml"
MAX_FILE_BYTES = 32768
MAX_STEPS = 50
PLACE = re.compile(r"\{([^{}]*)\}")                     # '{상대}' 의 상대


def _wrong(text:str)->AppRecipeFileError:
    return AppRecipeFileError(f'{APP_STEPS_FILE_NAME}: {text}')


# '{상대}' 에 값 넣기 => 값 속의 {…} 는 다시 풀지 않음
def put_values(pattern:str, texts:dict[str, str])->str:
    return PLACE.sub(lambda matched: texts[matched.group(1)], pattern)


# 같은 이름의 칸이 두 번 나오면 뒤엣것이 조용히 이기지 않게. 값은 모두 글로 읽음 (0123 · yes 가 바뀌지 않게)
class _StrictLoader(yaml.BaseLoader):
    def construct_mapping(self, node, deep=False):
        keys = [self.construct_object(key_node, deep=True) for key_node, _ in node.value]
        if any(not isinstance(key, str) for key in keys) or len(set(keys)) != len(keys):
            raise yaml.constructor.ConstructorError(None, None, "같은 칸이 두 번 있거나 이름이 글이 아님", node.start_mark)
        return super().construct_mapping(node, deep=deep)


# 묶음인지, 모르는 칸이 없는지, 꼭 있어야 할 칸이 있는지
def _check_keys(section, where:str, needed:tuple, optional:tuple=()):
    if not isinstance(section, dict):
        raise _wrong(f'{where} 는 "이름: 값" 모양이어야 합니다')
    unknown = [key for key in section if key not in needed + optional]
    if len(unknown) > 0:
        raise _wrong(f'{where} 에 모르는 칸이 있습니다: {", ".join(unknown)}')
    missing = [key for key in needed if key not in section]
    if len(missing) > 0:
        raise _wrong(f'{where} 에 {", ".join(missing)} 이(가) 없습니다')


def _text(value, where:str)->str:
    if not isinstance(value, str) or value.strip() == "":
        raise _wrong(f'{where} 는 빈 글이 아니어야 합니다')
    return value.strip()


def _number(value, where:str, highest:int)->int:
    if not isinstance(value, str) or not value.isdecimal() or not 1 <= int(value) <= highest:
        raise _wrong(f'{where} 는 1 ~ {highest} 의 수여야 합니다')
    return int(value)


#######################################################################################################
# 부분마다 읽기
#######################################################################################################
def _read_values(section)->list[ValueRule]:
    if not isinstance(section, dict):
        raise _wrong('values 는 "이름: {kind: text}" 모양이어야 합니다')
    rules:list = []
    for name, item in section.items():
        _check_keys(item, f'values.{name}', needed=("kind",), optional=("max", "replace"))
        if item["kind"] != "text":
            raise _wrong(f'values.{name}.kind 는 text 만 됩니다')
        rule = ValueRule(name=name)
        if "max" in item:
            rule.max_chars = _number(item["max"], f'values.{name}.max', highest=2000)
        if "replace" in item:
            if not isinstance(item["replace"], dict) or any(not isinstance(text, str) for text in item["replace"].values()):
                raise _wrong(f'values.{name}.replace 는 "나온 말: 바꿀 말" 모양이어야 합니다')
            rule.replace = item["replace"]
        rules.append(rule)
    return rules


# {…} 안의 이름이 모두 values 에 있는지
def _filled(value, where:str, names:list[str])->str:
    text = _text(value, where)
    for name in PLACE.findall(text):
        if name not in names:
            raise _wrong(f'{where} 의 {{{name}}} 이(가) values 에 없습니다')
    return text


def _read_target(body:dict, where:str, ways:tuple, names:list[str])->Target:
    found = [way for way in ways if way in body]
    if len(found) != 1:
        raise _wrong(f'{where} 에는 {" · ".join(ways)} 가운데 하나만 적어야 합니다')
    target = Target(by=found[0], text=_filled(body[found[0]], where, names))
    if "of" in body:
        target.of = _number(body["of"], f'{where}.of', highest=20)
    if "index" in body:
        if target.by != "row" or target.of == 0:
            raise _wrong(f'{where} 의 index 는 row · of 와 함께 적어야 합니다')
        target.index = _number(body["index"], f'{where}.index', highest=target.of)
    if target.by == "row" and target.of > 1 and "index" not in body:
        raise _wrong(f'{where} 에 몇 번째 칸인지 index 를 적어야 합니다')
    return target


def _read_step(item, number:int, names:list[str], extra_words:tuple=())->Step:
    where = f'{number}단계'
    if item == "open":
        return Step(kind="open")
    if not isinstance(item, dict) or len(item) != 1:
        raise _wrong(f'{where} 는 "- 할일: 값" 모양이어야 합니다')
    kind, body = next(iter(item.items()))

    if kind == "open":
        if not isinstance(body, list) or len(body) == 0:
            raise _wrong(f'{where} 의 open 에는 열 폴더 · 파일의 목록을 적어야 합니다')
        return Step(kind=kind, paths=[_filled(path, where, names) for path in body])
    if kind == "new_file":
        _check_keys(body, where, needed=("path", "value"))
        return Step(kind=kind, path=_filled(body["path"], where, names), value=_filled(body["value"], where, names))
    if kind == "look":
        return Step(kind=kind, value=_filled(body, where, names))
    if kind == "hand_over":
        lines = body if isinstance(body, list) else [body]
        if len(lines) == 0:
            raise _wrong(f'{where} 에 사람이 할 일을 적어야 합니다')
        return Step(kind=kind, lines=[_text(line, where) for line in lines])
    if kind == "window":
        if isinstance(body, dict):                      # [bong][2026-12-27] window: {same: "…"} = 제목이 똑같은 창
            _check_keys(body, where, needed=("same",))
            return Step(kind=kind, target=Target(by="same_title", text=_filled(body["same"], where, names)))
        return Step(kind=kind, target=Target(by="title", text=_filled(body, where, names)))
    if kind in ("click", "double_click"):               # [bong][2026-12-27] double_click = 목록 줄을 두 번 눌러 열기. 이름으로만 찾음
        ways = ("name", "seen") if kind == "click" else ("name",)
        _check_keys(body, where, needed=(), optional=ways + (("when", "unless") if kind == "click" else ()))
        if "when" in body and "unless" in body:
            raise _wrong(f'{where} 에는 when 과 unless 가운데 하나만 적어야 합니다')
        target = _read_target(body, where, ways=ways, names=names)
        if is_blocked_name(target.text, extra_words=extra_words):
            raise _wrong(f"{where}: '{target.text}' 은(는) 누를 수 없습니다. 보내기 · 저장 · 삭제 · 설치는 사람이 직접 합니다")
        conditions = {key: _text(body[key], f'{where}.{key}') for key in ("when", "unless") if key in body}
        return Step(kind=kind, target=target, **conditions)
    if kind == "expect":
        _check_keys(body, where, needed=(), optional=("name", "field", "row", "text", "title", "of"))
        target = _read_target(body, where, ways=("name", "field", "row", "text", "title"), names=names)
        return Step(kind=kind, target=target)
    if kind in ("fill", "select"):
        _check_keys(body, where, needed=("value",), optional=("field", "row", "index", "of"))
        return Step(kind=kind, target=_read_target(body, where, ways=("field", "row"), names=names), value=_filled(body["value"], where, names))
    raise _wrong(f'{where} 에 모르는 할 일이 있습니다: {kind}')


#----------------------------------------------------------------------
# 단계의 차례 검사
# - 프로그램 열기는 꼭 한 번, 그 앞에는 새 파일 만들기만          - 마지막은 사람에게 넘기기 하나
# - 글을 넣은 뒤에는 캡처를 보고 누르지 않음 => 이름 없는 [보내기] 그림을 짚어 메시지가 나가는 길을 막음
#----------------------------------------------------------------------
def _check_order(steps:list[Step]):
    kinds = [step.kind for step in steps]
    if kinds[-1] != "hand_over" or kinds.count("hand_over") != 1:
        raise _wrong("hand_over(사람에게 넘기기)는 맨 마지막에 한 번만 있어야 합니다")
    if kinds.count("open") != 1:
        raise _wrong("open(프로그램 열기)은 한 번만 있어야 합니다")
    before_open = kinds[:kinds.index("open")]
    after_open = kinds[kinds.index("open") + 1:]
    if any(kind != "new_file" for kind in before_open) or "new_file" in after_open:
        raise _wrong("new_file 은 open 앞에, 그 밖의 단계는 open 뒤에 있어야 합니다")
    has_filled = False
    for number, step in enumerate(steps, start=1):
        if step.kind in ("fill", "select"):
            has_filled = True
        if has_filled and step.kind == "click" and step.target.by == "seen":
            raise _wrong(f'{number}단계: 글을 넣은 뒤에는 캡처를 보고 누를 수 없습니다 (seen 은 첫 fill · select 앞에만)')
    # [bong][2026-12-27] 두 번 누르면 새 창이 뜨므로, 어느 창을 다룰지 바로 정하게 함
    for number, step in enumerate(steps, start=1):
        if step.kind == "double_click" and steps[number].kind != "window":
            raise _wrong(f'{number}단계: double_click 바로 뒤에는 window 로 열린 창을 확인해야 합니다')


#######################################################################################################
# 전체 읽기
#######################################################################################################
#----------------------------------------------------------------------
# 파일 내용 → AppRecipe (틀리면 AppRecipeFileError)
# -in : name = 레시피 이름, data = 프로그램단계.yaml 의 내용, skill_data = SKILL.md 의 내용 (지문에만 씀)
# [bong][2026-12-30] -option : extra_words = 설정 risky_words 로 더한 낱말 (DA-038)
#----------------------------------------------------------------------
def parse_app_recipe(name:str, data:bytes, skill_data:bytes, extra_words:tuple=())->AppRecipe:
    # 1) YAML
    try:
        loaded = yaml.load(data.decode("utf-8-sig"), Loader=_StrictLoader)
    except (yaml.YAMLError, UnicodeDecodeError) as e:
        line = getattr(getattr(e, "problem_mark", None), "line", None)
        place = f' ({line + 1}번째 줄)' if line is not None else ""
        raise _wrong(f'읽을 수 없습니다. 띄어쓰기와 따옴표를 확인하세요{place}') from None
    _check_keys(loaded, "맨 바깥", needed=("version", "program", "steps"), optional=("values",))
    if loaded["version"] != "1":
        raise _wrong("version 은 1 이어야 합니다")

    # 2) 값과 단계
    values = _read_values(loaded.get("values", {}))
    names = [rule.name for rule in values]
    items = loaded["steps"]
    if not isinstance(items, list) or not 2 <= len(items) <= MAX_STEPS:
        raise _wrong(f'steps 는 2 ~ {MAX_STEPS}개의 목록이어야 합니다')
    steps = [_read_step(item, number=number, names=names, extra_words=extra_words) for number, item in enumerate(items, start=1)]
    _check_order(steps)

    # 3) 지문 => 두 파일의 경계가 섞이지 않게 각각 지문을 낸 뒤 합침
    sha = hashlib.sha256(hashlib.sha256(skill_data).digest() + hashlib.sha256(data).digest()).hexdigest()[:12]
    return AppRecipe(name=name, program=_text(loaded["program"], "program"), values=values, steps=steps, sha=sha)


# 레시피 폴더에 단계 파일이 있는지 (깨진 링크도 있는 것으로 => 조용히 보통 레시피로 돌리지 않게)
def has_app_steps_file(folder:str)->bool:
    return os.path.lexists(os.path.join(folder, APP_STEPS_FILE_NAME))


# 폴더에서 읽기 -in : folder = 레시피 폴더, name = 이름, skill_data = SKILL.md 의 내용
def read_app_recipe(folder:str, name:str, skill_data:bytes, extra_words:tuple=())->AppRecipe:
    path = os.path.join(folder, APP_STEPS_FILE_NAME)
    if not os.path.isfile(path):
        raise AppRecipeFileError(f'{APP_STEPS_FILE_NAME} 이 없습니다: {folder}')
    with open(path, "rb") as f:
        data = f.read(MAX_FILE_BYTES + 1)
    if len(data) > MAX_FILE_BYTES:
        raise _wrong(f'{MAX_FILE_BYTES:,}바이트보다 큽니다')
    return parse_app_recipe(name=name, data=data, skill_data=skill_data, extra_words=extra_words)
