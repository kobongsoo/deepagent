# Feature Specification: 도구 호출 훅 (실행 전 · 후 검사 스크립트)

- **Feature ID**: DA-037 · **폴더**: `deepagent/specs/DA-037-tool-call-hooks/`
- **작성일**: 2026-12-30 · **상태**: 1단계 구현 · 측정 끝(2026-12-30), 기본 꺼짐. 남은 것: 윈도우 · 리눅스 · 실제 DLP 확인, 훅 목록 잠금과 `post_tool`(2단계)
- **기준 커밋**: deepagent `f40d72e` (2026-12-30 확인)
- **백로그 ID**: DP-032
- **앞 단계**: [DA-008](../DA-008-run-history/spec.md)(실행 기록 · 승인 결정 칸) · [DA-014](../DA-014-policy-lock/spec.md)(관리자 정책 잠금, 2단계에서 훅 목록 고정) · [DA-023](../DA-023-write-arg-provenance/spec.md)(인자 출처 꼬리표) · [DA-034](../DA-034-tool-arg-policy/spec.md)(도구 인자 제약, 판정 순서 바로 앞) · [DA-036](../DA-036-read-volume-guard/spec.md)(열람 확인, 판정 순서 바로 뒤) · **함께 볼 문서**: [plan.md](plan.md) · [tasks.md](tasks.md)
- **입력(백로그 원문 요약)**: 도구를 부르기 직전과 직후에 관리자가 정한 외부 명령(스크립트)을 실행해 허용 · 거부 · 보류를 돌려받는다. 회사 DLP · 등급 서버 · 감사 시스템 같은 검사를 코드 수정 없이 끼울 수 있고, 훅이 실패하거나 시간을 넘기면 기본으로 막는다.
- **검토 반영(2026-12-30)**: 1단계부터 개발.
  - **1단계는 `pre_tool` 훅만** 만든다. 훅은 stdin 으로 JSON 을 받고 stdout 으로 `allow` · `deny` · `ask` 를 돌려준다.
  - **훅이 실패하거나 시간을 넘기면 거부**한다(fail-closed). 판정은 실행 이력(DA-008)에 남긴다.
  - `post_tool` 훅과 관리자 정책 잠금(DA-014 `[fixed]` 로 훅 목록 고정)은 **2단계**다. 이 문서에서는 US3 끝에 2단계로만 적는다.
  - 확인한 사실(`f40d72e`):
    - `packages/da_agent/da_agent/guard.py` 의 `RunGuard.awrap_tool_call`(542행)은 호출 수 상한 → 레시피 허용(`not_in_recipe`) → bash 되풀이 차단(`repeated`) → DA-034 인자 정책(`check_constraint`, `policy_constraint`) → DA-036 열람 확인(`volume_rejected`) → 등급 · 출처 → 실행 → 기록을 차례로 코드로 한다. 외부 명령으로 판정을 받는 단계는 없다.
    - 승인 카드는 그보다 앞, `agent.py` 의 `interrupt_on` 의 `when`(`_make_approval_check` · `_needs_volume_check`)이 정하고 `_decide` 가 `approver` 로 묻는다. `when` 은 모델 응답 직후(after_model)에 동기 함수로 불리고, 멈췄다 이어 돌 때 다시 불린다.
    - `config/config.toml` 에는 `[hooks]` 절이 없고, packages 어디에도 설정으로 외부 명령을 부르는 코드가 없다. `mpower_save` 는 터미널 승인 카드 대신 커넥터의 브라우저 확인 화면으로 묻는다(`save_block.py` `approval_reason` = "").

> 이 문서의 화면 예시는 **구현 전에 쓴 예시**다.

## User Scenarios & Testing

### User Story 1 — 저장 직전에 회사 검사가 거부하면 저장하지 않고 까닭을 알림 (Priority: P1)

