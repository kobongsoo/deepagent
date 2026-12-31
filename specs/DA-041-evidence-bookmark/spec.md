# Feature Specification: 근거 책갈피 (복구할 수 있는 맥락 줄이기)

- **Feature ID**: DA-041 · **폴더**: `deepagent/specs/DA-041-evidence-bookmark/`
- **작성일**: 2026-12-31 · **상태**: [spec-v2.md](spec-v2.md) 로 바뀜
- **기준 커밋**: deepagent `3445315` (맥북 로컬, 2026-12-31 확인)
- **백로그 ID**: DP-035
- **앞 단계**: [DA-001](../DA-001-agent-cli-rag/spec.md)(에이전트 · 검색 도구) · [DA-020](../DA-020-evidence-marker-guard/spec.md)(근거 표지) · [DA-022](../DA-022-citation-content-check/spec.md)(인용 내용 검사) · [DA-040](../DA-040-eval-requery-metrics/spec.md)(재조회 지표) · **함께 볼 문서**: [plan.md](plan.md) · [tasks.md](tasks.md)
- **입력(백로그 원문 요약)**: 대화가 길어질 때 앞부분을 손실 요약하기 전에, 오래된 도구 결과 중 큰 것을 '[근거 d_xxx 보관됨 — load_evidence 로 다시 보기]' 포인터로 바꾸고 원문은 실행 단위 저장소에 보관한다. 새 읽기 도구 `load_evidence(id)` 로 원문을 그대로 돌려받는다. `config.toml [agent.bookmark]`(enabled · evict_chars · keep_recent). 근거: Amazon Context Bookmarking(arXiv 2612.12493) — 32K 맥락에서 요약 · 잘라내기보다 높은 점수, 다시 불러온 글은 입력 토큰의 약 1.2%. 사실 보존 요약이 재조회를 줄인다는 2608.16370 도 함께.
- **검토 반영(2026-12-31)**: 조건부 권장.
  - **1단계는 오래된 도구 결과를 '[근거 d_xxx 보관됨]' 으로 바꾸고 `load_evidence` 읽기 도구로 복구하는 것까지**다.
  - 하위 에이전트 가지 정리(가지가 닫힐 때 포인터화)는 2단계다.
  - **효과는 DA-040 지표(재열람 · 조회/실행)와 정답률로 먼저 잰다(시작 조건).**
  - 확인한 사실: `packages/da_agent/da_agent/agent.py` 277행 `make_middleware` 는 `[guard, summarizer]` 를 돌려주고, 요약은 `SummarizationMiddleware(trigger=("tokens", summarize_at_tokens=24000), keep=("messages", keep_messages=8))` 하나다. 요약된 도구 결과의 원문을 되찾는 길은 없다. 파일 백엔드는 `StateBackend()`(메모리 안, 디스크 안 건드림)다. 근거 번호는 `d_`(색인 문서) · `f_`(파일) · `m_`(문서중앙화)이고 표지는 `evidence_mark.py`, 인용 검사는 `citation.py` 에 있다.

## 1. 한눈에 보기

```
지금   "작년 용역 계약 5건 금액 비교해줘"
       → search · get_document 5번 … 대화가 24,000토큰을 넘음
       → 앞부분이 줄거리로 요약됨: "세 번째 계약은 약 1억 원 규모"
       → 답: "C 용역 약 1억 원"  (원문은 102,300,000원)

적용 후 같은 질문
       → 오래된 결과는  [근거 d_17 보관됨 — 3,812자 · load_evidence("d_17") 로 다시 보기]
       → 답을 쓸 때 load_evidence("d_17") → 원문 그대로 → "C 용역 102,300,000원 [d_17]"
       → 인용 내용 검사(DA-022)가 복구한 원문과 금액을 대조해 통과
```

## User Scenarios & Testing *(mandatory)*

### User Story 1 — 오래된 큰 도구 결과를 책갈피로 접고 원문은 보관한다 (Priority: P1)

긴 조사에서 오래된 큰 도구 결과(검색 결과 · 문서 본문)는 모델에 보내기 전에 짧은 책갈피 줄로 바뀌고, 원문은 그 실행 안에서만 보관된다. 요약(SummarizationMiddleware)이 돌기 전에 먼저 적용돼 요약까지 가는 일을 줄인다.

**Why this priority**: 숫자 손실의 원인은 "원문을 버리는 요약"이다. 원문을 버리지 않고 접는 것이 이 기능의 핵심이고, 복구(US2)는 이것 위에서만 의미가 있다.

