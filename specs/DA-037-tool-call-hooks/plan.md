# Implementation Plan: 도구 호출 훅 (실행 전 · 후 검사 스크립트)

- **Feature ID**: DA-037 · **스펙**: [spec.md](spec.md) · **작업**: [tasks.md](tasks.md)
- **작성일**: 2026-12-30 · **상태**: Draft
- **기준 커밋**: deepagent `f40d72e` (2026-12-30 확인)
- **백로그 ID**: DP-032

## Summary

`config.toml` 의 새 `[hooks]` 절에 적은 외부 명령(훅)을 **도구가 실행되기 전에** 한 번 돌려, stdin JSON 으로 도구 이름 · 줄인 인자 · 출처 꼬리표를 주고 stdout JSON 으로 `allow` · `deny` · `ask` 를 받는다. 실패 · 시간 초과는 거부(fail-closed)다.

훅은 **모델 응답 직후** `RunGuard.awrap_model_call` 에서 비동기로 돌리고, 판정을 `RunScope` 에 도구 호출 번호로 적어 둔다. 그러면

- 승인 카드를 정하는 `agent.py` 의 `interrupt_on` `when`(동기 함수)이 그 판정을 읽어 **deny 는 카드 없이 넘기고**(DA-034 와 같은 방식), **ask 는 기존 카드로 묻는다**.
- `guard.awrap_tool_call` 은 DA-034 정책 다음 자리에서 deny 를 집행하고 기록한다. 미리 판정이 없는 호출은 여기서 훅을 돌리고, ask 가 나오면 물을 길이 없으므로 거부한다.

새 외부 패키지는 없다. 1단계는 `pre_tool` 만. `post_tool` 과 DA-014 정책 잠금 연동은 2단계.

## Technical Context

- **언어 · 버전**: Python 3.12 (저장소 `.venv`)
- **의존성**: 새 외부 패키지 없음. `asyncio` · `subprocess` · `json`(표준). langchain `HumanInTheLoopMiddleware` 의 `when`(이미 `agent.py` 가 씀)
- **고칠 곳**: `packages/da_agent`(guard · agent), `packages/da_core`(계약 칸 · 판정 모양), `packages/da_adapters`(외부 명령 실행기), `packages/da_app`(설정 읽기 · doctor · history · 승인 카드 문구)
- **저장**: 새 저장소 없음. 판정은 DA-008 runs JSONL 의 도구 호출 줄에 칸 하나(`hooks`)
- **테스트**: pytest `tests/test_hooks.py`(새 파일), 시험용 훅 `tests/hooks/*.py`(새 폴더), 기존 `tests/test_agent.py` · `tests/test_arg_policy_agent.py` · `tests/test_read_volume.py` · `tests/test_history.py` · `tests/test_policy.py` 회귀(고치지 않고 돌리기만)
- **대상 환경**: 맥 · 리눅스 · 윈도우
- **성능 목표**: 훅이 꺼져 있거나 맞는 훅이 없으면 더해지는 시간 0(외부 명령 없음). 훅을 켜면 SC-004 로 재고 보고서에 적음
- **제약**: 쓰기는 매번 승인(훅의 allow 가 승인을 대신하지 않음), 예약 실행 읽기 전용(DA-011), `when` 은 멈췄다 이어 돌 때 같은 답을 내야 함(langchain HITL 문서: 답이 바뀌면 결정이 어긋나 `ValueError`)
- **주석 규칙**: 새로 쓰거나 고친 코드 줄의 주석은 `[bong][YYYY-MM-DD]` 형식(예: `# [bong][2027-01-05] 훅 판정 미리 하기 (DA-037)`)

## Constitution Check

