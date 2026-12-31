# Tasks: 레시피 자동 만들기 · 시험 · 승인

- **Feature ID**: DA-044 · **스펙**: [spec.md](spec.md) · **계획**: [plan.md](plan.md)
- **작성일**: 2026-12-31 · **기준 커밋**: deepagent `d6468fe` · **백로그 ID**: 없음 (사용자 요청)
- **상태**: 시작 전 (0/34)
- **MVP**: Phase 1 ~ 3 (US1 — 터미널에서 만들고, 시험하고, 승인해서 등록)

## Phase 1: Setup

- [ ] T001 [P] 도구 결과 글을 어디서 모을지 정하기(`RunScope.hits` 에 없는 `read_document` 포함) — `packages/da_core/da_core/runscope.py`, `packages/da_agent/da_agent/guard.py`
- [ ] T002 [P] 지어낸 요청 10개 · 맞는 레시피 10개 · 망가뜨린 레시피 20개와 지어낸 문서 — `tests/eval/recipe_maker_cases.json`

## Phase 2: Foundational

- [ ] T003 [P] 시험 먼저: 판정 함수 7종의 통과 · 불합격 · 까닭 글 — `tests/test_recipe_maker.py`
- [ ] T004 [P] 시험 먼저: 시험 중 임시 폴더 밖 파일 0, `create_document` 아닌 쓰기와 다른 폴더는 거절, 원래 설정은 그대로 — `tests/test_recipe_maker.py`
- [ ] T005 시험 때만 도구 결과 글 모으기. 끄면 지시문 · 기록이 지금과 같음 — `packages/da_core/da_core/runscope.py`, `packages/da_agent/da_agent/agent.py`, `packages/da_agent/da_agent/guard.py`
- [ ] T006 기준 종류 · 검사 함수 · 잠금 — `packages/da_app/da_app/recipes/maker/criteria.py`
- [ ] T007 표본 하나 돌리기(임시 폴더 · 설정 사본 · 승인 함수) — `packages/da_app/da_app/recipes/maker/trial.py`
- [ ] T008 표본별 판정과 까닭(판정 못 함 · 표본이 맞지 않음 가리기) — `packages/da_app/da_app/recipes/maker/judge.py`
- [ ] T009 `[recipes.make]` 절과 값 검사 — `config/config.toml`, `packages/da_app/da_app/recipes/store.py`
- [ ] T010 **판정기 먼저 재기**: 망가뜨린 20개 · 맞는 10개 × 2 (SC-001 · SC-002). 미달이면 US1 로 넘어가지 않고 판정을 고침 — `tests/eval/measure_recipe_maker.py`

## Phase 3: User Story 1 — 만들기 · 시험 · 승인 (P1) 🎯 MVP

- [ ] T011 [P] [US1] 시험 먼저: 물음 3개 이하, 정한 도구 밖이면 만들지 않음, 묻고 답하기 요청이면 권함, 비밀값 · 겹치는 이름 거부 — `tests/test_recipe_maker.py`
- [ ] T012 [P] [US1] 시험 먼저: 고칠 때 기준 · 도구 · 이름이 바뀌지 않음, 문서 글과 마지막 확인용 결과가 모델에 가지 않음, 3번 뒤 멈춤 — `tests/test_recipe_maker.py`
- [ ] T013 [P] [US1] 시험 먼저: 승인 전 레시피 폴더에 파일 0, 거절 · 터미널 아님 · Ctrl+C 도 0, 불합격이면 묻지 않음, AI 의견이 판정을 바꾸지 못함 — `tests/test_recipe_maker.py`
- [ ] T014 [US1] 요청 → 초안 · 기준 · 물음, 단계 고치기 — `packages/da_app/da_app/recipes/maker/write.py`
- [ ] T015 [US1] 참고 의견(사내 주소일 때만) — `packages/da_app/da_app/recipes/maker/judge.py`
- [ ] T016 [US1] 흐름과 시간 상한 · 멈춤 — `packages/da_app/da_app/recipes/maker/flow.py`
- [ ] T017 [US1] 등록: `SKILL.md` · `시험기준.yaml` · `시험결과.json` 을 새 폴더에 함께, 하나라도 실패하면 만든 것만 되돌림 — `packages/da_app/da_app/recipes/maker/record.py`, `packages/da_app/da_app/recipes/draft.py`
- [ ] T018 [US1] `recipe make` · `/recipe make` 와 진행 줄 — `packages/da_app/da_app/cli.py`, `packages/da_app/da_app/recipe_cli.py`
- [ ] T019 [US1] chat 에서 말로 시작하기(낱말 규칙 + 확인) — `packages/da_app/da_app/cli.py`
- [ ] T020 [US1] 실행 이력에 `recipe_make` · `recipe_test` 로 남기기 — `packages/da_adapters/da_adapters/recorder.py`, `packages/da_app/da_app/history.py`
- [ ] T021 [US1] 실측: 요청 10개(SC-003 · SC-004 · SC-005)와 사람 확인 — `tests/eval/measure_recipe_maker.py`

