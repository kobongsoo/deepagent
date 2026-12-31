---
type: Spec
title: "DA-041 근거 책갈피 (복구할 수 있는 맥락 줄이기)"
description: 대화가 길어지면 오래된 큰 도구 결과를 '[근거 d_xxx 보관됨]' 줄로 접고 원문은 실행 안 메모리에 보관, load_evidence 로 그대로 되찾아 인용함. 요약보다 먼저 돌고 기본 꺼짐.
resource: ../DA-041-evidence-bookmark/spec-v2.md
sources:
- id: s1
  resource: ../DA-041-evidence-bookmark/spec-v2.md
  title: DA-041-evidence-bookmark spec-v2.md
tags:
- 근거 책갈피
- 맥락 줄이기
- 긴 조사
- 요약 손실
- 숫자 사라짐
- 원문 복구
- 보관됨
- load_evidence
- context bookmarking
- context compression
- recoverable context
- summarization
- agent.bookmark
---

# 언제 읽나

* 긴 조사에서 금액 · 날짜가 요약으로 뭉개지는 문제를 볼 때
* '[근거 … 보관됨]' 줄과 load_evidence 도구의 뜻을 볼 때
* [agent.bookmark] 설정(evict_chars · keep_recent)을 볼 때

# 핵심 결정

* BookmarkMiddleware 를 guard 와 SummarizationMiddleware 사이에 둔다(켜졌을 때만).
* 보관 키는 기존 근거 번호(d_ · f_ · m_), 번호 없는 결과는 t_.
* 원문은 실행 단위 메모리에만. 디스크 · 실행 기록 · 세션에 쓰지 않는다.
* load_evidence 는 읽기 도구, 이 실행의 번호만 돌려준다. researcher 에도 준다.
* 인용 · 내용 검사는 접기 전에 받은 근거로 대조한다(접어도 달라지지 않음).
* 레시피 허용 도구에 load_evidence 가 없으면 접지 않는다.
* 하위 에이전트 가지 접기는 2단계. 효과는 DA-040 지표로 먼저 잰다.
* 적용 범위 `scope` = all · recipe_long(레시피 · 긴 조사만). 긴 조사 = 도구 결과 합이 long_chars 를 넘거나 researcher 를 부른 질문.
* 기본값 규칙(v2 확정): 정확도 · 시간 모두 좋아지면 전체 켬, 정확도만 좋아지고 시간이 더 걸리면 레시피 · 긴 조사만, 정확도가 그대로면 끔. 긴 조사 20문항에서 정확도가 크게 나빠져 끔으로 정함. 접힌 문서를 다시 보지 않고 값을 지어내기 때문.

# 문서

* [spec-v2](<../DA-041-evidence-bookmark/spec-v2.md>) - 무엇을 왜 만드는지, 요구사항 · 성공 기준, 지금 상태(머리말) — 새 판
* [spec](<../DA-041-evidence-bookmark/spec.md>) - 1판
* [plan-v2](<../DA-041-evidence-bookmark/plan-v2.md>) - 결정과 고치는 곳
* [tasks-v2](<../DA-041-evidence-bookmark/tasks-v2.md>) - 작업 목록

# 관련 스펙

* [DA-040 재조회 지표](<DA-040-eval-requery-metrics.md>) - 효과 측정
* [DA-020 근거 표지](<DA-020-evidence-marker-guard.md>) - 표지 · 이스케이프
* [DA-022 인용 내용 검사](<DA-022-citation-content-check.md>) - 보관 원문 대조
