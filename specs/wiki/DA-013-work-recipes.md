---
type: Spec
title: "DA-013 업무 레시피 저장 · 재실행"
description: 자주 하는 일을 SKILL.md 형식의 레시피(목적 · 허용 도구 · 단계)로 두고 이름으로 다시 실행한다. 레시피에 없는 도구는 모델에 주지 않고 부르면 거부한다.
resource: ../DA-013-work-recipes/spec.md
sources:
- id: s1
  resource: ../DA-013-work-recipes/spec.md
  title: DA-013-work-recipes spec.md
tags:
- 레시피
- 업무 레시피
- 워크플로
- 반복 업무
- 스킬
- 허용 도구
- 도구 제한
- recipe
- skill
- SKILL.md
- allowed-tools
- workflow
---

# 언제 읽나

* 반복 업무를 레시피 파일로 만들거나 고칠 때
* 레시피 실행에서 어떤 도구가 막히는지, 왜 거부됐는지 볼 때
* 방금 한 질문을 레시피로 저장할 때

# 주요 이름

| 이름 | 종류 | 있는 곳 |
|---|---|---|
| `deepagent recipe list · show · run` · chat `/recipe run · save` | CLI 명령 | `packages/da_app/da_app/cli.py` · `recipes/` |
| `SKILL.md` (name · description · allowed-tools) | 레시피 파일 | `config/recipes/<이름>/` · `~/deepagent/레시피/<이름>/` |
| `make_agent(recipe=…)` · `settings["recipe"]` | 에이전트 설정(도구 이름 필터 · 단계) | `packages/da_agent/da_agent/agent.py` |
| `RunGuard(allowed=…)` | 목록 밖 호출 거부 | `packages/da_agent/da_agent/guard.py` |
| `WebRecipes` · `schedule add --recipe` · `open_read_only_recipe` | 웹 · 예약에서 쓰기 | `packages/da_app/da_app/web/recipes.py` · `recipes/store.py` |
| `[recipes]` | 설정 | `config/config.toml` |

# 핵심 결정

* 레시피 형식은 deepagents · 다른 AI 도구의 SKILL.md 와 같게 한다. 새 형식을 만들지 않는다.
* 사람이 이름으로 고른 실행만 한다(터미널 · 웹 · 예약). 모델이 레시피를 스스로 고르는 것은 정답률을 잰 뒤에 정한다.
* 예약에는 읽기만 하는 레시피만 받고, 돌 때마다 다시 검사한다. 승인할 사람이 없기 때문이다.
* 레시피 도구만 모델에 주고(필터), 그래도 목록 밖을 부르면 guard 가 거부한다(이중 안전).
* 레시피 본문은 시스템 지시에만 넣는다. 사용자 말로 넣으면 레시피에 적힌 폴더가 색인 승인을 건너뛴다.
* 레시피가 도구를 한 번도 쓰지 않고 답하면 버리고 한 번 되돌린다. 앞 대화만 보고 답과 근거 번호를 지어내는 일이 있었다.
* 레시피로 돌 때는 답 전용 단계와 답 길이 안내를 끈다. 레시피의 단계를 함께 주는 답 전용 단계도 만들어 재 보았으나 정답률 차이가 없어 기본은 끔이다. 하위 에이전트(`task`)는 레시피에 적었을 때만 준다.
* 하위 에이전트로 실행하지 않고 메인 에이전트를 레시피 도구로 새로 만든다.
* 쓰기 도구는 레시피 안에서도 매번 승인. 레시피 저장(/recipe save)도 승인 뒤 새 파일로만.

# 문서

* [spec](<../DA-013-work-recipes/spec.md>) - 무엇을 왜 만드는지, 요구사항 · 성공 기준, 지금 상태(머리말)
* [plan](<../DA-013-work-recipes/plan.md>) - 도구 필터 · 거부 위치, 레시피 파일 · 기록 칸
* [tasks](<../DA-013-work-recipes/tasks.md>) - 작업 목록과 끝난 것

# 관련 스펙

* [DA-011 예약 · 반복 질의 실행](<DA-011-scheduled-ask.md>) - read_only 도구 필터의 원형, 2단계 예약 연계
* [DA-008 실행 이력(감사 로그) 조회](<DA-008-run-history.md>) - 레시피 이름 · 거부 기록
* [DA-009 한글(HWPX) · 엑셀(XLSX) 문서로 저장하기](<DA-009-hwpx-create.md>) - 예시 레시피의 저장 형식
