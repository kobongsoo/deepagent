# Tasks: 레시피 자동 만들기 · 시험 · 승인

- **Feature ID**: DA-044 · **스펙**: [spec-v4.md](spec-v4.md) · **계획**: [plan-v4.md](plan-v4.md)
- **작성일**: 2026-12-31 · **판**: v4 · **기준 커밋**: deepagent `d6468fe` · **백로그 ID**: 없음 (사용자 요청)
- **상태**: 1단계 구현 · 측정 끝 (58/62, 2026-12-31). 남음: T042 · T051 의 사람 확인, T056 · T057 은 2단계
- **v4 바뀐 점**: 워드 양식 채우기 작업 5개를 US3 에 더함
- **v3 바뀐 점**: 문서 템플릿(US3 · US4) 작업 15개를 더함. 다시 시험은 US5, 화면 레시피는 US6
- **v2 바뀐 점**: 웹 [레시피] 탭을 먼저 만들 범위에 넣음(T022 ~ T031)
- **MVP**: Phase 1 ~ 5 (US1 · US2 · US3 — 템플릿을 넣거나 없이, 터미널과 웹에서 만들고, 시험해 보고, 저장)

## Phase 1: Setup

- [x] T001 [P] 도구 결과 글을 어디서 모을지 정하기(`RunScope.hits` 에 없는 `read_document` 포함) — `packages/da_core/da_core/runscope.py`, `packages/da_agent/da_agent/guard.py`
- [x] T002 [P] 지어낸 요청 10개 · 맞는 레시피 10개 · 망가뜨린 레시피 20개와 지어낸 문서 — `tests/eval/recipe_maker_cases.json`

## Phase 2: Foundational

- [x] T003 [P] 시험 먼저: 판정 함수 7종의 통과 · 불합격 · 까닭 글 — `tests/test_recipe_maker.py`
- [x] T004 [P] 시험 먼저: 시험 중 임시 폴더 밖 파일 0, `create_document` 아닌 쓰기와 다른 폴더는 거절, 원래 설정은 그대로 — `tests/test_recipe_maker.py`
- [x] T005 시험 때만 도구 결과 글 모으기. 끄면 지시문 · 기록이 지금과 같음 — `packages/da_core/da_core/runscope.py`, `packages/da_agent/da_agent/agent.py`, `packages/da_agent/da_agent/guard.py`
- [x] T006 기준 종류 · 검사 함수 · 잠금 — `packages/da_app/da_app/recipes/maker/criteria.py`
- [x] T007 표본 하나 돌리기(임시 폴더 · 설정 사본 · 승인 함수) — `packages/da_app/da_app/recipes/maker/trial.py`
- [x] T008 표본별 판정과 까닭(판정 못 함 · 표본이 맞지 않음 가리기) — `packages/da_app/da_app/recipes/maker/judge.py`
- [x] T009 `[recipes.make]` 절과 값 검사 — `config/config.toml`, `packages/da_app/da_app/recipes/store.py`
- [x] T010 **판정기 먼저 재기**: 망가뜨린 20개 · 맞는 10개 × 2 (SC-001 · SC-002). 미달이면 US1 로 넘어가지 않고 판정을 고침 — `tests/eval/measure_recipe_maker.py`

## Phase 3: User Story 1 — 만들기 · 시험 · 승인의 바탕 (P1) 🎯 MVP

