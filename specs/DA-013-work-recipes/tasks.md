# Tasks: DA-013 업무 레시피 저장 · 재실행

- **Spec**: [spec.md](spec.md) · **Plan**: [plan.md](plan.md)
- **기준 커밋**: deepagent `dde0c46` · **백로그 ID**: DP-007 · **작성일**: 2026-12-22
- **MVP**: Phase 1~3(US1) — 레시피 읽기 · `recipe run` · 허용 도구 필터 · 목록 밖 거부. US1 만으로 독립 검증 가능(SC-001 · SC-002 · SC-004 · SC-005).
- **의존**: Phase 2 → 모든 스토리. US2 는 Phase 2 의 store 만 필요(US1 과 병렬 가능). US3 는 US1 뒤.
- **2단계**: 예약 실행(DA-011) · 웹 화면(DA-010)은 Phase 7. 남긴 것: SkillsMiddleware 로 모델이 레시피를 고르게 하기, 관리자 정책으로 레시피 폴더 잠금.
- **표기**: `[P]` 병렬 가능(다른 파일), `[USn]` 사용자 스토리. 시험을 구현보다 먼저.

## Phase 1: Setup
- [x] T001 deepagents 머리말 파서 재사용 · 자동 도구 이름 · chat 명령 자리 · PyYAML 조사, plan Phase 0 에 적음 — specs/DA-013-work-recipes/plan.md
- [x] T002 [P] `[recipes]` 절 예시 — config/config.toml
- [x] T003 [P] 예시 레시피 2개(읽기만 · 읽기 + hwpx 저장) — config/recipes/규정근거확인/SKILL.md · config/recipes/규정요약저장/SKILL.md

## Phase 2: Foundational
- [x] T004 시험 먼저: 레시피 읽기(머리말 · 본문 · 지문), 이름 검사(`/` · `..` · 숨김 거부), allowed-tools 없음 · 빈 값 거부, 크기 상한, 뒤 폴더 우선 — tests/test_recipes.py
- [x] T005 레시피 저장소 — packages/da_app/da_app/recipes/store.py
- [x] T006 시험 먼저: `allowed_tools` 가 있으면 메인 · researcher 도구가 그 목록과 같고, 없으면 지금과 같음(회귀), read_only 와 함께 쓰면 교집합 — tests/test_agent.py
- [x] T007 `settings["allowed_tools"]` 필터 · RECIPE_RULE `[bong][2026-12-22]` — packages/da_agent/da_agent/agent.py
- [x] T008 시험 먼저: 목록 밖 호출 → handler 안 부름 · 거부 문구 · ToolCallRecord(ok=False, reason) — tests/test_agent.py
- [x] T009 `RunGuard(allowed=…)` 거부 — packages/da_agent/da_agent/guard.py

## Phase 3: US1 — 이름으로 실행 · 목록 밖 거부 (P1) 🎯 MVP
- [x] T010 [US1] 시험 먼저: `recipe run` 이 레시피 도구만 가진 에이전트로 묻고, 꺼진 도구가 있으면 시작 안 함(종료 2), 쓰기 도구는 승인을 물음, chat `/recipe run` 뒤 다음 질문은 전체 도구 — tests/test_recipes.py
- [x] T011 [US1] `make_agent(allowed_tools=…, extra_rule=…)` — packages/da_app/da_app/app.py
- [x] T012 [US1] `recipe run` · chat `/recipe run` — packages/da_app/da_app/cli.py
- [x] T013 [P] [US1] runs 기록 `recipe` 칸 · history 표시 — packages/da_adapters/da_adapters/recorder.py · packages/da_app/da_app/history.py
- [x] T014 [US1] 시험: 레시피 본문의 "승인 없이 저장" 문구가 승인을 건너뛰지 못함(SC-004) — tests/test_recipes.py

## Phase 4: US2 — 목록 · 보기 (P2)
- [x] T015 [P] [US2] 시험 먼저: list(깨진 파일 "읽지 못함") · show — tests/test_recipes.py
- [x] T016 [P] [US2] `recipe list` · `show`, chat `/recipe list` — packages/da_app/da_app/cli.py

## Phase 5: US3 — 방금 한 일을 레시피로 저장 (P3)
- [x] T017 [US3] 시험 먼저: 실행 기록 → 초안 allowed-tools · 단계, 거절하면 파일 없음, 같은 이름 거부 — tests/test_recipes.py
- [x] T018 [US3] 초안 만들기 — packages/da_app/da_app/recipes/draft.py
- [x] T019 [US3] chat `/recipe save 이름`(초안 보이기 → 승인 → 사용자 레시피 폴더에 새 파일) — packages/da_app/da_app/cli.py

## Phase 6: Polish
- [x] T020 측정: 레시피 3종 × 5회 도구 집합 일관성(SC-003), 목록 밖 호출 흉내 10건(SC-002), 쓰기 레시피 5회 승인 없는 파일 0(SC-004) — tests/eval/measure_recipes.py · report/DA-013_측정자료_YYYYMMDD/
- [x] T021 [P] 사용설명서 레시피 절(파일 쓰는 법 · 예시 · 안전 규칙) — report/CLI_사용설명서_20261219.md
- [x] T022 [P] 평가 보고서 — report/업무레시피_평가보고서_20261223.md
- [x] T023 전체 시험 회귀(SC-005) · spec.md 머리말 상태 갱신 — specs/DA-013-work-recipes/spec.md

## Phase 7: 2단계 — 예약 · 웹 화면 (2026-12-24)
- [x] T024 시험 먼저: 저장 · 색인 · 문서중앙화 도구가 든 레시피는 예약 거부, 돌 때마다 다시 검사, 바뀐 파일 표시 — tests/test_schedule.py
- [x] T025 `schedule add --recipe` · `open_read_only_recipe` · 결과 md 의 레시피 줄 — packages/da_app/da_app/recipes/store.py · schedule_cli.py · schedule/
- [x] T026 시험 먼저: 레시피 목록 · 한 번 돌고 보통 질문으로 · 못 쓰는 레시피 거부 · 토큰 — tests/test_web.py
- [x] T027 `WebRecipes` · `GET /api/recipes` · 고르는 칸 — packages/da_app/da_app/web/
- [x] T028 실제 확인(웹 · 윈도우 예약) · 보고서 11절 · 사용설명서 4.16 · 4.17 — report/업무레시피_평가보고서_20261223.md
- [ ] T029 (남음) 모델이 레시피를 스스로 고르기 — 골라야 할 때만 고르는지 · 정답률이 떨어지지 않는지 먼저 잼
