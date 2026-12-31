# Feature Specification: 자료원별 따로 조사하고 비교해 골라 쓰기 (병렬 조사 하위 에이전트)

- **Feature ID**: DA-043 · **폴더**: `deepagent/specs/DA-043-source-branch-compare/`
- **작성일**: 2026-12-31 · **상태**: [spec-v2.md](spec-v2.md) 로 바뀜
- **기준 커밋**: deepagent `3445315` (맥북 로컬, 2026-12-31 확인)
- **백로그 ID**: DP-014
- **앞 단계**: [DA-001](../DA-001-agent-cli-rag/spec.md)(researcher 하위 에이전트 · 색인 검색) · DA-005(공개하지 않음)(문서중앙화 도구) · [DA-004](../DA-004-document-tools/spec.md)(read_document) · [DA-022](../DA-022-citation-content-check/spec.md)(인용 내용 검사) · [DA-036](../DA-036-read-volume-guard/spec.md)(대량 열람 확인) · [DA-040](../DA-040-eval-requery-metrics/spec.md)(재조회 지표) · **함께 볼 문서**: [plan.md](plan.md) · [tasks.md](tasks.md)
- **입력(백로그 원문 요약)**: `agent.py` subagents 에 AsyncSubAgent(같은 프로세스)를 더해 조사를 병렬로 돌린다. 동시 수는 `[llm].concurrency` 이하, guard 가 하위 에이전트 호출도 센다. 12-31 보강: BRIA(Megagon · Cornell, arXiv 2610.22688) — 같은 일을 할 후보가 둘 이상일 때만 후보마다 격리된 가지를 띄워 실제로 조사하고, 가지는 자기 관찰을 인용해야 "해결", 메인이 증거를 비교해 하나 · 여럿 · 없음을 채택, 채택 안 된 가지는 감사 기록에만. 후보 중 하나만 맞는 과제에서 효과가 컸다.
- **검토 반영(2026-12-31)**: 조건부 권장.
  - **후보 자료원이 2개 이상일 때만 가지를 띄우고(최대 2개)**, 가지마다 자기 근거 인용을 요구하며, **채택 안 된 가지는 실행 기록에만** 남긴다.
  - **동시 요청 2 제약(`[llm] concurrency = 2`) 안에서 효과를 재는 것이 시작 조건**이다.
  - 확인한 사실: `packages/da_agent/da_agent/agent.py` 의 하위 에이전트는 `researcher` 하나이고 `subagent_tools` 는 `side_effect == "read"` 이면서 `for_subagents` 가 참인 도구만 받는다(232행). 문서중앙화 도구 `mpower_list · mpower_search · mpower_read`(`packages/da_tool_mpower/da_tool_mpower/block.py` 16~18행)와 `read_document`(`read_block.py` 73행)는 `for_subagents=False` 라 지금 researcher 는 내 PC 색인(`search_docs` · `get_document`)만 본다. 비교 · 채택 단계는 없다. 설치된 deepagents 에는 `AsyncSubAgent` 가 있다.

## 1. 한눈에 보기

```
지금   "이 용역 계약서 최신본 어디 있어?"
       → search_docs 결과 중 '계약서_v2.hwpx (내 PC, 2026-03)' 를 보고 답
       → 문서중앙화에는 v3(2026-06)가 있는데 보지 않음

적용 후 같은 질문
       → 자료원 후보 2개(내 PC 색인 · 문서중앙화) → 가지 2개
           가지 A [내 PC]     : 계약서_v2.hwpx · 수정 2026-03-14 · 판 v2   [d_41]
           가지 B [문서중앙화] : 계약서_v3.hwpx · 수정 2026-06-02 · 판 v3   [m_1207]
       → 비교: 같은 문서의 판 · 수정일 → B 채택, A 는 실행 기록에만
       → 답: "최신본은 문서중앙화의 계약서_v3.hwpx(2026-06-02) [m_1207]. 내 PC 의 v2 는 옛 판입니다."
```

## User Scenarios & Testing *(mandatory)*

### User Story 1 — 자료원이 둘 이상이면 따로 조사해 비교한 뒤 맞는 쪽을 고른다 (Priority: P1)

