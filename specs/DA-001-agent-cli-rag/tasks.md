# Tasks: DA-001 deepagent CLI

- **Spec**: [spec.md](spec.md) · **Plan**: [plan.md](plan.md)
- **MVP**: Phase 1~5 (US1 + US2 + US6) · `[P]` = 앞뒤와 나란히 할 수 있음
- **진행 (2026-12-19)**: MVP 끝. 단위 60 · 서버 5 시험 통과, 기록은 [사용설명서](../../report/CLI_사용설명서_20261219.md) 8장. 남은 것은 Phase 6 · 7 · 8
- 각 Phase는 시험을 먼저 쓰고 구현한다.

## Phase 1: 준비
- [x] T001 폴더 · `.venv`(3.12) · 패키지 8개 뼈대 · `.gitignore`(logs · models · .venv · config.local.toml) — packages/*/pyproject.toml
- [x] T002 의존성 판 고정 설치, 토크나이저 복사, `config/config.toml` 작성
- [x] T003 **먼저 확인**: plan 2장의 미확인 항목을 짧은 코드로 시험하고 결과를 plan에 기록. 다르면 설계를 고친 뒤 진행

## Phase 2: 뼈대
- [x] T004 계약 · 포트 · `ToolBlock` · 오류 — packages/da_core
- [x] T005 설정 읽기: 로컬 설정 겹치기 · `env:` · 상대경로 · DB 이름 검사 — packages/da_app/da_app/config.py
- [x] T006 [P] 의존 규칙 시험: `arag_*` import와 AgenticRAG 경로 금지 포함(SC-007) — tests/test_imports.py
- [x] T007 [P] 실행 기록기, 외부 추적 끄기(FR-020 · 021) — packages/da_adapters

## Phase 3: US2 — 블록 구조 (P1)
- [x] T008 블록 등록기: 설정에서 불러오기 · 포트 확인 · 이름 중복 거부 — packages/da_app/da_app/registry.py
- [x] T009 블록 공통 규격 시험 + 시험용 `echo` 블록 (SC-006) — tests/

## Phase 4: US1 — 질문하기 (P1) 🎯 MVP
- [x] T010a 어댑터: struct_docparse · 임베딩 · 리랭커 — packages/da_adapters
- [x] T010b MongoDB 저장소: 컬렉션 · 검색 인덱스 · 벡터/전문 검색 · 원문 조회, ACL — packages/da_adapters
- [x] T010c 색인 블록: 변경 확인 · 문서 단위 교체 · 실패 기록 · 검색 반영 확인 · 이어하기 · `--prune`, 파일과 폴더의 `doc_id` 가 같은지 시험 — packages/da_index
- [x] T010d 검색 블록: 순위 합치기 · 리랭크 · 중복 제거 · 장애 때 동작 — packages/da_retrieve
- [x] T011 `search_docs` · `get_document` (길이 상한 · offset · 오류 글) — packages/da_tool_rag
- [x] T012 에이전트 조립: 모델 · 프롬프트 · `researcher` · 내장 도구 제한 · 상한 — packages/da_agent
- [x] T013 인용 검사와 근거 목록 — packages/da_agent/da_agent/citation.py
- [x] T014 CLI `index` · `status` · `ask` · `tools` · `doctor`, stdout/stderr 분리, `--json`, 종료 코드 — packages/da_app/da_app/cli.py
- [x] T015 실제 서버 통합 시험, ACL 10문항(SC-005)

## Phase 5: US6 — 말로 시키는 색인 (P1) 🎯 MVP
- [x] T015a `index_documents`: 경로 정리 · 결과 요약 · 진행 표시 · 시간 상한 — packages/da_tool_index
- [x] T015b 조건부 승인: 사용자가 말한 경로는 자동, 그 밖의 경로 · 많은 파일은 확인 — packages/da_agent
- [x] T015c 통합 시험: 말로 색인 → 같은 대화에서 질문(SC-008), CLI 결과와 비교(SC-009), 경로 없음 · 없는 경로 · 중단 후 이어하기

## Phase 6: US3 — 대화 (P2)
- [ ] T016 SQLite 세션과 `--session` (메모리 세션 `chat` 과 요약 설정은 MVP에 들어감. 긴 대화의 요약 동작은 아직 실제로 시험하지 않음) — packages/da_agent · packages/da_app

## Phase 7: US4 — 파싱 결과 보기 (P2)
- [ ] T017 `parse` 명령: Markdown · JSON 출력, 파서 오류 안내 — packages/da_app

## Phase 8: US5 · 마무리
- [ ] T018 도구 호출 표시와 실행 기록 다듬기 (US5)
- [x] T019 일반 쓰기 도구의 승인 흐름을 시험용 블록으로 확인 (FR-014)
- [ ] T020 평가 SC-001~004 · 008 · 009 — 정답률과 시간(중앙 · p90 · 합계 · 장치). 같은 문서 · 문항으로 AgenticRAG도 따로 실행해 비교
- [ ] T021 report/ 에 평가 보고서 (사용설명서 · README는 작성함)

## 순서
T003 → Phase 2 → Phase 3 → Phase 4 → Phase 5. Phase 6과 7은 MVP 뒤에 서로 독립으로 진행할 수 있다.
