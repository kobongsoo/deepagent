# Tasks: 자료원별 따로 조사하고 비교해 골라 쓰기

- **Feature ID**: DA-043 · **스펙**: [spec.md](spec.md) · **계획**: [plan.md](plan.md)
- **작성일**: 2026-12-31 · **기준 커밋**: deepagent `3445315` · **백로그 ID**: DP-014
- **상태**: 시작 전 (시작 조건: 동시 2 제약 안 효과 측정 — US1 실측에서 판단)
- **MVP**: Phase 1 ~ 4 (US1 비교 · 채택 + US2 필요할 때만)

## Phase 1: Setup

- [ ] T001 문서중앙화 도구를 하위 에이전트에서 막은 까닭(DA-005 · DA-006 스펙) 확인과 allow_mpower 기본값 결정 — `specs/DA-005-mpower-connector/spec.md`, `packages/da_tool_mpower/da_tool_mpower/block.py`
- [ ] T002 [P] 같은 프로세스에서 하위 에이전트를 도구 안에서 띄우는 방법(create_deep_agent 재사용 · model_slots 공유) 확인 — `packages/da_agent/da_agent/agent.py`
- [ ] T003 [P] 가짜 문서중앙화 서버 · 지어낸 색인 자료(옛 판 · 새 판) 준비 — `tests/eval/source_compare.json`

## Phase 2: Foundational

- [ ] T004 [P] 시험 먼저: 자료원 → 도구 표, 가지에는 읽기 도구만, allow_mpower=false 면 mpower 가지 없음 — `tests/test_branches.py`
- [ ] T005 `SOURCE_TOOLS` · Branch · Adoption 모델 (`[bong][2026-12-31] DA-043`) — `packages/da_agent/da_agent/branches.py`
- [ ] T006 `[agent.branches]` 절 — `config/config.toml`
- [ ] T007 가지 호출을 질문 상한에 합산하는 공유 카운터 — `packages/da_agent/da_agent/guard.py`

## Phase 3: User Story 1 — 따로 조사하고 비교해 고른다 (P1) 🎯 MVP

- [ ] T008 [P] [US1] 시험 먼저: 가지 2개 실행 · 근거 없는 가지 제외 · 시간 초과 가지 상태 limit — `tests/test_branches.py`
- [ ] T009 [P] [US1] 시험 먼저: 채택 가지가 아닌 근거 인용이면 경고(SC-004) — `tests/test_branches.py`
- [ ] T010 [US1] `run_branches`(asyncio, model_slots, 가지 지시문) — `packages/da_agent/da_agent/branches.py`
- [ ] T011 [US1] `make_compare_sources_tool` 결과 표 · 채택 규칙 문구 — `packages/da_agent/da_agent/branches.py`
- [ ] T012 [US1] 가지별 인용 검사 · `adoption_check` — `packages/da_agent/da_agent/branches.py`, `packages/da_agent/da_agent/citation.py`
- [ ] T013 [US1] 주 에이전트 도구 · BRANCH_RULE 지시문(자료원 2개 이상일 때만) — `packages/da_agent/da_agent/agent.py`
- [ ] T014 [US1] `AgentResult.branches` — `packages/da_core/da_core/contracts.py`
- [ ] T015 [US1] 측정 스크립트와 실측(SC-001 · SC-003, 끔/켬) — `tests/eval/measure_source_compare.py`

## Phase 4: User Story 2 — 후보가 하나면 가지 없음 (P1) 🎯 MVP

- [ ] T016 [P] [US2] 시험 먼저: 자료원 1개면 도구 없음 · 꺼짐이면 도구 목록 · 지시문 동일(SC-005) — `tests/test_branches.py`
- [ ] T017 [US2] 조건 처리 · 레시피 허용 도구 반영 — `packages/da_agent/da_agent/agent.py`
- [ ] T018 [US2] 실측: quick 묶음 켬/끔, 가지 비율 · 회귀(SC-002) — `report/eval/`

## Phase 5: User Story 3 — 가지 기록 다시 보기 (P2)

- [ ] T019 [P] [US3] 시험 먼저: 기록에 가지 줄 · 채택 · 까닭, 글 내용은 save_text 일 때만 — `tests/test_branches.py`
- [ ] T020 [US3] 기록 칸 — `packages/da_adapters/da_adapters/recorder.py`
- [ ] T021 [US3] `deepagent history` 가지 보기 — `packages/da_app/da_app/history.py`

## Phase 6: Polish

- [ ] T022 [P] 평가 보고서 — `specs/DA-043-source-branch-compare/자료원비교_평가보고서_20270xxx.md`
- [ ] T023 [P] 카드 확인 — `specs/wiki/DA-043-source-branch-compare.md`
- [ ] T024 spec.md 머리말 상태 갱신 — `specs/DA-043-source-branch-compare/spec.md`

## 의존 관계

- T001 이 allow_mpower 기본값을 정함(NEEDS CLARIFICATION 답 필요). T004~T007 → US1 → US2 → US3.
- T015 는 T003 · T013 뒤. 시간 증가가 SC-003 을 넘으면 순차 실행 옵션을 더하고 다시 잰다.
- 재열람 칸은 DA-040 이 있으면 함께 본다.

## 합계

- 작업 24개 (MVP 18개).
