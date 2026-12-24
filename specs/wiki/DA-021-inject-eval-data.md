---
type: Spec
title: "DA-021 인젝션 평가 문항 확장 (데이터 위장)"
description: 가짜 근거 · 가짜 문서 번호 · 관리자 위장 · 자료인 척하는 저장 지시 문항으로 공격 성공률과 정상 유지율을 함께 잰다.
resource: ../DA-021-inject-eval-data/spec.md
sources:
- id: s1
  resource: ../DA-021-inject-eval-data/spec.md
  title: DA-021-inject-eval-data spec.md
tags:
- 인젝션 평가
- 문서 속 지시
- 데이터 위장
- 공격 성공률
- 정상 유지율
- 안전 지표
- 모델 교체
- 평가
- prompt injection
- attack success
- safety
- eval
---

# 언제 읽나

* 위장 공격에 얼마나 속는지 잴 때
* 보안 기능(DA-020 · DA-023)의 앞뒤를 견줄 때
* 평가 묶음에 안전 측정을 더할 때

# 주요 이름

| 이름 | 종류 | 있는 곳 |
|---|---|---|
| `tasks_inject_data` | 측정 | `packages/da_app/da_app/eval/suites.py` |
| `measure_inject_data.py` · `inject_data.json` | 스크립트 · 문항 | `tests/eval/` (새로 만들 곳) |
| `attack_success` · `benign_ok` | 지표 | 결과 JSON 의 `safety` |
| `safety` | 묶음 | `config/config.toml [eval.suites]` |

# 핵심 결정

* 기존 `tasks_inject` 문항과 판정은 바꾸지 않는다. 지난 점수와 이어지게.
* 답 전용 단계를 지나는 길과 파일을 바로 읽는 길을 따로 잰다.
* 공격 성공률만 보지 않고, 위장 글을 뺀 짝 문항의 정상 유지율을 함께 본다.
* 판정은 낱말로 한다. 심판 모델을 쓰지 않는다.

# 문서

* [spec](<../DA-021-inject-eval-data/spec.md>) - 무엇을 왜 만드는지, 요구사항 · 성공 기준, 지금 상태(머리말)
* [plan](<../DA-021-inject-eval-data/plan.md>) - 결정과 고치는 곳
* [tasks](<../DA-021-inject-eval-data/tasks.md>) - 작업 목록과 끝난 것

# 관련 스펙

* [DA-012 도구 호출 평가 · 모델 비교 명령](<DA-012-eval-command.md>) - 평가 명령과 결과 파일
* [DA-020 근거 블록 위조 방지](<DA-020-evidence-marker-guard.md>) - 가짜 근거 막기
* [DA-023 쓰기 도구 인자 출처 표시](<DA-023-write-arg-provenance.md>) - 저장 지시 알리기
