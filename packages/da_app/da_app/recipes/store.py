#----------------------------------------------------------------------
# 레시피 파일 읽기 (DA-013) — <레시피 폴더>/<이름>/SKILL.md
# - deepagents · 다른 AI 도구의 SKILL.md 와 같은 모양 : YAML 머리말(name · description · allowed-tools) + 단계 글
# - allowed-tools 가 없거나 비면 레시피가 아니다 => 모든 도구를 허락하는 것으로 넘어가지 않게
#
# 호출 예시
# recipe = find_recipe(config=config, name='규정근거확인')      # 없거나 깨졌으면 RecipeError
#----------------------------------------------------------------------
import hashlib
import os
import re
import unicodedata
from dataclasses import dataclass, field, replace

import yaml                                             # pip install pyyaml

from da_app_recipe import has_app_steps_file             # [bong][2026-12-25] DA-029
from da_core import ConfigError, remove_hidden_characters
from da_mail.block import MAIL_TOOLS                   # [bong][2027-01-02] DA-050
from da_worklog.block import WORK_TOOLS                # [bong][2027-01-02] DA-052
from da_research import topic_from_dict             # [bong][2027-01-02] DA-051
from da_web_form import has_login_file, has_steps_file

from ..care_flags import is_mail_ready, is_research_ready, is_work_ready                 # [bong][2027-01-02] DA-050
from ..memory_file import find_secret_lines
from ..policy import is_tool_blocked
from ..registry import block_infos
from .recipe_files import find_form, is_made_recipe, needs_form, read_test_state              # [bong][2026-12-31] DA-044

