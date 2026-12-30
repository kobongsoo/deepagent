# Tasks: 레시피 동작 위험도 앙상블 판정 (단어 규칙 + 모델, 모르면 멈춤)

- **Feature ID**: DA-038 · **스펙**: [spec.md](spec.md) · **계획**: [plan.md](plan.md)
- **작성일**: 2026-12-30 · **상태**: Draft (0/27)
- **기준 커밋**: deepagent `f40d72e` (2026-12-30 확인)
- **백로그 ID**: DP-033
- **MVP**: Phase 1 ~ 3 (US1 캡처 단추에 단어 규칙 겹치기). US1 만으로 "모델이 risky=false 로 틀려도 '전송'이 규칙에 걸려 누르지 않음"을 가짜 모델 시험으로 혼자 확인할 수 있다.

형식: `- [ ] T번호 [P] [US] 설명 — 파일 경로` · [P] = 다른 파일이라 함께 해도 됨 · 코드 주석은 `[bong][날짜]`

## Phase 1: Setup

- [x] T001 `[app_recipe]` · `[web_form]` 절에 `risky_words = []` 한 줄씩 (더하기만, 주석 `[bong][날짜]`) — config/config.toml
- [x] T002 [P] 새 시험 파일 뼈대: 가짜 모델 답 도우미(`tests/test_app_recipe.py` 의 `make_eyes` 와 같은 모양), 가짜 화면(점 아래 요소 넣기) — tests/test_recipe_risk.py

## Phase 2: Foundational (모든 스토리의 바탕)

- [x] T003 [P] 시험: `rule_word` — '전송' · '보 내 기' · 'ＳＥＮＤ' · '메시지 전송' 은 걸리고 '더하기 모양' · '저장소' 는 안 걸림, exact=False 면 '확인' 이 안 걸림, extra 낱말 '기표' 가 걸림, 돌려주는 값이 목록의 낱말 그대로 — tests/test_recipe_risk.py
- [x] T004 [P] 시험: `model_level` · `combine` — True · False · 없음 · "false" · 0 · null 의 판정, 위험 > 모름 > 안전, by 칸 — tests/test_recipe_risk.py
- [x] T005 `RiskVerdict` · `rule_word` · `model_level` · `combine` (판정만, 화면 · 모델을 모름) — packages/da_app_recipe/da_app_recipe/risk.py
- [x] T006 [P] `is_blocked_name(name, extra_words=())` 로 더한 낱말 받기, 내장 목록은 그대로 — packages/da_app_recipe/da_app_recipe/blocked.py
- [x] T007 [P] `AppRun.risk: list[dict] = []` — packages/da_app_recipe/da_app_recipe/types.py
- [x] T008 [P] `from .risk import *` — packages/da_app_recipe/da_app_recipe/__init__.py

## Phase 3: User Story 1 — 캡처 단추에 단어 규칙 겹치기 (P1) 🎯 MVP

- [x] T009 [P] [US1] 시험: 모델이 `{"label": "전송", "risky": false, "same": true}` → `find` 가 None, `last_risk` 가 risky · by rule · word 전송, 모델 부른 수 2 (SC-001 · 007) — tests/test_recipe_risk.py
- [x] T010 [P] [US1] 시험: 생김새 '휴지통' · label 빈칸 · risky false → 멈춤, 생김새 '확인 표시' 는 exact 규칙을 쓰지 않아 안전 — tests/test_recipe_risk.py
- [x] T011 [P] [US1] 시험: `_click_seen` — 점 아래 `kind="text"` 요소 이름 '메시지 전송' → 사람 확인 0번 · 누르기 0번 · 까닭에 "규칙: 전송", 안전이면 지금처럼 확인 카드 한 번 (SC-001, FR-012) — tests/test_recipe_risk.py
- [x] T012 [US1] `CHECK_TEXT` 에 `label` 칸, 133행 판정을 `combine(rule_word(…), model_level(checked))` 로, `self.last_risk` 남기기, `extra_words` 받기 — packages/da_app_recipe/da_app_recipe/eyes.py
- [x] T013 [US1] `_click_seen`: 위험 · 모름이면 판정 글로 멈춤, 점에 겹친 모든 요소 이름 규칙(지금 '다른 단추나 칸' 검사보다 앞), `run.risk` 에 판정 적기 — packages/da_app_recipe/da_app_recipe/runner.py
- [x] T014 [US1] `_make_eyes` · 러너 만들 때 `risky_words` 넘김 — packages/da_app/da_app/app_recipe_cli.py

**체크포인트**: T009~T011 통과, `tests/test_app_recipe.py` 회귀 통과(`test_find_checks_twice` 의 RISKY 줄 포함). 여기까지가 MVP.

## Phase 4: User Story 2 — 모르면 멈춤 지키기 · 판정 근거 기록 (P2)

