# Tasks: DA-047 음성 파일로 회의록 · 보고서 만들기

- **Spec**: [spec.md](spec.md) · **Plan**: [plan.md](plan.md) · **작성일**: 2027-01-01 · **기준 커밋**: `9d5c2b3` · **백로그 ID**: 없음
- **표기**: `[P]` 병렬 가능, `[USn]` 사용자 스토리. 시험을 먼저 쓴다

## Phase 1: 준비 — 먼저 재 보기
- [x] T001 지어낸 회의 5개(핵심 항목 60개 · 30 ~ 60분)와 채점 프로그램. 뒤집힌 결정, 하지 않기로 한 일, 담당 없는 일, "이월 십이일" 같은 말을 넣음 — tests/eval/meeting_cases.json · tests/eval/measure_recording.py
- [x] T002 지금 방식으로 5개를 돌려 기준값 적기 (SC-001 · SC-002 의 비교 대상) — specs/DA-047-audio-to-document/
- [x] T003 **(사용자)** 실제 회의 녹음 1 ~ 3개를 주고, 받아쓴 글의 이름 · 숫자가 쓸 만한지 봄. 절반 넘게 틀리면 US3 을 먼저 함 → 주신 녹음 4개로 봄. 내용은 쓸 만하고 이름 · 일부 숫자가 약함(평가 보고서 4장)

## Phase 2: 바탕
- [x] T004 시험과 구현: `[web.recording]` 읽기 · 검사(바깥 주소 거절), `doctor` 줄 — packages/da_app/da_app/recording_setup.py · doctor.py · config/config.toml · tests/test_recording.py
- [x] T005 시험과 구현: 받아쓴 글(줄 · 시각 · 확신, 글 ↔ 줄) — packages/da_recording/da_recording/transcript.py
- [x] T006 `Attachment` 에 `notes` · `is_recording` · `gaps` 더하기. 비어 있으면 지금과 똑같은 메시지인지 시험 — packages/da_agent/da_agent/attachment.py · tests/test_attachment.py

## Phase 3: US2 — 긴 녹음을 끝까지 읽기 (P1) 🎯 MVP
받아쓰기 서버 없이 녹취록 글로 먼저 확인한다.
- [x] T007 [US2] 시험(가짜 모델): 구간 나누기 · 겹침, 없는 말 버리기, 다시 부르기, 실패한 시간대, 절반 넘게 실패, 줄이기 차례, 멈춤 — tests/test_recording_notes.py
- [x] T008 [US2] 메모 뽑기 · 모으기 — packages/da_recording/da_recording/notes.py
- [x] T009 [US2] 5개로 재기: 구간 3,000자 · 6,000자, 그리고 메모 없이 상한만 올린 것. 나은 쪽을 기본으로 (SC-001) — tests/eval/measure_recording.py
- [x] T010 [US2] 질문 앞에 메모 만들기, 진행 줄, 이어서 부탁하면 다시 쓰기, 시각이 붙은 `.txt` 알아보기 — packages/da_app/da_app/web/session.py
- [x] T011 [US2] 빠진 시간대를 승인 카드와 마지막 답에 프로그램이 붙임 — packages/da_agent/da_agent/agent.py · packages/da_app/da_app/web/session.py

## Phase 4: US1 — 음성 파일 붙이기 (P1) 🎯 MVP
- [x] T012 [US1] 시험(가짜 ffmpeg · 가짜 서버): 정상, 말 없음, 서버 꺼짐, 도중 꺼짐, 깨진 파일, 상한 넘김, 멈춤, 둘을 함께. 모든 경우에 파일이 남지 않음 (SC-005) — tests/test_recording.py
- [x] T013 [US1] 자르기 · 받아쓰기 · 지우기, 지어낸 글 거르기를 `web/voice.py` 와 함께 쓰기 — packages/da_recording/da_recording/listener.py · packages/da_app/da_app/web/voice.py
- [x] T014 [US1] 웹 길과 번호표 — packages/da_app/da_app/web/recordings.py · attachments.py · cli.py
- [x] T015 [US1] [+] · 끌어다 놓기, 받아쓰는 진행, × 로 멈춤 — packages/da_app/da_app/web/static/recording.js · attach.js · index.html · app.css
- [x] T016 [US1] 실제 서버와 모델로 2분 · 10분 · 60분 녹음(기계 목소리)을 웹 화면에서 끝까지. 시간 재기 (SC-003)

**여기까지가 MVP: 한 시간짜리 녹음을 붙여 빠짐없는 회의록을 받는다.** 결과는 평가 보고서, 쓰는 법은 [사용설명서](음성파일회의록_사용설명서_20270101.md).

## Phase 5: US4 — 말한 것만 적기 (P2)
- [ ] T017 [US4] 시험: 읽는 법만 다른 날짜 · 금액 30개, "이월"의 두 뜻, 견주어 `[확인 필요]` 로 바꾸기, 회의 날짜 찾기 — tests/test_recording.py
- [ ] T018 [US4] (들은 수 읽기 `spoken.py` 는 P1 에서 만듦) 값 견주기, 승인 카드에 알리기 — packages/da_recording/da_recording/spoken.py · check.py · packages/da_app/da_app/web/session.py
- [ ] T019 [US4] (녹음일 때의 안내 글은 P1 에서 만듦) 회의 날짜 찾기, 근거 번호를 누르면 시각과 들은 말 — packages/da_agent/da_agent/attachment.py · cited_pieces.py

## Phase 6: US3 — 받아쓴 글 보고 고치기 (P2)
- [ ] T020 [US3] 시험과 구현: 줄 고치기, 모두 바꾸기, 메모 버리기, 받아쓰는 중에는 고치지 못함 — packages/da_recording/da_recording/transcript.py · packages/da_app/da_app/web/recordings.py
- [ ] T021 [US3] 오른쪽 칸: 글 보기, 시각부터 재생, 못 들은 줄 표시, `.txt` 내려받기 — packages/da_app/da_app/web/static/recording.js

## Phase 7: 마무리
- [ ] T022 지어낸 회의 5개로 SC-001 · SC-002, 짧은 글 · PDF 결과가 그대로인지(SC-006), 전체 시험 — 평가 보고서를 이 폴더에
- [ ] T023 **(사용자)** 실제 녹음 3개로 만든 회의록 보기 (SC-004). 결과를 보고 기본으로 켤지 정함
- [ ] T024 사용설명서(실제로 돌린 예시 · 캡처), 카드 · 머리말 상태 — specs/DA-047-audio-to-document/ · specs/wiki/DA-047-audio-to-document.md
- [x] T026 [US1] (2027-01-02, 사용자 요청) 받아쓰는 줄에 막대와 퍼센트 (FR-004) — web/static/progress.js `percent` · recording.js · attach.js · app.css, 시험 tests/test_web_progress.py, 브라우저로 확인
- [ ] T025 [US5] 긴 PDF 에도 쓸지: 36,000자 보고서로 발표자료를 만들어 지금 방식과 견주고, 나을 때만 켬 (P3)

## 의존 관계
- T001 → T002 → T009. T004 · T005 · T006 은 서로 따로 할 수 있음
- Phase 3 은 Phase 4 를 기다리지 않음(글 파일로 시험). T016 은 둘 다 끝나야 함
- Phase 5 · 6 은 MVP 뒤에 어느 것을 먼저 해도 됨. T003 결과가 나쁘면 Phase 6 을 먼저

합계 26개(사용자 2개 포함). 예상 공수는 사람 기준 8 ~ 10 인일, MVP(T001 ~ T016)는 5 ~ 6 인일이다.
