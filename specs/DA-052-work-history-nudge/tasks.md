# Tasks: 하던 일 챙기기 (DA-052)

- **스펙**: [spec.md](spec.md) · [plan.md](plan.md) · **기준 커밋**: deepagent `d5bdd2f` · **백로그 ID**: 없음
- `[P]` 는 함께 할 수 있는 일
- **먼저 있어야 하는 것**: DA-050 Phase 2 (챙김 바탕 T005 ~ T012)

## Phase 1: Setup

- [x] T001 패키지 뼈대와 설정 절, 정책으로 잠기는지 — `packages/da_worklog` · `config/config.toml` · `da_app/config.py`
- [x] T002 [P] 지어낸 석 달 기록 만들기. 규칙을 짤 때 보는 1벌과 나중에 볼 3벌을 나눔 — `tests/eval/worklog_cases.py`

## Phase 2: Foundational — 작업 장부

- [x] T003 시험: 개인정보 가림 · 답과 화면 값이 안 들어감 · 본인만 읽기 · 지운 뒤 파일에 안 남음 — `tests/test_worklog_store.py`
- [x] T004 장부 적기 · 찾기 · 지우기 — `da_worklog/store.py`
- [x] T005 실행 결과를 한 일로 바꾸기 (시험 먼저: 승인 · 거절 · 가림 승인 · 오류 · 상한 · 멈춤) — `da_worklog/entry.py`
- [x] T006 웹 · 터미널 · 화면 레시피 · 프로그램 레시피에서 적기, 실패해도 일은 계속 — `web/session.py` · `cli.py` · `web_form_cli.py` · `app_recipe_cli.py`

## Phase 3: US1 안 끝난 일 (P1) 🎯 MVP

- [x] T007 [US1] 시험: 규칙 표의 줄마다 알림 · 안 알림 한 쌍 — `tests/test_worklog_unfinished.py`
- [x] T008 [US1] 같은 일인지 보기, 지어낸 짝 100개로 문턱 정하기 — `da_worklog/same_work.py`
- [x] T009 [US1] 안 끝난 일 찾기, 파일에서 남은 표시 다시 세기 — `da_worklog/unfinished.py`
- [x] T010 [US1] 하루 한 번 살펴 카드로 넘기기 — `da_app/care_tick.py`
- [x] T011 [US1] [이어서 하기]: 입력창에 넣기 · 파일 붙이기 (저절로 안 보내는지 시험) — `web/worklog.py` · `static/worklog.js`

## Phase 4: US2 보고 지우기 · US4 물어보기 · US6 웹 (P1) 🎯 MVP

- [x] T012 [US2] 켤 때 허락받기, [한 일] 목록 · 하나 지우기 · 모두 지우기 — `web/worklog.py` · `static/worklog.js`
- [x] T013 [P] [US2] `deepagent work on/off/list/clear` — `da_app/worklog_cli.py`
- [x] T014 [US2] 이번 대화는 적지 않기 — `web/session.py`
- [x] T015 [US1 · US2] SC-001 · SC-004 ~ SC-006 재기 — `tests/eval/measure_worklog.py`

- [x] T020 [US4] 읽기 도구 `find_my_work` (평소 채팅 · 예약 · MCP 에 안 나오는지 시험) — `da_worklog/block.py`
- [x] T026 [US4] 레시피 둘 — `레시피/하던일확인/SKILL.md` · `레시피/한주정리/SKILL.md`
- [x] T027 [US6] [챙김] 탭의 [한 일]: 찾기 · 거르기 · [지금 살펴보기] · [이번 대화는 기억 안 함] — `static/worklog.js` · `index.html`
- [x] T028 [US4] 부르는 말 40개로 맞는 레시피가 불리는지, `문서초안작성` 과 안 겹치는지 (SC-008) — `tests/test_worklog_recipes.py`
- [x] T029 [US6] 석 달치 연습 기록 · 시계, 진짜 장부와 안 섞이는지 — `web/practice.py` · `scripts/web_practice.py`
- [x] T030 [US6] 브라우저로 시험 차례를 해 보고(6번은 US3 뒤), 캡처를 넣은 `웹테스트_절차서` 쓰기 — 이 폴더

- [x] T031 [US1] 메일 레시피로 한 일은 종류만 적기(FR-003b), 세 번 이어 싫다고 하면 그 종류를 멈추고 알리기 (시험 먼저: 한 번 누르면 다시 셈, 되돌리기) — `da_app/care_tick.py` · `da_care/store.py`

**여기까지가 MVP: 안 끝난 일을 아침에 알려 주고, 물으면 답하고, 기억한 것을 웹에서 보고 지울 수 있다.**

## Phase 5: US3 되풀이 (P2)

- [x] T016 [US3] 시험: 매일 · 매주 · 매월, 한 번 빠짐, 같은 날 여러 번, 이미 있는 예약 — `tests/test_worklog_repeats.py`
- [x] T017 [US3] 되풀이 세기 — `da_worklog/repeats.py`
- [x] T018 [US3] [예약으로 만들기] · [알려만 주기] · [아니에요] — `da_app/care_repeat.py` · `web/repeats.py`
- [x] T019 [US3] SC-002 재기 — `tests/eval/measure_repeats.py`
- [x] T032 [US3] [레시피로 만들기]: 같은 차례 세 번일 때만, DA-044 로 넘기기 (시험 먼저) — `da_worklog/repeats.py` · `web/repeats.py`

## Phase 5-1: US7 미리 알림 (P2)

- [x] T033 [US7] 시험: 문장 20개, 지난 시각 · 시각 없음 · 오전 오후, 메일이나 문서 글로는 안 만들어짐, 온 낱말로 지우기 — `tests/test_remind.py`
- [x] T034 [US7] 시각 읽기 · 확인 카드 · 정한 때에 알리기 · 지우기 — `da_app/remind_words.py` · `remind.py` · `web/remind.py` · `static/remind.js` · `care_tick.py`

## Phase 6: US5 한 주 모음 (P3)

- [x] T021 [US5] 금요일 한 장 (시험 먼저 `tests/test_worklog_week.py`) — `da_worklog/week.py` · `da_app/care_week.py` · `care_tick.py` · `web/worklog.py` · `static/worklog.js`

## Phase 7: 마무리

- [x] T022 전체 시험, 껐을 때 그대로인지, doctor 행
- [ ] T023 사용자가 2주 써 보기 (SC-003) — **사용자 몫**
- [x] T024 평가 보고서 · 사용설명서 — 이 폴더
- [x] T025 카드 · 색인 · 음성 요약 맞추기

## 앞뒤 관계

DA-050 Phase 2 → T001 ~ T006 → T007 ~ T015 · T020 · T026 ~ T030. 장부를 일찍 켤수록 기록이 쌓이므로, Phase 2 와 T012 를 먼저 내고 알림은 뒤에 켜도 된다. US7(T033 · T034)은 장부를 쓰지 않아 DA-050 만 있으면 먼저 낼 수 있다.

**작업 34개** (MVP 22개) · 사람이 할 때 예상: 약 15인일 (MVP 9.5인일)

T026 ~ T030 은 2027-01-02 에 웹 화면 · 레시피를 더하며 붙인 번호다. T031 ~ T034 는 같은 날 오픈소스 두 곳을 보고 더했다. 하는 차례는 적힌 자리를 따른다.