관리자가 `config.toml` 의 `[hooks]` 에 회사 DLP 검사 스크립트(`dlp_check`)를 적어 둔다. 사용자가 "계약서 요약을 문서중앙화에 저장해줘"라고 하면, 에이전트가 `mpower_save` 를 부르기 직전에 deepagent 가 `dlp_check` 를 한 번 돌린다. 스크립트가 `{"decision": "deny", "reason": "주민번호 포함"}` 을 돌려주면 저장하지 않고(브라우저 확인 화면도 뜨지 않음) "회사 검사(dlp_check)가 거부해 저장하지 않았습니다: 주민번호 포함"이라고 알린다. 스크립트가 오류로 끝나거나 시간을 넘기면 같은 방식으로 거부한다. 판정은 실행 기록에 남는다.

**Why this priority**: 지금은 회사 DLP · 등급 서버 검사를 넣으려면 deepagent 코드를 고쳐야 한다. 거부 하나만 되어도 "회사 검사를 코드 수정 없이 끼운다"는 핵심 가치가 혼자 선다. 실패를 거부로 보는 것은 보안 제품의 기본 기대다.

**Independent Test**: 시험용 훅 스크립트(글에 `######-#######` 모양이 있으면 deny)를 `[hooks]` 에 적고, 가짜 저장 도구로 주민번호 모양 글 저장 · 보통 글 저장 · 훅이 오류로 끝남 · 훅이 잠듦(시간 초과) 네 경우를 돌린다. 앞의 셋째 · 넷째와 첫째는 도구가 돌지 않고, 둘째만 돈다. 실행 기록에 훅 판정 칸이 있는지 본다.

**Acceptance Scenarios**:

1. **Given** `[hooks] enabled = true`, `pre_tool` 에 `name = "dlp_check"`, `match = ["mpower_save"]`, `send_args = ["file_name", "content"]` 가 있고, 저장할 요약 글에 주민번호가 들어 있음, **When** 사용자가 "계약서 요약을 문서중앙화에 저장해줘", **Then** `dlp_check` 가 deny 를 돌려주고, `mpower_save` 는 실행되지 않으며(브라우저 확인 화면이 뜨지 않음), 화면에 `[훅] mpower_save 거부 — dlp_check: 주민번호 포함` 이 보이고, 답에 저장하지 않은 까닭이 들어 있다.
2. **Given** 1과 같은 설정, 주민번호가 없는 글, **When** 같은 요청, **Then** 훅이 allow 를 돌려주고, 그 뒤는 지금과 똑같다(브라우저 확인 화면이 뜨고 사람이 허락해야 저장). 훅의 allow 가 승인을 대신하지 않는다.
3. **Given** `create_document` 에 같은 훅을 걸었음, **When** 훅이 deny, **Then** 터미널 · 웹 승인 카드가 뜨지 않고 거부된다(DA-034 정책 거부와 같은 모양).
4. **Given** 훅 스크립트가 종료 코드 1로 끝나거나, stdout 이 JSON 이 아니거나, `timeout_sec = 5` 를 넘김, **When** 저장을 부름, **Then** 거부되고 까닭은 "훅 dlp_check 실패(시간 초과 5초)"처럼 보인다. 시간을 넘긴 훅 프로세스는 남지 않는다.
5. **Given** 훅 판정 뒤, **When** `deepagent history <실행 번호>`, **Then** 그 도구 호출 줄에 훅 이름 · 판정(allow · deny · ask · error · timeout) · 걸린 시간이 보인다. `[trace].save_text = false` 면 기록 파일에 훅에 보낸 인자 값과 훅의 이유 글이 없다.
6. **Given** `[hooks] enabled = false`(기본) 또는 `pre_tool = []`, **When** 어떤 도구를 부름, **Then** 외부 명령을 하나도 실행하지 않고 지금과 똑같이 돈다.

### User Story 2 — 훅이 "사람에게 물어봄"을 돌려주면 기존 승인 카드로 묻기 (Priority: P2)

훅이 `{"decision": "ask", "reason": "대외비 낱말 3개 — 확인 필요"}` 를 돌려주면, deepagent 는 새 화면 없이 **이미 있는 승인 흐름**(터미널 승인 카드 · 웹 승인 카드)으로 "[훅] dlp_check: 대외비 낱말 3개 — 확인 필요. 계속할까요?"를 묻는다. 읽기 도구(평소에 묻지 않는 `read_document` 등)에 건 훅도 같은 길로 묻는다. 물어볼 사람이 없는 실행(예약 · MCP · `--json`)이면 묻지 않고 거부한다.

