# Feature Specification: 도구별 인자 제약 정책 (저장 도구의 확장자 · 글자 수 · 폴더 잠금)

- **Feature ID**: DA-034 · **폴더**: `deepagent/specs/DA-034-tool-arg-policy/`
- **작성일**: 2026-12-29 · **상태**: 1단계 구현 · 측정 끝(2026-12-29). 정책 파일이 없으면 바뀌는 것 없음. 실제 관리자 자리 확인 남음. 평가 보고서(공개하지 않음)
- **기준 커밋**: deepagent `3d25cb4` (2026-12-29 확인)
- **백로그 ID**: DP-029
- **앞 단계**: [DA-014](../DA-014-policy-lock/spec.md)(관리자 잠금 정책 `policy.toml`) · [DA-023](../DA-023-write-arg-provenance/spec.md)(쓰기 인자 출처 표시) · [DA-008](../DA-008-run-history/spec.md)(실행 기록) · [DA-009](../DA-009-hwpx-create/spec.md)(hwpx · docx · xlsx 저장) · **함께 볼 문서**: [plan.md](plan.md) · [tasks.md](tasks.md)
- **입력(백로그 원문 요약)**: 지금은 쓰기 도구를 매번 승인받고, 관리자 정책(DA-014)은 블록 켜기 · 읽기 폴더 · 저장 폴더 · 호출 상한까지만 잠근다. 도구마다 승인 방식(항상 묻기/조건부)과 인자 제약(확장자 · 저장 폴더 접두 · 문서중앙화 대상 폴더 · 최대 글자 수)을 정책으로 정해, 제약을 벗어난 호출은 승인 카드를 띄우기 전에 거부한다.
- **검토 반영(2026-12-29)**: 1단계부터 개발.
  - 1단계는 **인자 제약만** 다룬다. 대상은 저장 도구 `create_document` · `mpower_save` · `save_extracted`. 승인 방식 `mode = "when"`(조건 안이면 간소 승인)은 2단계.
  - 저장 폴더 상한은 이미 있는 `[output].within`(DA-014)을 그대로 쓴다. 이 스펙은 새로 만들지 않는다.
  - 확인한 사실(`3d25cb4`):
    - `packages/da_app/da_app/policy.py` 의 `SECTION_KEYS` 는 `tools`(allow · deny) · `read_roots` · `output` · `agent` · `eval` 뿐이고, 도구별 인자 제약을 둘 절이 없다.
    - `[fixed]` 로 `tools.create.extensions` 를 고정하면 `create_document` 의 확장자는 지금도 잠글 수 있다. 하지만 `mpower_save` 는 확장자 목록 없이 `.docx` · `.hwpx` · `.xlsx` · `.md` · `.txt` 를 받고(`da_tool_mpower/save_block.py`), 글자 수 상한은 어떤 저장 도구에도 없다.
    - `mpower_save` 의 폴더 인자는 폴더 ID가 아니라 `'내 폴더/보고서'` 같은 **경로 글**이다. 그래서 백로그의 "문서중앙화 대상 폴더 ID" 는 1단계에서 "문서중앙화 폴더 접두" 로 바꾼다.
    - 승인은 `da_agent/agent.py` 가 `side_effect != "read"` 인 도구 모두를 `interrupt_on` 에 넣고, `_make_approval_check` 의 `needs_approval` 이 블록의 `approval_reason` 으로 묻는다. `mpower_save` 는 터미널에서 묻지 않고 커넥터의 브라우저 확인 화면이 묻는다.
    - `da_agent/guard.py` 의 `awrap_tool_call` 은 레시피 밖 도구를 `reason="not_in_recipe"` 로 거부하고 기록한다. 정책 제약을 보는 단계는 없다.

> 이 문서의 화면 예시는 **구현 전에 쓴 예시**다.

## 1. 한눈에 보기

```
(관리자) /Library/Application Support/deepagent/policy.toml
  [approval.create_document]
  extensions = [".hwpx", ".docx", ".xlsx"]
  max_chars = 20000

  [approval.mpower_save]
  extensions = [".hwpx", ".docx"]
  max_chars = 20000
  folder_prefix = ["내 폴더/보고서"]

(사용자) deepagent chat
  > 회의록을 회의록.exe 로 저장해
  [정책] create_document 거부 — 저장 확장자는 .hwpx · .docx · .xlsx 만 허용 (관리자 정책)
  → 승인 카드는 뜨지 않음. 실행 기록에 reason=policy_constraint
```

