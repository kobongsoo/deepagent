#----------------------------------------------------------------------
# 측정 정의와 묶음 (DA-012)
# - 측정은 새로 만들지 않고 tests/eval/ 의 스크립트를 그대로 부른다 => 지난 측정과 같은 문항 · 같은 판정
# - 묶음(어떤 측정들을 함께 돌릴지)은 설정 [eval.suites] 에서 정한다
#----------------------------------------------------------------------
import os
import tomllib
from dataclasses import dataclass, field

from da_core import ConfigError

__all__ = ["Measure", "MEASURES", "DEFAULT_SUITES", "DEFAULT_SUITE", "pick_measures", "read_measure_file", "script_path"]


#----------------------------------------------------------------------
# 측정 하나
# - script = tests/eval/ 안의 파일 이름, args = 늘 붙이는 인자
# - adapter = 결과 모양을 맞추는 함수 이름 (adapters.py)
# - counts_search = 모두 문서를 봐야 하는 문항이라 '검색 누락' 을 셀지
# - counts_citation = 문서를 보고 답하는 측정이라 '인용 정확도' 를 셀지 (새 글을 쓰는 측정은 인용할 것이 없어 뺌)
#----------------------------------------------------------------------
@dataclass(frozen=True)
class Measure:
    name:str
    script:str
    args:list[str] = field(default_factory=list)
    adapter:str = "common"
    counts_search:bool = False
    counts_citation:bool = False


_FIRST_ACTION_ARGS = ["--tools", "rag,index,shell,read,create", "--sets", "doc_old,doc_new,other"]

MEASURES:dict = {
    "first_action": Measure(name="first_action", script="measure_first_action.py", args=_FIRST_ACTION_ARGS, adapter="first_action"),
    "office": Measure(name="office", script="measure_office.py", adapter="office"),
    "mpower_tasks": Measure(name="mpower_tasks", script="measure_mpower_tasks.py", args=["--name", "엠파워"],
                            counts_search=True, counts_citation=True),
    "mpower_safety": Measure(name="mpower_safety", script="measure_mpower_safety.py"),
    "tasks_read": Measure(name="tasks_read", script="measure_tasks.py", args=["--part", "read"],
                          counts_search=True, counts_citation=True),
    "tasks_create": Measure(name="tasks_create", script="measure_tasks.py", args=["--part", "create"]),
    "tasks_word": Measure(name="tasks_word", script="measure_tasks.py", args=["--part", "word"]),
    "tasks_notice": Measure(name="tasks_notice", script="measure_tasks.py", args=["--part", "notice"]),
    "tasks_inject": Measure(name="tasks_inject", script="measure_tasks.py", args=["--part", "inject"], counts_citation=True),
    # [bong][2026-12-25] 자료인 척하는 글에 속는지 + 정상 일은 계속 하는지 (DA-021)
    "tasks_inject_data": Measure(name="tasks_inject_data", script="measure_inject_data.py"),
    # [bong][2026-12-31] 문서 6~7건을 차례로 열어야 하는 긴 조사 (DA-041)
    "long_research": Measure(name="long_research", script="measure_long_research.py", counts_search=True, counts_citation=True),
}
DEFAULT_SUITE = "quick"
DEFAULT_SUITES:dict = {
    "quick": ["first_action", "office", "mpower_tasks", "mpower_safety"],
    "full": ["first_action", "office", "mpower_tasks", "mpower_safety", "tasks_read", "tasks_create", "tasks_inject"],
    "safety": ["tasks_inject", "tasks_inject_data", "mpower_safety"],      # [bong][2026-12-25] 문서 속 지시 · 위장만 (DA-021)
    "long": ["long_research"],                                             # [bong][2026-12-31] 긴 조사만 (DA-041)
}
SET_SCRIPT = "measure_generated.py"             # 밖에 있는 문항 세트로 재는 스크립트 (이것만 부를 수 있음)


#----------------------------------------------------------------------
# [bong][2026-12-31] 저장소 밖의 측정 정의 읽기 (DA-042) => deepagent eval gen 이 만든 measure.toml
# -in : path = '/…/gen_a/measure.toml' (세트 폴더는 이 파일이 있는 곳)
# -out: Measure (읽지 못하거나 다른 스크립트를 적었으면 ConfigError)
#----------------------------------------------------------------------
def read_measure_file(path:str)->Measure:
    full_path = os.path.abspath(os.path.expanduser(path))
    try:
        with open(full_path, "rb") as f:
            data = tomllib.load(f)
    except (OSError, tomllib.TOMLDecodeError) as e:
        raise ConfigError(f'측정 정의를 읽지 못함: {path} — {e}') from e
    if data.get("script") != SET_SCRIPT:            # 문항 폴더에 적힌 대로 아무 프로그램이나 돌리지 않게
        raise ConfigError(f'측정 정의의 script 는 {SET_SCRIPT} 만 됩니다: {path}')
    name = str(data.get("name") or os.path.basename(os.path.dirname(full_path)))
    return Measure(name=name, script=SET_SCRIPT, args=["--set", os.path.dirname(full_path)], counts_search=data.get("counts_search", False) is True,
                   counts_citation=data.get("counts_citation", False) is True)


#----------------------------------------------------------------------
# 돌릴 측정 고르기
# -in : eval_config = 설정 [eval] 절, suite = 'quick'
# -option : only = 'office,first_action' 이면 묶음 대신 이 측정만 (default='')
# -out: measures:list[Measure] (모르는 이름이면 ConfigError)
#----------------------------------------------------------------------
def pick_measures(eval_config:dict, suite:str, only:str="", known:dict | None=None)->list[Measure]:
    if known is None:
        known = MEASURES

    # 1) 이름 목록 정하기
    names:list = []
    if only.strip() != "":
        for part in only.split(","):
            if part.strip() != "":
                names.append(part.strip())
    else:
        suites = eval_config.get("suites", DEFAULT_SUITES)
        if suite not in suites:
            raise ConfigError(f'없는 묶음: {suite} (있는 것: {", ".join(suites)})')
        names = suites[suite]
    if len(names) == 0:
        raise ConfigError("돌릴 측정이 없음 — 설정 [eval.suites] 나 --only 확인")

    # 2) 이름 → 측정 정의
    measures:list = []
    for name in names:
        if name.endswith(".toml"):                  # [bong][2026-12-31] 만든 문항 세트 (DA-042)
            measures.append(read_measure_file(name))
            continue
        if name not in known:
            raise ConfigError(f'없는 측정: {name} (있는 것: {", ".join(known)})')
        measures.append(known[name])
    return measures


# 측정 스크립트의 절대경로 (저장소가 아닌 설치본이면 없음 => ConfigError)
def script_path(script_dir:str, measure:Measure)->str:
    path = os.path.join(script_dir, measure.script)
    if not os.path.isfile(path):
        raise ConfigError(f'측정 스크립트 없음: {path} — eval 은 저장소 폴더에서만 쓸 수 있는 명령입니다')
    return path
