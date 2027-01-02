# Feature Specification: 저장 전 보안 등급 검사 (moai_decide 연계)

- **Feature ID**: DA-015 · **폴더**: `deepagent/specs/DA-015-save-grade-check/`
- **작성일**: 2026-12-23 · **상태**: 1단계 구현 끝 (2026-12-23, US1 ~ US3). SC-001 · 003 ~ 006 충족, **SC-002 는 1,500자 충족 · 6,000자 2.24초로 미달** — 평가 보고서(공개하지 않음). 남은 것: 실제 문서중앙화 저장 · 윈도우 확인
- **기준 커밋**: deepagent `9b6796d` (맥북 로컬, 커밋 안 된 DA-012 작업 있음) · moai_decide `c66c19b` (cli_decide)
- **백로그 ID**: DP-013
- **앞 단계**: [DA-004](../DA-004-document-tools/spec.md)(create_document) · DA-005(공개하지 않음)(mpower_save) · [DA-008](../DA-008-run-history/spec.md)(실행 기록) · [DA-010](../DA-010-local-web-chat/spec.md)(웹 승인 버튼) · **함께 볼 문서**: [plan.md](plan.md) · [tasks.md](tasks.md)
- **짝 기능**: moai_decide 백로그 MD-029(에이전트 런타임 등급 가드 — MCP 서버). 이 스펙은 moai_decide 의 HTTP API 를 직접 부르고, MD-029 가 생기면 같은 판정을 MCP 로도 부를 수 있다(2단계 검토).
- **입력(백로그 원문 요약)**: `create_document` · `mpower_save` 가 실행되기 직전에 저장할 본문을 C/S/O 등급 분류기로 판정해 승인 창에 예상 등급을 보여 주고, 저장 위치 등급보다 높으면 정책에 따라 경고하거나 거부한다. 사람이 승인하기 전에 기계 검토를 한 번 거치는 구조. 근거: Codex CLI `approvals_reviewer=auto_review`(별도 검토 에이전트가 승인 요청 선판정), goose PreToolUse 거부 훅, OpenAI Sandbox Agents "산출물 반출 전 검토", 사내 moai_decide · Mpowerclassify. 구현 방안(원안): `guard.py` 에서 새 블록 `packages/da_tool_classify`(moai_decide 규칙 엔진 + bge-m3-ko 벡터 유사도)로 판정, 승인 프롬프트 · 웹 승인 버튼 · DA-008 기록에 등급, `[guard.classify] enabled · on_higher=warn|deny · rules_path`. 6MD. 선행: moai_decide 분류 규칙 · 모델 패키지화, 문서중앙화 폴더 등급 정보, DP-011 정책 파일과 연계.
- **검토 반영(2026-12-23)**: 조건부 권장, 6MD → **1단계 3MD**.
  - moai_decide 의 규칙 · 모델을 deepagent 안에 넣지 않는다. moai_decide 에 이미 있는 `POST /classify/text`(MD-014, `X-API-Key`, 원문 상한 `MAX_INPUT_CHARS` 20,000자, 동시 1건 p95 0.41초 · 동시 4건 p95 1.31초 — moai_decide `doc/텍스트판정API_평가보고서_20261217.md`)를 **HTTP 로 부르는 얇은 어댑터**만 만든다. 규칙 · 모델 패키지화 선행 조건이 없어진다.
  - 이 API 는 한 번에 앞 1,500자만 LLM 에 넣는다(`judged_chars`, `truncated`). 그래서 긴 본문은 deepagent 가 **1,500자 이하 조각으로 나눠 앞에서부터 최대 N조각만** 보내고 가장 높은 등급을 쓴다. 검사하지 못한 뒤쪽이 있으면 카드에 그렇게 적는다.
  - 승인은 이미 `DocAgent._decide` 한 곳에서 묻는다(`approver(name, args, reason)`) → 판정은 여기서 승인을 묻기 직전에 한 번 한다. `RunGuard.awrap_tool_call` 은 허락된 호출이 실제로 돌 때 기록만 하므로 건드리지 않는다.
  - 서버가 꺼져 있거나 늦으면 "등급 확인 못 함"으로 표시하고 **승인 흐름은 그대로** 간다(판정은 도우미일 뿐 막는 장치가 아님).
  - 문서중앙화 폴더 등급 정보가 아직 없으므로 "저장 위치보다 높으면 거부"(`on_higher=deny`)는 **2단계**. 1단계는 C 판정일 때 경고 문구와 기본 답 '아니요'만.

