# Tasks: DA-019 답변 스트리밍

- **Spec**: [spec.md](spec.md) · **Plan**: [plan.md](plan.md) · **작성일**: 2026-12-23

## Phase 1: 바탕
- [x] T001 `AnswerStream` · `AgentText` · 어느 글을 보일지 고르기 — packages/da_agent/da_agent/answer_stream.py
- [x] T002 모델이 글을 만드는 대로 넘기기(`on_text`) — packages/da_agent/da_agent/chat_model.py
- [x] T003 에이전트 길 — packages/da_agent/da_agent/guard.py · agent.py, 장부 칸 — packages/da_core/da_core/runscope.py
- [x] T004 답 전용 단계(근거 번호 바꾸기 · 붙잡기) — packages/da_agent/da_agent/rag_answer.py
- [x] T005 시험 — tests/test_answer_stream.py

## Phase 2: US1 터미널
- [x] T006 `AnswerPrinter` 와 ask · chat · recipe 연결 — packages/da_app/da_app/answer_print.py · cli.py
- [x] T007 시험(터미널 · 파이프 · JSON · 멈춤)

## Phase 3: US2 웹
- [x] T008 이벤트 `answer_delta` · `answer_reset` — packages/da_app/da_app/web/session.py
- [x] T009 화면 — packages/da_app/da_app/web/static/app.js · app.css
- [x] T010 시험 — tests/test_answer_stream.py

## Phase 3-2: US4 새 대화
- [x] T016 `DELETE /api/sessions/{s}` · `WebHub.drop_tab` · [새 대화] 버튼과 시험 — packages/da_app/da_app/web/

## Phase 4: US3 · 마무리
- [x] T011 설정 `[agent].stream_answer` — config/config.toml · packages/da_app/da_app/app.py
- [x] T012 실제 모델: 조각으로 부를 때와 한 번에 부를 때의 도구 호출 견주기
- [x] T013 실제 모델: 켠 때 · 끈 때 첫 글자 · 전체 시간 — tests/eval/measure_stream.py
- [x] T014 터미널 · 브라우저 실제 화면 확인
- [x] T015 평가 보고서 · 사용설명서

## 덧붙임 (2027-01-01)
- [x] 답 아래에 TTFS · TPS · 생성 모델 이름 (FR-011) — chat_model.py · answer_stream.py · agent.py · web/session.py · static/app.js, 시험 tests/test_answer_stream.py
