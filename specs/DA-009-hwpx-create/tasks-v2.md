# Tasks: DA-009 한글(HWPX) 문서로 저장하기

- **Spec**: [spec-v2.md](spec-v2.md) · **Plan**: [plan.md](plan.md)
- **기준 커밋**: deepagent `69cb15f` · **백로그 ID**: DP-001 · **작성일**: 2026-12-21
- **MVP**: Phase 1~3(US1) — Markdown 초안을 기본 HWPX로 저장(약 4MD). US2(양식 채우기)는 행정 표준 공문 서식으로 시작(고객 양식은 받으면 추가).
- **v2(2026-12-21)**: 바탕은 XML 직접 생성 확정, 첫 양식은 행정 표준 공문 서식.
- **표기**: `[P]` 병렬 가능(다른 파일), `[USn]` 사용자 스토리. 시험을 구현보다 먼저.
- **의존**: T001~T003 결과 → T008. US2 는 US1 · 양식 파일 확보 뒤. US3 는 US2 뒤.

## Phase 1: Setup (먼저 확인)
- [ ] T001 한글에서 만든 빈 HWPX를 풀어 필수 항목 · header.xml 최소 구성 확인, plan Phase 0-1 에 적음 — specs/DA-009-hwpx-create/plan.md
- [ ] T002 [P] 직접 생성본 · 빈 HWPX 기반본 열림 비교 실험(최소 본문 1개), 빠진 필수 요소 기록 — specs/DA-009-hwpx-create/plan.md (python-hwpx 는 쓰지 않음, 2026-12-21 확정)
- [ ] T003 [P] 시험 Markdown 10종(제목 3단계 · 중첩 목록 · 번호 목록 · 표 · 굵게 · 한자 · 특수문자 · 빈 줄 · 긴 문단 · `코드` 글자 그대로) — tests/samples/hwpx/

## Phase 2: Foundational
- [ ] T004 시험 먼저: 지금 `markdown_to_docx` 결과를 시험 10종으로 고정(문단 글 · 스타일 이름) — tests/test_document.py
- [ ] T005 `parse_markdown` 을 `md_blocks.py` 로 떼어 내고 `docx_file.py` 가 쓰게 바꿈(T004 통과 유지) — packages/da_tool_document/da_tool_document/md_blocks.py · docx_file.py

## Phase 3: US1 — HWPX로 저장 (P1) 🎯 MVP
- [ ] T006 [US1] 시험 먼저: zip 첫 항목 mimetype 무압축, 필수 항목 존재, section0.xml 이 lxml 로 읽힘, 제목 · 목록 · 표 수가 블록 수와 같음(FR-001 · 002) — tests/test_document.py
- [ ] T007 [US1] 시험 먼저: 만든 hwpx 를 `read_document` 경로(파서)로 다시 읽어 원문 줄과 비교(FR-005, SC-002) — tests/test_document.py
- [ ] T008 [US1] 고정 XML 조각 — packages/da_tool_document/da_tool_document/hwpx_base/
- [ ] T009 [US1] `markdown_to_hwpx(text) -> bytes` — packages/da_tool_document/da_tool_document/hwpx_file.py
- [ ] T010 [US1] 시험 먼저: `.hwpx` 허용 · 설정에 없으면 거부 · 변환 실패는 승인 전 오류 · 같은 이름이면 새 이름(FR-003 · 004) — tests/test_document.py
- [ ] T011 [US1] `DEFAULT_EXTENSIONS` 에 `.hwpx`, `_prepare` 분기, 도구 설명에 한글 파일 안내 — packages/da_tool_document/da_tool_document/create_block.py
- [ ] T012 [US1] 설정 예시 — config/config.toml
- [ ] T013 [US1] 한글 · 한컴 뷰어에서 10종 열기(사람 확인, SC-001), 변환 시간(SC-003) — report/ 평가 보고서

## Phase 4: US2 — 양식 템플릿 채우기 (P2)
- [ ] T014 [US2] 행정 표준 공문 서식 · 사내 보고서 양식을 한글에서 HWPX로 저장하고 `{{칸}}` 표시를 넣은 시험 파일(출처 기록) — tests/samples/hwpx/templates/
- [ ] T015 [US2] 시험 먼저: 칸 채우기 후 칸 밖 XML 동일(SC-004), 쪼개진 run 칸 찾기, 필수 칸 빔 · 없는 템플릿 오류(FR-006 · 007) — tests/test_document.py
- [ ] T016 [US2] `fill_template(path, fields)` — packages/da_tool_document/da_tool_document/hwpx_template.py
- [ ] T017 [US2] `templates` 설정 읽기 · 깨진 양식은 그 템플릿만 끄기, `create_document(template=)` 인자 — packages/da_tool_document/da_tool_document/create_block.py
- [ ] T018 [US2] 양식 등록 방법 — config/templates/hwpx/README.md

## Phase 5: US3 — 템플릿 목록 (P3)
- [ ] T019 [US3] `deepagent tools` 에 템플릿 · 칸 표시(블록 info 로) — packages/da_tool_document/da_tool_document/create_block.py

## Phase 6: Polish
- [ ] T020 DA-004 만들기 측정 10문항에 hwpx 요청 5문항 추가, 형식 선택 정확도(SC-005) — tests/ 측정 문항 · report/
- [ ] T021 사용설명서 4.12(새 문서 만들기)에 한글 파일 절 — report/CLI_사용설명서_*.md
- [ ] T022 spec 머리말 상태, wiki 카드 확인 — specs/DA-009-hwpx-create/spec.md · specs/wiki/DA-009-hwpx-create.md
