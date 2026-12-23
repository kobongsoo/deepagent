# Implementation Plan: DA-018 문서 보안 등급 확인 도구

- **Spec**: [spec.md](spec.md) · **작성일**: 2026-12-23

## Summary
`da_tool_document` 패키지에 읽기 전용 블록 `GradeToolBlock`(도구 `check_grade`)을 더한다. 파일 찾기 · 권한 확인 · 글 뽑기는 `ReadToolBlock` 의 것을 물려받고, 판정은 DA-015 의 `MoaiGradeChecker` 를 새 포트 `grade_checker` 로 받는다. 저장 검사와 달리 길게 보도록 조각 수 · 시간만 다른 검사기를 하나 더 만든다.

## 결정

| 물음 | 정한 것 | 까닭 |
|---|---|---|
| 새 패키지로 나누나 | 아니요. `da_tool_document` 안의 새 블록 | 블록 패키지끼리는 import 하지 않는데, 파일 찾기 · 권한 코드를 두 벌 둘 수 없음 |
| 켜는 법 | `[tools].enabled` 에 기본으로 넣고, `[guard.classify]` 가 꺼져 있으면 설정을 읽을 때 뺌 | 스위치를 하나로. 도구 목록 · doctor · 레시피가 모두 같은 목록을 봄 |
| 읽기 폴더 | `[tools.read]` 값을 관리자 정책 적용 **뒤에** 베낌 | 정책(DA-014)이 줄인 폴더가 그대로 적용되고, 두 도구의 범위가 어긋나지 않음 |
| 글을 모델에 주나 | 아니요. 등급 결과만 | 모델이 글을 보고 등급을 지어낼 거리를 없애고, 문서 속 지시도 막음 |
| 쓸 때를 어디에 적나 | 도구 설명에만 | 지시문에 한 줄 더하자 관계없는 질문이 흔들린 일이 있음(DA-004) |

## 고치는 곳
```
packages/da_tool_document/da_tool_document/
├── read_block.py      # 고침: 설정 읽기(_setup) · 파일 열기(_open)를 함수로 나눔 (동작 같음)
└── grade_block.py     # 새로: GradeToolBlock · check_grade
packages/da_app/da_app/
├── config.py          # 고침: 꺼져 있으면 grade 빼기, [tools.read] 값 베끼기
├── grade_setup.py     # 고침: make_grade_checker(max_chunks · total_timeout_sec 덮어쓰기)
└── app.py             # 고침: grade_checker 포트
packages/da_core/da_core/runscope.py      # 고침: 도구가 본 등급을 장부에 두기
packages/da_agent/da_agent/guard.py       # 고침: 도구가 끝난 뒤 그 등급을 기록에
config/config.toml                        # [tools].enabled · [tools.grade]
tests/test_grade_tool.py · tests/eval/measure_grade_tool.py
```

## 설정
```toml
[tools.grade]
block = "da_tool_document:GradeToolBlock"
max_chunks = 20           # 앞에서부터 1,500자짜리 이만큼 (약 30,000자)
total_timeout_sec = 20    # 모두 합친 제한 시간
```

## 흐름
1. `target` 이 `d_…` 면 `doc_search.get_document` 로 전체 글(권한 확인 포함), 아니면 `_open` 으로 파일을 찾아 글을 뽑는다.
2. 안 되면 까닭 + "짐작하지 말라"를 돌려주고 끝낸다. 서버를 부르지 않는다.
3. `grade_checker.check(text)` → `GradeNote`. 등급이 없으면 2 와 같은 말로 끝낸다.
4. 등급이 있으면 근거 장부에 문서를 적고, 등급을 장부에 둔 뒤 결과 글을 돌려준다.

## Constitution Check
- 읽기 전용(`side_effect = "read"`)이라 승인을 묻지 않는다. 글은 사내 주소로만 간다(`make_grade_checker` 의 주소 검사).
- 기록에 문서 글 · 근거 낱말을 남기지 않는다(DA-015 규칙 그대로).

## 구현 메모 (12-23)
- 검색에 없는 문서를 "찾지 못했다"로 끝내는 일이 있어, 지시문에 "먼저 search_docs, 없으면 이름을 그대로 check_grade 에"를 넣었다(`prompt_rules`).
- 회사 파일은 `16.주차운영안내_22.01.25.doc` 처럼 번호 · 날짜가 붙어 이름이 꼭 같지 않다. `FileFinder.find_similar` 로 찾고, 같은 내용의 사본은 해시로 합친다.

## 위험
- **평가 측정에 섞임**: 이 컴퓨터는 등급 검사를 켜 두어, 정답률 측정에도 도구 하나가 더 보인다. SC-003 으로 관계없는 질문에 부르지 않는지 본다. 앞 측정과 견줄 때는 끄고 잰다.
