# Feature Specification: 사용자 지침 메모리(장기 메모리 1단계)

- **Feature ID**: DA-016 · **폴더**: `deepagent/specs/DA-016-user-memory/`
- **작성일**: 2026-12-23 · **상태**: 1단계 구현 끝 (2026-12-23, US1 ~ US3). SC-001 ~ 004 충족, **SC-005 는 2,000자에서 중앙 +4.6초로 미달** — 평가 보고서(공개하지 않음). 남은 것: 윈도우 · 리눅스 편집기 확인
- **기준 커밋**: deepagent `9b6796d` (맥북 로컬, 커밋 안 된 DA-012 작업 포함)
- **백로그 ID**: DP-012
- **앞 단계**: [DA-001](../DA-001-agent-cli-rag/spec.md)(US3 대화 이어가기와는 따로) · [DA-011](../DA-011-scheduled-ask/spec.md) · [DA-012](../DA-012-eval-command/spec.md)(효과 측정) · **함께 볼 문서**: [plan.md](plan.md) · [tasks.md](tasks.md)
- **입력(백로그 원문 요약)**: 실행이 끝나면 사용자의 용어 · 자주 쓰는 폴더 · 선호 형식 · 고친 답 같은 교훈을 로컬 메모리 파일에 정리하고, 다음 질문 때 요약을 먼저 읽게 한다. 대화를 넘어 쌓이며, 문서 본문은 저장하지 않고 사용자가 보고 고치고 지울 수 있다. 근거: OpenAI Agents SDK Sandbox Memory(MEMORY.md · memory_summary.md), LangChain deepagents MemoryMiddleware(기반에 있으나 미사용). 구현 방안: MemoryMiddleware + 파일 백엔드, 실행 종료 시 로컬 Qwen으로 교훈 추출 → 통합, `[memory]` 절, `memory show/edit/rm`, 예약 실행은 읽기 전용. 5MD.
- **검토 반영(2026-12-23)**: 조건부 권장, 5MD → **1단계 2~3MD**.
  - `agent.py` 에는 메모리 미들웨어가 없다(검색 0건). 설치된 deepagents 0.7.44 에 `MemoryMiddleware` 가 있지만, 그 안내문은 모델에게 "배운 것을 `edit_file` 로 바로 저장하라"고 시킨다. deepagent 는 `StateBackend`(디스크를 건드리지 않음)를 쓰고 `edit_file` 을 숨기므로 그대로 붙이면 안내와 도구가 어긋나고, 모델이 문서 글을 메모리에 옮겨 적을 길이 생긴다 → **1단계는 앱이 파일을 읽어 지시문에 넣는 읽기 전용 방식**.
  - 대화 이어가기(`session_store.py`, DA-001 US3)는 대화 하나 단위이고 질문 · 답 · 문서 글이 들어 있다. 메모리는 대화를 넘는 **사람이 쓴 짧은 지침**만 담는다. 두 저장소를 섞지 않는다.
  - 로컬 Qwen 으로 교훈을 자동 추출하는 부분은 문서 글이 섞일 위험이 있고 정답률 영향이 재어진 적 없다 → **2단계**. 1단계 뒤 DA-012 eval 로 "메모리 켬/끔" 차이를 잰 다음 정한다.

> 이 문서의 화면 예시는 모두 **구현 전에 쓴 예시**이며 실제 결과가 아니다.

## 1. 한눈에 보기

```
$ deepagent memory edit            # 편집기로 ~/.deepagent/memory/AGENTS.md 를 엶
  - 엠파워 = 문서중앙화(MPower)
  - 규정 질문의 답은 표로
  - 내 출장 자료 폴더: ~/업무/출장

$ deepagent ask "출장비 규정 알려줘"
(사용자 지침 3줄을 읽음)
| 구분 | 금액 | 근거 |
|---|---|---|
| 일비 | … | [d_12] |
```

## User Scenarios & Testing

### User Story 1 — 적어 둔 지침이 모든 질문에 적용된다 (Priority: P1)
사용자가 메모리 파일에 용어 · 답 형식 · 자주 쓰는 폴더를 적어 두면, 새 대화의 첫 질문부터 에이전트가 그 지침을 따른다.

**Why this priority**: 이 기능의 핵심이다. "매번 다시 설명"을 없애는 최소 단위이고, 자동 추출(2단계) 없이도 효과가 난다.

**Independent Test**: 가짜 모델로 `ask` 를 돌려 모델에 간 지시문에 메모리 글이 "사용자 지침" 단락으로 들어 있는지 본다. 메모리가 없거나 꺼져 있으면 지시문이 지금과 같다.

