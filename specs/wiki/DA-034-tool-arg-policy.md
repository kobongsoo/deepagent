---
type: Spec
title: "DA-034 도구별 인자 제약 정책"
description: 관리자 정책 파일의 [approval.<도구>] 절로 저장 도구의 확장자 · 글자 수 · 문서중앙화 폴더를 잠그고, 어긴 호출은 승인 카드가 뜨기 전에 거부해 실행 기록에 남김.
resource: ../DA-034-tool-arg-policy/spec.md
sources:
- id: s1
  resource: ../DA-034-tool-arg-policy/spec.md
  title: DA-034-tool-arg-policy spec.md
tags:
- 도구별 승인
- 인자 제약
- 저장 확장자 제한
- 글자 수 제한
- 문서중앙화 저장 폴더 제한
- 관리자 정책
- 승인 전 거부
- 정책으로 거부
- policy.toml
- approval constraints
- tool argument policy
- policy_constraint
---

# 언제 읽나

* 관리자가 저장 도구(create_document · mpower_save · save_extracted)의 확장자 · 글자 수 · 폴더를 잠그는 방법을 볼 때
* 승인 카드 없이 "정책으로 거부" 가 나온 까닭을 찾을 때
* 실행 기록의 `reason="policy_constraint"` · `violations` 칸의 뜻을 볼 때
* 도구별 승인 방식(mode)을 더 늘리려 할 때 (2단계)

# 핵심 결정

* 정책은 DA-014 의 `policy.toml` 에 `[approval.<도구>]` 절로 더한다. 사용자 config.toml 로는 걸거나 풀 수 없다.
* 1단계 키는 `mode`("always" 만) · `extensions` · `max_chars` · `folder_prefix`(mpower_save 만). 틀린 정책은 실행을 거부한다.
* 판정은 모델 없이 `da_core/arg_policy.py` 의 함수 하나가 하고, 승인 묻기 전(agent.py)과 도구 실행 직전(guard.py) 두 곳에서 부른다.
* 거부는 새 승인값을 만들지 않고 레시피 거부처럼 `reason` 칸으로 기록한다.
* 저장 폴더 상한은 이 스펙이 아니라 DA-014 의 `[output].within` 이 맡는다.
* 문서중앙화 폴더는 폴더 ID가 아니라 경로 글 접두로 비교하고 `..` 은 거부한다.

# 문서

* [spec](<../DA-034-tool-arg-policy/spec.md>) - 무엇을 왜 만드는지, 요구사항 · 성공 기준, 지금 상태(머리말)
* [plan](<../DA-034-tool-arg-policy/plan.md>) - 결정과 고치는 곳
* [tasks](<../DA-034-tool-arg-policy/tasks.md>) - 작업 목록

# 관련 스펙

* [DA-014 관리자 잠금 정책 파일](<DA-014-policy-lock.md>) - 정책 층 · 저장 폴더 상한
* [DA-023 쓰기 도구 인자 출처 표시](<DA-023-write-arg-provenance.md>) - 승인 카드의 출처 경고, 같은 검사 자리
* [DA-008 실행 이력(감사 로그) 조회](<DA-008-run-history.md>) - 거부 기록
* [DA-009 한글 공문서 만들기](<DA-009-hwpx-create.md>) - 저장 형식 · 양식
