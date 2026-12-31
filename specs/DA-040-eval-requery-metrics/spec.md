# Feature Specification: 평가에 재조회 · 중복 호출 지표 추가 (재열람 수 · 조회/실행 비율)

- **Feature ID**: DA-040 · **폴더**: `deepagent/specs/DA-040-eval-requery-metrics/`
- **작성일**: 2026-12-31 · **상태**: US1 · US2 구현 · 측정 끝(2026-12-31). 남은 것: 비슷한 검색어로 다시 찾기 세기(US3, 2단계)
- **기준 커밋**: deepagent `3445315` (맥북 로컬, 2026-12-31 확인)
- **백로그 ID**: DP-036
- **앞 단계**: [DA-012](../DA-012-eval-command/spec.md)(deepagent eval · 두 결과 견주기) · [DA-008](../DA-008-run-history/spec.md)(실행 기록 · 글 내용 저장 기본 끔) · [DA-022](../DA-022-citation-content-check/spec.md)(인용 내용 검사) · **함께 볼 문서**: [plan.md](plan.md) · [tasks.md](tasks.md)
- **입력(백로그 원문 요약)**: 실행 기록에서 같은 문서 ID 재열람 수, 정규화 검색어 일치 · 임베딩(bge-m3-ko) 유사도 0.9 이상 재검색 수, 조회/실행 비율을 계산해 `deepagent eval` 점수표에 열을 더하고, `[eval] regress_*` 문턱으로 회귀를 잡는다. 근거: Liu, "What Does Context Compression Cost an Agent?"(arXiv 2608.16370) — 맥락을 5배 줄이면 완료율은 유의하게 바뀌지 않는데 재조회 호출이 2~3배 는다.
- **검토 반영(2026-12-31)**: 개발 권장.
  - **1단계는 '같은 문서 ID 재열람 수'와 '조회/실행 호출 비율'만** 센다.
  - **검색어 유사도(임베딩) 재검색 수는 2단계**다. `[trace] save_text = false` 가 기본이라 검색어 원문이 기록에 없으므로, save_text 를 켠 평가 실행에서만 센다.
  - 확인한 사실: `packages/da_core/da_core/contracts.py` 의 `AgentResult.tool_calls`(`ToolCallRecord`: name · agent · args · ok · result_count · approval)에 도구 인자가 실행 안에서는 남아 있다. `tests/eval/measure_tasks.py`(201 · 219행)는 결과 JSON 에 도구 **이름 목록**(`tools`)만 쓴다. `packages/da_app/da_app/eval/adapters.py` `_common` · `summarize` 와 `compare.py` `compare_runs` 에 인용 · 내용 · 안전 회귀 칸이 이미 있어 같은 모양으로 칸을 더하면 된다.

## 1. 한눈에 보기

```
지금   deepagent eval --suite quick
       → tasks_read  정답 90.0% (18/20) · 인용 24/25 · 시간 중앙 11.1초
       (요약 설정을 바꿔 같은 문서를 세 번씩 다시 열어도 점수가 같으면 차이를 모름)

적용 후 같은 실행
       → tasks_read  정답 90.0% (18/20) · 인용 24/25 · 재열람 평균 2.3회 · 조회:실행 8:2 · 시간 중앙 11.1초
       deepagent eval compare A B
       → tasks_read  재열람 0.4 → 2.3 ▼  (정답률은 그대로)
```

## User Scenarios & Testing *(mandatory)*

### User Story 1 — 평가 결과에 재열람 수와 조회/실행 비율이 보인다 (Priority: P1)

평가 담당자가 `deepagent eval` 을 돌리면 측정마다 정답률 옆에 "문항당 같은 문서를 다시 연 횟수(평균 · 최대)"와 "조회 호출 : 실행 호출" 비율이 나온다.

**Why this priority**: 이 숫자가 없으면 맥락 줄이기(DA-041 근거 책갈피)나 요약 설정을 바꿨을 때 숨은 비용을 잴 수 없다. 다른 스토리는 모두 이 값에 기댄다.

