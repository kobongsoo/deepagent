# Feature Specification: 사내 문서로 평가 문항 자동 만들기 (정답 먼저 · 개정판 · 방해 문서 · 답 없음 문항)

- **Feature ID**: DA-042 · **폴더**: `deepagent/specs/DA-042-eval-question-gen/`
- **작성일**: 2026-12-31 · **상태**: [spec-v2.md](spec-v2.md) 로 바뀜
- **기준 커밋**: deepagent `3445315` (맥북 로컬, 2026-12-31 확인)
- **백로그 ID**: DP-037
- **앞 단계**: [DA-012](../DA-012-eval-command/spec.md)(deepagent eval) · [DA-031](../DA-031-form-field-extract/spec.md)(서식 항목 추출) · [DA-022](../DA-022-citation-content-check/spec.md)(인용 내용 검사) · [DA-021](../DA-021-inject-eval-data/spec.md)(위장 문서 평가) · [DA-009](../DA-009-hwpx-create/spec.md)(HWPX 만들기, 2단계) · **함께 볼 문서**: [plan.md](plan.md) · [tasks.md](tasks.md)
- **입력(백로그 원문 요약)**: 새 명령 `deepagent eval gen` — 입력 문서 → 사실 추출(DA-031 재사용 가능) → 질문 · 정답 고정 → 개정 · 방해 문서 생성 → 정답 불변 검사(DA-022 결정적 검사 재사용) → 기존 평가 묶음 형식으로 저장. 답 없음 문항 비율 지정. 생성 모델은 사내 모델만. 근거: Microsoft Research WinSyn(arXiv 2609.12171) — 정답을 먼저 고정하고 그 정답에 맞춰 문서를 만들어, 방해 자료를 넣어도 정답이 흔들리지 않는 사내 질의응답 평가를 자동 생성.
- **검토 반영(2026-12-31)**: 조건부 권장.
  - **1단계는 txt · docx 문서에서 사실 정답 고정 → 개정판 1개 + 방해 문서 1개 + 답 없음 문항 비율 지정까지**다.
  - **한글 공문(HWPX) 생성은 2단계**다.
  - **고객 문서 사용 동의가 조건**이다. 생성한 문서는 평가 전용 폴더 · 색인에만 둔다.
  - 확인한 사실: `deepagent eval` 의 action 은 `run · compare · list`(`packages/da_app/da_app/cli.py` 168행)이고 문항을 만드는 명령은 없다. `tests/eval/make_extract_docs.py` 는 지어낸 계약서 · 청구서 · 공문 30건과 정답(`extract_docs/answers.json`)을 만드는 고정 생성기다. 정답 대조에 쓸 한국어 금액 · 날짜 정규화는 `packages/da_agent/da_agent/citation.py` · `korean_facts.py` 에 있다. `.venv` 에 python-docx 1.2.0 이 있다.

## 1. 한눈에 보기

```
지금   PoC 준비: 담당자가 고객 문서를 읽고 문항 30개를 엑셀로 손수 작성 (반나절 이상)

적용 후 deepagent eval gen --docs 고객샘플/ --n 30 --unanswerable 0.2 --out 평가/고객A
       → 평가/고객A/
           questions.jsonl        질문 · 정답 · 근거 위치 · 종류(사실/개정/방해/답 없음)
           docs/원본/…            (복사본)
           docs/생성/계약서_개정2.docx   계약금액만 바꾼 개정판 (시행일이 더 늦음)
           docs/생성/계약서_검토메모.docx  다른 금액이 적힌 방해 문서
           report.md              만든 문항 수 · 버린 문항과 까닭 · 정답 불변 검사 결과
       deepagent eval --suite 고객A   → 기존 측정처럼 정답률 · 인용 · 재열람 칸
```

## User Scenarios & Testing *(mandatory)*

### User Story 1 — 문서에서 정답이 고정된 사실 문항을 만든다 (Priority: P1)

PoC 담당자가 문서 폴더를 넣으면, 문서에서 금액 · 날짜 · 기간 · 담당자 같은 사실을 뽑아 "정답 먼저" 문항(질문 · 정답 · 근거 위치)을 만든다. 정답이 원문에 그대로 있는지 프로그램이 확인한 문항만 남긴다.

**Why this priority**: 손으로 만들던 시험지의 대부분이 이 문항이다. 정답이 원문에 있는지 결정적으로 확인하는 것이 품질의 바탕이다.

