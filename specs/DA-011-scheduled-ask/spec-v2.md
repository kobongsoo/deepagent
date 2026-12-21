# Feature Specification: 예약 · 반복 질의 실행

- **Feature ID**: DA-011 · **폴더**: `deepagent/specs/DA-011-scheduled-ask/`
- **작성일**: 2026-12-21 · **상태**: Draft v2 (2026-12-21 확인 질문에 추천안대로 답함 — v1: [spec.md](spec.md))
- **기준 커밋**: deepagent `69cb15f` (맥북 로컬, 2026-12-21 확인. 처음 작성은 GitHub 공개판 `9d3c5b3` 기준이며 인용한 코드 위치는 같음)
- **백로그 ID**: DP-005
- **앞 단계**: [DA-001](../DA-001-agent-cli-rag/spec.md) · [DA-004](../DA-004-document-tools/spec.md) · [DA-008](../DA-008-run-history/spec.md)(권장 선행) · **함께 볼 문서**: [plan.md](plan.md) · [tasks.md](tasks.md)
- **입력(백로그 원문 요약)**: 정해진 시간에 질문을 자동 실행하고 결과를 파일로 남긴다(예: 매주 규정 변경 요약). 예약 실행에서는 읽기 도구만 쓰고 쓰기 · 외부 저장은 하지 않는다. 근거: 브리티 코파일럿 Cowork(반복 업무 예약 자동화). 기대 효과: 주간 보고 · 점검 업무 자동화. 구현 방안: `deepagent schedule add/list/rm`, OS 스케줄러(cron · launchd · 작업 스케줄러)에 등록, 결과는 `[tools.create].output_dir` 에 md, guard에서 side_effect=read 도구만 허용. 선행: DP-003 실행 이력과 연계 권장.
- **검토 반영(2026-12-21)**: 조건부 권장, 5MD. **DA-008(실행 이력) 다음 순서.**
  - 승인할 사람이 없는 실행에서 `DocAgent._decide` 는 `approver is None` 이면 쓰기 도구를 모두 거절한다("사용자 승인을 받을 수 없는 실행이라 하지 않았습니다") → **읽기 전용 원칙은 이미 코드에 있다.** 이번에는 여기에 더해 예약 실행에서 쓰기 도구를 아예 모델에 주지 않는다(헛된 호출 · 거절 문구 방지).
  - 결과 md 저장은 에이전트 도구가 아니라 **앱이 한다**. 사용자는 예약을 등록할 때 "이 폴더에 결과 파일을 만든다"에 한 번 승인한다.
  - 문서중앙화(mpower) 도구는 브라우저 허용이 필요한 연결이라 1단계 예약 실행에서는 끈다.
  - 실패 원인 추적은 DA-008 기록(`deepagent history`)으로 본다.

> 이 문서의 화면 예시는 모두 **구현 전에 쓴 예시**이며 실제 결과가 아니다.

## 1. 한눈에 보기

```
$ deepagent schedule add --every "월 09:00" "이번 주 바뀐 규정을 요약해줘"
예약 sch_01 을 만들까요? 매주 월 09:00 · 결과: ~/Documents/deepagent/예약결과/ (y/n) y
등록함: launchd (~/Library/LaunchAgents/com.deepagent.sch_01.plist)

(다음 월요일 09:00)
~/Documents/deepagent/예약결과/sch_01_20261228-0900.md 생성
```

## User Scenarios & Testing

### User Story 1 — 예약 등록 · 자동 실행 · 결과 파일 (Priority: P1)
사용자가 질문과 주기를 주고 등록을 승인하면 OS 스케줄러에 등록되고, 그 시각에 질문이 읽기 도구만으로 실행되어 결과(답 · 근거 목록 · 상태)가 md 파일로 남는다.

**Why this priority**: 이 기능의 전부이자, 주간 보고 자동화의 최소 단위다.

**Independent Test**: 가짜 스케줄러 어댑터 + 가짜 모델로 `schedule run sch_01` 을 직접 실행 → md 파일 생성, 파일에 답 · 근거 · run_id, 쓰기 도구는 모델에 주어지지 않음.

**Acceptance Scenarios**:
1. **Given** 등록된 예약, **When** 정해진 시각, **Then** `예약결과/sch_01_YYYYMMDD-HHMM.md` 가 새로 생긴다(덮어쓰기 없음).
2. **Given** 예약 질문이 "보고서 파일로 만들어줘"처럼 쓰기를 요구, **When** 실행, **Then** 쓰기 도구가 없어 하지 않고, 결과 파일에 "예약 실행은 읽기만 합니다"가 적힌다.
3. **Given** 모델 서버가 꺼져 있음, **When** 실행, **Then** 결과 파일에 상태 `error` 와 이유가 적히고 종료 코드 2, 실행 기록이 남는다.

### User Story 2 — 목록 · 지우기 · 바로 실행 (Priority: P2)
`schedule list` 는 예약마다 주기 · 질문 앞부분 · 마지막 실행 시각 · 상태를, `schedule rm sch_01` 은 등록을 지우고, `schedule run sch_01` 은 지금 한 번 실행한다.

