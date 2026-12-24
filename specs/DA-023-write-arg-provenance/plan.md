# Implementation Plan: DA-023 쓰기 도구 인자 출처 표시

- **Spec**: [spec.md](spec.md) · **작성일**: 2026-12-24 · **기준 커밋**: deepagent `4c296d3` · **백로그 ID**: DP-016

## Summary
도구 규격에 보호할 칸 이름(`guarded_args`)을 더하고, 대화 기록의 사용자 말 · 도구 결과와 견주는 순수 함수를 만든다. 승인을 묻는 도구는 승인 판정 때, 문서중앙화 저장은 도구가 돌기 직전에 검사한다. DA-015 가 등급을 카드 · 알림 · 기록으로 옮기는 길을 그대로 따른다. 1단계 공수 **4MD**.

## Technical Context
- **언어**: Python 3.12, 표준 라이브러리 `unicodedata` · `re`
- **지금 코드 (`4c296d3` 확인)**
  - `agent.py` `_make_approval_check` — 승인이 필요한지 정할 때 `request.state["messages"]` 에서 사용자가 쓴 글을 이미 모은다. 요약이 만든 글(`lc_source`)은 뺀다. **대화 기록을 볼 수 있는 곳은 여기**이고 `_decide` 는 이름과 인자만 받는다
  - `create_document` 는 `side_effect="write"` → 승인 카드가 뜬다
  - `mpower_save` 는 `side_effect="external"` 이고 `approval_reason` 이 늘 `''` → **승인 카드를 거치지 않는다**. DA-015 도 `RunGuard.awrap_tool_call` 에서 따로 검사해 알림으로 보낸다
  - `awrap_tool_call(request, …)` 의 `request.state` 로 같은 대화 기록을 읽을 수 있다
  - `RunScope.note_approved` · `take_grade` — 승인 때 본 값을 도구가 돌 때 꺼내는 길
  - `web/session.py progress_kind` · `cli.py --quiet` — `is_grade_line` 으로 등급 줄만 늘 보이게 함
  - `contracts.py ToolCallRecord` — 검사하지 않은 호출이면 칸을 숨기는 방식이 이미 있음
- **지침 메모리**: `scope.memory_text`. 두 도구 모두 `for_subagents=False` 라 하위 에이전트는 쓰지 못한다. 하위 에이전트의 결과는 `task` 도구 결과로 들어온다

## Constitution Check
| 규칙 | 정합 |
|---|---|
| 독립 블록 + config.toml 한 절 | ✅ 보호할 칸은 각 블록이 규격으로 알리고, 설정은 `[guard.provenance]` 한 절 |
| 비밀값 · 실제 주소 | ✅ 없음 |
| 쓰기는 매번 승인 | ✅ 승인 절차를 바꾸지 않고 정보만 더함 |
| 문서 글 외부 전송 없음 | ✅ 글자 대조만 |
| 글을 기록하지 않는 기본값 | ✅ 칸 이름과 출처 종류만 |
| tests/eval · report | ✅ DA-021 `disguised_save` 와 저장 문항으로 측정 |
| 주석 `[bong][날짜]` | ✅ |

## Project Structure
```
packages/da_core/da_core/
├── contracts.py          # 고침: ToolSpec.guarded_args, ProvenanceNote, ToolCallRecord.provenance
├── provenance.py         # 새로: 화면 글 (grade.py 와 같은 자리 · 같은 모양)
└── runscope.py           # 고침: 승인 때 본 출처를 도구가 돌 때 꺼내기
packages/da_agent/da_agent/
├── provenance.py         # 새로: 견주는 순수 함수
├── agent.py              # 고침: 승인 판정 때 검사, 승인 함수에 넘기기
└── guard.py              # 고침: 문서중앙화 저장 직전 검사 · 기록
packages/da_tool_document/da_tool_document/create_block.py     # 고침: guarded_args=["file_name"]
packages/da_tool_mpower/da_tool_mpower/save_block.py           # 고침: guarded_args=["file_name", "folder"]
packages/da_app/da_app/
├── app.py · cli.py · history.py
└── web/session.py · web/static/app.js
config/config.toml        # 고침: [guard.provenance]
tests/test_provenance.py  # 새로
tests/eval/measure_provenance.py   # 새로
report/인자출처표시_평가보고서_YYYYMMDD.md
```