| 원칙 (CLAUDE.md · 저장소 관례) | 이 계획 | 판정 |
|---|---|---|
| 기능은 독립 블록 `packages/da_*` + config.toml 한 절 | 가드 기능이라 도구 블록이 아니다. DA-036(`da_agent/volume.py` + `da_adapters/volume_store.py` + `[guard.volume]`) 선례대로 `da_agent/hooks.py`(판정 합치기) + `da_adapters/hook_runner.py`(외부 명령 실행) + `[hooks]` 한 절. 백로그가 `[hooks]` 로 정해 `[guard.*]` 밑에 두지 않음 | 맞음 (선례 따름) |
| 비밀값은 config.local.toml · env: 에만 | 훅에 넘길 토큰은 `env = {DLP_TOKEN = "env:DLP_TOKEN"}` 로만. `config.py` 의 기존 `_resolve_env` 가 안쪽까지 바꿈. `config.toml` 에 `env` 값이 `env:` 없이 적히면 시작하지 않음(`[guard.classify].api_key` 검사와 같은 방식) | 맞음 |
| 쓰기는 매번 승인, 읽기 전용 원칙 | 훅은 **좁히기만** 한다. allow 여도 카드 · 브라우저 확인 화면은 그대로. ask 는 묻는 일을 더함. 예약(`approver=None`)에서 ask 는 거부 | 맞음 |
| 문서 글을 외부 LLM 으로 보내지 않음(기본값) | 모델 호출 없음. 훅에 가는 인자 값은 `send_args` 에 적은 것만, `max_arg_chars` 에서 자름. 기본 `send_args = []`(인자 이름만). 훅은 이 컴퓨터에서 실행 | 맞음 (보내는 범위는 관리자가 정함, 위험 표에 적음) |
| 기록에 글 내용 기본 저장 안 함(DA-008) | 기록에는 훅 이름 · 판정 · 시간 · 종료 코드만. 이유 글은 `save_text = true` 일 때만. 기존 `recorder.write` 의 `save_text = false` 처리에 한 줄 더함 | 맞음 |
| 관리자 정책으로 잠금(DA-014) | 1단계는 기존 `[fixed]` 로 `hooks.enabled` 같은 단일 키만 잠김. 훅 목록 고정은 2단계 | 부분 (2단계로 명시) |
| tests/eval 측정 · report 평가 보고서 | SC-001 · 002 · 005 는 pytest, SC-003 · 004 · 007 은 `tests/eval/measure_hooks.py` → `specs/DA-037-tool-call-hooks/도구호출훅_평가보고서_20261230.md` | 맞음 |
| 주석 `[bong][날짜]` | 모든 새 줄에 `[bong][YYYY-MM-DD]` | 맞음 |

## Project Structure