> 이 문서의 화면 예시는 모두 **구현 전에 쓴 예시**이며 실제 결과가 아니다.

## 1. 한눈에 보기

```
> 출장 결과 보고서를 문서중앙화 내 폴더에 저장해줘

[승인 필요] mpower_save — 문서중앙화에 새 문서를 저장합니다
  file_name: 출장 결과 보고서.hwpx · folder: 내 폴더
  content (2,140자)
  예상 등급: S (확률 0.82) — 근거: 협력사 단가 · 계약 조건   [moai_decide, 2조각 모두 검사, 0.8초]
  실행할까요? [y/N]
```

moai_decide 서버가 꺼져 있으면:

```
  예상 등급: 확인 못 함 (moai_decide 서버에 연결할 수 없음) — 저장은 평소처럼 직접 판단해 주세요
  실행할까요? [y/N]
```

## User Scenarios & Testing

### User Story 1 — 저장 승인 카드에 예상 등급이 보인다 (Priority: P1)
사용자가 문서를 만들어 저장하라고 하면, 승인 카드(터미널)에 파일명 · 위치와 함께 moai_decide 가 판정한 예상 등급(C/S/O) · 확률 · 근거 낱말이 보인다. 사용자는 그것을 보고 허락하거나 거절한다.

**Why this priority**: 기밀 내용이 낮은 등급 파일 · 폴더로 저장되는 사고를 사람이 승인 직전에 알아채게 하는 것이 이 기능의 전부다.

**Independent Test**: 가짜 moai_decide 서버(고정 응답)와 가짜 모델로 "안내문을 저장해줘"를 실행 → 승인 함수가 받은 정보에 `grade=S`, `confidence`, `keywords` 가 있고, 터미널 출력에 "예상 등급: S" 줄이 있다.

**Acceptance Scenarios**:
1. **Given** `[guard.classify].enabled = true` 이고 moai_decide 서버가 정상, **When** `create_document` 승인을 물을 때, **Then** 카드에 "예상 등급: <C|S|O> (확률 …) — 근거: …" 한 줄이 파일 정보 아래에 보인다.
2. **Given** 같은 조건, **When** `mpower_save` 승인을 물을 때, **Then** 같은 줄이 보인다(.hwpx · .xlsx · .docx 모두 Markdown 본문 기준으로 검사).
3. **Given** moai_decide 서버가 꺼져 있음, **When** 승인을 물을 때, **Then** 전체 시간 상한(`total_timeout_sec`, 기본 8초) 안에 "예상 등급: 확인 못 함 (이유)"이 보이고 승인 질문은 평소처럼 나온다.
4. **Given** `enabled = false`(기본), **When** 승인을 물을 때, **Then** 지금과 똑같다(등급 줄 없음, 서버 호출 없음).

### User Story 2 — 웹 승인 버튼과 실행 기록에도 같은 등급 (Priority: P2)
웹 화면(DA-010)의 승인 카드에도 같은 등급 배지가 보이고, 실행 기록(DA-008 `runs-날짜.jsonl`)의 그 도구 호출에 등급이 남아 `deepagent history` 로 다시 볼 수 있다.

**Why this priority**: 비개발자는 웹 화면으로 쓰고, 보안 감사는 "승인 전에 기계 검토를 거쳤다"는 기록을 요구한다.