- [x] T011 [P] [US1] 시험 먼저: 물음 3개 이하, 정한 도구 밖이면 만들지 않음, 묻고 답하기 요청이면 권함, 비밀값 · 겹치는 이름 거부 — `tests/test_recipe_maker.py`
- [x] T012 [P] [US1] 시험 먼저: 고칠 때 기준 · 도구 · 이름이 바뀌지 않음, 문서 글과 마지막 확인용 결과가 모델에 가지 않음, 3번 뒤 멈춤 — `tests/test_recipe_maker.py`
- [x] T013 [P] [US1] 시험 먼저: 승인 전 레시피 폴더에 파일 0, 거절 · 터미널 아님 · Ctrl+C 도 0, 불합격이면 묻지 않음, AI 의견이 판정을 바꾸지 못함 — `tests/test_recipe_maker.py`
- [x] T014 [US1] 요청 → 초안 · 기준 · 물음, 단계 고치기 — `packages/da_app/da_app/recipes/maker/write.py`
- [x] T015 [US1] 참고 의견(사내 주소일 때만) — `packages/da_app/da_app/recipes/maker/judge.py`
- [x] T016 [US1] 흐름과 시간 상한 · 멈춤 — `packages/da_app/da_app/recipes/maker/flow.py`
- [x] T017 [US1] 등록: `SKILL.md` · `시험기준.yaml` · `시험결과.json` 을 새 폴더에 함께, 하나라도 실패하면 만든 것만 되돌림 — `packages/da_app/da_app/recipes/maker/record.py`, `packages/da_app/da_app/recipes/draft.py`
- [x] T018 [US1] `recipe make` · `/recipe make` 와 진행 줄 — `packages/da_app/da_app/cli.py`, `packages/da_app/da_app/recipe_cli.py`
- [x] T019 [US1] chat 에서 말로 시작하기(낱말 규칙 + 확인) — `packages/da_app/da_app/cli.py`
- [x] T020 [US1] 실행 이력에 `recipe_make` · `recipe_test` 로 남기기 — `packages/da_adapters/da_adapters/recorder.py`, `packages/da_app/da_app/history.py`
- [x] T021 [US1] 실측: 요청 10개(SC-003 · SC-004 · SC-005)와 사람 확인 — `tests/eval/measure_recipe_maker.py`

## Phase 4: User Story 2 — 웹 [레시피] 탭 (P1) 🎯 MVP

- [x] T022 [P] [US2] 시험 먼저: 꺼져 있으면 탭 · 길 없음, 토큰 없으면 거부, 단계가 맞지 않는 요청 409, 동시에 하나만 — `tests/test_recipe_web.py`
- [x] T023 [P] [US2] 시험 먼저: [저장] 전 파일 0, 합격한 글과 지문이 다르면 저장 거부(단추를 거치지 않은 요청도), 이름만 바꾸면 됨, 덮어쓰기 거부 — `tests/test_recipe_web.py`
- [x] T024 [P] [US2] 시험 먼저: 결과물은 번호로만 열리고 다른 파일은 열리지 않음, 직접 해 보기가 합격 여부를 바꾸지 않음, 새로 고침 뒤 같은 상태, 멈춤 · 버리기 — `tests/test_recipe_web.py`
- [x] T025 [US2] 흐름의 진행을 상태로 내보내기(단계 글 이어 쓰기 · 표본 상태 · 바뀐 줄) — `packages/da_app/da_app/recipes/maker/flow.py`
- [x] T026 [US2] `RecipeDesk` 와 길 — `packages/da_app/da_app/web/recipe_desk.py`, `packages/da_app/da_app/web/server.py`, `packages/da_app/da_app/cli.py`
- [x] T027 [US2] 탭 틀 · 말하기 · 물음 · 초안과 기준 고치기 — `packages/da_app/da_app/web/static/index.html`, `recipe.js`, `app.css`
- [x] T028 [US2] 시험 진행 줄 · 바뀐 단계 · 결과물 보기 · 직접 해 보기 — `packages/da_app/da_app/web/static/recipe.js`
- [x] T029 [US2] [저장] · [버리기] · [채팅에서 쓰기] — `packages/da_app/da_app/web/static/recipe.js`, `app.js`
- [x] T030 [US2] 채팅에서 "레시피 만들어줘" 라고 하면 [레시피] 탭으로 갈지 묻기 — `packages/da_app/da_app/web/session.py`, `static/app.js`
- [x] T031 [US2] 실제 브라우저로 확인: 3개를 끝까지(SC-007), 보이는 데 걸린 시간(SC-008), 좁은 창 · 어두운 화면, 화면 캡처 — `specs/DA-044-recipe-maker/images/`

## Phase 5: User Story 3 — 문서 템플릿 (P1) 🎯 MVP

