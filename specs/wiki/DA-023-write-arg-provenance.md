---
type: Spec
title: "DA-023 쓰기 도구 인자 출처 표시"
description: 저장할 파일 이름 · 폴더가 사용자 말이 아니라 문서 글에서만 나왔으면 승인하기 전에 알리고 기록한다. 1단계는 경고만.
resource: ../DA-023-write-arg-provenance/spec.md
sources:
- id: s1
  resource: ../DA-023-write-arg-provenance/spec.md
  title: DA-023-write-arg-provenance spec.md
tags:
- 인자 출처
- 오염 추적
- 승인 카드
- 파일 이름
- 저장 위치
- 숨은 지시
- 프롬프트 인젝션
- 경고
- provenance
- taint tracking
- approval
- prompt injection
---

# 언제 읽나

* 승인 카드에 무엇을 더 보일지 정할 때
* 새 쓰기 도구를 만들며 보호할 인자를 정할 때
* 문서 속 지시로 파일이 저장되려 한 일을 되짚을 때

# 주요 이름

| 이름 | 종류 | 있는 곳 |
|---|---|---|
| `ToolSpec.guarded_args` | 보호할 인자 이름 | `packages/da_core/da_core/contracts.py` |
| `check_args` | 출처 견주기 | `packages/da_agent/da_agent/provenance.py` |
| `ProvenanceNote` | 결과 | `packages/da_core/da_core/contracts.py` |
| `[guard.provenance]` | 설정 | `config/config.toml` |

# 핵심 결정

* 출처는 사용자 말 · 문서 글 · 모델이 지음 · 확인 못 함 네 가지. 문서 글일 때만 경고한다.
* 사용자 지침 메모리와 레시피는 사용자 말, 하위 에이전트의 결과는 문서 글로 본다.
* 대화 요약은 사용자 말로 보지 않는다.
* 저장 도구 자신의 결과는 문서 글로 보지 않는다(방금 지은 이름을 되돌려 주므로).
* 문서중앙화 저장은 승인 카드가 없어, 브라우저 확인 화면이 뜨기 전에 알린다.
* 거부는 DA-021 로 잰 뒤 2단계에서 정한다.

# 문서

* [spec](<../DA-023-write-arg-provenance/spec.md>) - 무엇을 왜 만드는지, 요구사항 · 성공 기준, 지금 상태(머리말)
* [plan](<../DA-023-write-arg-provenance/plan.md>) - 결정과 고치는 곳
* [tasks](<../DA-023-write-arg-provenance/tasks.md>) - 작업 목록과 끝난 것

# 관련 스펙

* [DA-015 저장 전 보안 등급 검사](<DA-015-save-grade-check.md>) - 승인 카드 · 알림 · 기록으로 옮기는 길
* [DA-004 문서 바로 읽기와 새 문서 만들기](<DA-004-document-tools.md>) - `create_document`
* [DA-014 관리자 잠금 정책 파일](<DA-014-policy-lock.md>) - 2단계 잠금
* [DA-021 인젝션 평가 문항 확장](<DA-021-inject-eval-data.md>) - 효과 측정
