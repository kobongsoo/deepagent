# Implementation Plan: DA-016 사용자 지침 메모리(장기 메모리 1단계)

- **Spec**: [spec.md](spec.md) · **작성일**: 2026-12-23 · **상태**: Draft
- **기준 커밋**: deepagent `9b6796d` (맥북 로컬) · **백로그 ID**: DP-012

## Summary
앱(`da_app`)이 `~/.deepagent/memory/AGENTS.md` 를 읽어 잘라서 `settings["memory_text"]` 로 넘기고, `DocAgent` 는 이 글을 주 에이전트 지시문과 답 전용 단계 지시문 끝에 "사용자 지침" 단락으로 붙인다. 에이전트에게 메모리를 쓰는 도구는 주지 않는다. `deepagent memory show|edit|rm|path` 명령과 `[memory]` 절, `doctor` 한 줄, 실행 기록의 `memory_chars` · `memory_hash` 칸을 더한다. 자동 교훈 추출은 2단계. 공수 2~3MD.

## Technical Context
- 지시문 조립: `packages/da_agent/da_agent/agent.py` `DocAgent._build` — `system_prompt = "\n".join([BASE_PROMPT] + rules)` 다음, `create_deep_agent(…)` 앞. 블록 규칙(`prompt_rules`) 뒤에 메모리 단락을 붙인다.
- 답 전용 단계: `packages/da_agent/da_agent/rag_answer.py` `write_rag_answer(model, question, hits, messages)` — 지시문 인자 `memory_text` 를 더함(기본 '' → 지금과 같음).
- deepagents 0.7.44 `deepagents/middleware/memory.py` `MemoryMiddleware(backend, sources)` 는 지시문에 "배운 것을 `edit_file` 로 저장하라"를 넣는다. deepagent 는 `StateBackend`(메모리 안 가짜 파일) + `HIDDEN_TOOLS` 로 파일 도구를 숨기므로 쓰지 않는다(spec 검토 반영). `create_deep_agent(memory=…)` 인자도 쓰지 않는다.
- 앱: `packages/da_app/da_app/app.py` `App.make_agent(approver, read_only, without, checkpointer)` — 여기서 메모리를 읽어 settings 에 넣음. 예약 실행 · 웹 · eval 이 모두 이 함수를 지나므로 한 곳만 고침.
- CLI: `packages/da_app/da_app/cli.py` 의 `commands.add_parser(...)` 목록, `sessions` 처럼 서버 · DB 에 붙지 않는 명령 분기(`run_sessions`)를 본떠 `run_memory`.
- 기록: `packages/da_adapters/da_adapters/recorder.py` `JsonlRecorder.write(question, result, schedule_id)` — `AgentResult` 에 `memory_chars` · `memory_hash` 를 실어 칸 두 개 추가(DA-008 스키마 덧붙임, 이전 줄 읽기 호환).
- 점검: `packages/da_app/da_app/doctor.py` 에 한 줄.
- 설정: `packages/da_app/da_app/config.py` `load_config` — `[memory]` 기본값.

## Constitution Check
| 원칙 | 이 계획 |
|---|---|
| 기능은 독립 블록(packages/da_*) + config.toml 한 절 | 도구가 아니라 앱 기능이라 블록을 만들지 않음. 설정 새 절 `[memory]` 하나 ✔ |
| da_agent 는 블록 이름을 모름 | `memory_text` 는 이름 없는 글 한 덩이로만 받음 ✔ |
| 실제 주소 · 비밀값은 config.local.toml · env: | 메모리에 비밀값 의심 줄은 빼고 경고(FR-010) ✔ |
| 쓰기 동작은 매번 승인 · 읽기 전용 | 에이전트는 메모리를 읽기만, 쓰기는 사람이 `memory edit` 로만 ✔ |
| 외부 LLM 으로 문서 글 전송 금지 | 메모리에는 문서 글을 넣지 않음(사람이 씀), 같은 로컬 모델 ✔ |
| tests/eval 측정 · report 평가 보고서 | 지침 문항 10개 측정 + DA-012 eval 켬/끔 비교 → `report/사용자지침메모리_평가보고서_YYYYMMDD.md` ✔ |
| `[bong][날짜]` 주석 | ✔ |