- [x] T032 [P] [US3] 지어낸 템플릿 문서 20개와 사람이 적은 항목, 문서마다 표시해 둔 옛 값 5개 — `tests/eval/recipe_maker_cases.json`, `tests/eval/make_template_samples.py`
- [x] T033 [P] [US3] 시험 먼저: 네 방법이 같은 뼈대를 냄, 본문 글이 레시피와 레시피를 쓰는 모델의 입력에 없음(항목 찾기 한 번만 예외), 모델이 지어낸 항목은 버림, 항목을 못 찾으면 못 찾았다고 함 — `tests/test_recipe_template.py`
- [x] T034 [P] [US3] 시험 먼저: 허락하지 않은 위치 · `..` · 링크 거부, 올린 파일이 지워짐(양식은 저장 · 버리기 때), 크기 · 형식 · 암호 문서, 내 템플릿 덮어쓰기 거부 — `tests/test_recipe_template.py`
- [x] T035 [US3] 뼈대 뽑기(절 제목 → 모델 + 원문 대조), 직접 적은 글 읽기 — `packages/da_app/da_app/recipes/maker/template.py`
- [x] T036 [US3] 고르기 · 위치(파일 · 폴더) · 내 템플릿 저장. 위치 검사는 `FileFinder` 를 다시 씀 — `packages/da_app/da_app/recipes/maker/template.py`
- [x] T037 [US3] 확인한 구성을 단계와 필수 제목에 넣기, 옛 값 기준(old_value) — `packages/da_app/da_app/recipes/maker/write.py`, `packages/da_app/da_app/recipes/maker/criteria.py`
- [x] T038 [P] [US3] 시험 먼저: 워드 양식의 칸 밖이 바이트까지 같음, 쪼개진 칸 · 표 · 머리말 · 글상자, 여러 줄, 매크로 · 변경 추적 · `.doc` 거절, 값이 글자로만 들어감, `.docx` 를 막은 정책에서 워드 양식 저장이 거부됨 — `tests/test_docx_template.py`
- [x] T039 [US3] 칸 찾기 · 바꿀 자리 넣기를 함께 쓰는 부품으로 옮기기. 한글 양식 결과가 바이트까지 같은지 확인 — `packages/da_tool_document/da_tool_document/template_parts.py`, `packages/da_tool_document/da_tool_document/hwpx_template.py`
- [x] T040 [US3] 워드 양식 채우기 — `packages/da_tool_document/da_tool_document/docx_template.py`
- [x] T041 [US3] 양식 목록 · 저장 도구가 `.docx` 양식을 받고 양식의 형식으로만 저장, 정책 검사도 양식의 실제 형식으로, 설정 설명 — `packages/da_core/da_core/arg_policy.py`, `packages/da_tool_document/da_tool_document/template_store.py`, `packages/da_tool_document/da_tool_document/create_block.py`, `config/config.toml`
- [ ] T042 [US3] 워드 양식 실측 20개(SC-012) — `tests/eval/measure_docx_template.py` (잰 것은 끝남. **남음**: 사람이 워드에서 5개 열어 보기)
- [x] T043 [US3] `{{칸}}` 양식: 레시피 폴더의 `양식.hwpx` · `양식.docx` 를 설정 사본에 더해 실행 — `packages/da_app/da_app/recipes/store.py`, `packages/da_app/da_app/app.py`, `packages/da_app/da_app/recipes/maker/record.py`
- [x] T044 [US3] `recipe make --template` — `packages/da_app/da_app/cli.py`, `packages/da_app/da_app/recipe_cli.py`
- [x] T045 [US3] 웹 길 다섯 개 — `packages/da_app/da_app/web/recipe_desk.py`
- [x] T046 [US3] 웹 화면: 다섯 가지 고르기, 끌어다 놓기, 폴더 목록, 구성 고치기(더하기 · 지우기 · 순서) — `packages/da_app/da_app/web/static/recipe.js`, `index.html`, `app.css`
- [x] T047 [US3] 실측: SC-009 · SC-010, 실제 브라우저에서 네 방법과 없음을 한 번씩 — `tests/eval/measure_recipe_maker.py`

## Phase 6: User Story 4 — 한글 · 워드 문서를 양식으로 바꾸기 (P2)

