# Tasks: DA-012 도구 호출 평가 · 모델 비교 명령

- **Spec**: [spec.md](spec.md) · **Plan**: [plan.md](plan.md)
- **기준 커밋**: deepagent `dde0c46` · **백로그 ID**: DP-004 · **작성일**: 2026-12-22
- **MVP**: Phase 1~3(US1) — `eval --suite quick` 결과 JSON · md. US1 만으로 독립 검증 가능(SC-001 · SC-002 · SC-005).
- **의존**: Phase 2 → 모든 스토리. US2 는 US1 결과 파일 모양에 의존. US3 는 US1 뒤(US2 와 병렬 가능).
- **표기**: `[P]` 병렬 가능(다른 파일), `[USn]` 사용자 스토리. 시험을 구현보다 먼저.

## Phase 1: Setup
- [x] T001 측정 스크립트별 모델 설정 읽는 곳 · 출력 모양 · 소요 시간 조사, plan Phase 0 에 적음 — specs/DA-012-eval-command/plan.md
- [x] T002 [P] `[eval]` 절 예시(out_dir · regress_pt · suites) — config/config.toml
- [x] T003 [P] 가짜 측정 스크립트(인자로 받은 totals 를 --out 에 씀, 실패 · 지연 흉내) — tests/eval_fixtures/fake_measure.py

## Phase 2: Foundational
- [x] T004 시험 먼저: `DEEPAGENT_EVAL_LLM_MODEL` · `_BASE_URL` 이 있으면 [llm] 두 키만 바뀌고 다른 키 · 파일은 그대로, 없으면 지금과 같음 — tests/test_eval_cmd.py
- [x] T005 환경 변수 덮기(두 키만) `[bong][2026-12-22]` — packages/da_app/da_app/config.py
- [x] T006 [P] 시험 먼저: 측정 정의 · 묶음 읽기(없는 측정 이름 오류) — tests/test_eval_cmd.py
- [x] T007 [P] 측정 정의 · 묶음 — packages/da_app/da_app/eval/suites.py
- [x] T008 [P] `--out` 더하기(출력 줄은 그대로, 판정 그대로) — tests/eval/measure_mpower_safety.py · tests/eval/measure_tasks.py

## Phase 3: US1 — 한 명령 묶음 측정 · 결과 파일 (P1) 🎯 MVP
- [x] T009 [US1] 시험 먼저: 가짜 측정 2개 → 결과 JSON(run 메타 · measures) · md 2줄, 오류 측정은 error 로 남고 나머지 계속(종료 1), 덮어쓰기 없음(-2), Ctrl+C partial — tests/test_eval_cmd.py
- [x] T010 [US1] 하위 프로세스 실행 · 시간 · 상태 — packages/da_app/da_app/eval/runner.py
- [x] T011 [P] [US1] 측정별 결과 맞추기 함수 — packages/da_app/da_app/eval/adapters.py
- [x] T012 [P] [US1] 결과 JSON · md 쓰기, 답 200자 자르기 · `--no-answers` — packages/da_app/da_app/eval/store.py
- [x] T013 [US1] 시험 먼저: 서버에 없는 모델 → 시작 안 함 · 종료 2, 외부 주소 → `--allow-external` 없이 거부 — tests/test_eval_cmd.py
- [x] T014 [US1] `eval` 하위 명령 · 모델 확인 · 외부 주소 검사 — packages/da_app/da_app/cli.py · eval_cli.py
- [x] T015 [US1] 실제 8085 로 quick 1회 + 각 스크립트 따로 1회 → 값 같음(SC-002, 3회) · config 지문 그대로(SC-005) → 같은 실행의 점수는 모두 같음. 따로 돌린 3회 중 `first_action` 1회가 135(나머지 138), `office` 는 1회만 — report/DA-012_측정자료_YYYYMMDD/

## Phase 4: US2 — 비교 · 회귀 (P2)
- [x] T016 [US2] 시험 먼저: 측정별 차이 · ▼ · 새로 틀린 문항 · 한쪽에만 있는 측정 "—" · 커밋 다름 경고 · 종료 코드 — tests/test_eval_cmd.py
- [x] T017 [US2] `compare` · `list` — packages/da_app/da_app/eval/compare.py · store.py · cli.py
- [x] T018 [US2] 일부러 넣은 회귀 3문항 → 3/3 찾기(SC-003) — report/DA-012_측정자료_YYYYMMDD/

## Phase 5: US3 — '검색을 했는가' 지표 (P3)
- [x] T019 [US3] 시험 먼저: 문서 질문인데 검색 · 읽기 호출 0 → no_search 1 — tests/test_eval_cmd.py
- [x] T020 [US3] tasks_read · mpower_tasks 결과에 no_search 칸, adapters · md 표에 "검색 누락 n건" — tests/eval/measure_tasks.py · packages/da_app/da_app/eval/adapters.py

## Phase 6: Polish
- [x] T021 [P] doctor 에 "EVAL 환경 변수가 켜져 있음" 경고 한 줄 — packages/da_app/da_app/doctor.py
- [x] T022 [P] 사용설명서 eval 절(명령 · 결과 읽는 법 · 회귀 기준) — report/CLI_사용설명서_20261219.md
- [x] T023 평가 보고서(SC-001~005 결과. 서버에 도구 쓰는 모델이 하나뿐이라 두 모델 비교 예는 없음) — report/평가자동화_평가보고서_YYYYMMDD.md
- [x] T024 spec.md 머리말 상태 갱신 — specs/DA-012-eval-command/spec.md

## Phase 7: 인용 정확도 (2026-12-22 추가, 사용자 요청)
- [x] T025 시험 먼저: 맞음 · 틀림 · 없음 세기, 목록만 본 답은 빼기, 회귀, 예전 결과와 견주기 — tests/test_eval_cmd.py
- [x] T026 `evidence_seen` · 스크립트 `--out` 칸 · adapters · 표 · compare — packages/da_core · da_agent · da_app/eval/ · tests/eval/
- [x] T027 실제 8085 측정 65/65, 되풀이 53/53 — report/eval/20261222-1614 · 1624
