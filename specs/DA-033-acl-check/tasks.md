# Tasks: 권한 진단 명령 (acl check)

- **Feature ID**: DA-033 · **스펙**: [spec.md](spec.md) · **계획**: [plan.md](plan.md)
- **작성일**: 2026-12-29 · **상태**: Draft (0/18)
- **기준 커밋**: deepagent `3d25cb4`
- **백로그 ID**: DP-030
- **범위 메모**: fail-closed 계약 시험(`tests/test_mpower_link.py` · `tests/contract/index_failed.json` · `index_wrong_shape.json`)은 이미 있으므로 작업에 넣지 않는다. 웹 [색인] 탭 표시는 2단계.

## Phase 1: Setup

- [x] T001 `[acl_check]` 절(enabled · max_ids · slow_sec)을 설정에 추가하고 설정 등록 시험이 통과하는지 확인 — config/config.toml, tests/test_config_registry.py
- [x] T002 [P] 빈 모듈과 `AclCheckRow` 자료형 만들기 (`[bong][2026-12-29] DA-033` 주석) — packages/da_app/da_app/acl_check.py

## Phase 2: Foundational

- [x] T003 로컬 그룹 판정 규칙 확인: `da_retrieve/block.py` 288행 `has_permission` 과 352행 `is_forbidden` 이 같은 결론인지(그룹이 빈 문서) 시험 표로 고정 — tests/test_acl_check.py
- [x] T004 로컬 판정 함수를 `da_retrieve` 규칙에서 가져다 쓰도록 연결(규칙을 새로 쓰지 않음) — packages/da_app/da_app/acl_check.py
- [x] T005 ID 분류(`d_` · `m_` · 파일 ID · 모양 오류) 시험 먼저 — tests/test_acl_check.py
- [x] T006 ID 분류 구현 — packages/da_app/da_app/acl_check.py

## Phase 3: User Story 1 — 문서 하나의 판정을 본다 (P1) 🎯 MVP

**목표**: `deepagent acl check <ID>` 가 색인 여부 · 그룹 · 관리서버 판정 · 시각 · 지연을 보인다.
**독립 시험**: 가짜 커넥터로 허용 · 거부 · 503 · 모양 틀림 · 연결 안 됨 5가지.

- [x] T007 [US1] 시험 먼저: 5가지 경우의 판정 · 종료 코드(0 · 2) — tests/test_acl_check.py (가짜 커넥터 tests/fake_connector.py, 계약 tests/contract/index_check.json · index_failed.json · index_wrong_shape.json · index_denied.json 재사용)
- [x] T008 [US1] 시험 먼저: 거부 · 확인 못 함일 때 화면 글 · JSON 에 문서 이름 · 폴더 경로가 없음(SC-002) — tests/test_acl_check.py
- [x] T009 [US1] 시험 먼저: 로컬 문서 `--groups` 에 따라 보임 · 안 보임 — tests/test_acl_check.py
- [x] T010 [US1] 문서 찾기(`App.store` · `App.mpower_store.list_documents()` 의 file_id) 와 판정, `MpowerReader.index_check` 호출 · `time.monotonic` 지연 측정, `MpowerError` → unknown — packages/da_app/da_app/acl_check.py
- [x] T011 [US1] 화면 글 · `--json` 출력, 확인 못 함 설명 문구(FR-007), 느림 표시 — packages/da_app/da_app/acl_check.py
- [x] T012 [US1] `acl check` 하위 명령과 실행 분기(에이전트 · 모델 없이 App 만), `[acl_check].enabled` · 정책의 `mpower` 막힘 처리 — packages/da_app/da_app/cli.py

**체크포인트**: 여기까지로 문의에 답할 수 있다(MVP).

## Phase 4: User Story 2 — 진단이 실행 기록에 남는다 (P2)

- [x] T013 [US2] 시험 먼저: 기록 줄 칸(kind · ids · rows · policy_sha), 이름 · 경로 없음, 기록 폴더에 못 쓸 때 주의 문구 — tests/test_acl_check.py
- [x] T014 [US2] `JsonlRecorder.write_acl_check()` 추가 — packages/da_adapters/da_adapters/recorder.py
- [x] T015 [US2] `deepagent history` 가 acl_check 줄을 한 줄로 보이는지 확인, 필요하면 표시만 추가 — packages/da_app/da_app/cli.py, tests/test_history.py

## Phase 5: User Story 3 — 여러 ID 를 한 번에 (P3)

- [x] T016 [US3] 시험 먼저 후 구현: ID 10개 → `/index/check` 1회(SC-004), `max_ids` 넘으면 종료 코드 1 — tests/test_acl_check.py, packages/da_app/da_app/acl_check.py

## Phase 6: Polish

- [ ] T017 [P] 사내 서버 측정(SC-003) · 사람 확인(SC-005) 결과와 사용법을 평가 보고서로 — report/권한진단_평가보고서_<날짜>.md
- [ ] T018 [P] 윈도우에서 명령 · 시각 표시 확인, 스펙 머리말 상태 갱신 — specs/DA-033-acl-check/spec.md

## 의존 관계

- T001 · T002 → T003~T006 → US1(T007~T012) → US2(T013~T015) → US3(T016) → Polish
- US2 · US3 은 US1 의 `acl_check.py` 에 기대지만 서로는 독립이라 순서를 바꿀 수 있다.
- [P] 는 다른 파일이라 함께 할 수 있는 작업.

## MVP 범위

US1(T001~T012): 문서 하나의 판정을 명령으로 본다. 기록(US2) · 여러 ID(US3) 없이도 독립 검증된다.

## 합계

- 작업 18개 (Setup 2 · Foundational 4 · US1 6 · US2 3 · US3 1 · Polish 2)

## 구현 기록 (2026-12-29)

T017 은 보고서까지 썼고 사내 서버 측정 · 사람 확인이 남았다. `--connect` 는 구현하며 더했다(연결은 프로세스마다 따로라서).