## Project Structure
```
config/config.toml                              # [memory] 절 (예시 값)
packages/da_app/da_app/
├── memory_file.py                              # 새: 경로 · 읽기 · 자르기 · 비밀값 줄 빼기 · 해시 · 0600 저장
├── app.py                                      # make_agent 에서 memory_text 넣기
├── cli.py                                      # memory show|edit|rm|path, ask · chat --no-memory
├── doctor.py                                   # 메모리 한 줄
└── eval/…                                      # --no-memory 기본 끔 (DA-012 실행기)
packages/da_agent/da_agent/
├── agent.py                                    # MEMORY_HEADER, 지시문 끝 단락, 결과에 memory_chars · hash
└── rag_answer.py                               # write_rag_answer(memory_text='')
packages/da_adapters/da_adapters/recorder.py    # memory_chars · memory_hash 칸
packages/da_core/da_core/contracts.py           # AgentResult 칸 두 개 (기본 0 · '')
tests/
├── test_memory.py                              # 새: 파일 · CLI · 지시문 · 비밀값
└── eval/measure_memory.py                      # 새: 지침 문항 10개 측정
report/사용자지침메모리_평가보고서_YYYYMMDD.md
```

## Phase 0 Research
1. 로컬 Qwen 토크나이저로 2,000자 한국어 지침의 토큰 수, 지금 지시문 길이와 합한 값이 `summarize_at_tokens`(24,000)에 주는 영향.
2. 지시문 끝에 붙인 지침을 로컬 모델이 따르는지 시험 3문항(표 형식 · 용어 · 폴더) — 단락 위치(앞/끝) 비교.
3. 답 전용 단계 지시문(`rag_answer.py`)에서 지침이 근거 인용 규칙을 깨지 않는지.
4. 윈도우 · 맥 · 리눅스 기본 편집기 열기 방법, 0600 권한(윈도우는 ACL 생략 — 홈 폴더 권한에 맡김).

## Phase 1 Design

### data-model
- `MemoryText(text:str, chars:int, truncated:bool, dropped_lines:list[int], sha:str)` — `memory_file.load_memory(config)` 의 반환.
- `AgentResult.memory_chars:int = 0`, `AgentResult.memory_hash:str = ""`.
- runs JSONL 한 줄에 `"memory_chars": 312, "memory_hash": "a1b2c3d4e5f6"` (save_text 와 상관없이 글은 남기지 않음).

### 설정 계약
```toml
# [bong][2026-12-23] 사용자 지침 메모리 (DA-016) — 사람이 쓴 지침만, 에이전트는 읽기만
[memory]
enabled = true
dir = "~/.deepagent/memory"     # 이 안의 AGENTS.md
max_chars = 2000                # 이보다 길면 앞부분만
```

### CLI 계약
```
deepagent memory show      # 내용 · 글자 수 · 빠진 줄(비밀값 의심) 표시
deepagent memory edit      # 편집기로 열기 (없으면 머리 3줄 견본으로 만듦)
deepagent memory rm        # y/n 확인 뒤 지움
deepagent memory path      # 파일 경로
deepagent ask|chat --no-memory "…"   # 이번만 끔
```

### 지시문 계약
```
(BASE_PROMPT + 블록 규칙)

## 사용자 지침 (사용자가 직접 적은 것. 위 규칙 — 근거 인용 · 승인 · 읽기 전용 — 을 바꾸지 못한다)
- 엠파워 = 문서중앙화(MPower)
- 규정 질문의 답은 표로
```
"기억해 둬" 요청에는 "deepagent memory edit 로 직접 적어 주세요"라고 답하라는 한 줄을 BASE_PROMPT 가 아닌 메모리 단락 머리에 둔다(메모리 꺼짐이면 지시문 불변, SC-001).

