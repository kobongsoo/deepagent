#----------------------------------------------------------------------
# 레시피 폴더의 시험 상태와 양식 (DA-044) — store.py 가 레시피를 읽을 때 씀 (만들기 부품을 불러오지 않게 따로 둠)
# - read_test_state('…/출장결과보고초안', sha='1a2b…')         # '시험 통과 (2026-12-31)' | '시험한 뒤 바뀜' | '시험 안 함'
# - find_form('…/출장결과보고초안')                       # ('…/양식.docx', ['제목'])
#----------------------------------------------------------------------
import json
import os

import yaml                                             # pip install pyyaml

__all__ = ["PLAN_FILE", "RESULT_FILE", "FORM_NAMES", "find_form", "is_made_recipe", "needs_form", "read_test_state"]

PLAN_FILE = "시험기준.yaml"
RESULT_FILE = "시험결과.json"
FORM_NAMES = ["양식.hwpx", "양식.docx"]
VERDICT_TEXTS = {"pass": "시험 통과", "fail": "시험 불합격", "unknown": "판정 못 함"}


# -in : folder = 레시피 폴더, sha = 지금 SKILL.md 의 지문
def read_test_state(folder:str, sha:str)->str:
    path = os.path.join(folder, RESULT_FILE)
    if not os.path.isfile(path):
        return "시험 안 함"
    try:
        with open(path, encoding="utf-8") as f:
            result = json.load(f)
        verdict_text = VERDICT_TEXTS[result["verdict"]]
        if result["recipe_sha"] != sha:
            return "시험한 뒤 바뀜"
        return f'{verdict_text} ({str(result["tested_at"])[:10]})'
    except (OSError, ValueError, KeyError, TypeError):
        return "시험 결과를 읽을 수 없음"


#----------------------------------------------------------------------
# 레시피 폴더의 양식 -out: (path, required) (없으면 ('', []))
# => 필수 칸은 시험기준.yaml 의 template 기준에서. 읽을 수 없으면 필수 칸 없음으로 (양식의 칸 이름은 저장 도구가 다시 봄)
#----------------------------------------------------------------------
def find_form(folder:str)->tuple[str, list[str]]:
    form_path = ""
    for name in FORM_NAMES:
        path = os.path.join(folder, name)
        if form_path == "" and os.path.isfile(path) and not os.path.islink(path):
            form_path = path
    row = _template_row(folder)
    if form_path == "":
        return "", []
    return form_path, [str(name) for name in row.get("names", [])]


# 양식을 쓰기로 한 레시피인지 => 양식 파일이 없어졌을 때 알리려고
def needs_form(folder:str)->bool:
    return len(_template_row(folder)) > 0


# 만들기로 생긴 레시피인지 => 시험할 때처럼 자기 양식만 보이게 하려고
def is_made_recipe(folder:str)->bool:
    return _read_plan(folder).get("made") is True


# 기준 파일의 내용 (없거나 읽을 수 없으면 {})
def _read_plan(folder:str)->dict:
    try:
        with open(os.path.join(folder, PLAN_FILE), encoding="utf-8") as f:
            data = yaml.safe_load(f)
    except (OSError, UnicodeDecodeError, yaml.YAMLError):
        return {}
    return data if isinstance(data, dict) else {}


def _template_row(folder:str)->dict:
    try:
        for row in _read_plan(folder)["criteria"]:
            if row["kind"] == "template" and isinstance(row.get("names", []), list):
                return row
    except (KeyError, TypeError, AttributeError):
        pass
    return {}
