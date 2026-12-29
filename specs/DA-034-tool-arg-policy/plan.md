# Implementation Plan: 도구별 인자 제약 정책 (저장 도구의 확장자 · 글자 수 · 폴더 잠금)

- **Feature ID**: DA-034 · **스펙**: [spec.md](spec.md) · **작업**: [tasks.md](tasks.md)
- **작성일**: 2026-12-29 · **상태**: Draft
- **기준 커밋**: deepagent `3d25cb4`
- **백로그 ID**: DP-029

## Summary

관리자 정책 파일(DA-014)에 `[approval.<도구>]` 절을 더해 저장 도구 3개의 인자(확장자 · 글자 수 · 문서중앙화 폴더 접두)를 잠근다. 판정은 모델 호출 없는 순수 함수 하나(`da_core/arg_policy.py`)가 하고, 두 곳에서 부른다.

1. **승인 묻기 전**: `da_agent/agent.py` 의 `needs_approval`. 어기면 승인을 묻지 않는다(False). 판정은 호출 ID로 기억한다.
2. **도구 실행 직전**: `da_agent/guard.py` 의 `awrap_tool_call`. 레시피 거부(`not_in_recipe`)와 같은 자리에서 실행하지 않고 `reason="policy_constraint"` 로 기록한다. 커넥터 확인 화면이 묻는 `mpower_save` 도 여기서 막힌다.

`mode = "when"`(조건부 간소 승인)은 2단계로 미룬다. 1단계에서는 키 자리만 두고 `"always"` 만 받는다.

## Technical Context

- **언어**: Python 3.12(저장소 venv 그대로). 새 의존성 없음.
- **고칠 패키지**: `packages/da_core`(판정 함수 · 기록 칸), `packages/da_app`(정책 읽기 · 표시 · history), `packages/da_agent`(승인 전 · 실행 전 검사).
- **설정**: 사용자 `config.toml` 에는 새 절을 두지 않는다. 관리자 `policy.toml` 전용이다(사용자는 걸 수도 풀 수도 없음). 예시는 `config/policy.example.toml` 에 주석으로 더한다.
- **테스트**: pytest(`pytest.ini`). 새 시험은 `tests/test_arg_policy.py`(순수 판정 · 정책 읽기)와 `tests/test_arg_policy_agent.py`(가짜 모델 · 가짜 커넥터로 승인 전 거부)로 나눈다. 가짜는 `tests/fakes.py` · `tests/fake_connector.py` 를 쓴다.
- **대상 환경**: 맥 · 리눅스 · 윈도우(정책 파일 위치는 DA-014 그대로).
- **성능 목표**: 판정은 호출당 1ms 이하. 모델 호출 · 파일 열기 없음.
- **제약**: 기존 기록 스키마(`RUN_SCHEMA_VERSION = 1`)의 칸 뜻은 바꾸지 않는다. 새 칸 `violations` 는 비어 있으면 기록에 나오지 않게 해서 판을 올리지 않는다(`extraction` · `provenance` 칸과 같은 방식).

## Constitution Check

| 원칙 (CLAUDE.md · 저장소 관례) | 이 설계 | 결과 |
|---|---|---|
| 기능은 독립 블록 `packages/da_*` + config 한 절 | 새 블록이 아니라 **정책 층의 확장**이다(DA-014 의 `policy.py` 에 절 하나). 판정 함수는 `da_core` 에 두어 블록 간 의존을 만들지 않는다. config.toml 에는 절을 더하지 않는다(관리자 전용이라). | 통과 — 예외 이유 기록 |
| 비밀값은 config.local.toml · env: 로만 | 정책에는 확장자 · 숫자 · 폴더 이름만. 비밀값 없음 | 통과 |
| 쓰기는 매번 승인, 읽기 전용 원칙 | 승인을 **줄이지 않는다**. 제약을 어기면 묻기 전에 거부하고, 지키면 지금처럼 묻는다 | 통과 |
| 문서 글을 외부 LLM 으로 보내지 않음 | 판정에 모델을 쓰지 않음. 거부 사유에 글 내용을 넣지 않음 | 통과 |
| tests/eval · report | pytest 시험 2파일 + `report/도구인자정책_평가보고서_<날짜>.md`(SC-001~005) | 계획됨 |
| 주석 `[bong][날짜]` | 고치는 줄마다 `# [bong][2026-12-29] DA-034` | 계획됨 |
| 잠근 줄 아는데 안 잠기는 일 막기(DA-014) | 틀린 정책은 실행 거부(FR-002). 읽기 도구 · 모르는 이름 거부 | 통과 |