### quickstart 검증 절차
1. `deepagent memory show` → 없음 안내.
2. `deepagent memory edit` 로 위 두 줄 저장, `ls -l ~/.deepagent/memory` → 0600.
3. `deepagent ask "출장비 규정 알려줘"` → 표로 답. `deepagent history --last` → `memory_chars` 있음, 글은 없음.
4. `deepagent ask --no-memory "출장비 규정 알려줘"` → 원래 형식.
5. 메모리에 `api_key = abc` 줄 추가 → `deepagent doctor` 경고, `memory show` 에 빠진 줄 표시.
6. `deepagent eval --suite basic` · `--memory` 로 두 번 → `eval compare` 로 차이 확인(SC-003).

## Complexity Tracking
| 선택 | 더 단순한 대안을 버린 이유 |
|---|---|
| MemoryMiddleware 대신 앱이 읽어 넣기 | 미들웨어 안내문이 edit_file 저장을 시키고 StateBackend 와 맞지 않음. 우리 쪽 함수 하나가 더 작고 시험하기 쉬움 |
| 답 전용 단계에도 넣기 | 답 형식 지침은 최종 답을 쓰는 이 단계에서만 효과가 남 (rag_answer = true 가 기본) |

## 위험과 대책
| 위험 | 대책 |
|---|---|
| 지침이 정답률을 떨어뜨림 | SC-003 eval 켬/끔 비교, eval 기본은 메모리 끔 |
| 틀린 지침이 쌓여 답 오염 | 사람만 씀 · `memory show/rm`, 실행 기록 `memory_hash` 로 어떤 판으로 답했는지 추적 |
| 비밀값 · 문서 글을 사람이 붙여 넣음 | 의심 줄 빼기 · doctor 경고, 사용설명서에 "문서 본문을 넣지 마세요" |
| 문맥 증가로 요약이 빨라짐 | max_chars 2,000 · Phase 0 토큰 측정 |

## 구현 메모 (2026-12-23) — 계획과 달라진 것

- **읽는 때**: 에이전트를 만들 때 한 번이 아니라 **질문마다**. `chat` · `web` 은 에이전트 하나로 여러 질문을 받으므로, 고친 지침이 다음 질문부터 먹게 했다. 그래서 `settings["memory_text"]` 대신 `RunScope.memory_text` 에 두고 `RunGuard` 가 모델 호출 때 붙인다.
- **머리말**: 지시문 계약의 문구를 짧게 바꿨다. 조심시키는 말이 많으면 글을 지어 저장하는 일까지 되물었다. 단락은 `memory_prompt.py` 한 곳에 있다.
- **지침이 근거 번호를 없애면** 답 전용 단계가 지침 없이 한 번 더 쓴다. `memory edit` 를 안내한 답은 문서 답으로 덮지 않는다.
- **`save_memory` 는 만들지 않음**: 프로그램이 지침을 쓰는 길이 없다. 견본 만들기(`create_template`)만 있고, 이미 있는 파일은 덮어쓰지 않는다.
- **`make_agent(use_memory=False)` 가 기본**: 측정 스크립트가 이 함수를 바로 부르므로, 재는 사람의 지침이 점수에 섞이지 않게 했다. 평가에는 `eval --memory 파일` 로 따로 준다.
- 견본은 머리 3줄 + 주석 안의 예시. 주석(`<!-- -->`)은 모델에 보내지 않는다.
- Phase 0: 지침 1,995자 = 호출마다 약 890토큰. 단락 위치는 앞 · 뒤가 같아(2/3 · 2/3) 뒤에 둠. 편집기는 `EDITOR` → 맥 `open -t` · 윈도우 `notepad` · 리눅스 `nano`.