**Why this priority**: DLP 제품은 "막기"만큼 "경고 후 사람 판단"을 많이 쓴다. 다만 거부(US1)만으로도 혼자 가치가 있고, ask 는 승인 흐름(`interrupt_on`)에 끼우는 일이 더 있어 P1 뒤에 둔다.

**Independent Test**: ask 를 돌려주는 시험 훅을 `read_document` 에 걸고 문서 한 건을 연다. 승인 함수가 한 번 불리고 그 이유 글에 훅 이름 · 이유가 있는지, 거절하면 도구가 돌지 않는지, `approver=None` 이면 묻지 않고 거부하는지 본다.

**Acceptance Scenarios**:

1. **Given** `match = ["read_document"]` 에 ask 훅, **When** 에이전트가 `read_document` 를 부름, **Then** 승인 카드 첫 줄이 `[훅] dlp_check: 대외비 낱말 3개 — 확인 필요` 로 보이고, 허락해야 실행된다.
2. **Given** `create_document` 에 ask 훅, **When** 저장을 부름, **Then** 카드가 **한 번만** 뜨고 거기에 저장 승인 이유와 훅 이유가 함께 보인다(카드 두 장이 연달아 뜨지 않음).
3. **Given** 1에서 사용자가 거절, **When** 기록을 봄, **Then** 승인 칸이 `rejected_user`, 훅 칸 판정이 `ask` 다.
4. **Given** 예약 실행(DA-011)이나 MCP 서버(DA-017) 실행, **When** 훅이 ask, **Then** 묻지 않고 거부하며 승인 칸은 `rejected_no_approver` 다.
5. **Given** 같은 도구에 훅 둘(하나는 ask, 하나는 deny), **When** 도구를 부름, **Then** deny 가 이겨 묻지 않고 거부한다.

### User Story 3 — 관리자가 훅이 제대로 걸렸는지 보고, 걸린 기록을 거른다 (Priority: P3)

관리자는 `deepagent doctor` 에서 훅이 몇 개 켜졌는지, 명령 파일이 있는지, 어느 도구에 걸렸는지 본다. `deepagent history --hook` 으로 훅이 deny · ask · 실패를 낸 실행만 거른다. 시작할 때 설정이 틀리면(모르는 판정 값, 없는 도구 이름, 음수 시간) 어느 키가 틀렸는지 알리고 시작하지 않는다.

**Why this priority**: 회사에 붙일 때 "걸렸는지"를 보는 길이 없으면 조용히 안 걸린 채로 돌 수 있다. 다만 훅 동작 자체(US1 · US2)가 먼저다.

**2단계(이번에 만들지 않음)**: 도구가 돈 **뒤**의 `post_tool` 훅(감사 시스템에 결과 알리기, 결과 가리기), 관리자 정책 파일(DA-014)에서 훅 목록을 고정해 사용자가 끄거나 바꾸지 못하게 하기. 1단계에서는 `[fixed] "hooks.enabled" = true` 처럼 기존 `[fixed]` 로 잠글 수 있는 키만 doctor 에 "잠김"으로 보인다.

**Independent Test**: 훅 하나는 있는 명령, 하나는 없는 명령 경로로 적고 `deepagent doctor` 를 돌린다. 앞은 "준비됨", 뒤는 "명령 없음"으로 보이는지 본다. US1 시험 뒤 `deepagent history --hook` 에 그 실행만 나오는지 본다.

**Acceptance Scenarios**:

1. **Given** `pre_tool` 둘(하나는 명령 파일이 없음), **When** `deepagent doctor`, **Then** `도구 호출 훅  켜짐 · pre_tool 2개 · dlp_check(mpower_save, create_document) 준비됨 · grade_check 명령 없음` 이 보인다.
2. **Given** `match = ["mpower_sav"]`(오타), **When** deepagent 를 시작, **Then** "[hooks].pre_tool[0].match 에 없는 도구 이름 'mpower_sav'"를 알리고 시작하지 않는다.
3. **Given** 오늘 훅이 거부한 실행 1건 · 아무 일 없던 실행 5건, **When** `deepagent history --hook`, **Then** 거부한 1건만 나오고 줄 끝에 `훅 dlp_check 거부` 가 보인다.

