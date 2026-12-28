#----------------------------------------------------------------------
# 칸 목록 — YAML 파일을 읽어 검사하거나, 사용자가 말로 준 칸으로 임시 목록을 만든다 (DA-031)
# - 설치 : pip install pyyaml
# - 파일 하나 = 칸 목록 하나. 파일 이름(확장자 뺀 것)이 목록 이름이다
#   description: 용역 · 물품 계약서
#   fields:
#     - name: 계약금액
#       kind: money            # money(금액) · date(날짜) · period(기간) · person(사람) · text(글, 기본)
#       aliases: [계약대금]     # 문서에서 달리 부르는 이름
#       description: 부가세를 뺀 금액
#       required: true         # 찾지 못하면 확인 칸에 알림
#       multiple: false        # true 면 값 여러 개를 모두 적음
#----------------------------------------------------------------------
#--------------------------------------------------------------------------------
# 호출 예시
# schemas, problems = load_schemas(folder='config/extract_fields', max_fields=20)     # {'계약서': FieldSchema}, ['청구서.yaml: …']
# schema, error = spoken_schema(text='계약금액, 담당자', max_fields=20)
#--------------------------------------------------------------------------------
import os
import re

import yaml      # pip install pyyaml
from pydantic import ValidationError

from da_core import FieldDef, FieldSchema, is_hidden_character, nfc

