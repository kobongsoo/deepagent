# Feature Specification: 관리자 잠금 정책 파일 (도구 · 폴더 · 외부 전송 허용 목록)

- **Feature ID**: DA-014 · **폴더**: `deepagent/specs/DA-014-policy-lock/`
- **작성일**: 2026-12-23 · **상태**: 구현 끝 (2026-12-23, US1 ~ US3). SC-001 · 002 · 003 · 005 충족, SC-004 는 임시 위치에서 충족 — 평가 보고서(공개하지 않음). 남은 것: 맥 관리자 경로(`sudo`)에 두고 확인, 윈도우 · 리눅스 실기
- **기준 커밋**: deepagent `9b6796d` (맥북 로컬, 커밋 안 된 DA-012 작업 포함 상태에서 확인)
- **백로그 ID**: DP-011
- **앞 단계**: [DA-001](../DA-001-agent-cli-rag/spec.md)(설정 · 블록 구조) · DA-005(공개하지 않음)(외부 LLM 전송 금지 검사) · [DA-008](../DA-008-run-history/spec.md)(실행 기록) · [DA-012](../DA-012-eval-command/spec.md)(평가 환경변수) · **함께 볼 문서**: [plan.md](plan.md) · [tasks.md](tasks.md)
- **입력(백로그 원문 요약)**: 관리자가 둔 `policy.toml` 이 사용자의 `config.local.toml` 보다 우선해, 켤 수 있는 도구 · 읽을 폴더 상한 · 외부 LLM 전송 · 문서중앙화 저장 허용 여부를 사용자가 풀지 못하게 한다. doctor 가 정책 위반 설정을 표시한다. 근거: Claude Cowork(RBAC · 커넥터 도구별 읽기/쓰기 제한), Glean MCP(서버별 노출 도구 선택), MS Copilot Cowork(기본 꺼짐 · 관리자 활성화), Codex CLI 관리 설정(MDM → `requirements.toml` 우선, 허용 승인 정책 · 웹 검색 · MCP 서버 제한). 기대 효과: 기업 · 국방 배포 때 보안 설정 강제, 감사 때 정책 증빙. 구현 방안: `da_core` 설정 로더에 정책 층(맥 `/Library/Application Support/deepagent/policy.toml`, 윈도우 `%ProgramData%`, 리눅스 `/etc/deepagent`), 항목 tools.allow/deny, read_roots 상한, allow_external_llm · [trace].allow_external 고정, mpower_save 금지, [agent] 호출 상한 최댓값, doctor · tools 에 '정책으로 잠김' 표시. 4MD. 선행: 설치 패키지(관리자 권한 경로) 배포 방식, 정책 파일 서명은 2단계.
- **검토 반영(2026-12-23)**: 개발 권장, 4MD → **1단계 3MD**.
  - 설정은 `da_core` 가 아니라 `packages/da_app/da_app/config.py` 의 `load_config` 가 읽는다. 지금은 `config.toml` → `config.local.toml` → 평가 환경변수(`DEEPAGENT_EVAL_LLM_MODEL` · `_BASE_URL`, DA-012) 순서로 겹치고 정책 층은 없다(`policy.toml` 검색 0건). → **정책 층은 이 함수의 맨 마지막에 둔다.**
  - 외부 전송 스위치는 실제로 `[mpower].allow_external_llm` · `[mpower].internal_hosts`(백로그의 `[llm]` 아님)와 `[trace].allow_external`, 그리고 `deepagent eval --allow-external` 이다. 지금은 사용자가 `config.local.toml` 이나 명령 인자로 모두 풀 수 있다.
  - 1단계 범위: **정책 층 + doctor · tools 의 '정책으로 잠김' 표시 + 실행 기록에 정책 지문.** 정책 파일 서명 · MDM 배포 · 원격 갱신은 2단계.

