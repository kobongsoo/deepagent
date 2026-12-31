# Tasks: 사내 문서로 평가 문항 자동 만들기

- **Feature ID**: DA-042 · **스펙**: [spec.md](spec.md) · **계획**: [plan.md](plan.md)
- **작성일**: 2026-12-31 · **기준 커밋**: deepagent `3445315` · **백로그 ID**: DP-037
- **상태**: 시작 전
- **MVP**: Phase 1 ~ 3 (US1 — 정답이 고정된 사실 문항 세트를 만들어 eval 로 바로 돌림)

## Phase 1: Setup

- [ ] T001 측정 정의를 바깥 폴더에서 읽을 수 있는지 확인(suites · runner) — `packages/da_app/da_app/eval/suites.py`, `packages/da_app/da_app/eval/runner.py`
- [ ] T002 [P] DA-031 `extract_fields` 를 사실 뽑기에 다시 쓸 수 있는지 판단 — `packages/da_tool_extract/`
- [ ] T003 [P] 지어낸 평가용 문서 10건 생성기(계약서 · 청구서 · 공문 · 규정, docx · txt) — `tests/eval/gen_samples/make_gen_samples.py`

## Phase 2: Foundational

- [ ] T004 [P] 시험 먼저: 사내 주소 아니면 거부 · 출력 폴더가 입력/색인 폴더면 거부 — `tests/test_eval_gen.py`
- [ ] T005 `eval gen` 인자와 action 추가 (`[bong][2026-12-31] DA-042`) — `packages/da_app/da_app/cli.py`, `packages/da_app/da_app/eval_cli.py`
- [ ] T006 `run_gen` 뼈대 · 시작 검사 — `packages/da_app/da_app/eval/gen/run.py`
- [ ] T007 `[eval.gen]` 절 — `config/config.toml`

## Phase 3: User Story 1 — 정답이 고정된 사실 문항 (P1) 🎯 MVP

- [ ] T008 [P] [US1] 시험 먼저: 정답이 근거 원문에 있으면 통과 · 없으면 버림(금액 · 날짜 정규화) — `tests/test_eval_gen.py`
- [ ] T009 [P] [US1] 시험 먼저: 비슷한 질문 중복 제거 · 개인정보 값 거름 · seed 재현 — `tests/test_eval_gen.py`
- [ ] T010 [US1] 문서 → 문단 · 표 셀 위치 → 사실 후보(사내 모델 JSON) → 원문 대조 — `packages/da_app/da_app/eval/gen/facts.py`
- [ ] T011 [US1] 질문 · 정답 · accept 목록 만들기 — `packages/da_app/da_app/eval/gen/questions.py`
- [ ] T012 [US1] questions.jsonl · measure.toml · report.md 쓰기 — `packages/da_app/da_app/eval/gen/store.py`
- [ ] T013 [US1] 생성 세트 측정 스크립트(common 형식, DA-040 calls) — `tests/eval/measure_generated.py`
- [ ] T014 [US1] 실측: 지어낸 10건 · 30문항 생성 → eval 실행(SC-003 · SC-005) — `/tmp/gen_a`, `report/eval/`

## Phase 4: User Story 2 — 개정판 · 방해 문서 (P2)

- [ ] T015 [P] [US2] 시험 먼저: 개정판은 값 · 시행일만 바뀜, 원래 정답이 개정판에 없음, 정답 모호하면 버림 — `tests/test_eval_gen.py`
- [ ] T016 [US2] 개정판(run 단위 값 바꾸기, 표 포함) · 방해 문서 docx — `packages/da_app/da_app/eval/gen/variants.py`
- [ ] T017 [US2] 정답 불변 재검사 — `packages/da_app/da_app/eval/gen/verify.py`
- [ ] T018 [US2] 개정 · 방해 문항 만들기와 저장 — `packages/da_app/da_app/eval/gen/questions.py`, `packages/da_app/da_app/eval/gen/store.py`

## Phase 5: User Story 3 — 답 없음 문항 (P2)

- [ ] T019 [P] [US3] 시험 먼저: 비율 정확(SC-002) · 답이 실제로 있으면 다시 만듦(최대 3번) — `tests/test_eval_gen.py`
- [ ] T020 [US3] 답 없음 문항 만들기 · 확인 — `packages/da_app/da_app/eval/gen/questions.py`, `packages/da_app/da_app/eval/gen/verify.py`
- [ ] T021 [US3] 실측: 사람 확인 정답률(SC-001) · 개정/방해 정답률 기록(SC-006) — `specs/DA-042-eval-question-gen/평가문항생성_평가보고서_20270xxx.md`

## Phase 6: User Story 4 — HWPX 공문 (P3, 2단계)

- [ ] T022 [P] [US4] 시험 먼저: hwpx 개정판이 한글 뷰어 형식으로 열림(파서로 다시 읽기) — `tests/test_eval_gen.py`
- [ ] T023 [US4] `--format hwpx` — DA-009 만들기 재사용 — `packages/da_app/da_app/eval/gen/variants.py`

## Phase 7: Polish

- [ ] T024 [P] 사용 설명서(고객 동의 · 보관 위치 안내 포함) — `specs/DA-042-eval-question-gen/평가문항생성_사용설명서_20270xxx.md`
- [ ] T025 [P] 카드 확인 — `specs/wiki/DA-042-eval-question-gen.md`
- [ ] T026 spec.md 머리말 상태 갱신 — `specs/DA-042-eval-question-gen/spec.md`

## 의존 관계

- T001~T003 → T004~T007 → US1 → US2 · US3(서로 병렬 가능) → US4(2단계).
- T013 은 T012 뒤. T014 는 T013 · T003 뒤. T021 은 US2 · US3 뒤.
- 재열람 칸은 DA-040 이 있으면 함께 나온다(없어도 동작).

## 합계

- 작업 26개 (MVP 14개).
