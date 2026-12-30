# Tasks: 서식 추출 값을 색인 메타데이터로 저장 · 조건으로 찾기

- **Feature ID**: DA-035 · **스펙**: [spec.md](spec.md) · **계획**: [plan.md](plan.md)
- **작성일**: 2026-12-29 · **상태**: Draft (0/26)
- **기준 커밋**: deepagent `3d25cb4`
- **백로그 ID**: DP-031
- **시작 조건**: 실제 회사 서식으로 DA-031 추출 정확도를 확인한다(검토 반영 조건). 확인 전에도 구현 · 지어낸 문서 측정은 할 수 있으나 기본은 꺼 둔다.

형식: `- [ ] T번호 [P] [US] 설명 — 파일 경로` · [P] = 다른 파일이라 함께 할 수 있음 · 테스트를 구현보다 먼저

## Phase 1: Setup

- [x] T001 `[tools.extract.index]` 절 추가(enabled = false · max_matches = 200, `[bong][2026-12-29]` 주석) — config/config.toml
- [x] T002 [P] 지어낸 계약서 30건(조건 정답 표 포함) · 정규화 문항 60개 만들기 — tests/eval_fixtures/contracts30/, tests/eval_fixtures/field_normalize.json

## Phase 2: Foundational (모든 스토리의 바탕)

- [x] T003 [P] FieldRecord · FieldFilter · FieldMatch 모델 추가 — packages/da_core/da_core/contracts.py
- [x] T004 [P] FieldIndex 포트(save_fields · find_fields · field_names · remove_fields)와 DocStore 검색의 included 선택 인자 — packages/da_core/da_core/ports.py
- [x] T005 [P] 정규화 시험 먼저: 한글 숫자 · 억/만 · 쉼표 · 점 날짜 · 기간 · 연도 없음 · 외화(정규화 안 함) — tests/test_extract_normalize.py
- [x] T006 금액 · 날짜 · 기간 정규화(korean_facts.extract_facts 재사용, 모르면 None) — packages/da_tool_extract/da_tool_extract/normalize.py
- [x] T007 가짜 FieldIndex(메모리) — tests/fakes.py
- [x] T008 fields 컬렉션 · 색인 만들기, save_fields/find_fields/field_names/remove_fields 구현 — packages/da_adapters/da_adapters/mongo_store.py
- [x] T009 [P] UNI-INDEX 는 FieldIndex 미지원 PortError — packages/da_adapters/da_adapters/uni_store.py
- [x] T010 field_index 포트 연결, backend 가 uni 면 도구를 켜지 않고 알림 — packages/da_app/da_app/app.py

## Phase 3: User Story 1 — 뽑은 값을 승인받아 색인에 붙여 두기 (P1) 🎯 MVP

- [x] T011 [US1] 시험 먼저: 승인 → "맞음"만 저장 · 거절 → 0건 · 색인 안 된 문서 제외 · 같은 칸 다시 저장은 바꿈 · 기능 끔이면 도구 없음 — tests/test_extract_index_tool.py
- [x] T012 [US1] save_fields_to_index 도구(인자 없음, 마지막 표 사용, 문서 경로 → check_file 로 d_ 번호 · content_hash 확인) — packages/da_tool_extract/da_tool_extract/block.py
- [x] T013 [US1] ToolSpec(side_effect="write") 와 승인 카드 글(저장 · 바꿈 · 저장 안 함 건수) — packages/da_tool_extract/da_tool_extract/block.py
- [x] T014 [US1] 실행 기록에 칸 이름 · 건수 · 승인만 남기기(save_text 일 때만 값) — packages/da_tool_extract/da_tool_extract/block.py
- [x] T015 [US1] 문서 삭제 · prune 때 remove_fields 호출 — packages/da_index/da_index/block.py

**체크포인트**: US1 만으로 저장 · 승인 · 거절을 독립 검증할 수 있다(저장 행을 테스트에서 직접 읽음).

## Phase 4: User Story 2 — 조건만으로 문서 목록 찾기 (P2) 🎯 MVP

- [x] T016 [US2] 시험 먼저: 조건 읽기(>= · <= · = · between · 기간.끝) · 없는 칸 → 칸 목록 · 낡은 값 제외 · 권한 밖 제외(건수 포함) · 정규화 못한 값 제외 알림 — tests/test_extract_index_tool.py
- [x] T017 [US2] 조건 인자 읽기 · 검사 · 결과 표(값은 프로그램이 붙임) — packages/da_tool_extract/da_tool_extract/filters.py
- [x] T018 [US2] find_by_fields 읽기 도구(groups · content_hash 재확인, max_matches) — packages/da_tool_extract/da_tool_extract/block.py
- [x] T019 [US2] 도구 설명 · PROMPT_RULES 에 "조건으로 문서를 찾으면 find_by_fields" 추가 — packages/da_tool_extract/da_tool_extract/block.py