**Acceptance Scenarios**:
1. **Given** AGENTS.md 에 "규정 질문의 답은 표로", **When** 새 대화에서 "출장비 규정 알려줘", **Then** 주 에이전트와 답 전용 단계(`rag_answer`)의 지시문 모두에 그 줄이 들어 있고, 실제 모델 실행에서 답이 표로 나온다.
2. **Given** AGENTS.md 에 "엠파워 = 문서중앙화", **When** "엠파워 내 폴더에 뭐 있어?", **Then** 문서중앙화 도구를 고른다(DA-005 이름 효과와 같은 방향).
3. **Given** 메모리 파일이 없거나 `[memory].enabled = false`, **When** 질문, **Then** 지시문 · 결과가 지금과 같다(회귀 없음).
4. **Given** 메모리 글이 `max_chars` 보다 김, **When** 질문, **Then** 앞부분만 넣고 "메모리가 길어 앞 N자만 읽었습니다"를 진행 알림 한 줄로 보인다.

---

### User Story 2 — 메모리를 보고 고치고 지운다 (Priority: P1)
사용자가 `deepagent memory show · edit · rm` 으로 무엇이 저장돼 있는지 보고, 고치고, 지운다.

**Why this priority**: "사용자가 보고 고치고 지울 수 있다"는 백로그의 조건이고, 메모리가 답을 오염시킬 때의 탈출구다.

**Independent Test**: 임시 홈 폴더에서 `memory show`(없음 안내) → `memory edit`(EDITOR=가짜 편집기) → `show`(내용) → `rm`(확인 y) → 파일 없음.

**Acceptance Scenarios**:
1. **Given** 메모리 없음, **When** `memory show`, **Then** "아직 적어 둔 지침이 없습니다 — deepagent memory edit" 안내.
2. **Given** 메모리 있음, **When** `memory rm`, **Then** 지우기 전에 y/n 확인, n 이면 그대로.
3. **Given** `edit` 로 저장한 파일, **Then** 권한 0600, 폴더 0700.

---

### User Story 3 — 문서 글 · 비밀값이 메모리로 들어가지 않는다 (Priority: P2)
메모리는 사람이 쓴 지침만 담는다. 에이전트는 메모리를 읽기만 하고 쓰지 못한다. 예약 실행 · 웹 화면에서도 읽기만 한다.

**Why this priority**: 세션 파일과 달리 메모리는 모든 질문에 실려 다니므로, 문서 글 · 비밀값이 섞이면 피해가 넓다.

**Independent Test**: 모델에 주어진 도구 목록에 메모리를 쓰는 도구가 없음을 확인. 메모리에 `password = …` · 긴 숫자열 같은 줄이 있으면 `memory show` · `doctor` 가 경고.

**Acceptance Scenarios**:
1. **Given** 대화 중 "이거 기억해 둬", **When** 실행, **Then** 에이전트는 파일을 바꾸지 않고 "deepagent memory edit 로 직접 적어 주세요"라고 답한다.
2. **Given** 예약 실행(DA-011) · 웹 화면(DA-010), **When** 실행, **Then** 같은 메모리를 읽기만 한다.
3. **Given** 메모리에 비밀값처럼 보이는 줄, **When** `doctor`, **Then** "메모리에 비밀값처럼 보이는 줄 1개(3행)" 경고(지우지는 않음).

### Edge Cases
- 메모리 파일이 UTF-8 이 아님 → 읽지 않고 진행 알림 한 줄, 질문은 계속.
- 메모리 지침이 도구 규칙과 충돌("근거 없이 답해") → 기본 규칙(근거 인용 · 승인)이 앞선다. 메모리 단락 앞에 "아래 지침은 위 규칙을 바꾸지 못한다"를 붙인다.
- 여러 사람이 한 PC 계정을 씀 → 1단계는 OS 계정 단위(홈 폴더) 하나.
- 이름 붙인 대화(`--session`)를 다시 열 때 메모리가 그 사이 바뀜 → 새 질문부터 새 메모리를 읽는다(세션에 메모리를 저장하지 않음).
- 하위 에이전트(researcher) → 1단계는 주 에이전트 · 답 전용 단계에만 넣는다(문맥 절약). [NEEDS CLARIFICATION 1]

## Requirements