**Independent Test**: 지어낸 대화(도구 결과 6개 × 4,000자)를 미들웨어에 넣어, 최근 `keep_recent` 개를 뺀 큰 결과만 책갈피로 바뀌고 보관소에 원문이 같은 바이트로 들어갔는지 본다(모델 서버 없이).

**Acceptance Scenarios**:

1. **Given** `[agent.bookmark] enabled = true, evict_chars = 2000, keep_recent = 2`, 도구 결과 6개(각 4,000자), **When** 다음 모델 호출 직전, **Then** 앞 4개는 "[근거 d_xx 보관됨 — n자 · load_evidence("d_xx")]" 로 바뀌고 뒤 2개는 그대로다.
2. **Given** 2,000자보다 짧은 도구 결과, **When** 같은 단계, **Then** 바꾸지 않는다.
3. **Given** `enabled = false`(기본), **When** 실행, **Then** 메시지 · 요약 동작은 지금과 바이트 단위로 같다.
4. **Given** 한 결과에 근거 번호가 여럿(d_3 · d_7), **When** 접으면, **Then** 책갈피 줄에 번호를 모두 적고 각 번호로 원문 조각을 다시 꺼낼 수 있다.

---

### User Story 2 — load_evidence 로 원문을 그대로 되찾아 인용한다 (Priority: P1)

에이전트가 답을 쓸 때 책갈피의 번호로 `load_evidence` 를 부르면 보관한 원문이 그대로 돌아오고, 답의 인용 · 내용 검사는 그 원문으로 이루어진다.

**Why this priority**: 접기만 하고 되찾지 못하면 오히려 정보가 줄어든다. US1 과 함께 MVP 다.

**Independent Test**: 보관소에 d_17 원문을 넣고 `load_evidence("d_17")` 결과가 원문과 같고, 없는 번호 · 다른 실행의 번호는 "보관된 근거 없음" 을 돌려주는지 본다.

**Acceptance Scenarios**:

1. **Given** d_17 이 보관됨, **When** `load_evidence("d_17")`, **Then** 원문(근거 표지 포함)을 그대로 돌려주고 호출 기록에 `result_chars` 가 남는다.
2. **Given** 지난 실행의 번호 · 지어낸 번호, **When** 부르면, **Then** "이 실행에 보관된 근거가 아님" 을 돌려주고 다른 자료를 읽지 않는다.
3. **Given** 답이 d_17 의 금액을 인용, **When** 인용 내용 검사(DA-022), **Then** 책갈피 줄이 아니라 보관 원문과 대조한다.
4. **Given** 사용자가 "앞에서 찾은 계약서 다시 보여줘", **When** 에이전트가 책갈피를 보면, **Then** 검색을 다시 하지 않고 `load_evidence` 를 쓴다(재검색 수 감소는 DA-040 으로 잰다).

---

### User Story 3 — 효과를 재고 기본값을 정한다 (Priority: P2)

평가 담당자가 같은 평가 묶음을 책갈피 끔 · 켬으로 돌려 정답률 · 재열람 · 시간 · 입력 토큰을 견주고, 켤지와 문턱을 정한다.

**Why this priority**: 논문은 Claude 모델로만 쟀다. 로컬 모델에서 효과가 없으면 기본은 꺼 둔다.

**Independent Test**: 긴 조사 문항 묶음(문항당 문서 5건 이상)으로 두 번 실행해 DA-040 견주기 결과를 보고서로 남긴다.

**Acceptance Scenarios**:

1. **Given** 긴 조사 문항 20개, **When** 끔/켬으로 평가, **Then** 보고서에 정답률 · 인용 내용 일치 · 재열람 · 요약 발생 횟수 · 입력 토큰 · 시간 중앙값이 나란히 나온다.

---

### User Story 4 — 하위 에이전트 결과도 가지가 닫힐 때 접는다 (Priority: P3, 2단계)

researcher 하위 에이전트가 끝나면 그 안의 큰 도구 결과는 책갈피로 바꿔 주 에이전트에 넘기고 원문은 같은 보관소에 둔다.

**Why this priority**: 논문의 가장 큰 이득 구간이지만 deepagents 하위 에이전트 결과 형식을 더 봐야 해 1단계에서 뺀다.

**Independent Test**: researcher 결과에 d_ 번호 3개가 있을 때 주 에이전트가 `load_evidence` 로 그 원문을 꺼낼 수 있는지 본다.

### Edge Cases

