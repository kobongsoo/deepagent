# Tasks: 예약 조사 보고 (DA-051)

- **스펙**: [spec.md](spec.md) · [plan.md](plan.md) · **기준 커밋**: deepagent `d5bdd2f` · **백로그 ID**: 없음
- `[P]` 는 함께 할 수 있는 일

## Phase 1: Setup

- [ ] T001 검색 서비스 고르기: 이용 조건(AI 에 넣어도 되는지) · 가격 · 한국 뉴스 · 스포츠 질문 20개로 견주기. 패키지 뼈대 — `packages/da_research` (패키지는 만듦. 견주기는 가입이 필요해 남음)
- [x] T002 [P] 설정 절과 값 검사, 정책으로 잠기는지 — `config/config.toml` · `da_app/config.py`
- [x] T003 [P] 가짜 사이트(목록 · 검색 서비스 · AI 활용 금지 글 · 옮겨 가기 · 느림 · 큰 파일)와 지어낸 글 — `tests/fake_sites.py`
- [x] T004 [P] 놓친 시각을 cron · 윈도우가 다시 부르는지 확인 — 결과를 plan.md 에 적음

## Phase 2: Foundational

- [x] T005 시험: 범위 밖 사이트 · 사내 주소 · 옮겨 간 뒤 사내 주소 · 너무 큰 글 · DTD 든 XML · 숫자로 위장한 주소 · IPv6 에 숨긴 주소 — `tests/test_research_fetch.py`
- [x] T006 주소 검사를 함께 쓰게 옮기기 (`fetch_url` 시험 그대로 통과) — `da_core/safe_url.py` · `web/fetch_url.py`
- [x] T007 공개 글 읽기, 범위 지키기, 접속 간격 — `da_research/fetch.py`
- [x] T008 시험 먼저: 예약의 허락 칸 · 지문이 다르면 멈춤 · 늦은 마감 · 옛 예약 그대로 — `tests/test_schedule_consent.py` · `schedule/store.py` · `runner.py`

- [x] T009 시험 먼저: AI 활용 금지 글 · 막은 사이트는 모델에 안 감 — `tests/test_research_permit.py` · `da_research/permit.py`

## Phase 3: US1 아침 보고 (P1) 🎯 MVP

- [x] T010 [P] [US1] 검색 서비스 잇기 (시험 먼저: 월 상한 · 열쇠가 기록에 없음) — `da_research/websearch.py`
- [x] T011 [P] [US1] 새 글 목록 · 논문 읽기 (시험 먼저) — `da_research/feeds.py` · `sources.py`
- [x] T012 [US1] 웹 글에서 본문 뽑기 (시험 먼저: 숨은 글 · 돈 내는 글) — `da_research/page.py`
- [x] T013 [P] [US1] 같은 글 · 같은 사건 묶기, 본 글 빼기 (시험 먼저) — `da_research/seen.py`
- [x] T014 [US1] 시험: 번호 아닌 답 · 글 속 지시 · 원문에 없는 숫자 · 모델이 쓴 링크 — `tests/test_research_digest.py`
- [x] T015 [US1] 고르기와 요약 — `da_research/pick.py` · `digest.py`
- [x] T016 [US1] 주제별 보고서 `.html` — `da_research/report.py`
- [x] T017 [US1] 음성 대본과 저장, 음성이 안 될 때 보고서는 남기기 — `da_research/digest.py` · `da_app/research_run.py`
- [x] T018 [US1] 레시피 종류 `research` 읽기 (시험 먼저) — `da_app/recipes/store.py` · `레시피/조사보고/SKILL.md`
- [x] T019 [US1] 처음부터 알림까지 잇기 — `da_app/research_run.py` · `schedule/runner.py`

## Phase 4: US2 말로 예약 · US3 주제와 볼 곳 (P1) 🎯 MVP