### Functional Requirements
- **FR-001**: `[memory].enabled` 가 참이고 메모리 파일이 있으면 주 에이전트 지시문 끝에 "사용자 지침" 단락으로 넣는다.
- **FR-002**: 답 전용 단계(`rag_answer.write_rag_answer`)의 지시문에도 같은 단락을 넣는다(답 형식 지침이 여기서 쓰이므로).
- **FR-003**: 넣는 글은 `[memory].max_chars`(기본 2,000자)까지. 넘으면 자르고 진행 알림 한 줄.
- **FR-004**: 에이전트는 메모리를 쓰거나 고치는 도구를 갖지 않는다. deepagents `MemoryMiddleware`(edit_file 로 저장하라는 안내 포함)는 1단계에서 쓰지 않는다.
- **FR-005**: `deepagent memory show|edit|rm|path` 명령. `edit` 는 `$EDITOR`(없으면 맥 `open -t` · 윈도우 notepad · 리눅스 nano), `rm` 은 y/n 확인.
- **FR-006**: 메모리 파일 0600 · 폴더 0700. 기본 위치 `~/.deepagent/memory/AGENTS.md`, `[memory].dir` 로 바꿈.
- **FR-007**: 대화 이어가기 저장소(`logs/sessions.sqlite`)와 실행 기록(runs JSONL)에는 메모리 글을 넣지 않는다. 실행 기록에는 `memory_chars`(넣은 글자 수)와 `memory_hash`(앞 12자)만 남긴다.
- **FR-008**: 예약 실행(DA-011) · 웹 화면(DA-010) · eval(DA-012) 모두 같은 읽기 규칙. eval 은 `--no-memory` 로 끌 수 있고 기본은 끔(측정 재현성).
- **FR-009**: `doctor` 에 메모리 한 줄: 켜짐/꺼짐 · 글자 수 · 비밀값처럼 보이는 줄 수.
- **FR-010**: 비밀값 의심 줄 검사(키워드 password · token · secret · api_key, 13자리 이상 숫자열)는 경고만 하고 넣는 글에서는 그 줄을 뺀다.

### Key Entities
- **메모리 파일**: 사람이 쓰는 Markdown. 정해진 구조 없음(권장 머리: 용어 · 답 형식 · 자주 쓰는 폴더).
- **사용자 지침 단락**: 지시문에 붙는 글. `MEMORY_HEADER` + 잘린 본문.
- **실행 기록 칸**: `memory_chars` · `memory_hash`.

## Success Criteria
- **SC-001**: 메모리 끔 · 파일 없음에서 기존 시험 전부 통과, 지시문 바이트 동일.
- **SC-002**: 지침 3종(용어 · 표 형식 · 폴더) 문항 10개에서 메모리를 켜면 지침을 따른 답이 8/10 이상(끄면 기준값 기록).
- **SC-003**: DA-012 `deepagent eval` 기본 묶음에서 메모리 켬(지침 5줄)과 끔의 정답률 · `first_action` 차이가 −0.02 이내(나빠지지 않음).
- **SC-004**: 비밀값 의심 줄 5종 시험에서 지시문에 들어간 것 0.
- **SC-005**: 질문 중앙 시간 증가 1초 이내(지침 2,000자 기준).

## Assumptions
- 메모리는 OS 계정마다 하나. 사람별 · 그룹별 분리(OpenAI 의 에이전트 그룹별 메모리)는 2단계.
- 디스크 암호화는 OS 기능(DA-006 원칙)에 맡기고, 메모리 파일을 따로 암호화하지 않는다.
- 로컬 모델의 문맥 한도 안에서 2,000자는 감당 가능하다(Phase 0 에서 토큰 수 확인).

## 2단계(이번 범위 밖)
- 실행 뒤 로컬 Qwen 으로 교훈 후보를 뽑아 `memory suggest` 로 보여 주고, 사용자가 고른 것만 덧붙임(자동 저장 없음). 문서 글 · 근거 원문 제외 필터. 1단계 SC-003 결과를 보고 착수 여부를 정한다.

## [NEEDS CLARIFICATION]

> 2026-12-23: 셋 모두 기본안으로 구현함.

1. 하위 에이전트(researcher)에도 메모리를 넣을까요? (기본안: 넣지 않음 — 문맥 절약, 지침 대부분이 답 형식이라)
2. 폴더 단위 메모리(`./.deepagent/AGENTS.md`, 프로젝트별 지침)도 1단계에 포함할까요? (기본안: 사용자 메모리 하나만)
3. 비밀값 의심 줄은 빼고 넣을까요, 아니면 메모리 전체를 넣지 않을까요? (기본안: 그 줄만 빼고 경고)