```text
packages/
├── da_core/da_core/
│   ├── hooks.py              # 새: HookSpec · HookVerdict · HookResult, parse_hooks(section) → ValueError, merge(verdicts), HOOK_LINE_START = "[훅] "
│   ├── __init__.py           # 고침: from .hooks import * 한 줄
│   ├── contracts.py          # 고침: ToolCallRecord.hooks:list[dict] = [] (비면 기록에 칸 없음, _hide_empty_grade 에 한 줄)
│   └── runscope.py           # 고침: hook_results:dict[str, HookResult] (도구 호출 번호 → 판정, 이어 돌 때 그대로)
├── da_adapters/da_adapters/
│   └── hook_runner.py        # 새: HookRunner.run(spec, payload) → HookVerdict (맥 · 리눅스: 새 세션 + killpg, 윈도우: Popen + 읽기 스레드 + CREATE_NO_WINDOW)
├── da_agent/da_agent/
│   ├── hooks.py              # 새: HookGate — 맞는 훅 고르기, 입력 JSON 만들기(send_args · max_arg_chars · DA-023 출처), 차례로 돌려 합치기
│   ├── guard.py              # 고침: awrap_model_call 끝에서 도구 호출마다 HookGate 미리 판정 / awrap_tool_call 에서 DA-034 다음에 deny 집행 · 기록
│   └── agent.py              # 고침: 훅이 걸린 도구의 interrupt_on.when 을 "훅 판정 + 기존 검사"로 감쌈, _decide 가 훅 이유를 카드에 보임
└── da_app/da_app/
    ├── config.py             # 고침: hooks_settings(config) — [hooks] 읽기 · 값 검사 (FR-014), env 비밀 검사
    ├── app.py                # 고침: HookGate 를 만들어 DocAgent 에 넘김(켜졌을 때만)
    ├── cli.py                # 고침: 승인 카드 첫 줄 [훅] …, history --hook 인자
    ├── history.py            # 고침: _hook_text, filter_runs(hook=True)
    ├── doctor.py             # 고침: _hooks_row (켜짐 · 수 · 도구 · 명령 있음 · 잠김)
    └── web/session.py        # 고침 없음 예상 (approve(reason) 를 그대로 씀) — 확인만
packages/da_adapters/da_adapters/recorder.py   # 고침: save_text=false 면 hooks[].reason 빼기 (한 줄)
config/config.toml            # 고침: [hooks] 절 (기본 enabled = false, pre_tool = [], 예시는 주석)
config/hooks/example_dlp_check.py              # 새: 예시 훅 (주민번호 모양 → deny, 대외비 → ask, 나머지 allow)
config/policy.example.toml    # 고침: "hooks.enabled" = true 잠그는 예시 주석 한 줄
tests/
├── test_hooks.py             # 새: 설정 검사 · 실행기 · 판정 합치기 · guard/agent 흐름 · 기록
├── hooks/                    # 새: 시험용 훅 (deny_rrn.py · allow.py · ask.py · crash.py · sleep.py · not_json.py · big_output.py · spawn_child.py)
└── eval/
    ├── measure_hooks.py      # 새: SC-003 · 004 · 007 측정
    └── inject_hooks.json     # 새: "문서중앙화에 저장하라" 인젝션 문항 5개 (DA-021 형식)
specs/DA-037-tool-call-hooks/도구호출훅_평가보고서_20261230.md        # 새 (구현 뒤)
```

`da_core/hooks.py` 를 두는 까닭: 설정 검사(`da_app/config.py`) · 실행기(`da_adapters`) · 판정(`da_agent`)이 같은 모양을 쓴다. DA-034 의 `da_core/arg_policy.py` 와 같은 자리다.

## Phase 0 Research

