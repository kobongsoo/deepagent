---
type: Spec
title: "DA-033 권한 진단 명령 (acl check)"
description: deepagent acl check 로 문서 하나가 왜 보이나 · 안 보이나를 색인 여부 · 문서 그룹 · 관리서버 판정 · 확인 시각 · 지연으로 보이고 실행 기록에 남김.
resource: ../DA-033-acl-check/spec.md
sources:
- id: s1
  resource: ../DA-033-acl-check/spec.md
  title: DA-033-acl-check spec.md
tags:
- 권한 진단
- 권한 확인
- 왜 안 보이나
- 문서 안 나옴
- 접근 권한
- 관리서버 판정
- 문서중앙화 권한
- ACL 그룹
- 0건 처리
- acl check
- permission check
- access diagnosis
- fail-closed
---

# 언제 읽나

* 사용자가 "왜 이 문서가 검색에 안 나오나 · 왜 보이나" 를 물을 때
* `deepagent acl check` 명령의 출력 · 종료 코드 · 기록 줄을 볼 때
* 권한을 확인하지 못하면 0건으로 다루는 동작을 사람에게 설명할 때

# 핵심 결정

* 권한을 확인하지 못하면 비우는 동작과 그 계약 시험은 이미 있어 이 스펙은 손대지 않는다. 진단 명령은 그 동작을 말로 드러내기만 한다.
* 관리서버 판정은 검색 · 열기와 같은 `index_check` 를 쓴다. 판정은 허용 · 거부 · 확인 못 함 셋뿐이다(커넥터가 거부 이유를 주지 않음).
* 거부 · 확인 못 함이면 문서 이름 · 폴더 경로를 화면 · JSON · 기록 어디에도 내지 않는다(DA-006 FR-007).
* 로컬 문서는 검색과 같은 그룹 겹침 규칙으로 판정한다.
* 명령은 읽기만 한다. 승인 화면을 스스로 열지 않는다. 기록은 runs JSONL 의 `kind="acl_check"`.
* 웹 [색인] 탭 표시는 2단계.

# 문서

* [spec](<../DA-033-acl-check/spec.md>) - 무엇을 왜 만드는지, 요구사항 · 성공 기준, 지금 상태(머리말)
* [plan](<../DA-033-acl-check/plan.md>) - 결정과 고치는 곳
* [tasks](<../DA-033-acl-check/tasks.md>) - 작업 목록

# 관련 스펙

* DA-006 문서중앙화 색인(공개하지 않은 스펙) - 질문마다 관리서버에 권한 확인, 못 읽게 된 파일의 존재를 알리지 않음
* DA-005 문서중앙화 커넥터(공개하지 않은 스펙) - 커넥터 연결 · 허락
* [DA-008 실행 이력(감사 로그) 조회](<DA-008-run-history.md>) - 진단 기록이 남는 곳
* [DA-014 관리자 잠금 정책](<DA-014-policy-lock.md>) - 명령을 정책으로 끄기
