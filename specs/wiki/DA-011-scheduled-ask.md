---
type: Spec
title: "DA-011 예약 · 반복 질의 실행"
description: 정해진 시각에 질문을 읽기 도구만으로 자동 실행하고 결과를 md 파일로 남기는 schedule 명령. OS 스케줄러(launchd · cron · 작업 스케줄러)에 등록.
resource: ../DA-011-scheduled-ask/spec.md
sources:
- id: s1
  resource: ../DA-011-scheduled-ask/spec.md
  title: DA-011-scheduled-ask spec.md
tags:
- 예약
- 반복 실행
- 자동 실행
- 주간 보고
- schedule
- cron
- launchd
- 작업 스케줄러
- read_only
- 읽기 전용
---

# 언제 읽나

* "매주 월요일에 규정 변경 요약" 같은 자동 실행을 설정 · 점검할 때
* 예약 실행에서 어떤 도구가 막히는지 볼 때
* 예약 결과 파일이 어디에 어떤 모양으로 남는지 볼 때

# 주요 이름

| 이름 | 종류 | 있는 곳 |
|---|---|---|
| `deepagent schedule add · list · rm · run` | CLI 명령 | `packages/da_app/da_app/cli.py` · `schedule_cli.py` · `schedule/` |
| `run_schedule` · `ScheduleStore` · `LaunchdScheduler` · `CronScheduler` · `SchtasksScheduler` | 실행 · 예약 파일 · OS 등록 | `packages/da_app/da_app/schedule/` |
| `load_blocks(read_only=True)` | 읽기 도구 없는 블록은 만들지 않음 | `packages/da_app/da_app/registry.py` |
| `read_only` | 에이전트 설정 | `packages/da_agent/da_agent/agent.py` |
| `[schedule]` | 설정 | `config/config.toml` |

# 핵심 결정

* 예약 실행은 읽기 도구만 모델에 주고 approver 없이 돈다. 문서중앙화 도구는 1단계에서 끈다.
* 결과 md 는 앱이 저장한다. 결과 폴더는 예약을 등록할 때 한 번 승인한다.
* 질문 대신 레시피로도 예약한다(`--recipe`, DA-013). 읽기만 하는 레시피만 받는다.
* OS 스케줄러에는 예약 ID만 넣고 질문 글 · 비밀값은 넣지 않는다.
* PC가 꺼져 놓친 실행은 건너뛴다.
* 결과 폴더 기본값은 `~/deepagent/예약결과`. 맥 백그라운드 실행은 문서 · 데스크탑 · 다운로드 · iCloud 폴더를 열면 허락을 기다리며 멈추므로, 그 안의 결과 폴더 · 읽을 폴더는 거부한다.

# 문서

* [spec](<../DA-011-scheduled-ask/spec.md>) - 무엇을 왜 만드는지, 요구사항 · 성공 기준, 지금 상태(머리말)
* [plan](<../DA-011-scheduled-ask/plan.md>) - 구조와 설계, OS별 등록 방식
* [tasks](<../DA-011-scheduled-ask/tasks.md>) - 작업 목록과 끝난 것

# 관련 스펙

* [DA-008 실행 이력(감사 로그) 조회](<DA-008-run-history.md>) - 예약 실행의 기록 보기
* [DA-004 문서 바로 읽기와 새 문서 만들기](<DA-004-document-tools.md>) - 결과 폴더 · 덮어쓰기 없음 규칙