- 근거 번호가 없는 큰 도구 결과(bash 출력 등)는 `t_<번호>` 책갈피로 접는다. 인용 대상은 아니지만 되찾을 수는 있다.
- 쓰기 도구(저장 · 색인) 결과는 짧고 승인 기록이 달려 있어 접지 않는다.
- 같은 문서를 두 번 연 결과는 같은 번호로 한 번만 보관한다(나중 것이 원문과 같으면).
- `load_evidence` 결과 자체도 오래되면 다시 접힌다(원문은 이미 보관돼 있으므로 새로 저장하지 않음).
- 근거 표지(DA-020 무작위 표지)는 원문 안에 그대로 두고, 책갈피 줄의 글자는 표지 패턴을 흉내 내지 못하게 이스케이프한다.
- 보관소는 실행이 끝나면 버린다. 세션 저장(DA-001 US3)에는 책갈피 줄만 남고 원문은 남지 않는다 → 이어진 세션에서 load_evidence 는 "보관된 근거 없음" 이고 다시 검색하게 한다.
- 레시피(DA-013)에서 허용 도구 목록에 `load_evidence` 가 없으면 책갈피를 쓰지 않는다(접으면 되찾을 수 없으므로).

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: 시스템은 `[agent.bookmark] enabled` 가 켜졌을 때만 동작해야 하고, 기본은 꺼짐이어야 한다.
- **FR-002**: 시스템은 모델 호출 직전에 최근 `keep_recent` 개를 뺀 도구 결과 가운데 `evict_chars` 자를 넘는 읽기 도구 결과를 책갈피 줄로 바꿔야 한다. 요약 미들웨어보다 먼저 돌아야 한다.
- **FR-003**: 책갈피 줄에는 근거 번호(들), 원래 글자 수, 되찾는 방법만 적어야 한다. 문서 글은 넣지 않는다.
- **FR-004**: 시스템은 바꾸기 전 원문을 그 실행 안의 메모리 보관소에만 둬야 한다. 디스크 · 실행 기록 · 세션 저장소에 원문을 쓰지 않는다.
- **FR-005**: 시스템은 읽기 도구 `load_evidence(id)` 를 제공해야 하고, 이 실행의 보관소에 있는 번호만 돌려줘야 한다. 하위 에이전트에도 줄 수 있어야 한다.
- **FR-006**: 인용 검사 · 인용 내용 검사는 책갈피로 접힌 근거도 보관 원문으로 대조해야 한다.
- **FR-007**: 실행 기록(DA-008)에는 접은 횟수 · 접은 글자 수 · load_evidence 호출 수만 남겨야 한다.
- **FR-008**: 레시피의 허용 도구에 `load_evidence` 가 없으면 접지 않아야 한다.
- **FR-009**: (2단계) researcher 하위 에이전트 결과 속 큰 도구 결과도 가지가 끝날 때 접어야 한다.

### Key Entities

- **Bookmark**: `id`(d_ · f_ · m_ · t_ 번호), `tool`, `chars`, `original`(원문, 메모리만), `first_seen_call`.
- **BookmarkStore**: 실행 하나의 `{id: Bookmark}` 와 접은 통계. 실행이 끝나면 버림.

## Success Criteria *(mandatory)*

- **SC-001**: 단위 시험에서 접기 · 되찾기 결과가 원문과 바이트 단위로 같다(20/20).
- **SC-002**: 긴 조사 문항 20개에서 책갈피 켬의 정답률이 끔보다 낮지 않다(20문항 기준 2문항 이상 줄면 실패).
- **SC-003**: 같은 문항에서 금액 · 날짜 인용 내용 일치(DA-022)가 끔보다 같거나 높다.
- **SC-004**: 같은 문항에서 요약 발생 횟수가 줄고, 재열람 평균(DA-040)이 끔보다 늘지 않는다.
- **SC-005**: 꺼 두면 기존 평가 묶음 `quick` 결과가 지금과 같다(회귀 0).

## Assumptions

- 로컬 모델이 책갈피 줄을 보고 `load_evidence` 를 부를 줄 아는지는 실측 전까지 모른다. 지시문에 한 줄 규칙을 더한다.
- 기본값 후보: `evict_chars = 2000`, `keep_recent = 4`. US3 실측 뒤 정한다.
- 답 전용 단계(rag_answer)는 이미 검색 근거를 다시 모아 답하므로, 책갈피는 에이전트 단계 · 레시피 · 하위 에이전트에서 효과가 크다.

[NEEDS CLARIFICATION: 효과가 있으면 기본을 켬으로 바꿀지, 레시피 · 긴 조사에서만 켤지 — 1단계는 전체 끔]