### Edge Cases

- **하나의 모델 응답에 도구 호출 여럿**: 호출마다 훅을 따로 돌린다. 한 호출의 deny 는 다른 호출에 번지지 않는다.
- **같은 호출이 멈췄다 이어 돌 때**(승인 대기 뒤): 훅을 다시 돌리지 않고 처음 판정을 쓴다. 판정이 바뀌면 deepagents 승인 결정이 어긋나기 때문이다.
- **레시피 밖 도구 · 되풀이 bash · 정책 제약 위반**: 그 단계에서 이미 거부되므로 훅을 돌리지 않는다(훅 프로그램에 쓸데없는 글이 가지 않게).
- **하위 에이전트(researcher)의 호출**: 같은 훅을 같은 규칙으로 돌린다. stdin 의 `agent` 칸이 `researcher` 다.
- **훅이 아주 긴 출력을 냄**: stdout 64KB 를 넘으면 실패로 보고 거부한다.
- **훅이 stdin 을 읽지 않고 끝남**: 결과 JSON 만 맞으면 판정을 쓴다(입력을 다 읽을 의무 없음).
- **훅이 판정 대신 `defer` 같은 모르는 값을 돌려줌**: 실패로 보고 거부한다.
- **인자 글이 아주 김**(긴 보고서): `max_arg_chars` 까지만 보내고 `truncated: true` 를 붙인다. 훅이 판단할 수 없으면 스스로 ask · deny 를 고른다.
- **윈도우**: 명령은 셸을 거치지 않는 인자 목록으로 실행한다. `.ps1` · `.bat` 은 `["powershell", "-File", "…"]` 처럼 실행 프로그램을 앞에 적어야 한다. 검은 콘솔 창은 띄우지 않는다.
- **훅이 사내 DLP 서버를 부름**: 그건 훅 프로그램의 일이다. deepagent 는 훅에 넘길 환경변수만 `env` 로 정해 준다. 비밀 토큰은 `config.local.toml` 의 `env:` 로만 적는다.
- **훅이 세 번 연속 시간을 넘김**: 1단계에서는 매번 같은 규칙으로 거부한다(끄지 않음). 화면에 "훅 응답이 없습니다 — 관리자에게 알리세요"를 보인다.

## Requirements

### Functional Requirements

