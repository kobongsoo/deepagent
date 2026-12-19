---
type: Spec
title: "DA-002 읽기 전용 bash로 폴더 · 파일 둘러보기"
description: 폴더 찾기 · 개수 · 크기 같은 말을 bash 도구 하나로 처리. 명령은 늘 읽기만 되는 격리 안에서 돌림.
resource: ../DA-002-readonly-bash/spec.md
sources:
- id: s1
  resource: ../DA-002-readonly-bash/spec.md
  title: DA-002-readonly-bash spec.md
tags:
- bash
- 셸
- 폴더 찾기
- 파일 찾기
- 격리
- 샌드박스
- read_roots
- macOS
- 리눅스
- bubblewrap
- 안전
---

# 언제 읽나

* "폴더 찾아줘", "파일 몇 개야" 같은 말의 처리 방법을 볼 때
* 모델이 파일을 지우거나 바꿀 수 있는지 확인할 때
* 새 전용 도구를 만들지, bash로 충분한지 정할 때

# 주요 이름

| 이름 | 종류 | 있는 곳 |
|---|---|---|
| bash 도구 | 도구 | `packages/da_tool_shell` |
| `[tools.shell].read_roots` | 읽기 범위 설정 | `config/config.toml` |

# 핵심 결정

* 전용 도구는 권한 확인, 데이터 변경, 별도 모델이 필요할 때만 만든다.
* 격리할 수 없는 컴퓨터에서는 이 도구만 끈다. 격리 없이 실행하는 길은 없다.

# 문서

* [spec](<../DA-002-readonly-bash/spec.md>) - 무엇을 왜 만드는지, 요구사항 · 성공 기준, 지금 상태(머리말)
* [plan](<../DA-002-readonly-bash/plan.md>) - 구조와 설계, 확인한 사실
* [tasks](<../DA-002-readonly-bash/tasks.md>) - 작업 목록과 끝난 것

# 관련 스펙

* [DA-001 에이전트 CLI와 사내 문서 검색 · 색인](<DA-001-agent-cli-rag.md>) - 이 도구가 들어가는 CLI와 블록 구조
* [DA-003 윈도우에서 읽기 전용 명령 격리](<DA-003-windows-isolation.md>) - 같은 도구의 윈도우 판