사용자가 "최신본 · 어디에 있나 · 어느 쪽이 맞나" 처럼 자료원 후보가 여럿인 질문을 하면, 에이전트가 자료원마다 가지를 띄워(최대 2개) 각자 조사하게 하고, 가지가 돌려준 근거(판 · 수정일 · 값)를 비교해 하나 · 둘 다 · 없음을 고른 뒤 근거와 함께 답한다.

**Why this priority**: 이 기능의 가치 전부다. BRIA 가 효과를 본 "후보 중 하나만 맞는" 유형이 deepagent 의 내 PC · 문서중앙화 상황과 같다.

**Independent Test**: 지어낸 색인(옛 판)과 가짜 문서중앙화(새 판)를 둔 문항 10개로, 가지 2개가 뜨고 새 판을 채택한 답의 비율을 잰다(가짜 서버, 로컬 LLM).

**Acceptance Scenarios**:

1. **Given** 내 PC 색인에 v2, 문서중앙화에 v3, **When** "이 계약서 최신본 어디 있어?", **Then** 가지 2개가 돌고 답은 v3 를 근거 [m_…] 와 함께 고르며 v2 가 옛 판임을 말한다.
2. **Given** 두 자료원에 같은 판, **When** 같은 질문, **Then** "둘 다 같은 판" 으로 답하고 두 근거를 모두 적는다.
3. **Given** 두 자료원 모두에 없음, **When** 같은 질문, **Then** "찾지 못함" 으로 답하고 지어내지 않는다.
4. **Given** 가지 하나가 근거 번호 없이 결론만 돌려줌, **When** 비교, **Then** 그 가지는 "근거 없음" 으로 채택 대상에서 뺀다.

---

### User Story 2 — 자료원 후보가 하나뿐이면 가지를 띄우지 않는다 (Priority: P1)

자료원이 하나만 켜져 있거나 질문이 단순하면 지금처럼 바로 찾는다. 가지 비용(모델 호출 · 시간)은 필요할 때만 든다.

**Why this priority**: BRIA 에서도 체크포인트는 과제의 24.5~31% 에서만 열렸다. 모든 질문에 가지를 띄우면 로컬 모델(동시 2)에서 느려지기만 한다.

**Independent Test**: 기존 `quick` 평가 묶음을 기능 켬/끔으로 돌려 가지가 뜬 문항 수와 시간 중앙값을 견준다.

**Acceptance Scenarios**:

1. **Given** 문서중앙화 블록이 꺼진 설정, **When** 어떤 질문이든, **Then** 가지를 띄우지 않는다.
2. **Given** "출장비 규정에서 일비 얼마야?", **When** 질문, **Then** 가지 없이 지금처럼 답한다.
3. **Given** 기능 꺼짐(기본), **When** 실행, **Then** 도구 목록 · 지시문 · 동작이 지금과 같다.

---

### User Story 3 — 채택하지 않은 가지와 비교 과정을 실행 기록으로 다시 본다 (Priority: P2)

관리자가 `deepagent history` 로 그 질문에서 띄운 가지, 가지별 근거 번호 · 호출 수, 채택 결과와 까닭을 본다. 채택하지 않은 가지의 결론은 답에 나오지 않는다.

**Why this priority**: 감사 · 디버깅에 필요하지만 답의 정확도와는 별개다.

**Independent Test**: US1 문항 하나를 돌린 뒤 실행 기록에 가지 2줄 · 채택 1 · 까닭이 있는지 본다(글 내용은 save_text 일 때만).

**Acceptance Scenarios**:

1. **Given** US1 의 실행, **When** `deepagent history <run_id>`, **Then** "가지 A 내 PC · 근거 d_41 · 호출 3 · 채택 안 함(옛 판)" · "가지 B 문서중앙화 · 근거 m_1207 · 호출 2 · 채택" 이 보인다.

### Edge Cases

