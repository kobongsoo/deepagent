---
type: Spec
title: "DA-016 사용자 지침 메모리"
description: 사용자가 직접 적은 용어 · 답 형식 · 자주 쓰는 폴더 지침(AGENTS.md)을 모든 질문의 지시문에 넣는 장기 메모리 1단계. 에이전트는 읽기만 하고, 사람이 memory 명령으로 보고 고치고 지움.
resource: ../DA-016-user-memory/spec.md
sources:
- id: s1
  resource: ../DA-016-user-memory/spec.md
  title: DA-016-user-memory spec.md
tags:
- 메모리
- 장기 메모리
- 사용자 지침
- 기억
- 선호 형식
- 용어
- memory
- AGENTS.md
- MemoryMiddleware
- long-term memory
---

# 언제 읽나

* "매번 같은 설명을 다시 한다", "답을 늘 표로 받고 싶다" 같은 요구를 다룰 때
* 지시문에 무엇이 덧붙는지, 메모리가 실행 기록 · 대화 저장소에 남는지 볼 때
* 자동으로 교훈을 쌓는 2단계를 검토할 때

# 주요 이름

| 이름 | 종류 | 있는 곳 |
|---|---|---|
| `deepagent memory show · edit · rm · path` | CLI 명령 | `packages/da_app/da_app/cli.py` |
| `load_memory` · `create_template` · `find_secret_lines` | 메모리 파일 읽기 · 견본 만들기 | `packages/da_app/da_app/memory_file.py` |
| `memory_section` · `RunScope.memory_text` | 지시문 단락 | `packages/da_agent/da_agent/memory_prompt.py` · `guard.py` |
| `write_rag_answer(memory_text=…)` | 답 전용 단계 지시문 | `packages/da_agent/da_agent/rag_answer.py` |
| `memory_chars` · `memory_hash` | 실행 기록 칸 | `packages/da_adapters/da_adapters/recorder.py` |
| `[memory]` | 설정 | `config/config.toml` |

# 핵심 결정

* 메모리는 사람이 쓴 짧은 지침만 담는다. 에이전트에게 메모리를 쓰는 도구를 주지 않는다.
* deepagents `MemoryMiddleware` 는 쓰지 않는다 — 그 안내문이 `edit_file` 저장을 시키고, deepagent 는 디스크를 건드리지 않는 `StateBackend` 를 쓴다. 앱이 질문마다 파일을 읽어 지시문 끝에 붙인다(대화 중에 고쳐도 다음 질문부터).
* 주 에이전트와 답 전용 단계(`rag_answer`) 지시문에 넣는다. 하위 에이전트에는 넣지 않는다.
* 대화 이어가기 저장소(DA-001 US3)와 섞지 않는다. 실행 기록에는 글자 수와 해시만 남긴다.
* 비밀값처럼 보이는 줄은 넣지 않고 경고한다. eval 은 기본으로 메모리를 끈다.
* 실행 뒤 자동 교훈 추출은 2단계 — eval 로 켬/끔 차이를 잰 뒤 정한다.

# 문서

* [spec](<../DA-016-user-memory/spec.md>) - 무엇을 왜 만드는지, 요구사항 · 성공 기준, 지금 상태(머리말)
* [plan](<../DA-016-user-memory/plan.md>) - 지시문 · 설정 · CLI 계약, 파일 구조
* [tasks](<../DA-016-user-memory/tasks.md>) - 작업 목록과 끝난 것

# 관련 스펙

* [DA-001 에이전트 CLI와 사내 문서 검색 · 색인](<DA-001-agent-cli-rag.md>) - 대화 이어가기(US3), 답 전용 단계
* [DA-012 도구 호출 평가 · 모델 비교 명령](<DA-012-eval-command.md>) - 메모리 켬/끔 효과 측정
* [DA-011 예약 · 반복 질의 실행](<DA-011-scheduled-ask.md>) - 예약 실행에서도 읽기만
