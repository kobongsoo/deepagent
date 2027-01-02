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
- 파일 여러 개
- 음성 입력
- 마이크
- STT
- 받아쓰기
- 진행 표시
- 경과 시간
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
| `missing_files` · `missing_file_lines` · `with_files_notice` | 붙인 파일이 문서에 다 들어갔는지 | `packages/da_agent/da_agent/used_files.py` |
| `Voice` · `voice_settings` · `[web.voice]` | 말로 입력하기 | `web/voice.py` · `static/voice.js` |
| `startWork` · `showWaiting` · `writing` 이벤트 | 진행 줄 · 경과 시간 | `static/progress.js` · `web/session.py` |
| `SavedFiles` · `showLookPages` | 저장한 문서 열기 · 실제 생김새로 미리보기 | `web/saved_files.py` · `static/doc_preview.js` · `static/form_look.js` |
| `[web]` | 설정 | `config/config.toml` |
| 비동기 approver | 승인 규칙 | `packages/da_agent/da_agent/agent.py` `_decide` |

# 핵심 결정

* CLI와 같은 에이전트 · 블록 · 기록을 쓴다. 화면 전용 판단 규칙은 없다.
* 1단계는 이 컴퓨터(127.0.0.1)에서 한 사람만, 실행마다 새 토큰. 대화는 서버가 켜진 동안 메모리에만.
* 문서중앙화 근거는 권한 재확인 없이 원문을 보여 주지 않는다.
* 질문에 파일을 붙이면 그 내용과 색인된 문서를 둘 다 근거로 쓴다(`[f_…]` · `[d_…]`). 파일은 글만 뽑고 지우며 색인 · 기록에 남기지 않는다.
* 파일은 5개까지 붙이고 그 가운데 하나만 템플릿으로 정한다. 템플릿은 pptx · hwpx · docx 만 되고, 안 되면 까닭을 팝업으로 알린다. 템플릿 폴더의 파일을 붙이면 처음부터 템플릿이다. 단추 · 말 · 파일 이름으로 정해지며 모르겠으면 묻는다. "이 문서에서 …" 면 붙인 파일에서만 찾는다.
* 붙인 파일이 여럿이면 문서에 모두 넣게 한다. 저장 전에 프로그램이 글자를 견주어 빠진 파일을 찾고, 한 번 다시 쓰게 한 뒤에도 빠졌으면 승인 카드에 알린다. "…만으로" 처럼 고르면 그대로 따른다.
* 말로 입력하기: 소리는 이 컴퓨터 · 사내의 받아쓰기 서버로만 보내고 남기지 않는다. 글은 입력창에만 넣고 저절로 보내지 않는다. 기본은 켜짐(2027-01-02부터).
* 오래 걸리는 일은 모두 지금 하는 일과 걸린 시간을 1초마다 보인다. 남은 시간은 지어내지 않는다.
* 저장한 파워포인트 · 워드 · 한글은 프로그램을 띄우지 않고 파일을 읽어 실제 생김새로 미리 보인다. 못 그리면 글로 보인다.
* 승인 시간 초과 · 연결 끊김은 거절이다.
* 서버는 FastAPI 없이 Starlette · uvicorn 만 쓴다(이미 깔린 판). 에이전트는 탭들이 하나를 함께 쓰고, 진행 알림 · 승인은 질문마다 만든 작업의 contextvar 로 그 탭에 보낸다.
* [+] 로 붙인 파일은 늘 내용(자료)이고 템플릿은 따로 둔다. 둘을 함께 쓸 수 있다. 레시피 · 템플릿을 고르는 칸은 없고 말로 부른다(DA-044 7판).

# 문서

* [spec](<../DA-010-local-web-chat/spec.md>) - 무엇을 왜 만드는지, 요구사항 · 성공 기준, 지금 상태(머리말)
* [plan](<../DA-010-local-web-chat/plan.md>) - 구조와 설계, API 계약
* [tasks](<../DA-010-local-web-chat/tasks.md>) - 작업 목록과 끝난 것
* [spec-v3](<../DA-010-local-web-chat/spec-v3.md>) - 채팅에 파일 붙이기
* [spec-v4](<../DA-010-local-web-chat/spec-v4.md>) - 말로 입력하기
* [spec-v5](<../DA-010-local-web-chat/spec-v5.md>) - 파일 여러 개 붙이기

# 관련 스펙

* [DA-001 에이전트 CLI와 사내 문서 검색 · 색인](<DA-001-agent-cli-rag.md>) - 대화 · 승인 · 근거 인용
* [DA-008 실행 이력(감사 로그) 조회](<DA-008-run-history.md>) - 화면에서 한 실행의 기록
