#----------------------------------------------------------------------
# 칸 목록 시험 (DA-031 FR-001 · US4) — 파일 읽기 · 틀린 파일 · 말로 준 칸 · doctor 가 알림 · 레시피
#----------------------------------------------------------------------
import os

import pytest

from da_app.config import DEFAULT_CONFIG_PATH
from da_tool_extract import guess_kind, load_schemas, spoken_schema


def write(folder, name, text):
    with open(os.path.join(str(folder), name), "w", encoding="utf-8") as f:
        f.write(text)


def test_default_list_is_good():
    folder = os.path.join(os.path.dirname(DEFAULT_CONFIG_PATH), "extract_fields")
    schemas, problems = load_schemas(folder=folder, max_fields=20)
    assert problems == [] and [field.kind for field in schemas["계약서"].fields] == ["money", "period", "text", "person"]
    assert schemas["계약서"].fields[0].required and "계약대금" in schemas["계약서"].fields[0].aliases


# 틀린 파일은 그것만 빼고 파일 이름과 까닭을 알림
@pytest.mark.parametrize("text, word", [
    ("fields: [", "YAML 문법"), ("- 가\n", "fields"), ("fields: []", "칸이 하나도"), ("fields:\n  - kind: money\n", "1번째 칸에 name"),
    ("fields:\n  - name: 가\n    kind: 돈\n", "kind"), ("fields:\n  - name: 가\n    alias: [나]\n", "모르는 항목이 있습니다: alias"),
    ("fields:\n  - name: 가\n  - name: 가\n", "두 번"), ("fields:\n  - name: 가\n    aliases: 나\n", "aliases"), ("필드: 1\nfields: []\n", "모르는 항목입니다"),
    ("fields:\n" + "".join(f'  - name: 칸{number}\n' for number in range(4)), "상한 3개"), ("fields:\n  - name: '가|나'\n", "쓸 수 없는 글자")])
def test_wrong_file_is_told(tmp_path, text, word):
    write(tmp_path, "좋음.yaml", "fields:\n  - name: 금액\n")
    write(tmp_path, "틀림.yaml", text)
    schemas, problems = load_schemas(folder=str(tmp_path), max_fields=3)
    assert list(schemas) == ["좋음"]
    assert len(problems) == 1 and "틀림.yaml" in problems[0] and word in problems[0]


def test_missing_folder_and_other_files(tmp_path):
    assert load_schemas(folder=str(tmp_path / "없음"), max_fields=3) == ({}, [])
    write(tmp_path, "메모.txt", "아무 글")
    assert load_schemas(folder=str(tmp_path), max_fields=3) == ({}, [])


def test_spoken_fields():
    schema, error = spoken_schema(text="계약금액, 계약기간 · 담당자, 계약금액", max_fields=20)
    assert error == "" and schema.name == ""
    assert [(field.name, field.kind) for field in schema.fields] == [("계약금액", "money"), ("계약기간", "period"), ("담당자", "person")]
    assert spoken_schema(text=" , ", max_fields=20)[0] is None
    assert "상한 2개" in spoken_schema(text="가,나,다", max_fields=2)[1]


@pytest.mark.parametrize("name, kind", [("청구금액", "money"), ("지급기한", "date"), ("시행일", "date"), ("문서번호", "text"), ("대표자", "person"), ("납품기간", "period")])
def test_guess_kind(name, kind):
    assert guess_kind(name) == kind
