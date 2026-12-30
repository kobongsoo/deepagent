# Tasks: 도구별 인자 제약 정책 (저장 도구의 확장자 · 글자 수 · 폴더 잠금)

- **Feature ID**: DA-034 · **스펙**: [spec.md](spec.md) · **계획**: [plan.md](plan.md)
- **작성일**: 2026-12-29 · **상태**: Draft (0/22)
- **기준 커밋**: deepagent `3d25cb4`
- **백로그 ID**: DP-029

형식: `- [ ] T번호 [P] [US] 설명 — 파일 경로`. [P] 는 다른 파일이라 함께 할 수 있는 작업. 시험 작업을 구현보다 먼저 둔다(먼저 써서 실패하는 것을 확인한 뒤 구현).

## Phase 1: Setup

- [x] T001 정책 예시에 `[approval.create_document]` · `[approval.mpower_save]` · `[approval.save_extracted]` 주석 예시와 설명을 더함 (읽히지 않는 예시 파일) — config/policy.example.toml
- [x] T002 [P] 시험용 정책 조각 · 가짜 저장 호출을 만드는 도우미를 시험 파일 머리에 둠 (tests/fakes.py 는 고치지 않음) — tests/test_arg_policy.py

## Phase 2: Foundational (모든 스토리가 기다림)

- [x] T003 [P] 판정 함수 시험 먼저: 확장자(대소문자 · 공백 · 확장자 없음 → 기본값), 글자 수(경계 20000 · 20001), 폴더 접두(조각 단위 · `..` · 빈 조각 · NFD 한글), 제약 없음 → 허용 — tests/test_arg_policy.py
- [x] T004 [P] 정책 읽기 시험 먼저: 맞는 절 → PolicyReport.arg_constraints, 틀린 정책 8종(모르는 도구 · 읽기 도구 · 모르는 키 · mode="when" · 빈 목록 · 점 없는 확장자 · max_chars ≤ 0 · mpower_save 밖 folder_prefix) → ConfigError — tests/test_arg_policy.py
- [x] T005 `ArgConstraint` · `ConstraintVerdict` · `check_args()` · `parse_constraints()` · `is_policy_line()` 구현, `nfc()` 로 정규화 — packages/da_core/da_core/arg_policy.py
- [x] T006 `arg_policy` 를 패키지 밖으로 내보냄 — packages/da_core/da_core/__init__.py
- [x] T007 `ToolCallRecord.violations` 칸 추가, 비면 직렬화에서 뺌(기록 판 그대로) — packages/da_core/da_core/contracts.py
- [x] T008 `SECTION_KEYS` 밖의 `approval` 절을 따로 검사하는 `_apply_approval()` 와 `PolicyReport.arg_constraints` 추가, `apply_policy()` 에서 부르고 `locked` 에 `approval.<도구>` 적음 — packages/da_app/da_app/policy.py
- [x] T009 `make_agent()` 가 `settings["arg_constraints"]` 를 정책 보고에서 넘김(정책 없으면 빈 dict) — packages/da_app/da_app/app.py

**Checkpoint**: T003 · T004 통과, 정책이 없을 때 기존 `tests/test_policy.py` 그대로 통과.

## Phase 3: User Story 1 — 저장 도구의 확장자 · 글자 수를 잠근다 (P1) 🎯 MVP

- [x] T010 [P] [US1] 에이전트 시험 먼저: 가짜 모델이 `create_document("회의록.exe")` · 25,000자 글을 부르면 approver 가 0번 불리고 기록에 `reason="policy_constraint"` · `violations` 가 남음, 19,000자 `보고서.hwpx` 는 지금처럼 approver 가 1번 불림 — tests/test_arg_policy_agent.py
- [x] T011 [P] [US1] 기본 확장자 일치 시험: 확장자 없는 이름 · 양식(template) 호출에서 판정 이름이 `create_block._prepare` 가 만드는 이름과 같은지 — tests/test_arg_policy_agent.py
- [x] T012 [US1] `_make_approval_check()` 안에서 `check_args()` 를 먼저 부르고, 어기면 승인을 묻지 않음(출처 검사도 건너뜀), 호출 ID로 판정 기억 — packages/da_agent/da_agent/agent.py
- [x] T013 [US1] `awrap_tool_call()` 에서 레시피 거부 다음에 정책 거부: `[정책]` 알림, `ToolCallRecord(ok=False, reason="policy_constraint", violations=…)`, 다시 시도하지 말라는 오류 ToolMessage — packages/da_agent/da_agent/guard.py
- [x] T014 [US1] `history` 가 `policy_constraint` 를 "정책으로 거부(어긴 제약)" 로 보임 — packages/da_app/da_app/history.py

