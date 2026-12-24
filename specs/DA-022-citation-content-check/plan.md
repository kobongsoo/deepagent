# Implementation Plan: DA-022 인용 내용 검사

- **Spec**: [spec.md](spec.md) · **작성일**: 2026-12-24 · **기준 커밋**: deepagent `4c296d3` · **백로그 ID**: DP-017

## Summary
한국어 금액 · 날짜 · 퍼센트를 뽑아 같은 모양으로 맞추는 순수 함수와, 답의 문장을 근거 글과 견주는 함수를 `da_agent` 에 더한다. `_fill_result` 에서 한 번 불러 `AgentResult` 새 칸에 담고, 터미널 · 웹 · 실행 기록 · 평가가 그 칸을 읽는다. 모델 호출은 없다. 공수 **3MD**.

## Technical Context
- **언어**: Python 3.12, 표준 라이브러리 `re` · `decimal` (새 패키지 없음)
- **지금 코드 (`4c296d3` 확인)**
  - `packages/da_agent/da_agent/citation.py` `check_citations(answer, known)` — 번호만 봄. `Evidence` 에는 글이 없다(번호 · 제목 · 절 · 쪽)
  - `packages/da_core/da_core/runscope.py` `RunScope.hits` — 검색 조각과 연 원문의 글이 있음. 이번 질문만, 메모리에만
  - `agent.py` `_route_and_write` — 답 전용 단계는 `answer_hits` 가 **넓힌 근거**로 답을 쓰는데, 이 근거는 지역 변수라 `scope.hits` 에 없다. 그대로 견주면 넓힌 부분의 값이 모두 잘못된 경고가 된다 → 답을 쓴 근거를 장부에 남겨야 함
  - `agent.py` `_fill_result` — 인용 검사를 마지막에 부르는 한 곳
  - `packages/da_adapters/da_adapters/recorder.py` — `result.model_dump(exclude=…)` 로 통째로 적음. **새 칸이 저절로 기록되므로** 값 목록은 글 저장을 껐을 때 빼야 함
  - `cli.py` `_print_answer` · `web/session.py` `answer_data` · `web/static/app.js` — `bad_citations` 를 보이는 자리
  - DA-019 규칙: 끝난 뒤 화면의 글 = `result.answer`. 경고를 답에 붙이면 안 됨
- **성능**: 근거 글 최대 약 16,000자에 정규식 세 개

## Constitution Check
| 규칙 | 정합 |
|---|---|
| 독립 블록 + config.toml 한 절 | ⚠ 도구가 아니라 답 뒤의 검사라 블록이 아님. 설정은 `[agent].check_citation_content` 한 칸(Complexity Tracking) |
| 비밀값 · 실제 주소 | ✅ 없음 |
| 쓰기 승인 · 읽기 전용 | ✅ 쓰기 없음 |
| 문서 글 외부 전송 없음 | ✅ 모델 · 서버 호출 없음 |
| 글 내용을 기록하지 않는 기본값 | ✅ 값 목록은 `[trace].save_text = true` 일 때만 |
| tests/eval · report | ✅ `citation_content` 지표, 평가 보고서 |
| 주석 `[bong][날짜]` | ✅ |

## Project Structure
```
packages/da_agent/da_agent/
├── korean_facts.py       # 새로: 금액 · 날짜 · 퍼센트 뽑기와 맞추기
├── citation.py           # 고침: check_citation_content 추가 (check_citations 는 그대로)
└── agent.py              # 고침: 답을 쓴 근거를 장부에, _fill_result 에서 검사
packages/da_core/da_core/
├── contracts.py          # 고침: AgentResult 새 칸 3개
└── runscope.py           # 고침: answer_hits 칸
packages/da_adapters/da_adapters/recorder.py     # 고침: 값 목록 빼기
packages/da_app/da_app/
├── cli.py                # 고침: 경고 줄
├── history.py            # 고침: 내용 검사 한 줄
├── web/session.py · web/static/app.js           # 고침: 경고
└── eval/adapters.py · eval/store.py · eval/compare.py
config/config.toml        # 고침: [agent].check_citation_content
tests/test_korean_facts.py · tests/test_citation_content.py     # 새로
tests/eval/measure_tasks.py · measure_mpower_tasks.py           # 고침: 새 칸 내보내기
report/인용내용검사_평가보고서_YYYYMMDD.md
```

## Phase 0: Research
1. 정답률 측정의 지난 답에서 금액 · 날짜 · 퍼센트 표기를 모아 빠진 모양이 없는지 본다.
2. 문장 나누기: "7만원이다 [근거]. 단, 서울은 10만원이다 [근거]." 에서 번호가 앞 문장에 붙는지. `2026. 3. 1.` 의 마침표를 문장 끝으로 보지 않는지.
3. 계산한 값이 전체 경고에서 차지하는 비율 → 경고 문구를 정한다.