**Independent Test**: 지어낸 문서 2건으로 "같은 문서를 두 번 여는" 가짜 실행 결과 JSON 을 만들어 `summarize` 에 넣고 재열람 1 · 비율 표기를 확인한다(모델 서버 없이).

**Acceptance Scenarios**:

1. **Given** 문항 하나에서 `get_document(d_17)` 을 3번, `search_docs` 를 2번 부른 결과, **When** 측정을 요약하면, **Then** 그 문항의 재열람은 2회(첫 열람 뒤 다시 연 횟수), 조회 호출은 5, 실행 호출은 0 으로 센다.
2. **Given** 측정 하나의 20문항, **When** 점수표(md · JSON)를 쓰면, **Then** "재열람 평균 2.3 · 최대 5 · 조회:실행 8:2" 칸이 정답률 칸 옆에 나온다.
3. **Given** 예전 결과 파일(재열람 칸이 없음), **When** 점수표를 다시 읽으면, **Then** 그 칸은 "—" 로 나오고 오류가 나지 않는다.

---

### User Story 2 — 두 실행을 견줄 때 재열람이 크게 늘면 회귀로 표시한다 (Priority: P2)

`deepagent eval compare A B` 에서 정답률은 그대로인데 재열람이 문턱 넘게 늘면 ▼ 로 표시하고 종료 코드를 실패로 돌린다.

**Why this priority**: 숫자를 보이는 것만으로는 사람이 놓친다. 회귀 판정이 있어야 설정 변경 때 자동으로 걸린다.

**Independent Test**: 재열람 평균 0.4 와 2.3 인 두 결과 JSON 을 `compare_runs` 에 넣어 `requery_regress=True` · `failed=True` 를 확인한다.

**Acceptance Scenarios**:

1. **Given** A 재열람 평균 0.4, B 2.3, 문턱 `regress_requery = 0.5`(문항당 회), **When** 견주면, **Then** B 행에 "재열람 0.4 → 2.3 ▼" 가 나오고 전체 결과는 실패다.
2. **Given** 두 결과 모두 재열람 칸이 없을 때, **When** 견주면, **Then** 재열람 회귀는 판정하지 않고 예전과 같은 결과를 낸다.
3. **Given** 문항 수가 다른 두 결과, **When** 견주면, **Then** 문항당 평균으로만 견주고 "문항이 다름" 경고를 그대로 낸다.

---

### User Story 3 — 글 내용을 남긴 평가에서는 비슷한 검색어 되풀이도 센다 (Priority: P3, 2단계)

`[trace] save_text = true` 로 돌린 평가 실행에서는 정규화한 검색어가 같거나 임베딩 유사도가 문턱 이상인 재검색 수도 센다.

**Why this priority**: 재조회의 절반은 검색어를 조금 바꿔 다시 찾는 형태라 의미가 크지만, 기본 설정에서는 검색어가 남지 않아 1단계에서 뺀다.

**Independent Test**: "출장비 규정" · "출장비 규정 " · "출장여비 규정" 세 검색어가 든 결과로 정규화 일치 1 · 유사 1 을 확인한다(임베딩은 가짜 서버).

**Acceptance Scenarios**:

1. **Given** save_text 를 켠 실행, **When** 요약하면, **Then** "재검색(같음 1 · 비슷함 1)" 칸이 나온다.
2. **Given** save_text 를 끈 실행, **When** 요약하면, **Then** 재검색 칸은 "기록 없음" 으로 나오고 다른 칸은 그대로다.

### Edge Cases