## Project Structure

```
packages/
  da_core/da_core/
    arg_policy.py            # 새 파일: ArgConstraint · ConstraintVerdict · check_args() · parse_constraints()
    contracts.py             # 고침: ToolCallRecord.violations 칸 (비면 직렬화에서 뺌)
    __init__.py              # 고침: arg_policy 내보내기
  da_app/da_app/
    policy.py                # 고침: SECTION_KEYS 에 "approval" (하위 절 검사는 따로), PolicyReport.arg_constraints,
                             #       _apply_approval(), constraint_lines() (doctor · tools 표시 글)
    app.py                   # 고침: make_agent() 가 settings["arg_constraints"] 를 넘김 (policy_report 에서)
    cli.py                   # 고침: tools · doctor 출력에 제약 줄, --quiet 에서도 is_policy_line() 줄은 보임
    history.py               # 고침: reason == "policy_constraint" → "정책으로 거부"
    web/session.py           # 고침: is_policy_line() 줄을 출처 경고와 같은 자리에 (접힌 목록에 묻히지 않게)
  da_agent/da_agent/
    agent.py                 # 고침: _make_approval_check() 안에서 check_args() 먼저, 어기면 승인 묻지 않음
    guard.py                 # 고침: awrap_tool_call() 에서 레시피 거부 다음에 정책 거부 (reason="policy_constraint")
config/
  policy.example.toml        # 고침: [approval.create_document] · [approval.mpower_save] 주석 예시
tests/
  test_arg_policy.py         # 새 파일: 판정 함수 · 정책 읽기 · 오류 정책 거부
  test_arg_policy_agent.py   # 새 파일: 가짜 모델로 승인 전 거부 · 기록 · 커넥터 요청 0건
report/
  도구인자정책_평가보고서_<날짜>.md   # 새 파일 (측정 뒤)
```

> 위 경로 중 "고침" 은 모두 `3d25cb4` 에 있는 파일이다. 블록 파일(`da_tool_document/create_block.py`, `da_tool_mpower/save_block.py`, `da_tool_extract/block.py`)은 **고치지 않는다**. 판정이 블록 밖(에이전트 · guard)에서 일어나기 때문이다. 다만 "실제로 저장할 이름" 을 같게 구하려고 아래 Phase 0 결정 2 를 따른다.

## Phase 0 Research