**Independent Test**: 지어낸 docx 3건(계약서 · 청구서 · 공문)으로 `eval gen --n 10` 을 돌려, 모든 문항의 정답 글이 근거 위치의 원문에 있고 questions.jsonl 이 `deepagent eval` 측정 형식으로 읽히는지 본다.

**Acceptance Scenarios**:

1. **Given** 계약서.docx(계약금액 102,300,000원 · 계약기간 2026.1.1~2026.12.31), **When** `eval gen --docs 샘플/ --n 10`, **Then** "계약금액은?" → "102,300,000원" 같은 문항이 근거 위치(파일 · 문단 번호)와 함께 나온다.
2. **Given** 모델이 만든 정답이 원문에 없는 문항, **When** 검사, **Then** 그 문항은 버리고 report.md 에 "정답이 원문에 없음" 으로 센다.
3. **Given** 같은 사실을 묻는 비슷한 질문 두 개, **When** 저장, **Then** 하나만 남긴다.

---

### User Story 2 — 개정판 · 방해 문서로 헷갈리는 문항을 만든다 (Priority: P2)

사실 문항 일부를 골라, 값만 바꾼 개정판(더 늦은 시행일 · 판 번호)과 다른 값이 적힌 방해 문서(검토 메모 · 다른 사업 문서)를 만든다. 개정 문항의 정답은 개정판 값, 방해 문항의 정답은 원래 값이다.

**Why this priority**: deepagent 의 근거 검사 강점(최신본 판단 · 근거 대조)을 수치로 보이는 문항이지만, 사실 문항(US1)이 먼저 있어야 만들 수 있다.

**Independent Test**: US1 결과에 개정 1 · 방해 1 을 더해, 생성 문서에서 바뀐 값이 정답과 맞고 원래 정답이 개정판에는 없는지 프로그램이 확인한다.

**Acceptance Scenarios**:

1. **Given** 계약금액 문항, **When** 개정판 생성, **Then** `계약서_개정2.docx` 에는 금액만 바뀌고(예: 110,000,000원) 시행일 · 판 표기가 더 늦으며, 문항 정답은 개정판 값이다.
2. **Given** 같은 문항, **When** 방해 문서 생성, **Then** `계약서_검토메모.docx` 에 "검토안 금액 98,000,000원" 이 들어가고 문항 정답은 원래(최신 확정) 값이다.
3. **Given** 생성 문서에서 정답 값이 둘 이상 문서에 같은 자격으로 나와 정답이 모호해짐, **When** 불변 검사, **Then** 그 문항은 버린다.

---

### User Story 3 — 답 없음 문항을 정한 비율로 섞는다 (Priority: P2)

문서에 없는 사실을 묻는 문항을 `--unanswerable` 비율만큼 만든다. 정답은 "문서에 없음" 이다.

**Why this priority**: WinSyn 에 없는 부분이고 deepagent 는 답 없음 처리를 재 왔다(DA-001 T020c). 생성기가 이 비율을 지켜야 PoC 결과가 과장되지 않는다.

**Independent Test**: `--n 20 --unanswerable 0.2` 로 4문항이 답 없음이고, 그 질문의 핵심 낱말이 어떤 문서에도 값으로 없는지 확인한다.

**Acceptance Scenarios**:

1. **Given** `--unanswerable 0.2`, **When** 20문항 생성, **Then** 답 없음 4문항(±0)이 있고 종류 칸이 `unanswerable` 이다.
2. **Given** 답 없음 질문의 답이 어떤 문서에 실제로 있음, **When** 검사, **Then** 버리고 다시 만든다(최대 3번).

---

### User Story 4 — 한글 공문(HWPX)으로 개정 · 방해 문서를 만든다 (Priority: P3, 2단계)

입력이 hwpx 이거나 `--format hwpx` 면 생성 문서를 HWPX 공문 형식으로 만든다(DA-009 재사용).

**Why this priority**: 국내 고객 PoC 차별점이지만 docx 로 먼저 검증한다.

### Edge Cases

