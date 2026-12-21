---
type: Spec
title: "DA-008 실행 이력(감사 로그) 조회"
description: 질문마다 쓴 도구 · 승인 결정 · 근거를 기록에서 다시 보는 history 명령과 기록 칸(승인 결정 · 판 번호).
resource: ../DA-008-run-history/spec.md
sources:
- id: s1
  resource: ../DA-008-run-history/spec.md
  title: DA-008-run-history spec.md
tags:
- 실행 이력
- 감사 로그
- 기록
- history
- audit log
- trace
- 승인 기록
- approval
- run_id
- JsonlRecorder
---

# 언제 읽나

* "이 답은 왜 이렇게 나왔나", "왜 저장이 안 됐나"를 기록에서 찾을 때
* 실행 기록(`logs/runs-*.jsonl`)의 칸과 판 번호를 볼 때
* 승인 · 거절 결정이 어디에 남는지 볼 때

# 주요 이름

| 이름 | 종류 | 있는 곳 |
|---|---|---|
| `deepagent history` | CLI 명령 | `packages/da_app/da_app/history.py` · `cli.py` |
| `ToolCallRecord.approval` | 기록 칸 | `packages/da_core/da_core/contracts.py` |
| `JsonlRecorder` · `read_runs` · `read_mpower_uses` | 기록 쓰기 · 읽기 | `packages/da_adapters/da_adapters/recorder.py` |
| `RunScope.note_approved` · `take_approval` | 승인 결정을 도구 호출에 잇기 (거절은 `DocAgent._decide` 가 바로 적음) | `packages/da_core/da_core/runscope.py` · `da_agent/agent.py` · `guard.py` |

# 핵심 결정

* 새 저장소를 만들지 않고 지금 기록 파일에 칸을 더한다. 예전 줄도 읽는다.
* 글(질문 · 답 · 인자 값)은 계속 기본으로 남기지 않는다.
* 사용자 거절과 "승인 받을 수 없는 실행" 거절을 구분해 남긴다.

# 문서

* [spec](<../DA-008-run-history/spec.md>) - 무엇을 왜 만드는지, 요구사항 · 성공 기준, 지금 상태(머리말)
* [plan](<../DA-008-run-history/plan.md>) - 구조와 설계, 확인한 사실
* [tasks](<../DA-008-run-history/tasks.md>) - 작업 목록과 끝난 것

# 관련 스펙

* [DA-001 에이전트 CLI와 사내 문서 검색 · 색인](<DA-001-agent-cli-rag.md>) - 승인 · 인용 검사