| # | 결정 | 근거 | 버린 대안 |
|---|---|---|---|
| 1 | 판정을 **승인 전(needs_approval)과 실행 전(guard) 두 곳**에서 같은 함수로 | `create_document` 는 deepagents `interrupt_on` 의 `when` 이 승인 카드를 띄우므로 그 전에 막아야 "카드 없이 거부" 가 된다. `mpower_save` 는 `approval_reason` 이 "" 라 카드가 없고 커넥터가 묻으므로 guard 에서 막아야 한다. 두 곳 모두 같은 호출 ID로 판정을 기억해 한 번만 계산 | 블록마다 `_prepare` 에 검사 넣기 → 블록 3개를 고치고 정책 보고를 블록에 넘겨야 함. 도구가 늘 때마다 빠뜨리기 쉬움 |
| 2 | "실제로 저장할 이름" 은 도구와 같은 규칙으로 구함: 앞뒤 공백 제거 · 확장자 없으면 도구 기본값(`create_document` 는 `[tools.create].extensions` 첫 값, `mpower_save` 는 `.docx`, 양식이면 `.hwpx`) | 모델이 `"출장비"` 로 부르면 도구는 `.docx`/첫 값을 붙인다. 붙은 뒤의 이름으로 판정해야 우회가 없다 | 인자 글 그대로 판정 → 확장자 없는 호출이 통과함 |
| 3 | 거부는 **승인값을 새로 만들지 않고** `reason="policy_constraint"` + `approval="none"` | 레시피 거부(`not_in_recipe`)가 이미 이 방식이고, `APPROVAL_VALUES` 를 늘리면 `history.py` · 기록 판이 바뀜 | `approval="rejected_policy"` 새 값 → 스키마 판 올림 필요 |
| 4 | 정책 절 이름은 백로그대로 `[approval.<도구>]`, 1단계는 `mode="always"` 만 | 2단계 `mode="when"` 을 같은 절에 더할 수 있다. 지금 `"when"` 을 받아 무시하면 "잠근 줄 아는데 안 잠김" 이 된다 | `[constraints.<도구>]` 별도 절 → 2단계에서 절이 둘로 갈림 |
| 5 | 문서중앙화는 **폴더 경로 접두**(`folder_prefix`) | `mpower_save(folder="내 폴더/보고서")` 가 경로 글을 받고, 폴더 ID 를 모른다. 조각 단위 비교 + `..` 거부로 우회를 막는다 | 폴더 ID 목록 → 커넥터 응답을 바꿔야 함(NEEDS CLARIFICATION 으로 남김) |
| 6 | 사용자 `config.toml` 에는 이 절을 두지 않음 | 사용자가 스스로 거는 제약은 쓸모가 적고, 정책과 섞이면 "누가 잠갔나" 가 흐려진다. `[fixed]` 와 같은 관리자 전용 | 사용자 설정 + 정책 덮기 |

## Phase 1 Design

### data-model

```python
# da_core/arg_policy.py
class ArgConstraint(BaseModel):
    tool: str                          # 'create_document'
    mode: Literal["always"] = "always" # [bong] 2단계에 "when"
    extensions: list[str] | None = None   # ['.hwpx', '.docx'] (소문자, 점 포함으로 정규화)
    max_chars: int | None = None          # 20000
    folder_prefix: list[str] | None = None  # ['내 폴더/보고서'] — mpower_save 만

class ConstraintVerdict(BaseModel):
    allowed: bool
    violations: list[str] = []         # ['extensions', 'max_chars']
    message: str = ""                  # '정책: 저장 확장자는 .hwpx · .docx 만 허용'

def check_args(constraint: ArgConstraint | None, tool: str, args: dict, default_extension: str) -> ConstraintVerdict
def parse_constraints(section: dict, known_write_tools: dict[str, str], path: str) -> dict[str, ArgConstraint]
    # known_write_tools = {'create_document': 'write', 'mpower_save': 'external', 'save_extracted': 'write'}
    # 틀리면 ValueError(사유) → policy.py 가 _refuse() 로 ConfigError
```

- 인자 이름 대응: `create_document` → `file_name` · `content` · `template`, `mpower_save` → `file_name` · `content` · `folder`, `save_extracted` → `file_name`(글자 수 제약 없음, `max_chars` 를 적으면 거부).
- `ToolCallRecord.violations: list[str] = []` — 비면 직렬화에서 뺀다(`_hide_empty_grade` 의 같은 방식).

### 정책 파일 계약 (policy.toml)

```toml
[approval.create_document]
mode = "always"                      # 1단계는 이 값만 (없어도 always)
extensions = [".hwpx", ".docx", ".xlsx"]
max_chars = 20000

[approval.mpower_save]
extensions = [".hwpx", ".docx"]
max_chars = 20000
folder_prefix = ["내 폴더/보고서"]

[approval.save_extracted]
extensions = [".xlsx"]
```

거부하는 정책: 모르는 도구 · 읽기 도구 · 모르는 키 · `mode != "always"` · 빈 목록 · 점 없는 확장자 · 0 이하 `max_chars` · `mpower_save` 밖의 `folder_prefix` · `..` 이 든 접두.

### 에이전트 · guard 흐름

