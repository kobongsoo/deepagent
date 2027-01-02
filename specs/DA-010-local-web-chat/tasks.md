# Tasks: DA-010 로컬 웹 채팅 화면 (1단계)

- **Spec**: [spec.md](spec.md) · **Plan**: [plan.md](plan.md)
- **기준 커밋**: deepagent `69cb15f` · **백로그 ID**: DP-002 · **작성일**: 2026-12-21
- **MVP**: Phase 1~4(US1 + US2) — 묻고 답 받기 + 버튼 승인. 이것만으로 데모 · PoC 가 된다.
- **진행(2026-12-21)**: T023(사용자 몫) 뺀 전부 끝. T022 웹 · CLI 10/10 같음. 시험 592 통과(새 30), 안전장치 21곳 중 19곳 빼면 실패(2곳은 같은 동작), 실제 모델로 브라우저 질문 · 근거 · 승인 · 거절 · 멈춤 확인, 실서버 403 3종, 외부 요청 0.
- **표기**: `[P]` 병렬 가능(다른 파일), `[USn]` 사용자 스토리. 시험을 구현보다 먼저.
- **의존**: T004(비동기 approver) → US2. US3 는 US1 뒤. 2단계(대화 저장 · 글자 흘리기)는 이 목록에 없음.

## Phase 1: Setup
- [x] T001 (starlette 1.10.0 · uvicorn 0.55.0, FastAPI · sse-starlette 안 씀) fastapi · uvicorn(· sse-starlette 필요 여부) 판 고르기(나온 지 2주 넘은 판), requirements.txt 고정 — requirements.txt
- [x] T002 [P] `[web]` 절 예시 — config/config.toml
- [x] T003 (에이전트 하나를 함께 씀 → 잴 것 없음, plan 구현 메모) [P] 탭마다 `make_agent` 를 부를 때 걸리는 시간 측정, plan Phase 0-3 에 적음 — specs/DA-010-local-web-chat/plan.md

## Phase 2: Foundational
- [x] T004 시험 먼저: approver 가 코루틴을 돌려줘도 승인 · 거절이 같은 결과, 기존 동기 approver 회귀 없음 — tests/test_agent.py
- [x] T005 `_decide` 에서 awaitable 결과를 await — packages/da_agent/da_agent/agent.py
- [x] T006 시험 먼저: 토큰 없음 · 틀림 · 다른 Host → 403, host 가 127.0.0.1 밖이면 실행 거부(FR-001 · 002, SC-003) — tests/test_web.py
- [x] T007 서버 뼈대 · 토큰 · Host 검사 미들웨어 · static 제공 — packages/da_app/da_app/web/server.py
- [x] T008 `web` 하위 명령(포트 찾기 · 주소 출력 · 브라우저 열기) — packages/da_app/da_app/cli.py

## Phase 3: US1 — 묻고 답 받기 (P1) 🎯 MVP
- [x] T009 [US1] 시험 먼저: 질문 → tool_start · tool_end · answer 이벤트 순서, 두 번째 질문이 같은 session, 모델 연결 실패 error 이벤트, 멈춤(FR-003 · 009) — tests/test_web.py
- [x] T010 [US1] 탭 대화 · 이벤트 큐 · 멈춤(task cancel) — packages/da_app/da_app/web/session.py
- [x] T011 [US1] ask · events · stop API, 실행 기록은 JsonlRecorder 그대로(FR-005) — packages/da_app/da_app/web/server.py
- [x] T012 [US1] 문서중앙화 연결 바뀜 처리를 cli.chat 에서 떼어 공용 함수로, 웹에서도 사용 — packages/da_app/da_app/cli.py · web/session.py
- [x] T013 [P] [US1] 화면: 질문 칸 · 진행 알림 · 답(글은 textContent) — packages/da_app/da_app/web/static/

## Phase 4: US2 — 버튼 승인 (P1) 🎯 MVP
- [x] T014 [US2] 시험 먼저: approval 이벤트 → reject POST → 도구 미실행, approve → 실행, 시간 초과 · 끊김 → 거절, 만료 410(FR-004) — tests/test_web.py
- [x] T015 [US2] 승인 대기 Future · 만료 타이머 · approvals API — packages/da_app/da_app/web/session.py · server.py
- [x] T016 [US2] 승인 카드(도구 · 이유 · 인자 `<pre>` 글자 그대로) — packages/da_app/da_app/web/static/
- [x] T017 [US2] `<script>` 든 답 · 인자 시험(FR-007) — tests/test_web.py