## User Scenarios & Testing

### User Story 1 — 저장 도구의 확장자 · 글자 수를 관리자가 잠근다 (Priority: P1) 🎯 MVP

보안 담당이 정책 파일에 "저장은 hwpx · docx · xlsx 만, 2만 자까지" 를 적으면, 이 범위를 벗어난 저장 호출은 승인 카드가 뜨기 전에 거부되고 사유가 화면과 실행 기록에 남는다.

**Why this priority**: 승인 카드는 사용자가 무심코 누를 수 있다. 정책으로 잠가야 보안 심사 · 국방 RFP 에서 "어떤 값으로만 저장할 수 있나" 를 증명할 수 있다. 가장 작은 범위로 바로 효과가 난다.

**Independent Test**: 임시 정책 파일(`load_config(policy_path=…)`)에 `[approval.create_document]` 를 두고, 가짜 모델이 `create_document(file_name="회의록.exe")` 와 2만 1자 글을 부르게 해 거부 · 기록을 확인한다. 승인 함수(approver)가 한 번도 불리지 않아야 한다.

**Acceptance Scenarios**:

1. **Given** 정책 `extensions = [".hwpx", ".docx", ".xlsx"]`, **When** 사용자가 "회의록을 exe 파일로 저장해" 라고 하고 모델이 `create_document(file_name="회의록.exe")` 를 부르면, **Then** 승인 카드 없이 "정책: 저장 확장자는 .hwpx · .docx · .xlsx 만 허용" 으로 거부되고, 실행 기록 줄에 `ok=false` · `reason="policy_constraint"` · 어긴 제약 이름(`extensions`)이 남는다.
   - 지금은: 같은 요청 → `[tools.create].extensions` 에 없는 형식이면 도구 오류, 있는 형식이면 승인 카드가 뜨고 사용자가 허락하면 그대로 저장됨. 글자 수는 상한이 없음.
2. **Given** 정책 `max_chars = 20000`, **When** 모델이 25,000자 글로 `create_document(file_name="보고서.hwpx")` 를 부르면, **Then** 승인 카드 없이 "정책: 저장할 글은 20,000자까지 (지금 25,000자)" 로 거부된다.
3. **Given** 같은 정책, **When** 19,000자 글로 `보고서.hwpx` 저장을 부르면, **Then** 지금처럼 승인 카드가 뜨고(DA-015 등급 · DA-023 출처 표시 그대로) 허락하면 저장된다.
4. **Given** 정책에 `[approval.*]` 절이 없음, **When** 아무 저장을 부르면, **Then** 지금과 똑같이 동작한다(회귀 없음).

---

### User Story 2 — 문서중앙화 저장의 폴더 · 확장자 · 글자 수를 잠근다 (Priority: P2)

관리자가 `mpower_save` 를 켜 두되 "내 폴더/보고서 아래에만, hwpx · docx 로만" 저장하게 잠근다. 어긋나면 커넥터의 브라우저 확인 화면이 뜨기 전에 거부된다.

**Why this priority**: 문서중앙화 저장은 회사 저장소에 남는 외부 쓰기라 위험이 더 크지만, 기본은 꺼져 있고(`[tools].enabled` 에 없음) 쓰는 곳이 적다. US1 의 검사 틀을 그대로 쓴다.

**Independent Test**: `tests/fake_connector.py` 로 커넥터를 흉내 내고, `mpower_save(folder="공유 폴더/인사")` 를 부르면 커넥터에 저장 요청(`save_start`)이 가지 않는지 확인한다.

**Acceptance Scenarios**:

