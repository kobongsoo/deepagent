# Implementation Plan: DA-017 검색 · 근거 도구 MCP 서버 (읽기 전용)

- **Spec**: [spec.md](spec.md) · **작성일**: 2026-12-23 · **상태**: Draft
- **기준 커밋**: deepagent `9b6796d` (맥북 로컬) · **백로그 ID**: DP-010

## Summary
`da_app` 에 `deepagent mcp serve` 명령을 더한다. 명령은 지금 앱(`App.load_blocks(read_only=True)`)으로 블록을 불러 도구를 만들고, `[mcp_server].tools` 허용 목록 ∩ `side_effect == "read"` ∩ 내보내기 금지 목록 밖인 도구만 MCP 서버(공식 `mcp` 파이썬 SDK, stdio)에 등록한다. 호출마다 `RunScope` 를 새로 열어 블록 코드가 지금과 똑같이 돌게 하고, 끝나면 DA-008 `JsonlRecorder` 에 `source="mcp"` 한 줄을 남긴다. 모델(LLM)은 부르지 않는다. 1단계 3MD, 2단계(streamable HTTP · 토큰) 2MD.

## Technical Context
- **블록 규격**: `packages/da_core/da_core/contracts.py` `ToolSpec(name, side_effect: read|write|external, for_subagents)`. 읽기 도구: `search_docs` · `get_document`(`da_tool_rag`), `read_document`(`da_tool_document/read_block.py`), `bash`(`da_tool_shell`), `mpower_list/search/read`(`da_tool_mpower`). 쓰기 · 외부: `create_document`(write), `mpower_save`(external), 색인 도구.
- **블록 불러오기**: `packages/da_app/da_app/registry.py` `load_blocks(…, read_only=True)` — 읽기 도구가 없는 블록은 만들지 않음(DA-011). 4) 단계에서 "알린 이름과 실제 도구가 같은지"를 이미 검사하므로 도구 ↔ ToolSpec 대응을 믿을 수 있다.
- **ACL**: `BlockContext.groups` 를 블록이 `build_tools` 때 잡아 둠(`da_tool_rag/block.py` `groups = list(context.groups)`) → 서버 시작 때 정한 그룹이 모든 호출에 쓰인다. 클라이언트 인자에는 그룹이 없다(FR-004).
- **호출 장부**: `packages/da_core/da_core/runscope.py` `RUN_SCOPE`(ContextVar) · `current_scope()`. 도구 안에서 `scope.add_evidence` · `add_hits` · `add_degraded` 를 부르므로, 호출마다 `RUN_SCOPE.set(RunScope())` 로 새 장부를 열고 끝나면 근거 · 빠진 기능을 꺼내 기록한다.
- **기록**: `packages/da_adapters/da_adapters/recorder.py` `JsonlRecorder.write(question, result: AgentResult, schedule_id="")` — `AgentResult(run_id, status, evidence, degraded, tool_calls=[ToolCallRecord(name, agent, args, ok, elapsed_sec, result_chars)])` 로 감싸 쓰고, 선택 인자 `source="mcp"` 를 더한다(칸 추가는 기록 판 1 유지 — DA-008 규칙: 빼거나 뜻을 바꿀 때만 올림). `question` 은 `""`(MCP 호출에는 질문이 없음), 검색어는 `save_text=true` 일 때만 `args` 값으로 남는다.
- **이력**: `packages/da_app/da_app/history.py` `filter_runs(…, schedule="")` 와 같은 모양으로 `source=""` 인자, `cli.py` `history --source`.
- **외부 전송 검사**: `packages/da_app/da_app/mpower_setup.py` `check_text_stays_inside(config)` 는 `[mpower].allow_external_llm` 과 생성 모델 주소를 본다. MCP 서버는 생성 모델을 쓰지 않으므로 그대로 쓸 수 없고, 같은 키 `[mpower].allow_external_llm` + 새 키 `[mcp_server].clients_internal_only` 로 판정하는 작은 함수 `check_mcp_clients(config)` 를 둔다. 임베딩 · 리랭커 주소는 지금 `check_index_addresses` 그대로.
- **MCP SDK**: 저장소 `.venv` 에 `mcp 2.3.0` 이 이미 설치돼 있음(deepagents 의존성으로 들어옴, `requirements.txt` · `da_app/pyproject.toml` 에는 없음) → `requirements.txt` 와 `da_app` 의존성에 고정 판으로 적는다. 2.x 의 서버 API 이름(`FastMCP`/저수준 `Server`)과 stdio 실행 방식은 Phase 0 에서 확인한다.
- **CLI**: `packages/da_app/da_app/cli.py` argparse 하위 명령(`web` · `history` · `schedule` 과 같은 자리) — `mcp` 아래 `serve`(1단계), 나중에 `tools`(내보낼 도구 미리 보기).
- **stdout**: stdio 방식은 stdout 이 MCP 통신이라 알림(`notify`)은 모두 stderr. 지금 CLI `notify` 가 stderr 로 쓰는지 Phase 0 에서 확인.
- **대상 환경**: macOS(맥북) · 리눅스 먼저, 윈도우는 DA-003 순서대로 뒤에.