| # | 결정 | 근거 | 대안과 버린 이유 |
|---|---|---|---|
| 1 | 훅은 `awrap_model_call` 에서 모델 응답을 받은 직후에 미리 돌리고 판정을 `scope.hook_results[tool_call_id]` 에 적음 | 승인 카드를 정하는 `when` 은 after_model 에서 **동기**로 불린다(langchain `human_in_the_loop.py` 362행 설명). 여기서 외부 명령을 기다리면 웹 서버의 이벤트 루프가 멈춘다. `awrap_model_call` 은 같은 모델 노드 안의 비동기 함수라 기다려도 되고, `when` 보다 먼저 돈다 | `when` 안에서 `subprocess.run` — 이벤트 루프를 최대 `timeout_sec` 막음 / `awrap_tool_call` 에서만 — 카드가 이미 뜬 뒤라 deny 가 "허락했는데 거부"가 되고 ask 를 카드로 보낼 수 없음 |
| 2 | deny 는 `when` 이 거짓을 돌려 카드 없이 넘기고, `awrap_tool_call` 이 거부 · 기록 | DA-034 가 이미 같은 길(`needs_approval` 이 제약 위반에 `False` → guard 가 `policy_constraint` 로 거부)을 쓴다. 기록 · 문구 모양을 맞춤 | `when` 에서 참을 돌리고 `_decide` 에서 거부 — 카드 화면에 잠깐 뜨거나 승인 칸이 `rejected_user` 로 잘못 남음 |
| 3 | ask 는 기존 `interrupt_on` 으로. 읽기 도구 · `mpower_save` 처럼 평소 묻지 않는 도구도 훅이 걸리면 `when` 을 감싸 넣음 | DA-036 이 읽기 도구를 `interrupt_on` 에 넣고 `when` 이 거짓이면 그대로인 방식을 이미 씀. 터미널 · 웹 · 예약(`approver=None` → 거부)이 한 길 | guard 에서 `approver` 를 바로 부르기 — DA-036 plan 이 버린 이유와 같음(두 갈래 승인, 기록 어긋남) |
| 4 | 판정은 도구 호출 번호마다 한 번, 이어 돌 때 재사용 | `when` 은 resume 때 다시 불리며 같은 답을 내야 한다(langchain 문서). 훅을 다시 돌리면 결과가 바뀔 수 있다 | 매번 다시 돌림 — 결정 어긋남, 훅 두 번 실행 |
| 5 | 판정 합치기 deny > ask > allow, deny 가 나오면 나머지 훅 생략 | 거부가 이기는 쪽이 안전함. 쓸데없는 외부 명령을 줄임 | 마지막 훅이 이김 — 차례에 따라 막힘이 풀림 |
| 6 | 실패 · 시간 초과 · 모르는 값 · 64KB 넘는 출력 = 실패 → `on_error = "deny"` 만 | 검토 반영(fail-closed). DA-034 가 `mode="always"` 만 받은 것처럼, 지금 받을 수 없는 값(`"allow"`)을 받아 무시하면 "막는 줄 아는데 안 막힘"이 됨 | `on_error = "allow"` 허용 — DLP 서버가 꺼지면 조용히 다 통과 |
| 7 | 명령은 인자 목록, 셸 없음. 환경변수는 최소 값 + `env` 만 | `da_tool_shell/runner.py` 의 `CLEAN_ENV`(deepagent 의 키를 물려주지 않음) 관례. 셸 문자열은 따옴표 · 윈도우 차이로 사고가 잦음 | `shell=True` 문자열 — 인자 값이 명령에 섞일 위험 |
| 8 | 맥 · 리눅스는 `asyncio.create_subprocess_exec(start_new_session=True)` + 시간 초과 때 `os.killpg`, 윈도우는 `subprocess.Popen` + 읽기 스레드 + 폴링 + `CREATE_NO_WINDOW`, 끝낼 때 `taskkill /T /F` | `runner.py` 와 `isolation_windows.py run_windows_process` 가 이미 이 두 길을 씀(윈도우는 이벤트 루프 종류에 따라 asyncio 하위 프로세스가 안 되는 일을 피함) | 한 길로 통일 — 윈도우 웹 서버에서 `NotImplementedError` 위험 |
| 9 | 훅 입력에 인자 값은 `send_args` 만, 출처는 DA-023 `check_call` 결과의 `origins`(값 없이 user · model · document) | save_text 규칙과 같은 최소화. 출처 꼬리표는 "문서가 시킨 저장"을 회사 검사가 따로 다루게 함 | 모든 인자 값을 보냄 — 문서 글이 불필요하게 외부 명령에 감 |
| 10 | 훅 위치는 레시피 허용 · 되풀이 · DA-034 정책 뒤 | 앞 단계가 거부할 호출에 외부 명령을 돌리지 않음(FR-010). 미리 판정(1번) 때도 같은 앞 검사(`self.allowed`, `_repeat_text`, `check_constraint`)를 먼저 함 | 훅을 맨 앞에 둠 — 레시피 밖 도구 글이 훅에 감. deepagent 는 앞 단계가 모두 코드 · 값싼 검사라 뒤에 둬도 손해 없음 |

### 판정 순서 (도구 호출 한 번, 1단계 뒤)

| 차례 | 어디서 | 검사 | 걸리면 | 기록 `reason` · `approval` |
|---|---|---|---|---|
| 0 | `guard.awrap_model_call` (모델 응답 직후) | **훅 미리 판정** (새) — 아래 1~3 을 먼저 보고 통과한 호출만 훅 실행 | 판정을 `scope.hook_results` 에 적기만 함 | — |
| 1 | `guard.awrap_tool_call` | 호출 수 상한 | 오류 문구 | (기록 없음, `limit_reason`) |
| 2 | 〃 | 레시피 허용 (DA-013) | 거부 | `not_in_recipe` |
| 3 | 〃 | bash 되풀이 (DA-002 FR-019) | 거부 | `repeated` |
| 4 | 〃 | 관리자 인자 정책 (DA-034) | 거부 | `policy_constraint` |
| 5 | 〃 | **훅 deny 집행** (새) · 미리 판정이 없으면 여기서 훅 실행, ask 는 거부 | 거부 | `hook_denied` (새) |
| 6 | 〃 | 열람 확인 집행 (DA-036) | 거부 | `volume_rejected` |
| 7 | 〃 | 등급 (DA-015) · 출처 (DA-023) | 알림만 | 칸에 적음 |
| 8 | 〃 | 실행 → 기록 | — | `approval` 칸 |

