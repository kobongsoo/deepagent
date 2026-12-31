#----------------------------------------------------------------------
# 시험 기준 · 결과를 레시피와 함께 남기기 (DA-044) — <레시피 폴더>/<이름>/
# - SKILL.md · 시험기준.yaml · 시험결과.json · (양식을 쓰면) 양식.hwpx 나 양식.docx
# - 문서 글 · 결과물 글 · 떨어진 값은 남기지 않는다 (표본의 주제는 다시 시험하려고 기준 파일에만)
#
# 호출 예시
# path = save_recipe(config=config, draft=draft, criteria=criteria, samples=samples, result=result, form_path='')
# load_plan(folder)                                       # (criteria, samples) | None
#----------------------------------------------------------------------
import json
import os
import shutil
import tempfile
from datetime import datetime

import yaml                                             # pip install pyyaml

from ..index_file import update_index
from ..store import RECIPE_FILE_NAME, RecipeError, check_recipe_name, recipe_settings
from ..recipe_files import PLAN_FILE, RESULT_FILE
from .criteria import Criterion, Sample, criteria_sha
from .template import FORM_STEM, write_new_folder
from .write import Draft

__all__ = ["load_plan", "make_result", "save_plan", "save_recipe", "save_result"]


#----------------------------------------------------------------------
# 결과 파일의 내용 => 까닭 글에는 결과물의 값이 섞일 수 있어 떨어진 기준의 종류만
# -in : recipe_sha = SKILL.md 의 지문, judged = [JudgedSample, …]
#----------------------------------------------------------------------
def make_result(recipe_sha:str, criteria:list, samples:list, model:str, verdict:str, judged:list)->dict:
    rows = [{"role": one.run.sample.role, "verdict": one.verdict, "failed": list(dict.fromkeys(kind for kind, _ in one.failed)),
             "elapsed_sec": round(one.run.elapsed_sec, 1)} for one in judged]
    return {"version": 1, "recipe_sha": recipe_sha, "criteria_sha": criteria_sha(criteria=criteria, samples=samples), "model": os.path.basename(model.rstrip("/")),
            "tested_at": datetime.now().astimezone().isoformat(timespec="seconds"), "verdict": verdict, "samples": rows}


# -option : is_made = 만들기로 생긴 레시피인지 (손으로 쓴 레시피에 기준만 더한 것이면 False)
# 기준 파일의 글 => 옛 문서 값의 지문(old_value)은 만드는 동안만 쓰고 남기지 않음
def _plan_text(name:str, criteria:list, samples:list, is_made:bool=False)->bytes:
    data = {"version": 1, "recipe": name, "made": is_made, "criteria": [criterion.row() for criterion in criteria if criterion.kind != "old_value"],
            "samples": [{"text": sample.text, "role": sample.role} for sample in samples]}
    return yaml.safe_dump(data, allow_unicode=True, sort_keys=False, width=1000).encode("utf-8")


def _result_text(result:dict)->bytes:
    return (json.dumps(result, ensure_ascii=False, indent=1) + "\n").encode("utf-8")


#----------------------------------------------------------------------
# 합격한 레시피 등록 => 내 레시피 폴더(dirs 의 마지막)에 새 폴더로만
# -in : form_path = 양식 파일 ('' 이면 없음), result = None 이면 시험하지 않고 저장 ([bong][2026-12-31] FR-057)
# -out: path:str = SKILL.md 의 경로 (안 되면 RecipeError 이고 남는 파일 없음)
#----------------------------------------------------------------------
def save_recipe(config:dict, draft:Draft, criteria:list, samples:list, result:dict | None, form_path:str="")->str:
    folders = recipe_settings(config)["dirs"]
    if len(folders) == 0:
        raise RecipeError("[recipes].dirs 가 비어 있어 저장할 곳이 없습니다")
    folder = os.path.join(folders[-1], check_recipe_name(draft.name))
    files = {RECIPE_FILE_NAME: draft.text().encode("utf-8"), PLAN_FILE: _plan_text(name=draft.name, criteria=criteria, samples=samples, is_made=True)}
    if result is not None:
        files[RESULT_FILE] = _result_text({**result, "recipe_sha": draft.recipe().sha})         # 이름만 바꿔 저장하면 파일 지문이 달라짐
    if form_path != "":
        try:
            with open(form_path, "rb") as f:
                files[FORM_STEM + os.path.splitext(form_path)[1].lower()] = f.read()
        except OSError as e:
            raise RecipeError(f'양식 파일을 읽지 못해 저장하지 않았습니다 ({e.strerror})') from None
    write_new_folder(folder=folder, files=files)
    update_index(config=config)                         # [bong][2026-12-31] 목록 파일도 맞춤 (DA-044 US12)
    return os.path.join(folder, RECIPE_FILE_NAME)


#----------------------------------------------------------------------
# 남겨 둔 기준 읽기 -out: (criteria, samples) | None (파일이 없음). 깨졌으면 RecipeError
#----------------------------------------------------------------------
def load_plan(folder:str)->tuple[list, list] | None:
    path = os.path.join(folder, PLAN_FILE)
    if not os.path.isfile(path):
        return None
    try:
        with open(path, encoding="utf-8") as f:
            data = yaml.safe_load(f)
        criteria = [Criterion(kind=str(row["kind"]), names=tuple(str(name) for name in row.get("names", [])), count=int(row.get("count", 1)),
                              extension=str(row.get("extension", "")), template=str(row.get("template", ""))) for row in data["criteria"]]
        samples = [Sample(text=str(row["text"]), role=str(row["role"])) for row in data["samples"]]
    except (OSError, UnicodeDecodeError, yaml.YAMLError, KeyError, TypeError, ValueError, AttributeError):
        raise RecipeError(f'{PLAN_FILE} 을 읽을 수 없습니다: {path} — 고치거나 지운 뒤 다시 하세요') from None
    return criteria, samples


# 기준을 처음 정한 손으로 쓴 레시피에 기준 파일 더하기 (이미 있으면 그대로 둠)
# [bong][2026-12-31] -option : fills_made = 시험하지 않고 저장한 레시피의 빈 표본을 채움 (기준은 저장한 그대로)
def save_plan(folder:str, name:str, criteria:list, samples:list, fills_made:bool=False):
    if fills_made:
        _replace_file(folder=folder, name=PLAN_FILE, data=_plan_text(name=name, criteria=criteria, samples=samples, is_made=True))
        return
    try:
        with open(os.path.join(folder, PLAN_FILE), "xb") as f:
            f.write(_plan_text(name=name, criteria=criteria, samples=samples))
    except FileExistsError:
        return
    except OSError as e:
        raise RecipeError(f'{PLAN_FILE} 을 저장하지 못했습니다 ({e.strerror})') from None


# 다시 시험한 결과로 결과 파일 바꾸기 => 다 쓴 뒤에 바꿔 넣음 (쓰다 끊겨도 앞 결과가 남게)
def save_result(folder:str, result:dict):
    _replace_file(folder=folder, name=RESULT_FILE, data=_result_text(result))


def _replace_file(folder:str, name:str, data:bytes):
    try:
        descriptor, temp_path = tempfile.mkstemp(dir=folder, prefix=".시험결과-")
        with os.fdopen(descriptor, "wb") as f:
            f.write(data)
        shutil.move(temp_path, os.path.join(folder, name))
    except OSError as e:
        raise RecipeError(f'{name} 을 저장하지 못했습니다 ({e.strerror})') from None
