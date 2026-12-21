# Implementation Plan: DA-008 실행 이력(감사 로그) 조회

- **Spec**: [spec.md](spec.md) · **작성일**: 2026-12-21 · **상태**: Draft v2 (2026-12-21 확인 질문 답 반영, spec-v2.md 기준)
- **기준 커밋**: deepagent `69cb15f` (맥북 로컬, 처음 작성은 공개판 `9d3c5b3` 기준) · **백로그 ID**: DP-003

## Summary
지금 있는 실행 기록(`JsonlRecorder`)에 **승인 결정 칸과 스키마 판 번호**만 더하고, 기록을 읽어 보여 주는 **`deepagent history` 명령**을 `da_app` 에 만든다. 새 블록 · 새 저장소는 만들지 않는다. 공수 2~3MD.

## Technical Context
- 언어 · 판: Python, deepagents 0.7.44, pydantic 2.14 (requirements.txt 고정 판 그대로, 새 의존성 없음)
- 기록 쓰기: `packages/da_adapters/da_adapters/recorder.py` — `JsonlRecorder.write(question, result)` 가 `AgentResult.model_dump()` 를 한 줄로. `save_text=false` 면 `answer` 를 빼고 `tool_calls[].args` 를 인자 이름 목록으로 바꿈
- 도구 호출 장부: `packages/da_agent/da_agent/guard.py` — 도구 실행 뒤 `scope.tool_calls.append(ToolCallRecord(...))`
- 승인 흐름: `packages/da_agent/da_agent/agent.py` — `_run_until_done` 이 `__interrupt__` 를 받으면 `_decide(action)` 이 approve/reject 를 돌려줌. `approver is None` 이면 "승인을 받을 수 없는 실행" 거절
- 계약: `packages/da_core/da_core/contracts.py` — `ToolCallRecord`, `AgentResult`
- 열람 기록: `da_adapters/recorder.py` `MpowerUseLog` → `logs/mpower-used-YYYYMM.jsonl`(run_id 포함, 0o600)
- CLI: `packages/da_app/da_app/cli.py` `_make_parser()` 의 subparsers(ask · chat · index · status · tools · doctor)
- 시험: pytest (`tests/`), 가짜 기록 파일로

## Constitution Check (CLAUDE.md · 저장소 원칙)
| 원칙 | 이 계획 |
|---|---|
| 기능은 독립 블록 + config 한 절 | 도구가 아니라 **CLI 명령**이라 블록을 만들지 않음. 설정은 기존 `[trace]` 절에 칸만 더함(새 절 없음) ✔ |
| 블록을 더할 때 da_agent · da_app 을 고치지 않음(DA-001 SC-006) | 이 기능은 **모든 도구에 쓰는 규칙**(승인 기록)을 넓히는 것이라 da_agent · da_core 를 고침. 특정 블록 이름을 아는 코드는 넣지 않음 ✔ |
| 실제 서버 주소 · 비밀값은 config.local.toml · env: | 해당 없음 ✔ |
| 쓰기 동작은 매번 승인, 읽기 전용 | `history` 는 기록을 읽기만 함 ✔ |
| 외부로 문서 글 전송 금지 | 기록은 로컬 파일, `save_text=false` 기본 유지 ✔ |
| tests · report | pytest 시험 + `report/` 사용설명서에 history 절 · 스키마 부록 ✔ |
| 주석 `[bong][날짜]` | 고치는 곳마다 `[bong][2026-12-21] DA-008` ✔ |

## Project Structure
```
packages/da_core/da_core/contracts.py      # ToolCallRecord.approval 칸, RUN_SCHEMA_VERSION 상수
packages/da_core/da_core/runscope.py       # RunScope.approvals: dict[call_key → 결정] (장부)
packages/da_agent/da_agent/agent.py        # _decide 결과를 scope 에 적기
packages/da_agent/da_agent/guard.py        # ToolCallRecord 만들 때 approval 채우기
packages/da_adapters/da_adapters/recorder.py  # write: schema 칸 / 새 함수 read_runs(folder) · read_mpower_uses(folder)
packages/da_app/da_app/history.py          # 새 파일: 거르기 · 찾기 · 화면 글 만들기
packages/da_app/da_app/cli.py              # history 하위 명령, 인자
config/config.toml                         # [trace] 설명 줄 보강(칸 추가 없음, 필요 시 history_limit)
tests/test_history.py                      # 새 시험
tests/fixtures/logs_v0/ · logs_v1/         # 가짜 기록 (예전 판 · 새 판)
report/CLI_사용설명서_*.md                  # history 절 · 기록 칸 부록 (새 판 날짜로)
```

