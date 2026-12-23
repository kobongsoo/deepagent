---
type: Spec
title: "DA-018 문서 보안 등급 확인 도구 (moai_decide 연계)"
description: 이미 있는 문서의 보안 등급을 물으면 문서 글을 moai_decide /classify/text 로 보내 예상 등급(C/S/O)을 답하는 읽기 전용 도구 check_grade.
resource: ../DA-018-document-grade-tool/spec.md
sources:
- id: s1
  resource: ../DA-018-document-grade-tool/spec.md
  title: DA-018-document-grade-tool spec.md
tags:
- 보안 등급
- 등급 확인
- 문서 등급
- 기밀
- C/S/O
- moai_decide
- check_grade
- document grade
- classify
---

# 언제 읽나

* "이 문서 보안등급이 뭐야?"에 어떻게 답하는지 볼 때
* 등급 확인 도구가 보내는 글의 범위(권한 · 폴더 · 글자 수)를 볼 때
* 등급 확인을 폴더 전체나 문서중앙화로 넓히려 할 때

# 주요 이름

| 이름 | 종류 | 있는 곳 |
|---|---|---|
| `check_grade` | 도구 (읽기) | `packages/da_tool_document/da_tool_document/grade_block.py` |
| `GradeToolBlock` | 블록. `ReadToolBlock` 의 파일 찾기 · 권한 확인을 물려받음 | 같은 파일 |
| `grade_checker` | 포트. `make_grade_checker` 로 만든 긴 글용 검사기 | `packages/da_app/da_app/app.py` · `grade_setup.py` |
| `[tools.grade]` | 설정 (조각 수 · 시간) | `config/config.toml` |

# 핵심 결정

* 등급은 등급 서버의 응답만 쓴다. 서버가 답하지 않으면 등급을 말하지 않고, 폴더 이름이나 글로 짐작하지 말라고 모델에 알린다.
* 도구는 문서 글을 모델에 돌려주지 않는다. 등급 · 확률 · 글자 수 · 출처만 준다.
* 스위치는 `[guard.classify].enabled` 하나. 꺼져 있으면 도구가 목록에서 빠진다.
* 읽기 폴더는 관리자 정책을 거친 `[tools.read]` 값을 그대로 쓴다.
* 이름은 앞 번호 · 뒤 날짜를 빼고 찾는다. 내용이 같은 사본은 하나로, 다른 것이 여럿이면 고르지 않고 묻는다.
* 저장 전 검사(약 6,000자 · 3초)보다 길게 본다(약 30,000자 · 20초).

# 문서

* [spec](<../DA-018-document-grade-tool/spec.md>) - 무엇을 왜 만드는지, 요구사항 · 성공 기준, 지금 상태(머리말)
* [plan](<../DA-018-document-grade-tool/plan.md>) - 결정과 고치는 곳
* [tasks](<../DA-018-document-grade-tool/tasks.md>) - 작업 목록과 끝난 것

# 관련 스펙

* [DA-015 저장 전 보안 등급 검사](<DA-015-save-grade-check.md>) - 등급 서버 연결과 설정
* [DA-004 문서 바로 읽기와 새 문서 만들기](<DA-004-document-tools.md>) - 파일 찾기 · 권한 확인
* [DA-014 관리자 잠금 정책 파일](<DA-014-policy-lock.md>) - 읽기 폴더 제한