- 가지 하나가 시간 · 호출 상한에 걸리면 나머지 가지 결과만으로 비교하고 답에 "문서중앙화 조사가 끝나지 않음" 을 적는다.
- 문서중앙화 권한 확인 실패(DA-033 계약: 빈 결과 + 사유)는 "없음" 이 아니라 "확인 불가" 로 비교한다.
- 대량 열람 확인(DA-036)은 가지의 열람도 함께 센다. 확인이 필요하면 가지는 멈추고 주 에이전트의 승인 흐름으로 넘긴다.
- 레시피(DA-013)의 허용 도구에 가지 도구가 없으면 가지를 쓰지 않는다.
- 가지는 읽기 도구만 쓴다. 쓰기 · 외부 도구를 가지에 주지 않는다.
- 가지 결과 속 지시문(인젝션)은 자료로만 다룬다(researcher 지시문과 같음).

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: 시스템은 `[agent.branches] enabled` 가 켜졌을 때만 가지 기능을 제공해야 하고, 기본은 꺼짐이어야 한다.
- **FR-002**: 시스템은 켜진 자료원(내 PC 색인 · 문서중앙화 · 허용 폴더 바로 읽기)이 2개 이상이고 에이전트가 비교가 필요하다고 판단한 질문에서만 가지를 띄워야 한다. 가지 수는 `max_branches`(기본 2) 이하다.
- **FR-003**: 가지마다 그 자료원의 읽기 도구만 줘야 한다. 문서중앙화 가지는 `allow_mpower` 를 켰을 때만 만들 수 있다.
- **FR-004**: 가지는 결론마다 자기가 받은 도구 결과의 근거 번호를 인용해야 하고, 인용이 없거나 받지 않은 번호를 인용한 가지는 채택 대상에서 빼야 한다(DA-001 인용 검사 재사용).
- **FR-005**: 비교 단계는 가지별 근거의 판 · 수정일 · 값을 나란히 놓고 하나 · 여럿 · 없음을 채택해야 한다. 채택 까닭을 한 줄로 남긴다.
- **FR-006**: 답에는 채택한 가지의 근거만 인용해야 한다. 채택하지 않은 가지는 "옛 판 · 다른 값" 처럼 요약만 언급할 수 있다.
- **FR-007**: 가지의 모델 · 도구 호출은 질문 하나의 상한(`max_model_calls` · `max_tool_calls` · `time_budget_sec`)과 모델 동시 호출 자리(`model_slots`)를 함께 써야 한다.
- **FR-008**: 실행 기록에 가지별 자료원 · 근거 번호 · 호출 수 · 채택 여부 · 까닭을 남겨야 한다(글 내용은 save_text 일 때만).
- **FR-009**: 꺼 두면 지금과 동작이 같아야 한다.

### Key Entities

- **Branch**: `name`(local · mpower · files), `tools`, `evidence_ids`, `calls`, `status`(ok · limit · error · no_evidence), `summary`.
- **Adoption**: `chosen`([branch]), `rejected`([{branch, reason}]), `basis`(version · modified · value · none).

## Success Criteria *(mandatory)*

- **SC-001**: 판이 다른 문항 10개(지어낸 자료)에서 최신 판을 고른 답이 기능 끔보다 많다. 목표 8/10 이상(끔은 실측해 기록).
- **SC-002**: 기존 `quick` 묶음에서 가지가 뜬 문항이 20% 이하이고 정답률 회귀가 없다.
- **SC-003**: 가지가 뜬 문항의 시간 중앙값 증가가 15초 이하다(동시 2 기준, 실측해 기록).
- **SC-004**: 채택 안 된 가지의 근거 번호가 답에 인용된 경우 0.
- **SC-005**: 꺼 두면 `quick` 결과가 지금과 같다.

## Assumptions

- 1단계 자료원은 내 PC 색인(`search_docs` · `get_document`)과 문서중앙화(`mpower_search` · `mpower_read`) 둘이다. 바로 읽기(`read_document`) 가지는 2단계.
- 문서중앙화 도구를 하위 에이전트에 주지 않은 지금 결정에는 까닭(권한 · 열람 기록)이 있다고 보고, 가지에서는 기존 권한 확인 · 열람 기록 · 대량 열람 확인을 그대로 거친다.
- 판 · 수정일은 도구 결과에 있는 메타데이터(제목 · 수정일 · 판 표기)를 쓴다. 없으면 값 비교로만 판단한다.

[NEEDS CLARIFICATION: 문서중앙화 도구를 가지(하위 에이전트)에 주는 것을 허용할지 — 지금은 for_subagents=False. 1단계 기본은 allow_mpower=false 라, 끄면 이 기능은 사실상 내 PC 색인 + 바로 읽기 비교로 줄어듦]
