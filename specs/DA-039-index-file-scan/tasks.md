# Tasks: 색인 전 파일 안전 검사 (매크로 · 암호 걸린 파일 · 선택 백신 엔진)

- **Feature ID**: DA-039 · **스펙**: [spec.md](spec.md) · **계획**: [plan.md](plan.md)
- **작성일**: 2026-12-30 · **상태**: Draft (0/32)
- **기준 커밋**: deepagent `f40d72e` (2026-12-30 확인)
- **백로그 ID**: DP-034
- **MVP**: Phase 1 ~ 3 (US1 색인할 때 매크로 · 암호 파일 건너뛰기). US1 만으로 "걸린 파일은 파싱 · 색인하지 않고 이유가 남음"을 혼자 시험할 수 있다.

형식: `- [ ] T번호 [P] [US] 설명 — 파일 경로` · [P] = 다른 파일이라 함께 해도 됨 · 코드 주석은 `[bong][YYYY-MM-DD]` 와 DA-039

## Phase 1: Setup

- [x] T001 새 블록 뼈대(`pyproject.toml` dependencies = ["da_core", "oletools"], `__init__.py`) — packages/da_scan/pyproject.toml · packages/da_scan/da_scan/__init__.py
- [x] T002 [P] 의존 패키지 사용권 확인표(oletools · olefile · msoffcrypto-tool · pcodedmp 등)와 고정 판 정하기, requirements.txt 에 고정 판 한 줄과 `-e packages/da_scan` — requirements.txt
- [x] T003 [P] `[index.scan]` · `[index.scan.clamav]` 절 추가(기본 `enabled = false`) — config/config.toml
- [x] T004 [P] 관리자 정책 예시에 잠그는 주석 두 줄(`"index.scan.enabled" = true`, `"index.scan.on_detect" = "skip"`) — config/policy.example.toml
- [x] T005 [P] 표본 만들기 도우미(암호 OOXML 은 시험 때 생성, 해롭지 않은 MsgBox 매크로 doc · xls · ppt · docm · xlsm · 이름만 바꾼 docx · 암호 hwp · hwpx · 암호 PDF 는 파일로) — tests/scan_samples.py · tests/samples/scan/

## Phase 2: Foundational (모든 스토리의 바탕)

- [x] T006 [P] 시험: 설정 값 검사(모르는 엔진 · on_detect · on_error · macro 값, 음수 상한, clamd 주소가 로컬이 아님 → ConfigError, 키 이름이 메시지에 있음) — tests/test_index_scan.py
- [x] T007 [P] 시험: 가짜 검사기로 판정 → 처리(clean · warned · blocked · error 와 on_error), 지문 캐시(같은 지문은 한 번) — tests/test_index_scan.py
- [x] T008 `ScanVerdict` · `ScanBlocked` 모델, `IndexReport.blocked = []` (비면 보고에 칸 없음) — packages/da_core/da_core/contracts.py
- [x] T009 [P] `FileScanner` 프로토콜(fingerprint · scan · describe) — packages/da_core/da_core/ports.py
- [x] T010 `scan_settings(config)` — `[index.scan]` 읽기 · 값 검사 (FR-016, FR-011 로컬 주소만) — packages/da_app/da_app/config.py
- [x] T011 `NoFileScanner`(꺼짐 = 늘 clean) · `LocalFileScanner` 뼈대(엔진 차례, 크기 상한, 지문 캐시, on_error 반영) — packages/da_scan/da_scan/scanner.py
- [x] T012 일꾼 프로세스(파일 하나 → 판정 dict, 시간 상한을 넘으면 부모가 끝내고 새로 띄움) — packages/da_scan/da_scan/worker.py
- [x] T013 [P] 내용으로 형식 가리기(OLE · zip · PDF · 그 밖, 확장자를 믿지 않음) — packages/da_scan/da_scan/sniff.py

## Phase 3: User Story 1 — 색인할 때 매크로 · 암호 파일 건너뛰기 (P1) 🎯 MVP

- [x] T014 [P] [US1] 시험(실제 엔진, oletools 없으면 skip): 매크로 표본 전부 blocked · 이름만 바꾼 docx 도 잡힘, 깨끗한 `tests/samples` 는 clean (SC-001 · SC-003) — tests/test_scan_engines.py
- [x] T015 [P] [US1] 시험(실제 엔진): 암호 OOXML · 옛 Office · hwp · hwpx 는 blocked, 암호 PDF 는 warned (SC-002) — tests/test_scan_engines.py
- [x] T016 [P] [US1] 시험(가짜 파서 · 임베더 · 저장소): 5건 폴더에서 파서는 깨끗한 3건만 불림, 보고에 blocked 2건, 진행 줄 "안전 검사: … — 건너뜀", 예전에 색인된 걸린 문서는 청크가 지워짐, 꺼짐이면 지금과 같음 (FR-001 · 005 · 007, SC-007) — tests/test_index_scan.py
- [x] T017 [P] [US1] 시험: parse_issues.jsonl 의 파일 단위 줄 칸(scope · kind · engine · action · source), 글 · 매크로 코드 · 경로 없음(30줄, SC-006), `ParseIssueBook.read` 가 그 줄을 받음 — tests/test_index_scan.py
- [x] T018 [US1] 매크로 엔진 — OLE VBA 저장소 · OOXML vbaProject.bin · 매크로 시트(any), olevba + mraptor 의심 판정(suspicious), 뽑은 매크로 글은 버림 — packages/da_scan/da_scan/macro.py
- [x] T019 [US1] 암호 엔진 — OOXML 암호 컨테이너 · msoffcrypto 옛 Office · hwp FileHeader 속성 비트 · hwpx manifest · zip 항목 플래그 · PDF /Encrypt(경고) — packages/da_scan/da_scan/encrypted.py
- [x] T020 [US1] `Indexer(scanner=None)`, `_index_one` 에서 지문 뒤 · 안 바뀜 판단 앞에 검사, 걸리면 기존 문서 `remove_document` + `_mark_failed(이유)` + `report.blocked`, 파싱 뒤 지문이 다르면 실패 — packages/da_index/da_index/block.py
- [x] T021 [US1] `SCAN_KINDS` 표, `add_file_issue()`(chunk_no 0 · 빈 chunk_fingerprint), 경로는 남기지 않음 — packages/da_app/da_app/parse_issues.py
- [x] T022 [US1] `RecordingScanner` — 포트를 감싸 blocked · warned 를 파일 단위로 적음(source 칸) — packages/da_app/da_app/scan_record.py
- [x] T023 [US1] 검사기 만들어 `Indexer` 에 넘김(꺼지면 NoFileScanner) — packages/da_app/da_app/app.py
- [x] T024 [US1] `format_report` 에 "안전 검사로 건너뜀 N건"과 파일별 이유 (CLI index · index_documents 공용) — packages/da_tool_index/da_tool_index/block.py

