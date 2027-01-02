---
type: Spec
title: "DA-052 하던 일 챙기기"
description: deepagent 로 한 일을 이 컴퓨터의 작업 장부에 적어 두고, 안 끝난 일과 되풀이하는 일을 아침에 알림. 보고 지울 수 있음. 기본 켜짐, [기억하기 시작] 을 눌러야 적음.
resource: ../DA-052-work-history-nudge/spec.md
sources:
- id: s1
  resource: ../DA-052-work-history-nudge/spec.md
  title: DA-052-work-history-nudge spec.md
tags:
- 작업 이력
- 안 끝난 일
- 마무리 알림
- 되풀이하는 일
- 작업 장부
- 이어서 하기
- 주간 모음
- 할 일
- 미리 알림
- reminder
- 하던일확인
- 한주정리
- da_worklog
- find_my_work
- work history
- unfinished task
- recurring task detection
---

# 언제 읽나

* 한 일을 기억하거나 다시 보여 주는 기능을 만들 때
* 안 끝난 일 · 되풀이하는 일을 찾는 규칙을 고칠 때
* 실행 기록(DA-008)에 질문 글을 더하고 싶을 때. 더하지 말고 작업 장부를 씀

# 주요 이름

| 이름 | 뜻 |
|---|---|
| `da_worklog` | 작업 장부 · 찾기 규칙 |
| `deepagent work` | 켜기 · 목록 · 지우기 |
| `find_my_work` | 장부에서 찾는 읽기 도구 |
| `하던일확인` · `한주정리` | 레시피 (읽기만) |
| [알림] › [한 일] | 웹에서 보기 · 찾기 · 지우기 |
| `[worklog]` | 설정 |

# 핵심 결정

* 감사 기록에는 질문 글이 없어서 쓸 수 없다. 본인만 읽는 작업 장부를 따로 두고 켤 때 허락받는다.
* 안 끝난 일과 되풀이는 프로그램이 규칙으로 찾는다. 모델은 두 부탁이 같은 일인지만 가린다.
* 뒤에 끝낸 일은 알리지 않는다. 같은 일은 두 번까지만 알린다.
* 결제 · 제출처럼 확인할 수 없는 것은 물음으로만 적는다.
* 미리 알림("내일 3시에 알려줘")은 사용자가 이번에 한 말로만 만든다. 챙김 카드의 [나중에]를 그대로 쓴다.
* 세 번 이어 싫다고 한 종류는 스스로 멈춘다. 허락을 기억해 대신 하지는 않는다.
* 장부를 평소 지시문에 넣지 않는다. 찾는 도구는 두 레시피 안에서만 쓰고, 평소 채팅 · 예약 · MCP 에는 주지 않는다.

# 문서

* [spec](<../DA-052-work-history-nudge/spec.md>) - 검토 결과, 재 본 것, 요구사항 · 성공 기준, 지금 상태(머리말)
* [plan](<../DA-052-work-history-nudge/plan.md>) - 방법 견주기 · 설정 · 고치는 곳 · 위험
* [tasks](<../DA-052-work-history-nudge/tasks.md>) - 작업 목록
* [사용설명서](<../DA-052-work-history-nudge/하던일챙기기_사용설명서_20270102.md>)

# 관련 스펙

* [DA-050 메일 알림과 챙김](<DA-050-mail-watch.md>) - 챙김 바탕. 먼저 있어야 함
* [DA-008 실행 이력](<DA-008-run-history.md>) - 감사 기록. 장부와 섞지 않음
* [DA-011 예약 실행](<DA-011-scheduled-ask.md>) - 되풀이를 예약으로
* [DA-016 사용자 지침](<DA-016-user-memory.md>) - 사람이 쓰는 지침. 장부와 다름