## Phase 5: US3 — 근거 원문 보기 (P2)
- [x] T018 [US3] 시험 먼저: d_ 조각 · f_ 경로 · m_ 제목만(FR-006) — tests/test_web.py
- [x] T019 [US3] evidence API(d_ 는 doc_search 포트로 조각) — packages/da_app/da_app/web/server.py
- [x] T020 [US3] 답 속 [d_…] 를 버튼으로, 오른쪽 근거 패널 — packages/da_app/da_app/web/static/

## Phase 6: Polish
- [x] T021 (SC-001 서버 지연은 따로 재지 않음) quickstart 1~5, 외부 요청 0건 확인(SC-005), 첫 알림 지연(SC-001) — report/
- [x] T022 (2026-12-21) DA-004 만들기 5문항 × [거절] · [승인] 을 실제 웹 서버(HTTP · SSE)와 CLI 로 — 10/10 같은 결과(매번 승인 카드, 거절 → 파일 없음, 승인 → 기대 이름 파일), 중앙 웹 12.2초 · CLI 11.4초 — tests/eval/measure_web_create.py, report/DA-010_측정자료_20261221/
- [ ] T023 (남음 — 사용자 몫) 비개발자 3명 사용성 확인(SC-004) — report/
- [x] T024 사용설명서 "웹 화면" 절 — report/CLI_사용설명서_*.md
- [x] T025 spec 머리말 상태, wiki 카드 확인 — specs/DA-010-local-web-chat/spec.md · specs/wiki/DA-010-local-web-chat.md
- [x] T026 (2027-01-01) 근거를 누르면 답이 본 조각 보이기 (FR-024) — da_agent/cited_pieces.py · rag_answer.py · agent.py, web/session.py · server.py · evidence.py · static/app.js, 시험 tests/test_web.py · test_rag_answer.py
- [x] T027 (2027-01-01) 승인 카드의 저장할 글을 문서 모양으로 (FR-025) — web/static/doc_preview.js · app.js · app.css · index.html, 시험 tests/test_web.py. 저장 변환기와 줄 나누기 비교: 섞은 글 600개 모두 같음
- [x] T028 (2027-01-01) 저장한 문서 [열기] · [미리보기] (FR-026) — web/saved_files.py · session.py · server.py · static/doc_preview.js, da_tool_document/create_block.py · da_core/runscope.py, 시험 tests/test_web.py
- [x] T036 (2027-01-01) 진행 줄 · 경과 시간 (FR-027) — web/static/progress.js(새로) · app.js · find.js · recipe.js · compare.js · attach.js · run_template.js · voice.js · doc_preview.js, web/session.py, da_agent/chat_model.py · answer_stream.py · guard.py, 시험 tests/test_web_progress.py
- [x] T037 (2027-01-01) 첨부와 템플릿을 함께 (FR-029) — web/static/attach.js · run_template.js · app.js · app.css · index.html, web/session.py, 시험 tests/test_source_needed.py(화면 글의 이름 겹침 포함)
- [x] T043 (2027-01-01) 템플릿은 pptx · hwpx · docx 만, 쓸 수 없으면 팝업 (FR-036 · FR-037) — 내용은 [spec-v5.md](spec-v5.md) 5절
- [x] T044 (2027-01-01) 템플릿 폴더의 파일은 붙일 때 처음부터 템플릿으로 (FR-038) — 내용은 [spec-v5.md](spec-v5.md) 5절
- [x] T045 (2027-01-01) 승인 카드의 근거 번호를 누르면 그 문장과 가까운 조각 (FR-039) — da_agent/cited_pieces.py, web/session.py · server.py · static/doc_preview.js · app.js · index.html, 시험 tests/test_web.py. 화면에서 실제 모델이 쓴 번호 27개를 모두 눌러 봄: 본문 21개는 그 말이 든 조각, 결론 · 제언 6개는 맞는 조각이 없다고 알림
