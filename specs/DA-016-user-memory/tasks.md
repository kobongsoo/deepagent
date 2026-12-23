# Tasks: DA-016 사용자 지침 메모리(장기 메모리 1단계)

- **Spec**: [spec.md](spec.md) · **Plan**: [plan.md](plan.md)
- **기준 커밋**: deepagent `9b6796d` · **백로그 ID**: DP-012 · **작성일**: 2026-12-23
- **MVP**: Phase 1~4 (US1 지시문 반영 + US2 show/edit/rm). US3(쓰기 차단 확인 · 비밀값 검사)은 그다음.
- **의존**: Phase 2 → 모든 스토리. US1 과 US2 는 Phase 2 뒤 병렬 가능. Polish 의 eval 비교(T024)는 DA-012 `deepagent eval` 이 있어야 함(구현 끝).
- **표기**: `[P]` 병렬 가능(다른 파일), `[USn]` 사용자 스토리. 시험을 구현보다 먼저.

## Phase 1: Setup
- [x] T001 Phase 0 조사: 2,000자 지침 토큰 수, 단락 위치(앞/끝) 3문항 비교, 편집기 열기 방법 — specs/DA-016-user-memory/plan.md
- [x] T002 [P] `[memory]` 절 예시(`[bong][2026-12-23]` 주석) — config/config.toml
- [x] T003 [P] `[memory]` 기본값(enabled · dir · max_chars) — packages/da_app/da_app/config.py

## Phase 2: Foundational
- [x] T004 시험 먼저: `load_memory` — 없음 · 꺼짐 · 자르기 · UTF-8 아님 · 비밀값 줄 빼기 · 해시 12자 — tests/test_memory.py
- [x] T005 `memory_file.py`: `memory_path` · `load_memory` · `save_memory`(0600 · 폴더 0700 · 원자적 쓰기) · `find_secret_lines` — packages/da_app/da_app/memory_file.py
- [x] T006 [P] `AgentResult.memory_chars` · `memory_hash` (기본 0 · '') — packages/da_core/da_core/contracts.py

## Phase 3: US1 — 지침이 모든 질문에 적용 (P1) 🎯 MVP
- [x] T007 [US1] 시험 먼저: `memory_text` 가 있으면 주 에이전트 지시문 끝에 `MEMORY_HEADER` 단락, 없으면 지시문 바이트 동일(SC-001) — tests/test_agent.py
- [x] T008 [US1] 시험 먼저: `write_rag_answer(memory_text=…)` 지시문에 단락, 기본 '' 불변 — tests/test_rag_answer.py
- [x] T009 [US1] `MEMORY_HEADER` · 지시문 끝 단락 · 결과에 memory_chars · hash — packages/da_agent/da_agent/agent.py
- [x] T010 [US1] `write_rag_answer(memory_text='')` — packages/da_agent/da_agent/rag_answer.py
- [x] T011 [US1] `make_agent` 에서 `load_memory` → `settings["memory_text"]`, 자르면 진행 알림 한 줄 — packages/da_app/da_app/app.py
- [x] T012 [US1] `ask` · `chat` 의 `--no-memory` — packages/da_app/da_app/cli.py
- [x] T013 [P] [US1] 실행 기록 칸 `memory_chars` · `memory_hash`(글은 남기지 않음), history 표시 — packages/da_adapters/da_adapters/recorder.py · packages/da_app/da_app/history.py

## Phase 4: US2 — 보고 고치고 지우기 (P1) 🎯 MVP
- [x] T014 [US2] 시험 먼저: `memory show`(없음 안내 · 내용 · 빠진 줄) · `edit`(가짜 EDITOR, 견본 생성) · `rm`(y/n) · `path` — tests/test_memory.py
- [x] T015 [US2] `run_memory` · `commands.add_parser("memory")` (서버 · DB 에 붙지 않음) — packages/da_app/da_app/cli.py

## Phase 5: US3 — 읽기 전용 · 비밀값 (P2)
- [x] T016 [US3] 시험 먼저: 메모리를 켜도 모델 도구 목록에 파일 쓰기 도구 없음, "기억해 둬"에 파일 변화 0 — tests/test_memory.py
- [x] T017 [US3] 시험 먼저: 예약 실행(read_only) · 웹 · eval 에서 같은 메모리를 읽음, eval 기본 끔 — tests/test_schedule.py · tests/test_eval_cmd.py
- [x] T018 [US3] eval 실행기 `--memory`(기본 끔) — packages/da_app/da_app/eval/
- [x] T019 [P] [US3] doctor 메모리 한 줄(켜짐 · 글자 수 · 의심 줄 수) — packages/da_app/da_app/doctor.py
- [x] T020 [US3] 비밀값 의심 5종 시험(SC-004) — tests/test_memory.py

## Phase 6: Polish
- [x] T021 실제 모델 quickstart 1~5 실행, 결과를 plan 구현 메모로 — specs/DA-016-user-memory/plan.md
- [x] T022 [P] 지침 문항 10개 측정 스크립트(SC-002) · 측정 자료 — tests/eval/measure_memory.py · report/DA-016_측정자료_YYYYMMDD/
- [x] T023 [P] 시간 증가 측정(SC-005) — tests/eval/measure_memory.py
- [x] T024 DA-012 eval 켬/끔 비교(SC-003), 2단계(자동 교훈 후보) 착수 여부 의견 — report/사용자지침메모리_평가보고서_YYYYMMDD.md
- [x] T025 [P] 사용설명서 "사용자 지침 메모리" 절(문서 본문을 넣지 말 것) — report/CLI_사용설명서_20261219.md
- [x] T026 spec.md 머리말 상태 갱신 — specs/DA-016-user-memory/spec.md
