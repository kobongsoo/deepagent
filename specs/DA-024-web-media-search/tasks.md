# Tasks: DA-024 웹 화면에서 색인하고 찾기

- **Spec**: [spec.md](spec.md) · **Plan**: [plan.md](plan.md) · **작성일**: 2026-12-24
- **표기**: `[P]` 병렬 가능, `[USn]` 사용자 스토리, `[UNI]` UNI-INDEX 저장소의 일

## Phase 1: UNI-INDEX 바탕
- [x] T001 [UNI] 시험: 정한 문서만 · `top_k` 채우기 · 권한 함께 거르기 · 빈 목록 · 한 문서의 여러 장면, 네 저장소 — bindings/python/tests/
- [x] T002 [UNI] `doc_ids` · `media_per_doc` (SQLite · MongoDB · 메모리 · Qdrant) — rust/src/store/ · search.rs
- [x] T003 [UNI] MongoDB 검색 색인에 `doc_id` 더하기 (있던 색인은 고쳐서 이어 씀) — rust/src/store/mongo.rs
- [x] T004 [UNI] 색인 중 하는 일 알리기 · `title` — rust/src/indexer.rs
- [x] T005 [UNI] 색인하는 동안 찾기가 되는지 · 얼마나 느려지는지 재기

## Phase 2: US1 · US2 · US3 — 찾기 · 색인 탭 (P1) 🎯 MVP
- [x] T006 시험과 구현: `[web.search]` 읽기 · 폴더 검사 · 정책 고정 — web/media_settings.py
- [x] T007 [US1] 시험과 구현: 글로 찾기, 네 칸 나누기, 서버 꺼짐 알림 — web/desk.py
- [x] T008 [US2] 시험과 구현: 색인 작업 · 진행 · 멈춤 · 100개 확인 · 빼기 · 이력 — web/desk.py
- [x] T009 [US3] 시험과 구현: 올린 파일 받기(스트리밍 · 상한 · 끊김), 파일로 찾기, 쓴 뒤 지우기 — web/uploads.py
- [x] T010 화면: 탭 · 결과 칸 · 끌어다 놓기 · 색인 진행 — web/static/

## Phase 3: US4 — 올린 동영상 · 녹음 안에서 찾기 (P1)
- [x] T011 [US4] 시험과 구현: 보관 · 준비 상태 · 이 파일에서만 · 함께 지우기 — web/uploads.py · web/desk.py
- [x] T012 [US4] 시험과 구현: 재생 표 · Range · 허락한 형식만 — web/uploads.py · web/media_routes.py
- [x] T013 [US4] 화면: 찾을 곳 고르기 · 그 시간부터 재생 — web/static/

## Phase 4: US5 — 비슷한 동영상 · 녹음 (P2)
- [x] T014 [UNI] 시험 자료 만들기 (고칠 것 · 판정할 것 나누기) — eval/da024/
- [x] T015 [UNI] 셈법 두세 가지 비교하고 하나 고르기
- [x] T016 [UNI] 시험과 구현: `search_by_file`에 동영상 · 녹음, 네 저장소 — rust/src/similar.rs · search.rs
- [x] T017 [US5] 화면: 장면 / 말한 내용 나눠 보이기, 맞는 자리 — web/static/

## Phase 5: US6 — 주소로 받기 (P2)
- [x] T018 [US6] 시험과 구현: 허락 목록 · redirect 재검사 · IP 검사 · 상한 — web/fetch_url.py
- [x] T019 [US6] 화면: 주소 넣기 · 받는 진행률 — web/static/

## Phase 6: 마무리
- [x] T020 안전장치를 하나씩 빼서 시험이 실패하는지 확인
- [x] T021 SC-001 ~ SC-009 측정 (SC-010은 사용자가 사람을 모아 확인)
- [x] T022 실제 화면에서 처음부터 끝까지 써 보기 · 화면 캡처
- [x] T023 평가 보고서 · 사용설명서 · spec.md 상태 · 음성 요약

## 덧붙임 (2026-12-27)
- [x] T024 결과 카드에 관련도 · 유사도 % (FR-022) — web/desk.py · web/static/find.js · app.css · tests/test_web_media.py

## 덧붙임 (2026-12-29)
- [x] T025 폴더 고르기 (FR-023) — web/folder_picker.py · web/desk.py · web/media_routes.py · web/static/find.js · tests/test_web_media.py
- [x] T026 [열기]에 파일 보이기 · 파일 하나만 색인 (FR-024) — 같은 파일들
- [ ] T027 윈도우에서 폴더 선택 창 확인 (사람이 창에서 고르기)
- [x] T028 채팅의 도면 · 사진 미리보기 (FR-025) — web/desk.py · media_routes.py · session.py · static/{app,find}.js · da_agent/{agent,guard}.py · tests/test_web_media.py · test_agent.py. 실제 모델로 그림 요청 7번 모두 맞는 파일. 지시문에만 적었을 때는 그림이 붙는데도 "띄워 드릴 수는 없습니다" 라고 답해, 질문 바로 뒤에 안내를 붙임
- [x] T029 찾기 탭 근거 칸의 미리보기 · 동영상 장면 (FR-026) — web/desk.py · static/find.js
- [ ] T030 (하지 않음, 필요하면) 큰 그림 저장 · 문서 번호로 그림 목록 받기 — UNI-INDEX 를 고치고 다시 색인해야 함
- [x] T031 채팅의 동영상 장면 · 이름만 적힌 파일의 미리보기 (FR-027) — da_core/contracts.py(Evidence.found_ms) · da_tool_document/media_block.py · web/{desk,evidence,session,media_routes}.py · static/{app,find}.js · schedule/runner.py. 안전장치 9개를 하나씩 빼면 모두 시험이 잡음
- [x] T032 [새 대화]를 누르자마자 보낸 질문이 사라지던 것 — static/app.js. 새 대화를 만드는 동안은 보내지 않고 적은 글은 그대로 둠
