# Tasks: DA-017 검색 · 근거 도구 MCP 서버 (읽기 전용)

- **Spec**: [spec.md](spec.md) · **Plan**: [plan.md](plan.md)
- **기준 커밋**: deepagent `9b6796d` · **백로그 ID**: DP-010 · **작성일**: 2026-12-23
- **MVP**: Phase 1~4(US1 + US2, stdio) — `deepagent mcp serve` 로 `search_docs` · `get_document` 를 내보내고, 켜기 · 사내 확인 · 허용 목록을 지킴. 공수 약 3MD.
- **다음**: Phase 5(US3 기록 · history) → Phase 7(2단계 HTTP · 토큰, US4).
- **함께 볼 것**: DA-014(관리자 정책 잠금) — `mcp_server.enabled` · `mcp_server.tools` 를 잠금 대상에 넣음. DA-014 가 먼저 끝나면 T014 를, 아니면 T014 는 건너뛰고 Polish 에서 붙인다.
- **표기**: `[P]` 병렬 가능(다른 파일), `[USn]` 사용자 스토리. 시험을 구현보다 먼저 쓰고, 실패하는 것을 본 뒤 구현한다.

## Phase 1: Setup
- [ ] T001 Phase 0 조사 1 · 2 · 5: `mcp 2.3.0` 서버 API · stdio 실행 · 시험용 클라이언트 방법, LangChain `args_schema` → JSON Schema 옮기기 — specs/DA-017-mcp-search-server/plan.md ("구현 메모")
- [ ] T002 Phase 0 조사 3 · 4: stdout 에 찍히는 알림 · 파서 메시지 위치, `scope.question=""` 일 때 질문 그대로 검색 단계 동작 — specs/DA-017-mcp-search-server/plan.md
- [ ] T003 [P] `mcp==2.3.0` 고정 — requirements.txt, packages/da_app/pyproject.toml
- [ ] T004 [P] `[mcp_server]` 절 예시(기본 꺼짐, `[bong][날짜] DA-017` 주석) — config/config.toml

## Phase 2: Foundational
- [ ] T005 시험 먼저: 내보낼 도구 고르기 — 허용 목록 ∩ read, write · external 제외, `bash` · `mpower_*` 제외, 켜진 블록에 없는 이름은 skipped 이유와 함께(FR-002, SC-002) — tests/test_mcp_server.py
- [ ] T006 [P] `select_exposed(blocks, allow_list) -> Exposure` 순수 함수 — packages/da_app/da_app/mcp_server/exposure.py
- [ ] T007 시험 먼저: `check_mcp_clients(config)` — enabled=false 거부, `[mpower].allow_external_llm=false` + `clients_internal_only=false` 거부, `[trace].allow_external=true` 거부, 정상 통과(FR-005 · FR-006) — tests/test_mcp_server.py
- [ ] T008 [P] `check_mcp_clients` · 분당 호출 상한 `CallLimiter` — packages/da_app/da_app/mcp_server/guard.py

## Phase 3: US1 — 검색 · 근거를 MCP로 (P1) 🎯 MVP
- [ ] T009 [US1] 시험 먼저: 가짜 `doc_search` 포트로 서버를 하위 프로세스(stdio)로 띄우고 MCP 클라이언트로 `list_tools` 2개 · `search_docs` 결과에 `[d_…]` · 같은 ID `get_document` · 그룹 밖 문서 0건 · 저장소 오류 때 `isError` 와 서버 유지(FR-001 · 003 · 004, SC-003) — tests/test_mcp_server.py
- [ ] T010 [US1] 도구 감싸기: 호출마다 `RUN_SCOPE.set(RunScope())` → 도구 `ainvoke` → 결과 글 + 빠진 기능 한 줄, 예외는 `isError` 로 — packages/da_app/da_app/mcp_server/server.py
- [ ] T011 [US1] MCP 서버 만들기: 도구 이름 · 설명 · 인자 스키마 등록, stdio 실행, 실행 동안 stdout 보호 — packages/da_app/da_app/mcp_server/server.py
- [ ] T012 [US1] `serve` 본체: 설정 읽기 → `check_mcp_clients` · `check_index_addresses` → `App.load_blocks(read_only=True)` → 고르기 → 시작 알림(stderr) → 실행, 종료 코드 0/1/2 — packages/da_app/da_app/mcp_cli.py
- [ ] T013 [US1] `mcp serve` 하위 명령 · `--groups` — packages/da_app/da_app/cli.py

