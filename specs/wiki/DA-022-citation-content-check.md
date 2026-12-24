---
type: Spec
title: "DA-022 인용 내용 검사 (금액 · 날짜 · 비율)"
description: 답의 금액 · 날짜 · 퍼센트가 인용한 근거 글에 있는지 모델 없이 확인해, 답은 그대로 두고 경고 · 기록 · 평가 지표로 남긴다.
resource: ../DA-022-citation-content-check/spec.md
sources:
- id: s1
  resource: ../DA-022-citation-content-check/spec.md
  title: DA-022-citation-content-check spec.md
tags:
- 인용 검사
- 금액
- 날짜
- 퍼센트
- 숫자 확인
- 환각
- 근거 확인
- 경고
- citation check
- fact check
- hallucination
- number
---

# 언제 읽나

* 답의 숫자가 근거와 맞는지 확인하는 방법을 볼 때
* 한국어 금액 · 날짜 표기를 맞추는 규칙을 고칠 때
* 인용 정확도와 인용 내용 정확도의 차이를 볼 때

# 주요 이름

| 이름 | 종류 | 있는 곳 |
|---|---|---|
| `check_citation_content` | 검사 함수 | `packages/da_agent/da_agent/citation.py` |
| `extract_facts` | 값 뽑기 | `packages/da_agent/da_agent/korean_facts.py` |
| `proven_results` | 계산식 확인 | `packages/da_agent/da_agent/calculation.py` |
| `citation_content` · `content_mismatches` | 결과 칸 | `packages/da_core/da_core/contracts.py` |
| `check_citation_content` | 설정 | `config/config.toml [agent]` |

# 핵심 결정

* 답을 바꾸거나 막지 않고 경고만 한다.
* 결과는 맞음 · 어긋남 · 확인 안 함 세 가지. 근거 글이 없으면 맞다고 하지 않는다.
* 답에 적은 계산식이 맞고 식의 금액이 근거 · 질문에 있으면 그 결과는 경고하지 않는다.
* 답 전용 단계가 실제로 쓴 넓힌 근거와 견준다.
* 어긋난 값은 글 저장을 켰을 때만 기록에 남긴다.
* 부정어 검사는 오탐률을 잰 뒤 정한다.

# 문서

* [spec](<../DA-022-citation-content-check/spec.md>) - 무엇을 왜 만드는지, 요구사항 · 성공 기준, 지금 상태(머리말)
* [plan](<../DA-022-citation-content-check/plan.md>) - 결정과 고치는 곳
* [tasks](<../DA-022-citation-content-check/tasks.md>) - 작업 목록과 끝난 것

# 관련 스펙

* [DA-001 에이전트 CLI와 사내 문서 검색 · 색인](<DA-001-agent-cli-rag.md>) - 근거 인용
* [DA-008 실행 이력(감사 로그) 조회](<DA-008-run-history.md>) - 기록 칸
* [DA-012 도구 호출 평가 · 모델 비교 명령](<DA-012-eval-command.md>) - 인용 정확도 지표
