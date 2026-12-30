# Tasks: DA-031 서식 문서 항목 추출

- **Spec**: [spec.md](spec.md) · **Plan**: [plan.md](plan.md) · **작성일**: 2026-12-28 · **기준 커밋**: deepagent `151db5b` · **백로그 ID**: DP-026
- **표기**: `[P]` 병렬 가능, `[USn]` 사용자 스토리. 시험을 구현보다 먼저 쓴다.
- **MVP**: Phase 1 ~ 4 (US1 + US2). 터미널 · 웹 채팅에서 표와 근거 · "확인 필요"가 보이는 데까지. 저장(US3)은 MVP 다음.
- **의존**: Phase 2 → 모든 스토리. US2 는 US1 의 결과 모양 위에서, US3 은 US1 뒤, US4 는 Phase 2 의 schema.py 뒤라 US1 과 병렬 가능. DA-022 의 `korean_facts.py` · `citation.py` 는 고치지 않고 불러 쓴다.

## Phase 1: Setup
- [x] T001 JSON 모양 출력 확인(json_schema · guided_json · 지시만), 결과를 plan Phase 0 에 적기 — specs/DA-031-form-field-extract/plan.md
- [x] T002 [P] 지어낸 계약서 · 청구서 · 공문 30건(hwp · pdf · docx 섞음, 인젝션 문서 3건 포함)과 정답 json — tests/eval/extract_docs/
- [x] T003 [P] 패키지 뼈대와 설치 의존 — packages/da_tool_extract/pyproject.toml · packages/da_tool_extract/da_tool_extract/__init__.py · packages/da_app/pyproject.toml
- [x] T004 [P] `[tools.extract]` 절(기본 꺼짐)과 기본 칸 목록 예시 — config/config.toml · config/extract_fields/계약서.yaml

## Phase 2: Foundational
- [x] T005 [P] 자료형 FieldDef · FieldSchema · FieldValue · DocExtraction · ExtractionTable, `RunScope.last_extraction` — packages/da_core/da_core/contracts.py · packages/da_core/da_core/runscope.py
- [x] T006 시험 먼저: 칸 목록 YAML 읽기 · 틀린 파일 · 칸 수 상한 · 말로 준 칸 → 임시 목록 — tests/test_extract_schema.py
- [x] T007 칸 목록 읽기 · 검사 — packages/da_tool_extract/da_tool_extract/schema.py
- [x] T008 시험 먼저: 사내 주소가 아니면 포트를 만들지 않음, JSON 이 깨지면 한 번 다시 묻기, 시간 상한 — tests/test_extract_tool.py
- [x] T009 사내 LLM 포트와 `make_field_reader()` · `ports["field_reader"]`, 블록 등록 — packages/da_adapters/da_adapters/field_reader.py · packages/da_app/da_app/app.py · packages/da_app/da_app/policy.py

## Phase 3: User Story 1 — 정한 칸을 여러 문서에서 뽑아 표로 본다 (P1) 🎯 MVP
- [x] T010 [US1] 시험 먼저: 칸과 관련 있는 조각 고르기, 글자 수 상한, 표 조각 앞뒤 붙이기 — tests/test_extract_tool.py
- [x] T011 [US1] 조각 고르기 — packages/da_tool_extract/da_tool_extract/narrow.py
- [x] T012 [US1] 지시 · JSON 모양(조각 번호 붙인 자료), 준 조각에 없는 번호의 값 버리기 — packages/da_tool_extract/da_tool_extract/prompt.py
- [x] T013 [US1] 시험 먼저: 폴더 5건 → 5줄 표, 값마다 문서 · 쪽 · 절, 없는 칸은 "찾지 못함", 읽기 폴더 밖 거절, 권한 없는 d_ 문서 빼기, max_files 넘침 알림 — tests/test_extract_tool.py
- [x] T014 [US1] `extract_fields` 도구(파일 · 폴더 · d_ 입력, 진행 알림, 문서별 실패 넘기기) — packages/da_tool_extract/da_tool_extract/block.py
- [x] T015 [US1] [P] 결과 → Markdown 표 · 개수 요약 — packages/da_tool_extract/da_tool_extract/table.py

