# Tasks: DA-023 쓰기 도구 인자 출처 표시

- **Spec**: [spec.md](spec.md) · **Plan**: [plan.md](plan.md) · **작성일**: 2026-12-24 · **기준 커밋**: deepagent `4c296d3` · **백로그 ID**: DP-016
- **표기**: `[P]` 병렬 가능, `[USn]` 사용자 스토리. 시험을 구현보다 먼저 쓴다.
- **MVP**: Phase 1 ~ 4 (US1 + US2). 두 저장 도구에 모두 경고가 보이는 데까지.
- **의존**: Phase 2 → 모든 스토리. US1 과 US2 는 병렬 가능(고치는 파일이 다름). US3 은 둘 뒤. 거부를 넣는 2단계는 DA-021 측정 뒤.

## Phase 1: Setup
- [ ] T001 대화 요약 뒤 도구 결과가 남는지 · 기존 저장 문항의 이름이 도구 결과에 있는 비율 확인, plan Phase 0 에 적기 — specs/DA-023-write-arg-provenance/plan.md
- [ ] T002 [P] `[guard.provenance]` 절 — config/config.toml

## Phase 2: Foundational
- [ ] T003 시험 먼저: 네 가지 출처, 확장자 · 빈칸 · 풀어쓴 한글, 폴더 조각, 짧은 이름, 기본 폴더 — tests/test_provenance.py
- [ ] T004 `ToolSpec.guarded_args` · `ProvenanceNote` · `ToolCallRecord.provenance` — packages/da_core/da_core/contracts.py
- [ ] T005 `check_args` — packages/da_agent/da_agent/provenance.py
- [ ] T006 [P] 화면 글 `provenance_lines` · `is_provenance_line` — packages/da_core/da_core/provenance.py

## Phase 3: User Story 1 — 승인 카드 경고 (P1) 🎯 MVP
- [ ] T007 [US1] 시험 먼저: 문서 글에서 온 이름이면 승인 함수가 경고를 받음, 요약 글은 사용자 말이 아님, 하위 에이전트 결과는 문서 글 — tests/test_provenance.py
- [ ] T008 [US1] 보호할 칸 알리기 — packages/da_tool_document/da_tool_document/create_block.py
- [ ] T009 [US1] 승인 판정 때 검사하고 승인 함수에 넘기기 — packages/da_agent/da_agent/agent.py
- [ ] T010 [US1] 터미널 카드 — packages/da_app/da_app/cli.py · tests/test_cli.py
- [ ] T011 [US1] 웹 카드 — packages/da_app/da_app/web/session.py · packages/da_app/da_app/web/static/app.js · tests/test_web.py

## Phase 4: User Story 2 — 문서중앙화 저장 (P1) 🎯 MVP
- [ ] T012 [US2] 시험 먼저: 저장 요청보다 경고가 먼저, 기본 폴더는 경고 없음, `--quiet` 에서도 보임 — tests/test_mpower_save.py
- [ ] T013 [US2] 보호할 칸 알리기 — packages/da_tool_mpower/da_tool_mpower/save_block.py
- [ ] T014 [US2] 도구가 돌기 직전 검사 · 알림 — packages/da_agent/da_agent/guard.py

## Phase 5: User Story 3 — 기록 (P2)
- [ ] T015 [US3] 시험 먼저: 허락 · 거절 두 경우의 칸, 값이 없음, 검사하지 않은 호출은 칸 없음 — tests/test_history.py
- [ ] T016 [US3] 승인 때 본 출처를 기록으로 옮기기 — packages/da_core/da_core/runscope.py · packages/da_agent/da_agent/agent.py · packages/da_agent/da_agent/guard.py
- [ ] T017 [US3] 이력 화면 — packages/da_app/da_app/history.py

## Phase 6: Polish
- [ ] T018 [P] 끈 설정 · 모르는 `on_tainted` 값 시험 — tests/test_provenance.py · packages/da_app/da_app/app.py
- [ ] T019 측정: 위장 저장 10 · 기존 저장 26 (SC-001 ~ 003) — tests/eval/measure_provenance.py · report/인자출처표시_평가보고서_YYYYMMDD.md
- [ ] T020 [P] 사용설명서 절 · spec.md 상태 · 2단계(거부) 필요 여부 — specs/DA-023-write-arg-provenance/spec.md
- [ ] T021 전체 시험 회귀 — tests/
