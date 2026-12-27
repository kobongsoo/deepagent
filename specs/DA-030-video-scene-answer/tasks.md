# Tasks: DA-030 동영상 장면을 보고 답하기

- **Spec**: [spec.md](spec.md) · **Plan**: [plan.md](plan.md) · **작성일**: 2026-12-27 · **기준 커밋**: `65f6807` · **백로그 ID**: 없음
- **표기**: `[P]` 병렬 가능, `[USn]` 사용자 스토리

## Phase 1: 준비
- [x] T001 시험용 짧은 동영상을 시험 안에서 ffmpeg 로 만드는 도움 함수(색 · 글자가 시간마다 바뀜, ffmpeg 가 없으면 건너뜀) — tests/test_look_video.py

## Phase 2: 바탕
- [x] T002 `SceneView` · `MediaFile` 계약과 `SceneReader` 포트 · `media_file` — packages/da_core/da_core/contracts.py · ports.py
- [x] T003 시험과 구현: 문서 번호로 경로 · 종류 · 해시 받기, 보기 범위 밖이면 없음 — packages/da_adapters/da_adapters/uni_store.py
- [x] T004 `[tools.media.look]` 읽기 · 검사, 꺼짐 · 바깥 주소면 도구 빼기 — packages/da_app/da_app/config.py · config/config.toml

## Phase 3: US1 — 보이는 것 묻기 (P1) 🎯 MVP
- [x] T005 [US1] 시험: 고른 시간에서 잘림, `around` 둘레만, 같은 그림 빼기, 시간 상한, 파일을 남기지 않음 — tests/test_look_video.py
- [x] T006 [US1] 장면 자르기 · 모델에 묻기 — packages/da_adapters/da_adapters/scene_reader.py
- [x] T007 [US1] 시험과 구현: `look_video` 도구 · 지시문 · 근거 장부 — packages/da_tool_document/da_tool_document/media_block.py
- [x] T008 [US1] 포트 잇기 · `doctor` 줄 · 근거 도구 목록 — packages/da_app/da_app/app.py · doctor.py · packages/da_agent/da_agent/revise.py

## Phase 4: US2 — 모르면 모른다고 (P1) 🎯 MVP
- [x] T009 [US2] 시험: 서버 꺼짐 · 늦음, 녹음, 원본 바뀜 · 없어짐, 권한 없음, 횟수 상한, 누구인지 묻는 물음, 장면 속 지시 — tests/test_look_video.py
- [x] T010 [US2] 위 경우 구현 — scene_reader.py · media_block.py

## Phase 5: US3 — 본 장면 확인 (P2)
- [x] T011 [US3] 시험: 근거에 본 시간이 실리고, 볼 수 없는 문서는 재생 표가 나오지 않음 — tests/test_web_media.py
- [x] T012 [US3] 근거 칸에 본 시간 · 재생 — packages/da_app/da_app/web/desk.py · static/app.js (desk.py 는 그대로 씀. 재생할 때 권한을 이미 확인함. 고친 곳은 web/evidence.py · session.py · static/app.js · find.js)

## Phase 6: 마무리
- [x] T013 안전장치를 하나씩 빼서 시험이 실패하는지 확인 (23가지. 처음에 놓친 1가지는 시험을 고쳐 잡음)
- [x] T014 **(사용자)** 평가에 써도 되는 실제 동영상 10개 정하기 (없으면 이용이 허락된 공개 동영상) (공개 동영상으로 정함. 위키미디어 공용, 저장소에는 넣지 않음)
- [x] T015 문항 만들기(보이는 것 30 · 없는 것 15 · 누구 10 · 대사와 문서 20)와 측정 — tests/eval/look_video.json · measure_look_video.py (본 평가 문항은 look_video_real.json, 앞의 것은 시험용 33개로 잰 예비 문항)
- [x] T016 SC-001 ~ 006 을 재고 평가 보고서, 켤지 정하기 — report/ (보고서 씀. **켤지는 사용자가 아직 정하지 않음**)
- [x] T017 웹 화면에서 처음 사례 다시 묻기, 사용설명서 절 · spec.md 상태 — Plan/CLI_사용설명서_20261219.md

## 의존 관계
- T001 ~ T004 → T005 ~ T010 → T013. US3(T011 · T012)는 T008 뒤면 됨. T015 는 T014 를 기다리고, 그 전에는 지금 있는 33개로 예비로만 잼.
- **MVP**: T001 ~ T010 (US1 + US2). US1 만 따로 켜지 않는다. 지어내는 것을 막는 일이 함께 있어야 한다.

**합계 17개** · 사람이 하면 약 4인일(MVP 2.5인일)
