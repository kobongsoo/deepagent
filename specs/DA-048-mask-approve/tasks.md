# Tasks: 개인정보 가리고 승인 (DA-048)

- [x] T001 찾기 · 가리기 규칙 — `da_core/privacy.py`
- [x] T002 등급 다시 검사와 앞뒤 등급 글 — `da_agent/mask_offer.py`, `da_core/grade.py`
- [x] T003 승인 결정과 인자 바꾸기, 실행 기록 — `agent.py`, `guard.py`, `runscope.py`, `contracts.py`, `history.py`
- [x] T004 글자 고치기가 가린 값을 되돌리지 않는지 시험
- [x] T005 웹 승인 카드 — `session.py`, `server.py`, `app.js`, `mask_card.js`, `app.css`
- [x] T006 시험 · 실제 등급 서버 측정 · 웹 화면 확인
- [x] T007 사용설명서
- [x] T008 O 등급에서도 주민번호 · 계좌번호 · 카드번호가 있으면 단추를 보임 (사용자 결정)
- [x] T010 실제 공문에서 놓친 팩스 · 지역번호 없는 전화 · 주소 · 사업자등록번호 · "담당:" · "대표이사" 이름을 더함
- [x] T011 O 등급에서도 개인정보가 하나라도 있으면 단추를 보임 (사용자 결정, T008 을 넓힘)
- [x] T012 찾은 값을 승인 카드에 그대로 보임, 가린 글로 승인하면 화면에서도 지움 (2027-01-02 사용자 요청) — `privacy.py`, `mask_offer.py`, `session.py`, `mask_card.js`
- [x] T013 음성 만들기의 가린 글이 "0자"로 비어 보이던 것을 고침, 통째로 읽기도 가림, 가린 자리 읽는 말 — `da_tool_audio/block.py`, `reading.py`, `agent.py`
- [ ] T009 실제 업무 문서로 놓치는 것 확인 (지금은 지어낸 글만)