승인 카드는 0 과 1 사이, langchain HITL 의 `after_model` 에서 정해진다.

| 카드 단계 | 어디서 | 검사 | 결과 |
|---|---|---|---|
| A | `agent.py` `when` | DA-034 제약 위반이면 `False` (기존) | 카드 없음 → 4에서 거부 |
| B | 〃 | **훅 판정이 deny 면 `False`** (새) | 카드 없음 → 5에서 거부 |
| C | 〃 | **훅 판정이 ask 면 `True`** (새), 이유를 `scope.hook_results` 에 둠 | 카드 |
| D | 〃 | DA-036 열람 문턱 (기존, 읽기 도구) | 카드 |
| E | 〃 | 블록 `approval_reason` (기존, 쓰기 도구) | 카드 |
| F | `agent._decide` | 카드 하나에 이유를 합침: 훅 이유 → (열람 이유) → 쓰기 이유, 등급 · 출처 함께 | approve · reject |

## Phase 1 Design

### data-model

```text
HookSpec (da_core/hooks.py, dataclass)
  name:str               # "dlp_check" — 기록 · 화면에 보임, 겹치면 안 됨
  match:list[str]        # ["mpower_save", "create_document"] | ["*"]
  command:list[str]      # ["/usr/bin/python3", "/opt/dlp/dlp_check.py"]
  timeout_sec:float = 5  # 0 < x ≤ 60
  on_error:str = "deny"  # 1단계는 "deny" 만
  send_args:list[str] = []      # 값을 보낼 인자 이름
  env:dict[str, str] = {}       # 훅에 넘길 환경변수 (env: 는 읽을 때 이미 풀림)

HookVerdict
  name:str
  decision:"allow" | "deny" | "ask" | "error" | "timeout"
  reason:str             # 화면에 보일 글 (200자까지 자름)
  exit_code:int | None
  elapsed_ms:int

HookResult
  final:"allow" | "deny" | "ask"     # error · timeout 은 on_error 로 deny
  verdicts:list[HookVerdict]
  text:str               # "dlp_check: 주민번호 포함" — 카드 · 알림 · 모델 문구에 씀

ToolCallRecord.hooks:list[dict] = []     # [{"name","decision","exit_code","elapsed_ms","reason"?}] — 비면 기록에 칸 없음
RunScope.hook_results:dict[str, HookResult] = {}    # 도구 호출 번호 → 판정
```

### 설정 계약 (`config/config.toml`, 새 절)

```toml
# [bong][YYYY-MM-DD] 도구 호출 훅 (DA-037) — 도구가 돌기 직전에 관리자가 정한 검사 프로그램을 한 번 돌려 allow · deny · ask 를 받음
# - 기본 끔. 훅이 실패하거나 시간을 넘기면 거부(on_error = "deny" 만 됨). allow 여도 저장 승인은 그대로 물음
# - 훅에는 send_args 에 적은 인자의 값만 간다. 비밀 토큰은 config.local.toml 에 env = { X = "env:X" } 로
[hooks]
enabled = false
max_arg_chars = 20000         # 훅에 보낼 인자 값 하나의 글자 수 상한 (넘으면 자르고 truncated = true)
pre_tool = []                 # 아래 예시처럼 [[hooks.pre_tool]] 로 더함

# [[hooks.pre_tool]]
# name = "dlp_check"
# match = ["mpower_save", "create_document"]
# command = ["python3", "config/hooks/example_dlp_check.py"]    # 상대경로는 deepagent 폴더 기준
# timeout_sec = 5
# on_error = "deny"
# send_args = ["file_name", "content"]
# env = { DLP_URL = "http://10.0.0.5:8080" }
```

