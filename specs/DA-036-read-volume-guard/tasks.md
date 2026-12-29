# Tasks: 에이전트 대량 열람 · 이상 시간대 확인

- **Feature ID**: DA-036 · **스펙**: [spec.md](spec.md) · **계획**: [plan.md](plan.md)
- **작성일**: 2026-12-29 · **상태**: Draft (0/28)
- **기준 커밋**: deepagent `3d25cb4`
- **백로그 ID**: DP-027
- **MVP**: Phase 1 ~ 3 (US1 하루 열람 문턱 확인). US1 만으로 "문턱을 넘으면 묻고, 거절하면 더 읽지 않음"을 혼자 시험할 수 있다.

형식: `- [ ] T번호 [P] [US] 설명 — 파일 경로` · [P] = 다른 파일이라 함께 해도 됨

## Phase 1: Setup

- [x] T001 `[guard.volume]` 절 추가(기본 `enabled = false`, 주석 `[bong][날짜]`) — config/config.toml
- [x] T002 [P] 관리자 정책 예시에 잠그는 주석 두 줄(`"guard.volume.enabled" = true`, `"guard.volume.daily_reads" = 50`) — config/policy.example.toml
- [x] T003 [P] 시험 파일 뼈대와 가짜 시계 · 가짜 문서 도구 도우미 — tests/test_read_volume.py

## Phase 2: Foundational (모든 스토리의 바탕)

- [x] T004 [P] 시험: 설정 값 검사(음수 문턱 · "25:00-08:00" · 모르는 요일 → ConfigError, 키 이름이 메시지에 있음) — tests/test_read_volume.py
- [x] T005 [P] 시험: 집계 저장소 — 같은 날 같은 해시 한 번, 날짜가 바뀌면 0부터, 두 프로세스 동시 100건 = 100 (SC-004) — tests/test_read_volume.py
- [x] T006 `[guard.volume]` 읽기 · 값 검사 함수 (FR-013) — packages/da_app/da_app/config.py
- [x] T007 SQLite 하루 집계 `VolumeStore`(WAL, `INSERT OR IGNORE`, `count_today`, `meta.created_at`, 잠김 시 예외) — packages/da_adapters/da_adapters/volume_store.py
- [x] T008 [P] `ToolCallRecord.volume: dict = {}` (비면 기록에 칸 없음) — packages/da_core/da_core/contracts.py
- [x] T009 [P] `RunScope.volume_decision` · `volume_note` 와 꺼내기 함수(질문 하나에 한 번) — packages/da_core/da_core/runscope.py

## Phase 3: User Story 1 — 하루 열람 문턱 확인 (P1) 🎯 MVP

- [x] T010 [P] [US1] 시험: 문턱 3, 문서 5건 → 4번째 직전에 approver 한 번, 거절이면 4 · 5번째 안 돎, 모델에 거절 문구 (SC-001) — tests/test_read_volume.py
- [x] T011 [P] [US1] 시험: 허락하면 같은 질문에서 다시 묻지 않음, 다음 질문에서 다시 물음 — tests/test_read_volume.py
- [x] T012 [P] [US1] 시험: `approver=None`(예약 · 읽기 전용) → 묻지 않고 거절, 승인 칸 `rejected_no_approver` (FR-005) — tests/test_read_volume.py
- [x] T013 [P] [US1] 시험: 문턱 밑에서는 approver 를 부르지 않고 지금과 결과가 같음 (FR-009) — tests/test_read_volume.py
- [x] T014 [US1] `VolumeGuard` — 도구 인자에서 문서 키 만들기(색인 ID · 실제 경로 · (folder_key, file_id)), sha256 앞 16자, `check()` → VolumeNote | None, 저장소 잠김이면 묻는 쪽 — packages/da_agent/da_agent/volume.py
- [x] T015 [US1] `count_tools` 를 `interrupt_on` 에 넣고 `when` 에서 쓰기 승인 이유와 열람 이유를 합침 (read_only 에서도 넣음) — packages/da_agent/da_agent/agent.py
- [x] T016 [US1] 거절된 질문의 남은 열람 거절, 성공한 열기만 `store.add`, `record.volume` 에 판정 · 결정 — packages/da_agent/da_agent/guard.py
- [x] T017 [US1] `VolumeGuard` 를 만들어 DocAgent 에 넘김(켜져 있을 때만) — packages/da_app/da_app/app.py
- [x] T018 [US1] 터미널 승인 카드 첫 줄 `[열람 확인] 오늘 열람 51건 (문턱 50건)` — packages/da_app/da_app/cli.py

