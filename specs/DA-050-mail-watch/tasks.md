# Tasks: 메일 알림과 챙김 (DA-050)

- **스펙**: [spec.md](spec.md) · [plan.md](plan.md) · **기준 커밋**: deepagent `d5bdd2f` · **백로그 ID**: 없음
- `[P]` 는 함께 할 수 있는 일

## Phase 1: Setup

- [x] T001 `keyring` 라이선스 · 딸린 꾸러미 확인, 새 패키지 둘의 뼈대 — `packages/da_care` · `packages/da_mail`
- [x] T002 [P] 설정 절과 값 검사, 정책으로 잠기는지 — `config/config.toml` · `da_app/config.py`
- [x] T003 [P] 백그라운드 명령에서 맥 알림이 뜨는지 작게 확인. 안 되면 웹 탭만으로 — 결과를 plan.md 에 적음
- [ ] T004 [P] 회사 규정 확인 — **사용자 몫**. 쓰는 회사마다 확인

## Phase 2: Foundational — 챙김 바탕 (DA-051 · 052 도 씀)

- [x] T005 시험: 카드 겹침 · 상한 · 밤 시간 · 모음 · 그만 · 30일 지우기 — `tests/test_care_store.py`
- [x] T006 카드 저장 — `da_care/store.py`
- [x] T007 바로 · 모음 정하기 — `da_care/rules.py`
- [x] T008 시험: 알림 글에 따옴표 · 줄바꿈 · 명령 글자가 있어도 글로만 나감 — `tests/test_care_notify.py`
- [x] T009 PC 알림 세 운영체제 — `da_care/notify.py`
- [x] T010 '몇 분마다' 등록과 지우기 (시험 먼저) — `schedule/timing.py` · `schedule/os_scheduler.py`
- [x] T011 살피기 한 번 · 겹침 막기 · `care on/off/status/tick` — `da_app/care_tick.py` · `care_cli.py`
- [x] T012 [챙김] 탭과 단추 — `web/care.py` · `web/server.py` · `static/care.js` · `index.html`

## Phase 3: US1 답할 메일 알림 (P1) 🎯 MVP

- [x] T013 [P] [US1] 가짜 Gmail 서버와 지어낸 메일 — `tests/fake_gmail.py`
- [x] T014 [US1] 시험: 읽기 권한만 요청, 열쇠가 기록 · 화면에 없음, 로그인 풀림 — `tests/test_mail_login.py`
- [x] T015 [US1] 구글 로그인 · 비밀 보관함 · 끊기 — `da_mail/google_login.py` · `vault.py` · `da_app/mail_cli.py`
- [x] T016 [US1] 새 메일만 읽기, 자리가 오래됐을 때 — `da_mail/gmail.py`
- [x] T017 [US1] 시험: 메일 속 지시 · 틀린 형식 · 근거 없는 기한 · 주소 든 요약 — `tests/test_mail_judge.py`
- [x] T018 [US1] 모델 앞 규칙과 모델 판단 — `da_mail/prefilter.py` · `judge.py`
- [x] T019 [US1] 살피기에 메일 잇기, 모델이 꺼졌을 때 다음에 다시 — `da_app/care_tick.py`

## Phase 4: US2 모음과 그만 (P1) 🎯 MVP

- [x] T020 [US2] 시험: 하루 40통에서 바로 · 모음 · 안 알림 수 — `tests/test_care_tick.py`
- [x] T021 [US2] 아침 모음 한 장, 그만 목록 화면 — `da_care/rules.py` · `static/care.js`
- [x] T022 [US1 · US2] 실제 모델로 SC-001 ~ SC-004 재기 — `tests/eval/measure_mail.py` · `mail_cases.json` · `mail_inject_cases.json`
- [ ] T023 [US1 · US2] (T036 뒤) 사용자 Gmail 로 2주 써 보기 (SC-005) — **사용자 몫**

