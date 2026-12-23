# Feature Specification: 도구 호출 평가 · 모델 비교 명령 (deepagent eval)

- **Feature ID**: DA-012 · **폴더**: `deepagent/specs/DA-012-eval-command/`
- **작성일**: 2026-12-22 · **상태**: 구현 끝 (2026-12-22, US1 ~ US3). SC-001 · 003 · 004 · 005 충족, SC-002 일부 충족(`first_action` 이 다시 잴 때 흔들림) — 평가 보고서(공개하지 않음). 남은 것: 다른 모델과 실제로 견주어 보기
- **기준 커밋**: deepagent `dde0c46` (맥북 로컬, 2026-12-22 확인 — 커밋 안 된 작업 포함)
- **백로그 ID**: DP-004
- **앞 단계**: [DA-001](../DA-001-agent-cli-rag/spec.md) · [DA-004](../DA-004-document-tools/spec.md) · DA-005(공개하지 않음) · [DA-009](../DA-009-hwpx-create/spec-v3.md) · **함께 볼 문서**: [plan.md](plan.md) · [tasks.md](tasks.md)
- **입력(백로그 원문 요약)**: tests/eval 의 측정(도구 선택 · 첫 행동 · 읽기 · 안전)을 한 명령으로 돌리고 모델별 점수표를 만든다. 로컬 모델을 바꿀 때 회귀를 바로 확인한다. 근거: 올거나이즈 올인원 벤치마크(도구 선택 · 활용, FunctionChatBench 등 12종 대시보드, 모델 평가 90분 → 20분). 기대 효과: 모델 교체 위험 감소, 고객 제안용 수치 확보. 구현 방안: `deepagent eval --model`, 문항 JSONL 통일, 도구 선택 정확도 · 인용 정확도(check_citations) · 첫 행동 지표를 report/ 에 표로 저장. 선행: 평가 문항 정답 라벨.
- **검토 반영(2026-12-22)**: 개발 권장, **7MD → 4MD**.
  - 측정은 이미 있다: `tests/eval/` 에 `measure_first_action.py`(첫 도구, 140건 135초) · `measure_office.py`(형식 · 저장 길 24) · `measure_mpower_tasks.py`(문서중앙화 30, 가짜 커넥터) · `measure_mpower_safety.py` · `measure_tasks.py`(읽기 20 · 만들기 10 · 문서 속 지시 42) 등 9개와 문항 묶음 `tool_choice.json`(8묶음). 각각 손으로 돌리고 결과를 보고서에 손으로 옮긴다. → **새 측정을 만들지 않고 묶는다.**
  - 문항 JSONL 통일은 1단계에서 하지 않는다(문항을 옮기다 값이 바뀌면 지난 측정과 비교가 깨짐). 스크립트가 내는 `--out` JSON 을 그대로 모은다.
  - `measure_v2.py`(100문항 정답률)는 채점을 AgenticRAG 쪽에서 하므로 1단계 묶음에서 뺀다.
  - 정답률평가_보고서_20261221: "도구 선택 98.6% 는 첫 행동만 본 값이라 C022 같은 검색 누락을 못 잡는다" → **끝까지 돌린 문항에서 '검색을 했는가'를 세는 지표**를 P3 로 더한다.
  - DP-006(모델 라우팅)의 선행이다 — 작은 모델의 도구 호출 품질을 이 명령으로 잰다.

> 이 문서의 화면 예시는 모두 **구현 전에 쓴 예시**이며 실제 결과가 아니다. 점수 칸의 숫자는 지난 보고서 값을 옮겨 모양만 보인 것이다.

## 1. 한눈에 보기

```
$ deepagent eval --model qwen4-35b-a3b --suite quick
측정 묶음 quick: first_action · office · mpower_tasks · mpower_safety  (실제 모델 호출, 약 10분 예상)
[1/4] first_action  138/140  98.6%   135초
[2/4] office         18/24   75.0%   …
…
저장: report/eval/20261222-0930_qwen4-35b-a3b.json
표:   report/eval/20261222-0930_qwen4-35b-a3b.md

$ deepagent eval compare 20261222-0930_qwen4-35b-a3b 20261223-1010_qwen3-8b
| 측정 | qwen4-35b-a3b | qwen3-8b | 차이 |
| first_action | 98.6% | 91.4% | −7.2 ▼ |
```

## User Scenarios & Testing

### User Story 1 — 한 명령으로 묶음 측정 · 결과 파일 (Priority: P1)
개발자가 `deepagent eval --model 이름 [--base-url 주소] --suite quick` 을 치면, 정해진 측정 스크립트들이 차례로 돌고, 측정별 맞음/전체 · 비율 · 시간 · 실패 문항 목록이 결과 JSON 한 파일과 사람이 읽는 md 표로 `report/eval/` 에 남는다.

**Why this priority**: 모델을 바꿀 때마다 9개 스크립트를 손으로 돌리고 옮기던 일을 없애는 핵심 가치다.

