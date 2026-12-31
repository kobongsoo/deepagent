---
type: Spec
title: "DA-043 자료원별 따로 조사하고 비교해 골라 쓰기"
description: 자료원(내 PC 색인 · 문서중앙화)이 둘 이상일 때만 compare_sources 도구가 자료원별 가지를 최대 2개 띄워 조사하고, 근거가 있는 가지만 판 · 수정일 · 값으로 비교해 골라 답함. 기본 꺼짐.
resource: ../DA-043-source-branch-compare/spec-v2.md
sources:
- id: s1
  resource: ../DA-043-source-branch-compare/spec-v2.md
  title: DA-043-source-branch-compare spec-v2.md
tags:
- 자료원 비교
- 최신본 찾기
- 옛 판
- 병렬 조사
- 하위 에이전트
- 가지
- 비교 채택
- 문서중앙화와 내 PC
- compare_sources
- branch
- subagent
- BRIA
- agent.branches
---

# 언제 읽나

* '최신본이 어디 있나' 처럼 자료원이 여럿인 질문을 어떻게 다루는지 볼 때
* 가지에 어떤 도구가 가는지, 문서중앙화 도구를 왜 따로 켜야 하는지 볼 때
* 채택하지 않은 가지 기록을 볼 때

# 핵심 결정

* 가지는 compare_sources 도구 안에서 같은 프로세스로 띄우고 model_slots · 질문 상한을 함께 쓴다.
* 자료원이 2개 이상일 때만 도구를 준다. 가지는 최대 2개.
* 가지에는 그 자료원의 읽기 도구만. 문서중앙화 도구도 가지에 준다(allow_mpower 기본 true, v2 확정) — 권한 확인 · 열람 기록 · 대량 열람 확인은 같은 경로, 관리자 정책으로 끌 수 있음. researcher 에는 여전히 주지 않음.
* 근거 번호를 인용하지 않은 가지는 한 번 더 묻고, 그래도 없으면 채택 대상에서 뺀다. 이때 답에 '없다'고 하지 못하게 한다.
* 채택 규칙은 판 → 수정일 → 값. 답은 채택 가지 근거만 인용.
* 채택 안 된 가지는 실행 기록에만(자료원 · 번호 · 수 · 까닭).

# 문서

* [spec-v2](<../DA-043-source-branch-compare/spec-v2.md>) - 무엇을 왜 만드는지, 요구사항 · 성공 기준, 지금 상태(머리말) — 새 판
* [spec](<../DA-043-source-branch-compare/spec.md>) - 1판
* [plan-v2](<../DA-043-source-branch-compare/plan-v2.md>) - 결정과 고치는 곳
* [tasks-v2](<../DA-043-source-branch-compare/tasks-v2.md>) - 작업 목록

# 관련 스펙

* [DA-001 에이전트 CLI와 사내 문서 검색](<DA-001-agent-cli-rag.md>) - researcher 하위 에이전트
* DA-005 문서중앙화 연결(공개하지 않음) - 문서중앙화 도구
* [DA-036 대량 열람 확인](<DA-036-read-volume-guard.md>) - 가지 열람도 셈
* [DA-040 재조회 지표](<DA-040-eval-requery-metrics.md>) - 효과 측정
