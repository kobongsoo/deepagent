# Implementation Plan: DA-015 저장 전 보안 등급 검사 (moai_decide 연계)

- **Spec**: [spec.md](spec.md) · **작성일**: 2026-12-23 · **상태**: 구현 끝 (2026-12-23)
- **기준 커밋**: deepagent `9b6796d` (맥북 로컬) · moai_decide `c66c19b` · **백로그 ID**: DP-013

## Summary
승인을 묻는 한 곳(`DocAgent._decide`)에서, 본문 인자를 밝힌 쓰기 도구(`ToolSpec.review_arg`)의 본문을 **moai_decide `POST /classify/text` 로 판정하는 포트 `GradeChecker`** 를 부르고, 결과(`GradeNote`)를 승인 함수(터미널 · 웹)에 넘겨 카드에 보인다. 기록(DA-008)에는 등급만 남긴다. moai_decide 의 규칙 · 모델은 deepagent 에 넣지 않는다(얇은 HTTP 어댑터, `httpx` 는 이미 da_adapters 의존성). 1단계 3MD, 거부(`on_higher=deny`) · 폴더 등급 비교는 2단계.

## Technical Context
- **승인 흐름**: `packages/da_agent/da_agent/agent.py` — 쓰기 도구는 `interrupt_on` 으로 멈추고 `_run_until_done` → `_decide(action, scope)` 가 `self.approver(name, args, reason)` 을 부름(동기 · 코루틴 둘 다 받음). approver 가 없으면 거절(예약 실행). **검사는 `approver` 를 부르기 직전**에 넣는다.
- **기록**: 허락은 `scope.note_approved(name, args)` → 도구가 돌 때 `RunGuard.awrap_tool_call` 이 `scope.take_approval()` 로 `ToolCallRecord.approval` 을 채움. 거절은 `_decide` 가 바로 `ToolCallRecord(... approval="rejected_user")` 를 적음. 등급도 같은 길로 싣는다(`note_approved(..., grade_note)` · `take_approval` 이 등급도 꺼냄).
- **규격**: `packages/da_core/da_core/contracts.py` `ToolSpec(name, side_effect, outside_time_budget, for_subagents)` · `ToolCallRecord(..., approval)` · `RUN_SCHEMA_VERSION = 1`(칸을 빼거나 뜻을 바꿀 때만 올림 → 칸 추가라 1 유지).
- **본문 인자**: `create_document(file_name, content)`(`da_tool_document/create_block.py`), `mpower_save(file_name, content, folder)`(`da_tool_mpower/save_block.py`). 둘 다 Markdown 본문. → 두 블록의 ToolSpec 에 `review_arg="content"` 만 더함.
- **터미널 카드**: `packages/da_app/da_app/cli.py` `_ask_approval(tool_name, args, reason)` — `_approval_lines(args)` 다음 줄에 등급 줄.
- **웹 카드**: `packages/da_app/da_app/web/session.py` `WebHub.approve(tool_name, args, reason)` 가 `tab.push(kind="approval", data={...})` → `web/static/app.js` 234행 근처 카드 그리기.
- **moai_decide API**(MD-014, `src/server/app.py` 6125행 · `schemas.py` 570~614행): 요청 `{"text", "context": prompt|paste|email|other, "include_spans", "client_ref"}`, 헤더 `X-API-Key`. 응답 `{status, result:{code, confidence, probs, primary_reason, keywords, truncated, judged_chars, text_length}, error:{code}, cached, policy_version, elapsed_ms}`. 한 번에 LLM 에 넣는 글은 앞 1,500자(`LIMITS.MAX_DOC_CHARS`), 원문 상한 20,000자. 오류 코드 `TEXT_EMPTY · TEXT_TOO_LONG · BUSY(503) · MODEL_ERROR · MODEL_TIMEOUT`. 지연: 동시 1건 p95 0.41초, 동시 4건 p95 1.31초, 처리 초당 약 4건(사용설명서).
- **사내 주소 검사**: `packages/da_app/da_app/mpower_setup.py` `is_internal_address(url, internal_hosts)` 재사용(같은 패키지 안).
- **시험**: pytest, `tests/fakes.py` 가짜 모델. 가짜 moai_decide 는 `httpx.MockTransport`.