**Checkpoint (MVP)**: US1 만으로 "exe 저장 → 카드 없이 거부 → 기록" 이 시험과 `deepagent chat` 에서 확인된다.

## Phase 4: User Story 2 — 문서중앙화 저장의 폴더 · 확장자 · 글자 수 (P2)

- [x] T015 [P] [US2] 시험 먼저: `tests/fake_connector.py` 로 `mpower_save(folder="공유 폴더/인사")` · `"내 폴더/보고서/../인사"` 는 커넥터에 `save_start` 가 0건, `"내 폴더/보고서/2027"` 은 1건, 확장자 없는 이름은 `.docx` 로 판정 — tests/test_arg_policy_agent.py
- [x] T016 [US2] `mpower_save` 인자 대응(`folder` · 근거 번호를 뺀 글자 수)을 `check_args()` 에 더함 — packages/da_core/da_core/arg_policy.py
- [x] T017 [US2] `save_extracted` 의 `extensions` 판정(글자 수 제약은 정책 읽기에서 거부) 시험 · 구현 — tests/test_arg_policy_agent.py, packages/da_core/da_core/arg_policy.py

## Phase 5: User Story 3 — doctor · tools 로 제약을 본다 (P3)

- [x] T018 [P] [US3] 시험 먼저: `deepagent tools` · `doctor` 출력에 "제약: 확장자 … , N자까지 (관리자 정책으로 잠김)" 줄, `--quiet` 에서도 `[정책]` 줄이 보임 — tests/test_cli.py 와 같은 방식의 새 시험 함수를 tests/test_arg_policy_agent.py 에
- [x] T019 [US3] `constraint_lines()` 로 제약 요약 글을 만들고 tools · doctor 에 표시, `--quiet` 에서 `is_policy_line()` 줄은 보임 — packages/da_app/da_app/policy.py, packages/da_app/da_app/cli.py
- [x] T020 [US3] 웹 진행 목록에서 `[정책]` 줄을 출처 경고와 같은 자리에 — packages/da_app/da_app/web/session.py

## Phase 6: Polish

- [x] T021 측정: SC-001(어기는 호출 20건) · SC-002(지키는 호출 10건) · SC-003(틀린 정책 8종) · SC-005(판정 시간) · 기존 시험 전체(SC-004), 결과를 보고서로 — report/도구인자정책_평가보고서_<날짜>.md
- [x] T022 사용설명서에 정책 예시 · 화면 · 거부 기록 보는 법 한 절, spec.md 머리말 상태 갱신 — report/CLI_사용설명서_20261219.md 는 고치지 않고 새 파일 specs/DA-034-tool-arg-policy/도구인자정책_사용설명서_20261229.md

## 의존 관계

- Phase 2(T003~T009)가 끝나야 모든 스토리를 시작할 수 있다.
- US1(T010~T014)이 MVP. US2 는 T005 의 판정 함수에 인자 대응만 더하므로 US1 뒤에 바로 이어 가거나 T012 · T013 이 끝난 뒤 함께 할 수 있다.
- US3 은 T008(PolicyReport.arg_constraints) 뒤면 US1 · US2 와 병렬로 할 수 있다.
- T021 은 모든 스토리 뒤.

## MVP 범위

Phase 1 + Phase 2 + Phase 3(US1) = T001~T014 (14개). `create_document` 의 확장자 · 글자 수 잠금과 거부 기록만으로 독립 검증이 된다.

## 합계

- 작업 22개 (Setup 2 · Foundational 7 · US1 5 · US2 3 · US3 3 · Polish 2)

## 구현 기록 (2026-12-29)

함수 이름은 `check_args` 대신 `check_constraint` 다. 실제 `/Library/Application Support` 자리 확인은 관리자 권한이 필요해 남겼다.
