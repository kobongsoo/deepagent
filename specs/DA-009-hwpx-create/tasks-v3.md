# Tasks: DA-009 한글(HWPX) · 엑셀(XLSX) 문서로 저장하기 — 내 PC와 문서중앙화

- **Spec**: [spec-v3.md](spec-v3.md) · **Plan**: [plan-v3.md](plan-v3.md) · **v2**: [tasks-v2.md](tasks-v2.md)
- **기준 커밋**: deepagent `69cb15f` · 커넥터 0.7.0 · **백로그 ID**: DP-001 · **작성일**: 2026-12-21
- **MVP**: Phase 1~5 — hwpx · xlsx 를 내 PC와 엠파워에 저장(deepagent 약 6MD + 커넥터 MC-008 약 2~3MD). 양식 채우기(US4)는 그 뒤.
- **표기**: `[P]` 병렬 가능, `[USn]` 사용자 스토리. 시험을 구현보다 먼저. `[~]` 일부만 끝.
- **의존**: Phase 2 → 3 · 4. US3(엠파워)은 US1 · US2 변환기와 커넥터 MC-008 뒤. US4 는 US1 뒤.

## Phase 1: Setup
- [x] T001 설정 예시의 기본 형식 목록에 `.hwpx` · `.xlsx` 를 넣을지 사용자 확인 — config/config.toml — 12-21 사용자 결정 "넣기", 넣음
- [x] T002 한글 빈 HWPX · 엑셀 빈 XLSX 를 풀어 최소 구성 확인, plan Phase 0 에 적음 — specs/DA-009-hwpx-create/plan-v3.md
- [x] T003 [P] 시험 Markdown: 한글 10종(v2 T003) + 엑셀 6종(표 하나 · 여러 개 · 표+문단 · 숫자 형식 · `=` 칸 · 한자/특수문자) — tests/samples/office/

## Phase 2: Foundational
- [x] T004 시험 먼저: 지금 `markdown_to_docx` 결과를 표본으로 고정 — tests/test_document.py
- [x] T005 `md_blocks.parse_markdown` 으로 떼어 내고 `docx_file.py` 가 쓰게(T004 유지) — md_blocks.py · docx_file.py
- [x] T006 zip 날짜 · 순서 고정 도우미, 같은 입력 → 같은 bytes 시험 — md_blocks.py 또는 office_writer.py
- [x] T007 `office_writer.write_file(name, text)` + 시험(.md · .txt · .docx 결과가 지금과 같음, SC-007) — office_writer.py

## Phase 3: US1 — HWPX 내 PC (P1)
- [x] T008 [US1] 시험 먼저: zip · mimetype · 필수 항목 · 블록 수 · `read_document` 왕복 — tests/test_document.py
- [x] T009 [US1] `hwpx_file.py` (`hwpx_base/` 대신 모듈 안 상수, 공용 `office_parts.py`)
- [x] T010 [US1] `create_block.py` 에 `.hwpx`, `_prepare` 를 `write_file` 로, 도구 설명

## Phase 4: US2 — XLSX 내 PC (P1)
- [x] T011 [US2] 시험 먼저: zip 구조, `<f>` · vbaProject · externalLink 0(SC-004), 숫자/글자 판단 표, `=` 칸은 글자, 32,767자 초과 오류, `read_document` 왕복 — tests/test_document.py
- [x] T012 [US2] `xlsx_file.py` (`blocks_to_xlsx`)
- [x] T013 [US2] `create_block.py` 에 `.xlsx`, 도구 설명 "엑셀은 표 중심 문서에"

## Phase 5: US3 — 엠파워 저장 (P1)
- [x] T014 [US3] 시험 먼저: 가짜 `MpowerSaver` 로 `.hwpx` · `.xlsx` 저장 → 넘긴 bytes 가 `write_file` 결과와 같음(SC-005), 커넥터 거절 글 그대로 전함, 확장자 없으면 `.docx` — tests/test_mpower_save.py
- [x] T015 [US3] `file_writer` 포트, `save_block.py` 분기 · 설명 — save_block.py · da_app/app.py
- [~] T016 [US3] 커넥터 MC-008 구현 뒤(12-21 구현됨) 데모 서버에서 hwpx · xlsx 저장 → 웹에서 열기(사람 확인) — 12-21 저장 · 서버에서 다시 읽기 같음(사용자가 로그인 · [저장]), 웹에서 열기는 남음

## Phase 6: 확인
- [~] T017 한글 10 · 엑셀 6 표본을 한글 · 한컴 뷰어 · 엑셀 · 한셀에서 열기(SC-001), 변환 시간(SC-003) — report/ 평가 보고서 — 12-21: 한글 뷰어 6개 · 리브레오피스 16개 · 시간 잼. 한글 편집기 · 엑셀 · 한셀 · 윈도우는 남음
- [x] T018 deepagent · 커넥터 변환기를 같은 표본으로 해시 비교(SC-005) — 12-21: `tests/samples/office/hashes.json`(푼 내용 해시 32개)을 두 저장소가 함께 씀, 커넥터 사본과 파일 내용 비교 시험, 진짜 커넥터 연동 시험
- [x] T019 (2026-12-21) 만들기 측정에 hwpx 5 · xlsx 5 · 엠파워 저장 4문항 — 18/24(75%), SC-006 미달. 저장을 시도한 18문항은 형식 · 위치 모두 맞음, 틀린 6문항은 검색 뒤 내용을 되물음 (보고서 2차 추가) — tests/eval/measure_office.py

## Phase 7: US4 — 한글 양식 칸 채우기 (P2) — v2 T014~T018, 2026-12-25
- [x] v2 T014 시험 양식 2종 — 실제 서식 대신 지어낸 공문 · 출장보고서를 코드로 만듦 — tests/hwpx_samples.py. 실제 한글 문서 103개로도 확인(저장소에 넣지 않음)
- [x] v2 T015 시험 — tests/test_hwpx_template.py (57개)
- [x] v2 T016 칸 채우기 — hwpx_template.py (`HwpxTemplate`)
- [x] v2 T017 설정 읽기 · `create_document(template=)` — template_store.py · create_block.py
- [x] v2 T018 양식 등록 방법 — 따로 README 를 두지 않고 사용설명서 4.12 에 적음
- [x] 실제 모델 측정 — tests/eval/measure_template.py · report/한글양식채우기_평가보고서_20261225.md
- [ ] 사내에서 실제로 쓰는 양식, 한글 편집기 · 윈도우에서 열기 확인 (사람)
## Phase 8: US5 — 템플릿 목록 (P3) — v2 T019, 2026-12-25
- [x] `deepagent tools` 에 양식 · 칸, 못 쓰는 양식의 까닭. `doctor` 에도 주의 — toolblock.py(`detail_lines` · `problems`) · cli.py · doctor.py

## Phase 9: Polish
- [x] T020 사용설명서 4.12 에 한글 · 엑셀 절, 엠파워 저장 형식 — report/CLI_사용설명서_*.md
- [x] T021 spec 머리말 상태, wiki 카드 — specs/DA-009-hwpx-create/ · specs/wiki/DA-009-hwpx-create.md

## 나중(3단계, 별도 스펙) — 양식에 맞춘 초안
- 문서중앙화 · 내 PC 양식을 가져와 칸에 맞춰 초안 쓰기 (spec-v3 9장). 이번에는 만들지 않음.
