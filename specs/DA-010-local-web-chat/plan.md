# Implementation Plan: DA-010 로컬 웹 채팅 화면 (1단계)

- **Spec**: [spec.md](spec.md) · **작성일**: 2026-12-21 · **상태**: Draft
- **기준 커밋**: deepagent `69cb15f` (맥북 로컬, 처음 작성은 공개판 `9d3c5b3` 기준) · **백로그 ID**: DP-002

## Summary
`da_app` 에 `deepagent web` 명령과 작은 웹 서버(`da_app/web/`)를 더한다. 서버는 `App.make_agent(approver=...)` 로 CLI와 같은 에이전트를 만들고, 진행 알림(`notify`)과 승인 요청을 **SSE**로 화면에 보내며, 승인은 POST로 받는다. 이를 위해 `DocAgent` 가 **비동기 approver**(awaitable 을 돌려주는 콜백)도 받게 넓힌다. 1단계 공수 약 6MD.

## Technical Context
- 에이전트: `packages/da_agent/da_agent/agent.py`
  - `DocAgent(model, blocks, settings, notify, approver, concurrency)`
  - `_decide(action)`: `is_approved = self.approver(name, args, reason)` — **동기 호출**. 웹에서는 `await` 가 필요 → 결과가 awaitable 이면 await(기존 CLI 콜백은 그대로 동작)
  - `ask(question, session_id) -> AgentResult` (answer · evidence · citation_ok · tool_calls · status)
  - `forget(session_id)`: 대화 버리기
- 앱: `packages/da_app/da_app/app.py` `App.make_agent(approver=None)` · `App.notify`
- CLI: `packages/da_app/da_app/cli.py` — `_make_parser` 에 `web` 하위 명령, `chat()` 의 문서중앙화 연결 바뀜 처리 규칙을 공용 함수로
- 근거 원문: `Evidence(doc_id, title, section_path, page)` 에는 글이 없음 → d_ 는 `get_document` 와 같은 포트(doc_search)로 조각을 읽고, f_ 는 경로 · 제목만(1단계), m_ 는 제목만
- 새 의존성(나온 지 2주 넘은 판으로 고정): `fastapi`, `uvicorn`, `sse-starlette`(또는 StreamingResponse 직접) — Phase 0 에서 최소 조합 결정
- 시험: `httpx.AsyncClient` + ASGI transport(httpx 0.29 이미 있음), 가짜 모델 · 가짜 블록(`tests/fakes.py`)

## Constitution Check
| 원칙 | 이 계획 |
|---|---|
| 독립 블록 + config 한 절 | 도구가 아니라 앱 화면이라 `da_app` 안에 둔다. 설정은 새 절 `[web]` 하나 ✔ |
| da_agent 를 고치지 않음 | approver 를 비동기도 받게 **모든 승인에 쓰는 규칙**만 넓힘(블록 이름을 아는 코드 없음) ✔ |
| 실제 주소 · 비밀값 | 토큰은 실행마다 메모리에서 생성, 파일에 쓰지 않음 ✔ |
| 쓰기 동작은 매번 승인 | 화면 승인, 시간 초과 · 끊김은 거절 ✔ |
| 외부 LLM으로 문서 글 전송 금지 / 외부 추적 금지 | 화면은 외부 CDN 없음, 서버는 127.0.0.1 만 ✔ |
| tests · report | API 시험 + 사용성 확인 + 사용설명서 새 절 ✔ |
| `[bong][날짜]` 주석 | ✔ |

