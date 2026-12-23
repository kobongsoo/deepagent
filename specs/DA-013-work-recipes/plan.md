# Implementation Plan: DA-013 업무 레시피 저장 · 재실행

- **Spec**: [spec.md](spec.md) · **작성일**: 2026-12-22 · **상태**: Draft
- **기준 커밋**: deepagent `dde0c46` (맥북 로컬, 커밋 안 된 작업 포함) · **백로그 ID**: DP-007

## Summary
레시피 = deepagents 형식의 `SKILL.md`(name · description · allowed-tools + 단계). 앱(`da_app/recipes/`)이 레시피를 읽어 `make_agent(allowed_tools=[…], extra_rule=본문)` 으로 **레시피 도구만 가진 에이전트**를 만들고 질문한다. 에이전트 쪽에는 DA-011 의 `read_only` 옆에 `allowed_tools` 이름 필터 하나와, `RunGuard` 의 목록 밖 호출 거부를 더한다. 1단계 공수 4MD (US1 2MD · US2 0.5MD · US3 1MD · 정리 0.5MD). 모델이 스스로 레시피를 고르는 SkillsMiddleware 연결 · 예약 실행 연계는 2단계.

## Technical Context
- **언어**: Python 3.12. 머리말 읽기는 PyYAML(이미 의존성에 있는지 Phase 0 확인, 없으면 deepagents 가 쓰는 파서 재사용).
- **도구 목록 만들기**: `packages/da_agent/da_agent/agent.py` `DocAgent._build` — 블록마다 도구를 모으며 `is_read_only and spec.side_effect != "read"` 면 건너뜀. 같은 자리에 `allowed is not None and spec.name not in allowed` 면 건너뜀을 더한다. `subagent_tools` 도 같은 필터를 거쳐 비면 researcher 를 만들지 않음(기존 `len(subagent_tools) > 0` 조건 그대로).
- **거부**: `packages/da_agent/da_agent/guard.py` `RunGuard.awrap_tool_call` — 생성자에 `allowed:set|None` 을 받아, 목록 밖이면 handler 를 부르지 않고 ToolMessage(거부 문구)를 돌려주고 `ToolCallRecord(ok=False, reason="not_in_recipe")`. 내장 도구(`task` 등 deepagents 가 붙이는 것)는 `HIDDEN_TOOLS` 처리와 맞춰 Phase 0 에서 목록 확정.
- **지시 넣기**: `_build` 의 `rules` 목록 끝에 `RECIPE_RULE.format(name, steps)` — read_only 의 `READ_ONLY_RULE` 을 넣는 자리와 같다.
- **앱**: `packages/da_app/da_app/app.py` `make_agent(approver, …)` 에 `allowed_tools` · `extra_rule` 인자. CLI 는 `cli.py`(`recipe` 하위 명령, chat 의 `/` 명령 처리 — 지금 `/mpower` · `/connect` 를 처리하는 자리, 444행 근처).
- **기록**: `packages/da_adapters/da_adapters/recorder.py` `JsonlRecorder` — `recipe` 칸(선택 인자). DA-011 의 `schedule_id` 를 더한 방식과 같다. `history.py` 표시에 한 줄.
- **(US3) 초안**: 방금 실행의 `RunScope` 도구 호출 기록(이름만)과 질문으로 SKILL.md 글을 만든다. 저장은 앱이 하며 승인(터미널 y/n). DA-004 의 덮어쓰기 없음 저장 함수 재사용 위치는 DA-011 에서 정한 것을 따른다.
- **테스트**: pytest — `tests/test_recipes.py`(새), `tests/test_agent.py`(allowed_tools 필터 · guard 거부 추가). 가짜 모델은 기존 시험의 것을 쓴다.

## Constitution Check
| 원칙 | 이 계획 |
|---|---|
| 독립 블록 + config 한 절 | 도구 블록이 아니라 앱 기능. 설정 새 절 `[recipes]` 하나(dirs · max_bytes) ✔ |
| da_agent 는 블록 이름을 모름 | `allowed_tools` 는 이름 목록을 밖(앱)에서 받기만 함. read_only 와 같은 일반 규칙 ✔ |
| 실제 주소 · 비밀값은 config.local.toml · env: | 레시피 파일에 주소 · 비밀값을 두지 않음. 레시피에 `env:` 글이 있으면 경고 ✔ |
| 쓰기 동작은 매번 승인 · 읽기 전용 원칙 | 쓰기 도구는 레시피 안에서도 interrupt_on 그대로(FR-006). `/recipe save` 의 파일 쓰기도 승인 ✔ |
| 외부 LLM 문서 글 전송 금지 | 같은 로컬 모델 설정, 레시피가 모델 · 주소를 바꾸지 못함 ✔ |
| tests/eval · report | 레시피 실행 일관성 측정(SC-003) · 평가 보고서 · 사용설명서 절 ✔ |
| `[bong][날짜]` 주석 | ✔ |

