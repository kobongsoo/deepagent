# Implementation Plan: DA-014 관리자 잠금 정책 파일

- **Spec**: [spec.md](spec.md) · **작성일**: 2026-12-23 · **상태**: 구현 끝 (실제와 다른 곳은 spec 의 "구현하며 바꾼 것")
- **기준 커밋**: deepagent `9b6796d` (맥북 로컬) · **백로그 ID**: DP-011

## Summary
`da_app` 의 설정 읽기(`load_config`) 맨 끝에 **관리자 정책 층**을 더한다. 정책 파일은 운영체제별 고정 경로의 `policy.toml` 하나이고, 있으면 `[fixed]` 값으로 덮고 · 도구 허용/금지로 `[tools].enabled` 를 거르고 · 폴더 상한 밖 read_roots 를 빼고 · 호출 상한을 줄인다. 결과와 함께 잠금 보고(무시된 사용자 값)를 만들어 doctor · tools · 시작 알림 · 실행 기록에 보인다. 깨진 정책은 실행 거부(fail closed). 서명은 2단계. 공수 3MD.

## Technical Context
- **설정 읽기**: `packages/da_app/da_app/config.py` `load_config(path)` — ① `config.toml` + `config.local.toml` `_deep_merge` ② 평가 환경변수(`EVAL_MODEL_ENV` · `EVAL_BASE_URL_ENV`)로 `[llm].model · base_url` 덮기 ③ `_resolve_env` ④ 필수 키 · DB 이름 검사 ⑤ 상대경로 → 절대경로. **정책은 ⑤ 뒤에 적용**한다(env: 값이 풀린 뒤라 비교가 정확하고, 경로도 절대경로).
- **외부 전송 검사가 있는 곳**: `mpower_setup.py` `check_text_stays_inside`(`[mpower].allow_external_llm` · `internal_hosts` · `[trace].allow_external`), `cli.py` `_disable_tracing`(`[trace].allow_external`), `eval_cli.py` 97~99행(`--allow-external` · `is_internal_address`). → 이 코드들은 **설정 값만 읽으므로** 정책이 설정을 덮으면 그대로 따른다. 고칠 곳은 eval 의 명령 인자 하나뿐.
- **도구 켜기**: `registry.load_blocks` 는 `tools_config["enabled"]` 만 본다. `/connect mpower` 는 enabled 를 바꾸지 않고 시작 때 켜진 블록만 쓴다(`cli.py` 694 · 698행). → enabled 를 설정 단계에서 거르면 충분.
- **읽기 폴더**: `[tools.shell]` · `[tools.read]` `read_roots`, 블록이 `da_core.resolve_read_roots` 로 실제 경로를 찾음. 정책은 같은 함수로 실제 경로를 얻어 비교한다.
- **호출 상한**: `[agent] max_model_calls · max_tool_calls · time_budget_sec` (`da_agent/guard.py` RunGuard 가 읽음).
- **기록**: `da_adapters/recorder.py` `JsonlRecorder.write(question, result, schedule_id)` — `policy_sha` 선택 인자를 같은 방식으로 더함(블록끼리 import 금지 → 값은 앱이 넘김).
- **파일 권한**: 맥 · 리눅스 `os.stat` 의 `st_uid == 0` · `st_mode & 0o022 == 0`. 윈도우는 1단계에서 확인하지 않음([NEEDS CLARIFICATION 3]).
- **새 의존성**: 없음(`tomllib` · `hashlib` · `os`).

## Constitution Check
| 원칙 (CLAUDE.md · 저장소 규칙) | 이 계획 |
|---|---|
| 기능은 독립 블록(`packages/da_*`) + `config.toml` 한 절 | 도구가 아니라 설정 층이라 블록을 만들지 않음. **`config.toml` 에 `[policy]` 절을 두지 않는다** — 사용자가 고칠 수 있는 파일에 정책 경로를 두면 우회되므로. 예시는 `config/policy.example.toml` ✔ (의도한 예외) |
| 실제 서버 주소 · 비밀값은 `config.local.toml` · `env:` 만 | 정책 파일에는 주소 · 비밀값을 넣지 않음(스위치 · 목록 · 숫자만) ✔ |
| 쓰기 동작은 매번 승인 · 읽기 전용 원칙 | 정책은 이를 더 좁히기만 함(넓히는 키 없음 — `allow` 는 상한, `[agent]` 는 최댓값) ✔ |
| 외부 LLM 으로 문서 글 전송 금지 기본값 | 기본값은 그대로, 정책으로 **고정**할 수 있게 함 ✔ |
| tests/eval 측정 · report 평가 보고서 | `tests/test_policy.py` + 맥 실기 우회 6종 + `report/정책잠금_평가보고서_YYYYMMDD.md` ✔ |
| `[bong][날짜]` 주석 | 고치는 곳마다 `[bong][2026-12-xx] DA-014` ✔ |
| 진행 상태는 spec 머리말 · tasks 에만 | wiki 카드에는 적지 않음 ✔ |