**체크포인트**: T014~T017 통과, quickstart 1~5 손 확인. 여기까지가 MVP.

## Phase 4: User Story 2 — read_document 도 같은 검사 (P2)

- [x] T025 [P] [US2] 시험: 걸리면 `read_text` 가 안 불리고 정한 거절 문구, 같은 지문은 다시 검사 안 함, `check_read = false` 면 검사 안 함, 볼 수 없는 문서는 권한 거절이 먼저, `check_grade` 도 막힘 (FR-010) — tests/test_index_scan.py
- [x] T026 [US2] `info().ports` 에 "file_scanner", `_open` 의 권한 확인 뒤 검사 → 거절 문구 — packages/da_tool_document/da_tool_document/read_block.py
- [x] T027 [US2] `ports["file_scanner"]` 꽂기(source="read" 로 감싼 것) — packages/da_app/da_app/app.py

## Phase 5: User Story 3 — 화면 표시 · ClamAV 선택 엔진 · doctor (P3)

- [x] T028 [P] [US3] 시험: 웹 작업 보고에 blocked, 올린 파일이 걸리면 보관 파일 지움 · 오류 문구, UNI-INDEX 우회(걸린 것이 있으면 깨끗한 파일만 하나씩 · prune 빠짐 알림), clamd 가 있으면 EICAR → malware(없으면 skip), clamd 없음 + required=false/true, `parse --issues` 의 "파일 전체" 표시 — tests/test_index_scan.py · tests/test_scan_engines.py
- [x] T029 [US3] clamd 로컬 소켓(PING · VERSION · INSTREAM, 로컬 주소만, StreamMaxLength 초과 → error) — packages/da_scan/da_scan/clamav.py
- [x] T030 [US3] `scan_then_index()` — UniIndexer.index 와 웹이 함께 씀, desk `_run_job` · `_finish_upload` 연결, find.js 에 "안전 검사로 건너뜀" 줄 — packages/da_adapters/da_adapters/uni_store.py · packages/da_app/da_app/web/desk.py · packages/da_app/da_app/web/static/find.js
- [x] T031 [US3] doctor 줄(켜짐 · 엔진 · 판 · ClamAV 시그니처 날짜 · max_age_days 경고 · hwp 매크로 미지원), `parse --issues` 의 scope=file 표시와 다시 파싱 비교에서 빼기 — packages/da_app/da_app/doctor.py · packages/da_app/da_app/parse_cli.py

## Phase 6: Polish

- [x] T032 측정: SC-001~006(표본 판정 · 오탐 0 · 파일당 시간 중앙값 · 소켓 막은 시험 · 기록 글 0건)과 기존 시험 회귀(SC-007) → 평가 보고서 (사용권 확인표 포함) — tests/eval/measure_index_scan.py · specs/DA-039-index-file-scan/색인안전검사_평가보고서_20261230.md

> 2026-12-30: 계획과 달라진 것 — oletools 는 GPLv3 인 pcodedmp 가 딸려 와 쓰지 않고 olefile(BSD)만 씀. `NoFileScanner` 는 만들지 않음(꺼지면 검사기 없음). check_grade · 서식 추출도 검사함. ClamAV 는 흉내 낸 서버로만 시험.

## 의존 관계

- T001 → T011 · T012 · T013 → T018 · T019 → T020
- T003 → T010 → T023 · T027
- T008 · T009 → T011 · T020 · T026
- T021 → T022 → T023 · T027
- US2(T026 · T027)는 T022 뒤. US3(T029~T031)는 T020 · T022 뒤
- 시험 작업(T006 · T007 · T014~T017 · T025 · T028)은 그 스토리의 구현보다 먼저 쓰고, 처음에는 실패해야 한다
- 실제 엔진 시험(T014 · T015)과 측정(T032)은 T002 의 설치 뒤에만 돈다. 그 전에는 가짜 검사기 시험(T016 · T017)으로 MVP 흐름을 확인한다

## 합계

- 작업 32개 (Setup 5 · Foundational 8 · US1 11 · US2 3 · US3 4 · Polish 1)
- MVP(Phase 1~3) 24개
- 시작 조건: 의존 패키지 사용권 확인(T002), 기본 매크로 판정(any · suspicious)과 ClamAV 설치 · 시그니처 반입 방식을 보안 담당과 정함 (spec.md [NEEDS CLARIFICATION])
