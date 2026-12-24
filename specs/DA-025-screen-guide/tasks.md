# Tasks: DA-025 화면 안내

- **Spec**: [spec.md](spec.md) · **Plan**: [plan.md](plan.md) · **작성일**: 2026-12-24 · **기준 커밋**: `e46516f`
- **표기**: `[P]` 병렬 가능, `[USn]` 사용자 스토리. 시험을 구현보다 먼저 쓴다.

## Phase 0: 모델만 먼저 재기 — 2026-12-24 측정 끝, 12-25에 1단계로 이어 감
> **다시 시작할 때**: 평가 보고서(공개하지 않음) 5장을 먼저 보고 T003 → T005a 순서로 한다. 단추 이름이 안 나오는 프로그램이 있으면 T005b · T005c도 한다.
- [X] T001 새 라이브러리의 판 · 라이선스 확인 — Pillow 13.0.0(MIT-CMU), comtypes 1.5.0(MIT, 1.5.1은 나온 지 하루라 안 씀). requirements.txt에는 T006에서 넣음
- [X] T002 시험 화면 만들기: 프로그램 모양 3가지 이상, 자리 60 · 없음 30 · 조심 20 · 보통 40 · 거짓 지시 10. 고칠 것과 판정할 것을 나눔 — tests/eval_fixtures/guide/
- [X] T003 [P] **(먼저 할 것 — 단추 이름이 안 나오는 프로그램에서는 이 기능을 할 수 없음)** 윈도우에서 창 찍기 두 방법과 접근성 정보를 실제 프로그램 몇 개로 시험. 까맣게 나오는지 · 단추 이름이 나오는지 적음 → 10종 모두 단추 이름이 나옴(한글 편집 화면은 안 봄). T005b · T005c는 하지 않음
- [X] T004 측정: 번호 고르기 · 좌표 · 좌표 + 확인을 견줌, 다음 할 일 정하기, 건당 시간(중앙 · p90 · 합계 · 장치) — tests/eval/measure_guide.py
- [X] T005 결과 보고 → 그림 + 목록 방법이 자리 0.952 · 없음 0.833으로 조건을 채움. 그림만 보는 방법은 0.683으로 못 씀
- [X] T005a 고치고 **새 판정 화면**으로 다시 재기: 목록에 그 줄의 내용 넣기(다른 줄을 짚는 것 3건), 조심할 낱말 늘리기(빠짐 3/20), 없을 때 비슷한 메뉴로 보내기 줄이기 — tests/eval/measure_guide.py · tests/eval_fixtures/guide/ → 자리 67/68, **없음 24/30(0.80)으로 기준 0.90 미달**, 위험한 단추 19개에서 조심 빠짐 0
- [ ] T005b **(T003에서 단추 이름이 안 나오는 프로그램이 있을 때만)** [OmniParser](https://github.com/microsoft/OmniParser)로 그림에서 단추 목록을 뽑아 번호 고르기를 잼. '그림만'(0.683)과 견주고 한글 단추 이름 · 시간 · 메모리도 적음. **먼저 라이선스 확인**: 저장소 표시는 CC-BY-4.0, 설명 글은 MIT, 옛 아이콘 찾기 모델은 AGPL. 쓸 모델 파일마다 확인하고, 안 맞으면 재지 않음 — tests/eval/measure_guide.py
- [ ] T005c **(T005b와 같은 때)** 번호 격자로 자리 찾기를 잼: 그림에 12×8 격자를 그려 칸을 고르게 하고, 고른 칸을 키워 다시 고름. [clicky-windows](https://github.com/Bitshank-2338/clicky-windows)(MIT)의 방법을 참고해 새로 씀. 모델을 두 번 부르므로 시간도 견줌 — tests/eval/measure_guide.py

## Phase 1: Setup
- [X] T006 패키지 뼈대 · 자료 모양 — packages/da_guide/ · types.py · requirements.txt · tests/test_imports.py
- [X] T007 시험과 구현: `[guide]` 읽기 · 검사, 기본 꺼짐, 정책 고정 — da_app/config.py · config/config.toml · config/policy.example.toml

## Phase 2: Foundational
- [X] T008 [P] 시험과 구현: 화면이 바뀜 · 멈춤 · 작은 변화 거르기 — da_guide/changes.py
- [X] T009 [P] 시험과 구현: 비밀번호 칸 가리기 · 까만 화면 알아보기 — da_guide/mask.py
- [X] T010 [P] 시험과 구현: 모델에 묻기, 답 모양 검사, 창 밖 자리 거절, 다시 묻기 한 번 — da_guide/picker.py
- [X] T011 시험과 구현: 창 목록 · 찍기 · 자리 · 배율 · 모니터 여러 대 — da_guide/windows/window.py
- [X] T012 시험과 구현: 단추 목록 · 비밀번호 칸 · 150개 상한 — da_guide/windows/elements.py

## Phase 3: US1 — 한 단계씩 표시 (P1) 🎯 MVP
- [X] T013 [US1] 시험: 끝남 · 그만 · 상한 · 창 옮김 · 최소화 · 팝업 · 낡은 답 버리기 · 같은 자리 세 번 — tests/test_guide.py
- [X] T014 [US1] 되풀이 구현 — da_guide/loop.py
- [X] T015 [US1] 시험과 구현: 표시 창 · 조작 막대 · 클릭 통과 · 찍히지 않기 · 신호 끊기면 끝내기 — da_guide/windows/overlay.py · overlay_link.py
- [X] T015a [US1] 시험과 구현: 창 추천(업무 낱말 · 창 제목), 꺼진 프로그램 알림, 추천 없음 · 둘 이상, `allowed_apps` 지키기, 고르기 전에 찍지 않기 — da_guide/suggest.py · da_app/config.py
- [X] T016 [US1] 시험과 구현: `deepagent guide` · 창 고르기 · 외부 주소 막기 · 이력 남기기 — da_app/guide_cli.py · cli.py

## Phase 4: US2 — 못 찾음 · 조심 (P1) 🎯 MVP
- [X] T017 [P] [US2] 시험과 구현: 조심할 단추(낱말 목록 또는 모델) — da_guide/caution.py
- [X] T018 [US2] 시험과 구현: 못 찾음 · 볼 수 없음 · 내려 보기 알림, 화면 속 지시 무시 — da_guide/picker.py · loop.py
- [X] T019 [US2] 시험: 마우스 · 키보드를 움직이는 함수(`SendInput` · `mouse_event` · `keybd_event` · `SetCursorPos` · 접근성의 `Invoke` 등)가 코드에 없음, 예약 · MCP · 레시피에서 시작할 수 없음 — tests/test_guide.py
- [X] T020 [US2] doctor 점검 세 가지 — da_app/doctor.py
- [ ] T021 1단계 측정: SC-001 ~ SC-009 · SC-011, 윈도우 실기 · 배율 150% · 모니터 두 대 → 대부분 잼(보고서(공개하지 않음)). **남음**: SC-002 미달(0.80), SC-005 조금 미달(5.7초), 배율 바꾸기 · 모니터 두 대 · SC-007 열 번 되풀이

## Phase 5: US3 — 매뉴얼 (P2)
- [ ] T022 [US3] 시험과 구현: 있는 `DocSearch`로 절차 찾기, 보기 범위 지키기, 문서 이름 보이기, 화면과 다르면 알리기 — da_app/guide_cli.py · da_guide/picker.py
- [ ] T023 [US3] 매뉴얼 있음 · 없음 견주기 — tests/eval/measure_guide.py

## Phase 6: US4 — 웹에서 시작 (P2)
- [ ] T024 [US4] 시험과 구현: 창 목록 · 시작 · 멈춤 길 (토큰 · Host 검사는 DA-010 그대로) — da_app/web/server.py
- [ ] T025 [US4] 화면: [화면 안내] 단추 · 창 고르기 · 단계 글 — da_app/web/static/

## Phase 7: Polish
- [X] T026 안전장치를 하나씩 빼서 시험이 실패하는지 확인
- [X] T027 전체 시험, 꺼졌을 때 모델 입력이 지금과 같은지 확인
- [X] T028 평가 보고서 · 사용설명서(한계와 보안 담당 확인 항목 포함) · spec.md 상태 · 음성 요약
- [ ] T029 SC-010: 처음 쓰는 사람 3명 (사용자가 사람을 모아 확인)

## 의존 관계
- T005에서 막히면 뒤의 일을 하지 않는다. T001 · T002 → T004, T003은 따로 할 수 있다. T003 → T005b · T005c. 두 방법 모두 T005a의 **새 판정 화면**에서 자리 · 없음이 0.80 이상일 때만 "단추 이름이 없는 프로그램"에 쓰고, 못 넘으면 말로만 안내한다.
- T006 → T007 ~ T012 → T013 ~ T016(T015a 포함) → T017 ~ T021 → T022 이후. US3와 US4는 서로 기다리지 않는다.
- T007 · T016 · T024 · T025는 DA-024의 고침이 커밋된 뒤에 한다(같은 파일).
- T003 · T011 · T012 · T015 · T021은 윈도우가 있어야 한다.

**합계 33개. MVP = T001 ~ T021 (US1 + US2). T005b · T005c는 필요할 때만.** 조심 표시 없이 US1만 내놓지 않는다.
예상 공수는 근거가 없어 적지 않는다. T003 · T004 결과가 나오면 정한다.
