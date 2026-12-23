---
type: Spec
title: "DA-019 답변 스트리밍"
description: CLI와 웹 화면에서 답이 만들어지는 대로 글자가 이어 보이게 함. 버려질 글은 답처럼 보이지 않게 거르고, 끝난 화면의 글은 결과와 같게 맞춤.
resource: ../DA-019-answer-streaming/spec.md
sources:
- id: s1
  resource: ../DA-019-answer-streaming/spec.md
  title: DA-019-answer-streaming spec.md
tags:
- 스트리밍
- 답변 스트림
- 글자가 이어서 나옴
- 첫 글자까지 시간
- 답 흘리기
- streaming
- SSE
- answer_delta
- time to first token
- stream_answer
- 새 대화 버튼
---

# 언제 읽나

* 답이 화면에 흘러나오는 방식이나 그 설정을 고칠 때
* 답을 고르는 단계(첫 답 끊기 · 답 전용 단계 · 찾아볼 질문 판정)를 바꿔, 버려질 글이 화면에 새지 않는지 볼 때
* 새 화면(다른 클라이언트)에 답을 흘려보내려 할 때

# 주요 이름

| 이름 | 종류 | 있는 곳 |
|---|---|---|
| `AnswerStream` · `AgentText` · `pick_mode` | 보일 글 고르기 | `packages/da_agent/da_agent/answer_stream.py` |
| `DocAgent.ask(stream=…)` | 흘려받는 법 | `packages/da_agent/da_agent/agent.py` |
| `on_text` | 모델 호출 인자 | `packages/da_agent/da_agent/chat_model.py` |
| `AnswerPrinter` | 터미널 출력 | `packages/da_app/da_app/answer_print.py` |
| `answer_delta` · `answer_reset` | 웹 이벤트 | `packages/da_app/da_app/web/session.py` |
| `WebHub.drop_tab` · `DELETE /api/sessions/{s}` | [새 대화] | `packages/da_app/da_app/web/` |
| `[agent].stream_answer` | 설정 | `config/config.toml` |

# 핵심 결정

* 최종 답이 될 글만 보인다. 도구를 부르기 전의 말 · 끊는 첫 답 · 하위 에이전트의 글은 보이지 않는다.
* 답 전용 단계의 답은 첫 근거 번호가 나오거나 150자를 넘으면 보인다.
* 끝나면 결과의 답과 견주어 맞춘다. 화면의 최종 글은 늘 결과 · 기록과 같다.
* 터미널과 웹 화면에서만 흘린다. JSON · 파이프 · 예약 · MCP · 평가는 그대로다.

* 웹의 [새 대화] 버튼은 앞 대화를 화면과 서버 메모리에서 지운다.

# 문서

* [spec](<../DA-019-answer-streaming/spec.md>) - 무엇을 왜 만드는지, 요구사항 · 성공 기준, 지금 상태(머리말)
* [plan](<../DA-019-answer-streaming/plan.md>) - 구조와 설계, 위험
* [tasks](<../DA-019-answer-streaming/tasks.md>) - 작업 목록과 끝난 것

# 관련 스펙

* [DA-001 에이전트 CLI와 사내 문서 검색 · 색인](<DA-001-agent-cli-rag.md>) - 답 전용 단계 · 첫 답 끊기
* [DA-010 로컬 웹 채팅 화면](<DA-010-local-web-chat.md>) - 이벤트(SSE)를 받는 화면
* [DA-013 업무 레시피](<DA-013-work-recipes.md>) - 레시피로 돌 때의 답