**Independent Test**: 웹 시험 클라이언트로 저장 승인 이벤트를 받아 `grade` 칸 확인, 승인 · 거절 뒤 기록 파일의 tool_calls 에 `grade` 가 있고 `[trace].save_text=false` 에서 본문 · 근거 낱말이 없는지 확인.

**Acceptance Scenarios**:
1. **Given** 웹 화면에서 저장을 요청, **When** 승인 카드가 뜰 때, **Then** 카드 제목 옆에 등급 배지(C 빨강 · S 주황 · O 회색 · 확인 못 함 점선)가 보인다.
2. **Given** 사용자가 허락 또는 거절, **When** 기록을 볼 때, **Then** `deepagent history --run <ID>` 의 그 호출 줄에 `등급 S` 가 보인다(거절한 호출도).
3. **Given** `save_text = false`, **When** 기록 파일을 열면, **Then** 등급 · 확률 · 검사 글자 수만 있고 본문 · 근거 낱말은 없다.

### User Story 3 — 기밀(C)로 보이면 한 번 더 경고 (Priority: P3)
판정이 C(또는 설정한 경고 등급)이면 카드에 경고 문구가 붙고, 웹 화면에서는 '허락' 버튼이 강조되지 않는다. 1단계는 경고만 하고 막지는 않는다.

**Why this priority**: 등급 표시만으로는 바쁜 사용자가 지나칠 수 있다. 다만 판정이 틀릴 수 있고 폴더 등급을 아직 모르므로 거부는 2단계로 미룬다.

**Independent Test**: 가짜 서버가 C 를 돌려줄 때 카드에 경고 문구가 있고, 허락하면 저장된다(막지 않음).

**Acceptance Scenarios**:
1. **Given** 판정 C, `warn_grades = ["C"]`, **When** 승인을 물을 때, **Then** "기밀(C)로 보입니다. 저장 위치가 맞는지 확인하세요." 경고가 등급 줄 아래에 보인다.
2. **Given** 판정 S, **When** 승인을 물을 때, **Then** 경고 문구는 없다.
3. **Given** `on_higher = "deny"` 로 설정, **When** 설정을 읽을 때, **Then** doctor 가 "1단계에서는 warn 만 지원" 을 알리고 warn 으로 동작한다.

### Edge Cases
- 본문이 비었거나 공백뿐: 서버를 부르지 않고 등급 줄을 "검사할 글 없음"으로.
- 본문이 `chunk_chars × max_chunks` 보다 김: 앞에서부터 `max_chunks` 조각만 보내고 "앞 6,000자만 검사(전체 18,400자)"처럼 적는다. 조각 하나라도 C 면 C.
- 본문이 20,000자를 넘음: 조각으로 나눠 보내므로 `TEXT_TOO_LONG` 은 나지 않는다.
- 서버가 `BUSY`(503) · `MODEL_TIMEOUT` · 401(API 키 틀림): `BUSY` · `MODEL_TIMEOUT`이면 글 하나에 한 번만 더 묻고(2027-01-01 — 쉬던 모델의 첫 답이 3.3초로 서버 제한 3초를 넘었고, 깨어난 뒤에는 0.5초였음), 그래도 안 되거나 다른 오류면 "확인 못 함(서버 바쁨 · 키 틀림 …)". 이미 받은 조각 결과가 있으면 "일부만 검사"로 그 결과를 보인다.
- 서버 주소가 사내 주소가 아님: 본문이 회사 밖으로 나가면 안 되므로 기능을 켜지 않고 doctor 가 오류로 알린다.
- 같은 본문을 다시 저장(거절 뒤 재시도): moai_decide 캐시가 받아 0ms 에 가깝다. deepagent 는 따로 캐시하지 않는다.
- 하위 에이전트 · 예약 실행(DA-011): 쓰기 도구가 없거나 approver 가 없어 승인을 묻지 않으므로 검사도 하지 않는다.
- 웹 승인 대기 시간(300초)과 겹침: 검사는 카드를 띄우기 전에 끝나며(조각 수와 상관없이 전체 상한 `total_timeout_sec`) 승인 대기 시간에 넣지 않는다.
- `mpower_save` 는 브라우저에서 한 번 더 허락을 받는다(DA-005): 등급은 deepagent 카드에만 보이고 브라우저 확인 화면에는 1단계에서 넣지 않는다.