**Why this priority**: 운영에 필요하지만 P1 이 먼저다.

**Independent Test**: 가짜 어댑터로 add 2 · rm 1 · list → 하나만, OS 등록 항목도 하나만.

**Acceptance Scenarios**:
1. **Given** 예약 2개, **When** `rm sch_01`, **Then** OS 스케줄러 항목과 예약 목록에서 모두 사라지고 결과 파일은 남는다.
2. **Given** OS 스케줄러에서 사용자가 항목을 직접 지움, **When** `list`, **Then** 그 예약에 "OS 등록 없음" 표시.

### User Story 3 — 윈도우 작업 스케줄러 (Priority: P3)
윈도우에서 같은 명령이 작업 스케줄러(schtasks)에 등록된다.

**Why this priority**: 고객 PC에 윈도우가 많지만, 맥 · 리눅스로 먼저 검증한 뒤 붙인다(DA-003 과 같은 순서).

**Independent Test**: 윈도우 실기에서 add → `schtasks /Query` 에 항목, 지정 시각 실행 결과 파일.

### Edge Cases
- PC가 꺼졌거나 잠자기였던 시각 → 1단계는 건너뛴다(밀린 실행 없음). `list` 에 "지난 실행 없음"으로 보인다.
- 앞 실행이 아직 도는 중에 다음 시각 → 겹쳐 돌리지 않고 건너뛰며 기록.
- 결과 폴더가 없음 → 등록 때 승인받은 폴더이므로 만들어 저장.
- 질문에 줄바꿈 · 따옴표 → OS 등록 명령에는 질문을 넣지 않고 예약 ID만 넣는다(질문은 예약 파일에).
- `[trace].save_text=false` 여도 결과 md 에는 답이 들어간다(사용자가 결과를 원해 등록함). 실행 기록 파일에는 지금처럼 글이 없다.
- 설정을 바꾼 뒤 실행 → 실행 시점의 설정을 쓴다.

## Requirements

### Functional Requirements
- **FR-001**: 사용자는 질문 · 주기(매일/매주 요일/매월 일 + 시각)를 주고 예약을 등록할 수 있어야 하며, 등록 전에 결과 폴더와 함께 승인해야 한다.
- **FR-002**: 시스템은 예약 실행에서 side_effect가 read인 도구만 모델에 줘야 하며, approver 없이 실행해야 한다.
- **FR-003**: 시스템은 예약 실행에서 문서중앙화 연결이 필요한 도구를 꺼야 한다(1단계).
- **FR-004**: 시스템은 실행마다 결과(질문 · 답 · 근거 목록 · 상태 · run_id · 시각)를 새 md 파일로 저장해야 하며 덮어쓰지 않아야 한다.
- **FR-005**: 시스템은 예약 실행도 실행 기록(JsonlRecorder)에 남기고, 예약 ID를 함께 적어야 한다.
- **FR-006**: 사용자는 예약 목록을 보고, 지우고, 바로 실행할 수 있어야 한다.
- **FR-007**: OS 스케줄러에 넣는 명령에는 예약 ID만 넣고 질문 글 · 비밀값을 넣지 않아야 한다.
- **FR-008**: 같은 예약이 겹쳐 실행되지 않아야 한다.

### Key Entities
- **예약**: ID · 질문 · 주기 · 결과 폴더 · 만든 시각 · OS 등록 방식 · 마지막 실행(시각 · 상태 · run_id).
- **결과 파일**: 예약 ID · 실행 시각 이름의 md.

## Success Criteria
- **SC-001**: 맥(launchd) · 리눅스(cron)에서 1분 뒤 예약 → 결과 파일 생성 확인(각 3회).
- **SC-002**: 예약 실행에서 모델에 주어진 도구 목록에 쓰기 도구 0개(시험으로 확인).
- **SC-003**: 쓰기를 요구하는 예약 질문 5개에서 새 파일이 결과 폴더 밖에 0개.
- **SC-004**: `rm` 뒤 OS 스케줄러에 남은 항목 0개.

## Assumptions
- 한 PC 한 사용자, PC가 켜져 있을 때만 돈다.
- 결과는 파일로만 남긴다(메일 · 메신저 알림은 범위 밖).
- 주기 표현은 단순 형식(매일 · 매주 요일 · 매월 일 + 시각)만. cron 식 직접 입력은 하지 않는다.

## Clarifications (2026-12-21 확정)

- 결과 폴더는 **`[tools.create].output_dir` 아래 `예약결과/`** (`[schedule].output_dir` 가 비었을 때의 기본값). (질문 1, 추천안)
- 문서중앙화 문서 예약 요약은 **1단계에서 제외**. 커넥터 연결 유지 방식은 2단계 스펙에서 따로 정한다. (질문 2, 추천안)

남은 [NEEDS CLARIFICATION]: 없음
