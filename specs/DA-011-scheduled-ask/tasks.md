# Tasks: DA-011 예약 · 반복 질의 실행

- **Spec**: [spec.md](spec.md) · **Plan**: [plan.md](plan.md)
- **기준 커밋**: deepagent `69cb15f` · **백로그 ID**: DP-005 · **작성일**: 2026-12-21
- **MVP**: Phase 1~3(US1, 맥 · 리눅스) — 등록 · 자동 실행 · 결과 md.
- **선행 권장**: DA-008(실행 이력) — 기록 스키마의 `schedule_id` 칸을 함께 맞춤. DA-008 전이면 T006 은 칸만 더하고 history 거르기는 뒤로.
- **진행(2026-12-21)**: T021(윈도우 실기) 뺀 전부 끝 → T021 도 2026-12-24 끝. 시험 562 통과(새 34), 안전장치 19곳 빼 보기 모두 실패, 맥 launchd 3/3 · 리눅스 cron 3/3 · 쓰기 요구 5개 결과 폴더 밖 파일 0 · rm 뒤 등록 0. 맥 보호 폴더(TCC) 발견으로 결과 폴더 기본값 변경 — plan 구현 메모.
- **표기**: `[P]` 병렬 가능(다른 파일), `[USn]` 사용자 스토리. 시험을 구현보다 먼저.

## Phase 1: Setup
- [x] T001 launchd · cron 실기 확인(등록 · 지우기 · 잠자기 뒤 동작 · PATH), plan Phase 0 에 적음 — specs/DA-011-scheduled-ask/plan.md
- [x] T002 [P] `[schedule]` 절 예시 — config/config.toml
- [x] T003 [P] 결과 파일 저장 함수 재사용 위치 결정(블록끼리 import 금지) — specs/DA-011-scheduled-ask/plan.md

## Phase 2: Foundational
- [x] T004 시험 먼저: `read_only=True` 면 메인 · 하위 에이전트 도구에 side_effect read 만, 기본 false 회귀 없음(FR-002, SC-002) — tests/test_agent.py
- [x] T005 `settings["read_only"]` 규칙 — packages/da_agent/da_agent/agent.py
- [x] T006 `JsonlRecorder` 에 `schedule_id` 칸(선택 인자) — packages/da_adapters/da_adapters/recorder.py
- [x] T007 시험 먼저: 주기 글 해석("월 09:00" · "매일 18:30" · "매월 1일 08:00" · 잘못된 글) — tests/test_schedule.py
- [x] T008 [P] 주기 해석 — packages/da_app/da_app/schedule/timing.py
- [x] T009 [P] 예약 파일(0o600, 원자적 쓰기) — packages/da_app/da_app/schedule/store.py

## Phase 3: US1 — 등록 · 실행 · 결과 파일 (P1) 🎯 MVP
- [x] T010 [US1] 시험 먼저: `run` 이 읽기 전용 · mpower 제외 에이전트로 묻고 md 저장(덮어쓰기 없음), 연결 실패 기록 · 종료 코드 2, 잠금 겹침 건너뜀(FR-002~005 · 008) — tests/test_schedule.py
- [x] T011 [US1] `make_agent(read_only=True, without=["mpower"])` — packages/da_app/da_app/app.py
- [x] T012 [US1] runner(잠금 · 늦으면 건너뜀 · 결과 md · 기록 · last 갱신) — packages/da_app/da_app/schedule/runner.py
- [x] T013 [US1] 시험 먼저: plist · crontab 줄에 ID 와 절대 경로만, 질문 글 없음(FR-007) — tests/test_schedule.py
- [x] T014 [P] [US1] launchd 어댑터 — packages/da_app/da_app/schedule/os_scheduler.py (셋을 한 파일에)
- [x] T015 [P] [US1] cron 어댑터 — packages/da_app/da_app/schedule/os_scheduler.py
- [x] T016 [US1] `schedule add`(승인 묻기, 터미널 아니면 거부) · `schedule run` — packages/da_app/da_app/cli.py
- [x] T017 [US1] (리눅스는 cron 이 시험용 명령을 돌리는 것까지) 맥 · 리눅스 실기 1분 뒤 예약 각 3회(SC-001), 쓰기 요구 질문 5개(SC-003) — report/

## Phase 4: US2 — 목록 · 지우기 · 바로 실행 (P2)
- [x] T018 [US2] 시험 먼저: add 2 · rm 1 · list, OS 등록 없음 표시(FR-006, SC-004) — tests/test_schedule.py
- [x] T019 [US2] `schedule list` · `rm` · 어댑터 확인 함수 — packages/da_app/da_app/cli.py · schedule/

## Phase 5: US3 — 윈도우 (P3)
- [x] T020 [US3] schtasks 어댑터 — packages/da_app/da_app/schedule/os_scheduler.py (명령 만들기 시험만, 실기 전)
- [x] T021 (2026-12-24, 윈도우 11 Pro VM) [US3] 윈도우 실기 확인 — report/윈도우실기확인_보고서_20261224.md

## Phase 6: Polish
- [x] T022 사용설명서 "예약 실행" 절(결과 폴더 위치 · 정리 방법 · PC 꺼짐 동작) — report/CLI_사용설명서_*.md
- [x] T023 DA-008 이 있으면 `history --schedule ID` 거르기 — packages/da_app/da_app/history.py
- [x] T024 spec 머리말 상태, wiki 카드 확인 — specs/DA-011-scheduled-ask/spec.md · specs/wiki/DA-011-scheduled-ask.md