## Constitution Check
| 원칙 (CLAUDE.md · 저장소 관례) | 이 계획 |
|---|---|
| 기능은 독립 블록 + config.toml 한 절 | 도구가 아니라 **승인 단계의 도우미**라 블록 대신 포트(`GradeChecker`) + 어댑터(`da_adapters/moai_grade.py`)로 둔다(DA-008 기록부와 같은 자리). 설정은 `[guard.classify]` 한 절 ✔ |
| da_agent 는 블록 이름을 모름 | `ToolSpec.review_arg` 칸만 보고 판단, `create_document` 이름을 코드에 쓰지 않음 ✔ |
| 실제 주소 · 비밀값은 config.local.toml · env: | `base_url` 은 config.local.toml, `api_key = "env:MOAI_API_KEY"` ✔ |
| 쓰기 동작은 매번 승인 · 읽기 전용 원칙 | 승인은 그대로(검사는 보여 주기만). 1단계는 거부하지 않음 ✔ |
| 외부 LLM 으로 문서 글 전송 금지 기본값 | 본문은 사내 moai_decide 로만, 사내 주소가 아니면 켜지지 않음(FR-007). 기본 `enabled = false` ✔ |
| 글 내용 기록 기본 끔 | 기록에는 등급 · 확률 · 글자 수만, 근거 낱말은 `save_text` 일 때만 ✔ |
| tests/eval 측정 · report 평가 보고서 | `tests/eval/measure_grade_check.py` + `report/저장전등급검사_평가보고서_YYYYMMDD.md` ✔ |
| `[bong][날짜]` 주석 | 바꾸는 곳마다 `[bong][2026-12-xx] DA-015` ✔ |

## Project Structure
```
packages/
├── da_core/da_core/
│   ├── contracts.py          # ToolSpec.review_arg · GradeNote · ToolCallRecord.grade/grade_confidence/grade_checked_chars
│   ├── ports.py              # GradeChecker(Protocol): async check(text:str, client_ref:str) -> GradeNote
│   └── runscope.py           # note_approved(name, args, grade=None) · take_approval → (approval, grade)
├── da_adapters/da_adapters/
│   ├── moai_grade.py         # 새 파일: MoaiGradeChecker — 조각 나누기 · 차례 호출 · 최고 등급 · 시간 상한 · 오류 → unknown
│   └── recorder.py           # save_text=false 면 grade_keywords 지움
├── da_agent/da_agent/
│   └── agent.py              # DocAgent(grade_checker=None, grade_settings) · _decide 에서 검사 → approver(name, args, reason, note=…)
├── da_tool_document/da_tool_document/create_block.py   # ToolSpec(review_arg="content")
├── da_tool_mpower/da_tool_mpower/save_block.py         # ToolSpec(review_arg="content")
└── da_app/da_app/
    ├── app.py                # [guard.classify] 읽어 MoaiGradeChecker 만들기(사내 주소 검사)
    ├── config.py             # [guard.classify] 기본값
    ├── cli.py                # _ask_approval(..., note=None) 등급 줄 · 경고 줄
    ├── doctor.py             # [guard.classify] 한 줄
    ├── history.py            # 호출 줄에 '등급 S'
    └── web/
        ├── session.py        # WebHub.approve(..., note=None) → data["grade"]
        └── static/app.js · app.css   # 등급 배지 · 경고
config/config.toml            # [guard.classify] 절 (예시 값)
tests/
├── test_grade_check.py       # 새 파일: 어댑터(조각 · 최고 등급 · 오류 · 시간 초과 · 사내 주소)
├── test_agent.py             # _decide 가 note 를 넘김 · 꺼짐 회귀 · 거절 기록에 등급
├── test_cli.py · test_web.py · test_history.py   # 카드 · 배지 · 기록 표시
└── eval/measure_grade_check.py   # SC-001~004 · 006 측정 (실서버)
report/저장전등급검사_평가보고서_YYYYMMDD.md · report/CLI_사용설명서_20261219.md(절 추가)
```