## Phase 4: US2 — 켜기 · 허용 목록 · 사내 확인 (P1)
- [ ] T014 [US2] 시험 먼저: DA-014 정책 층이 `mcp_server.enabled=false` 를 잠그면 사용자 값과 무관하게 시작 거부 · "정책으로 잠김" (DA-014 구현 뒤) — tests/test_mcp_server.py
- [ ] T015 [US2] 시험: 설정 조합별 시작 알림 문구("내보내지 않음: create_document(쓰기), bash(내보내기 금지 도구)") · 시작 거부 메시지 — tests/test_mcp_server.py
- [ ] T016 [US2] 분당 호출 상한을 감싸기에 연결(넘으면 `isError` "호출이 너무 잦습니다") — packages/da_app/da_app/mcp_server/server.py
- [ ] T017 [US2] `read_document` 는 허용 목록에 있을 때만 내보내고, 내보내지 않았을 때 `get_document` 의 `f_…` 안내 문구를 "이 서버에서는 열 수 없음"으로 — packages/da_app/da_app/mcp_server/server.py

## Phase 5: US3 — 실행 기록 · history (P2)
- [ ] T018 [US3] 시험 먼저: 호출 3번 → 기록 3줄 `source=mcp` · 근거 ID · 인자 이름만(save_text=false) · 기록 실패해도 결과 정상(FR-007, SC-004) — tests/test_mcp_server.py
- [ ] T019 [P] [US3] `JsonlRecorder.write(…, source="")` 선택 칸(판 1 유지) — packages/da_adapters/da_adapters/recorder.py
- [ ] T020 [US3] 감사기에서 호출마다 `AgentResult` 로 감싸 기록(client 이름 포함) — packages/da_app/da_app/mcp_server/server.py
- [ ] T021 [US3] 시험 먼저 → 구현: `filter_runs(source=…)` · 목록에 출처 표시 · `history --source` (FR-009) — tests/test_history.py, packages/da_app/da_app/history.py, packages/da_app/da_app/cli.py

## Phase 6: Polish (1단계 마무리)
- [ ] T022 [P] 같은 결과 · 시간 측정: 질문 10개에서 MCP 결과 = CLI 도구 결과(SC-001), 처리 시간 차(SC-005) — tests/eval/measure_mcp_parity.py
- [ ] T023 [P] 사용설명서 "다른 AI 클라이언트에 붙이기" 절(클라이언트 설정 예, 문서중앙화 MCP 와 다른 점 표, 외부 모델 클라이언트 경고) — report/CLI_사용설명서_20261219.md
- [ ] T024 평가 보고서(SC-001~005 결과 · 한계 · 다음 단계) — report/MCP서버_평가보고서_YYYYMMDD.md
- [ ] T025 spec.md 머리말 상태 · tasks 진행 갱신, 카드의 주요 이름 확인 — specs/DA-017-mcp-search-server/spec.md, specs/wiki/DA-017-mcp-search-server.md

## Phase 7: US4 — 사내망 HTTP · 토큰 (P3, 2단계)
- [ ] T026 [US4] 시험 먼저: 토큰 없음 401 · 맞는 토큰 통과 · 공인 IP host 시작 거부 · `token` 이 `env:` 가 아니면 거부(FR-011) — tests/test_mcp_server.py
- [ ] T027 [US4] streamable HTTP 실행(uvicorn, 기본 127.0.0.1) · 토큰 검사 · `is_internal_address` 로 host 검사 — packages/da_app/da_app/mcp_server/server.py, packages/da_app/da_app/mcp_cli.py
- [ ] T028 [US4] `[mcp_server]` host · port · token 예시 · 사용설명서 절 — config/config.toml, report/CLI_사용설명서_20261219.md

## 의존 관계
- T001 · T002 → T010 · T011. T005 → T006, T007 → T008 (시험 → 구현).
- Phase 2 → Phase 3 → Phase 4. T019 → T020 → T021.
- T014 는 DA-014 정책 층이 있어야 함(없으면 Polish 뒤로).
- Phase 7 은 1단계 평가 보고서(T024) 뒤.