## Requirements

### Functional Requirements
- **FR-001**: `[guard.classify].enabled = true` 일 때, 승인이 필요한 도구 중 본문 인자를 밝힌 도구(`ToolSpec.review_arg`, 1단계: `create_document` · `mpower_save` 의 `content`)는 승인을 묻기 직전에 본문을 moai_decide `POST /classify/text` 로 판정해야 한다.
- **FR-002**: 판정 결과(등급 C/S/O, 확률, 근거 낱말 최대 5개, 검사한 글자 수 / 전체 글자 수, 걸린 시간)를 터미널 승인 카드와 웹 승인 카드에 보여야 한다.
- **FR-003**: 본문은 `chunk_chars`(기본 1,500) 이하 조각으로 문단 경계에서 나누어 앞에서부터 `max_chunks`(기본 4)까지 차례로 보내고, 가장 높은 등급(C > S > O)을 결과로 삼아야 한다. 검사하지 못한 뒤쪽이 있으면 그 사실을 카드에 적어야 한다.
- **FR-004**: 서버 연결 실패 · 시간 초과(`total_timeout_sec`, 기본 8초) · 오류 응답이면 "확인 못 함"과 짧은 이유를 보이고, 승인 질문은 평소대로 진행해야 한다. 이 기능 때문에 저장이 막히거나 실행이 오류로 끝나면 안 된다.
- **FR-005**: 판정 등급이 `warn_grades`(기본 `["C"]`)에 들면 경고 문구를 붙여야 한다. 1단계는 거부하지 않는다(`on_higher = "warn"` 만).
  (2027-01-01 더함: 그림 만들기만 공개(O) 등급이면 승인을 묻지 않게 켤 수 있다. [DA-045](../DA-045-image-recipe/spec.md) FR-021)
- **FR-006**: 실행 기록의 그 도구 호출(허락 · 거절 모두)에 `grade`(C/S/O/unknown/skipped) · `grade_confidence` · `grade_checked_chars` 를 남겨야 하고, `deepagent history` 에 보여야 한다. 본문과 근거 낱말은 `[trace].save_text = true` 일 때만 남긴다.
- **FR-007**: moai_decide 주소는 `config.local.toml` 에, API 키는 `env:` 로만 둔다. 사내 주소가 아니면 기능을 켜지 않아야 한다.
- **FR-008**: `enabled = false`(기본)이면 지금 동작과 기록 형식이 바뀌지 않아야 한다(기록에는 `grade` 칸을 쓰지 않음).
- **FR-009**: `deepagent doctor` 가 `[guard.classify]` 상태(꺼짐 · 서버 응답 · 키 · 사내 주소 여부)를 한 줄로 보여야 한다.

### Key Entities
- **GradeNote**: 한 번의 저장 전 검사 결과 — `grade`(C/S/O/unknown/skipped), `confidence`, `probs`, `keywords`, `checked_chars`, `total_chars`, `chunks_sent`, `elapsed_ms`, `reason`(확인 못 한 이유), `policy_version`.
- **GradeChecker(포트)**: 본문 → GradeNote. 실제 구현은 moai_decide HTTP 어댑터, 시험은 가짜.
- **ToolSpec.review_arg**: 블록이 "검사할 본문 인자 이름"을 밝히는 칸. da_agent 는 블록 이름을 모른 채 이 칸만 본다.
- **ToolCallRecord.grade**: 실행 기록 칸(DA-008 스키마 판 1 유지 — 칸 추가만).