## Project Structure
```
packages/da_app/da_app/
├── policy.py              (새) POLICY_PATHS · read_policy() · apply_policy() · PolicyReport · check_policy_file_mode()
├── config.py              (고침) load_config(path, policy_path=…) 맨 끝에 apply_policy, config["_policy"] 에 보고 보관
├── doctor.py              (고침) _check_policy 행
├── cli.py                 (고침) tools 명령 '(정책으로 잠김)' · chat 시작 알림 · 기록에 policy_sha 넘김
├── eval_cli.py            (고침) 정책 [eval].allow_external=false 면 --allow-external · 회사 밖 평가 주소 거부
├── web/server.py          (고침) 시작 알림에 같은 문구 (있으면)
└── schedule/…             (고치지 않음 — load_config 를 거치므로 자동 적용, 시험만)
packages/da_adapters/da_adapters/recorder.py   (고침) policy_sha 선택 칸
packages/da_app/da_app/history.py              (고침) --run 보기에 정책 지문 한 줄
config/policy.example.toml                     (새) 관리자용 예시 (주석으로 각 키 설명)
tests/test_policy.py                           (새)
tests/test_config_registry.py · test_cli.py · test_history.py · test_eval_cmd.py   (시험 더함)
report/정책잠금_평가보고서_YYYYMMDD.md        (새, 구현 뒤)
report/CLI_사용설명서_20261219.md             (절 더함, 구현 뒤)
```

## Phase 0: Research
1. 맥 `/Library/Application Support/` 아래에 관리자 권한으로 파일을 두는 방법(`sudo install -o root -m 644`)과 일반 사용자 읽기 가능 여부 확인.
2. 잠글 수 있는 키 목록 확정: `config/config.toml` 의 모든 "절.키"를 펼쳐 `known_keys` 로 만들고, `[fixed]` 는 이 안의 키만 허용. 1단계 권장 잠금 키(예시 파일에 넣음): `mpower.allow_external_llm` · `mpower.internal_hosts` · `trace.allow_external` · `trace.save_text` · `web.host` · `tools.enabled`.
3. `resolve_read_roots` 가 `~` · 심볼릭 링크 · 없는 폴더를 어떻게 다루는지 확인(없는 폴더는 상한 비교에서 어떻게 셀지).
4. 평가(`eval`)가 하위 프로세스에 환경변수를 넣고 하위 프로세스가 다시 `load_config` 를 부르는지 확인 — 그렇다면 하위에서도 정책이 걸리므로 부모 검사 + 하위 검사 이중.

**조사 결과 (2026-12-23)**
1. `/Library/Application Support` 는 root:admin 0755 라 일반 권한으로는 쓸 수 없다. `sudo` 설치는 관리자 비밀번호가 필요해 확인하지 못했다(T026).
2. 키 목록은 기본 `config.toml` 의 잎 키에서 뽑는다. `--config` 로 준 파일이 아니라 늘 기본 파일이다. `llm.base_url` · `embed.url` · `rerank.url` 도 예시 파일에 주석으로 넣었다.
3. `resolve_read_roots` 는 빈 목록이면 설정 오류로 멈추고, 없는 폴더는 알리기만 한다. → 폴더가 안 남으면 도구를 끈다.
4. 평가 스크립트는 하위 프로세스에서 `load_config` 를 다시 부른다. → 부모 · 하위에서 정책이 두 번 걸린다.

## Phase 1: Design

### data-model — 정책 파일 (`policy.toml`, version 1)
```toml
version = 1
name = "○○기관 기본 정책 2027-01"      # 표시용

[fixed]                                 # 이 값으로 고정. 키는 "절.키" (안쪽 절은 "tools.read.read_roots")
"mpower.allow_external_llm" = false
"trace.allow_external" = false
"trace.save_text" = false
"web.host" = "127.0.0.1"

[tools]
allow = ["rag", "index", "shell", "read", "create", "mpower"]   # 켤 수 있는 블록 상한 (없으면 제한 없음)
deny  = ["mpower_save"]                                          # 늘 끔 (allow 보다 우선)

[read_roots]
within = ["~/Documents/공유", "/Volumes/규정"]   # shell · read 의 read_roots 상한

[output]
within = ["~/Documents/deepagent"]             # create · schedule 결과 폴더 상한

[agent]                                         # 최댓값
max_model_calls = 20
max_tool_calls = 15
time_budget_sec = 300

[eval]
allow_external = false
```
- 적용 순서: `[fixed]` → `[tools]` → `[read_roots]` · `[output]` → `[agent]` → `[eval]`(값만 보관).
- `~` 는 **실행하는 사용자**의 홈으로 푼다(관리자 홈 아님).

