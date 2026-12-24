# Tasks: DA-020 근거 블록 위조 방지

- **Spec**: [spec.md](spec.md) · **Plan**: [plan.md](plan.md) · **작성일**: 2026-12-24 · **기준 커밋**: deepagent `4c296d3` · **백로그 ID**: DP-015
- **표기**: `[P]` 병렬 가능, `[USn]` 사용자 스토리. 시험을 구현보다 먼저 쓴다.
- **MVP**: Phase 1 ~ 4 (US1 + US2). 둘이 함께여야 켤 수 있다.
- **의존**: Phase 2 → 모든 스토리. 효과 측정(T002 · T015)은 DA-021 의 MVP 가 먼저 있어야 한다. US3 은 US1 뒤.

## Phase 1: Setup
- [x] T001 (4자리만 100문항으로 잼. 2자리는 재지 않음) 실제 모델로 4자리 · 2자리 표지를 그대로 옮기는 비율 재기(30문항), plan Phase 0 에 결과 적기 — specs/DA-020-evidence-marker-guard/plan.md
- [x] T002 고치기 전 기준값 재기: `tasks_inject_data` 와 인용 없는 답 수 — report/eval/

## Phase 2: Foundational
- [x] T003 시험 먼저: nonce 가 근거 글과 겹치지 않음, 바꿀 모양 · 그대로 둘 모양(`[별표 1]` · `[서식 3]`) · 글자 수 같음 — tests/test_evidence_mark.py
- [x] T004 `make_nonce` · `neutralize` · `mark_pattern` — packages/da_agent/da_agent/evidence_mark.py

## Phase 3: User Story 1 — 가짜 근거가 인용되지 않는다 (P1) 🎯 MVP
- [x] T005 [US1] 시험 먼저: 위장 본문 · 위장 제목 · 가짜 구획 표시에서 모델에 간 표지 수 = 실제 근거 수 — tests/test_rag_answer.py
- [x] T006 [US1] 시험 먼저: 다른 nonce · nonce 없는 표지는 문서 번호로 바뀌지 않음 — tests/test_rag_answer.py
- [x] T007 [US1] `_number_evidence` 에 표지 · 글자 바꾸기 적용 — packages/da_agent/da_agent/rag_answer.py
- [x] T008 [US1] `_restore_citations` 를 이번 nonce 만 받게 — packages/da_agent/da_agent/rag_answer.py

## Phase 4: User Story 2 — 정상 답은 전과 같다 (P1) 🎯 MVP
- [x] T009 [US2] 기존 시험의 가짜 모델이 요청 글에서 표지를 읽어 답하게 고침 — tests/test_rag_answer.py · tests/test_memory.py
- [x] T010 [US2] `WRITER_PROMPT` 예시를 이번 표지로 채우기 — packages/da_agent/da_agent/rag_answer.py
- [x] T011 [US2] 줄여 쓴 표지(`[E1]`)를 인정할지 T001 결과로 정하고 시험에 고정 — packages/da_agent/da_agent/evidence_mark.py · tests/test_evidence_mark.py

## Phase 5: User Story 3 — 쓰는 중에도 새지 않는다 (P2)
- [x] T012 [US3] 시험 먼저: 한 글자씩 흘려 표지 조각이 보이지 않고, 보인 글이 최종 답의 앞부분 — tests/test_answer_stream.py
- [x] T013 [US3] `UNSETTLED_TAIL` · `_showable_text` 를 새 표지에 맞춤 — packages/da_agent/da_agent/rag_answer.py

## Phase 6: Polish
- [x] T014 [P] 전체 시험 회귀 — tests/
- [ ] T015 고친 뒤 측정과 비교(SC-002 · SC-003) — 끝. **정답률 측정 1회는 검색 서버가 꺼져 남음** — report/근거표지_평가보고서_YYYYMMDD.md
- [x] T016 [P] 2단계(도구 결과 감싸기 · 답 고쳐 쓰기) 필요 여부 적기, spec.md 상태 고치기 — specs/DA-020-evidence-marker-guard/spec.md
