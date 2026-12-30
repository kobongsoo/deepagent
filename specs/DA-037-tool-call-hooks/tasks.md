# Tasks: 도구 호출 훅 (실행 전 · 후 검사 스크립트)

- **Feature ID**: DA-037 · **스펙**: [spec.md](spec.md) · **계획**: [plan.md](plan.md)
- **작성일**: 2026-12-30 · **상태**: Draft (0/30)
- **기준 커밋**: deepagent `f40d72e` (2026-12-30 확인)
- **백로그 ID**: DP-032
- **MVP**: Phase 1 ~ 3 (US1 저장 직전 훅 거부 · 실패는 거부 · 기록). US1 만으로 "훅이 deny 하거나 실패하면 도구가 돌지 않고 까닭이 보이고 기록에 남음"을 혼자 시험할 수 있다.

형식: `- [ ] T번호 [P] [US] 설명 — 파일 경로` · [P] = 다른 파일이라 함께 해도 됨 · 코드 주석은 `[bong][YYYY-MM-DD]`

## Phase 1: Setup

- [x] T001 `[hooks]` 절 추가(기본 `enabled = false`, `max_arg_chars`, `pre_tool = []`, `[[hooks.pre_tool]]` 예시는 주석) — config/config.toml
- [x] T002 [P] 관리자 정책 예시에 `"hooks.enabled" = true` 잠그는 주석 한 줄(목록 고정은 2단계라고 적음) — config/policy.example.toml
- [x] T003 [P] 시험용 훅 8개(deny_rrn · allow · ask · crash · sleep · not_json · big_output · spawn_child, 파이썬 표준만) — tests/hooks/
- [x] T004 [P] 시험 파일 뼈대와 가짜 저장 · 읽기 도구, 훅 설정 만드는 도우미 — tests/test_hooks.py

## Phase 2: Foundational (모든 스토리의 바탕)

- [x] T005 [P] 시험: 설정 검사 — 모르는 키 · 없는 도구 이름 · 빈 command · timeout_sec 0 · 61 · `on_error = "allow"` · 같은 name 두 번 · config.toml 의 env 비밀 값 → ConfigError, 메시지에 `[hooks].pre_tool[0].키` (FR-014 · FR-013) — tests/test_hooks.py
- [x] T006 [P] 시험: 실행기 — allow · deny · ask 읽기, crash · not_json · 모르는 판정 · big_output → error, sleep(timeout 2) → timeout 3초 이내, spawn_child 의 자식까지 끝남, 환경변수에 deepagent 키가 없음 (FR-004 · 005 · 013, SC-002) — tests/test_hooks.py
- [x] T007 `HookSpec` · `HookVerdict` · `HookResult` · `parse_hooks()` · `merge()`(deny > ask > allow, error · timeout → deny) · `HOOK_LINE_START` — packages/da_core/da_core/hooks.py
- [x] T008 [P] `from .hooks import *` 한 줄 — packages/da_core/da_core/__init__.py
- [x] T009 [P] `ToolCallRecord.hooks: list[dict] = []` (비면 기록에 칸 없음), reason 설명에 `hook_denied` — packages/da_core/da_core/contracts.py
- [x] T010 [P] `RunScope.hook_results: dict[str, HookResult]` (호출 번호 → 판정) — packages/da_core/da_core/runscope.py
- [x] T011 `hooks_settings(config)` — `[hooks]` 읽기 · 값 검사 · 상대경로를 deepagent 폴더 기준으로 — packages/da_app/da_app/config.py
- [x] T012 `HookRunner.run(spec, payload)` — 맥 · 리눅스 새 세션 + killpg, 윈도우 Popen + 읽기 스레드 + CREATE_NO_WINDOW + taskkill /T, stdout 64KB 상한, 최소 환경변수 — packages/da_adapters/da_adapters/hook_runner.py

## Phase 3: User Story 1 — 저장 직전 훅 거부 (P1) 🎯 MVP

