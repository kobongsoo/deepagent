---
type: Spec
title: "DA-037 도구 호출 훅 (실행 전 · 후 검사 스크립트)"
description: 도구가 돌기 직전에 config.toml [hooks] 에 적은 회사 검사 프로그램을 한 번 돌려 허용 · 거부 · 물어봄을 받아 따르고, 훅이 실패하거나 시간을 넘기면 거부함.
resource: ../DA-037-tool-call-hooks/spec.md
sources:
- id: s1
  resource: ../DA-037-tool-call-hooks/spec.md
  title: DA-037-tool-call-hooks spec.md
tags:
- 도구 호출 훅
- 실행 전 검사
- 검사 스크립트
- 회사 DLP
- 개인정보 유출 방지
- 주민번호 차단
- 저장 전 거부
- 외부 명령
- 사람에게 묻기
- pre_tool hook
- PreToolUse
- tool call hook
- DLP integration
- fail-closed
- allow deny ask
---

# 언제 읽나

* 회사 DLP · 등급 서버 · 감사 시스템 검사를 코드 수정 없이 도구 호출 앞에 끼우려 할 때
* `[hooks]` 설정(`pre_tool` · `match` · `command` · `timeout_sec` · `send_args` · `env`)을 정할 때
* 훅 스크립트가 받는 stdin JSON 과 돌려줄 stdout JSON 모양을 볼 때
* 도구 호출의 판정 순서(레시피 · 되풀이 · 정책 · 훅 · 열람 · 승인 카드)를 볼 때
* 실행 기록의 `hooks` 칸이나 `deepagent history --hook` 을 볼 때

# 핵심 결정

* 1단계는 도구가 돌기 **전** 훅(`pre_tool`)만. 결과는 `allow` · `deny` · `ask` 셋.
* 훅이 실패 · 시간 초과 · 모르는 값을 내면 거부한다. `on_error` 는 `"deny"` 만 받는다.
* allow 는 "막지 않음"일 뿐이다. 저장 승인 카드 · 문서중앙화 확인 화면은 그대로 뜬다.
* ask 는 새 화면 없이 기존 승인 흐름으로 묻는다. 물을 사람이 없으면(예약 · MCP) 거부한다.
* 훅은 모델 응답 직후에 미리 돌려, deny 면 승인 카드를 띄우지 않는다. 판정은 호출마다 한 번.
* 판정 자리는 레시피 허용 · 되풀이 · DA-034 인자 정책 뒤, DA-036 열람 확인 · 승인 카드 앞.
* 명령은 셸 없이 인자 목록으로, 환경변수는 최소 값과 `env` 만. 비밀은 `config.local.toml` 의 `env:` 로.
* 훅에 보내는 인자 값은 `send_args` 에 적은 것만. 기록에는 이름 · 판정 · 시간만 남기고 이유 글은 `save_text` 일 때만.
* `post_tool` 훅과 관리자 정책으로 훅 목록 고정은 2단계.

# 문서

* [spec](<../DA-037-tool-call-hooks/spec.md>) - 무엇을 왜 만드는지, 요구사항 · 성공 기준, 지금 상태(머리말)
* [plan](<../DA-037-tool-call-hooks/plan.md>) - 판정 순서 표, 설정 · stdin/stdout 계약, 고치는 곳
* [tasks](<../DA-037-tool-call-hooks/tasks.md>) - 작업 목록

# 관련 스펙

* [DA-008 실행 이력(감사 로그) 조회](<DA-008-run-history.md>) - 훅 판정을 남기는 곳, 글 내용 저장 기본 끔
* [DA-014 관리자 잠금 정책 파일](<DA-014-policy-lock.md>) - 2단계에서 훅 목록 고정
* [DA-023 쓰기 도구 인자 출처 표시](<DA-023-write-arg-provenance.md>) - 훅에 넘기는 출처 꼬리표
* [DA-034 도구별 인자 제약 정책](<DA-034-tool-arg-policy.md>) - 판정 순서 바로 앞, 같은 거부 방식
* [DA-036 에이전트 대량 열람 · 이상 시간대 확인](<DA-036-read-volume-guard.md>) - 판정 순서 바로 뒤, 읽기 도구를 승인 흐름에 넣는 방식