## Project Structure
```
packages/da_agent/da_agent/agent.py      # _decide: approver 결과가 awaitable 이면 await
packages/da_app/da_app/cli.py            # web 하위 명령, 문서중앙화 연결 바뀜 처리 공용화
packages/da_app/da_app/web/__init__.py
packages/da_app/da_app/web/server.py     # FastAPI 앱 만들기, 토큰 · Host 검사 미들웨어
packages/da_app/da_app/web/session.py    # 탭별 대화 · 이벤트 큐 · 승인 대기(asyncio.Future)
packages/da_app/da_app/web/static/index.html · app.js · app.css   # 빌드 없는 화면
packages/da_app/pyproject.toml           # package_data 에 static
config/config.toml                       # [web] host · port · approval_timeout_sec
requirements.txt                         # fastapi · uvicorn 고정 판
tests/test_web.py
report/CLI_사용설명서_*.md                # "웹 화면" 절
```

## Phase 0: Research
1. **approver 비동기화**: `_decide` 는 이미 `async`. `result = self.approver(...)`; `if inspect.isawaitable(result): result = await result`. 시간 상한 계산에서 승인 대기를 빼는 지금 규칙("묻는 동안은 시간 상한에 넣지 않음")이 유지되는지 확인.
2. **SSE 방식**: FastAPI `StreamingResponse(media_type="text/event-stream")` 로 충분한지(의존성 하나 줄이기). 프록시 · 버퍼링 없음(로컬).
3. **notify 분리**: 지금 `App.notify` 는 하나. 탭마다 이벤트를 나누려면 `make_agent` 를 탭마다 부르거나 notify 를 RunScope(contextvar)로 갈래 짓기 → 탭마다 agent 를 만드는 쪽이 단순(블록 준비 시간 측정).
4. **판 고정**: fastapi · uvicorn · starlette 의 나온 지 2주 넘은 판.

## Phase 1: Design

### API 계약 (모두 `?t=토큰` 또는 `X-DA-Token` 머리 필요)
| 메서드 · 경로 | 하는 일 | 응답 |
|---|---|---|
| `GET /` | 화면 | index.html |
| `POST /api/sessions` | 탭 대화 만들기 | `{"session": "s_…"}` |
| `POST /api/sessions/{s}/ask` | 질문 `{"question": "…"}` | 202 `{"run": "r_…"}` |
| `GET /api/sessions/{s}/events` | SSE | `event: tool_start\|tool_end\|approval\|answer\|error\|stopped` |
| `POST /api/approvals/{id}` | `{"decision": "approve"\|"reject"}` | 204, 만료면 410 |
| `POST /api/sessions/{s}/stop` | 지금 질문 멈춤 | 204 |
| `GET /api/evidence/{doc_id}` | 근거 보기 | `{"kind": "d\|f\|m", "title", "section_path", "page", "text"?}` |

`answer` 이벤트 데이터: `{"answer", "evidence": [...], "citation_ok", "status", "elapsed_sec"}` — AgentResult 일부 그대로.

### 설정
```toml
# [bong][2026-12-21] DA-010 웹 화면 (1단계는 이 컴퓨터에서만)
[web]
host = "127.0.0.1"           # 다른 값이면 실행 거부 (1단계)
port = 8770                  # 쓰는 중이면 다음 빈 포트
approval_timeout_sec = 300   # 승인 버튼을 이 시간 안에 안 누르면 거절
open_browser = true          # 실행하며 브라우저 열기
```

### 화면
- 왼쪽 대화(질문 · 진행 알림 접힘 · 답), 오른쪽 근거 패널. 승인 요청은 대화 안 카드(인자는 `<pre>` 에 textContent).
- 글은 모두 `textContent`. 답의 `[d_12]` 는 글을 나눠 버튼 요소로 만든다(HTML 문자열 조립 없음).

### quickstart 검증 절차
1. `deepagent web` → 나온 주소 열기
2. "숙박비 한도는?" → 진행 알림 · 답 · [d_…] → 눌러 원문 조각
3. "출장 안내문 만들어줘" → 승인 카드 → [거절] → 파일 없음 → 다시 [승인] → 파일 생김
4. 토큰 빼고 `curl http://127.0.0.1:8770/api/sessions -X POST` → 403
5. `deepagent history`(DA-008)에 화면에서 한 실행이 같은 형식으로 남음

