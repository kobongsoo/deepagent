---
type: Spec
title: "DA-038 레시피 동작 위험도 앙상블 판정 (단어 규칙 + 모델)"
description: 프로그램 레시피가 캡처로 찾은 단추를 누르기 전에 모델의 위험 판정에 한 · 영 단어 규칙을 겹쳐 더 높은 위험도를 쓰고, 모르면 멈추며, 판정 근거를 기록함. 설정 risky_words 로 낱말을 더함.
resource: ../DA-038-recipe-risk-ensemble/spec.md
sources:
- id: s1
  resource: ../DA-038-recipe-risk-ensemble/spec.md
  title: DA-038-recipe-risk-ensemble spec.md
tags:
- 위험 단추
- 누르면 안 되는 단추
- 보내기 전송 삭제 결제
- 단어 규칙
- 위험 낱말
- 아이콘 단추
- 그림 단추 오판정
- 모르면 멈춤
- 판정 근거
- 프로그램 레시피
- 화면 레시피
- risky
- risky_words
- risk ensemble
- ensemble security analyzer
- propagate unknown
- blocked button
- icon button misjudge
---

# 언제 읽나

* 프로그램 레시피가 "위험해 보이는 단추라 누르지 않았습니다 (규칙: 전송)"로 멈춘 까닭을 볼 때
* 캡처로 찾은 이름 없는 단추를 누르기 전에 무엇을 보는지(모델 risky · 단추 글자 · 생김새 · 접근성 이름) 알고 싶을 때
* 회사 업무 말(상신 · 기표 · 반출 …)을 `[app_recipe].risky_words` · `[web_form].risky_words` 에 더할 때
* 실행 기록의 `app_recipe.risk` · `web_form.risk` 칸을 볼 때

# 핵심 결정

* 판정은 규칙과 모델 가운데 높은 쪽을 쓴다. 순서는 위험 > 모름 > 안전.
* 모델 답이 없거나 애매하면 멈추는 것은 이미 있다(`eyes.py`). 바꾸지 않고 회귀 시험으로 지킨다.
* 위험 · 모름이면 사람에게 "그래도 누를까요?"를 묻지 않고 멈춘다. 위험한 단추는 사람이 직접 누른다.
* 단추 글자는 이미 하는 확인 물음에 `label` 칸 하나를 더해 받는다. 모델을 더 부르지 않는다.
* 생김새 글에는 "포함" 규칙만, 단추 글자 · 접근성 이름에는 "똑같은 이름" 규칙도 쓴다.
* 엑스 모양 · 위로 향한 화살표 같은 생김새 말도 위험으로 본다. 닫기 · 맨 위로여도 멈춘다.
* `risky_words` 는 낱말을 더하기만 한다. 내장 목록은 설정 · 레시피로 뺄 수 없다.
* 기록에는 판정 · 근거 · 규칙 목록의 낱말만 남긴다. 모델이 읽은 화면 글은 남기지 않는다.
* 규칙 함수는 두 블록(`da_app_recipe` · `da_web_form`)에 따로 둔다. 판정과 멈춤은 나눈다.

# 문서

* [spec](<../DA-038-recipe-risk-ensemble/spec.md>) - 무엇을 왜 만드는지, 요구사항 · 성공 기준, 지금 상태(머리말)
* [plan](<../DA-038-recipe-risk-ensemble/plan.md>) - 결정과 고치는 곳
* [tasks](<../DA-038-recipe-risk-ensemble/tasks.md>) - 작업 목록

# 관련 스펙

* [DA-029 프로그램 레시피 — 컴퓨터 프로그램을 열고 정해진 일을 대신 하기](<DA-029-app-recipe.md>) - 캡처로 찾기 · 막을 이름 · 사람 확인
* [DA-026 화면 레시피 — 웹 업무의 칸을 대신 채우기](<DA-026-web-form-recipe.md>) - 누르기 직전 이름 검사
* [DA-028 쇼핑 레시피 — 찾기 · 비교 · 장바구니까지](<DA-028-shopping-recipe.md>) - 화면 레시피 목록을 같이 씀
* [DA-008 실행 이력(감사 로그) 조회](<DA-008-run-history.md>) - 기록 칸, 글 내용 저장 기본 끔
* [DA-014 관리자 잠금 정책 파일](<DA-014-policy-lock.md>) - `[fixed]` 로 risky_words 잠금
