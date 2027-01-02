---
type: Spec
title: "DA-015 저장 전 보안 등급 검사 (moai_decide 연계)"
description: create_document · mpower_save 승인을 묻기 직전에 본문을 moai_decide /classify/text 로 판정해 예상 등급(C/S/O)을 승인 카드 · 웹 카드 · 실행 기록에 보임. 1단계는 경고만.
resource: ../DA-015-save-grade-check/spec.md
sources:
- id: s1
  resource: ../DA-015-save-grade-check/spec.md
  title: DA-015-save-grade-check spec.md
tags:
- 보안 등급
- 등급 검사
- 저장 전 검사
- 기밀
- C/S/O
- moai_decide
- 승인 카드
- 자동 분류
- DLP
- grade check
- pre-save review
- classify
---

# 언제 읽나

* 저장 승인 카드에 "예상 등급"이 어떻게 붙는지 볼 때
* moai_decide 서버 주소 · 키 · 검사 범위(조각 수)를 설정할 때
* 실행 기록에서 승인 전 기계 검토 결과를 찾을 때
* 등급에 따라 저장을 막는 기능(2단계)을 설계할 때

# 주요 이름

| 이름 | 종류 | 있는 곳 |
|---|---|---|
| `GradeChecker` · `GradeNote` | 포트 · 결과 규격 | `packages/da_core/da_core/ports.py` · `contracts.py` |
| `ToolSpec.review_arg` | 검사할 본문 인자 이름 (`content`) | `packages/da_core/da_core/contracts.py`, 블록 `create_block.py` · `save_block.py` |
| `MoaiGradeChecker` | moai_decide `POST /classify/text` 어댑터 | `packages/da_adapters/da_adapters/moai_grade.py` |
| `DocAgent._decide` | 승인 직전 검사 · approver 에 `note` 전달 | `packages/da_agent/da_agent/agent.py` |
| `ToolCallRecord.grade` | 실행 기록 칸 | `packages/da_core/da_core/contracts.py` |
| `review_grade` | 검사 부르기. 문서중앙화 저장은 `RunGuard.awrap_tool_call` 에서 | `packages/da_agent/da_agent/guard.py` |
| `make_grade_checker` | 설정 → 검사기 (사내 주소 검사) | `packages/da_app/da_app/grade_setup.py` |
| `grade_lines` | 결과 → 화면 글 | `packages/da_core/da_core/grade.py` |
| `[guard.classify]` | 설정 | `config/config.toml` |

# 핵심 결정

* moai_decide 의 규칙 · 모델을 deepagent 에 넣지 않고, 이미 있는 `/classify/text` API 를 HTTP 로 부른다.
* 서버는 한 번에 앞 1,500자만 판정하므로, 본문을 조각으로 나눠 앞에서부터 `max_chunks` 개만 보내고 가장 높은 등급을 쓴다. 검사 못 한 뒤쪽은 카드에 적는다.
* `mpower_save` 는 승인을 커넥터 화면에서 물으므로, 도구를 돌리기 전에 검사해 알림으로 보인다.
* 검사는 보여 주기만 한다. 서버가 꺼지거나 늦으면 "확인 못 함"으로 두고 승인 흐름은 그대로 간다.
* 예외는 하나다. 그림 만들기(`create_image`)는 설정 `auto_approve`를 켜면 공개(O) 등급일 때 승인을 묻지 않는다([DA-045](<DA-045-image-recipe.md>) US7).
* 1단계는 C 경고만. 저장 위치 등급과 비교해 막는 것(`on_higher = "deny"`)은 폴더 등급 정보가 생긴 뒤 2단계.
* 본문은 사내 주소의 moai_decide 로만 보낸다. 기록에는 등급 · 확률 · 글자 수만 남긴다.

# 문서

* [spec](<../DA-015-save-grade-check/spec.md>) - 무엇을 왜 만드는지, 요구사항 · 성공 기준, 지금 상태(머리말)
* [plan](<../DA-015-save-grade-check/plan.md>) - 승인 흐름에 끼우는 자리, 어댑터 · 설정 계약
* [tasks](<../DA-015-save-grade-check/tasks.md>) - 작업 목록과 끝난 것

# 관련 스펙

* [DA-004 문서 바로 읽기와 새 문서 만들기](<DA-004-document-tools.md>) - create_document
* DA-005 문서중앙화(MPower v10) 커넥터(공개하지 않음) - mpower_save
* [DA-008 실행 이력(감사 로그) 조회](<DA-008-run-history.md>) - 등급이 남는 기록
* [DA-010 로컬 웹 채팅 화면](<DA-010-local-web-chat.md>) - 웹 승인 카드
