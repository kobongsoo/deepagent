---
type: Spec
title: "DA-036 에이전트 대량 열람 · 이상 시간대 확인"
description: 문서 전체를 여는 도구 앞에서 오늘 열람 수와 근무 시간을 보고, 문턱을 넘거나 근무 시간 밖이면 기존 승인 흐름으로 사람에게 한 번 확인받음.
resource: ../DA-036-read-volume-guard/spec.md
sources:
- id: s1
  resource: ../DA-036-read-volume-guard/spec.md
  title: DA-036-read-volume-guard spec.md
tags:
- 대량 열람
- 열람 문턱
- 하루 열람 수
- 근무 시간 밖
- 새벽 실행
- 사람 확인
- 유출 방지
- 계정 도용
- 인젝션 대량 읽기
- read volume
- bulk read guard
- off-hours access
- exfiltration
- human confirmation
---

# 언제 읽나

* 에이전트가 문서를 너무 많이 읽거나 새벽 · 주말에 읽을 때 왜 확인 카드가 뜨는지 볼 때
* `[guard.volume]` 설정(문턱 · 근무 시간 · 예약 예외)을 정할 때
* 읽기 도구가 승인 흐름(`interrupt_on`)을 타는 방식을 볼 때
* 실행 기록의 `volume` 칸이나 `deepagent history --volume` 을 볼 때

# 핵심 결정

* 문서 전체를 여는 도구(`get_document` · `read_document` · `mpower_read`)만 센다. 검색 결과 조각은 1단계에서 세지 않는다.
* 같은 날 같은 문서는 한 번으로 센다. 문서는 해시로만 남기고 이름 · 경로 글은 남기지 않는다.
* 확인은 새 화면 없이 기존 승인 흐름으로 묻는다. 질문 하나에 한 번만 묻고, 거절하면 그 질문의 남은 열람을 모두 거절한다.
* 물어볼 사람이 없는 실행(예약 등)은 문턱을 넘으면 거절한다.
* 하루 수는 이 컴퓨터 안 SQLite 한 파일에 센다. 셀 수 없으면 묻는 쪽으로 처리한다.
* 기본은 꺼짐. 문턱은 보안 담당과 정해 관리자 정책 `[fixed]` 로 잠근다.
* 등급별(S/C) 문턱과 MCP 서버 경로는 2단계다.

# 문서

* [spec](<../DA-036-read-volume-guard/spec.md>) - 무엇을 왜 만드는지, 요구사항 · 성공 기준, 지금 상태(머리말)
* [plan](<../DA-036-read-volume-guard/plan.md>) - 결정과 고치는 곳
* [tasks](<../DA-036-read-volume-guard/tasks.md>) - 작업 목록

# 관련 스펙

* [DA-008 실행 이력(감사 로그) 조회](<DA-008-run-history.md>) - 승인 결정 칸, 글 내용 저장 기본 끔
* [DA-011 예약 · 반복 질의 실행](<DA-011-scheduled-ask.md>) - 읽기 전용, 물어볼 사람 없음
* [DA-014 관리자 잠금 정책 파일](<DA-014-policy-lock.md>) - `[fixed]` 로 문턱 잠금
* [DA-018 문서 보안 등급 확인 도구 (moai_decide 연계)](<DA-018-document-grade-tool.md>) - 2단계 등급별 문턱
* [DA-026 화면 레시피 — 웹 업무의 칸을 대신 채우기](<DA-026-web-form-recipe.md>) - 쉬는 날 표 형식