## Constitution Check
| 원칙 (CLAUDE.md · 지금 스펙들) | 이 계획 |
|---|---|
| 기능은 독립 블록 + config.toml 한 절 | 도구가 아니라 **앱 명령**(DA-010 web · DA-011 schedule 과 같은 자리). 블록 코드는 고치지 않는다. 설정은 새 절 `[mcp_server]` 하나 ✔ |
| 블록끼리 import 금지 · da_agent 를 고치지 않음 | 서버는 `App` 이 만든 도구 객체만 쓴다. 블록 이름을 몰라도 되게 `ToolSpec.side_effect` 와 이름 허용 목록만 본다(내보내기 금지 목록은 도구 이름 규칙 `bash` · `mpower_*`) ✔ |
| 실제 서버 주소 · 비밀값은 config.local.toml · env: 만 | 1단계는 주소 · 비밀값 없음(stdio). 2단계 토큰은 `token = "env:DEEPAGENT_MCP_TOKEN"` 만 허용 ✔ |
| 쓰기 동작은 매번 승인 / 읽기 전용 | 쓰기 · 외부 도구는 내보내지 않음(승인 창을 띄울 사람이 없는 연결). `read_only=True` 로 블록을 불러 저장 블록 자체를 만들지 않음 ✔ |
| 외부 LLM으로 문서 글 전송 금지(기본값) | `[mpower].allow_external_llm = false` 이면 `clients_internal_only = true` 확인 없이는 시작 거부(FR-006). `[trace].allow_external` 이 켜져 있으면 시작 거부(지금 규칙과 같음) ✔ |
| tests/eval 측정 · report 평가 보고서 | 가짜 포트 + MCP 클라이언트 시험(test_mcp_server.py), SC-001 같은 결과 측정 스크립트(tests/eval/measure_mcp_parity.py), `report/MCP서버_평가보고서_YYYYMMDD.md` · 사용설명서 절 ✔ |
| `[bong][날짜]` 주석 | 고치는 줄마다 `# [bong][2026-12-xx] DA-017` ✔ |
| 관리자 정책(DA-014) | 키 이름 `mcp_server.enabled` · `mcp_server.tools` 를 DA-014 잠금 대상 목록에 올리도록 그쪽에 알림(이 스펙은 정책 층이 있으면 그 값을 읽기만 함) ✔ |

## Project Structure
```
packages/da_app/da_app/
├── cli.py                 # 고침: mcp serve 하위 명령, history --source
├── history.py             # 고침: filter_runs(source=…), 목록에 출처 표시
├── mcp_server/            # 새로
│   ├── __init__.py
│   ├── exposure.py        # 내보낼 도구 고르기 (허용 목록 ∩ read ∩ 금지 목록 밖) — 순수 함수
│   ├── guard.py           # check_mcp_clients(config), 분당 호출 상한
│   └── server.py          # MCP 서버 만들기 · 도구 감싸기(RunScope · 기록) · stdio 실행
├── mcp_cli.py             # 새로: serve 명령 본체 (설정 읽기 → 점검 → 서버 실행)
packages/da_adapters/da_adapters/recorder.py   # 고침: write(…, source="") 칸
config/config.toml          # 고침: [mcp_server] 절 (예시 값)
requirements.txt            # 고침: mcp==2.3.0 고정
packages/da_app/pyproject.toml   # 고침: dependencies 에 "mcp"
tests/test_mcp_server.py    # 새로
tests/eval/measure_mcp_parity.py   # 새로 (SC-001 · SC-005)
report/CLI_사용설명서_20261219.md  # 고침: "다른 AI 클라이언트에 붙이기" 절
report/MCP서버_평가보고서_YYYYMMDD.md   # 새로
```

