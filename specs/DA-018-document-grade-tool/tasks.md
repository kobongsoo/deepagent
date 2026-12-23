# Tasks: DA-018 문서 보안 등급 확인 도구

- **Spec**: [spec.md](spec.md) · **Plan**: [plan.md](plan.md) · **작성일**: 2026-12-23
- **표기**: `[P]` 병렬 가능, `[USn]` 사용자 스토리

## Phase 1: 바탕
- [x] T001 `ReadToolBlock` 을 `_setup` · `_open` 으로 나누기, 기존 시험 그대로 통과 — packages/da_tool_document/da_tool_document/read_block.py
- [x] T002 [P] `make_grade_checker` 에 조각 수 · 시간 덮어쓰기 — packages/da_app/da_app/grade_setup.py

## Phase 2: US1 · US2 — 등급 묻기, 모르면 모른다고 (P1) 🎯 MVP
- [x] T003 시험: 색인 문서 · 파일 · 같은 이름 여럿 · 권한 없음 · 폴더 밖 · 서버 꺼짐 · 일부만 봄 · 빈 문서 · 글을 돌려주지 않음 — tests/test_grade_tool.py
- [x] T004 `GradeToolBlock` · `check_grade` — packages/da_tool_document/da_tool_document/grade_block.py
- [x] T005 `grade_checker` 포트 · `[tools.grade]` — packages/da_app/da_app/app.py · config/config.toml
- [x] T006 실행 기록에 등급 — packages/da_core/da_core/runscope.py · packages/da_agent/da_agent/guard.py

## Phase 3: US3 — 꺼져 있으면 그대로 (P2)
- [x] T007 시험과 구현: 꺼져 있으면 목록에서 빼기, 정책이 줄인 읽기 폴더 따르기 — packages/da_app/da_app/config.py

## Phase 4: 마무리
- [x] T008 안전장치를 하나씩 빼서 시험이 실패하는지 확인
- [x] T009 실제 모델로 SC-001 ~ 003 · 005 측정 — tests/eval/measure_grade_tool.py
- [x] T010 웹 화면에서 처음 사례 다시 묻기
- [x] T011 평가 보고서 · 사용설명서 절 · spec.md 상태