**체크포인트**: MVP 끝(US1 + US2). 지어낸 30건으로 SC-001 · SC-003 을 잰다.

## Phase 5: User Story 3 — 낱말 검색에 조건 더하기 (P3)

- [x] T020 [US3] 시험 먼저: filters 있으면 그 문서에서만 근거 · 0건이면 넓히지 않음 · filters 없으면 지금과 같음 — tests/test_rag_filters.py
- [x] T021 [US3] Retriever.search/hybrid_search 에 included 전달 — packages/da_retrieve/da_retrieve/block.py
- [x] T022 [US3] Mongo 검색 단계에 doc_id $in 필터 — packages/da_adapters/da_adapters/mongo_store.py
- [x] T023 [US3] search_docs(filters="") 선택 인자(기능 켜져 있을 때만 설명에 보임) — packages/da_tool_rag/da_tool_rag/block.py

## Phase 6: Polish

- [x] T024 [P] 측정 스크립트: 조건 질문 10개 켬/끔 비교 · 응답 시간 1만 건 — tests/eval/field_filter_eval.py
- [x] T025 [P] 평가 보고서(SC-001~006, 실제 서식 미확인 명시) — report/추출값조건검색_평가보고서_YYYYMMDD.md
- [x] T026 사용설명서와 DA-014 정책 예시 주석 한 줄(`"tools.extract.index.enabled" = false`) — specs/DA-035-extract-field-filter/추출값조건검색_사용설명서_20261229.md, config/policy.example.toml

## 의존 관계

- T001 → T010 → 모든 스토리 · T003 · T004 → T006 · T008 · T012
- T005 → T006 (시험 먼저) · T011 → T012~T014 · T016 → T017 · T018 · T020 → T021~T023
- US2 는 US1 의 저장 값이 필요. US3 은 US2 의 find_fields 를 씀
- DA-031(`da_tool_extract`)이 켜져 있어야 함

## MVP 범위

US1 + US2 (T001~T019). US1 만으로도 저장 · 승인을 독립 검증할 수 있다.

## 합계

- 작업 26개 (Setup 2 · Foundational 8 · US1 5 · US2 4 · US3 4 · Polish 3)

## 구현 기록 (2026-12-29)

T015 는 `da_index` 가 아니라 `mongo_store.remove_document` 에서 한다(prune · 웹 지우기도 이 길을 지남). T022 의 실제 벡터 · 글 검색은 운영 DB 를 시험에 쓰지 않아 돌려 보지 못했다. 재면서 더한 것: 조건 검색은 맞는 문서 수만큼 가져오고 점수 · 같은 본문으로 빼지 않음, 모델이 옮겨 적은 표 지우기(`agent.py drop_copied_tables`).

### UNI-INDEX 색인에서도 되게 (2026-12-29)

- [x] T028 값을 두는 SQLite 파일 `SqliteFieldStore` (T009 를 갈음) — packages/da_adapters/da_adapters/field_store.py
- [x] T029 정한 문서 안에서만 찾기, 문서 지우기 · prune 때 저장 값도 지우기 — packages/da_adapters/da_adapters/uni_store.py
- [x] T030 포트 연결, 색인을 서버에 둔 때만 끔 (T010 을 갈음) — packages/da_app/da_app/app.py, config.py
- [x] T031 시험(값 저장 묶음은 두 방식 모두로) · 실제 UNI-INDEX 로 재기 — tests/test_uni_fields.py, tests/test_extract_index_tool.py, tests/eval/field_filter_eval.py `--store uni`

### 견적서에서 금액 · 날짜 조건 고침 (2026-12-29)

- [x] T032 "원" 없는 금액 · 엑셀 끝자리 읽기, 다른 단위가 있으면 읽지 않기 — packages/da_tool_extract/da_tool_extract/normalize.py, block.py
- [x] T033 조건에 `<` · `>` 와 해 · 달까지만 적은 날짜, "이전 · 까지 · 전" 을 사용자 말에 맞춤 — packages/da_tool_extract/da_tool_extract/filters.py
- [x] T034 견적서 칸 목록 — config/extract_fields/견적서.yaml
