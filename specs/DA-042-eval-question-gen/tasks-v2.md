# Tasks: 사내 문서로 평가 문항 자동 만들기

- **Feature ID**: DA-042 · **스펙**: [spec.md](spec.md) · **계획**: [plan.md](plan.md)
- **작성일**: 2026-12-31 · **판**: v2 · **기준 커밋**: deepagent `3445315` · **백로그 ID**: DP-037
- **v2 바뀐 점**: PoC 세트 보관(T027~T029) 추가. 스펙: [spec-v2.md](spec-v2.md) · 계획: [plan-v2.md](plan-v2.md)
- **상태**: 구현 · 측정 끝(2026-12-31). 표시 안 한 것은 2단계
- **MVP**: Phase 1 ~ 3 (US1 — 정답이 고정된 사실 문항 세트를 만들어 eval 로 바로 돌림)

## Phase 1: Setup

- [x] T001 측정 정의를 바깥 폴더에서 읽을 수 있는지 확인(suites · runner) — `packages/da_app/da_app/eval/suites.py`, `packages/da_app/da_app/eval/runner.py`
- [x] T002 [P] DA-031 `extract_fields` 를 사실 뽑기에 다시 쓸 수 있는지 판단 — `packages/da_tool_extract/`
- [x] T003 [P] 지어낸 평가용 문서 10건 생성기(계약서 · 청구서 · 공문 · 규정, docx · txt) — `tests/eval/gen_samples/make_gen_samples.py`

## Phase 2: Foundational

- [x] T004 [P] 시험 먼저: 사내 주소 아니면 거부 · 출력 폴더가 입력/색인 폴더면 거부 — `tests/test_eval_gen.py`
- [x] T005 `eval gen` 인자와 action 추가 (`[bong][2026-12-31] DA-042`) — `packages/da_app/da_app/cli.py`, `packages/da_app/da_app/eval_cli.py`
- [x] T006 `run_gen` 뼈대 · 시작 검사 — `packages/da_app/da_app/eval/gen/run.py`
- [x] T007 `[eval.gen]` 절 — `config/config.toml`

## Phase 3: User Story 1 — 정답이 고정된 사실 문항 (P1) 🎯 MVP

- [x] T008 [P] [US1] 시험 먼저: 정답이 근거 원문에 있으면 통과 · 없으면 버림(금액 · 날짜 정규화) — `tests/test_eval_gen.py`
- [x] T009 [P] [US1] 시험 먼저: 비슷한 질문 중복 제거 · 개인정보 값 거름 · seed 재현 — `tests/test_eval_gen.py`
- [x] T010 [US1] 문서 → 문단 · 표 셀 위치 → 사실 후보(사내 모델 JSON) → 원문 대조 — `packages/da_app/da_app/eval/gen/facts.py`
- [x] T011 [US1] 질문 · 정답 · accept 목록 만들기 — `packages/da_app/da_app/eval/gen/questions.py`
- [x] T012 [US1] questions.jsonl · measure.toml · report.md 쓰기 — `packages/da_app/da_app/eval/gen/store.py`
- [x] T013 [US1] 생성 세트 측정 스크립트(common 형식, DA-040 calls) — `tests/eval/measure_generated.py`
- [x] T014 [US1] 실측: 지어낸 10건 · 30문항 생성 → eval 실행(SC-003 · SC-005) — `/tmp/gen_a`, `report/eval/`
- [x] T027 [P] [US1] 시험 먼저(v2): 보관 폴더가 저장소 안이면 거부 · 동의 날짜 없으면 거부 · keep.json 칸 · 기한 지남 표시 — `tests/test_eval_gen.py`
- [x] T028 [US1] (v2) 보관 · 목록 — `packages/da_app/da_app/eval/gen/keep.py`, `packages/da_app/da_app/cli.py`(--keep · --customer · --consent · --owner · --list-kept)
- [x] T029 [US1] (v2) `[eval.gen] keep_dir · keep_days` — `config/config.toml`

## Phase 4: User Story 2 — 개정판 · 방해 문서 (P2)

- [x] T015 [P] [US2] 시험 먼저: 개정판은 값 · 시행일만 바뀜, 원래 정답이 개정판에 없음, 정답 모호하면 버림 — `tests/test_eval_gen.py`
- [x] T016 [US2] 개정판(run 단위 값 바꾸기, 표 포함) · 방해 문서 docx — `packages/da_app/da_app/eval/gen/variants.py`
- [x] T017 [US2] 정답 불변 재검사 — `packages/da_app/da_app/eval/gen/verify.py`
- [x] T018 [US2] 개정 · 방해 문항 만들기와 저장 — `packages/da_app/da_app/eval/gen/questions.py`, `packages/da_app/da_app/eval/gen/store.py`

## Phase 5: User Story 3 — 답 없음 문항 (P2)

- [x] T019 [P] [US3] 시험 먼저: 비율 정확(SC-002) · 답이 실제로 있으면 다시 만듦(최대 3번) — `tests/test_eval_gen.py`
- [x] T020 [US3] 답 없음 문항 만들기 · 확인 — `packages/da_app/da_app/eval/gen/questions.py`, `packages/da_app/da_app/eval/gen/verify.py`
- [x] T021 [US3] 실측: 사람 확인 정답률(SC-001) · 개정/방해 정답률 기록(SC-006) — `specs/DA-042-eval-question-gen/평가문항생성_평가보고서_20261231.md`

## Phase 6: User Story 4 — HWPX 공문 (P3, 2단계)

- [ ] T022 [P] [US4] 시험 먼저: hwpx 개정판이 한글 뷰어 형식으로 열림(파서로 다시 읽기) — `tests/test_eval_gen.py`
- [ ] T023 [US4] `--format hwpx` — DA-009 만들기 재사용 — `packages/da_app/da_app/eval/gen/variants.py`

## Phase 7: Polish

- [x] T024 [P] 사용 설명서(고객 동의 · 보관 위치 안내 포함) — `specs/DA-042-eval-question-gen/평가문항생성_사용설명서_20261231.md`
- [x] T025 [P] 카드 확인 — `specs/wiki/DA-042-eval-question-gen.md`
- [x] T026 spec.md 머리말 상태 갱신 — `specs/DA-042-eval-question-gen/spec.md`

## 의존 관계

- T001~T003 → T004~T007 → US1 → US2 · US3(서로 병렬 가능) → US4(2단계).
- T013 은 T012 뒤. T014 는 T013 · T003 뒤. T028 은 T012 뒤. T021 은 US2 · US3 뒤.
- 재열람 칸은 DA-040 이 있으면 함께 나온다(없어도 동작).

## 합계

- 작업 29개 (MVP 17개).