## Phase 4: User Story 2 — 원문에 없는 값은 "확인 필요" (P1) 🎯 MVP
- [x] T016 [US2] 시험 먼저: 같은 금액 다른 표기(₩48,000,000 · 4,800만원 · 금 사천팔백만원정), 바꾼 금액 · 날짜, 사람 이름 글자 일치 — tests/test_extract_verify.py
- [x] T017 [US2] 원문 대조(korean_facts 불러 쓰기, 모자란 표기는 여기서만 더함) — packages/da_tool_extract/da_tool_extract/verify.py
- [x] T018 [US2] 시험 먼저: 글 저장을 끈 실행 기록에 값이 없고 개수만 있음 — tests/test_history.py
- [x] T019 [US2] 기록에 개수만 남기기 — packages/da_adapters/da_adapters/recorder.py

## Phase 5: User Story 3 — 표를 엑셀로 저장 (승인) (P2)
- [x] T020 [US3] 시험 먼저: 승인 카드 내용, 거절이면 파일 없음, 덮어쓰기 없음, xlsx 값 = 화면 표 값, 예약 · MCP 에는 저장 도구 없음 — tests/test_extract_tool.py
- [x] T021 [US3] `save_extracted` 도구(`last_extraction` → `blocks_to_xlsx` → `file_writer`, approval_reason) — packages/da_tool_extract/da_tool_extract/block.py · packages/da_tool_extract/da_tool_extract/table.py

## Phase 6: User Story 4 — 칸 목록을 파일로 두고 다시 쓴다 (P3)
- [x] T022 [US4] 시험 먼저: 이름으로 부르기 · 없는 이름 · `doctor` 가 틀린 파일을 알림 · 레시피에서 이름으로 부르기 — tests/test_extract_schema.py · tests/test_recipes.py
- [x] T023 [US4] `problems()` · `detail_lines()`(칸 목록 수 · 문제), 레시피 허용 도구에 쓸 수 있게 — packages/da_tool_extract/da_tool_extract/block.py

## Phase 7: Polish
- [x] T024 측정 스크립트(SC-001~004, 인젝션 3건 따로) — tests/eval/measure_extract.py
- [x] T025 30건으로 재고 json_mode 기본값 정하기 — report/서식항목추출_평가보고서_YYYYMMDD.md · config/config.toml
- [x] T026 [P] 사용 설명(칸 목록 쓰는 법) — specs/DA-031-form-field-extract/서식항목추출_사용설명서_20261228.md
- [x] T027 [P] 전체 시험 회귀, spec.md 머리말 상태 고치기 — tests/ · specs/DA-031-form-field-extract/spec.md

## 합계
- 작업 27개 (MVP = T001 ~ T019, 19개)

## 구현하며 달라진 것 (2026-12-28)
- 도구 인자 `schema` 는 `list_name`, 자료형의 칸 이름은 `field_schema` 로 했다. `schema` 는 pydantic 이 이미 쓰는 이름이다.
- 표는 모델이 쓰지 않고 프로그램이 답 아래에 붙인다. 모델이 값을 다시 적다가 바꾸는 일을 막는다.
- 마지막 표는 `RunScope` 가 아니라 블록이 대화마다 둔다. 다음 질문에서 "엑셀로 저장해 줘"가 되게 하려는 것이다.
- `max_total_sec`(300초)를 더했다. 이 도구의 시간은 `[agent].time_budget_sec` 에 넣지 않는다.
- 블록은 `da_core` 만 불러 쓸 수 있어, 파일 찾기 · 저장 · 값 대조 함수는 포트 `extract_desk` 로 받는다.
- T019: `recorder.py` 는 고치지 않았다. 도구 호출 기록의 `extraction` 에 칸 이름과 개수만 넣는다.
- T002: hwp 를 만들 도구가 없어 hwpx 로 대신했다. 규칙을 고친 뒤 잴 문서 12건을 더 만들었다.
- 쪽도 절도 없는 문서의 근거는 청크 번호로 보인다. `deepagent parse` 의 번호와 같다.
- 웹 채팅이 답 속의 표를 그리게 했다.