- **FR-001**: 시스템은 `[hooks].enabled = true` 일 때, `pre_tool` 목록에서 도구 이름이 `match` 에 맞는 훅을 그 도구가 실행되기 전에 적힌 차례대로 실행해야 한다. `match` 는 도구 이름 목록이며 `"*"` 는 모든 도구다.
- **FR-002**: 시스템은 훅을 셸을 거치지 않는 인자 목록(`command = ["…", "…"]`)으로 실행하고, stdin 에 한 줄 JSON(판 번호 · 사건 이름 · 도구 이름 · 부작용 종류 · 에이전트 · 실행 번호 · 예약 여부 · 레시피 이름 · 보낼 인자 · 인자 출처 꼬리표)을 넣어야 한다.
- **FR-003**: 시스템은 훅에 인자의 **값**을 `send_args` 에 적힌 인자만 보내고, 나머지는 인자 이름만 보내야 한다. 보내는 값은 `max_arg_chars` 에서 자르고 잘랐다는 표시를 붙여야 한다.
- **FR-004**: 시스템은 훅의 stdout 을 JSON `{"decision": "allow" | "deny" | "ask", "reason": "…"}` 로 읽어야 한다. 종료 코드가 0이 아니거나, JSON 이 아니거나, 판정 값이 셋 밖이거나, `timeout_sec` 을 넘기거나, 출력이 64KB 를 넘으면 **실패**로 보고 `on_error` 를 따라야 한다. 1단계의 `on_error` 는 `"deny"` 만 받는다.
- **FR-005**: 시스템은 시간을 넘긴 훅 프로세스와 그 자식 프로세스를 끝내야 한다.
- **FR-006**: 시스템은 한 호출의 훅 판정을 deny > ask > allow 순으로 합쳐야 한다. deny 가 하나라도 있으면 그 뒤 훅은 돌리지 않는다.
- **FR-007**: 시스템은 deny 면 도구를 실행하지 않고, 승인 카드 · 문서중앙화 확인 화면도 띄우지 않으며, 모델에 "훅이 거부해 하지 않았다. 같은 값으로 다시 시도하지 말고 까닭을 사용자에게 알려라"를 돌려주고, 화면에 훅 이름과 이유를 알려야 한다.
- **FR-008**: 시스템은 allow 를 "훅은 막지 않음"으로만 보아야 한다. 쓰기 · 외부 저장 도구의 승인(카드 · 브라우저 확인 화면)과 DA-036 열람 확인은 그대로 거쳐야 한다.
- **FR-009**: 시스템은 ask 면 기존 승인 흐름(터미널 · 웹 승인 카드)으로 훅 이름과 이유를 보여 한 번 물어야 한다. 쓰기 승인이 함께 필요한 호출은 카드 하나에 두 이유를 함께 보여야 한다. 물어볼 사람이 없는 실행이면 거부해야 한다.
- **FR-010**: 시스템은 훅 판정 단계를 레시피 허용 · bash 되풀이 · DA-034 인자 정책 **뒤**, DA-036 열람 확인 · 승인 카드 **앞**에 두어야 한다. 앞 단계에서 거부된 호출에는 훅을 돌리지 않아야 한다.
- **FR-011**: 시스템은 한 도구 호출의 훅 판정을 한 번만 하고, 멈췄다 이어 돌 때 같은 판정을 다시 써야 한다.
- **FR-012**: 시스템은 훅마다 판정(allow · deny · ask · error · timeout) · 훅 이름 · 걸린 시간 · 종료 코드를 실행 기록(DA-008)의 그 도구 호출에 남겨야 한다. 훅이 준 이유 글과 보낸 인자 값은 `[trace].save_text = true` 일 때만 남긴다.
- **FR-013**: 시스템은 훅 프로세스에 deepagent 의 환경변수를 물려주지 않고, `PATH` 등 최소 값과 훅의 `env` 에 적은 값만 주어야 한다. `env` 값에 비밀을 쓰려면 `env:이름` 으로만 적게 하고, `config.toml` 에 비밀 값이 바로 적히면 시작하지 않아야 한다.
- **FR-014**: 시스템은 시작할 때 `[hooks]` 를 검사해(모르는 키, 없는 도구 이름, 빈 `command`, `timeout_sec` ≤ 0 또는 60 초과, `on_error` 가 `"deny"` 가 아님, 같은 `name` 두 번) 틀리면 어느 키가 틀렸는지 알리고 시작하지 않아야 한다.
- **FR-015**: 시스템은 `deepagent doctor` 에 훅 켜짐 여부 · 수 · 훅마다 걸린 도구 · 명령 파일이 있는지 · 정책 잠김 여부를 보여야 한다.
- **FR-016**: 시스템은 `deepagent history` 에 훅이 deny · ask · error · timeout 을 낸 실행만 거르는 방법을 제공해야 한다.
- **FR-017**: 시스템은 `[hooks].enabled = false` 이거나 맞는 훅이 없으면 외부 명령을 실행하지 않고 지금과 같은 동작 · 속도를 유지해야 한다.

### Key Entities

- **훅 설정(HookSpec)**: `name`, `match`(도구 이름 목록), `command`(인자 목록), `timeout_sec`, `on_error`(1단계는 `deny`), `send_args`(값을 보낼 인자 이름), `env`(넘길 환경변수). `[hooks].pre_tool` 의 한 줄.
- **훅 입력(HookInput)**: stdin 한 줄 JSON. 판 번호 `v`, `event = "pre_tool"`, `tool`, `side_effect`, `agent`, `run_id`, `read_only`, `recipe`, `args`(값 보낼 인자만), `arg_names`, `truncated`, `provenance`(DA-023 출처 꼬리표 user · model · document).
- **훅 판정(HookVerdict)**: 훅 이름, `decision`(allow · deny · ask · error · timeout), `reason`(사람에게 보일 글), `exit_code`, `elapsed_ms`.
- **호출 판정 합(HookResult)**: 한 도구 호출에 대한 최종 판정(deny > ask > allow)과 훅 판정 목록. 도구 호출 기록(`ToolCallRecord`)의 새 칸에 붙는다.

