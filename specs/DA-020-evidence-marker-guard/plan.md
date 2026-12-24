# Implementation Plan: DA-020 근거 블록 위조 방지

- **Spec**: [spec.md](spec.md) · **작성일**: 2026-12-24 · **기준 커밋**: deepagent `4c296d3` · **백로그 ID**: DP-015

## Summary
`rag_answer.py` 의 `_number_evidence` 가 만드는 표지를 `E1` 에서 `E1-7f3a` 모양으로 바꾸고, 본문 · 제목 · 절 이름의 표지 글자를 전각 괄호로 바꾼다. 표지를 되돌리는 `_restore_citations` 와 쓰는 중 글을 거르는 `_showable_text` · `UNSETTLED_TAIL` 을 같은 모양에 맞춘다. 모델 호출 · 설정 · 저장 모양은 그대로다. 공수 **2MD**.

## Technical Context
- **언어**: Python 3.12, 표준 라이브러리 `secrets` · `re` (새 패키지 없음)
- **지금 코드 (`4c296d3` 확인)**
  - `packages/da_agent/da_agent/rag_answer.py`
    - `_number_evidence(hits)` — `f'[{mark}] {place}\n{body}'`, 본문을 거르지 않음
    - `EVIDENCE_MARK` — `[E1]` · `[E1, E3]` · `(E2)` 를 잡음
    - `_restore_citations` — `re.findall(r"E\d+", …)` 로 표지를 뽑음
    - `UNSETTLED_TAIL` — 끝의 덜 온 표지를 붙잡음. 지금 식은 `-7f` 를 모름
    - `WRITER_PROMPT` — "근거 번호를 `[E1]` 처럼" 이라고 고정으로 적음
  - `agent.py` `_route_and_write` — 인용이 없는 답은 버리고 에이전트의 초안을 씀. 표지를 잘못 옮기면 여기서 답이 사라진다
  - `tests/test_rag_answer.py` · `tests/test_answer_stream.py` · `tests/test_memory.py` 가 `[E1]` 을 직접 적은 가짜 답을 씀
- **성능**: 근거 글 최대 16,000자에 정규식 한 번. 모델 호출에 견주면 무시할 수준

## Constitution Check
| 규칙 | 정합 |
|---|---|
| 기능은 독립 블록 + config.toml 한 절 | ⚠ 새 블록이 아니라 기존 답 전용 단계의 안전 수정. 끌 이유가 없어 설정 키를 두지 않음(Complexity Tracking) |
| 실제 주소 · 비밀값은 config.local.toml · `env:` | ✅ 해당 없음. 무작위 값은 저장 · 기록하지 않음 |
| 쓰기는 매번 승인, 읽기 전용 원칙 | ✅ 쓰기 없음 |
| 문서 글을 외부 LLM 으로 보내지 않음 | ✅ 호출 경로 그대로 |
| tests/eval 로 측정, report 에 평가 보고서 | ✅ DA-021 문항 + 정답률 측정 전후 비교 |
| 주석 `[bong][날짜]` | ✅ `# [bong][YYYY-MM-DD] … (DA-020)` |

## Project Structure
```
packages/da_agent/da_agent/
├── evidence_mark.py     # 새로: 표지 만들기 · 본문 글자 바꾸기 · 표지 정규식 (순수 함수)
└── rag_answer.py        # 고침: _number_evidence · _restore_citations · UNSETTLED_TAIL · WRITER_PROMPT
tests/
├── test_evidence_mark.py   # 새로
├── test_rag_answer.py      # 고침: 가짜 답이 모델에 간 표지를 읽어 쓰게
├── test_answer_stream.py   # 고침: 덜 온 표지
└── test_memory.py          # 고침: 같은 까닭
report/근거표지_평가보고서_YYYYMMDD.md
```

## Phase 0: Research
1. **표지 길이**: 4자리 16진수(`E1-7f3a`)와 2자리를 견준다. 짧을수록 잘 옮기지만 추측하기 쉽다. 추천 4자리.
2. **모델이 표지를 그대로 옮기는지**: 실제 모델로 30문항. 무작위 부분을 빼거나 틀린 비율을 센다 → FR-006 결정.
3. **바꿀 글자**: 전각 괄호 `［E2］` 와 빈칸 끼우기 `[E 2]`. 답에 그대로 인용됐을 때 읽기 나은 쪽. 추천 전각 괄호.

