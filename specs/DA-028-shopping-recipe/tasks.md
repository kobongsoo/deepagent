# Tasks: DA-028 쇼핑 레시피

- **Spec**: [spec.md](spec.md) · **Plan**: [plan.md](plan.md) · **작성일**: 2026-12-25 · **기준 커밋**: `0c82eb6` · **백로그 ID**: 없음

## Phase 1: 검토
- [X] T001 쿠팡의 자동 접속 규칙 확인 → 금지(보도), 접속 거절(403) — spec.md "검토 결과"

## Phase 2: Foundational
- [X] T002 지어낸 쇼핑몰: 로그인 · 검색 · 상품 · 장바구니 · 주문 단추, 바꾼 화면들 — tests/eval_fixtures/web_form/shop.py
- [X] T003 [P] [US2] 시험과 구현: 금지한 쇼핑몰 · 구매 단추 막기 — da_web_form/forbidden_sites.py · blocked.py · web_form_cli.py
- [X] T004 [P] [US1] 시험과 구현: `choose` · `cart` 단계 읽기 — da_web_form/recipe_file.py · types.py

## Phase 3: US1 (P1) 🎯 MVP
- [X] T005 [US1] 시험: 끝까지, 0 고르기, 가격 다름, 같은 상품 둘, 결과 없음, 알림 없음, 거짓 지시, 봇 확인 — tests/test_web_form_shop.py
- [X] T006 [US1] 목록 그림 · 상품 열기 · 담기 — da_web_form/browser.py · runner.py
- [X] T007 [US1] 읽기 · 순위 · 고르기 잇기 — da_app/shop_choice.py · web_form_cli.py

## Phase 4: Polish
- [X] T008 실제 모델로 10번 재기, 웹 화면에서 끝까지 확인 — report/
- [X] T009 예시 레시피 · 사용설명서 · 위키 카드 — 레시피/쇼핑몰구매/ · report/ · specs/
- [X] T011 로그인 없는 레시피, 접속 거절에서 바로 멈추기 — da_web_form/browser.py · tests/test_web_form_shop.py
- [X] T012 약관 확인 "중요사항"을 spec.md 앞 · 사용설명서 앞 · 위키 카드에 넣기
- [ ] T010 **(사용자)** 자동화를 허락하는 쇼핑몰을 정하고 약관 확인 뒤 실제로 돌려 보기

**의존**: T002 → T005 → T006 · T007 → T008 → T009. **합계 12개, MVP = T001 ~ T009.**
예상 공수: 사람이 개발한다고 보면 약 3인일(어림값).