- 스캔 PDF · 그림만 있는 문서는 사실을 뽑지 못해 건너뛰고 report.md 에 센다.
- 개인정보(주민번호 · 전화번호)가 정답 후보면 문항으로 쓰지 않는다.
- 문서 수가 적어 `--n` 을 채우지 못하면 만든 만큼만 저장하고 모자란 수를 알린다.
- 생성 모델 서버가 사내 주소가 아니면(`[llm] base_url` 이 외부) 시작을 거부한다.
- 입력 폴더 안의 원본은 읽기만 한다. 출력 폴더가 입력 폴더 안이거나 색인 대상 폴더(`[index]`)면 거부한다.
- 같은 입력 · 같은 `--seed` 면 같은 문항 목록(모델 온도 0)을 만든다.

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: 시스템은 `deepagent eval gen --docs <폴더> --n <수> --out <폴더>` 로 문항 세트를 만들어야 한다. 선택: `--unanswerable`(기본 0.2), `--revisions`(개정 문항 수, 기본 n×0.2), `--distractors`(기본 n×0.2), `--seed`, `--format docx|hwpx`(hwpx 는 2단계).
- **FR-002**: 시스템은 문서에서 사실 후보를 뽑고 질문 · 정답을 만든 뒤, 정답 글이 근거 위치의 원문에 있는지 결정적으로 확인해 통과한 문항만 남겨야 한다(금액 · 날짜는 한국어 정규화로 대조).
- **FR-003**: 시스템은 개정판(값 변경 + 더 늦은 시행일 · 판 번호)과 방해 문서(같은 주제, 다른 값, 확정이 아님)를 만들어야 하고, 만든 뒤 정답이 하나로 정해지는지 다시 검사해야 한다.
- **FR-004**: 시스템은 답 없음 문항을 정한 비율로 만들고, 그 답이 어떤 문서에도 없는지 확인해야 한다.
- **FR-005**: 결과는 기존 `deepagent eval` 이 읽는 측정 형식(questions.jsonl + 문서 폴더 + 측정 정의)으로 저장하고, `[eval.suites]` 에 묶음 이름으로 붙일 수 있어야 한다.
- **FR-006**: 생성 · 추출 모델은 설정의 사내 모델만 써야 하고, 외부 주소면 거부해야 한다.
- **FR-007**: 시스템은 원본을 고치지 않고, 생성 문서는 출력 폴더에만 써야 한다. 출력 폴더가 색인 대상이면 거부한다.
- **FR-008**: 개인정보 형태의 값은 정답으로 쓰지 않아야 한다.
- **FR-009**: report.md 에 만든 문항 수(종류별) · 버린 문항 수와 까닭 · 입력 문서 지문 · 모델 이름 · seed 를 남겨야 한다.

### Key Entities

- **Fact**: `doc`(원본 상대 경로), `loc`(문단 · 표 셀 번호), `field`, `value`, `norm`(정규화 값).
- **Question**: `id`, `question`, `answer`, `kind`(fact · revision · distractor · unanswerable), `evidence`([{doc, loc}]), `accept`(같은 답으로 볼 글 목록).
- **GeneratedDoc**: `path`, `based_on`, `role`(revision · distractor), `changed`({field: 새 값}).

## Success Criteria *(mandatory)*

- **SC-001**: 지어낸 문서 10건으로 30문항을 만들 때, 사람이 확인해 정답이 맞는 문항이 95% 이상이다(정답 불변 검사를 통과한 문항 기준).
- **SC-002**: 답 없음 문항 비율이 지정값과 정확히 같다(반올림 기준).
- **SC-003**: 만든 세트를 `deepagent eval` 로 바로 돌릴 수 있다(오류 0), 측정 결과에 정답률 · 인용 칸이 나온다.
- **SC-004**: 같은 입력 · 같은 seed 로 두 번 만들면 문항 목록이 같다.
- **SC-005**: 문서 10건 · 30문항 생성이 로컬 모델에서 15분 이내다.
- **SC-006**: 개정 · 방해 문항에서 현재 deepagent 의 정답률을 재 평가 보고서에 남긴다(값의 높낮이는 기준이 아니라 기록).

## Assumptions

- 사실 추출은 DA-031 의 칸 스키마 방식(`extract_fields`)을 다시 쓸 수 있으면 쓰고, 아니면 생성기 전용 프롬프트로 뽑는다(plan Phase 0).
- 1단계 입력은 txt · docx · hwpx(읽기만) · pdf(글이 있는 것)이고, 생성 문서는 docx 다.
- 사람 검수는 report.md 와 questions.jsonl 을 보고 하는 것을 전제로 한다(검수 화면은 범위 밖).

[NEEDS CLARIFICATION: 고객 문서로 만든 문항 세트를 만든 곳 밖에 보관해도 되는지 — 1단계는 출력 폴더만, 저장소에는 지어낸 문서 세트만 둠]
