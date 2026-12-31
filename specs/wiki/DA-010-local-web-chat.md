---
type: Spec
title: "DA-010 로컬 웹 채팅 화면"
description: deepagent web 명령으로 이 컴퓨터에서만 열리는 브라우저 화면. 진행 알림 · 답 · 근거 원문 보기 · 쓰기 도구 버튼 승인.
resource: ../DA-010-local-web-chat/spec.md
sources:
- id: s1
  resource: ../DA-010-local-web-chat/spec.md
  title: DA-010-local-web-chat spec.md
tags:
- 웹 화면
- 웹 채팅
- 브라우저
- GUI
- web
- chat UI
- 승인 버튼
- SSE
- 데모
- 근거 보기
- 파일 첨부
- 음성 입력
- 마이크
- STT
- 받아쓰기
---

# 언제 읽나

* 브라우저 화면(`deepagent web`)의 동작과 API를 볼 때
* 웹에서 쓰기 도구 승인이 어떻게 오가는지 볼 때
* 화면의 보안 규칙(127.0.0.1 · 토큰 · Host 검사)을 볼 때

# 주요 이름

| 이름 | 종류 | 있는 곳 |
|---|---|---|
| `deepagent web` | CLI 명령 | `packages/da_app/da_app/cli.py` |
| 웹 서버 · 탭 대화 | 모듈 | `packages/da_app/da_app/web/server.py` · `session.py` |
| `WebHub` · `build_web_app` · `make_routed_notify` · `make_evidence_reader` · `web_settings` | 탭 관리 · 서버 · 알림 나누기 · 근거 보기 · 설정 | `packages/da_app/da_app/web/` |
| 화면 파일 | HTML · JS · CSS (빌드 없음) | `packages/da_app/da_app/web/static/` |
| `is_mpower_connection_changed` · `next_read_connection` | chat 과 웹이 함께 쓰는 연결 바뀜 규칙 | `packages/da_app/da_app/app.py` |
| `Attachments` · `Attachment` · `goes_to_writer` | 질문에 붙인 파일 | `web/attachments.py` · `packages/da_agent/da_agent/attachment.py` |
| `Voice` · `voice_settings` · `[web.voice]` | 말로 입력하기 | `web/voice.py` · `static/voice.js` |
| `[web]` | 설정 | `config/config.toml` |
| 비동기 approver | 승인 규칙 | `packages/da_agent/da_agent/agent.py` `_decide` |

# 핵심 결정

* CLI와 같은 에이전트 · 블록 · 기록을 쓴다. 화면 전용 판단 규칙은 없다.
* 1단계는 이 컴퓨터(127.0.0.1)에서 한 사람만, 실행마다 새 토큰. 대화는 서버가 켜진 동안 메모리에만.
* 문서중앙화 근거는 권한 재확인 없이 원문을 보여 주지 않는다.
* 질문에 파일을 붙이면 그 내용과 색인된 문서를 둘 다 근거로 쓴다(`[f_…]` · `[d_…]`). 파일은 글만 뽑고 지우며 색인 · 기록에 남기지 않는다.
* 말로 입력하기: 소리는 이 컴퓨터 · 사내의 받아쓰기 서버로만 보내고 남기지 않는다. 글은 입력창에만 넣고 저절로 보내지 않는다. 기본은 꺼짐.
* 승인 시간 초과 · 연결 끊김은 거절이다.
* 서버는 FastAPI 없이 Starlette · uvicorn 만 쓴다(이미 깔린 판). 에이전트는 탭들이 하나를 함께 쓰고, 진행 알림 · 승인은 질문마다 만든 작업의 contextvar 로 그 탭에 보낸다.

# 문서

* [spec](<../DA-010-local-web-chat/spec.md>) - 무엇을 왜 만드는지, 요구사항 · 성공 기준, 지금 상태(머리말)
* [plan](<../DA-010-local-web-chat/plan.md>) - 구조와 설계, API 계약
* [tasks](<../DA-010-local-web-chat/tasks.md>) - 작업 목록과 끝난 것
* [spec-v3](<../DA-010-local-web-chat/spec-v3.md>) - 채팅에 파일 붙이기
* [spec-v4](<../DA-010-local-web-chat/spec-v4.md>) - 말로 입력하기

# 관련 스펙

* [DA-001 에이전트 CLI와 사내 문서 검색 · 색인](<DA-001-agent-cli-rag.md>) - 대화 · 승인 · 근거 인용
* [DA-008 실행 이력(감사 로그) 조회](<DA-008-run-history.md>) - 화면에서 한 실행의 기록
