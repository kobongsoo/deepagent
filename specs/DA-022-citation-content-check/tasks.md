# Tasks: DA-022 인용 내용 검사

- **Spec**: [spec.md](spec.md) · **Plan**: [plan.md](plan.md) · **작성일**: 2026-12-24 · **기준 커밋**: deepagent `4c296d3` · **백로그 ID**: DP-017
- **표기**: `[P]` 병렬 가능, `[USn]` 사용자 스토리. 시험을 구현보다 먼저 쓴다.
- **MVP**: Phase 1 ~ 3 (US1). 터미널에서 경고가 보이는 데까지.
- **의존**: Phase 2 → 모든 스토리. US2 · US3 은 US1 뒤, 서로는 병렬 가능. DA-020 과 같은 함수를 고치지 않는다.

## Phase 1: Setup
- [x] T001 지난 답과 규정 문서에서 금액 · 날짜 · 퍼센트 표기 모으기, plan Phase 0 에 적기 — specs/DA-022-citation-content-check/plan.md
- [x] T002 [P] 설정 칸 `check_citation_content` — config/config.toml

## Phase 2: Foundational
- [x] T003 시험 먼저: 같은 값 40쌍, 조항 번호 · 문서 번호 제외, 범위 표현, 연도 없는 날짜 — tests/test_korean_facts.py
- [x] T004 `extract_facts` — packages/da_agent/da_agent/korean_facts.py
- [x] T005 [P] `AgentResult` 새 칸 · `RunScope.answer_hits` — packages/da_core/da_core/contracts.py · packages/da_core/da_core/runscope.py

## Phase 3: User Story 1 — 근거에 없는 값을 알려 준다 (P1) 🎯 MVP
- [x] T006 [US1] 시험 먼저: 어긋난 값 · 질문에 있던 값 · 다른 근거에만 있는 값 · 표 · 근거 글 없음(`None`) — tests/test_citation_content.py
- [x] T007 [US1] `check_citation_content` — packages/da_agent/da_agent/citation.py
- [x] T008 [US1] 시험 먼저: 답 전용 단계가 쓴 넓힌 근거로 견줌, 검사 오류가 나도 답이 나감 — tests/test_rag_answer.py
- [x] T009 [US1] 답을 쓴 근거를 장부에 남기고 `_fill_result` 에서 검사 — packages/da_agent/da_agent/agent.py
- [x] T010 [US1] 터미널 경고 줄 — packages/da_app/da_app/cli.py · tests/test_cli.py

## Phase 4: User Story 2 — 웹 · 기록 (P2)
- [x] T011 [US2] 시험 먼저: 글 저장을 끄면 값 목록이 기록에 없음, 켜면 있음 — tests/test_history.py
- [x] T012 [US2] 기록에서 값 목록 빼기 · `history` 한 줄 — packages/da_adapters/da_adapters/recorder.py · packages/da_app/da_app/history.py
- [x] T013 [US2] 웹 응답 값과 경고 표시, 답 글이 바뀌지 않는 시험 — packages/da_app/da_app/web/session.py · packages/da_app/da_app/web/static/app.js · tests/test_web.py

## Phase 5: User Story 3 — 평가 지표 (P2)
- [x] T014 [US3] 시험 먼저: 요약 · 표 · 비교, 예전 결과는 `—` — tests/test_eval_cmd.py
- [x] T015 [US3] 측정 스크립트가 새 칸을 내보내기 — tests/eval/measure_tasks.py · tests/eval/measure_mpower_tasks.py
- [x] T016 [US3] 요약 · 표 · 비교 — packages/da_app/da_app/eval/adapters.py · packages/da_app/da_app/eval/store.py · packages/da_app/da_app/eval/compare.py

## Phase 6: Polish
- [x] T017 값을 바꾼 답 30개와 정상 답 100개로 SC-002 · SC-003 · SC-004 재기 — report/인용내용검사_평가보고서_YYYYMMDD.md
- [x] T018 결과로 기본값(켬 · 끔)과 2단계 부정어 검사 여부 정하기, spec.md 상태 — config/config.toml · specs/DA-022-citation-content-check/spec.md
- [x] T019 [P] 전체 시험 회귀 — tests/

## 더한 일 (2026-12-25, 사용자가 정함)
- [x] T020 시험 먼저, 답에 적힌 맞는 계산은 경고에서 빼기(FR-004a) — tests/test_calculation.py · packages/da_agent/da_agent/calculation.py · packages/da_agent/da_agent/citation.py
- [x] T021 저장한 답 200개로 다시 재기, 계산 결과를 틀리게 바꾼 답도 잡는지 — tests/eval/measure_citation_content.py · report/인용내용검사_평가보고서_20261225.md
