---
type: Spec
title: "DA-040 평가에 재조회 · 중복 호출 지표 추가"
description: deepagent eval 점수표에 문항당 같은 문서 재열람 수와 조회/실행 호출 비율을 더하고, 두 결과를 견줄 때 재열람이 크게 늘면 회귀로 표시함. 검색어 유사 재검색은 save_text 실행에서만.
resource: ../DA-040-eval-requery-metrics/spec.md
sources:
- id: s1
  resource: ../DA-040-eval-requery-metrics/spec.md
  title: DA-040-eval-requery-metrics spec.md
tags:
- 재조회
- 재열람
- 중복 호출
- 헛수고
- 되풀이 검색
- 평가 지표
- 조회 실행 비율
- 맥락 줄이기 비용
- 회귀
- requery
- re-retrieval
- duplicate tool calls
- interaction cost
- eval metrics
- regress_requery
---

# 언제 읽나

* 평가 결과에서 재열람 · 조회/실행 칸의 뜻을 볼 때
* 요약 · 맥락 설정을 바꾼 뒤 숨은 비용을 잴 때
* 재열람 회귀(▼) 문턱을 볼 때

# 핵심 결정

* 계산은 평가 결과 JSON(문항별 calls)에서만. 에이전트 실행 · 실행 기록은 그대로.
* 재열람 키 = (도구, 문서 ID, 위치). 이어 읽기(offset 다름)와 실패 호출은 빼고 센다.
* 경로는 지문만, 검색어는 save_text 일 때만 남긴다.
* 조회/실행은 ToolSpec.side_effect 로 나눈다.
* 회귀 = 문항당 재열람 평균 증가 ≥ [eval] regress_requery(기본 0.5).
* 검색어 유사도 재검색은 2단계(사내 임베딩만).

# 문서

* [spec](<../DA-040-eval-requery-metrics/spec.md>) - 무엇을 왜 만드는지, 요구사항 · 성공 기준, 지금 상태(머리말)
* [plan](<../DA-040-eval-requery-metrics/plan.md>) - 결정과 고치는 곳
* [tasks](<../DA-040-eval-requery-metrics/tasks.md>) - 작업 목록

# 관련 스펙

* [DA-012 평가 명령](<DA-012-eval-command.md>) - 견주기 · 점수표의 바탕
* [DA-008 실행 기록](<DA-008-run-history.md>) - 글 내용 저장 기본 끔 원칙
* [DA-041 근거 책갈피](<DA-041-evidence-bookmark.md>) - 이 지표로 효과를 잼