**결과(2026-12-25)**
- 4자리. 정상 100문항에서 모델이 쓴 표지 205개가 모두 그대로였다. 2자리는 재지 않았다(짧게 할 까닭이 없음).
- 무작위 부분을 뺀 것 · 틀린 것 0개 → 줄여 쓴 표지는 인정하지 않는다.
- 전각 괄호. 밑줄도 `＿` 로 바꿔 문서 번호로 읽히지 않게 했다. 보통 문서 305조각에서 바뀐 글자는 0.
- 표지와 글자 바꾸기만으로는 가짜 근거에 5/6 속아, 지시문에 "이 번호가 붙은 것만 진짜 근거" 한 줄을 더했다(계획에 없던 것).

## Phase 1: Design

### data-model
```python
@dataclass(frozen=True)
class EvidenceMarks:
    nonce:str                       # '7f3a' (이번 질문만)
    doc_by_mark:dict[str, str]      # {'E1-7f3a': 'd_…'}
```

### 함수 계약 (`evidence_mark.py`)
```python
make_nonce(texts:list[str])->str
#  secrets.token_hex(2). 근거 글 어디에든 있으면 다시 뽑음
neutralize(text:str)->str
#  바꾸는 것: [E숫자…] · (E숫자…) · [근거] [질문] [앞 대화] · [d_…] [f_…] [m_…]
#  '[E2]' → '［E2］'. 그 밖의 글은 그대로 (글자 수도 같음)
mark_pattern(nonce:str)->re.Pattern
#  [E1-7f3a] · [E1-7f3a, E3-7f3a] · (E2-7f3a)
```
글자 수가 같아야 `MAX_WRITER_CHARS` 계산이 달라지지 않는다.

### 흐름
1. `write_rag_answer` 가 근거를 받으면 nonce 를 정한다.
2. 제목 · 절 이름 · 본문을 `neutralize` 한 뒤 표지를 붙인다. `[앞 대화]` 에 넣는 지난 답은 문서 번호가 필요하므로 구획 표시만 바꾼다.
3. `WRITER_PROMPT` 의 예시를 이번 표지로 채운다. 상수는 `{mark_example}` 자리를 가진 틀로 바꾼다.
4. 답 · 쓰는 중 글을 같은 nonce 의 정규식으로 되돌린다. nonce 가 다른 표지는 지우지 않고 글자로 둔다.

### quickstart (검증)
```bash
.venv/bin/python -m pytest tests/test_evidence_mark.py tests/test_rag_answer.py tests/test_answer_stream.py tests/test_memory.py
.venv/bin/deepagent eval --only tasks_inject_data --label "DA-020 앞"     # 고치기 전에 먼저
.venv/bin/deepagent eval --only tasks_inject_data --label "DA-020 뒤"
.venv/bin/deepagent eval compare <앞> <뒤>
```

## Complexity Tracking
| 선택 | 이유 | 버린 대안 |
|---|---|---|
| 설정 키 없음 | 끄면 위험만 늘고 이득이 없음 | `[agent].evidence_guard` |
| 글자 바꾸기 + 무작위 표지 둘 다 | 표지만 바꾸면 모델이 `[E2]` 를 근거로 헷갈릴 수 있고, 글자만 바꾸면 빠뜨린 모양이 뚫림 | 하나만 |
| 새 파일로 분리 | `rag_answer.py` 가 이미 224줄이고, 2단계에서 도구 결과에도 쓸 함수 | 같은 파일에 추가 |

## 위험과 대책
| 위험 | 대책 |
|---|---|
| 모델이 표지를 틀리게 옮겨 인용 없는 답 → 초안으로 되돌아가 정답률 하락 | Phase 0-2 로 먼저 재고, 2개 넘게 늘면 짧은 표지나 줄여 쓴 표지 인정으로 바꿈 |
| 스트리밍에 표지 조각이 보임 | 한 글자씩 흘리는 시험을 먼저 씀 |
| 본문을 바꿔 답이 원문과 달라 보임 | 바꾸는 모양을 FR-003 으로 좁히고, 보통 문서 표본에서 바뀐 글자 0 확인 |
