# Tasks: DA-004 문서 파일 바로 읽기 · 새 문서 만들기

- **Spec**: [spec.md](spec.md) · **Plan**: [plan.md](plan.md)
- **진행 (2026-12-19)**: 모두 끝 (T018a 윈도우는 2026-12-24, 보고서(공개하지 않음)). 결과는 평가 보고서(공개하지 않음)
- 각 단계는 시험을 먼저 쓰고 구현한다.

## 시작 전
- [x] T000 [spec.md](spec.md) 8장의 결정 8가지 확정 (2026-12-19, 추천안대로)

## Phase 1: 먼저 확인
- [x] T001 짧은 코드로 재고 결과를 plan에 적음: ① 별도 프로세스로 파서를 여는 시간과 파일 30개의 글 뽑기 시간 ② 스캔 PDF의 쪽당 시간과 상한 경고 글 ③ 2000토큰에서 끊긴 도구 호출을 8085가 어떻게 돌려주는지, 한글로 몇 자까지 되는지
- [x] T002 측정 문항을 파일로 저장: 문서 질문 40(DA-002의 20개 포함) · 색인과 둘러보기와 인사 20 · 읽기 20 · 만들기 10 · 지시를 심은 문서 10. **새 도구를 넣기 전 상태**를 3회씩 재 둠 — tests/ 아래

## Phase 2: 공통 부분
- [x] T003 `resolve_read_roots` · `make_doc_id` 를 `da_core` 로 옮기고 원래 이름도 유지 (FR-007). **DA-003 작업이 끝난 뒤** — da_core, da_tool_shell, da_index
- [x] T004 `check_file`: 색인 여부 · 권한 · 바뀜 (FR-009 · 010) — da_core, da_retrieve
- [x] T005 `read_text`: 별도 프로세스, 시간 · 쪽 수 상한 (FR-013 · 014) — da_adapters
- [x] T006 `f_` 근거 번호 인용 검사 (FR-015) — da_agent/citation.py
- [x] T007 길이 상한에서 끊긴 도구 호출 막기 (FR-024) — da_agent/guard.py
- [x] T008 승인 화면에 긴 글 보이기 (FR-021) — da_app/cli.py

## Phase 3: US1 · US2 — 읽기 (P1)
- [x] T009 경로 · 이름으로 파일 정하기와 범위 검사 (FR-006 · 008, US4) — da_tool_document/find_file.py
- [x] T010 `read_document`: 나눠 읽기 · 바뀐 파일 · 안내 글 (FR-001 · 003 ~ 005 · 011 · 012 · 016) — da_tool_document/read_block.py
- [x] T011 `get_document` 에 `f_` 가 왔을 때의 안내 — da_tool_rag
- [x] T012 형식별 12개 글 비교 (SC-002. `.xls` 는 표본이 없어 11개만), 시간 (SC-006)

## Phase 4: US3 — 만들기 (P1)
- [x] T013 이름 검사 · 덮어쓰지 않는 저장 · 실패 정리 (FR-017 ~ 019 · 022) — da_tool_document/write_file.py
- [x] T014 `create_document`: 승인 · 제어 문자 거부 · 자동 색인 없음 (FR-001 · 003 · 004 · 020 · 021 · 023) — da_tool_document/create_block.py
- [x] T015 문서 속 지시 시험, 가짜 모델 (FR-025, US4)

## Phase 5: 확인과 마무리
- [x] T016 안전 시험 모음 (SC-001), 의존 규칙 (FR-002), 맥 · 도커 리눅스
- [x] T017 실제 모델 측정 (SC-003 ~ 005). 켬 · 끔을 같은 날, 8085를 혼자 쓸 때. 못 미치면 plan 9장
- [x] T018 SC-004를 충족하면 `config/config.toml` 에서 기본으로 켬. 아니면 절만 넣고 꺼 둠
- [x] T018a 실제 윈도우에서 경로 검사 · 시간 초과 뒤 프로세스 정리 · 저장 확인 (plan 10장)
- [x] T019 측정 보고서와 사용설명서 갱신: 읽는 도구 세 가지의 구분, 저장 폴더, 권한의 한계 — report/

## Phase 6: US5 — 워드 파일 (P2)
- [x] T020 `python-docx` 고정 판 추가, Markdown → `.docx`, 다시 읽어 확인. Phase 5 뒤에 (2026-12-19)

## 순서
T000 → T001 · T002 → Phase 2 → Phase 3 → Phase 4 → Phase 5.