> 이 문서의 화면 예시는 **구현 전에 쓴 예시**다. 실제 화면은 [사용설명서](../../report/CLI_사용설명서_20261219.md) 4.19 에 있다.

## 1. 한눈에 보기

```
(관리자가 설치) /Library/Application Support/deepagent/policy.toml
  [fixed]
  "mpower.allow_external_llm" = false
  "trace.allow_external" = false
  [tools]
  deny = ["mpower_save"]

(사용자) config/config.local.toml
  [mpower]
  allow_external_llm = true          ← 무시됨
  [tools]
  enabled = ["rag", "read", "create", "mpower", "mpower_save"]   ← mpower_save 빠짐

$ deepagent doctor
  …
  관리자 정책   ok  /Library/Application Support/deepagent/policy.toml (sha256:3fa1c09e2b7d) · 잠긴 값 3
                    사용자 값 무시: [mpower].allow_external_llm (true → false), [tools].enabled 의 mpower_save
$ deepagent tools
  …
  mpower_save  (정책으로 잠김 — 관리자가 끈 도구)
```

## User Scenarios & Testing

### User Story 1 — 관리자가 고정한 외부 전송 금지를 사용자가 풀 수 없다 (Priority: P1)
관리자가 정책 파일에 외부 전송 관련 값을 고정하면, 사용자가 `config.local.toml` · 평가 환경변수 · 명령 인자로 무엇을 바꾸든 실제로 쓰이는 값은 정책 값이다.

**Why this priority**: 공공 · 국방 고객이 deepagent 를 들일 때 가장 먼저 묻는 것이 "문서 글이 밖으로 나갈 수 있는가"다. 이 한 가지를 강제할 수 있어야 배포가 시작된다.

**Independent Test**: 시험용 정책 경로에 `[fixed] "mpower.allow_external_llm" = false` 를 두고, `config.local.toml` 에 `true` 를 둔 뒤 `load_config()` → 결과 값이 `false`, 잠긴 목록에 원래 사용자 값 `true` 가 기록됨.

**Acceptance Scenarios**:
1. **Given** 정책에 `"mpower.allow_external_llm" = false`, 사용자 설정에 `true`, **When** 회사 밖 주소의 생성 모델로 `/connect mpower`, **Then** 지금과 같은 거절 문구로 막히고, 끝에 "(관리자 정책으로 잠김)"이 붙는다.
2. **Given** 정책에 `"trace.allow_external" = false`, 사용자 설정에 `true`, **When** 아무 질문, **Then** LangSmith 등 외부 추적 환경변수가 꺼진 채 실행된다.
3. **Given** 정책 `[eval] allow_external = false`, **When** `deepagent eval --allow-external --model x` 를 회사 밖 주소로, **Then** 실행을 거부하고 종료 코드 2, "관리자 정책으로 외부 모델 평가를 막았습니다".
4. **Given** 정책 파일이 없음, **When** 어떤 명령, **Then** 지금과 똑같이 동작한다(회귀 없음).
5. **Given** 정책 파일의 TOML 문법이 틀림, **When** 어떤 명령, **Then** 실행하지 않고 "관리자 정책 파일을 읽지 못했습니다: <경로> — <이유>. 관리자에게 알리세요"를 보이고 종료 코드 2.

### User Story 2 — 켤 수 있는 도구 · 읽을 폴더 · 호출 상한을 관리자가 정한다 (Priority: P2)
관리자가 허용 · 금지 도구 블록, 읽기 폴더의 상한, 질문당 호출 상한의 최댓값을 정하면 사용자가 그 밖으로 넓힐 수 없다.

**Why this priority**: 외부 전송 다음으로 많이 요구되는 통제다(문서중앙화 저장 금지, 특정 공유 폴더만 읽기). US1 의 같은 층을 쓰므로 이어서 만든다.