## Project Structure
```
packages/da_agent/da_agent/
├── agent.py           # settings["allowed_tools"] 필터 · RECIPE_RULE 넣기
└── guard.py           # RunGuard(allowed=…) 목록 밖 호출 거부
packages/da_app/da_app/
├── recipes/
│   ├── __init__.py
│   ├── store.py       # 폴더들에서 SKILL.md 읽기 · 이름 검사 · 지문 · 목록
│   └── draft.py       # (US3) 실행 기록 → SKILL.md 초안
├── app.py             # make_agent(allowed_tools=…, extra_rule=…)
└── cli.py             # recipe list|show|run, chat /recipe …
packages/da_adapters/da_adapters/recorder.py   # recipe 칸
packages/da_app/da_app/history.py              # recipe 표시
config/config.toml                             # [recipes]
config/recipes/주간규정요약/SKILL.md            # 예시(읽기 + hwpx 저장)
config/recipes/규정근거확인/SKILL.md            # 예시(읽기만)
tests/test_recipes.py · tests/test_agent.py
tests/eval/measure_recipes.py                  # SC-003 일관성
report/CLI_사용설명서_*.md
```

## Phase 0: Research
1. deepagents 0.7.44 `SkillsMiddleware` 의 머리말 파서(`_parse_allowed_tools`)를 그대로 불러 쓸 수 있는지(공개 함수인지). 안 되면 같은 규칙(쉼표 글 · 목록)으로 작게 구현.
2. deepagents 가 자동으로 붙이는 도구(`task` · 파일 도구 등)와 `HIDDEN_TOOLS` — allowed 필터 · guard 거부에서 빼야 할 이름 확정.
3. chat 의 `/` 명령 처리와 세션(`--session`, 커밋 전 DA-001 T016) — 레시피 한 번 실행 뒤 원래 에이전트로 돌아오는 방법(에이전트를 따로 만들지, 같은 thread 에 이어 쓸지). 추천: 레시피 실행은 **새 에이전트 · 같은 세션 기록**.
4. PyYAML 의존성 여부.

## Phase 1: Design
### data-model — 레시피 파일
```markdown
---
name: 규정근거확인
description: 사내 규정 질문에 근거 문서와 조항을 함께 답함 (읽기만)
allowed-tools: search_docs, get_document, read_document
---
1. search_docs 로 질문의 규정을 찾는다.
2. 가장 맞는 문서를 read_document 로 열어 해당 조항을 확인한다.
3. 답은 3줄 이내, 근거 번호를 붙인다.
```
### 실행 기록 칸 (runs JSONL, DA-008 스키마에 더함)
```json
{"recipe": {"name": "규정근거확인", "sha": "3fa1c09e2b7d"}, "tool_calls": [{"name": "bash", "ok": false, "reason": "not_in_recipe"}]}
```
### CLI 계약
```
deepagent recipe list
deepagent recipe show <이름>
deepagent recipe run <이름> ["덧붙일 말"]      # 종료 코드 0 · 2(레시피 · 도구 문제)
chat: /recipe list · /recipe run <이름> [말] · /recipe save <이름>
```
### 설정
```toml
[recipes]                    # [bong][2026-12-22] DA-013 업무 레시피
dirs = ["config/recipes", "~/deepagent/레시피"]   # 뒤가 우선
max_bytes = 16384
```
### quickstart (검증 절차)
1. `pytest tests/test_recipes.py tests/test_agent.py`.
2. `deepagent recipe list` → 예시 2개.
3. `deepagent recipe run 규정근거확인 "야근 식대"` → 실행 기록에 recipe 칸, `deepagent history --run …` 에 레시피 이름.
4. `tests/eval/measure_recipes.py` — 레시피 3종 × 5회 도구 집합 비교(SC-003), 목록 밖 호출 흉내 10건(SC-002).