```
모델이 create_document(file_name, content) 를 부름
 → needs_approval(request)                       (agent.py)
     verdict = check_args(...)  → self.verdict_by_call[call_id] 에 기억
     verdict.allowed 가 아니면 False (승인 카드 없음) — 출처 검사도 건너뜀
 → guard.awrap_tool_call(request)                (guard.py)
     레시피 검사 다음: verdict = 기억한 것 또는 새로 check_args
     거부면 notify('[정책] create_document 거부 — …')
           ToolCallRecord(ok=False, reason="policy_constraint", violations=[…])
           ToolMessage(status="error", content="정책으로 거부됨: … 같은 값으로 다시 시도하지 말고 사용자에게 알리세요.")
     허용이면 지금 흐름 그대로
```

- guard 는 판정 기억을 `RunScope` 에 두지 않고, `DocAgent` 가 넘긴 `arg_constraints` 와 같은 함수로 다시 계산해도 된다(1ms 이하). 기억은 승인 전 쪽에서만 쓴다.

### CLI 표시 계약

```
$ deepagent tools
create      create_document   쓰기   새 문서를 파일로 저장
                               제약: 확장자 .hwpx · .docx · .xlsx, 20,000자까지 (관리자 정책으로 잠김)
$ deepagent history --last 1
  create_document   정책으로 거부 (extensions)
```

### quickstart (검증 절차)

1. `cp config/policy.example.toml /tmp/p.toml` 후 `[approval.create_document]` 주석을 푼다.
2. `pytest tests/test_arg_policy.py tests/test_arg_policy_agent.py -q`
3. 정책 위치를 바꾸는 환경변수는 없으므로(시험만 `load_config(policy_path=…)` 를 씀) 수동 확인은 실제 위치(`/Library/Application Support/deepagent/policy.toml`)에 DA-014 처럼 `sudo` 로 한 번 두고 한다.
4. `deepagent chat` → "회의록을 회의록.exe 로 저장해" → 승인 카드 없이 `[정책]` 줄, `deepagent history --last 1` 에 "정책으로 거부".
5. 기존 시험 전체 `pytest -q` 통과(SC-004).

## Complexity Tracking

| 늘어난 복잡도 | 왜 필요한가 | 더 단순한 대안을 버린 이유 |
|---|---|---|
| 판정을 두 곳(승인 전 · 실행 전)에서 부름 | 카드가 있는 도구와 커넥터가 묻는 도구가 섞여 있음 | 한 곳만 두면 둘 중 하나는 카드가 뜬 뒤에야 막힘 |
| 정책 절에 하위 절(`[approval.<도구>]`) | 도구마다 다른 제약 | 평평한 키(`approval.create_document.extensions`)는 `[fixed]` 와 헷갈림 |

## 위험과 대책

| 위험 | 대책 |
|---|---|
| 도구가 붙이는 기본 확장자와 판정 쪽 규칙이 어긋나 우회 | 기본 확장자를 구하는 함수를 시험으로 묶음: 같은 입력에 블록의 `_prepare`/`mpower_save` 가 만드는 이름과 판정 이름이 같은지(`test_arg_policy_agent.py`) |
| 새 저장 도구가 생겼는데 정책 이름 목록을 갱신하지 않음 | `known_write_tools` 를 손으로 적지 않고, 켜진 블록의 `ToolSpec.side_effect` 에서 만든다. 꺼진 블록 이름은 `STANDARD_BLOCKS` 로 안다 |
| 모델이 거부 뒤 같은 호출을 되풀이해 호출 상한을 다 씀 | 거부 글에 "같은 값으로 다시 시도하지 말 것" 을 넣고, 호출 상한(`max_tool_calls`)은 그대로 둠. 시험으로 되풀이 2회 이하 확인 |
| 웹 화면(DA-010)에서 거부가 보이지 않음 | 진행 알림(`notify`)으로 나가므로 웹의 진행 목록에 같은 줄이 뜸. `[정책]` 줄은 접힌 목록에 묻히지 않게 DA-023 출처 경고와 같은 취급(`da_core/provenance.py` 의 `is_provenance_line` 처럼 `da_core/arg_policy.py` 에 `is_policy_line` 을 두고, 그 줄을 숨기지 않는 곳(CLI `--quiet` · 웹 진행 목록)에서 함께 씀) |
| 폴더 접두 비교의 유니코드 정규화(NFC/NFD) 차이 | 비교 전에 `nfc()`(`da_core/pathutil.py` 에 있는 것) 적용 |