### data-model — 잠금 보고 (`config["_policy"]`)
```python
@dataclass
class PolicyReport:
    path: str            # "" 이면 정책 없음
    sha256: str
    name: str
    overridden: list[dict]     # [{"key":"mpower.allow_external_llm","user":True,"policy":False}]
    removed_tools: list[str]   # ["mpower_save"]
    removed_roots: list[dict]  # [{"section":"tools.read","path":"/Users/a/Desktop"}]
    capped: list[dict]         # [{"key":"agent.max_tool_calls","user":30,"policy":15}]
    eval_allow_external: bool | None
    warnings: list[str]        # 파일 권한 주의
```

### 계약 — 함수
- `policy.default_policy_path() -> str` (sys.platform 로 고름, 환경변수 안 봄)
- `policy.read_policy(path) -> dict | None` — 없음: None, 깨짐: `ConfigError("관리자 정책 파일을 읽지 못했습니다: …")`
- `policy.apply_policy(config, policy, known_keys) -> tuple[dict, PolicyReport]` — 순수 함수(파일 · 환경 안 봄, 경로 실재 확인은 주입한 함수)
- `config.load_config(path=None, policy_path:str|None=_DEFAULT)` — 시험만 `policy_path` 를 넘김. `cli.py` 의 `--config` 는 `path` 만 바꿈.

### 계약 — 화면
```
$ deepagent doctor
관리자 정책   ok  /Library/Application Support/deepagent/policy.toml (sha256:3fa1c09e2b7d) · ○○기관 기본 정책 2027-01
                  잠긴 값 4 · 사용자 값 무시 2: [mpower].allow_external_llm true→false, [agent].max_tool_calls 30→15
                  빠진 도구: mpower_save · 빠진 폴더: ~/Desktop ([tools.read])
관리자 정책   ok  주의: 정책 파일을 일반 사용자가 고칠 수 있습니다 (소유자 bong, 권한 0664)
관리자 정책   ok  없음 (사용자 설정만 씀)

$ deepagent tools
mpower_save  (정책으로 잠김 — 관리자가 끈 도구)

$ deepagent eval --allow-external --model gpt-x
관리자 정책으로 외부 모델 평가를 막았습니다 ([eval].allow_external = false)   (종료 코드 2)
```

### quickstart 검증 절차 (맥 실기)
1. `sudo mkdir -p "/Library/Application Support/deepagent" && sudo install -o root -m 644 config/policy.example.toml "/Library/Application Support/deepagent/policy.toml"`
2. `config.local.toml` 에 `[mpower] allow_external_llm = true`, `[tools] enabled` 에 `"mpower_save"`, `[agent] max_tool_calls = 30`.
3. `deepagent doctor` → "관리자 정책" 행에 3개 무시 표시.
4. `deepagent tools` → mpower_save 잠김 표시.
5. `DEEPAGENT_EVAL_LLM_BASE_URL=https://api.example.com/v1 deepagent eval --allow-external quick` → 거부.
6. `deepagent ask "규정 폴더에 뭐가 있어?"` → `logs/runs-날짜.jsonl` 마지막 줄에 `policy_sha`.
7. 정책 파일에 `version = 9` → 아무 명령이나 종료 코드 2.
8. `sudo rm` 으로 정책을 지우고 기존 시험 전부 통과 확인.

## Complexity Tracking
| 선택 | 이유 | 더 단순한 대안을 안 쓴 까닭 |
|---|---|---|
| 깨진 정책은 실행 거부 | 정책이 안 걸린 채 실행되면 관리자가 모름 | 경고만 하면 오타 하나로 잠금이 풀림 |
| `config.toml` 에 정책 절을 두지 않음 | 사용자가 정책 경로를 바꾸는 우회를 막음 | 설정 절 하나로 하면 저장소 규칙엔 맞지만 잠금이 무의미 |
| 키 목록을 `config.toml` 에서 뽑음 | 설정 스키마 파일을 새로 만들지 않음 | 스키마를 따로 두면 두 곳을 맞춰야 함 |

## 위험과 대책
| 위험 | 대책 |
|---|---|
| 사용자가 PC 관리자라 정책 파일을 직접 고침 | 1단계는 파일 권한 주의 + 실행 기록의 `policy_sha` 로 사후 확인. 2단계 서명 |
| 정책 때문에 아무것도 안 켜져 지원 문의 폭증 | doctor · 시작 알림에 무엇이 왜 빠졌는지 한 줄씩 |
| 기존 설정 읽기 회귀 | 정책 없을 때 결과 동일 시험(SC-002), 정책 적용은 순수 함수 |
| 윈도우 경로 · 권한 차이 | 1단계 경로 읽기 + 시험만, 실기는 DA-003 환경에서 추후 |
| 평가 하위 프로세스가 정책을 건너뜀 | 하위 프로세스도 `load_config` 를 거침을 Phase 0 에서 확인, 시험 추가 |
