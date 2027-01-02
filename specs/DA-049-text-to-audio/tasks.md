# Tasks: 글을 음성 파일로 만들기 (DA-049)

- **스펙**: [spec.md](spec.md) · [plan.md](plan.md) · **기준 커밋**: deepagent `7da051d` · **백로그 ID**: 없음
- `[P]` = 함께 할 수 있음. 시험을 먼저 쓴다.

## Phase 1: 준비

- [x] T001 기본 목소리 정하기 (사용자) — `목소리표본/` 을 듣고 고름 → **B(sohee)**
- [x] T002 [P] Qwen 의 이용 정책이 따로 있는지, 기술 보고서에 학습 데이터가 적혔는지 확인 — `plan.md` 결정 1에 적음
- [x] T003 새 패키지 `packages/da_tool_audio` 와 `[tools.audio]` 절, 값 검사 — `pyproject.toml` · `requirements.txt` · `config/config.toml` · `da_app/config.py`

## Phase 2: 함께 쓰는 바탕

- [x] T004 [P] 읽는 말 시험 문항 만들기 — `tests/test_audio_reading.py` (규칙을 짤 때 보는 것 40개) · `tests/eval/audio_cases.json` (SC-001 용 새 문장 60개, 규칙을 다 짠 뒤에 봄)
- [x] T005 숫자 · 날짜 · 시각 · 전화 · 단위 · 약어를 읽는 말로 — `da_tool_audio/reading.py`
- [x] T006 [P] 표 · 근거 번호 · 링크 빼기, 문단 나누기, 길이 어림 — `da_tool_audio/script.py`
- [x] T007 차례 잡기 · 남은 메모리 보기를 `da_core` 로 옮기고 그림 도구가 그것을 쓰게 함 — `da_core/heavy_job.py` · `da_tool_image/painter.py` (그림 시험 그대로 통과)

## Phase 3: US1 문서 전체를 음성으로 (P1) 🎯 MVP

- [x] T008 [US1] 시험: 거절하면 아무 일도 없음, 같은 이름, 너무 긴 글, 메모리 모자람, 멈춤, 꺼짐 — `tests/test_audio_tool.py` (가짜 음성 프로그램)
- [x] T009 [US1] 소리 만드는 프로그램과 띄우기 — `da_tool_audio/speak.py` · `speaker.py`
- [x] T010 [US1] 이어 붙이기 · m4a · AI 음성 표시 — `da_tool_audio/join.py`
- [x] T011 [US1] 자료 번호로 글 가져오기(붙인 파일 · 회사 문서), 이름 검사와 저장 — `da_app/audio_desk.py`
- [x] T012 [US1] 도구와 승인 글, 진행 줄 — `da_tool_audio/block.py` · `da_app/app.py`
- [x] T013 [US1] 등급 검사에 읽을 글 전체 넘기기 — `da_agent/agent.py`
- [x] T014 [US1] 레시피와 doctor — `레시피/음성만들기/SKILL.md` · `da_app/doctor.py`

## Phase 4: US2 요약 음성 (P1) 🎯 MVP

- [x] T015 [US2] 대본으로 만들기, 말한 길이에 맞추기 — `da_tool_audio/block.py` · `레시피/음성만들기/SKILL.md`
- [x] T016 [US2] 재는 프로그램과 지어낸 보고서 10개 — `tests/eval/measure_audio.py` · `audio_cases.json`
- [x] T017 [US1 · US2] 실제 모델로 SC-001 ~ SC-005 재기, 웹에서 끝까지 해 보기
- [ ] T018 [US1 · US2] 사용자가 3개 듣기 (SC-006) — **사용자 몫**

**여기까지가 MVP: 문서를 붙여 전체나 요약을 음성 파일로 받는다.**

## Phase 5: US3 살펴보기 (P2)

- [x] T019 [US3] 시험: 문장 빠짐 · 숫자 다름 · 맞는 것을 가리기 — `tests/test_audio_tool.py`
- [x] T020 [US3] 되받아 적어 견주기, 그 문단만 한 번 다시 만들기 — `da_tool_audio/check.py`

## Phase 6: US4 웹에서 듣기 · 목소리 (P2)

- [x] T021 [US4] 시험: 다른 대화의 음성은 열리지 않음 — `tests/test_web_audio.py`
- [x] T022 [US4] 답 아래 재생 줄 · [폴더 열기] — `web/audios.py` · `static/audio.js`
- [x] T023 [US4] 목소리 · 빠르기 말로 고르기 — `da_tool_audio/block.py` · `join.py`

## Phase 7: US5 읽는 법 (P3)

- [x] T024 [US5] 읽는 법 파일 — `da_tool_audio/reading.py` · `config/config.toml`

## Phase 8: 마무리

- [x] T025 전체 시험, 껐을 때 지시문 · 도구 목록이 같은지 (SC-007)
- [x] T026 평가 보고서 · 사용설명서 — 이 폴더
- [x] T027 카드 · 색인 · 음성 요약 맞추기

## 앞뒤 관계

T003 → T004 ~ T007 → T009 ~ T014 → T015 ~ T018. US3 · US4 · US5 는 MVP 뒤에 따로따로 할 수 있다. US3 은 DA-047 의 받아쓰기 서버가 켜져 있어야 한다.

**작업 27개** (MVP 18개) · 사람이 할 때 예상: 약 8인일 (MVP 5인일)
