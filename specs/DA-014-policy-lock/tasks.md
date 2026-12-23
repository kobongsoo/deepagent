# Tasks: DA-014 관리자 잠금 정책 파일

- **Spec**: [spec.md](spec.md) · **Plan**: [plan.md](plan.md)
- **기준 커밋**: deepagent `9b6796d` · **백로그 ID**: DP-011 · **작성일**: 2026-12-23
- **MVP**: Phase 1~3(US1) — 정책 층 + 외부 전송 고정 + 깨진 정책 거부 + doctor 한 줄(T012).
- **의존**: 없음(DA-008 · DA-012 의 기존 코드에 칸 · 검사만 더함). US2 · US3 은 US1 의 `apply_policy` 위에 얹음.
- **표기**: `[P]` 병렬 가능(다른 파일), `[USn]` 사용자 스토리. 시험을 구현보다 먼저.

- **시험 위치**: 정책 시험은 여러 시험 파일에 나누지 않고 모두 `tests/test_policy.py` 에 모았다.

## Phase 1: Setup
- [x] T001 Phase 0 조사 1~4(맥 관리자 경로 설치 · 키 목록 · resolve_read_roots 동작 · eval 하위 프로세스) 결과를 plan 에 적음 — specs/DA-014-policy-lock/plan.md
- [x] T002 [P] 관리자용 예시 정책(키마다 주석, 실제 주소 · 비밀값 없음) — config/policy.example.toml
- [x] T003 [P] 시험 골격 · 시험용 정책 파일 만들기 도우미(tmp 경로) — tests/test_policy.py

## Phase 2: Foundational
- [x] T004 시험 먼저: `read_policy` — 없음 None, 문법 오류 · 빈 파일 · version 없음/9 · 읽기 권한 없음 → ConfigError 와 경로 · 이유 문구 (FR-005, SC-003) — tests/test_policy.py
- [x] T005 시험 먼저: `config.toml` 에서 "절.키" 목록 뽑기(안쪽 절 `tools.read.read_roots` 포함) — tests/test_policy.py
- [x] T006 `default_policy_path` · `read_policy` · `known_keys` · `PolicyReport` — packages/da_app/da_app/policy.py
- [x] T007 시험 먼저: 정책 없을 때 `load_config()` 결과가 지금과 같음(같은 설정 전후 비교, FR-004 · SC-002) — tests/test_config_registry.py
- [x] T008 `load_config(path, policy_path=…)` 맨 끝에 정책 적용 · `config["_policy"]` 보관, `--config` 가 정책 경로를 바꾸지 않음(FR-002 · 003) — packages/da_app/da_app/config.py

## Phase 3: US1 — 외부 전송 고정 (P1) 🎯 MVP
- [x] T009 [US1] 시험 먼저: `[fixed]` 덮기 · 무시된 사용자 값 보고 · 모르는 키 · 타입 불일치 거부 · `tools.enabled` 고정(FR-005 · 006) — tests/test_policy.py
- [x] T010 [US1] `apply_policy` 의 `[fixed]` 단계 — packages/da_app/da_app/policy.py
- [x] T011 [US1] 시험 먼저: 정책 `allow_external_llm=false` + 사용자 true → `/connect mpower` 회사 밖 주소 거절 문구에 "(관리자 정책으로 잠김)", `trace.allow_external` 고정 시 추적 환경변수 꺼짐(US1-1 · 2) — tests/test_mpower.py · tests/test_cli.py
- [x] T012 [US1] 거절 문구 끝에 잠금 표시 · doctor "관리자 정책" 행 최소판(경로 · 지문 · 잠긴 값 수) — packages/da_app/da_app/mpower_setup.py · packages/da_app/da_app/doctor.py
- [x] T013 [US1] 시험 먼저: 정책 `[eval] allow_external=false` → `eval --allow-external` · 평가 환경변수 회사 밖 주소 거부, 종료 코드 2(FR-010, US1-3) — tests/test_eval_cmd.py
- [x] T014 [US1] eval 검사 — packages/da_app/da_app/eval_cli.py

## Phase 4: US2 — 도구 · 폴더 · 호출 상한 (P2)
- [x] T015 [US2] 시험 먼저: allow/deny 로 enabled 거르기(deny 우선) · 빠진 도구 보고(FR-007) — tests/test_policy.py
- [x] T016 [US2] 시험 먼저: read_roots 상한 — 하위 폴더 남김 · 밖은 뺌 · 심볼릭 링크 · `..` 우회 차단 · `~` 는 실행 사용자 홈 · output_dir 상한 밖 거부(FR-008, US2-3 · 4) — tests/test_policy.py
- [x] T017 [US2] 시험 먼저: `[agent]` 최댓값(작은 쪽 사용)(FR-009, US2-5) — tests/test_policy.py
- [x] T018 [US2] `apply_policy` 의 tools · read_roots · output · agent 단계 — packages/da_app/da_app/policy.py
- [x] T019 [P] [US2] 시험: 예약 실행(`schedule run`) · 웹(`web`)도 같은 정책을 받음 — tests/test_schedule.py · tests/test_web.py
- [x] T020 [US2] chat · web 시작 알림 "○○ 는 관리자 정책으로 꺼져 있습니다"(한 번) — packages/da_app/da_app/cli.py · packages/da_app/da_app/web/server.py

## Phase 5: US3 — 표시와 기록 (P3)
- [x] T021 [US3] 시험 먼저: doctor 전체판(무시된 값 · 빠진 도구 · 폴더 · 권한 주의 · 정책 없음 한 줄), `--json` 칸 — tests/test_cli.py
- [x] T022 [US3] 파일 권한 확인(맥 · 리눅스 `st_uid` · `st_mode`) · doctor 전체판 — packages/da_app/da_app/policy.py · packages/da_app/da_app/doctor.py
- [x] T023 [P] [US3] `tools` 명령에 '(정책으로 잠김)' 줄(FR-012) — packages/da_app/da_app/cli.py
- [x] T024 [US3] 시험 먼저: runs 기록 `policy_sha` 칸 · `history --run` 표시(FR-013) — tests/test_history.py
- [x] T025 [US3] `JsonlRecorder.write(policy_sha=…)` · 앱이 값 넘김 · history 한 줄 — packages/da_adapters/da_adapters/recorder.py · packages/da_app/da_app/cli.py · packages/da_app/da_app/history.py

## Phase 6: Polish
- [ ] T026 (정책을 임시 위치에 두고 한 확인은 끝, **관리자 경로 `sudo` 설치 확인만 남음**) 맥 실기 quickstart 1~8, 우회 6종 결과(SC-004)와 시작 시간 측정(SC-005) — report/DA-014_측정자료_YYYYMMDD/
- [x] T027 [P] 평가 보고서 — report/정책잠금_평가보고서_YYYYMMDD.md
- [x] T028 [P] 사용설명서에 "관리자 정책" 절(설치 경로 · 예시 · doctor 읽는 법) — report/CLI_사용설명서_20261219.md
- [x] T029 전체 시험 통과 · spec 머리말 상태 갱신 — tests/ · specs/DA-014-policy-lock/spec.md

## 의존 관계
- T006 → T008 → (T010, T018) ; T010 → T012 · T014 ; T018 → T019 · T020 ; T022 · T025 는 T008 뒤 아무 때나.
- 2단계(범위 밖): 정책 파일 서명 검증, MDM · 설치 패키지 배포, 실행 중 정책 다시 읽기, 윈도우 ACL 확인.
