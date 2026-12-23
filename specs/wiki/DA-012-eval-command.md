---
type: Spec
title: "DA-012 도구 호출 평가 · 모델 비교 명령"
description: tests/eval 의 측정 스크립트들을 deepagent eval 한 명령으로 돌려 모델별 점수표를 만들고, eval compare 로 두 결과의 회귀를 찾는다.
resource: ../DA-012-eval-command/spec.md
sources:
- id: s1
  resource: ../DA-012-eval-command/spec.md
  title: DA-012-eval-command spec.md
tags:
- 평가
- 측정
- 모델 비교
- 모델 교체
- 회귀
- 인용 정확도
- 점수표
- 도구 선택
- 첫 행동
- eval
- benchmark
- regression
- tool calling
---

# 언제 읽나

* 생성 모델을 바꾸기 전후로 도구 선택 · 첫 행동 · 형식 선택 점수를 비교할 때
* 측정 스크립트를 새로 더하거나 묶음(quick · full)을 바꿀 때
* 평가 결과 파일(report/eval/)의 칸을 읽을 때

# 주요 이름

| 이름 | 종류 | 있는 곳 |
|---|---|---|
| `deepagent eval · eval compare · eval list` | CLI 명령 | `packages/da_app/da_app/eval_cli.py` · `cli.py` · `eval/` |
| `suites` · `runner` · `adapters` · `store` · `compare` | 측정 정의 · 실행 · 결과 맞추기 · 저장 · 비교 | `packages/da_app/da_app/eval/` |
| `DEEPAGENT_EVAL_LLM_MODEL` · `DEEPAGENT_EVAL_LLM_BASE_URL` | 실행 중 모델 바꾸기 | `packages/da_app/da_app/config.py` |
| `measure_*.py` | 기존 측정 스크립트 | `tests/eval/` |
| `[eval]` | 설정 | `config/config.toml` |

# 핵심 결정

* 새 측정을 만들지 않고 기존 스크립트를 하위 프로세스로 묶는다. 스크립트의 판정 규칙은 바꾸지 않는다.
* 모델 · 주소는 설정 파일을 고치지 않고 EVAL 환경 변수 두 개로만 바꾼다.
* 사설망 · loopback 밖의 모델 주소는 --allow-external 없이는 거부한다.
* 점수 파일에는 답을 넣지 않고, 답 앞 200자는 git 에 올리지 않는 따로 된 파일(`*.answers.json`)에 둔다.
* 회귀(▼)는 2%p 이상 하락, 20문항 이하면 2문항 이상. 모델이 같아도 흔들리므로 ▼ 는 `--repeat` 로 다시 재어 확인한다.
* 모델 · 임베딩 · 리랭커 · DB 가 하나라도 안 되면 재지 않는다. 문항 JSONL 통일은 2단계.
* 인용 정확도는 에이전트의 인용 검사 값을 모은 것이다. 답 내용이 맞는지는 뜻하지 않는다.
* 첫 행동만 보는 지표가 놓치는 '검색 누락'을 따로 센다(P3).

# 문서

* [spec](<../DA-012-eval-command/spec.md>) - 무엇을 왜 만드는지, 요구사항 · 성공 기준, 지금 상태(머리말)
* [plan](<../DA-012-eval-command/plan.md>) - 측정별 결과 모양, 결과 파일 구조, 설정
* [tasks](<../DA-012-eval-command/tasks.md>) - 작업 목록과 끝난 것

# 관련 스펙

* [DA-001 에이전트 CLI와 사내 문서 검색 · 색인](<DA-001-agent-cli-rag.md>) - 정답률 평가 · 도구 선택 측정의 출처
* [DA-004 문서 바로 읽기와 새 문서 만들기](<DA-004-document-tools.md>) - 첫 행동 · 읽기 · 만들기 측정
* [DA-009 한글(HWPX) · 엑셀(XLSX) 문서로 저장하기](<DA-009-hwpx-create.md>) - 형식 · 저장 길 측정
