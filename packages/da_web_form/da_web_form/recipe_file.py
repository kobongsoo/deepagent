#----------------------------------------------------------------------
# 화면단계.yaml 읽기 · 검사 (DA-026 FR-001 ~ 004 · 016)
# - 모르는 칸이나 단계가 하나라도 있으면 읽지 않는다 => 잘못 적은 것을 모르고 돌리지 않게
# - 값은 모두 글로 읽는다 (yaml.BaseLoader) => 0123 · yes 가 숫자 · 참거짓으로 바뀌지 않게
#
# 호출 예시
# recipe = read_web_recipe(folder='~/deepagent/레시피/휴가신청전자결제', name='휴가신청전자결제', skill_data=b'…')
#----------------------------------------------------------------------
import hashlib
import os
import re

import yaml                                             # pip install pyyaml

from .blocked import is_blocked_name
from .types import LoginRule, RecipeFileError, Step, Target, ValueRule, WebRecipe, is_safe_url, site_of

__all__ = ["STEPS_FILE_NAME", "read_web_recipe", "parse_web_recipe", "has_steps_file"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
STEPS_FILE_NAME = "화면단계.yaml"
MAX_FILE_BYTES = 32768
MAX_STEPS = 50
VALUE_KINDS = ("date", "days", "end_date", "workdays", "text", "profile")
SINGLE_KINDS = ("date", "days", "end_date", "workdays")      # 기간은 레시피에 하나뿐
PLACE = re.compile(r"\{([^{}]*)\}")                          # '휴가신청서({부서})' 의 {부서}


def _wrong(text:str)->RecipeFileError:
    return RecipeFileError(f'{STEPS_FILE_NAME}: {text}')


# 묶음인지, 모르는 칸이 없는지, 꼭 있어야 할 칸이 있는지 => 값은 오류에 보이지 않음 (비밀번호를 잘못 적었을 수 있어)
def _check_keys(section, where:str, needed:tuple, optional:tuple=()):
    if not isinstance(section, dict):
        raise _wrong(f'{where} 는 "이름: 값" 모양이어야 합니다')
    unknown = [str(key) for key in section if key not in needed + optional]
    if len(unknown) > 0:
        if any(key.lower() in ("password", "비밀번호", "pwd") for key in unknown):
            raise _wrong(f'{where} 에 비밀번호를 적지 마세요. 로그인.yaml 로 옮기세요')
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


# 단계를 읽다가 같은 이름의 칸이 두 번 나오면 뒤엣것이 조용히 이기지 않게
class _StrictLoader(yaml.BaseLoader):
    def construct_mapping(self, node, deep=False):
        keys = [self.construct_object(key_node, deep=True) for key_node, _ in node.value]
        if any(not isinstance(key, str) for key in keys) or len(set(keys)) != len(keys):
            raise yaml.constructor.ConstructorError(None, None, "같은 칸이 두 번 있거나 이름이 글이 아님", node.start_mark)
        return super().construct_mapping(node, deep=deep)


#######################################################################################################
# 부분마다 읽기
#######################################################################################################
def _read_sites(data:dict)->list[str]:
    sites = data["sites"]
    if not isinstance(sites, list) or len(sites) == 0:
        raise _wrong("sites 는 사이트의 목록이어야 합니다")
    return [_text(site, "sites").lower() for site in sites]


def _read_login(section, sites:list[str], extra_words:tuple=())->LoginRule:
    _check_keys(section, "login", needed=("site", "id_field", "password_field", "button", "done_site"))
    rule = LoginRule(**{key: _text(value, f'login.{key}') for key, value in section.items()})
    rule.site = rule.site.lower()
    rule.done_site = rule.done_site.lower()
    for site in [rule.site, rule.done_site]:
        if site not in sites:
            raise _wrong(f'login 의 {site} 가 sites 에 없습니다')
    if rule.site == rule.done_site:                     # 같으면 로그인이 끝났는지 · 풀렸는지 알 수 없음
        raise _wrong("login 의 site 와 done_site 는 서로 달라야 합니다")
    if is_blocked_name(rule.button, extra_words=extra_words):
        raise _wrong(f'login.button 에 누르면 안 되는 이름이 있습니다: {rule.button}')
    return rule


def _read_values(section)->list[ValueRule]:
    if not isinstance(section, dict):
        raise _wrong('values 는 "이름: {kind: …}" 모양이어야 합니다')
    rules:list = []
    for name, item in section.items():
        _check_keys(item, f'values.{name}', needed=("kind",), optional=("max", "replace"))
        kind = item["kind"]
        if kind not in VALUE_KINDS:
            raise _wrong(f'values.{name}.kind 는 {" · ".join(VALUE_KINDS)} 가운데 하나여야 합니다')
        if kind != "text" and len(item) > 1:
            raise _wrong(f'values.{name}: max · replace 는 kind: text 에만 씁니다')
        if kind in SINGLE_KINDS and any(rule.kind == kind for rule in rules):
            raise _wrong(f'kind: {kind} 가 두 번 있습니다')
        rule = ValueRule(name=name, kind=kind)
        if "max" in item:
            rule.max_chars = _number(item["max"], f'values.{name}.max', highest=1000)
        if "replace" in item:
            if not isinstance(item["replace"], dict) or any(not isinstance(text, str) for text in item["replace"].values()):
                raise _wrong(f'values.{name}.replace 는 "나온 말: 바꿀 말" 모양이어야 합니다')
            rule.replace = item["replace"]
        rules.append(rule)
    kinds = [rule.kind for rule in rules]
    has_period = any(kind in kinds for kind in SINGLE_KINDS)
    if has_period and not ("date" in kinds and "days" in kinds):
        raise _wrong("기간을 쓰려면 kind: date 와 kind: days 가 모두 있어야 합니다")
    return rules


def _read_target(item:dict, where:str, ways:tuple)->Target:
    found = [way for way in ways if way in item]
    if len(found) != 1:
        raise _wrong(f'{where} 에는 {" · ".join(ways)} 가운데 하나만 적어야 합니다')
    target = Target(by=found[0], text=_text(item[found[0]], where))
    if "within" in item:
        if item["within"] != "table":
            raise _wrong(f'{where}.within 은 table 만 됩니다')
        target.within = "table"
    if ("index" in item) != ("of" in item):
        raise _wrong(f'{where} 의 index 와 of 는 함께 적어야 합니다')
    if "index" in item:
        target.of = _number(item["of"], f'{where}.of', highest=20)
        target.index = _number(item["index"], f'{where}.index', highest=target.of)
    return target


# 값의 {이름} 이 모두 values 에 있는지
def _read_filling(value, where:str, names:list[str])->str:
    text = _text(value, f'{where}.value')
    for name in PLACE.findall(text):
        if name not in names:
            raise _wrong(f'{where} 의 {{{name}}} 이(가) values 에 없습니다')
    return text


def _read_step(item, number:int, sites:list[str], names:list[str], extra_words:tuple=())->Step:
    where = f'{number}단계'
    if item == "login":
        return Step(kind="login")
    if item == "choose":                                # [bong][2026-12-25] 검색 결과를 견줘 고르기 (DA-028)
        return Step(kind="choose")
    if item == {"choose": {"by": "price"}}:             # [bong][2026-12-27] 평점 · 리뷰 수가 없는 곳은 가격만으로 (DA-028 FR-012)
        return Step(kind="choose", value="price")
    if not isinstance(item, dict) or len(item) != 1:
        raise _wrong(f'{where} 는 "- 할일: 값" 모양이어야 합니다')
    kind, body = next(iter(item.items()))

    if kind == "open":
        url = _read_filling(body, where, names)         # [bong][2026-12-27] 주소 뒤쪽에 {상품} 을 적을 수 있음 (DA-028 FR-012)
        if not is_safe_url(url) or site_of(url) not in sites:       # {…} 가 사이트 이름에 있으면 sites 와 달라 여기서 걸림
            raise _wrong(f'{where} 의 주소는 https 이고 sites 에 적은 사이트여야 합니다')
        return Step(kind=kind, value=url)
    if kind == "hand_over":
        lines = body if isinstance(body, list) else [body]
        if len(lines) == 0:
            raise _wrong(f'{where} 에 사람이 할 일을 적어야 합니다')
        return Step(kind=kind, lines=[_text(line, where) for line in lines])
    if kind == "click":
        _check_keys(body, where, needed=("name",), optional=("within",))
        target = _read_target(body, where, ways=("name",))
        if is_blocked_name(target.text, extra_words=extra_words):
            raise _wrong(f"{where}: '{target.text}' 은(는) 누를 수 없습니다. 올리기 · 저장 · 삭제는 사람이 직접 합니다")
        return Step(kind=kind, target=target)
    if kind == "cart":                                  # [bong][2026-12-25] 장바구니에 담기 (DA-028). done = 담긴 뒤 화면에 나오는 글
        _check_keys(body, where, needed=("name", "done"))
        target = _read_target(body, where, ways=("name",))
        if is_blocked_name(target.text, extra_words=extra_words):
            raise _wrong(f"{where}: '{target.text}' 은(는) 누를 수 없습니다. 구매 · 결제는 사람이 직접 합니다")
        return Step(kind=kind, target=target, value=_text(body["done"], f'{where}.done'))
    if kind == "expect":
        _check_keys(body, where, needed=(), optional=("label", "row", "name", "within"))
        return Step(kind=kind, target=_read_target(body, where, ways=("label", "row", "name")))
    if kind in ("fill", "select"):
        _check_keys(body, where, needed=("value",), optional=("label", "row", "index", "of"))
        return Step(kind=kind, target=_read_target(body, where, ways=("label", "row")), value=_read_filling(body["value"], where, names))
    raise _wrong(f'{where} 에 모르는 할 일이 있습니다: {kind}')


#######################################################################################################
# 전체 읽기
#######################################################################################################
#----------------------------------------------------------------------
# 파일 내용 → WebRecipe (틀리면 RecipeFileError)
# -in : name = 레시피 이름, data = 화면단계.yaml 의 내용, skill_data = SKILL.md 의 내용 (지문에만 씀)
#----------------------------------------------------------------------
# [bong][2026-12-30] -option : extra_words = 설정 risky_words 로 더한 낱말 (DA-038)
def parse_web_recipe(name:str, data:bytes, skill_data:bytes, extra_words:tuple=())->WebRecipe:
    # 1) YAML
    try:
        loaded = yaml.load(data.decode("utf-8-sig"), Loader=_StrictLoader)
    except (yaml.YAMLError, UnicodeDecodeError) as e:
        line = getattr(getattr(e, "problem_mark", None), "line", None)
        place = f' ({line + 1}번째 줄)' if line is not None else ""
        raise _wrong(f'읽을 수 없습니다. 띄어쓰기와 따옴표를 확인하세요{place}') from None
    _check_keys(loaded, "맨 바깥", needed=("version", "start", "sites", "steps"), optional=("window", "login", "values", "date_format"))
    if loaded["version"] != "1":
        raise _wrong("version 은 1 이어야 합니다")

    # 2) 주소 · 로그인 · 값
    sites = _read_sites(loaded)
    start = _text(loaded["start"], "start")
    if not is_safe_url(start) or site_of(start) not in sites:
        raise _wrong("start 는 https 이고 sites 에 적은 사이트여야 합니다")
    login = _read_login(loaded["login"], sites=sites, extra_words=extra_words) if "login" in loaded else None
    values = _read_values(loaded.get("values", {}))
    date_format = _text(loaded.get("date_format", "yyyy-mm-dd"), "date_format")
    if sorted(re.findall(r"[a-z]+", date_format)) != ["dd", "mm", "yyyy"]:
        raise _wrong("date_format 에는 yyyy · mm · dd 가 하나씩 있어야 합니다")
    size = re.fullmatch(r"(\d{3,4})x(\d{3,4})", loaded.get("window", "1600x1000"))
    if size is None:
        raise _wrong("window 는 1600x1000 모양이어야 합니다")

    # 3) 단계 => 마지막은 사람에게 넘기기, 로그인은 맨 앞에 한 번만
    items = loaded["steps"]
    if not isinstance(items, list) or not 2 <= len(items) <= MAX_STEPS:
        raise _wrong(f'steps 는 2 ~ {MAX_STEPS}개의 목록이어야 합니다')
    names = [rule.name for rule in values]
    steps = [_read_step(item, number=number, sites=sites, names=names, extra_words=extra_words) for number, item in enumerate(items, start=1)]
    kinds = [step.kind for step in steps]
    if kinds[-1] != "hand_over" or kinds.count("hand_over") != 1:
        raise _wrong("hand_over(사람에게 넘기기)는 맨 마지막에 한 번만 있어야 합니다")
    if "login" in kinds and (kinds.index("login") != 0 or kinds.count("login") != 1):
        raise _wrong("login 은 맨 앞에 한 번만 있어야 합니다")
    if ("login" in kinds) != (login is not None):
        raise _wrong("로그인하려면 login 묶음과 '- login' 단계가 모두 있어야 합니다")

    if "choose" in kinds or "cart" in kinds:            # [bong][2026-12-25] 고르자마자 담음 => 사이에 다른 단계가 끼면 다른 상품 화면일 수 있음 (DA-028)
        # [bong][2026-12-27] 장바구니가 없는 곳은 고른 상품의 화면까지만 열고 바로 사람에게 넘김 (DA-028 FR-012)
        has_one_choose = kinds.count("choose") == 1
        next_kind = kinds[kinds.index("choose") + 1] if has_one_choose else ""
        is_cart_right = next_kind == "cart" and kinds.count("cart") == 1
        is_only_open = next_kind == "hand_over" and kinds.count("cart") == 0
        if not is_cart_right and not is_only_open:
            raise _wrong("choose 바로 다음에 cart 가 한 번씩 있어야 합니다 (담지 않으려면 cart 없이 바로 hand_over)")

    # 4) 지문 => 두 파일의 경계가 섞이지 않게 각각 지문을 낸 뒤 합침
    sha = hashlib.sha256(hashlib.sha256(skill_data).digest() + hashlib.sha256(data).digest()).hexdigest()[:12]
    return WebRecipe(name=name, start=start, sites=sites, login=login, values=values, steps=steps, date_format=date_format,
                     window=(int(size.group(1)), int(size.group(2))), sha=sha)


# 레시피 폴더에 단계 파일이 있는지 (깨진 링크도 있는 것으로 => 조용히 보통 레시피로 돌리지 않게)
def has_steps_file(folder:str)->bool:
    return os.path.lexists(os.path.join(folder, STEPS_FILE_NAME))


#----------------------------------------------------------------------
# 폴더에서 읽기
# -in : folder = 레시피 폴더, name = 이름, skill_data = SKILL.md 의 내용
#----------------------------------------------------------------------
def read_web_recipe(folder:str, name:str, skill_data:bytes, extra_words:tuple=())->WebRecipe:
    path = os.path.join(folder, STEPS_FILE_NAME)
    if not os.path.isfile(path):
        raise RecipeFileError(f'{STEPS_FILE_NAME} 이 없습니다: {folder}')
    try:
        with open(path, "rb") as f:
            data = f.read(MAX_FILE_BYTES + 1)
    except OSError as e:
        raise _wrong(f'열 수 없습니다 ({e.strerror})') from None
    if len(data) > MAX_FILE_BYTES:
        raise _wrong(f'{MAX_FILE_BYTES:,}바이트보다 큽니다')
    return parse_web_recipe(name=name, data=data, skill_data=skill_data, extra_words=extra_words)