## Complexity Tracking
| 더한 복잡도 | 이유 | 버린 더 단순한 안 |
|---|---|---|
| 새 의존성(fastapi · uvicorn) | 비동기 서버 · SSE · 시험 도구가 갖춰짐 | 표준 http.server → 비동기 승인 대기 · 동시 탭 처리 직접 구현 |
| 토큰 + Host 검사 | 127.0.0.1 이라도 다른 사용자 · 브라우저 악성 페이지가 부를 수 있음 | 주소만 제한 → DNS 리바인딩 · CSRF 에 열림 |

## 위험과 대책
| 위험 | 대책 |
|---|---|
| 승인 대기 중 서버가 멈춤 | 비동기 approver(Phase 0-1), 시험으로 두 탭 동시 확인 |
| 화면에서 문서 글이 HTML 로 해석(XSS) | FR-007, 시험에 `<script>` 든 답 · 인자 |
| 문서중앙화 글이 권한 확인 없이 패널에 보임 | m_ 는 제목만(FR-006) |
| DA-001 세션 작업과 충돌 | 1단계는 메모리 대화만, 세션 저장은 2단계에서 DA-001 T016 결과에 맞춤 |
| 판 고정 규칙과 새 패키지 | 나온 지 2주 넘은 판만, requirements.txt 머리 규칙 따름 |

## 구현 메모 (2026-12-21)
- **Phase 0-2 · T001 의존성**: FastAPI 는 더하지 않음. `starlette 1.10.0`(10-24) · `uvicorn 0.55.0`(11-28)이 이미 깔려 있고 나온 지 2주가 넘어 그대로 고정. SSE 는 `StreamingResponse` 로 직접(`sse-starlette` 안 씀).
- **Phase 0-3 · T003 탭마다 make_agent?**: 탭마다 만들지 않고 **에이전트 하나를 함께** 씀. 대화는 session_id 로 이미 나뉘고, 모델 동시 호출 제한도 하나로 지켜짐. 탭별 진행 알림 · 승인은 질문마다 만든 asyncio 작업 안의 contextvar(`CURRENT_TAB`)로 그 탭에 보냄 → 탭마다 블록을 다시 만드는 시간이 없어 따로 재지 않음.
- **T005**: `_decide` 가 approver 결과가 awaitable 이면 await. 그리고 **`True` 만 허락**(전에는 truthy 면 허락) — 실수로 글 · 숫자를 돌려줘도 쓰기 도구가 돌지 않게.
- **이벤트 이름**: 답 실패는 `error` 대신 `failed` — `error` 는 브라우저 EventSource 의 연결 오류 이름이라 겹침.
- **화면 파일 토큰**: `/static/*`(app.js · app.css)는 코드뿐이라 토큰 없이 주고 Host 만 검사(`<script src>` 에 머리를 못 붙임). 화면 `/` 와 API 는 토큰 필요.
- **보안 머리**: CSP `default-src 'self'`, `Referrer-Policy: no-referrer`(주소의 토큰이 새지 않게), `X-Frame-Options: DENY`.
- **근거 d_**: Evidence 에 절 번호가 없어 문서 글에서 마지막 절 이름을 찾아 그 근처 1,500자(PDF 는 쪽으로). 이 탭의 답에 나온 근거만 엶.
- **끄기**: Ctrl+C 때 열린 SSE 를 먼저 닫음(`hub.close`, 0.5초마다 확인) → 0.6초에 꺼짐. 빈 포트 찾기는 uvicorn 처럼 `SO_REUSEADDR` → 바로 다시 켜도 같은 포트.
- **실제로 써 보고 고친 것**: 긴 원문이 페이지 전체를 밀어냄(칸마다 스크롤로), 거절한 도구는 진행 알림이 없어 "도구 없이 답함"으로 나옴(개수는 결과의 도구 기록으로), 답의 `**굵게**` · `*` 목록이 그대로 보임(요소로 만들어 보임, HTML 해석 없음).