**Independent Test**: 정책 `[tools] deny = ["mpower_save"]`, `[read_roots] within = ["/tmp/허용"]`, `[agent] max_tool_calls = 5` → 사용자 설정이 `mpower_save` 를 켜고 `/tmp/허용/하위` · `/tmp/다른곳` 을 read_roots 로, `max_tool_calls = 30` 을 두면 → 결과 enabled 에 mpower_save 없음, read_roots 는 `/tmp/허용/하위` 만, max_tool_calls 5.

**Acceptance Scenarios**:
1. **Given** `deny = ["mpower_save"]`, **When** 사용자가 `[tools].enabled` 에 `"mpower_save"` 를 더하고 `chat`, **Then** 시작 알림에 "mpower_save 는 관리자 정책으로 꺼져 있습니다"가 한 번 나오고 도구 목록에 없다.
2. **Given** `allow = ["rag", "read"]`, **When** 사용자가 `shell` 을 켬, **Then** shell 블록은 만들어지지 않는다.
3. **Given** `[read_roots] within = ["~/Documents/공유"]`, **When** `[tools.read].read_roots = ["~/Documents/공유/규정", "~/Desktop"]`, **Then** `~/Desktop` 은 빠지고 알림이 나온다. 남은 폴더가 없으면 지금처럼 "read_roots 에 적힌 폴더가 없습니다"로 동작한다.
4. **Given** 상한 밖 경로를 심볼릭 링크 · `..` 로 우회, **When** 설정 읽기, **Then** 실제 경로(realpath)로 비교해 빠진다.
5. **Given** `[agent] max_tool_calls = 5`, **When** 사용자 설정 30, **Then** 실제 상한 5. 사용자 값이 더 작으면(3) 사용자 값 3.

### User Story 3 — 정책이 걸린 사실을 사용자 · 감사자가 본다 (Priority: P3)
doctor · tools · chat 시작 알림과 실행 기록에서 어떤 정책이 적용됐고 어떤 사용자 값이 무시됐는지 확인한다.

**Why this priority**: 잠금 자체는 US1 · US2 로 끝나지만, "왜 안 켜지지?"를 지원 문의 없이 풀고 감사 때 증빙을 내려면 표시가 필요하다.

**Independent Test**: 정책을 둔 상태로 `deepagent doctor --json` → `관리자 정책` 행에 경로 · 지문 · 잠긴 값 수 · 무시된 사용자 값 목록. `deepagent ask` 한 번 → `logs/runs-날짜.jsonl` 새 줄에 `policy_sha` 칸.

**Acceptance Scenarios**:
1. **Given** 정책 있음, **When** `deepagent doctor`, **Then** "관리자 정책" 행이 경로 · sha256 앞 12자 · 잠긴 값 수와 무시된 사용자 값을 보인다.
2. **Given** 정책 파일을 일반 사용자가 고칠 수 있음(맥 · 리눅스: 소유자가 root 가 아니거나 그룹 · 기타 쓰기 권한), **When** doctor, **Then** "주의: 정책 파일을 일반 사용자가 고칠 수 있습니다(서명은 2단계)"가 나온다.
3. **Given** 정책 없음, **When** doctor, **Then** "관리자 정책  없음 (사용자 설정만 씀)" 한 줄.
4. **Given** 정책 있음, **When** `deepagent history --run <ID>`, **Then** 그 실행의 정책 지문이 보인다.

### Edge Cases
- 정책 파일이 비어 있거나 `version` 이 없음 · 모르는 값 → 실행 거부(US1-5와 같은 처리).
- `[fixed]` 에 이 판의 설정에 없는 키(오타)가 있음 → 실행 거부(관리자가 잠갔다고 믿는 값이 실제로는 안 잠기는 일을 막음).
- `[fixed]` 값의 타입이 기본 설정과 다름(`"false"` 문자열) → 실행 거부.
- `[fixed]` 가 `[tools].enabled` 자체를 고정 → 허용. 이후 allow/deny 를 다시 적용.
- 정책 경로가 읽기 권한 없음 → "있는데 못 읽음"은 실행 거부, "없음"과 구분.
- `--config` 로 다른 설정 파일을 줘도 정책 경로는 바뀌지 않는다.
- 평가 환경변수(`DEEPAGENT_EVAL_LLM_BASE_URL`)로 회사 밖 주소를 넣음 → 정책 `[eval] allow_external = false` 면 거부.
- 웹 화면(`deepagent web`) · 예약 실행(`schedule run`)도 같은 `load_config` 를 거치므로 같은 정책이 걸린다.
- 실행 중 정책 파일이 바뀜 → 1단계는 프로그램을 다시 켤 때 반영(실행 중 다시 읽지 않음).