## Phase 0: Research
1. **승인 결정과 도구 호출을 잇는 열쇠**: interrupt 의 `action` 에는 도구 이름 · 인자가 있고 tool_call id 는 없다. agent.py 는 이미 `_action_key(name, args)` 로 이유를 찾는다 → 같은 열쇠로 결정을 `scope.approvals[_action_key]` 에 적고, guard 가 도구를 실행(승인)하거나 거절 메시지를 받을 때 같은 열쇠로 찾는다. 거절된 호출은 guard 의 실행 단계에 오지 않을 수 있으므로 **거절은 `_decide` 에서 바로 `ToolCallRecord(ok=False, approval=...)` 를 장부에 적는다**. → T001 에서 deepagents 0.7.44 의 거절 경로가 guard 미들웨어를 지나는지 확인하고 둘 중 하나로 정한다.
2. **같은 도구 · 같은 인자 두 번**: 열쇠가 겹치므로 열쇠마다 결정 목록(큐)으로 둔다.
3. **읽기 속도**: 3,000줄 JSONL을 매번 다 읽어도 1초 안(파이썬 json 한 줄 수십 µs). 색인 파일은 만들지 않는다.

## Phase 1: Design

### data-model — 실행 기록 줄 (schema 1)
```json
{"schema": 1, "time": "2026-12-20T14:02:11+09:00", "run_id": "3f2a…", "session_id": "…",
 "status": "ok", "elapsed_sec": 12.4, "question_chars": 23, "answer_chars": 310,
 "tool_calls": [{"name": "search_docs", "agent": "main", "args": ["query"], "ok": true,
                 "elapsed_sec": 0.8, "result_chars": 2100, "approval": "none"},
                {"name": "create_document", "agent": "main", "args": ["content", "file_name"], "ok": false,
                 "elapsed_sec": 0.0, "result_chars": 0, "approval": "rejected_user"}],
 "evidence": [...], "citation_ok": true, "bad_citations": [], "model_calls": 3, "tokens": {...}}
```
- `approval` 기본값 `"none"`(승인이 필요 없는 도구). 예전 줄에 칸이 없으면 읽을 때 `"unknown"` 으로 보여 줌("기록 없음").
- `schema` 없으면 0.

### CLI 계약
```
deepagent history [--run ID] [--since YYYY-MM-DD] [--tool NAME] [--status ok|degraded|limit|error]
                  [--rejected] [--limit 20] [--json]
```
- 종료 코드: 0 = 결과 있음/없음 모두, 1 = 인자 오류, `--run` 을 못 찾음
- 목록 한 줄: `12-20 14:02  ok     3도구  create_document✗  3f2a1b…`

### quickstart 검증 절차
1. `deepagent ask "출장 안내문 만들어줘"` → 승인 묻기에서 `n`
2. `deepagent history` → 맨 위 줄에 `create_document✗`
3. `deepagent history --run <앞 6자>` → "✗ 거절(사용자)"
4. `deepagent ask "안내문 만들어줘" < /dev/null` (터미널이 아닌 실행) → "✗ 거절(승인 불가 실행)"
5. `grep -c '"question"' logs/runs-*.jsonl` → 0 (save_text=false)

## Complexity Tracking
| 더한 복잡도 | 이유 | 버린 더 단순한 안 |
|---|---|---|
| 거절 기록을 `_decide` 와 guard 두 곳에서 다룰 수 있음 | deepagents 가 거절된 호출을 미들웨어로 보내지 않을 수 있음 | guard 한 곳만 → 거절이 기록에서 빠짐 |

## 위험과 대책
| 위험 | 대책 |
|---|---|
| deepagents 판이 바뀌어 interrupt 모양이 달라짐 | T001 확인 결과를 시험(가짜 interrupt)으로 고정 |
| 인자 이름만 남겨 감사에 부족 | 2026-12-21 확정: 인자 이름만 남김(파일 이름에 민감한 말이 들어갈 수 있음). 필요하면 `save_text=true` 로만 |
| 기록 파일이 커짐 | 자동 지우기는 하지 않음(2026-12-21 확정). 사용설명서에 수동 정리 방법 |
| 열람 기록 파일 권한(0o600)과 실행 기록 권한이 다름 | 실행 기록도 새로 만들 때 0o600 으로 맞추는 것을 T006 에 포함(기존 파일은 건드리지 않음) |