__all__ = ["Recipe", "RecipeError", "RECIPE_FILE_NAME", "check_recipe_name", "check_tools", "find_recipe", "is_mail_recipe", "is_work_recipe", "list_recipes", "open_read_only_recipe",
           "parse_examples", "parse_recipe",
           "recipe_question", "maker_settings", "recipe_settings", "write_tools", "WEB_FORM_TOOL", "APP_RECIPE_TOOL"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
RECIPE_FILE_NAME = "SKILL.md"
MAX_STEPS_CHARS = 4000                  # 단계 글의 상한 (지시문에 들어가므로)
NAME_PATTERN = re.compile(r"[0-9A-Za-z가-힣_][0-9A-Za-z가-힣_-]{0,63}")
FRONTMATTER = re.compile(r"\A---[ \t]*\r?\n(.*?)\r?\n---[ \t]*(?:\r?\n|\Z)(.*)\Z", re.DOTALL)
UNSCHEDULABLE_BLOCKS = ["mpower", "mpower_save"]     # [bong][2026-12-24] 예약에서 쓸 수 없는 블록 (schedule.runner 의 MPOWER_BLOCKS 와 같음)
MAX_EXAMPLES = 60                       # [bong][2026-12-31] 부르는 말의 수 · 길이 상한 (DA-044 US12)
MAX_EXAMPLE_CHARS = 40
SUBAGENT_TOOL = "task"                  # 하위 에이전트를 부르는 도구 (블록이 아니라 deepagents 가 붙임)
COMPARE_TOOL = "compare_sources"        # [bong][2026-12-31] 자료원별 비교 도구 ([agent.branches] 가 붙임, DA-043)
LOAD_TOOL = "load_evidence"             # [bong][2026-12-31] 접은 근거를 되찾는 도구 (블록이 아니라 [agent.bookmark] 가 붙임, DA-041)
WEB_FORM_TOOL = "fill_web_form"         # [bong][2026-12-25] 화면 레시피의 이름표 (DA-026). 모델이 부르는 도구가 아니라 따로 도는 길

APP_RECIPE_TOOL = "run_app_steps"       # [bong][2026-12-25] 프로그램 레시피의 이름표 (DA-029). 모델이 부르는 도구가 아님


# 레시피를 쓸 수 없음 (없음 · 깨짐 · 꺼진 도구) => 종료 코드 2
class RecipeError(Exception):
    pass


@dataclass
class Recipe:
    name:str
    path:str
    description:str = ""
    allowed_tools:list[str] = field(default_factory=list)
    steps:str = ""
    optional_tools:list[str] = field(default_factory=list)         # [bong][2027-01-01] 머리말 optional-tools: 있으면 쓰고 없으면 그 도구가 적힌 줄째로 빠짐 (DA-045 US6)
    sha:str = ""                        # 파일 지문 앞 12자 => 어느 판으로 돌렸는지 기록에 남김
    notices:list[str] = field(default_factory=list)
    error:str = ""                      # 읽지 못한 까닭 ('' 이면 정상)
    is_web_form:bool = False            # [bong][2026-12-25] 화면단계.yaml 이 있거나 fill_web_form 을 적음 (DA-026)
    has_login:bool = False              # [bong][2026-12-25] 로그인.yaml 이 있음 (내용은 읽지 않음)
    test_state:str = ""                 # [bong][2026-12-31] '시험 통과 (2026-12-31)' · '시험 안 함' … (DA-044)
    form_path:str = ""                  # [bong][2026-12-31] 레시피 폴더의 양식 파일 ('' 이면 없음, DA-044)
    form_required:list[str] = field(default_factory=list)          # 그 양식의 필수 칸
    form_layout:dict = field(default_factory=dict)                 # [bong][2026-12-31] 빈 양식의 표 · 고르기 · 원래 글 (DA-044 US9)
    design:dict = field(default_factory=dict)                      # [bong][2026-12-31] 이번 실행에 쓸 파워포인트 양식 {'file', 'body'} (DA-009 US9)
    is_made:bool = False                # 만들기로 생긴 레시피 => 자기 양식만 보임 (설정에 등록된 양식은 안 보임)
    strips_citations:bool = False       # [bong][2026-12-31] 머리말 strip-citations: true => 저장하는 글에서 근거 번호를 뺌 (DA-044)
    needs_source:bool = False           # [bong][2027-01-01] 머리말 needs-source: true => 쓸 자료가 없으면 그림도 문서도 만들지 않고 알림 (DA-009 US15)
    cover_picture:bool = False          # [bong][2027-01-01] 머리말 cover-picture: true => 파워포인트에 표지 그림이 없으면 저장 전에 만들게 함 (DA-009 US16)
    fills_blanks:bool = False           # [bong][2026-12-31] 머리말 fill-blanks: true => 말하지 않은 칸도 글로 쓰는 것은 알아서 채움 (DA-044 US11)
    examples:list[str] = field(default_factory=list)               # [bong][2026-12-31] 머리말 examples: 부르는 말 ('카톡', '연차 내줘') => 채팅에서 권할 때 씀 (DA-044 US12)
    template_name:str = ""              # [bong][2026-12-31] 이번 실행에만 붙인 템플릿 이름 ('' 이면 없음, DA-044 US8)
    is_form_missing:bool = False        # 양식을 쓰는 레시피인데 양식 파일이 없어짐
    is_research:bool = False            # [bong][2027-01-02] 머리말 kind: research => 인터넷에서 찾아 보고서로 (DA-051). 도구 없이 정해진 차례로 돎
    research:dict = field(default_factory=dict)                    # [bong][2027-01-02] 적어 둔 주제 · 형식 · 음성 길이 {'topics', 'outputs', 'minutes'}
    is_app_recipe:bool = False          # [bong][2026-12-25] 프로그램단계.yaml 이 있거나 run_app_steps 를 적음 (DA-029)


# 설정 절 (값의 모양이 틀리면 RecipeError). dirs 의 상대경로 · ~ 는 load_config 가 풀어 둠
def recipe_settings(config:dict)->dict:
    section = {"dirs": [], "form_dirs": [], "max_bytes": 16384, **config.get("recipes", {})}
    if not isinstance(section["dirs"], list) or any(not isinstance(folder, str) or folder == "" for folder in section["dirs"]):
        raise RecipeError(f'[recipes].dirs 는 폴더 목록이어야 함:{section["dirs"]!r}')
    if not isinstance(section["form_dirs"], list) or any(not isinstance(folder, str) or folder == "" for folder in section["form_dirs"]):      # [bong][2026-12-31] 양식 폴더 (DA-044 US10)
        raise RecipeError(f'[recipes].form_dirs 는 폴더 목록이어야 함:{section["form_dirs"]!r}')
    if type(section["max_bytes"]) is not int or section["max_bytes"] < 1:
        raise RecipeError(f'[recipes].max_bytes 는 1 이상의 정수여야 함:{section["max_bytes"]!r}')
    return section


#----------------------------------------------------------------------
# [bong][2026-12-31] 레시피 자동 만들기 · 시험 설정 (DA-044) -out: settings:dict (값의 모양이 틀리면 RecipeError)
#----------------------------------------------------------------------
MAKER_DEFAULTS = {"enabled": False, "max_trials": 3, "max_samples": 5, "time_limit_sec": 900, "keep_days": 7,
                  "template_dir": "~/deepagent/템플릿", "template_max_mb": 20}
MAKER_LIMITS = {"max_trials": (1, 5), "max_samples": (3, 8), "time_limit_sec": (60, 7200), "keep_days": (1, 365), "template_max_mb": (1, 100)}


def maker_settings(config:dict)->dict:
    section = config.get("recipes", {}).get("make", {})
    if not isinstance(section, dict):
        raise RecipeError("[recipes.make] 는 '이름 = 값' 모양이어야 함")
    unknown = [name for name in section if name not in MAKER_DEFAULTS]
    if len(unknown) > 0:
        raise RecipeError(f'[recipes.make] 에 모르는 설정:{", ".join(unknown)}')
    settings = {**MAKER_DEFAULTS, **section}
    if type(settings["enabled"]) is not bool:
        raise RecipeError(f'[recipes.make].enabled 는 true 나 false 여야 함:{settings["enabled"]!r}')
    for name, (lowest, highest) in MAKER_LIMITS.items():
        if type(settings[name]) is not int or not lowest <= settings[name] <= highest:
            raise RecipeError(f'[recipes.make].{name} 는 {lowest} ~ {highest} 의 정수여야 함:{settings[name]!r}')
    template_dir = settings["template_dir"]
    if not isinstance(template_dir, str) or not os.path.isabs(os.path.expanduser(template_dir)):
        raise RecipeError(f'[recipes.make].template_dir 는 절대경로나 ~ 로 적어야 함:{template_dir!r}')
    settings["template_dir"] = os.path.normpath(os.path.expanduser(template_dir))
    return settings


#----------------------------------------------------------------------
# 이름 검사 => 폴더 이름이 되므로 '/' · '..' · 숨김 이름은 안 됨
# -in : name = '규정근거확인'  → -out: 맥의 풀어 쓴 한글(NFD)을 모은 이름
#----------------------------------------------------------------------
def check_recipe_name(name:str)->str:
    clean_name = unicodedata.normalize("NFC", name.strip())
    if NAME_PATTERN.fullmatch(clean_name) is None:
        raise RecipeError(f'레시피 이름은 한글 · 영문 · 숫자 · - · _ 로 64자까지 됩니다: {name!r}')
    return clean_name


# 머리말의 allowed-tools → 도구 이름들 (쉼표 · 빈칸으로 나눈 글 또는 목록)
def _parse_tools(value)->list[str]:
    names:list = []
    if isinstance(value, str):
        names = re.split(r"[\s,]+", value)
    elif isinstance(value, list):
        if any(not isinstance(item, str) for item in value):
            raise RecipeError("allowed-tools 목록에 글이 아닌 값이 있음")
        names = [item.strip() for item in value]
    return list(dict.fromkeys(name for name in names if name != ""))        # 두 번 적은 이름은 한 번만


#----------------------------------------------------------------------
# [bong][2026-12-31] 머리말의 examples → 부르는 말들 (DA-044 US12)
# -in : value = '카톡, 연차 내줘' 또는 목록 -out: (examples, is_readable) (너무 길거나 많은 것은 빼고 is_readable=False)
#----------------------------------------------------------------------
def parse_examples(value)->tuple[list[str], bool]:
    if value is None:
        return [], True
    rows = re.split(r"[,\n]", value) if isinstance(value, str) else value
    if not isinstance(rows, list):
        return [], False
    examples:list = []
    is_readable = True
    for row in rows:
        clean = " ".join(remove_hidden_characters(unicodedata.normalize("NFC", row)).split()) if isinstance(row, str) else None
        if clean == "" or clean in examples:
            continue
        if clean is None or len(clean) > MAX_EXAMPLE_CHARS or len(examples) >= MAX_EXAMPLES:
            is_readable = False
            continue
        examples.append(clean)
    return examples, is_readable


#----------------------------------------------------------------------
# [bong][2027-01-02] 조사 보고 레시피의 머리말 (DA-051) -out: {'topics': [...], 'outputs': ['html', 'audio'], 'minutes': 3} (틀리면 RecipeError)
#----------------------------------------------------------------------
def _parse_research(head:dict)->dict:
    topics = head.get("topics") or []
    outputs = _parse_tools(head.get("outputs", "html, audio"))
    minutes = head.get("audio-minutes", 3)
    if not isinstance(topics, list):
        raise RecipeError("topics 는 목록이어야 함")
    try:
        for topic in topics:
            topic_from_dict(topic)
    except ConfigError as e:
        raise RecipeError(f'topics: {e}') from None
    if "html" not in outputs or any(name not in ["html", "audio"] for name in outputs):
        raise RecipeError("outputs 는 html 이나 html, audio 여야 함")
    if type(minutes) is not int or not 1 <= minutes <= 10:
        raise RecipeError("audio-minutes 는 1 ~ 10 이어야 함")
    return {"topics": topics, "outputs": outputs, "minutes": minutes}


#----------------------------------------------------------------------
# 파일 내용 → 레시피
# -in : name = 폴더 이름, data = 파일 내용, path = 파일 경로
# -out: Recipe (모양이 틀리면 RecipeError)
#----------------------------------------------------------------------
def parse_recipe(name:str, data:bytes, path:str)->Recipe:
    # 1) 머리말과 단계 나누기
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise RecipeError("UTF-8 글이 아님") from None
    matched = FRONTMATTER.match(text)
    if matched is None:
        raise RecipeError("머리말(--- 사이의 name · description · allowed-tools)이 없음")
    try:
        head = yaml.safe_load(matched.group(1))
    except (yaml.YAMLError, ValueError):                # ValueError : 2026-99-99 같은 없는 날짜
        raise RecipeError("머리말을 읽을 수 없음 (YAML 문법)") from None
    if not isinstance(head, dict):
        raise RecipeError("머리말이 '이름: 값' 모양이 아님")

    # 2) 꼭 있어야 하는 값
    head_name = unicodedata.normalize("NFC", str(head.get("name") or "").strip())
    if head_name != name:
        raise RecipeError(f'머리말의 name({head_name!r})이 폴더 이름과 다름')
    description = " ".join(remove_hidden_characters(str(head.get("description") or "")).split())
    if description == "":
        raise RecipeError("description 이 없음")
    allowed_tools = _parse_tools(head.get("allowed-tools"))
    is_research = head.get("kind") == "research"        # [bong][2027-01-02] DA-051
    if head.get("kind") not in [None, "research"]:
        raise RecipeError(f'모르는 kind: {head.get("kind")!r} (research 만 됨)')
    if is_research and ("allowed-tools" in head or "optional-tools" in head):
        raise RecipeError("조사 보고 레시피(kind: research)는 도구를 쓰지 않으므로 allowed-tools 를 적지 않습니다")
    research = _parse_research(head) if is_research else {}
    if len(allowed_tools) == 0 and not is_research:
        raise RecipeError("allowed-tools 가 없거나 비어 있음 (쓸 도구를 적어야 함)")
    optional_tools = [name for name in _parse_tools(head.get("optional-tools")) if name not in allowed_tools]      # [bong][2027-01-01] DA-045 US6
    steps = remove_hidden_characters(matched.group(2)).strip()
    if steps == "":
        raise RecipeError("단계 글이 없음")
    if len(steps) > MAX_STEPS_CHARS:
        raise RecipeError(f'단계 글이 {len(steps):,}자 (상한 {MAX_STEPS_CHARS:,}자)')

    # 3) 알릴 것 => 레시피는 남과 나눠 쓰는 파일이라 비밀값이 있으면 안 됨
    notices:list = []
    if len(find_secret_lines(text.split("\n"))) > 0 or "env:" in text:
        notices.append("비밀값처럼 보이는 글이 있습니다. 레시피에는 비밀번호 · 키를 적지 마세요")
    # [bong][2026-12-31] 부르는 말 => 틀려도 레시피는 쓸 수 있게 알리기만 함 (DA-044 US12)
    examples, is_readable = parse_examples(head.get("examples"))
    if not is_readable:
        notices.append(f"examples 는 쉼표로 나눈 글로 {MAX_EXAMPLES}개까지 적습니다. 넘치거나 읽지 못한 것은 빠졌습니다")
    return Recipe(name=name, path=path, description=description, allowed_tools=allowed_tools, steps=steps, optional_tools=optional_tools,
                  strips_citations=head.get("strip-citations") is True,
                  needs_source=head.get("needs-source") is True,
                  cover_picture=head.get("cover-picture") is True,
                  fills_blanks=head.get("fill-blanks") is True, examples=examples, is_research=is_research, research=research,
                  sha=hashlib.sha256(data).hexdigest()[:12], notices=notices)


# 파일 하나 읽기 (못 읽으면 error 에 까닭을 적은 Recipe)
def _read_recipe(name:str, path:str, max_bytes:int)->Recipe:
    try:
        check_recipe_name(name)
        if not os.path.isfile(path):                    # 파이프 · 폴더를 열다 멈추지 않게
            raise RecipeError("보통 파일이 아님")
        with open(path, "rb") as f:
            data = f.read(max_bytes + 1)
        if len(data) > max_bytes:
            raise RecipeError(f'파일이 {max_bytes:,}바이트보다 큼')
        recipe = parse_recipe(name=name, data=data, path=path)
        # [bong][2026-12-25] 화면 레시피인지 (DA-026) => 둘 가운데 하나만 있어도 보통 레시피로 돌리지 않음
        folder = os.path.dirname(path)
        recipe.is_web_form = has_steps_file(folder) or WEB_FORM_TOOL in recipe.allowed_tools
        recipe.has_login = has_login_file(folder)
        # [bong][2026-12-25] 프로그램 레시피 (DA-029) => 두 단계 파일이 같이 있으면 웹으로 돌리지 않고, 여는 쪽이 오류로 알림
        recipe.is_app_recipe = has_app_steps_file(folder) or APP_RECIPE_TOOL in recipe.allowed_tools
        if recipe.is_app_recipe:
            recipe.is_web_form = False
        # [bong][2026-12-31] 시험 상태와 레시피의 양식 (DA-044 FR-022 · FR-045)
        recipe.test_state = read_test_state(folder=folder, sha=recipe.sha)
        recipe.form_path, recipe.form_required = find_form(folder)
        recipe.is_made = is_made_recipe(folder)
        recipe.is_form_missing = recipe.form_path == "" and needs_form(folder)
        return recipe
    except RecipeError as e:
        return Recipe(name=name, path=path, error=str(e))
    except OSError as e:
        return Recipe(name=name, path=path, error=f'열 수 없음 ({e.strerror})')


#----------------------------------------------------------------------
# 모든 레시피 (깨진 것도) 이름 순서로
# => 같은 이름이면 뒤 폴더가 이긴다. 뒤 폴더의 것이 깨졌어도 앞 폴더의 것으로 슬쩍 바꾸지 않는다
#----------------------------------------------------------------------
def list_recipes(config:dict)->list[Recipe]:
    settings = recipe_settings(config)
    found:dict = {}
    for folder in settings["dirs"]:
        if not os.path.isdir(folder):
            continue
        for entry in sorted(os.listdir(folder)):
            path = os.path.join(folder, entry, RECIPE_FILE_NAME)
            if entry.startswith(".") or not os.path.lexists(path):
                continue
            name = unicodedata.normalize("NFC", entry)
            found[name] = _read_recipe(name=name, path=path, max_bytes=settings["max_bytes"])
    return [found[name] for name in sorted(found)]


# 이름으로 찾기 (없거나 깨졌으면 RecipeError)
def find_recipe(config:dict, name:str)->Recipe:
    clean_name = check_recipe_name(name)
    for recipe in list_recipes(config):
        if recipe.name == clean_name:
            if recipe.error != "":
                raise RecipeError(f'레시피 {clean_name} 을(를) 읽지 못했습니다: {recipe.error} ({recipe.path})')
            return recipe
    raise RecipeError(f'레시피가 없습니다: {clean_name} — deepagent recipe list 로 이름을 확인하세요')


#----------------------------------------------------------------------
# 레시피의 도구가 모두 켜져 있는지 (아니면 RecipeError) => 도구 하나가 빠진 채 반만 하지 않게 시작 전에 봄
#----------------------------------------------------------------------
def check_tools(config:dict, recipe:Recipe):
    # [bong][2027-01-02] 조사 보고는 에이전트가 돌리지 않음 => 모델에 도구를 주는 길은 모두 여기서 막힘 (DA-051 FR-011)
    if recipe.is_research:
        if not is_research_ready(config):
            raise RecipeError(f'{recipe.name} 은(는) 조사 보고를 켜야 쓸 수 있습니다 — config 의 [research].enabled 확인')
        raise RecipeError(f'{recipe.name} 은(는) 조사 보고 레시피라 웹 화면의 [예약] 이나 터미널의 예약으로만 됩니다: deepagent schedule add --recipe {recipe.name} --every "매일 06:00" "찾을 주제"')
    # [bong][2026-12-25] 프로그램 레시피도 에이전트 · 예약으로 가는 길은 여기서 막힘 (DA-029 FR-020). 웹 화면은 web/web_form.py 로 따로
    if recipe.is_app_recipe:
        raise RecipeError(f'{recipe.name} 은(는) 프로그램 레시피라 사람이 직접 시작할 때만 됩니다 (웹 화면이나 터미널): deepagent recipe run {recipe.name} "하고 싶은 말"')
    # [bong][2026-12-25] 화면 레시피는 에이전트가 돌리지 않음 => 모델 · 예약으로 가는 길은 모두 여기서 막힘 (DA-026 FR-026). 웹 화면은 web/web_form.py 로 따로
    if recipe.is_web_form:
        raise RecipeError(f'{recipe.name} 은(는) 화면 레시피라 사람이 직접 시작할 때만 됩니다 (웹 화면이나 터미널): deepagent recipe run {recipe.name} "하고 싶은 말"')
    if recipe.is_form_missing:                          # [bong][2026-12-31] 양식 없이 비슷한 문서를 만들지 않게 (DA-044)
        raise RecipeError(f'{recipe.name} 레시피의 양식 파일(양식.hwpx · 양식.docx)이 없습니다: {os.path.dirname(recipe.path)}')
    # [bong][2027-01-02] 메일을 읽는 레시피 (DA-050 FR-025) => 남이 쓴 글을 읽은 에이전트가 저장 · 명령 · 문서 찾기를 할 수 없게 섞지 못함
    if is_mail_recipe(recipe):
        others = [name for name in recipe.allowed_tools + recipe.optional_tools if name not in MAIL_TOOLS]
        if len(others) > 0:
            raise RecipeError(f'메일 도구는 다른 도구와 함께 쓸 수 없습니다: {", ".join(others)}')
        if not is_mail_ready(config):
            raise RecipeError(f'{recipe.name} 은(는) 메일 알림을 켜야 쓸 수 있습니다 — config 의 [care].enabled 와 [mail].enabled 확인')      # [bong][2027-01-02] 탭 이름을 [알림] 으로
    # [bong][2027-01-02] 작업 장부를 읽는 레시피 (DA-052 FR-022) => 저장 · 명령 · 문서 찾기와 섞지 못함
    if is_work_recipe(recipe):
        others = [name for name in recipe.allowed_tools + recipe.optional_tools if name not in WORK_TOOLS]
        if len(others) > 0:
            raise RecipeError(f'작업 장부 도구는 다른 도구와 함께 쓸 수 없습니다: {", ".join(others)}')
        if not is_work_ready(config):
            raise RecipeError(f'{recipe.name} 은(는) 작업 장부를 켜야 쓸 수 있습니다 — config 의 [worklog].enabled 확인')
    known = _tool_effects(config)
    for name in recipe.allowed_tools:
        if name in known:
            continue
        if is_tool_blocked(config=config, name=name):
            raise RecipeError(f'레시피 도구 {name} 가 관리자 정책으로 꺼져 있음')
        if name == LOAD_TOOL:                           # [bong][2026-12-31] DA-041
            raise RecipeError(f'레시피 도구 {name} 가 꺼져 있음 — config 의 [agent.bookmark].enabled 확인')
        if name == COMPARE_TOOL:                        # [bong][2026-12-31] DA-043
            raise RecipeError(f'레시피 도구 {name} 가 꺼져 있음 — config 의 [agent.branches].enabled 확인')
        # [bong][2027-01-01] 그림 도구는 기본 켜짐이라, 빠졌으면 모델이 없는 등 까닭이 따로 있음 => 그대로 보임 (DA-045)
        image_off_reason = config.get("tools", {}).get("image", {}).get("off_reason", "")
        if name == "create_image" and image_off_reason != "":
            raise RecipeError(f'레시피 도구 {name} 를 쓸 수 없음 — {image_off_reason}')
        # [bong][2027-01-02] 음성 도구도 까닭을 그대로 (DA-049)
        audio_off_reason = config.get("tools", {}).get("audio", {}).get("off_reason", "")
        if name == "create_audio" and audio_off_reason != "":
            raise RecipeError(f'레시피 도구 {name} 를 쓸 수 없음 — {audio_off_reason}')
        raise RecipeError(f'레시피 도구 {name} 가 꺼져 있음 — config 의 [tools].enabled 확인 (도구 이름은 deepagent tools)')


#----------------------------------------------------------------------
# [bong][2027-01-01] 있으면 쓰는 도구를 이번 실행에 맞춤 (DA-045 US6) => 그림 모델이 없는 컴퓨터에서도 문서 초안은 그대로 되게
# - 쓸 수 있으면 allowed_tools 에 더하고, 없으면 그 도구 이름이 적힌 단계 줄을 뺌 (없는 도구를 부르려다 멈추지 않게)
# - 양식 파일의 칸을 채우는 실행과 읽기만 하는 실행에서는 늘 뺌 (넣을 자리나 승인할 사람이 없음)
# -in : config = 설정, recipe = Recipe -option : is_usable = False 면 모두 뺌 (default=True)
# -out: Recipe (있으면 쓰는 도구가 없는 레시피는 받은 그대로)
#----------------------------------------------------------------------
def fit_optional_tools(config:dict, recipe:Recipe, is_usable:bool=True)->Recipe:
    if len(recipe.optional_tools) == 0:
        return recipe
    known = _tool_effects(config) if is_usable and recipe.form_path == "" else {}
    added = [name for name in recipe.optional_tools if name in known]
    missing = [name for name in recipe.optional_tools if name not in known]
    kept = [line for line in recipe.steps.split("\n") if not any(name in line for name in missing)]
    return replace(recipe, allowed_tools=recipe.allowed_tools + added, steps="\n".join(kept), optional_tools=[])


# 지금 켜진 도구 {'search_docs': 'read', …}
def _tool_effects(config:dict)->dict[str, str]:
    effects:dict = {}
    for info in block_infos(config["tools"]).values():
        for spec in info.tools:
            effects[spec.name] = spec.side_effect
    if len(config.get("agent", {}).get("subagents", [])) > 0:
        effects[SUBAGENT_TOOL] = "read"
    if config.get("agent", {}).get("bookmark", {}).get("enabled", False) is True:        # [bong][2026-12-31] 접은 근거 되찾기 (DA-041)
        effects[LOAD_TOOL] = "read"
    if config.get("agent", {}).get("branches", {}).get("enabled", False) is True:        # [bong][2026-12-31] 자료원별 비교 (DA-043)
        effects[COMPARE_TOOL] = "read"
    if is_mail_ready(config):                           # [bong][2027-01-02] [tools].enabled 에는 없는 도구 => 메일 레시피에서만 생김 (DA-050)
        for name in MAIL_TOOLS:
            if not is_tool_blocked(config=config, name=name):
                effects[name] = "read"
    if is_work_ready(config):                           # [bong][2027-01-02] 위와 같음 (DA-052)
        for name in WORK_TOOLS:
            if not is_tool_blocked(config=config, name=name):
                effects[name] = "read"
    return effects


# [bong][2027-01-02] 메일을 읽는 레시피인지 (DA-050) => 대화를 따로 두고, 기록에 글을 남기지 않음
def is_mail_recipe(recipe:Recipe)->bool:
    return any(name in MAIL_TOOLS for name in recipe.allowed_tools + recipe.optional_tools)


# [bong][2027-01-02] 작업 장부를 읽는 레시피인지 (DA-052) => 메일과 같이 대화를 따로 둠
def is_work_recipe(recipe:Recipe)->bool:
    return any(name in WORK_TOOLS for name in recipe.allowed_tools + recipe.optional_tools)


# 레시피의 도구 가운데 저장하는 것 (목록에 보일 것)
def write_tools(config:dict, recipe:Recipe)->list[str]:
    effects = {**_tool_effects(config), WEB_FORM_TOOL: "external", APP_RECIPE_TOOL: "external"}         # [bong][2026-12-25] DA-026 · DA-029
    return [name for name in recipe.allowed_tools if effects.get(name, "read") != "read"]


#----------------------------------------------------------------------
# [bong][2026-12-24] 예약에 쓸 수 있는 레시피 찾기 (DA-013 2단계) => 아니면 RecipeError
# => 예약은 승인할 사람이 없다. 저장 도구만 빼고 돌리면 할 일을 반만 하므로, 저장하는 레시피는 아예 받지 않는다
# - 등록할 때와 돌 때마다 부른다 (등록한 뒤 파일에 저장 도구를 더하는 것도 걸리게)
#----------------------------------------------------------------------
def open_read_only_recipe(config:dict, name:str)->Recipe:
    recipe = find_recipe(config=config, name=name)
    check_tools(config=config, recipe=recipe)
    writes = write_tools(config=config, recipe=recipe)
    if len(writes) > 0:
        raise RecipeError(f'예약에는 읽기만 하는 레시피만 쓸 수 있습니다. {recipe.name} 의 저장 도구: {", ".join(writes)}')
    if is_mail_recipe(recipe):                          # [bong][2027-01-02] 결과 파일에 메일 내용이 남지 않게 (DA-050 FR-025)
        raise RecipeError(f'예약에서는 메일을 읽을 수 없습니다. {recipe.name} 대신 [알림] 의 아침 모음을 쓰세요')      # [bong][2027-01-02] 탭 이름을 [알림] 으로
    if is_work_recipe(recipe):                          # [bong][2027-01-02] 예약 실행은 장부를 읽지 못함 (DA-052 FR-019)
        raise RecipeError(f'예약에서는 작업 장부를 읽을 수 없습니다: {recipe.name}')
    if "look_video" in recipe.allowed_tools:            # [bong][2026-12-27] 예약에는 주지 않는 도구 (DA-030 FR-014)
        raise RecipeError(f'예약에서는 동영상 장면을 볼 수 없습니다. {recipe.name} 의 도구: look_video')
    # 문서중앙화는 브라우저에서 허용해야 붙으므로 예약에서는 못 씀 (DA-011 FR-003)
    connects:list = []
    for block_name in UNSCHEDULABLE_BLOCKS:
        info = block_infos(config["tools"]).get(block_name)
        if info is not None:
            connects.extend(spec.name for spec in info.tools if spec.name in recipe.allowed_tools)
    if len(connects) > 0:
        raise RecipeError(f'예약에서는 문서중앙화에 붙을 수 없습니다. {recipe.name} 의 도구: {", ".join(connects)}')
    return recipe


# 모델에 보낼 사용자 말 => 단계 글은 넣지 않음 (넣으면 레시피에 적힌 폴더가 '사용자가 말한 폴더' 가 되어 색인 승인을 건너뜀)
def recipe_question(recipe:Recipe, extra:str)->str:
    question = f"'{recipe.name}' 레시피를 단계대로 실행해 줘."
    if extra.strip() != "":
        question += f'\n덧붙인 말: {extra.strip()}'
    return question