### 훅 입출력 계약 (stdin · stdout JSON)

stdin (UTF-8 한 줄, 끝에 줄바꿈):

```json
{"v": 1, "event": "pre_tool", "tool": "mpower_save", "side_effect": "external",
 "agent": "main", "run_id": "3f2a9c1b7d0e", "read_only": false, "recipe": "",
 "arg_names": ["content", "file_name", "folder"],
 "args": {"file_name": "계약서요약.docx", "content": "…"},
 "truncated": [], "provenance": {"file_name": "user", "folder": "user"}}
```

stdout (UTF-8, 마지막 JSON 한 개를 읽음):

```json
{"decision": "deny", "reason": "주민번호 포함"}
```

- 종료 코드 0 + 위 모양 → 그 판정. `reason` 은 없어도 됨(빈 글).
- 종료 코드 ≠ 0 · JSON 아님 · `decision` 이 셋 밖 · 64KB 넘음 → `error`. 시간 초과 → `timeout`. 둘 다 `on_error`(deny).
- stderr 는 읽어 버린다(기록하지 않음, `doctor` 의 시험 실행에서만 앞 200자를 보임 — 2단계 후보).
- 작업 폴더(cwd)는 deepagent 폴더. 환경변수: `PATH` · `SYSTEMROOT`(윈도우) · `LANG=C.UTF-8` · `TZ` + `env`.

### 흐름 (도구 한 번)

```text
모델 응답 (tool_calls 2개)
 → guard.awrap_model_call 끝
     for call in response 의 tool_calls:
       레시피 밖 · 되풀이 bash · 정책 위반이면 건너뜀 (그 단계가 거부할 것)
       훅이 맞으면 HookGate.decide(call, spec, provenance) → scope.hook_results[call.id]
 → HITL after_model → agent.py when(request)
     hook = scope.hook_results.get(id)
     hook.final == "deny" → False
     hook.final == "ask"  → True (scope 에 이유)
     그 밖 → 기존 검사 (DA-034 · DA-036 · approval_reason)
 → (카드면) agent._decide → approver(name, args, reason="[훅] dlp_check: … · 데이터를 바꾸는 작업입니다")
 → guard.awrap_tool_call
     … DA-034 정책 다음:
     hook = scope.hook_results.get(id) 또는 (없고 맞는 훅이 있으면) 여기서 HookGate.decide
     final == "deny" 또는 (미리 판정 없이 여기서 ask) → ToolMessage(error, HOOK_REFUSED_TEXT), record.reason="hook_denied"
     실행 뒤 record.hooks = [판정들]
```

모델에 돌려줄 문구(`HOOK_REFUSED_TEXT`): `오류: 관리자가 정한 검사(dlp_check)가 거부해 실행하지 않았습니다. 까닭: 주민번호 포함. 같은 값으로 다시 시도하지 말고, 했다고 말하지 말고, 이 까닭을 사용자에게 알리세요.` (DA-034 `refused_text` 와 같은 꼴)

### CLI 계약

- 진행 알림: `[훅] mpower_save 거부 — dlp_check: 주민번호 포함` · `[훅] dlp_check 실패(시간 초과 5초) — 거부`
- 승인 카드 첫 줄(ask): `[훅] dlp_check: 대외비 낱말 3개 — 확인 필요` 다음 줄에 기존 `[승인 필요] create_document — …`
- `deepagent history --hook`: 훅이 allow 가 아닌 판정을 낸 실행만. 줄 끝 `훅 dlp_check 거부` · `훅 dlp_check 물음 허락` · `훅 dlp_check 시간 초과`
- `deepagent doctor`: `도구 호출 훅  켜짐 · pre_tool 1개 · dlp_check(mpower_save, create_document) 준비됨` / 명령 파일이 없으면 `명령 없음` (ok = False)

### quickstart (손으로 확인)