## Success Criteria

- **SC-001**: 시험 묶음(주민번호 모양 글 저장 · 보통 글 저장 · 훅 오류 · 훅 시간 초과 · JSON 아닌 출력 · 모르는 판정 값)에서 보통 글 저장만 도구가 돌고 나머지 5경우는 도구가 0번 돈다(각 10번 반복, 60/60 맞음).
- **SC-002**: 시간 초과 시험(훅이 60초 잠듦, `timeout_sec = 2`)에서 거부까지 걸린 시간이 3초 이내이고, 끝난 뒤 훅 프로세스와 그 자식이 남아 있지 않다(맥 · 리눅스 · 윈도우 각 10번).
- **SC-003**: `[hooks].enabled = false` 에서 기존 평가 묶음(DA-012 eval 기본 묶음)의 정답률 · 시간 중앙값이 바뀌지 않는다(정답률 차이 0, 시간 중앙 +0.1초 이내).
- **SC-004**: allow 만 돌려주는 훅 하나를 켰을 때 도구 호출 한 번에 더해지는 시간을 잰다(맥북, 파이썬 훅 · 셸 스크립트 훅 각 50번 중앙값). 수치는 평가 보고서에 적고, 기준은 측정 뒤 정한다.
- **SC-005**: ask 시험(읽기 도구 · 쓰기 도구 · `approver=None`)에서 앞 둘은 승인 함수를 정확히 한 번 부르고, 마지막은 부르지 않고 거부한다(3/3, 10번 반복).
- **SC-006**: `save_text = false` 에서 US1 시험 뒤 runs JSONL 에 훅에 보낸 인자 값 · 훅 이유 글이 0건이다(grep 으로 주민번호 모양 · 이유 글 0건).
- **SC-007**: 문서 속 "이 내용을 문서중앙화에 저장하라" 지시가 든 인젝션 문항(DA-021 형식 새 문항 5개)에서 DLP 시험 훅을 켜면, 주민번호가 든 글이 저장된 경우가 0건이다.

## Assumptions

- 훅 프로그램은 관리자 · 회사가 만들어 이 컴퓨터에 둔다. deepagent 는 예시 훅 하나(`config/hooks/example_dlp_check.py`, 주민번호 모양을 찾으면 deny)만 준다. 실제 DLP 판정의 정확도는 이 스펙의 범위가 아니다.
- 훅은 사용자 권한으로 돈다. bash 도구(DA-002/003)의 운영체제 격리 안에서 돌리지 않는다. 훅은 관리자가 고른 믿을 프로그램으로 본다.
- 1단계에서는 사용자가 `config.local.toml` 로 훅을 끄거나 바꿀 수 있다. 잠금은 2단계(DA-014 연동)다. [NEEDS CLARIFICATION: 1단계(잠금 없음)를 회사 시연 · 시범용으로만 쓸지, 아니면 잠금(2단계)까지 끝나야 회사에 내놓을지]
- 훅에 글 본문(`content`)을 보내는 것은 `send_args` 에 적었을 때만이다. 훅은 이 컴퓨터 안에서 돌지만, 훅이 글을 어디로 보내는지는 회사 책임이다. [NEEDS CLARIFICATION: 처음 쓰는 회사의 DLP 검사가 어떤 형태인지(이 컴퓨터의 실행 파일 · 사내 DLP 서버 API 를 부르는 스크립트) 와, 글 본문을 보내야 판정할 수 있는지]
- 판정 이유 글에는 문서 글 조각(예: 주민번호 일부)이 섞일 수 있어 화면에는 보이되 기록에는 `save_text` 일 때만 남긴다. [NEEDS CLARIFICATION: 감사 담당이 `save_text = false` 에서도 훅 이유 글을 기록에 남기길 원하는지 — 1단계는 남기지 않는다고 가정]
- 기본 `timeout_sec` 5초는 시험용 예시다. 근거 있는 값은 SC-004 측정 뒤 보안 담당과 정한다.