## Phase 0: Research
1. `mcp 2.3.0` 서버 API: 도구 등록 방식(데코레이터 vs `list_tools`/`call_tool` 핸들러), 인자 JSON 스키마를 직접 줄 수 있는지(LangChain 도구의 `args_schema` → JSON Schema 변환 재사용), stdio 실행 함수 이름. 결정을 plan "구현 메모"에 적는다.
2. LangChain 도구 → MCP 도구: `tool.name` · `tool.description` · `tool.args_schema.model_json_schema()` 를 그대로 옮길지, 설명을 MCP 클라이언트용으로 짧게 바꿀지(지금 설명은 deepagent 프롬프트 규칙과 짝이라 그대로 두는 것을 추천).
3. `notify` · 로그가 stdout 에 찍히는 곳이 없는지(stdio 깨짐) — `App.__init__` · 블록 `build_tools` · 파서 시작 메시지 확인.
4. `rag` 블록의 `search_docs` 가 질문 그대로 검색(`_take_question_query`, `scope.question`)을 쓰는데, MCP 호출에는 질문이 없음 → `scope.question = ""` 이면 그 단계를 건너뛰는지 확인(건너뛰면 SC-001 "CLI 와 같은 결과"의 비교 기준을 '모델이 부른 도구 결과'로 맞춤).
5. MCP 클라이언트 시험 도구: SDK 의 `stdio_client` + `ClientSession` 으로 시험에서 서버를 하위 프로세스로 띄우는 방법.

## Phase 1: Design

### 설정 (`config/config.toml`)
```toml
[mcp_server]               # [bong][2026-12-xx] 다른 AI 클라이언트가 deepagent 검색 · 근거 도구를 쓰게 (DA-017)
enabled = false            # true 라야 deepagent mcp serve 가 켜짐 (DA-014 정책으로 잠글 수 있음)
transport = "stdio"        # 1단계는 stdio 만 (2단계 "http")
tools = ["search_docs", "get_document"]   # 내보낼 도구. 읽기 도구만, bash · mpower_* 는 적어도 내보내지 않음
clients_internal_only = false   # [mpower].allow_external_llm = false 일 때, 붙일 클라이언트가 사내 모델만 쓰면 true
max_calls_per_minute = 60  # 넘으면 도구 오류 (GPU · 리랭커 서버 보호)
# 2단계: host = "127.0.0.1" · port = 8771 · token = "env:DEEPAGENT_MCP_TOKEN"
```

### 데이터 모델
- `Exposure(exposed: list[str], skipped: list[tuple[str, reason]])` — reason: `"쓰기"` · `"외부"` · `"내보내기 금지 도구"` · `"켜진 블록에 없음"`.
- 기록 줄(DA-008 판 1에 칸 추가): `source: "mcp"`, `client: "<클라이언트 이름>"`(MCP initialize 의 clientInfo.name, 있으면), `tool_calls` 1개, `evidence`(근거 ID), `degraded`, `status: ok|error`, `question_chars: 0`.

### 도구 계약 (MCP 쪽)
| MCP 도구 | 인자 (그대로) | 결과 |
|---|---|---|
| `search_docs` | `query: str`, `top_k: int = [tools.rag].top_k` | 텍스트 1개: CLI 도구 결과와 같은 글(`[d_…] 제목 · 쪽 · 절 경로 (section_id=…)\n본문…` 여러 개). 빠진 기능이 있으면 끝에 `빠진 기능: …` |
| `get_document` | `doc_id: str`, `section_id: int?`, `page: int?`, `offset: int = 0` | 텍스트 1개: 원문 조각 |
| `read_document` (설정으로만) | 지금 도구 인자 그대로 | 텍스트 1개, 근거 ID `f_…` |
오류는 MCP 도구 결과 `isError = true` + 한국어 이유 한 줄(서버는 계속 돎).

### CLI 계약
```
deepagent mcp serve [--config 경로] [--groups hr,all]   # stdio, stderr 에 시작 알림
  시작 알림(stderr): MCP 서버(stdio) · 내보냄: search_docs, get_document · 검색 범위: hr · 내보내지 않음: create_document(쓰기)
  종료 코드: 0 정상 종료 · 1 설정 거부(꺼짐 · 사내 확인 없음 · 정책 잠금) · 2 검색 저장소 연결 실패
deepagent history --source mcp
```