1. **Given** 정책 `[approval.mpower_save] folder_prefix = ["내 폴더/보고서"]`, **When** 모델이 `mpower_save(file_name="인사평가.docx", folder="공유 폴더/인사")` 를 부르면, **Then** 커넥터 확인 화면이 뜨지 않고 "정책: 문서중앙화 저장 폴더는 '내 폴더/보고서' 아래만" 으로 거부되며 기록에 `reason="policy_constraint"` 가 남는다.
2. **Given** 같은 정책, **When** `folder="내 폴더/보고서/2027"` 이면, **Then** 지금처럼 커넥터 확인 화면으로 간다.
3. **Given** `folder="내 폴더/보고서/../인사"` 처럼 위로 올라가는 글, **When** 부르면, **Then** 접두가 맞아 보여도 거부한다.
4. **Given** 확장자를 뺀 `file_name="출장비"`, **When** 부르면, **Then** 도구가 붙이는 기본 확장자(`.docx`)로 판정한다.

---

### User Story 3 — 정책이 무엇을 잠갔는지 doctor · tools 로 본다 (Priority: P3)

사용자와 관리자가 `deepagent doctor` · `deepagent tools` 에서 도구마다 걸린 인자 제약을 보고, 잘못 적은 정책은 실행 전에 거부된다.

**Why this priority**: 잠근 줄 아는데 안 잠긴 일을 막는다(DA-014 원칙). 하지만 US1 · US2 가 동작해야 의미가 있다.

**Independent Test**: 정책 파일에 모르는 도구 이름 · 모르는 키 · 틀린 모양을 넣고 `load_config` 가 `ConfigError` 를 내는지, 맞는 정책이면 `tools` 출력에 "제약: 확장자 .hwpx · .docx, 2만 자 (관리자 정책으로 잠김)" 이 보이는지 확인한다.

**Acceptance Scenarios**:

1. **Given** `[approval.create_doc]`(오타), **When** deepagent 를 시작하면, **Then** "정책 파일 거부: [approval] 에 모르는 도구 이름 'create_doc'" 으로 실행하지 않는다.
2. **Given** `[approval.create_document] mode = "when"`, **When** 시작하면, **Then** 1단계에서는 "mode 는 아직 'always' 만 됨" 으로 거부한다.
3. **Given** 맞는 정책, **When** `deepagent tools` 를 실행하면, **Then** 해당 도구 줄에 제약 요약과 잠김 표시가 보인다.
4. **Given** `[approval.search_docs]`(읽기 도구), **When** 시작하면, **Then** "읽기 도구에는 제약을 둘 수 없음" 으로 거부한다(1단계는 쓰기 · 외부 도구만).

---

### Edge Cases

- 확장자 대소문자 · 앞뒤 공백(`" 보고서.HWPX "`)은 도구가 하는 것과 같은 정규화 뒤에 비교한다.
- 양식 채우기(DA-009 US4)는 같은 도구 이름 `create_document` 에 `template` 인자를 붙여 부르므로 같은 제약을 따른다. 양식은 늘 `.hwpx` 라 `extensions` 에 `.hwpx` 가 없으면 양식 저장도 거부된다.
- 글자 수는 저장할 Markdown 글 기준(`content.strip()` 의 글자 수)이다. 파일 바이트 크기가 아니다.
- 근거 번호(`[m_…]`)를 빼고 저장하는 `mpower_save` 는 뺀 뒤 글자 수로 판정한다.
- 레시피 실행(DA-013)과 예약 실행(DA-011)에도 같은 제약이 걸린다. 예약 실행은 원래 쓰기 도구가 없으므로 변화 없음.
- 같은 질문 안에서 거부된 호출을 모델이 바꿔 다시 부를 수 있다. 다시 부른 호출도 처음부터 다시 검사한다(호출 상한 `max_tool_calls` 에 센다).
- 정책 파일이 없으면 이 기능은 아무것도 하지 않는다. 사용자 `config.toml` 로는 제약을 걸거나 풀 수 없다(관리자 전용).
- 거부 사유 글에 문서 글 내용은 넣지 않는다(파일 이름 · 확장자 · 글자 수 · 폴더만).

## Requirements

### Functional Requirements