- [x] T020 [US2] 시험: 예시 문장 20개(스포츠 · 경제 · 사회 · 논문), 시각이 없을 때, 허락 전에는 등록 안 됨 — `tests/test_schedule_by_words.py`
- [x] T021 [US2] 시각은 프로그램이 읽고 주제 · 찾는 말만 모델이 뽑기 — `da_app/web/schedule.py`
- [x] T022 [US3] 사이트 이름 · 주소에서 새 글 목록 찾기, 없으면 그 사이트 안만 검색 (시험 먼저) — `da_research/site.py`
- [x] T023 [US2 · US3] 확인 카드: 주제 · 범위 · 사이트 고치기, [지금 한 번 해 보기] — `static/schedule.js` · `schedule_cli.py`
- [x] T024 [US1 ~ US3] 실제 검색과 모델로 SC-002 ~ SC-007 재기. 분야마다 따로 적음 — `tests/eval/measure_research.py`
- [ ] T025 [US1] (T035 뒤) 7일 이어 돌리기 (SC-001), 요약 20개 견주기 — **사용자 몫**

- [x] T031 [US6] 시험: 카드 지문이 다르면 등록 안 됨, 장부에 없는 파일은 안 열림, 질문 예약은 못 고침, 연습 폴더가 아니면 가짜 검색 없음 — `tests/test_web_schedule.py`
- [x] T032 [US6] [예약] 탭: 목록 · 새 예약 칸 · 사이트 [확인] · 지난 결과 · 진행과 [멈춤] — `web/schedule.py` · `static/schedule.js` · `index.html`
- [x] T033 [US6] "지금 한 번" 길과 본보기 레시피 — `da_app/research_run.py` · `레시피/기술논문보고/SKILL.md`
- [x] T034 [US6] 지어낸 기사 · 가짜 검색 · 시계 · [몰래 바꾸기] — `web/practice.py` · `scripts/web_practice.py`
- [x] T035 [US6] 브라우저로 시험 차례 9단계를 해 보고, 캡처를 넣은 `웹테스트_절차서` 쓰기 — 이 폴더

- [x] T036 [US1] "한 곳만 보도" 표시 (시험 먼저: 통신사 글을 옮긴 두 곳은 한 곳) — `da_research/seen.py` · `report.py`
- [x] T039 [US1] 오래 걸리면 멈추기, 한 번 다시, 사흘 실패하면 쉬기 (시험 먼저) — `da_app/research_run.py`
- [x] T040 [US1] 꼭 들어갈 소식과 놓인 자리 재기 (SC-010) — `tests/eval/measure_research.py`

**여기까지가 MVP: 아무 주제나 말로 부탁해 두면 정한 시각에 보고서와 음성이 나오고 알림이 뜬다.**

## Phase 5: US4 검색이 안 될 때 (P2)

- [x] T026 [US4] 서비스 없음 · 상한 · 실패 때 꼭 볼 사이트만으로 만들기 (시험 먼저) — `da_app/research_run.py`

## Phase 6: US5 더 묻기 (P3)

- [x] T027 [US5] [더 물어보기] · [좋아요] · [관심 없음] · [이 사이트 빼기] — `web/schedule.py` · `static/schedule.js` · `da_research/pick.py` · `seen.py`

## Phase 6-1: US7 이어진 소식 · US8 아침 한 장 (P2)

- [x] T037 [US7] 지난 글과 잇기 (시험 먼저: 이틀치 40쌍, SC-009) — `da_research/seen.py` · `digest.py` · `report.py`
- [x] T038 [US8] 아침 모음에 조사 보고 · 안 끝난 일의 건수 더하기, 알림 하나로 (시험 먼저) — `da_app/care_tick.py` · `static/care.js`

## Phase 7: 마무리

- [x] T028 전체 시험, 껐을 때 밖으로 접속이 없는지, doctor 행
- [x] T029 평가 보고서 · 사용설명서 — 이 폴더
- [x] T030 카드 · 색인 · 음성 요약 맞추기

## 앞뒤 관계

T001 ~ T004 → T005 ~ T009 → T010 ~ T019 → T020 ~ T025. 알림은 DA-050 의 `da_care/notify.py`, 검색 열쇠는 DA-050 의 비밀 보관함을 쓴다. 이 스펙을 먼저 만들면 그 둘(DA-050 의 T003 · T008 · T009 와 T015 의 보관함)을 여기서 한다.

**작업 40개** (MVP 33개) · 사람이 할 때 예상: 약 21인일 (MVP 16인일)

T031 ~ T035 는 2027-01-02 에 웹 화면 · 레시피를 더하며 붙인 번호다. T036 ~ T040 은 같은 날 오픈소스 두 곳을 보고 더했다. 하는 차례는 적힌 자리를 따른다.
