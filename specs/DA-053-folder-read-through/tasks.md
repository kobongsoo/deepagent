# Tasks: 문서 전체 훑기 (DA-053)

- **스펙**: [spec.md](spec.md) · [plan.md](plan.md) · **기준 커밋**: deepagent `7fb1674` · **백로그 ID**: 없음
- `[P]` = 함께 할 수 있음. 시험을 먼저 쓴다.

## Phase 1: 준비

- [x] T001 읽는 방법 · 속도 · 한 번 더 확인의 효과 재기 — `DA-053_사전측정_20270102/measure_scan.py`
- [x] T002 새 패키지와 `[tools.survey]` 절, 값 검사 — `packages/da_tool_survey` · `pyproject.toml` · `requirements.txt` · `config/config.toml` · `da_app/config.py`
- [x] T003 [P] 시험 문서 만들기: 계약서 120건 세 벌, 못 읽는 파일 20건, 시키는 글 20건 — `tests/eval/survey_cases.py`

## Phase 2: 함께 쓰는 바탕

- [x] T004 시험: 묶기, 긴 문서 나누기와 겹침, 수의 합이 늘 전체와 같음 — `tests/test_survey.py`
- [x] T005 범위 → 문서 줄(색인 · 폴더, 같은 파일은 하나로) — `da_app/survey_desk.py`
- [x] T006 [P] 묶기 · 나누기 — `da_tool_survey/batches.py`
- [x] T007 [P] 옮긴 문장 확인 — `da_tool_survey/check.py`

## Phase 3: US1 빠짐없이 찾기 (P1) 🎯 MVP

- [x] T008 [US1] 시험: 번호를 글자로 준 답, 군말이 붙은 답, 원문에 없는 문장, 권한 없는 문서, 못 읽는 파일 — `tests/test_survey.py`
- [x] T009 [US1] 묶음 읽히기와 한 번 더 묻기 — `da_tool_survey/reader.py`
- [x] T010 [US1] 첫 줄 · 찾은 표 · 확인 필요 표 · 못 읽은 것 — `da_tool_survey/report.py`
- [x] T011 [US1] 도구와 지시문, 근거 번호 — `da_tool_survey/block.py` · `da_app/app.py`
- [x] T012 [US1] 권한 · 대량 열람 확인 · 실행 기록 — `da_app/survey_desk.py`

## Phase 4: US2 시작 확인 · 진행 · 멈춤 (P1) 🎯 MVP

- [x] T013 [US2] 시험: 20건째 멈춤, 시간 상한, 도는 중 다른 질문 — `tests/test_survey.py`
- [x] T014 [US2] 함께 돌리기 · 멈춤 · 상한 · 남은 시간 — `da_tool_survey/runner.py`
- [x] T015 [US2] [시작] 카드(웹 · 터미널)와 진행 막대, 훑기만 멈추는 [멈춤] — `da_tool_survey/block.py` · `da_core/soft_stop.py` · `da_app/web/session.py` · `web/static/app.js`
- [x] T016 [US2] 잰 속도 적어 두기, doctor 줄 — `da_app/survey_desk.py` · `da_app/doctor.py`
- [x] T017 [US1 · US2] 실제 모델로 SC-001 ~ SC-009 재고 평가 보고서 쓰기 — `tests/eval/measure_survey.py`
- [x] T018 [US1 · US2] 사용설명서 · 카드 · 기본으로 켤지 정하기
- [ ] T019 실제 폴더 하나로 써 보기 (SC-010) — **사용자 몫**

**여기까지가 MVP: 폴더를 말하면 끝까지 읽어 찾고, 읽은 수를 알린다.**

## Phase 5: US3 모으기 (P2)

- [ ] T020 [US3] 시험: 할 일 40개, 없는 칸은 빈칸 — `tests/test_survey.py`
- [ ] T021 [US3] 모으는 표와 엑셀 저장 — `da_tool_survey/reader.py` · `report.py`

## Phase 6: US4 기간 · 종류 (P2)

