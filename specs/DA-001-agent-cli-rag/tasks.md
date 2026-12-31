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
- [x] T016 (2026-12-21) SQLite 세션과 `--session` — `chat` · `ask --session 이름`, `sessions [rm 이름]`, 근거 장부도 함께 저장, 문서중앙화 글을 읽은 대화는 다시 열면 새로 시작, 파일 0600 · 지울 때 VACUUM. tests/test_session.py 6개. (이전 메모: (메모리 세션 `chat` 과 요약 설정은 MVP에 들어감. 긴 대화의 요약 동작은 아직 실제로 시험하지 않음) — packages/da_agent · packages/da_app)

## Phase 7: US4 — 파싱 결과 보기 (P2)
- [ ] T017 `parse` 명령: Markdown · JSON 출력, 파서 오류 안내 — packages/da_app

## Phase 8: US5 · 마무리
- [ ] T018 도구 호출 표시와 실행 기록 다듬기 (US5)
- [x] T019 일반 쓰기 도구의 승인 흐름을 시험용 블록으로 확인 (FR-014)
- [x] T020 (2026-12-21) 평가 — v2 100문항 AC 0.784 대 AgenticRAG simple 0.837 (−0.053, 악화 → SC-003 미달), SC-001 98.6% · SC-002 100% · SC-004 단일 중앙 9.5초 충족, SC-008 · 009 는 T015c 로 갈음. 원래 할 일: SC-001~004 · 008 · 009 — 정답률과 시간(중앙 · p90 · 합계 · 장치). 같은 문서 · 문항으로 AgenticRAG도 따로 실행해 비교
- [x] T021 (2026-12-21) report/정답률평가_보고서_20261221.md
- [x] T020a 답 짧게(덧붙임 줄이기) · 답 없을 때 검색 되풀이 멈추기 → 같은 조건 2회 재측정 (12-21: 상한 5→0 · 시간 중앙 10.1→6.8초, AC 0.784→0.787 차이 없음, SC-003 계속 미달 — 보고서 "2차")
- [x] T020b 답 뒤 근거로 고쳐 쓰기(빼기 + 채우기) 시험 (12-21: fn 74→44 대신 fp 65→123, AC 0.773 차이 없음 · 시간 +5초 → 채택 안 함, `[agent] revise_answer` 기본 끔 — 보고서 "3차")
- [x] T020c 검색 결과 줄이기 — 리랭커 점수 문턱 · 관련 판정(Jev) 시험 (12-21: 문턱 AC 0.802 (2회) · 시간 5.9초 · 답 없음 10/10 → 기본 켬, Jev 0.765 악화 → 끔 — 보고서 "4차")
- [x] T020d 근거 채우기 — 사용자 질문 그대로도 검색 · 조각을 부모 절로 넓히기 (12-22: 정답 인용문 포함은 0.795 → 0.949 로 올랐으나 AC 0.808 차이 없음 · 시간 +2.2초 · 답 없음 9/10 · 저장 16/24 → 둘 다 끔 — 보고서 "5차")
- [x] T020e 답 쓰기 안내를 AgenticRAG 문구로 (3판) — 12-22: AC 0.811 차이 없음, 빠진 사실 70→42 · 덧붙임 54→92 · 근거 번호 없는 답 4→15 → 1판 유지 (보고서 "6차")
- [x] T020f 답 쓰기 안내 4판(3판 + 근거 번호 지시) — 12-22 측정 끝: 같은 조건 1판 0.793 대 4판 0.803 차이 없음, 빠진 사실 73→52 · 덧붙임 70→89 · 번호 없는 답 4 · 저장 18/24. 사용자 결정으로 채택 · 기본 (보고서 "7차")
- [x] T020g 측정할 때 폴더 목록 고정 (12-24, `tests/eval/fixed_input.py` · 결과 줄에 `input_fingerprint`) — bash 도구 설명에 실제 폴더 이름이 들어가, 폴더가 생기면 답이 바뀜 (보고서 "7차")
- [x] T020h 답 쓰기를 따로 떼기 — 검색만 한 질문은 전용 지시로 새로 씀 + 이 단계에서만 근거 채우기 (12-22: AC 0.782 → 0.827, 채택 · 기본 켬, `[agent] rag_answer` — 보고서 "9차")
- [x] T020i 검색 먼저 — 도구 없이 답하려 하면 문서를 찾아볼 질문인지 확인 뒤 검색 (12-22: 0.827 → 0.841, C015 · C022 두 문항, `[agent] search_first` 기본 켬 — 보고서 "9차")
- [x] T020j 버려질 첫 답 끊기 — 답을 쓰기 시작하면 60자쯤에서 끊고 답 전용 단계로 (12-22: 시간 중앙 13.7 → 11.1초 · p90 25.0 → 18.1초, AC 0.842 차이 없음, `[agent] cut_draft` 기본 켬 — 보고서 "10차")
- [x] T020k 항목을 뜻으로 찾기 · 앞뒤 안 맞는 거절 다시 쓰기 — "할아버지" 를 "조부모/외조부모" 와 다른 항목으로 보고 "찾지 못했습니다" 라고 한 답을 고침 (2027-01-01: 가족 호칭 문항 고침, AC 0.827 → 0.843 차이 없음, 기본 — 보고서 "11차")

## 순서
T003 → Phase 2 → Phase 3 → Phase 4 → Phase 5. Phase 6과 7은 MVP 뒤에 서로 독립으로 진행할 수 있다.
