# Tasks: DA-008 실행 이력(감사 로그) 조회

- **Spec**: [spec.md](spec.md) · **Plan**: [plan.md](plan.md)
- **기준 커밋**: deepagent `69cb15f` · **백로그 ID**: DP-003 · **작성일**: 2026-12-21
- **MVP**: Phase 1~3(US1) — 승인 결정 기록 + `history --run`. 이것만으로 "왜 저장 안 됐나"를 답할 수 있다.
- **표기**: `[P]` 병렬 가능(다른 파일), `[USn]` 사용자 스토리. 시험을 구현보다 먼저 쓰고 실패를 확인한다.
- **의존**: Phase 2 → 모든 US. US2 · US3 는 US1 뒤.
- **진행(2026-12-21)**: T023(선택) 뺀 전부 끝. 시험 528 통과(새 27), 안전장치 9곳 빼 보기 모두 실패, 실제 ask 3회(승인 · 사용자 거절 · 승인 불가) 구분 확인.

## Phase 1: Setup
- [x] T001 deepagents 0.7.44 에서 거절된 도구 호출이 guard 미들웨어(`awrap_tool_call`)를 지나는지 짧은 코드로 확인, 결과를 plan Phase 0-1 에 적음 — specs/DA-008-run-history/plan.md
- [x] T002 [P] (시험 안에서 만듦) 가짜 기록 만들기: 예전 판(schema 없음) 2일치, 새 판 1일치, 깨진 줄 1개, 열람 기록 1개 — tests/fixtures/logs_v0/ · tests/fixtures/logs_v1/

## Phase 2: Foundational
- [x] T003 시험 먼저: `ToolCallRecord.approval` 기본 `none`, `AgentResult` 직렬화에 `schema` 포함 — tests/test_history.py
- [x] T004 `ToolCallRecord.approval` 칸, `RUN_SCHEMA_VERSION = 1` — packages/da_core/da_core/contracts.py
- [x] T005 `RunScope.approvals`(열쇠 → 결정 목록) — packages/da_core/da_core/runscope.py
- [x] T006 `JsonlRecorder.write` 에 `schema` 칸, 새 파일은 0o600 으로 생성(FR-002 · FR-009) — packages/da_adapters/da_adapters/recorder.py

## Phase 3: US1 — 실행 하나 다시 보기 (P1) 🎯 MVP
- [x] T007 [US1] 시험 먼저: 가짜 interrupt 로 승인 · 사용자 거절 · approver 없음 → 도구 기록의 approval 3가지(FR-001, SC-002) — tests/test_agent.py (새 시험 함수)
- [x] T008 [US1] `_decide` 결정을 scope 에 적고, 거절이면 장부에 실패 기록 추가(T001 결과에 따라) — packages/da_agent/da_agent/agent.py
- [x] T009 [US1] 승인된 호출은 guard 가 장부에 적을 때 `approval=approved` — packages/da_agent/da_agent/guard.py
- [x] T010 [P] [US1] 시험 먼저: `read_runs` 가 깨진 줄을 건너뛰고 개수를 알림, 예전 줄은 schema 0 · approval unknown(SC-004) — tests/test_history.py
- [x] T011 [US1] `read_runs(folder)` · `read_mpower_uses(folder)` — packages/da_adapters/da_adapters/recorder.py
- [x] T012 [US1] 시험 먼저: run_id 앞부분 찾기(하나 · 여럿 · 없음), 화면 글(도구 순서 · 들여쓰기 researcher · 근거 · 인용 · 열람)(FR-003 · 005 · 006, SC-001) — tests/test_history.py
- [x] T013 [US1] `find_run` · `format_run` — packages/da_app/da_app/history.py
- [x] T014 [US1] `history --run` 하위 명령과 종료 코드 — packages/da_app/da_app/cli.py

## Phase 4: US2 — 목록과 거르기 (P2)
- [x] T015 [US2] 시험 먼저: `--since` · `--tool` · `--status` · `--rejected` · `--limit` 조합 5가지 건수, 기록 폴더 없음(FR-004) — tests/test_history.py
- [x] T016 [US2] `filter_runs` · `format_list` — packages/da_app/da_app/history.py
- [x] T017 [US2] `--json` 은 줄 그대로(FR-008), 인자 연결 — packages/da_app/da_app/cli.py
- [x] T018 [P] [US2] 3,000줄 가짜 기록으로 시간 측정(SC-003) — tests/test_history.py (느린 시험 표시)

## Phase 5: US3 — 고정 스키마 (P3)
- [x] T019 [US3] 기록 칸 정의와 판 규칙 — report/CLI_사용설명서_20261219.md 부록 A (설명서는 날짜를 새로 두지 않고 기존 파일에 더함)
- [x] T020 [P] [US3] 시험: 새 줄의 칸이 판 1 목록과 같음 (JSON 스키마 대신) — tests/test_history.py

## Phase 6: Polish
- [x] T021 실제 `ask` 로 quickstart 1~5 실행, 결과를 사용설명서에(SC-002 · SC-005) — report/
- [x] T022 `[trace]` 설명 줄 보강 — config/config.toml
- [ ] T023 (하지 않음, 선택) `deepagent doctor` 에 "기록 폴더 · 최근 기록 판" 한 줄(선택) — packages/da_app/da_app/doctor.py
- [x] T024 spec.md 머리말 상태 갱신, wiki 카드 확인 — specs/DA-008-run-history/spec.md · specs/wiki/DA-008-run-history.md