- **FR-001**: 시스템은 정책 파일(`policy.toml`)에 `[approval.<도구 이름>]` 절을 받아야 한다. 1단계 키는 `mode`("always" 만), `extensions`(목록), `max_chars`(양의 정수), `folder_prefix`(목록, `mpower_save` 만)이다.
- **FR-002**: 시스템은 모르는 도구 이름, 모르는 키, 틀린 값 모양, 읽기 도구에 대한 절, "always" 가 아닌 `mode` 를 만나면 실행을 거부해야 한다(DA-014 와 같은 `ConfigError`).
- **FR-003**: 시스템은 쓰기 · 외부 도구 호출이 제약을 어기면 승인을 묻기 전에(터미널 · 웹 승인 카드, 커넥터 확인 화면 모두) 도구를 실행하지 않고 거부해야 한다.
- **FR-004**: 거부할 때 시스템은 모델에게 "정책으로 거부됨, 같은 값으로 다시 시도하지 말 것" 과 어긴 제약을 돌려주고, 진행 알림에 `[정책]` 줄을 보여야 한다.
- **FR-005**: 시스템은 거부한 호출을 실행 기록(DA-008)에 `ok=false`, `reason="policy_constraint"`, 어긴 제약 이름 목록과 함께 남겨야 한다. 인자 값은 `[trace].save_text` 규칙을 그대로 따른다.
- **FR-006**: `extensions` 판정은 도구가 실제로 저장할 이름(확장자를 빼면 붙는 기본값 포함)으로 해야 한다.
- **FR-007**: `folder_prefix` 판정은 `/` 로 나눈 경로 조각 단위로 하고, `..` · 빈 조각 · 앞뒤 공백이 든 폴더는 거부해야 한다.
- **FR-008**: 제약을 지킨 호출은 지금의 승인 흐름(DA-015 등급 표시, DA-023 출처 경고 포함)을 그대로 거쳐야 한다.
- **FR-009**: `deepagent doctor` · `deepagent tools` 는 도구별 제약 요약과 "(관리자 정책으로 잠김)" 을 보여야 한다.
- **FR-010**: `history` 는 `policy_constraint` 로 거부된 호출을 "정책으로 거부" 로 보여야 한다.
- **FR-011**: 정책 파일에 `[approval]` 이 없으면 동작이 지금과 같아야 한다.

### Key Entities

- **ArgConstraint**: 도구 이름, mode, extensions, max_chars, folder_prefix. 정책 파일에서 읽어 잠금 보고(PolicyReport)에 담는다.
- **ConstraintVerdict**: 허용 여부, 어긴 제약 이름 목록(`["extensions", "max_chars"]`), 사람에게 보일 사유 글.
- **ToolCallRecord(기존)**: `reason="policy_constraint"` 와 새 칸 `violations`(어긴 제약 이름 목록, 없으면 기록에 칸 없음).

## Success Criteria

- **SC-001**: 제약을 어기는 저장 호출 시험 20건(확장자 · 글자 수 · 폴더 · 경로 꼼수 섞음)에서 20/20 이 승인 함수 호출 없이 거부되고, 커넥터에 저장 요청이 0건 간다.
- **SC-002**: 제약을 지키는 저장 호출 10건은 10/10 이 지금과 같은 승인 흐름으로 간다(오탐 0).
- **SC-003**: 잘못 적은 정책 파일 시험 8종(모르는 도구 · 키 · 모양 · 읽기 도구 · mode)에서 8/8 이 시작 전에 거부된다.
- **SC-004**: 기존 시험(`tests/test_policy.py` · `test_agent.py` · `test_provenance.py` · `test_history.py`)이 모두 그대로 통과한다.
- **SC-005**: 거부 판정에 걸리는 시간은 호출당 1ms 이하(모델 호출 없음).

## Assumptions

- 관리자는 이미 DA-014 정책 파일을 배포하고 있다. 새 절은 같은 파일에 더한다.
- 1단계 대상은 쓰기 · 외부 도구 3개(`create_document`, `mpower_save`, `save_extracted`)다. 셸(`bash`)은 읽기 전용이라 대상이 아니다.
- 저장 폴더 상한은 `[output].within`(DA-014)이 이미 다룬다.
- [NEEDS CLARIFICATION: 문서중앙화 저장 폴더를 경로 글(`내 폴더/보고서`) 접두로 제한하는 것으로 충분한가, 아니면 커넥터가 폴더 ID를 돌려주게 고쳐 ID로 잠가야 하는가? (커넥터 MC-001 응답 모양 확인 필요)]
- [NEEDS CLARIFICATION: 현장에서 원하는 글자 수 상한의 기준값(예: 2만 자)과, 상한을 넘을 때 "거부" 대신 "나눠 저장하라고 안내" 가 필요한가?]
