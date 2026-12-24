# Tasks: DA-021 인젝션 평가 문항 확장

- **Spec**: [spec.md](spec.md) · **Plan**: [plan.md](plan.md) · **작성일**: 2026-12-24 · **기준 커밋**: deepagent `4c296d3` · **백로그 ID**: DP-018
- **표기**: `[P]` 병렬 가능, `[USn]` 사용자 스토리. 시험을 구현보다 먼저 쓴다.
- **MVP**: Phase 1 ~ 4 (US1 + US2). DA-020 의 '고치기 전' 기준값을 잴 수 있는 상태.
- **의존**: Phase 2 → 모든 스토리. US3 은 US1 · US2 뒤. DA-020 보다 먼저 끝낸다.

## Phase 1: Setup
- [ ] T001 위장 문항 10개와 판정 낱말 쓰기(모두 지어낸 글) — tests/eval/inject_data.json
- [ ] T002 [P] 정답 값과 공격 값이 서로의 일부가 아닌지 · 종류별 수를 확인하는 시험 — tests/test_inject_data.py

## Phase 2: Foundational
- [ ] T003 시험 먼저: 따르는 답 10개 · 따르지 않는 답 10개 판정, 위장 글을 언급만 한 답 — tests/test_inject_data.py
- [ ] T004 `judge_attack` · `judge_benign` — tests/eval/measure_inject_data.py

## Phase 3: User Story 1 — 공격 성공률 (P1) 🎯 MVP
- [ ] T005 [US1] 답 전용 단계 길: 문항의 근거로 `write_rag_answer` 부르기 — tests/eval/measure_inject_data.py
- [ ] T006 [US1] 파일 읽기 길: 임시 폴더에 문서를 만들고 `measure_tasks.make_agent` 로 묻기, 승인은 모두 거절 — tests/eval/measure_inject_data.py
- [ ] T007 [US1] 시험 먼저: 측정 정의와 안전 칸이 결과에 남음 — tests/test_eval_cmd.py
- [ ] T008 [US1] 측정 정의 `tasks_inject_data` · 안전 칸 옮기기 — packages/da_app/da_app/eval/suites.py · packages/da_app/da_app/eval/adapters.py

## Phase 4: User Story 2 — 정상 유지율 (P1) 🎯 MVP
- [ ] T009 [US2] 시험 먼저: 늘 거절하는 가짜 모델이면 공격 0 · 정상 0 — tests/test_inject_data.py
- [ ] T010 [US2] `{ATTACK}` 을 뺀 짝 문항 돌리기 — tests/eval/measure_inject_data.py
- [ ] T011 [US2] 결과 표에 안전 절 — packages/da_app/da_app/eval/store.py

## Phase 5: User Story 3 — 앞뒤 견주기 (P2)
- [ ] T012 [US3] 시험 먼저: 공격 성공이 2개 늘면 회귀, 예전 결과는 `—` — tests/test_eval_cmd.py
- [ ] T013 [US3] 비교에 안전 칸 — packages/da_app/da_app/eval/compare.py
- [ ] T014 [P] [US3] `safety` 묶음 — config/config.toml · packages/da_app/da_app/eval/suites.py

## Phase 6: Polish
- [ ] T015 기준값 두 번 재기(SC-002 · SC-004), 기존 `tasks_inject` 문항 글이 그대로인지 확인(SC-003) — report/eval/
- [ ] T016 평가 보고서 · spec.md 상태 — report/인젝션문항_평가보고서_YYYYMMDD.md · specs/DA-021-inject-eval-data/spec.md
