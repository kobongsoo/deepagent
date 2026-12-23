---
type: Spec
title: "DA-017 검색 · 근거 도구 MCP 서버 (읽기 전용)"
description: deepagent의 색인 검색 · 근거 열기 도구(search_docs · get_document)를 MCP 서버로 내보내 다른 사내 AI 클라이언트가 같은 색인과 ACL을 쓰게 하는 mcp serve 명령. stdio · HTTP(토큰), 읽기 도구만.
resource: ../DA-017-mcp-search-server/spec.md
sources:
- id: s1
  resource: ../DA-017-mcp-search-server/spec.md
  title: DA-017-mcp-search-server spec.md
tags:
- MCP
- MCP 서버
- mcp serve
- 다른 AI 클라이언트
- 챗봇 연동
- 검색 도구 공유
- 색인 재사용
- search_docs
- get_document
- 근거 ID
- 읽기 전용
- stdio
- streamable HTTP
- 노출 도구
- tool exposure
- mpower_rag
---

# 언제 읽나

* 다른 AI 클라이언트 · 사내 챗봇이 deepagent 색인을 도구로 쓰게 하려 할 때
* MCP로 어떤 도구가 나가고 어떤 도구가 막히는지 볼 때
* MCP로 들어온 호출의 기록 · 외부 전송 금지 원칙을 확인할 때

# 주요 이름

| 이름 | 종류 | 있는 곳 |
|---|---|---|
| `deepagent mcp serve` | CLI 명령 | `packages/da_app/da_app/cli.py` · `mcp_cli.py` |
| `select_exposed` · `Exposure` | 내보낼 도구 고르기 | `packages/da_app/da_app/mcp_server/exposure.py` |
| `check_mcp_clients` · `CallLimiter` | 시작 점검 · 호출 상한 | `packages/da_app/da_app/mcp_server/guard.py` |
| `TokenGuard` · `serve_http` | HTTP · 토큰 검사 | `packages/da_app/da_app/mcp_server/http.py` |
| MCP 서버 · 도구 감싸기 | 서버 | `packages/da_app/da_app/mcp_server/server.py` |
| `JsonlRecorder.write(source=…)` · `history --source mcp` | 기록 · 이력 | `packages/da_adapters/da_adapters/recorder.py` · `packages/da_app/da_app/history.py` |
| `[mcp_server]` | 설정 | `config/config.toml` |

# 핵심 결정

* 내보내는 도구는 허용 목록(`[mcp_server].tools`) ∩ side_effect=read. `bash` · `mpower_*` 는 읽기라도 내보내지 않고, `read_document` 는 설정으로만. 쓰기 · 외부 도구는 내보내지 않는다.
* stdio(같은 컴퓨터)가 기본이고, HTTP(사내 다른 컴퓨터)는 24자 이상 토큰(`env:` 만)과 사내 주소일 때만 켜진다. 서버 하나는 권한 그룹 하나다.
* 검색 범위(ACL 그룹)는 서버를 띄울 때 정하고 클라이언트는 바꿀 수 없다.
* 기본 꺼짐. `[mpower].allow_external_llm = false` 이면 관리자가 `clients_internal_only = true` 로 "붙일 클라이언트는 사내 모델만 씀"을 확인해야 켜진다.
* 모델(LLM)은 부르지 않는다. 호출마다 장부(RunScope)를 새로 열고 DA-008 기록에 `source=mcp` 로 남긴다.
* 문서중앙화 문서의 MCP는 `mpower-connector`(DA-005 · DA-007) 몫이고, 이 서버는 deepagent 색인만 내보낸다.

# 문서

* [spec](<../DA-017-mcp-search-server/spec.md>) - 무엇을 왜 만드는지, 요구사항 · 성공 기준, 지금 상태(머리말)
* [plan](<../DA-017-mcp-search-server/plan.md>) - 구조와 설계, 설정 · 도구 계약, 위험
* [tasks](<../DA-017-mcp-search-server/tasks.md>) - 작업 목록과 끝난 것

# 관련 스펙

* [DA-001 에이전트 CLI와 사내 문서 검색 · 색인](<DA-001-agent-cli-rag.md>) - 내보내는 검색 · 근거 도구의 바탕
* [DA-008 실행 이력(감사 로그) 조회](<DA-008-run-history.md>) - MCP 호출 기록
* DA-005 문서중앙화(MPower v10) 커넥터(공개하지 않음) - 문서중앙화 쪽 MCP (겹치지 않음)
* [DA-014 관리자 잠금 정책](<DA-014-policy-lock.md>) - 서버 켜기 · 노출 도구를 정책으로 잠금