## Complexity Tracking
| 선택 | 이유 | 버린 대안 |
|---|---|---|
| SKILL.md 형식 그대로 | Copilot · Claude · deepagents 스킬과 호환(백로그 메모), 형식 발명 없음 | 자체 YAML 레시피 |
| 사람이 이름으로 실행 | 로컬 모델의 스킬 자동 선택 품질 미검증 | SkillsMiddleware 점진 공개(2단계) |
| 메인 에이전트를 레시피 도구로 새로 만듦 | 하위 에이전트는 부모 middleware 를 물려받지 않아 제한이 두 곳에 필요 | 백로그 안의 하위 에이전트 실행 |
| 도구 필터 + guard 거부 둘 다 | 모델이 목록 밖 이름을 지어내 부르는 경우까지 막음 | 필터만 |

## 위험과 대책
| 위험 | 대책 |
|---|---|
| 레시피 본문이 지시 주입 통로가 됨 | 승인 · 도구 범위 · 호출 상한은 코드 규칙이라 본문으로 못 바꿈. 시험으로 확인(Edge) |
| 레시피 폴더에 남이 둔 파일 | 실행 전 파일 지문 · 경로 표시, 2단계 관리자 정책(DP-011)에서 폴더 잠금 |
| 도구 이름이 바뀌면 레시피가 깨짐 | 실행 전 검사(FR 4번 시나리오)로 바로 알림 |
| 결과 일관성이 기대보다 낮음 | SC-003 측정 뒤 단계 글 쓰는 요령을 설명서에 |

## 구현 메모 (2026-12-23) — 조사 결과와 계획에서 달라진 것

- **머리말 파서**: deepagents 의 것은 비공개 함수이고, 틀린 파일을 로그만 남기고 건너뛴다. 까닭을 보여 줘야 하므로 같은 규칙으로 `recipes/store.py` 에 따로 만들었다. PyYAML 은 이미 깔려 있어 판만 고정했다.
- **자동 도구**: deepagents 가 붙이는 것 중 모델에 보이는 것은 `task`(하위 에이전트) 하나다. 모델에 준 도구가 레시피와 정확히 같도록(SC-001), `allowed-tools` 에 `task` 를 적었을 때만 하위 에이전트를 만든다.
- **레시피 본문은 지시문에만**: 사용자 말로 넣으면 레시피에 적힌 폴더가 "사용자가 말한 폴더"가 되어 색인 승인을 건너뛴다.
- **끄는 것**: 답 전용 단계(`rag_answer`)와 "그만 찾기 · 5문장 이내 · 저장하라" 안내는 레시피의 단계와 부딪혀 쓰지 않는다. 대신 도구 결과 뒤에 "남은 단계를 이어서 하라"를 붙인다.
- **`make_agent(recipe=…)`**: 계획의 `allowed_tools` · `extra_rule` 두 인자 대신 `Recipe` 하나를 받는다. 쓸 도구가 없는 블록은 만들지도 않는다.
- **chat**: 레시피용 에이전트를 새로 만들고 대화 저장소와 근거 장부를 원래 에이전트와 함께 쓴다.
- **예시 레시피**: "주간규정요약"은 `규정요약저장` 으로 바꿨다. 검색에 날짜로 거르는 기능이 없어 "이번 주 바뀐 규정"을 찾을 수 없다.
- **정한 것(스펙의 물음 1)**: 레시피 폴더는 추천대로 둘 다 두고 사용자 폴더가 우선한다. 물음 2(예약 실행)는 2단계에서 정한다.
- **도구 없이 답하기 막기**(정답률을 재다 찾음): 레시피인데 도구를 한 번도 부르지 않고 답하면 `RunGuard` 가 답을 버리고 한 번 되돌린다. 그래도 안 부르면 답 끝에 `[주의]` 를 붙인다. `ask` 의 "먼저 찾기" 확인(`search_first`)은 답 전용 단계에 묶여 있어 레시피에서는 쓰지 못한다.
- **레시피를 아는 답 쓰기 단계**(`[agent] recipe_rag_answer`, 기본 끔): 검색 도구만 쓰는 레시피면 `write_rag_answer` 에 레시피의 단계를 함께 주어 답을 새로 쓴다. 끊기(`cut_draft`)는 레시피에서 늘 끈다. 정답률 0.773 → 0.793 차이 없음이라 켜지 않았다(보고서 10절).