## Phase 0: Research
1. **approver 인자 늘리기 방식**: `approver(name, args, reason)` 를 쓰는 곳(cli `_ask_approval`, web `WebHub.approve`, 시험 가짜들)을 모두 찾아 `note=None` 키워드 인자를 더한다. 바깥에서 받은 approver 가 `note` 를 못 받으면(옛 함수) `inspect.signature` 로 보고 빼고 부른다 — 기존 시험 깨짐 방지.
2. **조각 나누기 규칙**: 문단(빈 줄) → 줄 → 1,500자 고정 순으로 자름. Markdown 표는 줄 단위로 끊기므로 표 머리줄을 조각마다 붙일지 측정(SC-006 표본으로 등급 차이 확인).
3. **moai_decide 실측**: 실서버(9100)에서 1,500자 조각 4개 차례 호출 시간, 캐시 적중 시간, BUSY 빈도. 동시 보내기(2개)가 나은지 — 서버가 차례 처리라 이득이 없을 것으로 예상, 확인만.
4. **context 값**: `/classify/text` 의 `context` 는 판정에 쓰지 않음(로그 · 지표용) → `"other"` 대신 `"paste"` 를 쓸지 moai_decide 쪽과 맞춤. `client_ref = "deepagent:<run_id>"`.

## Phase 1: Design

### data-model
```python
class GradeNote(BaseModel):                 # da_core/contracts.py
    grade:Literal["C", "S", "O", "unknown", "skipped"]
    confidence:float = 0.0
    probs:dict = {}
    keywords:list[str] = []                 # 화면에만. 기록은 save_text 일 때만
    checked_chars:int = 0
    total_chars:int = 0
    chunks_sent:int = 0
    elapsed_ms:int = 0
    reason:str = ""                         # unknown · skipped 이유 '서버에 연결할 수 없음' · '검사할 글 없음'
    policy_version:str | None = None
    warn:bool = False                       # warn_grades 에 듦
```
- `ToolCallRecord` 에 `grade:str = ""`, `grade_confidence:float | None = None`, `grade_checked_chars:int = 0` (빈 값이면 recorder 가 칸을 쓰지 않음 → FR-008).

### 설정 계약 (`config/config.toml`)
```toml
[guard.classify]            # [bong][2026-12-xx] DA-015 저장 전 등급 검사 (moai_decide /classify/text)
enabled = false
base_url = ""               # config.local.toml 에: "http://등급서버:9100" (사내 주소만)
api_key = "env:MOAI_API_KEY"
chunk_chars = 1500          # moai_decide 가 한 번에 판정하는 글자 수와 같게
max_chunks = 4              # 앞에서부터 이만큼만 (약 6,000자)
total_timeout_sec = 3.0
warn_grades = ["C"]
on_higher = "warn"          # 1단계는 warn 만. deny 는 2단계(폴더 등급 필요)
```

### 포트 · 어댑터 계약
```python
class GradeChecker(Protocol):               # da_core/ports.py
    async def check(self, text:str, client_ref:str)->GradeNote: ...
```
- `MoaiGradeChecker.check`: 정규화(앞뒤 공백) → 비었으면 `skipped` → 조각 나누기 → 남은 시간 안에서 차례로 `POST {base_url}/classify/text` → 성공한 조각 중 최고 등급(C>S>O), 그 조각의 confidence · keywords(최대 5) → 하나도 못 받으면 `unknown` + 이유. 예외는 밖으로 내지 않는다.

### agent 계약
```python
# _decide 안, approver 부르기 직전
note = None
review_arg = self.specs[name].review_arg if name in self.specs else ""
if self.grade_checker is not None and review_arg:
    note = await self.grade_checker.check(text=str(args.get(review_arg) or ""), client_ref=f'deepagent:{scope.run_id}')
decision = self.approver(name, args, reason, note=note)     # note 를 못 받는 approver 는 빼고 부름
```
- 허락 → `scope.note_approved(name, args, grade=note)`, 거절 → `ToolCallRecord(..., grade=note.grade, ...)`.

### 화면 계약
- 터미널: `  예상 등급: S (확률 0.82) — 근거: 협력사 단가 · 계약 조건   [2조각 모두 검사, 0.8초]` / 잘렸으면 `[앞 6,000자만 검사 · 전체 18,400자]` / 경고 `  ⚠ 기밀(C)로 보입니다. 저장 위치가 맞는지 확인하세요.` / 실패 `  예상 등급: 확인 못 함 (moai_decide 서버에 연결할 수 없음)`.
- 웹 push: `data["grade"] = {"grade", "confidence", "keywords", "checked_chars", "total_chars", "reason", "warn"}` → 카드 제목 옆 배지, warn 이면 허락 버튼 강조 해제.
- history: `create_document  허락  등급 S(0.82)`.