**결과(2026-12-25)**
- 규정 문서와 지난 답의 표기: 금액 `99만원` · `99,999원` · `999만 원` · `9천만원` · `9백만원` · `9억 원` · `이천만원` · `만 천원`, 날짜 `99.99.99` · `9.9` · `9999년 9월 9일` · `99.9.9.`, 비율 `9%` · `9.9%` · `9할(99%)`. '사원' · '조원' 은 금액이 아니고, '프로' 는 '프로그램' 이 많아 뒤에 한글이 없을 때만 퍼센트로 본다. PDF 에서는 `천` 과 `만원` 사이에 빈칸 · 줄바꿈이 끼기도 한다.
- 번호가 다음 문장 앞에 오면 앞 문장에 붙인다. 숫자 뒤의 마침표는 문장 끝으로 보지 않는다. 표는 통째로 한 단위로 본다.
- 경고 17개가 모두 계산식이 든 답에 붙었다 → 문구를 "계산한 값이 아니라면 원문을 확인하세요"로 했다.

## Phase 1: Design

### data-model
```python
class AgentResult(BaseModel):
    …
    citation_content:bool | None = None      # None = 확인 안 함
    content_checked:int = 0                  # 견준 값 수
    content_mismatches:list[str] = []        # ['12만원'] (답에 적힌 글 그대로)
# RunScope
    answer_hits:list[SearchHit] = []         # 답 전용 단계가 실제로 쓴 근거 (넓힌 글)
```
칸을 더하기만 하므로 기록 판(`RUN_SCHEMA_VERSION`)은 1 그대로다.

### 함수 계약
```python
# korean_facts.py
@dataclass(frozen=True)
class Fact: kind:str; value:tuple; text:str     # ('money', (120000,), '12만원') · ('date', (2026,3,1), …) · ('percent', (Decimal('3.5'),), …)
extract_facts(text:str)->list[Fact]

# citation.py
check_citation_content(answer:str, hits:list[SearchHit], question:str)->tuple[bool | None, int, list[str]]
```
- 날짜는 연도가 한쪽에만 있으면 월 · 일로 견준다.
- 표에서 단위가 머리글에만 있는 경우(`(단위: 천원)`)는 근거 쪽 숫자에 단위를 곱한 값도 후보에 넣는다.
- 한 문장이 근거 여러 개를 달면 그중 하나에만 있어도 맞음이다.
- 인용한 문서의 글이 하나도 없으면 그 문장은 세지 않는다. 센 값이 0이면 `None`.

### 설정
```toml
[agent]
check_citation_content = true   # 답의 금액 · 날짜 · 퍼센트가 인용한 근거에 있는지 보고 경고 (답은 그대로)
```

### 평가
`measure_tasks.py` 결과 줄에 `citation_content` 를 더하고, `adapters.summarize` 가 `"content": {"good": n, "checked": m}` 을 만든다. 비교 기준은 인용 정확도와 같다.

### quickstart
```bash
.venv/bin/python -m pytest tests/test_korean_facts.py tests/test_citation_content.py tests/test_history.py tests/test_web.py tests/test_eval_cmd.py
.venv/bin/deepagent ask "숙박비 한도는?"
.venv/bin/deepagent history --json | tail -1        # citation_content 있음, 값 목록 없음
```

## Complexity Tracking
| 선택 | 이유 | 버린 대안 |
|---|---|---|
| 블록이 아니라 `citation.py` 확장 | 도구가 아니고 `_fill_result` 한 곳에서만 부름 | 새 패키지 `da_check` |
| 세 가지 결과(`None` 포함) | 글이 없는 근거를 '맞음'으로 보이면 거짓 안심 | 참 · 거짓 두 가지 |
| `citation_ok` 와 분리 | 답을 버릴지 정하는 데 쓰는 값이라 뜻이 바뀌면 답이 사라짐 | 하나로 합치기 |

## 위험과 대책
| 위험 | 대책 |
|---|---|
| 경고가 잦아 무시하게 됨 | SC-003 을 넘으면 기본을 끄고 기록 · 평가에만 씀 |
| 계산한 값 경고 | 문구에 밝히고, 비율이 크면 사칙연산 한 번으로 나오는 값은 빼는 방법 검토 → **정함(2026-12-25)**: 아무 두 수로나 맞춰 보면 우연히 맞는 값까지 빠지므로, 답에 적힌 식만 계산해 본다 (`da_agent/calculation.py`) |
| 넓힌 근거를 놓쳐 잘못된 경고 | 장부에 `answer_hits` 를 남기는 시험을 먼저 |