- [ ] T022 [US4] 시험: 해가 섞인 60건, 날짜를 모르는 문서 — `tests/test_survey.py`
- [ ] T023 [US4] 날짜 정하기(저장된 값 → 파일 이름 → 고친 날) — `da_tool_survey/plan_scope.py`
- [ ] T024 [US4] `search_docs` 에 같은 조건, 지금 검색 정답률이 그대로인지 재기 — `da_tool_rag/block.py`

## Phase 7: US5 이어 읽기 (P2)

- [ ] T025 [US5] 결과 저장(본인만 읽음 · 지우기)과 바뀐 것만 읽기 — `da_tool_survey/store.py`

## Phase 8: US6 가능성 높은 문서부터 (P2)

- [ ] T026 [US6] 범위의 문서 전부에 점수를 매길 수 있는지 확인(MongoDB · UNI-INDEX, 300건의 시간) — `plan.md` 결정 7 에 적기
- [ ] T027 [US6] 시험: 빠지는 문서 0건, 점수 없는 문서는 뒤로, 임베딩 서버가 없을 때 — `tests/test_survey.py`
- [ ] T028 [US6] 읽는 차례 정하기 — `da_tool_survey/order.py`
- [ ] T029 [US6] 도는 동안 찾은 표 늘리기("확인 중" 표시), 멈췄을 때의 글 — `da_tool_survey/runner.py` · `report.py` · `web/static/app.js`
- [ ] T030 [US6] SC-011 · SC-012 재기 — `tests/eval/measure_survey.py`

## Phase 9: US7 미리 읽어 두기 (P2, US5 뒤)

- [ ] T031 [US7] 물음 1개 · 3개 · 5개를 한 번에 물을 때의 시간과 찾은 비율 재기 (SC-015) → 한 번에 물을 수 정하기 — `tests/eval/measure_survey.py`
- [ ] T032 [US7] 시험: 바뀐 문서 · 새 문서 · 지운 문서, 물음 · 모델이 바뀜, 권한이 없어짐, 목록에 없는 물음, 도중에 멈춤 — `tests/test_survey.py`
- [ ] T033 [US7] 물음 목록과 어느 물음인지 고르기 — `da_tool_survey/presets.py`
- [ ] T034 [US7] 미리 읽기 · 저장한 답으로 답하기 — `da_tool_survey/runner.py` · `store.py` · `report.py`
- [ ] T035 [US7] 화면: 물음 적기, [미리 읽기] 허락, [새로 끝까지 읽기], 지우기 — `da_app/survey_desk.py` · `web/static`
- [ ] T036 [US7] SC-013 · SC-014 재기, 평가 보고서 · 사용설명서에 더하기

## Phase 10: US8 낱말로 먼저 찾기 (P1, MVP 바로 다음)

- [x] T037 낱말만으로 몇 건을 찾는지 재기 — `DA-053_사전측정_20270102/measure_words.py`
- [x] T038 [US8] 시험: 걸린 문서가 많아도 끊지 않음, 빈칸이 다른 낱말, 한 문서에 여러 곳, "적용하지 아니한다", 글을 못 꺼낸 문서, 나머지 이어 읽기와 수의 합, 낱말로 정할 수 없는 부탁 — `tests/test_survey.py`
- [x] T039 [US8] 낱말이 든 곳 찾기와 확인 — `da_tool_survey/words.py` · `reader.py`
- [x] T040 [US8] 도구에 낱말 인자와 지시문, 첫 줄, 나머지는 `continue_last` 로 — `da_tool_survey/block.py` · `report.py` · `survey.py`
- [x] T041 [US8] [나머지도 읽기] 단추(웹)와 글 안내(터미널) — `da_app/web/session.py` · `web/static/app.js`
- [x] T042 [US8] SC-016 ~ SC-018 재기, 평가 보고서 · 사용설명서에 더하기 — `tests/eval/measure_survey.py`

## 차례

T002 → T004 ~ T007 → US1 → US2 → T017. US3 · US4 · US6 은 서로 상관없다. US7 은 US5 의 저장 자리가 있어야 한다.
권하는 차례: MVP → **US8(대부분의 부탁이 몇 초에 끝남)** → US6(작고 바로 느껴짐) → US5 → US7 → US4 → US3.