__all__ = ["load_schemas", "spoken_schema", "guess_kind"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
MAX_FILE_BYTES = 64 * 1024                      # 칸 목록 파일 크기 상한
MAX_NAME_CHARS = 40                             # 칸 이름 길이 상한
FIELD_KEYS = ["name", "description", "aliases", "kind", "required", "multiple"]
TOP_KEYS = ["description", "fields"]
KIND_NAMES = ["money", "date", "period", "person", "text"]

# 말로 준 칸의 종류를 이름으로 짐작 (위에서부터 먼저 맞는 것) => 틀려도 대조 방법만 달라짐
KIND_WORDS = [("period", ["기간"]),
              ("money", ["금액", "대금", "비용", "가격", "단가", "합계", "총액", "보증금", "수수료", "세액"]),
              ("date", ["일자", "날짜", "기한", "마감", "시행일", "청구일", "작성일", "발행일", "체결일", "계약일", "지급일"]),
              ("person", ["담당자", "대표자", "성명", "작성자", "책임자"])]


# 칸 이름 → 종류 -in : name = '계약금액' -out: 'money'
def guess_kind(name:str)->str:
    for kind, words in KIND_WORDS:
        for word in words:
            if word in name:
                return kind
    return "text"


#----------------------------------------------------------------------
# 칸들 검사 (파일 · 말로 준 칸이 함께 씀)
# -out: error:str = '' 이면 괜찮음
#----------------------------------------------------------------------
def _check_fields(fields:list[FieldDef], max_fields:int)->str:
    if len(fields) == 0:
        return "칸이 하나도 없습니다"
    if len(fields) > max_fields:
        return f'칸이 {len(fields)}개입니다 (상한 {max_fields}개)'
    seen:set = set()
    for field in fields:
        if field.name == "":
            return "이름이 빈 칸이 있습니다"
        if len(field.name) > MAX_NAME_CHARS:
            return f'칸 이름이 너무 깁니다: {field.name[:MAX_NAME_CHARS]}…'
        has_bad_character = any(is_hidden_character(character) or character in "|\n\t" for character in field.name)
        if has_bad_character:
            return "칸 이름에 쓸 수 없는 글자가 있습니다"
        if field.name in seen:
            return f'칸 이름이 두 번 있습니다: {field.name}'
        seen.add(field.name)
    return ""


#----------------------------------------------------------------------
# 파일 하나 읽기
# -out: (schema:FieldSchema | None, error:str)
#----------------------------------------------------------------------
def _read_schema(path:str, name:str, max_fields:int)->tuple[FieldSchema | None, str]:
    # 1) 글 읽기
    try:
        if os.path.getsize(path) > MAX_FILE_BYTES:
            return None, f'파일이 너무 큽니다 (상한 {MAX_FILE_BYTES // 1024}KB)'
        with open(path, encoding="utf-8") as f:
            data = yaml.safe_load(f)
    except OSError as e:
        return None, f'열 수 없습니다: {e.strerror}'
    except UnicodeDecodeError:
        return None, "UTF-8 글이 아닙니다"
    except yaml.YAMLError as e:
        mark = getattr(e, "problem_mark", None)
        place = f' ({mark.line + 1}번째 줄)' if mark is not None else ""
        return None, f'YAML 문법이 틀렸습니다{place}'

    # 2) 모양 검사 => 모르는 키는 오타일 수 있어 알림
    if not isinstance(data, dict) or not isinstance(data.get("fields"), list):
        return None, "fields 에 칸들을 목록으로 적어야 합니다"
    for key in data:
        if key not in TOP_KEYS:
            return None, f'모르는 항목입니다: {key} (쓸 수 있는 것: {", ".join(TOP_KEYS)})'
    fields:list = []
    for number, row in enumerate(data["fields"], start=1):
        if not isinstance(row, dict) or not isinstance(row.get("name"), str):
            return None, f'{number}번째 칸에 name 이 없습니다'
        for key in row:
            if key not in FIELD_KEYS:
                return None, f'{number}번째 칸에 모르는 항목이 있습니다: {key} (쓸 수 있는 것: {", ".join(FIELD_KEYS)})'
        if row.get("kind", "text") not in KIND_NAMES:
            return None, f'{number}번째 칸의 kind 는 {" · ".join(KIND_NAMES)} 가운데 하나여야 합니다: {row["kind"]}'
        try:
            field = FieldDef.model_validate({**row, "name": nfc(row["name"].strip())})
        except ValidationError as e:
            key = ".".join(str(part) for part in e.errors()[0]["loc"])
            return None, f'{number}번째 칸의 {key} 값이 틀렸습니다'
        fields.append(field)
    error = _check_fields(fields=fields, max_fields=max_fields)
    if error != "":
        return None, error
    return FieldSchema(name=name, description=str(data.get("description") or ""), fields=fields), ""


#----------------------------------------------------------------------
# 폴더의 칸 목록 모두 읽기 => 틀린 파일은 그것만 빼고 까닭을 돌려줌
# -in : folder = 'config/extract_fields' (없어도 됨)
# -out: (schemas:dict[이름, FieldSchema], problems:list[str])
#----------------------------------------------------------------------
def load_schemas(folder:str, max_fields:int)->tuple[dict[str, FieldSchema], list[str]]:
    schemas:dict = {}
    problems:list = []
    if folder == "" or not os.path.isdir(folder):
        return schemas, problems
    for file_name in sorted(os.listdir(folder)):
        stem, extension = os.path.splitext(nfc(file_name))
        is_schema_file = extension.lower() in [".yaml", ".yml"] and not stem.startswith(".")
        if not is_schema_file:
            continue
        schema, error = _read_schema(path=os.path.join(folder, file_name), name=stem, max_fields=max_fields)
        if error == "" and stem in schemas:
            error = "같은 이름의 칸 목록이 이미 있습니다"
        if error != "":
            problems.append(f'칸 목록 {nfc(file_name)}: {error}')
            continue
        schemas[stem] = schema
    return schemas, problems


#----------------------------------------------------------------------
# 말로 준 칸 → 임시 칸 목록
# -in : text = '계약금액, 담당자'
# -out: (schema:FieldSchema | None, error:str)
#----------------------------------------------------------------------
def spoken_schema(text:str, max_fields:int)->tuple[FieldSchema | None, str]:
    fields:list = []
    for part in re.split(r"[,，、·/\n;]+", text):
        name = nfc(part.strip().strip("\"'[]"))
        is_new = name != "" and all(field.name != name for field in fields)       # 두 번 말한 칸은 한 번만
        if is_new:
            fields.append(FieldDef(name=name, kind=guess_kind(name)))
    error = _check_fields(fields=fields, max_fields=max_fields)
    if error != "":
        return None, error
    return FieldSchema(name="", fields=fields), ""
