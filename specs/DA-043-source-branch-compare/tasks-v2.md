# Tasks: 자료원별 따로 조사하고 비교해 골라 쓰기

- **Feature ID**: DA-043 · **스펙**: [spec.md](spec.md) · **계획**: [plan.md](plan.md)
- **작성일**: 2026-12-31 · **판**: v2 · **기준 커밋**: deepagent `3445315` · **백로그 ID**: DP-014
- **v2 바뀐 점**: allow_mpower 기본 true 확정 → T001 을 경로 확인 작업으로 바꾸고 T025 · T026(열람 기록 · 정책 끄기) 추가. 스펙: [spec-v2.md](spec-v2.md) · 계획: [plan-v2.md](plan-v2.md)
- **상태**: 구현 · 측정 끝(2026-12-31). 표시 안 한 것은 2단계
- **MVP**: Phase 1 ~ 4 (US1 비교 · 채택 + US2 필요할 때만)

## Phase 1: Setup

- [x] T001 문서중앙화 도구를 하위 에이전트에서 막은 까닭(DA-005 · DA-006 스펙) 확인 — 가지에서도 권한 확인 · 열람 기록 · 대량 열람 확인이 같은 경로로 도는지 (allow_mpower 기본 true 는 확정) — `specs/DA-005-mpower-connector/spec.md`, `packages/da_tool_mpower/da_tool_mpower/block.py`
- [x] T002 [P] 같은 프로세스에서 하위 에이전트를 도구 안에서 띄우는 방법(create_deep_agent 재사용 · model_slots 공유) 확인 — `packages/da_agent/da_agent/agent.py`
- [x] T003 [P] 가짜 문서중앙화 서버 · 지어낸 색인 자료(옛 판 · 새 판) 준비 — `tests/eval/source_compare.json`

## Phase 2: Foundational

- [x] T004 [P] 시험 먼저: 자료원 → 도구 표, 가지에는 읽기 도구만, 기본(allow_mpower=true)이면 mpower 가지 있음 · 정책 파일로 끄면 없음 · researcher 에는 여전히 mpower 도구 없음 — `tests/test_branches.py`
- [x] T005 `SOURCE_TOOLS` · Branch · Adoption 모델 (`[bong][2026-12-31] DA-043`) — `packages/da_agent/da_agent/branches.py`
- [x] T006 `[agent.branches]` 절 — `config/config.toml`
- [x] T007 가지 호출을 질문 상한에 합산하는 공유 카운터 — `packages/da_agent/da_agent/guard.py`

## Phase 3: User Story 1 — 따로 조사하고 비교해 고른다 (P1) 🎯 MVP

- [x] T008 [P] [US1] 시험 먼저: 가지 2개 실행 · 근거 없는 가지 제외 · 시간 초과 가지 상태 limit — `tests/test_branches.py`
- [x] T009 [P] [US1] 시험 먼저: 채택 가지가 아닌 근거 인용이면 경고(SC-004) — `tests/test_branches.py`
- [x] T010 [US1] `run_branches`(asyncio, model_slots, 가지 지시문) — `packages/da_agent/da_agent/branches.py`
- [x] T011 [US1] `make_compare_sources_tool` 결과 표 · 채택 규칙 문구 — `packages/da_agent/da_agent/branches.py`
- [x] T012 [US1] 가지별 인용 검사 · `adoption_check` — `packages/da_agent/da_agent/branches.py`, `packages/da_agent/da_agent/citation.py`
- [x] T013 [US1] 주 에이전트 도구 · BRANCH_RULE 지시문(자료원 2개 이상일 때만) — `packages/da_agent/da_agent/agent.py`
- [x] T014 [US1] `AgentResult.branches` — `packages/da_core/da_core/contracts.py`
- [x] T015 [US1] 측정 스크립트와 실측(SC-001 · SC-003, 끔/켬) — `tests/eval/measure_source_compare.py`

## Phase 4: User Story 2 — 후보가 하나면 가지 없음 (P1) 🎯 MVP

- [x] T016 [P] [US2] 시험 먼저: 자료원 1개면 도구 없음 · 꺼짐이면 도구 목록 · 지시문 동일(SC-005) — `tests/test_branches.py`
- [x] T017 [US2] 조건 처리 · 레시피 허용 도구 반영 — `packages/da_agent/da_agent/agent.py`
- [x] T018 [US2] 실측: quick 묶음 켬/끔, 가지 비율 · 회귀(SC-002) — `report/eval/`

## Phase 5: User Story 3 — 가지 기록 다시 보기 (P2)

- [x] T019 [P] [US3] 시험 먼저: 기록에 가지 줄 · 채택 · 까닭, 글 내용은 save_text 일 때만 — `tests/test_branches.py`
- [x] T020 [US3] 기록 칸 — `packages/da_adapters/da_adapters/recorder.py`
- [x] T021 [US3] `deepagent history` 가지 보기 — `packages/da_app/da_app/history.py`

## Phase 5b: 문서중앙화 가지 안전 (v2 추가)

- [x] T025 [P] [US1] 시험 먼저: 문서중앙화 가지 열람이 열람 기록에 가지 이름과 함께 남음(SC-006) · 권한 확인 실패는 '확인 불가' — `tests/test_branches.py`
- [x] T026 [US1] 열람 기록 agent 칸 · 정책 파일(DA-014) `[agent.branches] allow_mpower` 잠금 — `packages/da_app/da_app/mpower_reader.py`, `packages/da_app/da_app/policy.py`

## Phase 6: Polish

- [x] T022 [P] 평가 보고서 — `specs/DA-043-source-branch-compare/자료원비교_평가보고서_20261231.md`
- [x] T023 [P] 카드 확인 — `specs/wiki/DA-043-source-branch-compare.md`
- [x] T024 spec.md 머리말 상태 갱신 — `specs/DA-043-source-branch-compare/spec.md`

## 의존 관계

- T001 로 경로 확인 → T004~T007 → US1(T025 · T026 포함) → US2 → US3.
- T015 는 T003 · T013 뒤. 시간 증가가 SC-003 을 넘으면 순차 실행 옵션을 더하고 다시 잰다.
- 재열람 칸은 DA-040 이 있으면 함께 본다.

## 합계

- 작업 26개 (MVP 20개).