**Independent Test**: 가짜 측정 스크립트 2개(정해진 JSON 을 쓰는) + 가짜 모델 이름으로 `eval --suite test` → 결과 JSON 에 두 측정의 totals · 모델 이름 · base_url · 기준 커밋 · 시작/끝 시각, md 표 2줄.

**Acceptance Scenarios**:
1. **Given** 8085 서버에 모델 `qwen4-35b-a3b`, **When** `eval --model qwen4-35b-a3b --suite quick`, **Then** 측정 4개가 차례로 돌고 `report/eval/YYYYMMDD-HHMM_qwen4-35b-a3b.json` · `.md` 가 생긴다(덮어쓰기 없음).
2. **Given** 서버가 알려 주는 모델 목록(`/v1/models`)에 없는 이름, **When** `eval --model 없는모델`, **Then** 측정을 시작하지 않고 "서버에 없는 모델: … (있는 것: …)" 과 종료 코드 2.
3. **Given** 측정 하나가 도중에 오류로 끝남, **When** 묶음 실행, **Then** 그 측정은 `status: error` 와 오류 끝 20줄을 남기고 나머지 측정은 계속 돈다. 종료 코드 1.
4. **Given** `--model` 을 줌, **When** 실행, **Then** 측정 스크립트는 설정 파일을 고치지 않고 환경 변수(`DEEPAGENT_EVAL_LLM_MODEL` · `DEEPAGENT_EVAL_LLM_BASE_URL`)로만 모델을 바꿔 쓴다. 끝난 뒤 config 파일 내용은 그대로다.

### User Story 2 — 두 결과 비교 · 회귀 표시 (Priority: P2)
`deepagent eval compare A B` 는 두 결과 파일을 측정별로 나란히 놓고 차이를 보이며, 기준(`[eval].regress_pt`, 기본 2%p)보다 떨어진 측정은 ▼ 로 표시하고 종료 코드 1 을 낸다. 바뀐 문항(전에 맞고 지금 틀린 것)도 보인다.

**Why this priority**: 회귀를 "바로 확인"하는 것이 백로그 목표지만, 결과 파일(P1)이 먼저 있어야 한다.

**Independent Test**: 손으로 만든 결과 JSON 두 개 → 표 · ▼ 표시 · 바뀐 문항 목록 · 종료 코드.

**Acceptance Scenarios**:
1. **Given** A first_action 98.6%, B 91.4%, **When** `compare A B`, **Then** "−7.2 ▼" 와 B 에서 새로 틀린 문항(질문 · 기대 도구 · 실제 도구)이 나오고 종료 코드 1.
2. **Given** 두 결과의 측정 묶음이 다름, **When** compare, **Then** 한쪽에만 있는 측정은 "—" 로 두고 비교하지 않는다.
3. **Given** 두 결과의 기준 커밋이 다름, **When** compare, **Then** 표 위에 "코드가 다름(dde0c46 → …) — 모델 차이만은 아님" 경고.

### User Story 3 — '검색을 했는가' 지표 (Priority: P3)
끝까지 돌리는 측정(읽기 · 문서중앙화 질문)에서 **문서 질문인데 검색 · 읽기 도구를 한 번도 부르지 않고 답한 문항 수**를 따로 센다.

**Why this priority**: 첫 행동만 보는 지표가 놓치는 C022 유형(축하 인사로 받아들여 사례집을 찾지 않음)을 잡는다. 다만 새 판정 규칙이라 P1 · P2 뒤.

**Independent Test**: 가짜 모델이 도구 없이 답하는 경우 1건을 포함한 가짜 측정 → `no_search` 1.

**Acceptance Scenarios**:
1. **Given** 문서 질문 문항, 실행 기록에 search_docs · read_document · mpower_* 호출 0, **When** 측정, **Then** 그 문항은 `no_search: true` 로 남고 표에 "검색 누락 n건".

### Edge Cases
- 측정 중 Ctrl+C → 지금까지 끝난 측정만 결과 파일에 `status: partial` 로 남긴다.
- 실제 MongoDB · 문서 폴더가 필요한 측정(`measure_reading.py` · `measure_mpower_index.py`)이 묶음에 있는데 환경이 없음 → 그 측정만 `status: skipped` 와 이유.
- 모델 이름에 `/` 가 있음(경로형 이름) → 파일 이름에는 `/` 를 `_` 로 바꿔 쓴다.
- 같은 분에 두 번 실행 → 파일 이름 뒤에 `-2` 를 붙인다.
- 온도 0 이어도 서버 · 배치에 따라 결과가 조금 흔들릴 수 있음 → `--repeat N`(기본 1)으로 같은 측정을 N번 돌려 최소 · 최대를 함께 적는다.

## Requirements

