# Tasks: 파싱 · 청킹 결과 보기 · 검수

- **Feature ID**: DA-032 · **스펙**: [spec.md](spec.md) · **계획**: [plan.md](plan.md)
- **작성일**: 2026-12-28 · **상태**: 구현 · 측정 끝 (23/24, 남은 것 T023 윈도우 확인)
- **기준 커밋**: deepagent `151db5b`
- **백로그 ID**: DP-028
- **이어받는 작업**: DA-001 T017 (`parse` 명령) — 이 파일의 US1 로 갈음한다. DA-001 tasks.md 는 고치지 않는다.

형식: `- [ ] T번호 [P] [US] 설명 — 파일 경로` · [P] = 다른 파일이라 함께 해도 됨 · 테스트를 먼저 쓴다.

## Phase 1: Setup

- [x] T001 `[parse_issues]` 절 추가(save_text = false, text_head_chars = 400) — config/config.toml
- [x] T002 [P] 시험용 문서 준비: hwpx_samples 로 표 · 절이 있는 hwpx 1건, docx 1건 생성 도우미 (tests/hwpx_samples.py 를 불러 씀, 고치지 않음) — tests/parse_samples.py

## Phase 2: Foundational

- [x] T003 [P] 시험: ParsedDoc → ParseView 변환(순번 · 절 경로 · 쪽 없음 표시 · has_table 판정 · NFC 제목) — tests/test_parse_view.py
- [x] T004 ParseView 변환 · 표 판정 · 색인 방법 지문 계산(da_index/block.py `_index_hash` 와 같은 식) — packages/da_app/da_app/parse_view.py
- [x] T005 [P] 시험: 기록 칸 · 기본 글 없음 · save_text 켬 · 같은 청크 여러 번 — tests/test_parse_issues.py
- [x] T006 ParseIssue 기록기(덧붙이기, 파일 0600, 파일 sha256) · 요약 — packages/da_app/da_app/parse_issues.py

## Phase 3: US1 — CLI 로 파싱 결과 보기 (P1) 🎯 MVP

- [x] T007 [US1] 시험: `parse 파일` 사람용 출력 · `--json` · `--markdown` · `--limit` — tests/test_parse_view.py
- [x] T008 [US1] 시험: 파서 오류 → stderr 이유 · 종료 코드 1, DLL 없음 → 2, read_roots 밖 → 3 — tests/test_parse_view.py
- [x] T009 [US1] 시험: 서버 주소가 틀려도 동작(App 을 만들지 않음) — tests/test_cli.py
- [x] T010 [US1] `parse` 하위 명령 · 인자 · `_main` 가벼운 분기(App 없이 StructDocParser 만) — packages/da_app/da_app/cli.py
- [x] T011 [US1] 사람용 출력 · JSON 출력 — packages/da_app/da_app/parse_view.py
- [x] T012 [US1] 통합 시험: 실제 파서로 Indexer 청크와 수 · 순번 · 글 일치(SC-001), dylib 없으면 건너뜀 — tests/test_parse_real.py

**체크포인트**: US1 만으로 현장에서 "파싱 문제인가"를 확인할 수 있다(MVP).

## Phase 4: US2 — 웹 [색인] 탭 '파싱 보기' (P2)

- [x] T013 [US2] 시험: `/api/index/parse` 허용 · 보기 범위 밖 · 허락 폴더 밖 · m_ 문서 · 원본 없음 · 색인 중(409) — tests/test_web_media.py
- [x] T014 [US2] `MediaDesk.parse_view(doc_id, offset, limit)` — visible_document · allowed_path 재사용 — packages/da_app/da_app/web/desk.py
- [x] T015 [US2] 경로 추가 `GET /api/index/parse` — packages/da_app/da_app/web/media_routes.py
- [x] T016 [US2] [색인] 탭 문서 줄 [파싱 보기] · 청크 목록 · 펼치기 · 지문 다름 알림 · [더 보기] — packages/da_app/da_app/web/static/find.js
- [x] T017 [US2] 실행 기록에 parse_view 이름 · 청크 수만 남기기 — packages/da_app/da_app/web/desk.py

## Phase 5: US3 — '문제 있음' 표시 · 회귀 문항 (P3)

- [x] T018 [US3] 시험: CLI `--issue N --kind` · 웹 `POST /api/index/parse/issue` · 잘못된 종류 거절 — tests/test_parse_issues.py · tests/test_web_media.py
- [x] T019 [US3] CLI `--issue` · `--issues` 요약(지금 파서로 다시 읽어 지문 바뀜 표시) — packages/da_app/da_app/cli.py · parse_issues.py
- [x] T020 [US3] 웹 [문제 있음] 버튼 · 종류 고르기 · `POST /api/index/parse/issue` — web/media_routes.py · web/desk.py · web/static/find.js
- [x] T021 [US3] 관리자 정책 잠금 키 `parse_issues.save_text` — packages/da_app/da_app/policy.py (+ tests/test_policy.py 한 문항)

## Phase 6: Polish

- [x] T022 [P] SC-003 측정(기록 30건, 글 포함 검사 0) · SC-004 측정(청크 200개 문서) · SC-005 거절 10건 — tests/test_parse_issues.py · tests/test_web_media.py
- [ ] T023 [P] 윈도우에서 `parse` 한 번 확인(경로 · NFC) — report 에 기록
- [x] T024 평가 보고서 · spec.md 머리말 상태 갱신 — report/파싱보기_평가보고서_YYYYMMDD.md · specs/DA-032-parse-view-review/spec.md

## 의존 관계

- T001 → T006 · T019 · T021 / T003 → T004 / T005 → T006
- US1(T007~T012)은 Phase 2 뒤. US2 는 US1 의 parse_view.py 를 씀. US3 는 T006 과 US1(CLI) · US2(웹 버튼) 뒤
- 병렬: T002 · T003 · T005 / T013 과 T018 의 시험 작성

## MVP 범위

Phase 1 ~ 3 (T001 ~ T012): CLI `parse` 와 JSON 출력, 서버 없이 동작, 색인 청크와 일치. = DA-001 T017 완료.

## 합계

- 작업 24개 (Setup 2 · Foundational 4 · US1 6 · US2 5 · US3 4 · Polish 3)
- 예상 공수: 2.5 인일 (MVP 1인일 · US2 0.8 · US3 0.5 · 마무리 0.2)