### quickstart (검증 절차)
1. moai_decide 서버 실행(`uvicorn src.server.app:app --port 9100`), `curl -s localhost:9100/health`.
2. `config.local.toml` 에 `[guard.classify] enabled = true · base_url = "http://127.0.0.1:9100"`, `export MOAI_API_KEY=…`.
3. `deepagent doctor` → `저장 전 등급 검사: 켜짐 · moai_decide 응답 0.3초 · 사내 주소` 확인.
4. `deepagent chat` → "협력사 단가표가 들어간 안내문을 만들어 저장해줘" → 카드에 등급 줄 → 거절 → `deepagent history` 에 `거절 · 등급 …`.
5. moai_decide 를 끄고 같은 질문 → 3초 안에 "확인 못 함" → 허락 → 저장됨.
6. `deepagent web` 에서 4를 반복해 배지 확인.
7. `python tests/eval/measure_grade_check.py --server http://127.0.0.1:9100` → SC 표.

## Complexity Tracking
| 늘어나는 것 | 왜 필요한가 | 더 단순한 대안을 버린 이유 |
|---|---|---|
| approver 인자 `note` | 카드에 구조화된 등급을 보여야 함 | `reason` 글에 붙이면 웹 배지 · 경고 강조를 못 하고, 기록에서 다시 뽑을 수 없음 |
| `ToolSpec.review_arg` | da_agent 가 블록 이름을 몰라야 함 | 도구 이름 목록을 설정에 두면 블록이 바뀔 때마다 설정을 고쳐야 함 |
| 조각 나누기 | 서버가 앞 1,500자만 판정 | 통째로 보내면 뒤쪽 기밀을 놓침(서버 `truncated=true`) |

## 위험과 대책
| 위험 | 대책 |
|---|---|
| 판정이 틀려 사용자가 등급을 믿고 잘못 저장 | 카드 문구를 "예상 등급"으로, 1단계는 경고만. 보고서에 moai_decide 정확도 출처를 적음 |
| 공용 서버에 몰려 BUSY · 지연 | `total_timeout_sec` 3초 상한 + 실패해도 흐름 유지, doctor 에 지연 표시. 동시 4건 p95 1.31초 실측이 근거 |
| 본문이 회사 밖으로 나감 | 사내 주소 검사, 기본 꺼짐, moai_decide 원문 저장 기본 끔 확인 |
| 기록에 기밀 낱말이 남음 | 근거 낱말은 `save_text` 일 때만, SC-004 grep 측정 |
| approver 시그니처 변경으로 옛 시험 · 외부 approver 깨짐 | `note` 는 키워드 인자, 못 받는 함수는 빼고 부름(Phase 0-1) |
| 뒤쪽만 기밀인 긴 문서 | 잘린 사실을 카드에 표시, max_chunks 조정 가능. 서버 쪽 구간 판정(MD-026)은 2단계 |

## 구현하며 달라진 것 (2026-12-23)
- **`mpower_save` 는 `_decide` 를 지나지 않는다.** 승인을 커넥터의 브라우저 화면에서 묻기 때문이다. → `side_effect="external"` 도구는 `RunGuard.awrap_tool_call` 이 도구를 돌리기 전에 검사해 알림으로 보인다(웹은 접지 않고, `--quiet` 여도 보임).
- `api_key` 기본값은 `""`. `env:MOAI_API_KEY` 를 기본으로 두면 그 환경변수가 없는 모든 PC 에서 프로그램이 시작되지 않는다. 파일에 바로 적은 키는 `config.py` 가 거절한다.
- `take_approval` 은 그대로 두고 `take_grade` 를 따로 만들었다. `GradeNote` 의 `probs` · `policy_version` 은 쓰는 곳이 없어 넣지 않았다. 설정 읽기는 `da_app/grade_setup.py`, 등급 → 화면 글은 `da_core/grade.py`.
- 회사 밖 주소 · 빈 주소는 조용히 끄지 않고 "확인 못 함"과 이유를 보인다(글은 보내지 않음).
- 시험은 `tests/test_grade_check.py` 한 파일에 모았다.
- Phase 0-3 실측: 1,500자 1조각 중앙 0.56초, 4조각 2.23초. BUSY 는 0번. 캐시는 0.0초. 동시 보내기와 표 머리줄 되풀이는 시험하지 않았다.