## Phase 4: User Story 2 — 다시 시험 (P2)

- [ ] T022 [P] [US2] 시험 먼저: 종료 코드, 레시피를 고치지 않음, 지문이 다르면 "시험한 뒤 바뀜", 화면 · 프로그램 레시피는 시작하지 않음 — `tests/test_recipe_maker.py`
- [ ] T023 [US2] `recipe test` · `/recipe test`, 손으로 쓴 레시피의 기준 처음 정하기 — `packages/da_app/da_app/recipe_cli.py`, `packages/da_app/da_app/recipes/maker/flow.py`
- [ ] T024 [US2] `recipe list` 의 시험 상태 — `packages/da_app/da_app/recipes/store.py`, `packages/da_app/da_app/recipe_cli.py`

## Phase 5: User Story 3 — 웹 화면 (P2)

- [ ] T025 [P] [US3] 시험 먼저: [등록] 전 파일 0, [그만], 결과물 보기는 시험 폴더 안의 것만 — `tests/test_recipe_maker.py`
- [ ] T026 [US3] 만들기 길과 진행 이벤트 — `packages/da_app/da_app/web/recipe_maker.py`, `packages/da_app/da_app/web/server.py`
- [ ] T027 [US3] [새로 만들기] · 물음 · 기준 · 결과 카드 — `packages/da_app/da_app/web/static/app.js`, `index.html`, `app.css`

## Phase 6: User Story 4 — 화면 · 프로그램 레시피, 바깥 저장 (P3, 2단계)

- [ ] T028 [US4] 누르지 않고 "여기서 할 일" 만 보이는 시험 방법 정하기(DA-026 · DA-029 · DA-038) — 새 판 스펙
- [ ] T029 [US4] 문서중앙화 저장이 든 레시피의 시험 방법 정하기(DA-005) — 새 판 스펙

## Phase 7: Polish

- [ ] T030 [P] 안전장치를 하나씩 빼 보아 시험이 실패하는지 확인(임시 폴더 · 승인 조건 · 기준 잠금 · 마지막 확인용 · 문서 글 빼기 · 덮어쓰기 막기)
- [ ] T031 [P] 끈 채로 지시문 · 도구 목록이 같은지 대조(SC-006), 전체 시험
- [ ] T032 평가 보고서와 기본값 결정 — `specs/DA-044-recipe-maker/레시피만들기_평가보고서_YYYYMMDD.md`
- [ ] T033 [P] 사용 설명서, 전체 설명서에 한 절 — `specs/DA-044-recipe-maker/레시피만들기_사용설명서_YYYYMMDD.md`, `report/CLI_사용설명서_20261219.md`
- [ ] T034 [P] 카드 확인과 `spec.md` 머리말 상태 — `specs/wiki/DA-044-recipe-maker.md`

## 의존 관계

- T001 → T005 → T007 → T008. T003 → T006. T002 · T008 → **T010 을 통과해야 US1**.
- T014 ~ T017 → T018 → T019. T021 은 T018 · T020 뒤.
- US2 · US3 은 US1 뒤이고 서로 나란히 할 수 있다. US4 는 2단계.

## 합계

- 작업 34개 (MVP 21개).
