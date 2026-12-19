---
type: Spec
title: "DA-004 문서 바로 읽기와 새 문서 만들기"
description: 색인하지 않은 문서를 파일에서 바로 읽고, 초안을 새 파일(Markdown · 워드)로 저장하는 도구 두 개.
resource: ../DA-004-document-tools/spec.md
sources:
- id: s1
  resource: ../DA-004-document-tools/spec.md
  title: DA-004-document-tools spec.md
tags:
- 문서 읽기
- read_document
- 문서 작성
- 초안
- create_document
- 워드
- docx
- 파서
- OCR
- 승인
---

# 언제 읽나

* 파일을 가리켜 "읽어줘"라고 할 때의 동작을 볼 때
* 초안을 파일로 저장하는 규칙(이름 · 승인 · 덮어쓰기)을 볼 때
* `search_docs` · `get_document` · `read_document` 의 구분이 헷갈릴 때

# 주요 이름

| 이름 | 종류 | 있는 곳 |
|---|---|---|
| `read_document` · `create_document` | 도구 | `packages/da_tool_document` |
| `f_…` | 파일 근거 번호 | `packages/da_agent/da_agent/citation.py` |

# 핵심 결정

* 읽은 글은 MongoDB에 저장하지 않는다.
* 만든 문서는 정해진 폴더에 새 파일로만 저장하고, 저장 전에 승인을 받는다.

# 문서

* [spec](<../DA-004-document-tools/spec.md>) - 무엇을 왜 만드는지, 요구사항 · 성공 기준, 지금 상태(머리말)
* [plan](<../DA-004-document-tools/plan.md>) - 구조와 설계, 확인한 사실
* [tasks](<../DA-004-document-tools/tasks.md>) - 작업 목록과 끝난 것

# 관련 스펙

* [DA-001 에이전트 CLI와 사내 문서 검색 · 색인](<DA-001-agent-cli-rag.md>) - 색인 · 검색과 근거 인용
* [DA-002 읽기 전용 bash로 폴더 · 파일 둘러보기](<DA-002-readonly-bash.md>) - 전용 도구를 만드는 기준