### quickstart (검증 절차)
1. `config.local.toml` 에 `[mcp_server] enabled = true` · `clients_internal_only = true`.
2. `deepagent mcp serve --groups all` 을 MCP 파이썬 클라이언트(시험 스크립트)로 띄움 → `list_tools` 에 2개.
3. `search_docs {"query":"출장비 일비"}` → `[d_…]` 근거 ID 확인 → 그 ID로 `get_document`.
4. `deepagent history --source mcp --limit 5` → 방금 두 호출.
5. `enabled = false` 로 되돌리고 시작 거부 확인.
6. (선택) 사내 모델을 쓰는 MCP 클라이언트 하나(예: LM Studio · 사내 챗봇)에 붙여 실제 질문 3개.

## Complexity Tracking
| 복잡도 | 왜 필요한가 | 더 단순한 안을 버린 이유 |
|---|---|---|
| 허용 목록 + 금지 목록 두 겹 | `bash` · `read_document` · `mpower_*` 는 side_effect=read 지만 밖으로 내보내면 위험 | "read 면 모두"는 폴더 둘러보기 · 문서중앙화 연결까지 열림 |
| 호출마다 RunScope 새로 열기 | 블록이 `current_scope()` 로 근거를 적으므로 장부가 있어야 근거 ID를 기록 가능 | 장부 없이 부르면 근거가 버려져 FR-007 근거 기록 불가 |
| `clients_internal_only` 확인 키 | 클라이언트의 모델을 deepagent가 알 수 없음 | 막기만 하면 사내 모델 클라이언트도 못 씀, 열기만 하면 외부 전송 금지 원칙 위반 |

## 위험과 대책
| 위험 | 대책 |
|---|---|
| 외부 모델을 쓰는 클라이언트(클라우드 AI 데스크톱 앱 등)에 붙여 문서 글이 회사 밖으로 나감 | 기본 꺼짐 + `clients_internal_only` 관리자 확인 + 사용설명서에 경고. DA-014 정책으로 `enabled = false` 잠금 가능 |
| stdout 에 알림이 섞여 MCP 통신이 깨짐 | 서버 실행 동안 `sys.stdout` 을 stderr 로 돌리는 감싸기 + 시험(test: 시작 알림이 stdout 에 없음) |
| 다른 클라이언트의 과도한 호출로 GPU · 리랭커 서버 부하 | `max_calls_per_minute`, `[tools.rag].max_top_k` 그대로 |
| `mcp` SDK 판 변경(2.x API) | 판 고정(`mcp==2.3.0`), 서버 감싸기를 `server.py` 한 곳에 모음 |
| 문서중앙화 커넥터 MCP와 혼동 | 사용설명서 · 카드에 "문서중앙화 문서는 mpower-connector MCP, deepagent 색인은 이 서버"를 표로 적음 |

## 구현 메모 (2026-12-23) — 조사 결과와 계획에서 달라진 것

- **SDK (T001)**: `mcp 2.3.0` 의 저수준 `Server(on_list_tools=…, on_call_tool=…)` 를 썼다. 인자 스키마를 dict 로 그대로 넘길 수 있다(`tool.tool_call_schema.model_json_schema()`). 시험은 SDK 의 `Client` 로 한다. 서버 객체를 바로 넣으면 같은 프로세스에서, `StdioServerParameters` 를 넣으면 다른 프로세스로 붙는다.
- **stdout (T002)**: SDK 의 `stdio_server()` 가 도는 동안 fd 1 을 stderr 로 돌린다. `sys.stdout` 을 따로 감싸지 않았다(파서 같은 C 라이브러리의 글까지 막힘). 도구가 stdout 에 글을 찍는 시험으로 확인했다.
- **질문 그대로 검색 (T002)**: `scope.question` 이 비면 건너뛴다. 첫 호출도 받은 검색어로만 찾는다.
- **블록은 필요한 것만**: `load_blocks(read_only=True)` 로 모두 만들지 않고, 먼저 `block_infos` 로 도구 목록만 본 뒤 내보낼 도구가 든 블록만 만든다.
- **시작 점검**: `check_index_addresses` 는 문서중앙화용 문구를 내므로 `check_mcp_clients` 안에서 임베딩 · 리랭커 주소를 따로 본다. `allow_external_llm = true` 면 이 점검들을 건너뛴다.
- **오류 판정**: 블록은 실패를 `오류:` 로 시작하는 글로 돌려준다. 그 글은 `isError` 로 바꾼다. 저장소 오류의 자세한 글(주소가 들 수 있음)은 stderr 에만 낸다.
- **정한 것(스펙의 물음)**: 관리자 확인 키를 둠 · `read_document` 는 설정으로만 · 그룹마다 서버를 따로 띄움. 모두 스펙의 권장안이다.
