# Tasks: DA-029 프로그램 레시피

- **Spec**: [spec.md](spec.md) · **Plan**: [plan.md](plan.md) · **작성일**: 2026-12-25 · **기준 커밋**: `0c82eb6` · **백로그 ID**: 없음

## Phase 0: 먼저 확인
- [X] T001 길 비교 (명령줄 · 이름 · 캡처, 맥 · 윈도우, 권한) — 검토 보고서(공개하지 않음)
- [X] T002 작은 실험: 창 읽기 · 창 하나 찍기, 이름 없는 그림 단추 찾기 (고치기용 화면 20장)

## Phase 1: 바탕
- [X] T003 패키지 뼈대 · 자료 모양 · 의존 규칙 — packages/da_app_recipe/ · requirements.txt
- [X] T004 [US2] 막을 이름과 다루지 않는 프로그램 — blocked.py
- [X] T005 단계표 읽기 · 차례 검사 — recipe_file.py
- [X] T006 [US4] 새 글 파일 — files.py
- [X] T007 지어낸 프로그램 둘과 바꾼 화면 — tests/eval_fixtures/app_recipe/

## Phase 2: US1 · US2 (P1) 🎯 MVP
- [X] T008 맥 창 읽기 · 누르기 · 값 넣기 — mac/cf.py · mac/screen.py
- [X] T009 단계 실행과 멈춤 — runner.py · finder.py
- [X] T010 확인 카드, 값 찾기, 시작하는 길 막기, 기록 — card.py · da_app/app_recipe_cli.py · cli.py · doctor.py · history.py · recorder.py
- [X] T011 화면이 잠겨 있으면 알아듣게 멈춤 — mac/screen.py

## Phase 3: US3 · US4 (P2)
- [X] T012 [US3] 캡처로 확인하기 · 그림 단추 찾기 — eyes.py
- [X] T013 [US4] 코드 편집기는 열기와 확인만 — app_recipe_cli.py

## Phase 4: 측정과 문서
- [X] T014 측정 — tests/eval/measure_app_recipe.py · 측정자료(공개하지 않음)
- [X] T015 평가 보고서 · 사용설명서 · 실행 영상

## 다음 단계 (이번에 하지 않음)
- [ ] T016 윈도우 11: 창 읽기(DA-025의 UIA)를 다시 쓰고, 누르기 · 값 넣기를 더함
- [ ] T017 **(사용자가 확인)** 실제로 쓸 프로그램의 이용약관과 회사 규정
- [ ] T018 실제 업무 프로그램 하나로 사람이 지켜보며 시험
- [X] T019 웹 화면에서 시작 (2026-12-27): 확인 카드 · 물음 · 멈춤, 쓸 수 없는 까닭 보이기 — web/web_form.py · web/recipes.py · tests/test_app_recipe_web.py
- [X] T023 캡처 앞에서 마우스 화살표 치우기: 말풍선이 글을 가려 멈추던 것 — runner.py `_picture`
- [X] T021 카카오톡(맥) 레시피 둘: 나와의 채팅에 글 넣기는 실제로 확인. 친구는 검색까지만 확인 — 레시피/카카오톡나에게쓰기 · 카카오톡글쓰기
- [ ] T022 **(사용자가 상대를 정함)** 친구 대화창을 열어 글 넣기까지 확인
- [ ] T020 못 채운 목표: 비슷한 이름을 `look`이 구별하지 못함(SC-005), 그림 단추의 틀린 자리 1개(SC-004). 고치면 새 판정 화면으로 다시 잼