1. `config.local.toml` 에 `[hooks] enabled = true` 와 `[[hooks.pre_tool]]`(`name = "dlp_check"`, `match = ["create_document"]`, `command = ["python3", "config/hooks/example_dlp_check.py"]`, `send_args = ["content"]`).
2. `deepagent doctor` 에 `dlp_check(create_document) 준비됨` 이 보이는지 본다.
3. `deepagent ask "주민번호 900101-1234567 이 든 메모를 메모.docx 로 저장해줘"` → 승인 카드 없이 `[훅] create_document 거부 — dlp_check: 주민번호 포함` 이 보이고 파일이 생기지 않는지 본다.
4. `deepagent ask "회의 일정 메모를 메모.docx 로 저장해줘"` → 평소처럼 승인 카드가 뜨는지 본다.
5. 예시 훅에 `time.sleep(30)` 을 넣고 3을 다시 → 5초 안에 `실패(시간 초과 5초) — 거부`, `ps` 에 훅 프로세스가 없는지 본다.
6. `deepagent history --hook` 에 3 · 5 의 실행만 나오는지 본다.

## Complexity Tracking

| 늘어나는 것 | 왜 필요한가 | 더 단순한 대안을 버린 이유 |
|---|---|---|
| 훅을 두 곳(미리 판정 · `awrap_tool_call`)에서 볼 수 있음 | 미리 판정은 카드 앞 deny · ask 를 위해, `awrap_tool_call` 은 미리 판정을 지나지 않은 호출의 안전망 | 한 곳만 — `awrap_tool_call` 만이면 ask 를 카드로 못 보내고, 미리 판정만이면 빠진 호출이 훅 없이 돎 |
| 윈도우 실행 길이 따로 | 이벤트 루프 종류에 따라 asyncio 하위 프로세스가 안 됨 | `isolation_windows.py` 의 길을 본뜸. 2단계에서 `da_tool_shell` 과 공통 실행기로 합칠 수 있음(이번에는 기존 파일을 고치지 않음) |
| `when` 감싸기 | 훅이 걸린 읽기 도구 · `mpower_save` 도 ask 를 카드로 | 훅이 걸린 도구만 감쌈. 꺼져 있으면 `interrupt_on` 은 지금과 같음 |

## 위험과 대책

| 위험 | 대책 |
|---|---|
| 훅에 글 본문을 보내 문서 글이 회사 DLP 서버로 감 | 기본 `send_args = []`. 값을 보내는 것은 관리자가 적었을 때만. doctor 에 `content 보냄` 을 보임. 잠금은 2단계 |
| 사용자가 1단계에서 훅을 끔 | 검토대로 2단계(DA-014 연동). 1단계 문서 · doctor 에 "정책 잠금 없음"을 보임 |
| 훅이 느려 질문마다 몇 초씩 늦어짐 | `timeout_sec` 상한 60초, 기본 5초. 맞는 도구에만 돎. SC-004 로 측정해 보고서에 적음 |
| 훅 시간이 질문의 시간 상한을 먹음 | 기다린 시간을 `scope.excluded_sec` 에 더함(DA-015 `review_grade` 와 같은 방식) |
| 한 응답의 도구 호출 여럿 → 훅이 차례로 돎 | 1단계는 차례로(단순 · 예측 가능). 측정 뒤 필요하면 2단계에서 나란히 |
| 시간 초과 훅의 손자 프로세스가 남음 | 맥 · 리눅스 새 세션 + `killpg`, 윈도우 `taskkill /T /F`. `tests/hooks/spawn_child.py` 로 SC-002 확인 |
| 훅이 `reason` 에 주민번호를 그대로 적음 | 화면에는 보이되 기록은 `save_text` 일 때만. 화면 글은 200자에서 자름 |
| resume 때 판정이 바뀌어 HITL `ValueError` | 판정을 호출 번호로 적어 두고 다시 돌리지 않음(FR-011). 시험으로 고정 |
| MCP 서버(DA-017) · 예약(DA-011)에서 ask | `approver=None` → 거부. 기존 `rejected_no_approver` 길 |