- [x] T048 [P] [US4] 시험 먼저: 칸 밖 XML 이 원본과 같음, 옛 본문 0, 확실하지 않으면 바꾸지 않음 — `tests/test_recipe_template.py`
- [x] T049 [US4] 항목 아래 본문을 칸으로 바꾸기 — `packages/da_app/da_app/recipes/maker/form_maker.py`, `packages/da_tool_document/da_tool_document/template_parts.py`
- [x] T050 [US4] 칸이 될 글 · 남을 글 확인 화면 — `packages/da_app/da_app/web/recipe_desk.py`, `static/recipe.js`
- [ ] T051 [US4] 실측 20개(SC-011) — `tests/test_form_maker.py` (잰 것은 끝남. **남음**: 사람이 한글 · 워드에서 열어 보기)

## Phase 7: User Story 5 — 다시 시험 (P2)

- [x] T052 [P] [US5] 시험 먼저: 종료 코드, 레시피를 고치지 않음, 지문이 다르면 "시험한 뒤 바뀜", 화면 · 프로그램 레시피는 시작하지 않음 — `tests/test_recipe_maker.py`
- [x] T053 [US5] `recipe test` · `/recipe test`, 손으로 쓴 레시피의 기준 처음 정하기 — `packages/da_app/da_app/recipe_cli.py`, `packages/da_app/da_app/recipes/maker/flow.py`
- [x] T054 [US5] `recipe list` 의 시험 상태 — `packages/da_app/da_app/recipes/store.py`, `packages/da_app/da_app/recipe_cli.py`
- [x] T055 [US5] 탭의 내 레시피 목록과 [시험] — `packages/da_app/da_app/web/recipe_desk.py`, `static/recipe.js`

## Phase 8: User Story 6 — 화면 · 프로그램 레시피, 바깥 저장 (P3, 2단계)

- [ ] T056 [US6] 누르지 않고 "여기서 할 일" 만 보이는 시험 방법 정하기(DA-026 · DA-029 · DA-038) — 새 판 스펙
- [ ] T057 [US6] 문서중앙화 저장이 든 레시피의 시험 방법 정하기(DA-005) — 새 판 스펙

## Phase 9: Polish

- [x] T058 [P] 안전장치를 하나씩 빼 보아 시험이 실패하는지 확인(임시 폴더 · 승인 조건 · 기준 잠금 · 저장 지문 · 마지막 확인용 · 문서 글 빼기 · 템플릿 본문 빼기 · 위치 검사 · 덮어쓰기 막기)
- [x] T059 [P] 끈 채로 지시문 · 도구 목록이 같은지 대조(SC-006), 전체 시험
- [x] T060 평가 보고서와 기본값 결정 — `specs/DA-044-recipe-maker/레시피만들기_평가보고서_YYYYMMDD.md`
- [x] T061 [P] 사용 설명서, 전체 설명서에 한 절 — `specs/DA-044-recipe-maker/레시피만들기_사용설명서_YYYYMMDD.md`(웹 화면 캡처 포함), `report/CLI_사용설명서_20261219.md`
- [x] T062 [P] 카드 확인과 `spec-v4.md` 머리말 상태 — `specs/wiki/DA-044-recipe-maker.md`

## 의존 관계

- T001 → T005 → T007 → T008. T003 → T006. T002 · T008 → **T010 을 통과해야 US1**.
- T014 ~ T017 → T018 → T019. T021 은 T018 · T020 뒤.
- US2 는 T016 · T017 뒤에 시작할 수 있다. T025 → T026 → T027 → T028 → T029 → T031.
- US3: T035 → T036 → T037 은 T014 뒤 바로 할 수 있다. 워드 양식(T038 → T039 → T040 → T041 → T042)은 다른 작업과 따로 먼저 할 수 있다. T043 은 T017 · T041 뒤, T045 → T046 은 T027 뒤, T047 은 맨 끝.
- US4 는 T043 · T046 뒤. US5 는 US1 뒤, 그 탭 작업은 T026 뒤. US6 은 2단계.

## 합계

- 작업 62개 (MVP 47개).
