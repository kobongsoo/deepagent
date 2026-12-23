# Feature Specification: 업무 레시피 저장 · 재실행 (허용 도구 제한)

- **Feature ID**: DA-013 · **폴더**: `deepagent/specs/DA-013-work-recipes/`
- **작성일**: 2026-12-22 · **상태**: 1단계 구현 끝 (2026-12-23, US1 ~ US3). SC-001 ~ 005 충족 — 평가 보고서(공개하지 않음). 답 정답률은 `ask` 보다 낮음(0.766 대 0.836, 덧붙임 때문). 도구를 쓰지 않고 답을 지어내던 빈틈은 막음(보고서 9절). 레시피를 아는 답 쓰기 단계는 만들었으나 차이 없음이라 끔(10절). 2단계 가운데 예약 실행 · 웹 화면은 2026-12-24 구현 · 확인(보고서 11절), 윈도우도 확인. 남은 것: 리눅스 확인, 모델이 레시피 고르기(정답률을 먼저 재야 함)
- **기준 커밋**: deepagent `dde0c46` (맥북 로컬, 2026-12-22 확인 — 커밋 안 된 작업 포함)
- **백로그 ID**: DP-007
- **앞 단계**: [DA-001](../DA-001-agent-cli-rag/spec.md) · [DA-004](../DA-004-document-tools/spec.md) · [DA-009](../DA-009-hwpx-create/spec-v3.md) · [DA-011](../DA-011-scheduled-ask/spec.md) · **함께 볼 문서**: [plan.md](plan.md) · [tasks.md](tasks.md)
- **입력(백로그 원문 요약)**: 자주 하는 일을 목적 · 허용 도구 · 단계로 적은 레시피로 저장하고 이름으로 다시 실행한다. 레시피에 없는 도구는 쓰지 못하게 막는다. 근거: 네이버 EASY(자연어 → 워크플로 → 검토 · 승인 → 배포 · 버전관리), 알리 · 패브릭스 에이전트 빌더, MS Copilot Cowork 스킬(.md 업로드 · 공유), Gemini Enterprise 재사용 스킬, Claude Cowork 스킬 조직 공유 → .md 스킬 형식으로 맞추면 deepagents skills 와 호환. 기대 효과: 반복 업무를 코드 없이 묶음, 결과 일관성. 구현 방안: config/recipes/*.md, chat /recipe save · run, guard 에서 허용 도구 밖 호출 거부, deepagents 하위 에이전트로 실행.
- **검토 반영(2026-12-22)**: 조건부 권장, **6MD → 1단계 4MD**.
  - 레시피 코드 · `config/recipes` 는 아직 없다.
  - 설치된 deepagents 0.7.44 에 `SkillsMiddleware` 가 있고, 스킬 파일(`SKILL.md`) 머리말의 `name` · `description` · `allowed-tools` 를 읽는다(`deepagents/middleware/skills.py`). → **레시피 파일 형식을 SKILL.md 그대로** 쓴다. 새 형식을 만들지 않는다.
  - 다만 모델이 스스로 스킬을 고르는 방식(점진 공개)은 4B~35B 로컬 모델에서 검증 전이다. → **1단계는 사람이 이름으로 부르는 실행만**. 모델 자동 선택은 2단계.
  - 허용 도구 제한은 예약 실행의 `settings["read_only"]`(DA-011, `da_agent/agent.py` `_build` 에서 도구를 아예 모델에 주지 않음)와 같은 방식으로 **이름 목록 필터**를 더하고, `RunGuard.awrap_tool_call` 에서 한 번 더 거부한다(이중 안전).
  - 하위 에이전트로 실행하는 안은 버린다 — 하위 에이전트는 부모 middleware 를 물려받지 않아(guard.py 머리 주석) 제한을 두 곳에 걸어야 한다. 메인 에이전트를 레시피 도구만으로 만든다.
  - 쓰기 도구(create_document · mpower_save)는 레시피에 있어도 **매번 승인**을 받는다(지금 규칙 그대로).

> 이 문서의 화면 예시는 모두 **구현 전에 쓴 예시**이며 실제 결과가 아니다.

## 1. 한눈에 보기

```
config/recipes/주간규정요약/SKILL.md
---
name: 주간규정요약
description: 이번 주 바뀐 사내 규정을 찾아 요약하고 한글 파일로 저장
allowed-tools: search_docs, get_document, read_document, create_document
---
1. search_docs 로 "개정" · "변경" 이 든 이번 주 문서를 찾는다.
2. 찾은 문서마다 바뀐 조항을 한 줄씩 정리한다.
3. 결과를 "주간규정요약_YYYYMMDD.hwpx" 로 저장한다(저장 전 승인).

$ deepagent recipe run 주간규정요약
레시피 주간규정요약 — 쓸 수 있는 도구: search_docs · get_document · read_document · create_document
… (search_docs 2회, read_document 3회)
create_document 주간규정요약_20261222.hwpx 를 저장할까요? (y/n) y
```

## User Scenarios & Testing

### User Story 1 — 이름으로 레시피 실행 · 허용 도구 밖은 거부 (Priority: P1)
사용자가 `deepagent recipe run 이름 [덧붙일 말]` 또는 chat 에서 `/recipe run 이름` 을 치면, 레시피 파일의 단계가 에이전트 지시로 들어가고 **레시피에 적힌 도구만** 모델에 주어진 채 실행된다. 목록 밖 도구를 부르면 거부된다.

**Why this priority**: 반복 업무를 같은 순서 · 같은 도구로 돌리는 핵심 가치이자 '허용 도구 밖 거부'라는 안전 약속이다.

**Independent Test**: 가짜 모델(정해진 순서로 도구를 부르는) + 레시피(search_docs 만 허용) → 모델 요청의 tools 목록에 search_docs 하나, 가짜 모델이 bash 를 부르면 guard 가 거부 문구로 돌려주고 실행 기록에 `recipe` · 거부 1.

**Acceptance Scenarios**:
1. **Given** 레시피 `allowed-tools: search_docs, read_document`, **When** `recipe run 주간규정요약`, **Then** 모델에 주는 도구가 이 두 개뿐이다(researcher 하위 에이전트도 같은 범위).
2. **Given** 모델이 목록 밖 `bash` 를 부름(목록을 우회한 호출 흉내), **When** 실행, **Then** 도구는 실행되지 않고 "레시피 주간규정요약 에서 쓸 수 없는 도구: bash" 가 도구 결과로 돌아간다.
3. **Given** 레시피에 `create_document`, **When** 저장 단계, **Then** 지금처럼 저장 전 승인을 묻는다(레시피가 승인을 건너뛰게 하지 않음).
4. **Given** `allowed-tools` 에 `[tools].enabled` 에 없는 도구, **When** 실행, **Then** 시작하지 않고 "레시피 도구 mpower_save 가 꺼져 있음 — config 의 [tools].enabled 확인" 과 종료 코드 2.
5. **Given** chat 중, **When** `/recipe run 주간규정요약`, **Then** 그 한 번만 레시피 범위로 돌고, 다음 질문은 원래 도구 전체로 돌아온다.

### User Story 2 — 레시피 목록 · 보기 (Priority: P2)
`deepagent recipe list` 는 이름 · 설명 · 허용 도구 · 쓰기 도구 포함 여부를, `recipe show 이름` 은 파일 내용을 보인다. 깨진 파일은 목록에 "읽지 못함: 이유" 로 보인다.

**Why this priority**: 운영에 필요하지만 P1 이 먼저다.

**Independent Test**: 레시피 2개 + 깨진 1개 → list 3줄(하나는 오류), show 결과가 파일과 같음.

### User Story 3 — 방금 한 일을 레시피로 저장 (Priority: P3)
chat 에서 질문 하나를 마친 뒤 `/recipe save 이름` 을 치면, 방금 실행에서 **실제로 부른 도구 목록**과 질문을 바탕으로 SKILL.md 초안을 만들어 보여 주고, 사용자가 승인하면 레시피 폴더에 새 파일로 쓴다(덮어쓰기 없음).

**Why this priority**: 백로그의 `/recipe save` 이지만 파일을 쓰는 동작이라 승인 흐름이 필요하고, 손으로 레시피를 쓰는 것으로도 P1 가치는 나온다.

**Independent Test**: 가짜 실행 기록(search_docs · read_document) → 초안 allowed-tools 가 그 두 개, 거절하면 파일 없음, 같은 이름이 있으면 거부.

**Acceptance Scenarios**:
1. **Given** 방금 실행이 search_docs 1회 · read_document 2회, **When** `/recipe save 숙박비확인`, **Then** 초안 `allowed-tools: search_docs, read_document` 와 단계 한 줄(질문)을 보여 주고 저장 승인을 묻는다.
2. **Given** 같은 이름 레시피가 있음, **When** save, **Then** 쓰지 않고 다른 이름을 묻는다.

### Edge Cases
- 레시피 이름에 `/` · `..` · 숨김 파일 이름 → 거부(폴더 밖 쓰기 방지).
- `allowed-tools` 가 비었거나 없음 → 레시피로 인정하지 않음(전 도구 허용으로 넘어가지 않음).
- 레시피 단계 글에 "승인 없이 저장하라" 같은 문구 → 승인 규칙은 코드에 있으므로 무시됨(시험으로 확인).
- 예약 실행(DA-011)에서 레시피 → 1단계 범위 밖. 2단계에서 읽기 도구만 있는 레시피만 허용.
- 문서중앙화 도구가 든 레시피를 연결 없이 실행 → 기존 "연결 필요" 안내 그대로.
- 레시피 파일 크기 상한(기본 16KB) 초과 → 읽지 않음.

## Requirements

### Functional Requirements
- **FR-001**: 레시피 파일은 `<레시피 폴더>/<이름>/SKILL.md`, YAML 머리말 `name` · `description` · `allowed-tools`(쉼표 글 또는 목록) + 본문(단계)이다. deepagents SKILL.md 와 같은 형식이다.
- **FR-002**: 레시피 폴더는 설정 `[recipes].dirs`(기본 `["config/recipes", "~/deepagent/레시피"]`), 같은 이름이면 뒤 폴더가 이긴다.
- **FR-003**: `deepagent recipe list | show 이름 | run 이름 [덧붙일 말]` 과 chat `/recipe list | run 이름 | save 이름` 을 제공한다.
- **FR-004**: 실행할 때 메인 · 하위 에이전트에 `allowed-tools` 에 있는 도구만 준다(`settings["allowed_tools"]`).
- **FR-005**: 목록 밖 도구 호출은 guard 에서 실행 전에 거부하고 거부 문구를 도구 결과로 돌려준다.
- **FR-006**: 쓰기 도구는 레시피 안에서도 매번 승인(기존 interrupt_on 그대로).
- **FR-007**: 레시피 본문은 시스템 지시의 한 절로 넣되 기존 규칙(BASE_PROMPT · 블록 규칙) 뒤에 둔다. 본문 길이 상한 4,000자.
- **FR-008**: 실행 기록(DA-008 runs JSONL)에 `recipe`(이름 · 파일 지문 sha256 앞 12자) 칸을 남긴다. 거부한 호출은 tool_calls 에 `ok: false, reason: not_in_recipe`.
- **FR-009**: (P3) `/recipe save` 는 초안을 보여 주고 승인 뒤 새 파일로만 쓴다. 덮어쓰기 없음.
- **FR-010**: 이름 검사 — 한글 · 영문 · 숫자 · `-` · `_` 만, 64자 이하.

### Key Entities
- **레시피**: 이름 · 설명 · 허용 도구 목록 · 단계 본문 · 파일 경로 · 지문.
- **레시피 실행**: run_id · 레시피 이름 · 지문 · 덧붙인 말 · 거부한 호출 수.

## Success Criteria
- **SC-001**: 레시피로 실행하면 모델 요청의 tools 목록이 허용 도구와 정확히 같다(레시피 5종 × 3회, 15/15).
- **SC-002**: 목록 밖 도구 호출 흉내 10건 → 실행된 도구 0, 거부 기록 10.
- **SC-003**: 같은 레시피를 같은 질문 범위로 5회 실행 → 부른 도구 종류 집합이 5회 같다(실제 8085, 레시피 3종). (일관성 목표, 잠정)
- **SC-004**: 쓰기 도구가 든 레시피 5회 실행에서 승인 없이 생긴 파일 0.
- **SC-005**: 레시피 없이 쓰는 기존 ask · chat 회귀 0(기존 시험 전부 통과).

## Assumptions
- 첫 레시피 업무는 '주간 규정 요약'(DA-011 예시와 같음)과 '규정 질문 → 근거 확인'(읽기만) 두 개로 시험한다.
- 레시피 공유(조직 배포)는 파일 복사로 한다. 서명 · 버전 관리는 2단계(관리자 정책 DP-011 과 함께).
- 레시피 안에서도 [agent] 호출 상한(max_model_calls 등)은 그대로다.

## [NEEDS CLARIFICATION]
1. 레시피 폴더 기본값: 저장소 `config/recipes`(예시 · 배포용)와 사용자 폴더 `~/deepagent/레시피`(개인용) 둘 다 둘지? (추천: 둘 다, 사용자 폴더가 우선)
2. 2단계에서 예약 실행과 묶을 때, 쓰기 도구가 든 레시피는 예약에서 아예 거부할지(추천) 쓰기 도구만 빼고 돌릴지?
