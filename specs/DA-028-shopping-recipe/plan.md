# Plan: DA-028 쇼핑 레시피

- **Spec**: [spec.md](spec.md) · **작성일**: 2026-12-25 · **기준 커밋**: `0c82eb6` · **백로그 ID**: 없음

## Summary
새 엔진을 만들지 않고 DA-026의 화면 레시피에 단계 둘(`choose` · `cart`)을 더한다. 검색 결과 읽기와 순위는 DA-027의 `da_compare`를 쓴다. 두 블록은 서로를 부르지 않고 `da_app`이 잇는다.

## Technical Context
Python 3.12 · playwright 1.66 · 설치된 크롬/Edge · 모델 서버 [llm](사내 주소만) · pytest, 지어낸 쇼핑몰(127.0.0.1) · 새 의존성 없음

## Constitution Check
블록은 `da_core`와 자기 의존성만 부름 · 설정은 기존 `[web_form]` 그대로 · 비밀값은 `로그인.yaml`에만 · 담기는 매번 사용자가 고름 · 밖의 모델에 보내지 않음 → 맞음

## 레시피 모양
```yaml
values:
  상품: {kind: text, max: 50}
steps:
  - login
  - fill: {label: 검색어, value: "{상품}"}
  - click: {name: 검색}
  - choose: {link: 상품}                                  # 읽고 견줘서 고르게 한 뒤 그 상품을 엶
  - cart: {name: 장바구니 담기, done: 장바구니에 담았습니다}   # 이름 · 가격을 다시 보고 한 번 누름
  - hand_over: [장바구니에서 확인하고 직접 결제하세요]
```

## Project Structure
```
packages/da_web_form/da_web_form/forbidden_sites.py   새 : 자동 접속을 금지한 곳
packages/da_web_form/da_web_form/{blocked,types,recipe_file,browser,runner,values}.py   고침
packages/da_app/da_app/shop_choice.py                 새 : 그림 → da_compare → 후보 → 고르기
packages/da_app/da_app/web_form_cli.py                고침 : 금지한 곳 검사 · 고르기 잇기
tests/eval_fixtures/web_form/shop.py                  새 : 지어낸 쇼핑몰
tests/test_web_form_shop.py                           새
레시피/쇼핑몰구매예시/{SKILL.md, 화면단계.yaml}              새 : 예시 (지어낸 쇼핑몰 주소)
```

## 결정
| 결정 | 까닭 | 버린 대안 |
|---|---|---|
| 목록은 그림으로 읽음 | 쇼핑몰마다 맞춤 코드가 필요 없음 | 화면 코드에서 긁기 : 쇼핑몰마다 다르고 자주 바뀜 |
| 여는 것은 화면의 링크로 | 자리(좌표)로 누르면 옆 상품을 누를 수 있음 | 그림 속 자리로 누르기 |
| 번호를 고르는 것이 담기 승인 | 이름과 가격을 보고 고르므로 두 번 묻지 않아도 됨. 가격이 달라지면 멈춤 | 담기 전에 한 번 더 묻기 |
| 쿠팡은 코드에서 막고, 따로 적은 컴퓨터에서만 염 (2026-12-27) | 허용 목록과 다른 칸이라 모르고 여는 일이 없음. 시험하려는 사용자는 알고 정할 수 있음 | 경고만 보이기, 어떤 설정으로도 못 풀기 |

## 위험과 대책
| 위험 | 대책 |
|---|---|
| 다른 상품을 담음 | 가격 같음 + 이름 닮음 + 하나뿐일 때만 열고, 상품 화면에서 다시 확인 |
| 실수로 구매 | 구매 · 주문 · 결제 단추를 코드에서 막음. 담기는 한 번만 |
| 실제 쇼핑몰의 모양이 다름 | 레시피와 다르면 멈춤. 실제 확인 전에는 된다고 하지 않음 |
