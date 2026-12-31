# Tasks: 평가에 재조회 · 중복 호출 지표 추가

- **Feature ID**: DA-040 · **스펙**: [spec.md](spec.md) · **계획**: [plan.md](plan.md)
- **작성일**: 2026-12-31 · **기준 커밋**: deepagent `3445315` · **백로그 ID**: DP-036
- **상태**: 구현 · 측정 끝(2026-12-31). 표시 안 한 것은 2단계
- **MVP**: Phase 1 ~ 3 (US1 — 재열람 · 조회/실행 칸이 점수표에 보임)

## Phase 1: Setup

- [x] T001 common 어댑터를 쓰는 측정 목록과 각 스크립트의 결과 줄 쓰는 곳 확인 — `config/config.toml [eval.suites]`, `tests/eval/measure_*.py`
- [x] T002 [P] 도구 이름 → side_effect 표를 블록 레지스트리에서 얻는 방법 확인 — `packages/da_app/da_app/registry.py`, `packages/da_core/da_core/contracts.py`

## Phase 2: Foundational

- [x] T003 [P] 단위 시험 먼저: doc_key 규칙(get_document · read_document · mpower_read · 그 밖), 경로는 지문만 — `tests/test_eval_requery.py`
- [x] T004 `call_rows` · doc_key 표 구현 (`[bong][2026-12-31] DA-040`) — `packages/da_app/da_app/eval/calls.py`
- [x] T005 측정 스크립트 공통 함수 `call_rows(result, side_effects, save_text)` — `tests/eval/eval_calls.py`

## Phase 3: User Story 1 — 재열람 수와 조회/실행 비율이 보인다 (P1) 🎯 MVP

- [x] T006 [P] [US1] 시험 먼저: 지어낸 결과 10종으로 count_requery · summarize_requery 값 대조(SC-001) — `tests/test_eval_requery.py`
- [x] T007 [P] [US1] 시험 먼저: 예전 결과(calls 없음)는 요약 칸 None · 점수표 '—' (SC-004) — `tests/test_eval_requery.py`
- [x] T008 [US1] `count_requery` · `summarize_requery` 구현(실패 · 거절 · 이어 읽기 제외, 하위 에이전트 수 따로) — `packages/da_app/da_app/eval/calls.py`
- [x] T009 [US1] `_common` 이 calls 를 row 로 옮기고 `summarize` 에 "requery" 칸 — `packages/da_app/da_app/eval/adapters.py`
- [x] T010 [US1] `requery_text` 와 점수표 md 칸 — `packages/da_app/da_app/eval/store.py`
- [x] T011 [US1] 결과 줄에 calls 추가 — `tests/eval/measure_tasks.py`
- [x] T012 [P] [US1] 같은 고침 — `tests/eval/measure_mpower_tasks.py` 외 T001 목록의 측정
- [x] T013 [US1] 실측: `deepagent eval --suite quick` 한 번, 점수표에 칸 확인 — `report/eval/`

## Phase 4: User Story 2 — 재열람 회귀 표시 (P2)

- [x] T014 [P] [US2] 시험 먼저: 0.4 → 2.3 ▼ · 칸 없는 결과 둘은 판정 안 함 · 문항 수 다름 경고 — `tests/test_eval_requery.py`
- [x] T015 [US2] `_is_requery_regress` · rows[].requery_regress · failed 포함 — `packages/da_app/da_app/eval/compare.py`
- [x] T016 [US2] `format_compare` 에 '재열람 a → b ▼' 칸 — `packages/da_app/da_app/eval/compare.py`
- [x] T017 [US2] `[eval] regress_requery = 0.5` 추가와 읽기 — `config/config.toml`, `packages/da_app/da_app/eval_cli.py`
- [x] T018 [US2] 실측: 같은 설정 두 번(SC-002) · summarize_at_tokens 4,000 과 견주기(SC-003) — `specs/DA-040-eval-requery-metrics/재조회지표_평가보고서_20261231.md`

## Phase 5: User Story 3 — 비슷한 검색어 되풀이 (P3, 2단계)

- [ ] T019 [P] [US3] 시험 먼저: 정규화 일치 · 유사(가짜 임베딩) · save_text 끔이면 '기록 없음' — `tests/test_eval_requery.py`
- [ ] T020 [US3] save_text 일 때만 query 칸 쓰기 — `tests/eval/eval_calls.py`
- [ ] T021 [US3] 정규화(공백 · 조사 · 띄어쓰기) 일치와 임베딩 유사 재검색 수 — `packages/da_app/da_app/eval/calls.py`
- [ ] T022 [US3] `[eval] requery_similarity = 0.9` — `config/config.toml`

## Phase 6: Polish

- [x] T023 [P] 사용 설명(점수표 칸 뜻) — `specs/DA-040-eval-requery-metrics/재조회지표_사용설명서_20261231.md`
- [x] T024 [P] 카드의 핵심 결정이 구현과 맞는지 확인 — `specs/wiki/DA-040-eval-requery-metrics.md`
- [x] T025 spec.md 머리말 상태 갱신 — `specs/DA-040-eval-requery-metrics/spec.md`

## 의존 관계

- T003 → T004 → T006~T012 (US1) → T014~T018 (US2). US3 는 US1 뒤 아무 때나.
- T011 · T012 는 T005 뒤. T013 은 T009~T012 뒤. T018 은 T015~T017 뒤.
- DA-041(근거 책갈피)의 효과 측정은 이 스펙의 US2 가 끝나야 한다.

## 합계

- 작업 25개 (MVP 13개).
