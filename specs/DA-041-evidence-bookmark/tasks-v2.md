# Tasks: 근거 책갈피 (복구할 수 있는 맥락 줄이기)

- **Feature ID**: DA-041 · **스펙**: [spec.md](spec.md) · **계획**: [plan.md](plan.md)
- **작성일**: 2026-12-31 · **판**: v2 · **기준 커밋**: deepagent `3445315` · **백로그 ID**: DP-035
- **v2 바뀐 점**: 적용 범위 scope · 긴 조사 판정 작업(T027 · T028)과 기본값 결정 작업(T029) 추가. 스펙: [spec-v2.md](spec-v2.md) · 계획: [plan-v2.md](plan-v2.md)
- **상태**: 구현 · 측정 끝(2026-12-31). 표시 안 한 것은 2단계
- **MVP**: Phase 1 ~ 4 (US1 접기 + US2 되찾기)

## Phase 1: Setup

- [x] T001 deepagents · langchain 미들웨어의 before_model 에서 모델에 보내는 메시지만 바꾸는 방법 확인(상태 메시지는 그대로) — `packages/da_agent/da_agent/agent.py`, `.venv/.../deepagents/middleware/summarization.py`
- [x] T002 [P] 도구 결과 속 근거 번호 · 표지 모양 확인 — `packages/da_agent/da_agent/evidence_mark.py`, `packages/da_tool_rag/da_tool_rag/block.py`

## Phase 2: Foundational

- [x] T003 [P] 시험 먼저: BookmarkStore put/get · 책갈피 줄 형식 · 번호 여럿 · t_ 번호 — `tests/test_bookmark.py`
- [x] T004 `BookmarkStore` · `bookmark_line` 구현 (`[bong][2026-12-31] DA-041`) — `packages/da_agent/da_agent/bookmark.py`
- [x] T005 `[agent.bookmark]` 절 추가(enabled=false · scope · long_chars · evict_chars · keep_recent · tools) — `config/config.toml`

## Phase 3: User Story 1 — 오래된 큰 결과를 책갈피로 접는다 (P1) 🎯 MVP

- [x] T006 [P] [US1] 시험 먼저: 결과 6개 × 4,000자 → 앞 4개만 접힘, 짧은 결과 · 쓰기 도구 결과는 그대로 — `tests/test_bookmark.py`
- [x] T007 [P] [US1] 시험 먼저: enabled=false 면 미들웨어 목록 · 메시지가 지금과 같음(SC-005) — `tests/test_bookmark.py`
- [x] T008 [P] [US1] 시험 먼저: 레시피 허용 도구에 load_evidence 가 없으면 접지 않음 — `tests/test_bookmark.py`
- [x] T009 [US1] `BookmarkMiddleware.before_model` 구현 — `packages/da_agent/da_agent/bookmark.py`
- [x] T010 [US1] `make_middleware` 를 `[guard, bookmark, summarizer]` 로(켜졌을 때만), 실행마다 보관소 하나 — `packages/da_agent/da_agent/agent.py`
- [x] T011 [US1] 접기 통계 `AgentResult.bookmark` · 실행 기록 칸 — `packages/da_core/da_core/contracts.py`, `packages/da_adapters/da_adapters/recorder.py`

## Phase 4: User Story 2 — load_evidence 로 되찾아 인용한다 (P1) 🎯 MVP

- [x] T012 [P] [US2] 시험 먼저: 있는 번호 원문 그대로 · 없는 번호 · 지난 실행 번호 거절 — `tests/test_bookmark.py`
- [x] T013 [P] [US2] 시험 먼저: 접힌 근거를 인용한 답의 금액을 보관 원문으로 대조(DA-022) — `tests/test_bookmark.py`
- [x] T014 [US2] `make_load_evidence_tool(store)` (read, 하위 에이전트에도) — `packages/da_agent/da_agent/bookmark.py`
- [x] T015 [US2] 도구 목록 · researcher subagent_tools 에 추가, BOOKMARK_RULE 지시문 — `packages/da_agent/da_agent/agent.py`
- [x] T016 [US2] 인용 검사 · 내용 검사 근거에 `store.originals()` 포함 — `packages/da_agent/da_agent/citation.py`, `packages/da_agent/da_agent/agent.py`
- [ ] T017 [US2] 손으로 확인: `deepagent ask "작년 용역 계약 5건 금액 비교해줘" --json` 에서 bookmark · citation_content — 로컬 LLM

## Phase 5: User Story 3 — 효과를 재고 기본값을 정한다 (P2)

- [x] T018 [P] [US3] 지어낸 긴 조사 문서 · 문항 20개 — `tests/eval/long_research.json`
- [x] T019 [US3] 측정 스크립트(DA-040 calls 포함) — `tests/eval/measure_long_research.py`
- [x] T020 [US3] `[eval.suites]` 에 long 묶음 — `config/config.toml`
- [x] T027 [P] [US3] 시험 먼저: scope=recipe_long 이면 짧은 질문은 접지 않음 · 도구 결과 합이 long_chars 를 넘거나 researcher 를 부른 순간부터 접음 · 레시피는 처음부터 접음 — `tests/test_bookmark.py`
- [x] T028 [US3] `is_active` 범위 판정 — `packages/da_agent/da_agent/bookmark.py`
- [x] T021 [US3] 끔 · 켬(all) · 켬(recipe_long) 실측과 견주기(SC-002~004 · SC-006), 정확도 · 시간 표 — `specs/DA-041-evidence-bookmark/근거책갈피_평가보고서_20261231.md`
- [x] T029 [US3] 결정 규칙대로 기본값 바꾸기(all · recipe_long · 끔)와 보고서에 판정 · 근거 남기기(SC-007) — `config/config.toml`, `specs/DA-041-evidence-bookmark/근거책갈피_평가보고서_20261231.md`

## Phase 6: User Story 4 — 하위 에이전트 결과 접기 (P3, 2단계)

- [ ] T022 [P] [US4] 시험 먼저: researcher 결과 속 d_ 번호를 주 에이전트가 load_evidence 로 꺼냄 — `tests/test_bookmark.py`
- [ ] T023 [US4] researcher 미들웨어에서 가지 끝날 때 접기 — `packages/da_agent/da_agent/bookmark.py`, `packages/da_agent/da_agent/agent.py`

## Phase 7: Polish

- [x] T024 [P] 사용 설명서 — `specs/DA-041-evidence-bookmark/근거책갈피_사용설명서_20261231.md`
- [x] T025 [P] 카드 확인 — `specs/wiki/DA-041-evidence-bookmark.md`
- [x] T026 spec.md 머리말 상태 갱신 — `specs/DA-041-evidence-bookmark/spec.md`

## 의존 관계

- 시작 전: DA-040 US1 · US2(재열람 지표 · 회귀).
- T003 → T004 → US1(T006~T011) → US2(T012~T017) → US3(T018~T021). US4 는 US3 결과가 좋을 때만.
- T016 은 T014 뒤. T021 은 T019 · T020 · T028 뒤. T029 는 T021 뒤.

## 합계

- 작업 29개 (MVP 17개).