## Requirements

### Functional Requirements
- **FR-001**: 정책 파일은 운영체제별 고정 경로 하나에서만 읽는다 — 맥 `/Library/Application Support/deepagent/policy.toml`, 리눅스 `/etc/deepagent/policy.toml`, 윈도우 `%ProgramData%\deepagent\policy.toml`.
- **FR-002**: 정책 경로는 사용자 설정 · 환경변수 · 명령 인자로 바꿀 수 없다(시험만 함수 인자로 바꿈).
- **FR-003**: 정책은 `config.toml` → `config.local.toml` → 평가 환경변수 다음, **맨 마지막**에 적용한다.
- **FR-004**: 정책 파일이 없으면 동작이 지금과 같다.
- **FR-005**: 정책 파일이 있는데 읽기 실패 · 문법 오류 · 모르는 `version` · 모르는 키 · 타입 불일치면 실행을 거부한다(fail closed).
- **FR-006**: `[fixed]` 의 "절.키" 값으로 실제 설정을 덮는다. 덮인 사용자 값은 잠금 보고에 남긴다.
- **FR-007**: `[tools] allow`(있으면 상한) · `deny` 로 `[tools].enabled` 를 거른다. 실행 중 도구를 켜는 길(`/connect mpower` 등)도 같은 규칙을 따른다.
- **FR-008**: `[read_roots] within` 이 있으면 `[tools.shell]` · `[tools.read]` 의 read_roots 중 상한 밖(실제 경로 기준) 폴더를 뺀다. `[output] within` 이 있으면 `[tools.create].output_dir` · `[schedule].output_dir` 이 상한 밖일 때 실행을 거부한다.
- **FR-009**: `[agent]` 의 `max_model_calls` · `max_tool_calls` · `time_budget_sec` 은 정책 값이 최댓값이다(작은 쪽을 씀).
- **FR-010**: 정책 `[eval] allow_external = false` 면 `eval --allow-external` 과 평가 환경변수의 회사 밖 주소를 거부한다.
- **FR-011**: doctor 에 "관리자 정책" 행(경로 · 지문 · 잠긴 값 수 · 무시된 사용자 값 · 파일 권한 주의)을 더한다.
- **FR-012**: `tools` 명령과 chat · web 시작 알림에 정책으로 빠진 도구를 "(정책으로 잠김)"으로 보인다.
- **FR-013**: DA-008 실행 기록에 `policy_sha`(정책 파일 sha256, 없으면 빈 값) 칸을 더한다.
- **FR-014**: 1단계는 정책 파일 서명 · 배포 · 원격 갱신을 하지 않는다(2단계).

### Key Entities
- **정책 파일(policy.toml)**: `version`, `[fixed]`(절.키 → 값), `[tools] allow · deny`, `[read_roots] within`, `[output] within`, `[agent]` 최댓값, `[eval] allow_external`.
- **잠금 보고(PolicyReport)**: 경로, sha256, 적용한 항목, 무시된 사용자 값 목록(키 · 사용자 값 · 정책 값), 빠진 도구 · 폴더, 파일 권한 주의.
- **실행 기록 칸 `policy_sha`**: DA-008 runs JSONL 의 새 칸.