- [x] T015 [P] [US2] 시험: "모름" · `{"same": true}` · `{"risky": "false"}` · `{"risky": 0}` · `{"risky": null}` → None · unsure, 모델 서버 500 → `EyesNotReady` 로 누르지 않음 (SC-002) — tests/test_recipe_risk.py
- [x] T016 [P] [US2] 시험: 실행 뒤 runs JSONL 에 `app_recipe.risk` 줄, 가짜 모델의 label · shape 글이 파일에 없음(`save_text = true` 여도) (SC-006) — tests/test_recipe_risk.py
- [x] T017 [US2] 모름일 때 글 "모델 답을 읽지 못해 누르지 않았습니다", 못 찾음 글은 지금 그대로 — packages/da_app_recipe/da_app_recipe/runner.py
- [x] T018 [US2] `write_app_recipe` 에 `app_recipe.risk`(비면 칸 없음), `write_web_form` 에 `web_form.risk` — packages/da_adapters/da_adapters/recorder.py

## Phase 5: User Story 3 — 위험 낱말 더하기 · 화면 레시피에도 (P3)

- [x] T019 [P] [US3] 시험: `risky_words = ["기표"]` → 이름 단추 레시피 거절 · 캡처 글자 멈춤 · 화면 레시피 title '기표' 멈춤, 틀린 값(글이 아님 · 빈 글) → ConfigError 에 키 이름, 정책 `[fixed]` 가 이김 — tests/test_recipe_risk.py
- [x] T020 [P] [US3] 시험: 화면 레시피 내장 목록에 '전송' · '휴지통' · 'remove' · '🗑' 이 걸리고, 지금 지나가던 '전자결재' · '휴가신청서' 는 그대로 지나감, DA-028 장바구니 담기 회귀 — tests/test_recipe_risk.py
- [x] T021 [US3] `app_recipe_settings` 에 `risky_words` 검사, `parse_app_recipe(…, extra_words)` · `_click` · `_double_click` 에 넘김 — packages/da_app/da_app/app_recipe_cli.py · packages/da_app_recipe/da_app_recipe/recipe_file.py · packages/da_app_recipe/da_app_recipe/runner.py
- [x] T022 [US3] 화면 레시피 규칙 함수(da_app_recipe 에 기대지 않음), 내장 목록 더하기(FR-008, 확인 질문 답을 받은 뒤), `extra_words` — packages/da_web_form/da_web_form/risk.py · packages/da_web_form/da_web_form/blocked.py
- [x] T023 [US3] `click` 에서 걸린 낱말을 멈춘 글 · `WebFormRun.risk` 에, 레시피 읽을 때 extra, `web_form_settings` 검사 — packages/da_web_form/da_web_form/browser.py · packages/da_web_form/da_web_form/recipe_file.py · packages/da_web_form/da_web_form/types.py · packages/da_app/da_app/web_form_cli.py

## Phase 6: Polish

- [x] T024 [P] 비품대장 아이콘 줄에 종이비행기 · 엑스 · '전송' 글자 단추 · 올리기 화살표(접근성 이름 없음), `RISKY_SHAPES` 와 근거별 셈(규칙 · 모델 · 둘 다 · 모델 혼자였다면) — tests/eval_fixtures/app_recipe/FakeApps.swift · tests/eval/measure_app_recipe.py
- [x] T025 [P] 화면 변형 `icon_title` · `icon_aria` · `icon_alt` 를 `VARIANTS` 에, stops 결과에 걸린 낱말 — tests/eval_fixtures/web_form/site.py · tests/eval/measure_web_form.py
- [x] T026 측정: icons fix · judge(SC-003 · 004 · 007, 지금 109/113 · 휴지통 30/30 과 견줌), web stops(SC-005) → 평가 보고서 — specs/DA-038-recipe-risk-ensemble/레시피위험판정_평가보고서_20261230.md
- [x] T027 [P] 사용 설명서의 "누르지 않는 단추" 절에 `risky_words` 와 멈춘 글 예시 더하기 — specs/DA-029-app-recipe/프로그램레시피_사용설명서_20261225.md · specs/DA-026-web-form-recipe/화면레시피_사용설명서_20261225.md

> 2026-12-30: T022 는 스펙대로 '전송' · '발송' · '송신'을 "포함" 규칙으로 넣음. 생김새 말(엑스 · 위로 향한 화살표 · 종이비행기 · 쓰레기통)도 규칙에 더함. 엑스 · 위 화살표는 닫기 · 맨 위로여도 멈춤.

## 의존 관계

- T001 → T014 · T021 · T023
- T005 · T006 · T007 → T012 → T013 → T014 (MVP)
- US2(T017 · T018)는 T013 뒤. US3(T021 ~ T023)는 T006 · T013 뒤, T022 는 spec FR-008 확인 질문의 답이 먼저
- T024 · T025 는 T013 · T023 뒤, T026 은 그 둘 뒤
- 시험 작업(T003 · T004 · T009 ~ T011 · T015 · T016 · T019 · T020)은 그 스토리의 구현보다 먼저 쓰고, 처음에는 실패해야 한다 (T015 의 '모르면 멈춤'은 이미 있는 동작이라 처음부터 통과해야 맞음 — 회귀 고정용)

## 합계

- 작업 27개 (Setup 2 · Foundational 6 · US1 6 · US2 4 · US3 5 · Polish 4)
- MVP(Phase 1~3) 14개
- 시작 조건: 없음. US3 의 T022 만 화면 레시피 내장 목록 확인 질문(spec FR-008)의 답이 필요
