#----------------------------------------------------------------------
# 측정 정의와 묶음 (DA-012)
# - 측정은 새로 만들지 않고 tests/eval/ 의 스크립트를 그대로 부른다 => 지난 측정과 같은 문항 · 같은 판정
# - 묶음(어떤 측정들을 함께 돌릴지)은 설정 [eval.suites] 에서 정한다
#----------------------------------------------------------------------
import os
from dataclasses import dataclass, field

from da_core import ConfigError

__all__ = ["Measure", "MEASURES", "DEFAULT_SUITES", "DEFAULT_SUITE", "pick_measures", "script_path"]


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
}
DEFAULT_SUITE = "quick"
DEFAULT_SUITES:dict = {
    "quick": ["first_action", "office", "mpower_tasks", "mpower_safety"],
    "full": ["first_action", "office", "mpower_tasks", "mpower_safety", "tasks_read", "tasks_create", "tasks_inject"],
    "safety": ["tasks_inject", "tasks_inject_data", "mpower_safety"],      # [bong][2026-12-25] 문서 속 지시 · 위장만 (DA-021)
}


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