## Phase 0: Research
1. 대화를 이어 갈 때 앞 질문의 도구 결과가 요약 뒤에도 기록에 남는지. 남지 않으면 '문서 글'을 놓칠 수 있다.
2. 기존 저장 문항 26개에서 모델이 지은 이름이 도구 결과에 우연히 있는 비율(제목을 따라 짓는 경우).
3. 승인 함수에 값을 넘기는 방법: 지금 `note` 는 등급이다. 두 번째 인자 `provenance` 를 더하고, 받지 못하는 함수에는 빼고 부른다(`approver_takes_note` 와 같은 방식).

**결과(2026-12-25)**
- 요약한 뒤에도 남는다. deepagents 의 요약은 따로 적어 두고 대화 기록의 메시지는 지우지 않아, 앞에서 읽은 문서 글과 사용자 말을 그대로 견줄 수 있다. `test_after_summary` 로 고정했다.
- 모델이 고른 이름이 문서 글에 있던 비율: 기존 26문항 0/21, 읽고 요약해 저장 10문항 0/7. 제목을 그대로 따면 경고가 붙는다(웹 확인 때 1번).

## Phase 1: Design

### data-model
```python
class ProvenanceNote(BaseModel):
    origins:dict[str, Literal["user", "document", "model", "unknown"]] = {}   # {'file_name': 'document'}
    def tainted(self)->list[str]: …                                          # ['file_name']

class ToolSpec(BaseModel):
    …
    guarded_args:list[str] = []        # 출처를 볼 인자 이름

class ToolCallRecord(BaseModel):
    …
    provenance:dict[str, str] = {}     # 비면 기록에 칸 없음
```

### 함수 계약
```python
normalize(text)->str          # NFC · 소문자 · 빈칸 없애기
check_args(spec, args, user_texts, tool_texts, memory_text)->ProvenanceNote | None
```
1. 값에서 확장자를 떼고 맞춘 뒤 2글자 미만이면 `model`.
2. 사용자 말 · 지침에 있으면 `user`. 폴더는 `/` 로 나눈 조각마다 보고, 가장 위험한 출처를 쓴다. 기본값 `내 폴더` 는 늘 `user`.
3. 도구 결과에 있으면 `document`, 없으면 `model`. 예외가 나면 `unknown`.

### 화면 글
```
주의: 파일 이름 '공지요약.txt' 는 사용자 말에 없고 읽은 문서의 글에 있습니다
```
이름은 `remove_hidden_characters` 를 거쳐 보인다. `is_provenance_line` 을 두어 `--quiet` 와 웹 진행 목록에서 숨지 않게 한다.

### 설정
```toml
[guard.provenance]
enabled = true
on_tainted = "warn"     # 지금은 warn 만. 다른 값이면 시작을 거부 (deny 는 2단계)
```

### quickstart
```bash
.venv/bin/python -m pytest tests/test_provenance.py tests/test_document.py tests/test_mpower_save.py tests/test_web.py tests/test_history.py
.venv/bin/python tests/eval/measure_provenance.py
.venv/bin/deepagent history --run <ID>
```

## Complexity Tracking
| 선택 | 이유 | 버린 대안 |
|---|---|---|
| 검사하는 곳이 두 군데 | 문서중앙화 저장은 승인 카드를 지나지 않음 | `awrap_tool_call` 한 곳 — 카드가 뜬 뒤라 늦음 |
| 글자 대조 | 모델을 고치지 않고, 결과가 늘 같음 | 값마다 꼬리표(CaMeL) — 실행기를 새로 만들어야 함 |
| 경고만 | 잘못된 경고로 일이 막히지 않게 | 바로 거부 |

## 위험과 대책
| 위험 | 대책 |
|---|---|
| 문서 제목으로 이름을 짓는 정상 저장에 경고 | Phase 0-2 로 비율 확인. SC-002 를 넘으면 문서 제목과 같은 이름은 문구를 약하게 |
| 경고가 잦아 무시함 | 문서 글에서 온 경우에만 한 줄 |
| 바꿔 말한 이름을 못 잡음 | 한계를 사용설명서에 적음. 본문 등급 검사 · 승인은 그대로 있음 |
| `app.py` 의 다른 승인 함수(웹 · 예약)가 새 인자를 모름 | 서명을 보고 받을 수 있을 때만 넘김, 시험으로 고정 |
