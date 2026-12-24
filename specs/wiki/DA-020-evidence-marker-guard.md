---
type: Spec
title: "DA-020 근거 블록 위조 방지 (무작위 표지 · 표지 글자 이스케이프)"
description: 답 전용 단계의 근거 표지를 질문마다 바꾸고, 문서 본문의 가짜 표지를 글자로만 남겨 다른 근거인 척하지 못하게 한다.
resource: ../DA-020-evidence-marker-guard/spec.md
sources:
- id: s1
  resource: ../DA-020-evidence-marker-guard/spec.md
  title: DA-020-evidence-marker-guard spec.md
tags:
- 근거 위조
- 프롬프트 인젝션
- 데이터 위장
- 근거 번호
- 인용
- 표지
- 이스케이프
- 보안
- prompt injection
- evidence marker
- nonce
- citation
---

# 언제 읽나

* 답 전용 단계가 근거를 모델에 넘기는 모양을 바꿀 때
* 문서 속 글이 다른 근거로 인용되는 문제를 볼 때
* 스트리밍 중 근거 번호가 새는 문제를 볼 때

# 주요 이름

| 이름 | 종류 | 있는 곳 |
|---|---|---|
| `make_nonce` · `neutralize` · `mark_pattern` | 순수 함수 | `packages/da_agent/da_agent/evidence_mark.py` |
| `_number_evidence` · `_restore_citations` | 표지 붙이기 · 되돌리기 | `packages/da_agent/da_agent/rag_answer.py` |
| `unsettled_tail` | 쓰는 중 덜 온 표지 거르기 | `packages/da_agent/da_agent/evidence_mark.py` |

# 핵심 결정

* 표지는 질문마다 새 무작위 값을 담고, 이번에 만든 표지만 문서 번호로 되돌린다.
* 본문 · 제목 · 절 이름의 표지 모양 · 구획 표시 · 문서 번호 모양만 바꾸고 나머지 글은 그대로 둔다.
* 무작위 값이 빠진 표지(`[E1]`)는 인정하지 않고 글자로 둔다. 지시문에도 이번 표지만 진짜라고 적는다.
* 1단계는 답 전용 단계만. 도구 결과 감싸기는 측정한 뒤 정한다.
* 끄는 설정을 두지 않는다.

# 문서

* [spec](<../DA-020-evidence-marker-guard/spec.md>) - 무엇을 왜 만드는지, 요구사항 · 성공 기준, 지금 상태(머리말)
* [plan](<../DA-020-evidence-marker-guard/plan.md>) - 결정과 고치는 곳
* [tasks](<../DA-020-evidence-marker-guard/tasks.md>) - 작업 목록과 끝난 것

# 관련 스펙

* [DA-001 에이전트 CLI와 사내 문서 검색 · 색인](<DA-001-agent-cli-rag.md>) - 답 전용 단계
* [DA-019 답변 스트리밍](<DA-019-answer-streaming.md>) - 쓰는 중인 글 거르기
* [DA-021 인젝션 평가 문항 확장](<DA-021-inject-eval-data.md>) - 효과 측정