- 하위 에이전트(researcher)의 호출도 같은 문항 안이면 함께 센다. 칸에 "그중 하위 에이전트 n" 을 따로 둔다.
- 실패한 호출(`ok=False`)은 재열람에서 뺀다(같은 문서를 실패 뒤 다시 여는 것은 정상).
- 같은 문서를 다른 쪽(offset)으로 이어 읽는 `read_document` · `mpower_read` 는 재열람이 아니다. 문서 ID와 위치가 모두 같을 때만 센다.
- 도구 인자에 문서 ID가 없는 도구(bash 등)는 재열람 대상이 아니다.
- 승인 거절로 실행되지 않은 쓰기 호출은 실행 호출로 세지 않는다.
- 도구 이름이 없는 옛 결과 · 잘린 결과 JSON 은 칸을 "—" 로 둔다.

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: 측정 스크립트는 문항마다 도구 호출 기록(이름 · 하위 에이전트 여부 · 성공 여부 · 승인 결과 · 문서 ID와 위치)을 결과 JSON 에 남겨야 한다. 검색어 같은 글 인자는 save_text 일 때만 남긴다.
- **FR-002**: 시스템은 문항마다 "재열람 수 = 같은 (도구 종류, 문서 ID, 위치)를 두 번째 이후로 연 횟수"를 계산해야 한다.
- **FR-003**: 시스템은 도구의 `side_effect`(read / write · external)로 조회 호출과 실행 호출을 나눠 세야 한다. 거절 · 미실행 호출은 따로 센다.
- **FR-004**: 측정 요약에 재열람 평균 · 최대 · 재열람이 있었던 문항 수, 조회 · 실행 호출 수를 넣어야 한다.
- **FR-005**: 점수표(md)와 결과 JSON 에 그 값을 칸으로 보여야 하고, 칸이 없는 예전 결과도 오류 없이 읽어야 한다.
- **FR-006**: 두 결과 견주기는 문항당 재열람 평균 증가가 `[eval] regress_requery` 이상이면 회귀로 표시해야 한다.
- **FR-007**: (2단계) save_text 실행에서 정규화 검색어 일치 수와 임베딩 유사도 `[eval] requery_similarity`(기본 0.9) 이상 재검색 수를 세야 한다. 임베딩은 이미 쓰는 사내 임베딩 서버만 쓴다.
- **FR-008**: 이 기능은 평가 결과만 바꾼다. 에이전트의 답 · 도구 실행 · 실행 기록(runs JSONL)의 기본 내용은 바꾸지 않는다.

### Key Entities

- **CallRow**: 결과 JSON 의 문항별 호출 한 줄 — `name`, `agent`, `ok`, `approval`, `kind`(read · write), `doc_key`(문서 ID · 위치에서 만든 키, 없으면 빈 값), `query`(save_text 일 때만).
- **RequerySummary**: 측정 요약 칸 — `reopen_mean`, `reopen_max`, `reopen_items`, `lookups`, `actions`, `blocked`, `subagent_calls`, (2단계) `research_same`, `research_similar`.

## Success Criteria *(mandatory)*

- **SC-001**: 지어낸 결과 JSON 10종(재열람 0 · 1 · 여러 번, 위치 다름, 실패, 하위 에이전트 포함)에서 재열람 · 조회/실행 수가 손으로 센 값과 10/10 일치한다.
- **SC-002**: 같은 설정으로 `quick` 묶음을 두 번 돌렸을 때 재열람 회귀 ▼ 가 나오지 않는다(거짓 경보 0).
- **SC-003**: `summarize_at_tokens` 를 24,000 → 4,000 으로 낮춘 실행과 견주면 재열람 평균이 늘어 보이고(늘면 ▼), 정답률 칸은 그대로 비교된다. 실측 값을 평가 보고서에 남긴다.
- **SC-004**: 예전 결과 파일(report/eval 아래 기존 실행)을 모두 다시 읽어 점수표를 만들 때 오류 0.
- **SC-005**: 평가 실행 시간 증가는 측정마다 1초 이하다(계산은 결과 JSON 만 읽음).

## Assumptions

- 재열람의 "문서 위치"는 `get_document` 는 doc_id(+section), `read_document` 는 파일 경로 지문 + offset, `mpower_read` 는 파일 번호 + offset 이다. 파일 경로 자체는 남기지 않고 지문만 남긴다.
- 문턱 기본값 `regress_requery = 0.5` 는 첫 실측 뒤 조정한다.
- 1단계는 `tests/eval` 의 공통 형식(`common` 어댑터)을 쓰는 측정만 대상이다. `first_action` · `office` 는 한 번 호출이라 칸이 없다.

[NEEDS CLARIFICATION: 재열람 회귀 문턱을 '문항당 평균 증가(회)'로 볼지 '재열람이 있었던 문항 수 증가'로 볼지 — 1단계 기본은 평균 증가 0.5회]
