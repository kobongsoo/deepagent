# Tasks: DA-015 저장 전 보안 등급 검사 (moai_decide 연계)

- **Spec**: [spec.md](spec.md) · **Plan**: [plan.md](plan.md)
- **기준 커밋**: deepagent `9b6796d` · moai_decide `c66c19b` · **백로그 ID**: DP-013 · **작성일**: 2026-12-23
- **MVP**: Phase 1~3(US1) — 터미널 승인 카드에 예상 등급 · 실패해도 흐름 유지. 1단계 공수 3MD(검토 반영, 원안 6MD).
- **선행**: moai_decide 서버(MD-014 `/classify/text`)가 사내에서 닿을 것. DA-008(기록) · DA-010(웹) 은 이미 구현됨.
- **의존**: Phase 2 → Phase 3(US1) → Phase 4(US2) · Phase 5(US3)는 Phase 3 뒤 병렬 가능 → Phase 6.
- **표기**: `[P]` 병렬 가능(다른 파일), `[USn]` 사용자 스토리. 시험을 구현보다 먼저 쓰고 실패를 확인한 뒤 구현한다.

> 2026-12-23 모두 끝. 시험 위치 등 계획과 달라진 것은 plan.md 끝 절.

## Phase 1: Setup
- [x] T001 moai_decide 실서버에서 1,500자 조각 1 · 4개 차례 호출 시간, 캐시 적중, BUSY 확인 → plan Phase 0-3 에 적음 — specs/DA-015-save-grade-check/plan.md
- [x] T002 [P] approver 를 부르는 곳 · 가짜 approver 전부 찾기(`grep -rn "approver" packages tests`) → plan Phase 0-1 에 목록 — specs/DA-015-save-grade-check/plan.md
- [x] T003 [P] `[guard.classify]` 절 예시(기본 꺼짐, `[bong][2026-12-xx] DA-015`) — config/config.toml
- [x] T004 [P] `[guard.classify]` 기본값 · `on_higher` 는 warn 만 허용 — packages/da_app/da_app/config.py

## Phase 2: Foundational
- [x] T005 시험 먼저: `GradeNote` · `ToolSpec.review_arg` 기본값 · `ToolCallRecord.grade` 빈 값이면 기록 줄이 지금과 같음(FR-008) — tests/test_agent.py
- [x] T006 `GradeNote`, `ToolSpec.review_arg`, `ToolCallRecord.grade · grade_confidence · grade_checked_chars` — packages/da_core/da_core/contracts.py
- [x] T007 [P] `GradeChecker` 포트 — packages/da_core/da_core/ports.py
- [x] T008 `note_approved(..., grade=None)` · `take_approval` 이 등급도 돌려줌 — packages/da_core/da_core/runscope.py
- [x] T009 시험 먼저: 어댑터 — 빈 글 skipped · 조각 나누기(문단 → 줄 → 고정) · 최고 등급(C>S>O) · max_chunks 넘으면 잘림 표시 · 연결 실패 · 401 · BUSY 503 · 시간 초과(가짜 5초) → unknown, 일부 성공이면 그 결과 · 사내 주소 아니면 만들지 않음 (httpx.MockTransport) — tests/test_grade_check.py
- [x] T010 `MoaiGradeChecker` — packages/da_adapters/da_adapters/moai_grade.py

## Phase 3: US1 — 터미널 승인 카드에 예상 등급 (P1) 🎯 MVP
- [x] T011 [US1] 시험 먼저: `_decide` 가 review_arg 있는 도구에만 검사하고 approver 에 `note` 를 넘김, note 를 못 받는 옛 approver 도 동작, grade_checker 없음 · 꺼짐이면 호출 0(FR-001 · 004 · 008) — tests/test_agent.py
- [x] T012 [US1] `DocAgent(grade_checker=None)` · `_decide` 에서 검사 → approver(…, note=) — packages/da_agent/da_agent/agent.py
- [x] T013 [P] [US1] `review_arg="content"` — packages/da_tool_document/da_tool_document/create_block.py
- [x] T014 [P] [US1] `review_arg="content"` — packages/da_tool_mpower/da_tool_mpower/save_block.py
- [x] T015 [US1] `[guard.classify]` 읽어 어댑터 만들고 make_agent 에 넣기(사내 주소 검사, env: 키) — packages/da_app/da_app/app.py
- [x] T016 [US1] 시험 먼저: 카드 등급 줄 · 잘림 표시 · 확인 못 함 줄 — tests/test_cli.py
- [x] T017 [US1] `_ask_approval(..., note=None)` 등급 줄 — packages/da_app/da_app/cli.py
- [x] T018 [US1] doctor 한 줄(꺼짐 · 응답 시간 · 키 · 사내 주소, FR-009) — packages/da_app/da_app/doctor.py
- [x] T019 [US1] 실기: quickstart 1~5 (실서버 · 서버 끔) — specs/DA-015-save-grade-check/plan.md

## Phase 4: US2 — 웹 카드 · 실행 기록 (P2)
- [x] T020 [US2] 시험 먼저: 허락 · 거절 모두 기록에 grade, save_text=false 면 근거 낱말 없음(FR-006) — tests/test_history.py
- [x] T021 [US2] 거절 기록에 등급, guard 가 take_approval 등급을 ToolCallRecord 에 — packages/da_agent/da_agent/agent.py · packages/da_agent/da_agent/guard.py
- [x] T022 [P] [US2] save_text=false 면 grade 근거 낱말 지움 — packages/da_adapters/da_adapters/recorder.py
- [x] T023 [P] [US2] history 호출 줄에 '등급 S(0.82)' — packages/da_app/da_app/history.py
- [x] T024 [US2] 시험 먼저: 웹 approval 이벤트에 grade — tests/test_web.py
- [x] T025 [US2] `WebHub.approve(..., note=None)` → data["grade"] — packages/da_app/da_app/web/session.py
- [x] T026 [P] [US2] 등급 배지 · 확인 못 함 점선 — packages/da_app/da_app/web/static/app.js · app.css

## Phase 5: US3 — C 경고 (P3)
- [x] T027 [US3] 시험 먼저: warn_grades 에 들면 경고 줄 · 웹 허락 버튼 강조 해제, 막지는 않음, on_higher=deny 는 doctor 안내 후 warn — tests/test_cli.py · tests/test_web.py
- [x] T028 [US3] `GradeNote.warn` 채우기 · 터미널 경고 줄 · 웹 강조 — packages/da_adapters/da_adapters/moai_grade.py · packages/da_app/da_app/cli.py · packages/da_app/da_app/web/static/app.js

## Phase 6: Polish
- [x] T029 측정 스크립트: SC-001(20회) · SC-002(지연) · SC-003(끔 · 키 틀림 · 느림 각 5회) · SC-004(save_text=false 30회 grep) · SC-006(표본 21건 직접 호출과 비교) — tests/eval/measure_grade_check.py
- [x] T030 전체 시험 회귀(SC-005) — tests/
- [x] T031 평가 보고서(측정 · 한계 · 2단계: deny · 폴더 등급 · DP-011 잠금 · MD-029 MCP) — report/저장전등급검사_평가보고서_YYYYMMDD.md
- [x] T032 [P] 사용설명서 절 "저장 전 등급 검사" — report/CLI_사용설명서_20261219.md
- [x] T033 spec.md 머리말 상태 갱신, 카드의 주요 이름 확인 — specs/DA-015-save-grade-check/spec.md · specs/wiki/DA-015-save-grade-check.md