- [x] T013 [P] [US1] 시험: `mpower_save` 에 deny_rrn 훅 → 도구 0번, 브라우저 확인(가짜 saver) 0번, 모델 문구에 까닭, 알림 `[훅] … 거부` (US1-1, FR-007) — tests/test_hooks.py
- [x] T014 [P] [US1] 시험: `create_document` 에 deny → approver 0번(카드 없음), allow → approver 1번(승인 그대로) (US1-2 · 3, FR-008) — tests/test_hooks.py
- [x] T015 [P] [US1] 시험: crash · sleep · not_json 훅 → 거부, 6경우 × 10번 = 60/60 (SC-001) — tests/test_hooks.py
- [x] T016 [P] [US1] 시험: 레시피 밖 도구 · 정책 위반 호출에는 훅이 돌지 않음(훅 실행 횟수 0), 멈췄다 이어 돌아도 훅 1번 (FR-010 · 011) — tests/test_hooks.py
- [x] T017 [P] [US1] 시험: 기록에 `hooks` 칸(이름 · 판정 · 시간 · 종료 코드), `save_text = false` 면 reason · 인자 값 없음 (FR-012, SC-006) — tests/test_hooks.py
- [x] T018 [US1] `HookGate` — 맞는 훅 고르기, 입력 JSON(send_args · max_arg_chars · truncated · DA-023 출처 origins), 차례로 실행 · 합치기, 기다린 시간 `excluded_sec` — packages/da_agent/da_agent/hooks.py
- [x] T019 [US1] `awrap_model_call` 끝에서 도구 호출마다 앞 검사(레시피 · 되풀이 · 정책) 뒤 미리 판정 → `scope.hook_results`, `awrap_tool_call` 에서 DA-034 다음에 deny 집행(`hook_denied`) · 미리 판정 없으면 여기서 실행 · `record.hooks` — packages/da_agent/da_agent/guard.py
- [x] T020 [US1] 훅이 걸린 쓰기 도구의 `when` 을 감싸 deny 면 `False` — packages/da_agent/da_agent/agent.py
- [x] T021 [US1] `HookGate` 를 만들어 DocAgent · RunGuard 에 넘김(켜졌을 때만) — packages/da_app/da_app/app.py
- [x] T022 [US1] save_text=false 면 `hooks[].reason` 빼기 한 줄 — packages/da_adapters/da_adapters/recorder.py
- [x] T023 [P] [US1] 예시 훅(주민번호 모양 → deny, "대외비" → ask, 나머지 allow, 표준 라이브러리만) — config/hooks/example_dlp_check.py

**체크포인트**: T013~T017 통과, quickstart 1~5 손 확인. 여기까지가 MVP.

## Phase 4: User Story 2 — ask 를 기존 승인 카드로 (P2)

- [x] T024 [P] [US2] 시험: `read_document` 에 ask → approver 1번 · 이유에 `[훅] dlp_check`, 거절이면 도구 0번 · `rejected_user`, `create_document` 에 ask → 카드 한 장에 두 이유, `approver=None` → 거부 · `rejected_no_approver`, ask + deny → deny (US2-1~5, SC-005) — tests/test_hooks.py
- [x] T025 [US2] 훅이 걸린 읽기 도구 · `mpower_save` 도 `interrupt_on` 에 넣고 `when` 에서 ask 면 `True`, `_decide` 가 훅 이유를 카드 이유 앞에 붙임(열람 확인 · 쓰기 이유와 합침) — packages/da_agent/da_agent/agent.py
- [x] T026 [US2] 터미널 승인 카드 첫 줄 `[훅] …` — packages/da_app/da_app/cli.py

## Phase 5: User Story 3 — doctor · history 로 보기 (P3)

- [x] T027 [P] [US3] 시험: doctor 줄(준비됨 · 명령 없음 · 잠김), `history --hook` 거르기 · 줄 끝 글 (US3-1~3) — tests/test_hooks.py
- [x] T028 [US3] `_hooks_row` (켜짐 · 수 · 훅마다 도구 · 명령 파일 있음 · `content` 를 보내는지 · 잠김) — packages/da_app/da_app/doctor.py
- [x] T029 [US3] `_hook_text` · `filter_runs(hook=True)`, `history --hook` 인자 — packages/da_app/da_app/history.py · packages/da_app/da_app/cli.py

## Phase 6: Polish

- [ ] T030 측정: SC-003(꺼짐에서 기본 eval 묶음 변화 없음) · SC-004(allow 훅 더해지는 시간, 파이썬 · 셸 각 50번) · SC-007(인젝션 문항 5개) + 웹 승인 카드에 훅 이유가 보이는지 손 확인 + 윈도우에서 T006 · T015 돌리기 → 평가 보고서 — tests/eval/measure_hooks.py · tests/eval/inject_hooks.json · specs/DA-037-tool-call-hooks/도구호출훅_평가보고서_20261230.md
  - 2026-12-30: SC-004 · 007 · 웹 화면은 끝. 남은 것은 윈도우와 정답률 묶음(SC-003)

## 의존 관계

- T001 → T011 → T021
- T007 → T008 · T009 · T010 · T011 · T012 → T018 → T019 → T020 → T021
- US2(T025 · T026)는 T019 뒤. US3(T028 · T029)는 T019 · T022 뒤
- 시험 작업(T005 · T006 · T013~T017 · T024 · T027)은 그 스토리의 구현보다 먼저 쓰고, 처음에는 실패해야 한다
- 기존 시험(`tests/test_agent.py` · `test_arg_policy_agent.py` · `test_read_volume.py` · `test_history.py` · `test_policy.py`)은 고치지 않고 매 Phase 끝에 돌려 회귀를 본다

## 합계

- 작업 30개 (Setup 4 · Foundational 8 · US1 11 · US2 3 · US3 3 · Polish 1)
- MVP(Phase 1~3) 23개
- 2단계(이번 범위 밖): `post_tool` 훅, DA-014 정책 파일에서 훅 목록 고정, 훅을 나란히 돌리기, doctor 시험 실행
- 시작 조건: 처음 쓰는 회사 DLP 검사 형태와 글 본문을 보내야 하는지 확인 (spec.md [NEEDS CLARIFICATION])
