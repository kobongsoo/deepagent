# Tasks: DA-027 상품 비교

- **Spec**: [spec.md](spec.md) · **Plan**: [plan.md](plan.md) · **작성일**: 2026-12-25 · **기준 커밋**: `0c82eb6` · **백로그 ID**: 없음
- **표기**: `[P]` 병렬 가능, `[USn]` 사용자 스토리. 시험을 구현보다 먼저 쓴다.

## Phase 0: 모델만 먼저 재기 (제품 코드 없음)
- [X] T001 지어낸 상품 화면과 정답 만들기: 모양 5가지 이상, 고칠 것과 판정할 것을 나눔(판정용 상품 200개 이상), 안 보이는 값 50개, 거짓 지시 10개 — tests/eval_fixtures/compare/
- [X] T002 측정: 칸마다 맞은 비율, 안 보이는 값 지어냄, 건당 시간(중앙 · p90 · 합계 · 장치) — tests/eval/measure_compare.py
- [X] T003 긴 캡처를 자를 높이와 겹칠 만큼을 견주어 정함 — tests/eval/measure_compare.py
- [X] T004 결과 보고 → 가격 210/210으로 통과(보고서(공개하지 않음)). 가격 0.95에 못 미치면 멈추고 방법을 다시 정함

## Phase 1: Setup
- [X] T005 패키지 뼈대 · 자료 모양 — packages/da_compare/ · types.py · requirements.txt · tests/test_imports.py
- [X] T006 시험과 구현: `[compare]` 읽기 · 검사, 기본 꺼짐, 정책 고정, 외부 주소 막기 — da_app/compare_setup.py · config.py · config/config.toml · config/policy.example.toml

## Phase 2: Foundational
- [X] T007 [P] 시험과 구현: 그림 검사(종류 · 크기 · 깨진 파일) — da_compare/images.py
- [X] T008 [P] 시험과 구현: 용량 · 묶음 · "내외" · 단위 가격, 못 뽑는 이름 — da_compare/amount.py
- [X] T009 [P] 시험과 구현: 옮겨 적기, 답 모양 · 범위 검사, 한 번 더 묻기, 멈춤 — da_compare/reader.py

## Phase 3: US1 — 캡처로 후보 3개 추천 (P1) 🎯 MVP
- [X] T010 [US1] 시험: 단위 가격 순위, 리뷰 적은 평점, 후보 겹침, 3개 미만, 단위 섞임, 용량 모름, 광고 표시 — tests/test_compare.py
- [X] T011 [US1] 순위 · 후보 · 까닭 구현 — da_compare/rank.py
- [X] T012 [US1] 시험과 구현: 여러 장에서 겹친 상품 합치기 — da_compare/checks.py
- [X] T013 [US1] 시험: 토큰 · Host 검사, 10MB · 5장 상한, 디스크에 안 씀, 30분 뒤 지움, 꺼져 있으면 탭 없음, 상품 이름의 HTML이 풀리지 않음 — tests/test_compare_web.py
- [X] T014 [US1] 웹 길 구현 — da_app/web/compare.py · server.py
- [X] T015 [US1] [비교] 탭: 붙여 넣기 · 끌어 놓기 · 파일 고르기, 진행, 후보 카드, 전체 표 — da_app/web/static/compare.js · index.html · app.css

## Phase 4: US2 — 확인 필요 · 고치기 (P1) 🎯 MVP
- [X] T016 [US2] 시험과 구현: 단위 가격 · 튀는 값으로 확인 필요 가리기(할인 전 가격은 표시만). 가격을 일부러 틀리게 넣어 알아채는 비율도 잼 — da_compare/checks.py
- [X] T017 [US2] 시험과 구현: 표에서 고치기 · 빼기 · 다시 계산(모델 안 부름), 몇 장째 · 몇 번째 보이기 — da_app/web/compare.py · static/compare.js
- [X] T018 [US2] 시험과 구현: 실행 이력(상품 이름 · 가격 없음), doctor 점검, 예약 · MCP · 레시피 · 채팅에서 시작할 수 없음 — da_app/compare_setup.py · history.py · doctor.py
- [X] T019 [US2] 1단계 측정: SC-001 ~ SC-009, 전체 시험, 브라우저에서 끝까지 확인 — tests/eval/measure_compare.py · report/
- [ ] T020 [US2] **(사용자)** 실제 쇼핑 화면 캡처 5장으로 써 보기 (SC-010)

## Phase 5: US3 — 조건을 말로 (P2)
- [ ] T021 [US3] 시험: 조건 문장 20개, 목록으로 알 수 없는 조건, 맞는 것 없음 — tests/test_compare.py
- [ ] T022 [US3] 말을 조건으로 바꾸기 · 조건 걸기 — da_compare/filters.py
- [ ] T023 [US3] 조건 칸과 지우기 — da_app/web/compare.py · static/compare.js

## Phase 6: US4 — 글 · 터미널 (P3)
- [ ] T024 [P] [US4] 시험과 구현: 복사한 글 읽기, 숫자 평점만 받기 — da_compare/reader.py
- [ ] T025 [P] [US4] 시험과 구현: `deepagent compare` — da_app/compare_cli.py · cli.py

## Phase 7: Polish
- [X] T026 사용설명서 · 평가 보고서, 위키 카드 고치기 — report/ · specs/wiki/
- [ ] T027 윈도우 11에서 붙여 넣기 · 전체 시험

## 의존 관계
- T001 → T002 → T003 → T004 → 나머지 전부. T004에서 멈추면 뒤의 일을 하지 않는다.
- T005 → T006 ~ T009 → T010 ~ T015 → T016 ~ T019 → T020.
- Phase 5와 Phase 6은 서로 기다리지 않는다. T027은 윈도우가 있어야 한다.

**합계 27개. MVP = T001 ~ T019 (US1 + US2).** T020은 사용자가 해야 한다.
예상 공수: 사람이 개발한다고 보면 MVP 약 7인일, 전체 약 10인일(어림값). T004 뒤에 다시 본다.