## Success Criteria
- **SC-001**: 기능을 켜고 서버가 정상일 때, 저장 승인 20회(create_document 10 · mpower_save 10, .md · .docx · .hwpx · .xlsx 섞음) 모두 카드에 등급이 보인다(20/20).
- **SC-002**: 등급 검사로 늘어난 승인 카드 표시 시간이 6,000자 이하 본문에서 p95 2초 이하, 1,500자 이하에서 p95 1초 이하(동시 1건, 캐시 미적중, 실서버).
- **SC-003**: 서버를 끈 상태 · 잘못된 키 · 느린 서버(5초 지연 가짜) 각 5회에서 카드가 `total_timeout_sec + 0.5초` 안에 "확인 못 함"으로 뜨고, 승인 · 저장 흐름이 끝까지 간다(15/15, 오류 종료 0).
- **SC-004**: `save_text = false` 로 30회 실행한 기록 파일에 본문 · 근거 낱말이 0건(본문에 넣은 표식 문자열 grep 0), `grade` 칸은 승인을 물은 호출 수와 같다.
- **SC-005**: `enabled = false` 에서 기존 시험이 모두 통과하고, 기록 줄 형식이 바뀌지 않는다(회귀 0).
- **SC-006**: 표본 본문 21건(C · S · O 각 7, moai_decide 평가셋 `short_text_eval.jsonl` 에서 고름)에서 카드 등급이 moai_decide 를 직접 부른 결과와 21/21 같다(연결 정확성 확인 — 분류 정확도 자체는 moai_decide 보고서 몫).

## Assumptions
- moai_decide 서버(MD-014 `/classify/text` 포함)가 사내망에 떠 있고, deepagent PC 에서 닿는다. 주소 · 키는 고객이 정한다.
- moai_decide 는 기본 설정에서 원문을 저장하지 않는다(`TEXT_API.SAVE_RESULTS` 기본 false). 본문을 사내 moai_decide 서버로 보내는 것은 "외부 LLM 전송 금지" 원칙 안으로 본다(사내 주소 검사 FR-007).
- 등급은 정보공개법 C/S/O 기준이다(영업비밀 등급 MD-028 은 범위 밖).
- 판정이 틀릴 수 있으므로 1단계는 사람이 최종 판단한다(경고만).

## 범위 밖 (2단계 이후)
- 저장 위치(문서중앙화 폴더)의 등급과 비교해 거부(`on_higher = "deny"`) — mpower-connector 약속에 폴더 등급 조회가 생긴 뒤.
- DP-011 정책 파일로 `enabled` · `warn_grades` · `on_higher` 를 잠그기.
- moai_decide MD-029 MCP 서버로 부르기, 서버 쪽 긴 문서 구간 판정(MD-026)을 텍스트 경로에서 쓰기.
- 문서중앙화 브라우저 확인 화면에 등급 넣기.

## [NEEDS CLARIFICATION]
> 2026-12-23 구현: 사용자 답이 없어 스펙의 기본값으로 만들었다 — 1번 앞 4조각, 2번 경고만(터미널은 원래 Enter 가 아니요), 3번은 설정 주소만 다르므로 코드와 무관. 바꾸려면 `max_chunks` 등 설정으로.

1. 긴 본문 기본 검사 범위: 앞 4조각(약 6,000자, p95 2초 안팎)으로 할지, 20,000자까지 전부(최대 14조각, 최악 6초 안팎) 검사할지?
2. C 판정일 때 1단계에서 경고만 할지, 터미널에서 "정말 저장할까요?"를 한 번 더 묻게 할지?
3. moai_decide 서버를 PC마다 따로 두는지, 사내 공용 서버 하나를 모든 deepagent 가 부르는지(동시 4건부터 p95 1.31초 · 초당 약 4건 처리 한계)?