- [x] T032 [US6] 시험: 레시피 두 개의 도구가 다른 채팅 · 예약 · MCP 에 안 나옴, 카드 번호 아닌 읽기 거절, 맞는 메일이 둘이면 묻기 — `tests/test_mail_recipes.py`
- [x] T033 [US6] 읽기 도구 둘과 레시피 둘 — `da_mail/block.py` · `레시피/메일확인` · `레시피/메일답장초안`
- [x] T034 [US6] 연결 · 설정 · [지금 살펴보기] · [그만한 것] 화면 (시험 먼저: 잠긴 값 · 범위 밖 값) — `web/care.py` · `static/care.js`
- [x] T035 [US6] 연습 메일과 시계, 연습 폴더가 아니면 길이 없는지 — `web/practice.py` · `da_mail/practice.py` · `scripts/web_practice.py`
- [x] T036 [US6] 브라우저로 시험 차례 8단계를 끝까지 해 보고, 캡처를 넣은 `웹테스트_절차서` 쓰기 — 이 폴더

- [x] T037 [US2] [이 사람은 늘 알림] (시험 먼저: 대량 발송 · 안알림 · 밤 · 시키는 글 · 그만과 겹침) — `da_care/store.py` · `care_tick.py` · `web/care.py` · `static/care.js`
- [x] T038 [P] [US1] Gmail 다시 하기와 본문 고르기 (시험 먼저) — `da_mail/gmail.py` · `types.py`
- [x] T039 [P] [US1] 영어 공격 무늬, 헛경보 메일로도 시험 — `da_mail/judge.py`
- [x] T040 [US2] 못 본 채 만든 모음의 안내 — `care_tick.py`
- [x] T041 [P] 출처 적기와 영어 메일 시험지 — `packages/da_mail/THIRD_PARTY.md` · `tests/eval/mail_cases_openjarvis.json`

**여기까지가 MVP: 답할 메일이 오면 알려 주고, 나머지는 아침에 한 장으로 모아 준다.**

## Phase 5: US3 카드에서 이어서 (P2)

- [ ] T024 [US3] 시험: 초안을 만드는 에이전트에 저장 · 명령 도구가 없음, 보내기 길이 없음 — `tests/test_care_draft.py`
- [ ] T025 [US3] 카드의 [답장 초안](T033 의 레시피를 부름) · [관련 문서 찾기] — `web/care.py` · `static/care.js`

## Phase 6: US4 회사 메일 바로 읽기 (P2)

- [x] T026 [P] [US4] 시험: 읽음 표시 안 바뀜, 암호화 없는 서버 거절, 양쪽 겹침 — `tests/test_mail_imap.py`
- [x] T027 [US4] IMAP 읽기 · 두 메일함 나란히 살피기 · 웹과 명령의 연결 — `da_mail/imap.py` · `care_setup.py` · `care_tick.py` · `mail_cli.py` · `web/care.py`

## Phase 7: US5 일정 (P3)

- [ ] T028 [US5] 캘린더 읽기 권한을 따로 받고 겹치는 일정 보이기 — `da_mail/calendar.py`

## Phase 8: 마무리

- [x] T029 전체 시험, 껐을 때 그대로인지 (SC-006), doctor 행
- [x] T030 평가 보고서 · 사용설명서(구글 등록 화면 캡처 포함) — 이 폴더
- [x] T031 카드 · 색인 · 음성 요약 맞추기

## 앞뒤 관계

T001 · T002 → T005 ~ T012 → T013 ~ T023. T003 결과가 T009 를 정한다. 회사 규정이 Gmail 전달을 막으면 Phase 6 을 먼저 한다. DA-051 · DA-052 는 Phase 2 만 끝나면 시작할 수 있다.

**작업 41개** (MVP 33개) · 사람이 할 때 예상: 약 17.5인일 (MVP 13.5인일)

T032 ~ T036 은 2027-01-02 에 웹 화면 · 레시피를 더하며 붙인 번호다. T037 ~ T041 은 같은 날 오픈소스 두 곳을 보고 더했다. 하는 차례는 적힌 자리를 따른다.