## Success Criteria
- **SC-001**: 잠글 수 있는 키 전부(외부 전송 4 · 도구 2 · 폴더 2 · 호출 상한 3 · 평가 1)에 대해 사용자 값을 반대로 둔 시험에서 실제 값이 100% 정책 값이다.
- **SC-002**: 정책 파일이 없을 때 기존 시험 전부 통과, `load_config()` 결과가 지금과 같다(같은 설정으로 전후 비교).
- **SC-003**: 깨진 정책 6종(문법 · 빈 파일 · version · 모르는 키 · 타입 · 읽기 권한)에서 모두 실행 거부와 이유 문구.
- **SC-004**: 우회 시도 6가지(`config.local.toml`, `--config`, 평가 환경변수, `eval --allow-external`, `/connect mpower` 뒤 mpower_save, 심볼릭 링크 read_roots)가 맥 실기에서 모두 정책을 유지한다.
- **SC-005**: doctor 가 무시된 사용자 값을 빠짐없이 보이고, 정책 적용으로 늘어난 시작 시간은 20ms 이하.

## Assumptions
- 정책 파일은 관리자가 설치 패키지나 수작업으로 관리자 권한 경로에 둔다. 1단계는 파일 권한만 확인하고 서명은 하지 않는다.
- 사용자가 PC 관리자 권한을 가지면 정책 파일을 고칠 수 있다. 이것은 2단계(서명) · 배포 정책으로 다룬다.
- 잠글 키의 목록은 이 판의 `config/config.toml` 에 있는 키로 정한다(설정 스키마 파일은 따로 만들지 않음).
- 문서중앙화 커넥터(mpower-connector, 별도 저장소)의 설정은 이 정책이 다루지 않는다.

## 정한 것 (2026-12-23, 추천안대로)
1. `[fixed]` 에 모르는 키(오타)가 있으면 **실행 거부**. `[tools] deny` 의 모르는 도구 이름도 같다(`allow` 의 오타는 더 좁아질 뿐이라 주의만).
2. 읽기 폴더가 상한 밖이면 **그 폴더만 빼고 알림**.
3. 윈도우는 1단계에서 **경로 읽기만** 하고 파일 권한(ACL)은 보지 않는다.

## 구현하며 바꾼 것 (2026-12-23)
- **적용 위치(FR-003)**: 환경변수까지 겹친 뒤, 필수 키 · DB 이름 검사와 경로 바꾸기 **앞**이다. 정책이 고정한 값도 같은 검사를 받게 하려는 것이다.
- **명령 인자**: `--db` · `--groups` · 웹 `--port` · eval `--model` · `--base-url` 은 설정을 읽은 뒤에 덮으므로, 그 키가 고정돼 있으면 거부한다.
- **읽을 폴더가 하나도 안 남은 도구(US2-3)**: 빈 목록이면 프로그램 전체가 멈추므로, 그 도구만 끄고 알린다.
- **예약 결과 폴더(FR-008)**: 설정을 읽을 때가 아니라 `schedule add` · `schedule run` 때 거부한다. 읽을 때 막으면 예약을 안 쓰는 사용자의 모든 명령이 멈춘다.
- **`policy_sha`(FR-013)**: 정책이 없으면 빈 값이 아니라 칸 자체를 만들지 않는다(기록 판 1 유지, `schedule_id` 와 같은 규칙).
- **도구 이름 우회(FR-007)**: 금지한 블록을 다른 이름으로 등록해도 블록 클래스를 보고 막는다. `mpower` 를 금지하면 `/mpower index` 도 막는다.
- **시작 알림(FR-012)**: chat · web 모두 터미널에 나온다. 웹 화면 안에는 보이지 않는다.
- **알려진 한계**: `mpower.allow_external_llm = false` 는 문서중앙화 연결만 막는다. 색인한 문서의 글까지 밖으로 못 나가게 하려면 `llm.base_url` · `embed.url` · `rerank.url` 도 고정해야 한다. `[read_roots]` 는 색인 명령에 걸리지 않는다.
