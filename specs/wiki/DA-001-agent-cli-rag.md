---
type: Spec
title: "DA-001 에이전트 CLI와 사내 문서 검색 · 색인"
description: deepagent의 바탕. 도구를 스스로 골라 쓰는 CLI, 블록 구조, 문서 검색 · 색인, 근거 인용을 정함.
resource: ../DA-001-agent-cli-rag/spec.md
sources:
- id: s1
  resource: ../DA-001-agent-cli-rag/spec.md
  title: DA-001-agent-cli-rag spec.md
tags:
- CLI
- RAG
- 문서 검색
- 색인
- 인덱싱
- MongoDB
- 블록
- ToolBlock
- 근거 인용
- tool calling
- deepagents
- 세션
- 권한
- ACL
- 평가
---

# 언제 읽나

* 도구 블록을 새로 만들거나 설정에 등록하는 방법을 알고 싶을 때
* 검색 · 색인 · 근거 번호(`d_…`)의 규칙을 확인할 때
* AgenticRAG와의 관계(코드 · 설정을 불러 쓰지 않음)를 확인할 때

# 주요 이름

| 이름 | 종류 | 있는 곳 |
|---|---|---|
| `search_docs` · `get_document` | 도구 | `packages/da_tool_rag` |
| `index_documents` | 도구 | `packages/da_tool_index` |
| `ToolBlock` · 포트 | 블록 규격 | `packages/da_core` |
| `ask` · `chat` · `index` · `status` · `tools` · `doctor` | 명령 | `packages/da_app` |
| `--session 이름` · `sessions [rm 이름]` · `SessionStore` | 이름 붙인 대화 (SQLite `[session].db_path`) | `packages/da_app/da_app/session_store.py` |
| `measure_v2.py` · `measure_first_action.py` | 평가 (v2 100문항 · 도구 선택) | `tests/eval` |

# 핵심 결정

* 기능마다 독립 블록으로 만들고, 새 기능은 블록과 설정 한 절로 더한다.
* AgenticRAG는 모델 이름과 주소 값만 참고한다.
* 이름 붙인 대화만 파일에 저장한다(본인만 읽음). 문서중앙화 글을 읽은 대화는 다시 열면 새로 시작한다.
* 정답률은 AgenticRAG `simple` 과 같은 문서 · 평가셋 · 판정 방식으로 비교한다(채점은 AgenticRAG 평가 도구에 결과 파일만 넘김).

# 문서

* [spec](<../DA-001-agent-cli-rag/spec.md>) - 무엇을 왜 만드는지, 요구사항 · 성공 기준, 지금 상태(머리말)
* [plan](<../DA-001-agent-cli-rag/plan.md>) - 구조와 설계, 확인한 사실
* [tasks](<../DA-001-agent-cli-rag/tasks.md>) - 작업 목록과 끝난 것
