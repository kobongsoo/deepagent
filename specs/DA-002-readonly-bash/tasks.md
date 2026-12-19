# Tasks: DA-002 읽기 전용 bash

- [x] T001 패키지 뼈대 · 설정 절 — packages/da_tool_shell, config/config.toml
- [x] T002 macOS 격리와 시작할 때 확인 (FR-002 ~ 004 · 006) — isolation.py
- [x] T003 실행기: 상한 · 환경 비우기 · 자식 정리 · 한글 이름 (FR-007 ~ 009) — runner.py
- [x] T004 블록: 도구 · 규칙 · 설정 검사 (FR-001 · 005 · 010) — block.py
- [x] T005 자동 시험 (SC-002) — tests/test_shell.py
- [x] T006 실제 모델 30문항 · 도구 선택 20문항 · 시간 (SC-001 · 003 · 004)
- [x] T007 사용설명서 갱신
- [x] T008 리눅스 `bubblewrap` — 도커 리눅스에서 시험. 실제 쓸 서버에서 `doctor` 와 `tests/test_shell.py` 로 한 번 더 확인할 것
- [x] T009 윈도우 격리 코드 — WSL2 안의 `bubblewrap` (`isolation_windows.py`). 도커 리눅스에서 가짜 `wsl.exe` 로만 시험
- [ ] T010 윈도우 실기 검증 — WSL2 가 되는 윈도우에서 plan 8장의 확인 목록