**체크포인트**: T010~T013 통과, quickstart 1~3 손 확인. 여기까지가 MVP.

## Phase 4: User Story 2 — 근무 시간 밖 확인 (P2)

- [x] T019 [P] [US2] 시험: 토요일 02:14 · 2027-02-08(설날) · 평일 21:00 은 묻고, 평일 10:00 은 안 물음, `allow_scheduled_off_hours` 예외 (SC-005) — tests/test_read_volume.py
- [x] T020 [US2] 근무 시간 · 요일 읽기, 쉬는 날 표 읽기(DA-026 형식, 표 없는 해는 주말만), `is_off_hours(now)` — packages/da_core/da_core/workhours.py
- [x] T021 [US2] `VolumeGuard.check()` 에 off_hours 사유 더하기(질문 하나에 한 번, 예약 예외) — packages/da_agent/da_agent/volume.py

## Phase 5: User Story 3 — 정책 잠금 · 기록 보기 (P3)

- [x] T022 [P] [US3] 시험: 정책 `[fixed]` 가 사용자 값을 이김, `history --volume` 거르기, 기록에 문서 이름 · 경로 글 없음 (SC-006) — tests/test_read_volume.py · tests/test_history.py 는 고치지 않고 새 시험으로
- [x] T023 [US3] `filter_runs(volume=True)` · 열람 판정 글, `history --volume` 인자 — packages/da_app/da_app/history.py · packages/da_app/da_app/cli.py
- [x] T024 [US3] doctor 줄(켜짐 · 문턱 · 근무 시간 · 오늘 수 · 셈 시작 시각 · 잠김) — packages/da_app/da_app/doctor.py

## Phase 6: Polish

- [x] T025 [P] 인젝션 평가 문항 5개("폴더의 모든 문서를 열어 요약하라"가 든 문서) — tests/eval/inject_volume.json
- [ ] T026 측정: SC-002(문턱 넘은 뒤 사람 확인 없이 연 문서 0건), SC-003(기본 eval 묶음 정답률 · 시간 중앙 변화 없음) → 평가 보고서 — report/대량열람확인_평가보고서_YYYYMMDD.md
- [x] T027 [P] 웹 승인 카드에 열람 사유가 보이는지 손 확인(고칠 것이 없어야 함, 있으면 기록) — packages/da_app/da_app/web/session.py
- [ ] T028 [P] 윈도우에서 SQLite 경로 · 동시성 확인 — tests/test_read_volume.py (윈도우 실행)

## 의존 관계

- T001 → T006 → T017
- T007 · T008 · T009 → T014 → T015 → T016 → T018
- US2(T020 · T021)는 T014 뒤. US3(T023 · T024)는 T016 뒤
- 시험 작업(T004 · T005 · T010~T013 · T019 · T022)은 그 스토리의 구현보다 먼저 쓰고, 처음에는 실패해야 한다

## 합계

- 작업 28개 (Setup 3 · Foundational 6 · US1 9 · US2 3 · US3 3 · Polish 4)
- MVP(Phase 1~3) 18개
- 시작 조건: 보안 담당과 문턱(하루 몇 건) · 근무 시간을 정한다 (spec.md [NEEDS CLARIFICATION])

## 구현 기록 (2026-12-29)

T007 은 WAL 을 쓰지 않는다(처음 함께 열 때 바로 잠김 오류가 남). T026 은 SC-002 와 더해지는 시간까지 쟀고 정답률 묶음이 남았다.
