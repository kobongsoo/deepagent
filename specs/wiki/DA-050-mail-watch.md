---
type: Spec
title: "DA-050 메일 알림과 챙김"
description: Gmail(읽기 권한만)이나 회사 메일 서버의 새 메일을 몇 분마다 살펴, 답할 것만 PC 알림과 웹 [알림] 탭으로 먼저 알림. 챙김 카드 바탕은 DA-051 · 052 도 씀. 기본 켜짐, 계정을 연결해야 시작.
resource: ../DA-050-mail-watch/spec.md
sources:
- id: s1
  resource: ../DA-050-mail-watch/spec.md
  title: DA-050-mail-watch spec.md
tags:
- 메일 알림
- 새 메일
- 챙김
- 먼저 알려 주기
- PC 알림
- 아침 모음
- 답장 초안
- 비즈메카
- 메일확인
- 메일답장초안
- 챙김 탭
- da_care
- da_mail
- Gmail
- IMAP
- OAuth
- proactive assistant
- notification
---

# 언제 읽나

* 메일을 읽거나 메일에서 일을 시작하는 기능을 만들 때
* 사용자에게 먼저 알리는 기능(카드 · PC 알림 · 하루 상한 · 밤 시간)을 만들거나 쓸 때
* 몇 분마다 도는 백그라운드 일을 더할 때

# 주요 이름

| 이름 | 뜻 |
|---|---|
| `da_care` | 챙김 카드 · 알림 규칙 · PC 알림 (메일을 모름) |
| `da_mail` | 메일 읽기 · 거르기 · 모델 판단 |
| `deepagent care tick` | 운영체제 스케줄러가 부르는 살피기 한 번 |
| `메일확인` · `메일답장초안` | 레시피. 도구는 `list_mail_cards` · `read_mail` |
| [알림] 탭 | 카드 · 그만한 것 · 설정 · 지금 살펴보기 |
| `[care]` · `[mail]` | 설정 |

# 핵심 결정

* Gmail 은 API 의 읽기 권한으로만 붙는다. 앱 비밀번호는 읽기만으로 줄일 수 없어 Gmail 에는 쓰지 않는다.
* 메일을 읽는 모델에는 도구를 주지 않는다. 종류 · 기한 · 요약만 받고 프로그램이 검사한다.
* 메일 발송 · 삭제 · 읽음 표시 바꾸기를 하지 않는다. 본문을 저장하지 않는다.
* 메일 도구 둘은 두 레시피 안에서만 쓴다. 가짜 메일 · 시계는 웹 연습 폴더에서만 움직인다.
* 열쇠는 운영체제 비밀 보관함에만 둔다.
* 회사 메일 서버(IMAP)를 Gmail 과 나란히 바로 읽는다. 구글 등록이 필요 없다. 암호화 · 읽기 전용만, 주소와 비밀번호는 보관함에.
* OpenJarvis · OpenUltron(Apache-2.0)에서 늘 알릴 사람 · 다시 하기 · 본문 고르기 · 영어 공격 무늬를 가져왔다. 메일을 지우거나 보내는 기능은 가져오지 않았다.
* 늘 떠 있는 프로그램을 두지 않고 스케줄러가 짧은 명령을 부른다.

# 문서

* [spec](<../DA-050-mail-watch/spec.md>) - 검토 결과, 재 본 것, 요구사항 · 성공 기준, 지금 상태(머리말)
* [plan](<../DA-050-mail-watch/plan.md>) - 방법 견주기 · 설정 · 고치는 곳 · 위험
* [tasks](<../DA-050-mail-watch/tasks.md>) - 작업 목록

# 관련 스펙

* [DA-051 예약 조사 보고](<DA-051-research-brief.md>) - 끝났다는 알림에 챙김을 씀
* [DA-052 하던 일 챙기기](<DA-052-work-history-nudge.md>) - 챙김 카드를 함께 씀
* [DA-011 예약 실행](<DA-011-scheduled-ask.md>) - 스케줄러 등록 코드
* [DA-014 관리자 정책](<DA-014-policy-lock.md>) - 못 켜게 잠그기
