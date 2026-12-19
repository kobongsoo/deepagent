---
type: Spec
title: "DA-003 윈도우에서 읽기 전용 명령 격리"
description: DA-002를 윈도우에서 쓰게 함. WSL2를 먼저 쓰고, 안 되면 윈도우 내장 격리와 PowerShell을 씀.
resource: ../DA-003-windows-isolation/spec.md
sources:
- id: s1
  resource: ../DA-003-windows-isolation/spec.md
  title: DA-003-windows-isolation spec.md
tags:
- 윈도우
- Windows
- WSL2
- PowerShell
- 격리
- 샌드박스
- 패럴렐즈
- 공유 폴더
---

# 언제 읽나

* 윈도우에서 명령 도구가 켜지지 않거나 거부될 때
* 윈도우 격리가 무엇을 막는지, 무엇을 준비해야 하는지 볼 때

# 주요 이름

| 이름 | 종류 | 있는 곳 |
|---|---|---|
| WSL2 방식 (bash) | 격리 | [plan](<../DA-003-windows-isolation/plan.md>) |
| 내장 격리 방식 (PowerShell 5.1) | 격리 | [plan](<../DA-003-windows-isolation/plan.md>) |

# 핵심 결정

* WSL2 → 내장 격리 순서로 시험하고, 둘 다 안 되면 도구를 끄고 이유를 알린다.
* 맥 등의 공유 폴더가 붙어 있으면 내장 격리로는 실행하지 않는다.

# 문서

* [spec](<../DA-003-windows-isolation/spec.md>) - 무엇을 왜 만드는지, 요구사항 · 성공 기준, 지금 상태(머리말)
* [plan](<../DA-003-windows-isolation/plan.md>) - 구조와 설계, 확인한 사실
* [tasks](<../DA-003-windows-isolation/tasks.md>) - 작업 목록과 끝난 것

# 관련 스펙

* [DA-002 읽기 전용 bash로 폴더 · 파일 둘러보기](<DA-002-readonly-bash.md>) - 맥 · 리눅스 판. 먼저 읽을 것