### Functional Requirements
- **FR-001**: `deepagent eval [--model 이름] [--base-url 주소] [--suite 이름] [--only 측정,…] [--repeat N] [--label 글]` 명령을 제공한다.
- **FR-002**: 측정 묶음(suite)은 설정 `[eval.suites]` 에서 정의한다. 기본 `quick`(first_action · office · mpower_tasks · mpower_safety), `full`(quick + tasks read · create · inject).
- **FR-003**: 모델 · 주소 바꾸기는 설정 파일을 고치지 않고 실행 중에만 적용한다(환경 변수 덮어쓰기). 비밀값(api_key)은 기존 `env:` 규칙 그대로.
- **FR-004**: 결과 JSON 에 모델 이름 · base_url · 기준 커밋(git 짧은 해시, 없으면 "unknown") · 측정별 totals · 실패 문항 · 시간 · 상태(ok|error|skipped|partial)를 남긴다. 질문 글은 남기되 **문서 본문 · 답 전문은 남기지 않는다**(답은 앞 200자까지, 점수 파일이 아닌 따로 된 파일에).
- **FR-005**: md 표를 함께 만든다. 측정별 한 줄(맞음/전체 · 비율 · 시간).
- **FR-006**: 서버에 없는 모델이면 시작하지 않는다(`/v1/models` 확인).
- **FR-007**: `deepagent eval compare A B` — 측정별 차이, 기준 이하 하락 ▼, 새로 틀린 문항 목록, 회귀가 있으면 종료 코드 1.
- **FR-008**: `deepagent eval list` — `report/eval/` 의 결과 목록(시각 · 모델 · 묶음 · 요약).
- **FR-009**: (P3) 끝까지 돌리는 측정의 문서 질문에서 검색 · 읽기 도구 호출 0 인 문항을 `no_search` 로 센다.
- **FR-011**(2026-12-22 추가): 문서를 보고 답하는 측정에서 인용 정확도(인용이 모두 맞은 답 / 인용한 답)와 문서 본문을 받고도 인용이 없는 답 수를 센다. 맞는지는 에이전트의 `check_citations` 값을 그대로 쓴다. `compare` 는 틀린 인용이 늘거나 인용을 그만두면 ▼.
- **FR-010**: 이 명령은 실제 파일을 만들거나 외부로 보내지 않는다. 측정 스크립트의 기존 안전 규칙(승인 거절 · 임시 폴더 · 가짜 커넥터)을 그대로 따른다.

### Key Entities
- **측정(measure)**: 이름 · 스크립트 경로 · 인자 · 필요한 환경(model 만 | mongo | dataset).
- **묶음(suite)**: 측정 이름 목록.
- **결과 파일(eval run)**: run 메타(모델 · 주소 · 커밋 · 시각 · 묶음 · label) + 측정별 결과(totals · rows 요약 · 상태 · 시간).
- **비교(compare)**: 두 결과의 측정별 차이와 새로 틀린 문항.

## Success Criteria
- **SC-001**: `eval --suite quick` 한 번으로 측정 4개의 결과가 한 파일에 모인다. 손으로 옮기는 일 0.
- **SC-002**: 같은 모델 · 같은 커밋으로 묶음 결과의 측정별 비율이 각 스크립트를 따로 돌린 값과 같다(3회 중 3회, 온도 0).
- **SC-003**: compare 가 일부러 넣은 회귀(가짜 결과에서 3문항을 틀리게 바꿈)를 3/3 찾는다.
- **SC-004**: quick 묶음이 8085 서버에서 15분 안에 끝난다(측정 시간 합 기준, 잠정).
- **SC-005**: 실행 전후 config 파일 · 결과 폴더 밖 파일의 변화 0.

## Assumptions
- 평가는 개발자 PC의 저장소 작업 폴더에서 돌린다(`tests/eval/` 이 있는 곳). 설치본에서는 "저장소에서만 쓸 수 있는 명령" 안내.
- 측정 스크립트가 쓰는 문항 · 정답(tool_choice.json 등)은 그대로 쓴다. 새 정답 라벨은 P3 의 '문서 질문 여부' 하나뿐이며 기존 묶음 이름(doc_old · doc_new 등)으로 정한다.
- FunctionChatBench 문항 차용은 라이선스 확인이 필요해 이번 범위 밖이다.
- 비교 대상 모델은 같은 OpenAI 호환 서버 방식(`/v1/chat/completions` · tool calling)이다.

## 정한 것 (2026-12-22, 사용자 확정)
1. **회귀 기준**: 2%p 이상 하락. 문항이 20개 이하인 측정은 2문항 이상 줄면 회귀.
2. **git 에 올릴 것**: 점수 · 표만 올리고 답 글은 올리지 않는다. 구현에서는 답 앞 200자를 **따로 된 파일**(`*.answers.json`)에 두고 `.gitignore` 에서 뺐다 → 옵션을 잊어도 답이 올라가지 않는다. `--no-answers` 면 그 파일도 만들지 않는다.
