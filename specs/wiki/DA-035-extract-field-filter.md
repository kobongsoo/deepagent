---
type: Spec
title: "DA-035 서식 추출 값 색인 저장 · 조건으로 찾기"
description: DA-031 로 뽑은 계약금액 · 기간 같은 값을 승인받아 색인 메타데이터로 저장하고, 금액 · 날짜 범위 조건으로 문서를 빠짐없이 찾음. 문서 검색에도 조건을 더함.
resource: ../DA-035-extract-field-filter/spec.md
sources:
- id: s1
  resource: ../DA-035-extract-field-filter/spec.md
  title: DA-035-extract-field-filter spec.md
tags:
- 조건 검색
- 계약금액으로 찾기
- 만료일로 찾기
- 추출 값 저장
- 메타데이터 검색
- 필터 검색
- 서식 추출
- 계약 관리
- find_by_fields
- save_fields_to_index
- metadata filter
- field filter search
---

# 언제 읽나

* "1억 이상 계약서", "2027년에 끝나는 계약" 처럼 값의 범위로 문서를 찾게 할 때
* 서식 추출(DA-031) 결과를 색인에 남기는 방식 · 승인 흐름을 볼 때
* `search_docs` 의 `filters` 인자를 볼 때
* 문서가 바뀐 뒤 저장 값을 어떻게 다루는지(낡음) 볼 때

# 핵심 결정

* 저장은 매번 승인, 상태가 "맞음"인 값만. 값은 모델이 다시 쓰지 않고 마지막 추출 표를 그대로 씀.
* 값은 문서 행이 아닌 별도 자리(MongoDB 는 `fields` 컬렉션)에 내용 지문과 함께 둠. 다시 색인해도 남고, 내용이 바뀌면 낡음으로 빼고 알림.
* 1단계 조건은 금액 · 날짜 · 기간의 범위만. 글자 조건은 2단계.
* 조건만 있는 질문은 `find_by_fields`(빠짐없는 목록), 조건 + 내용은 `search_docs(filters=…)`.
* 정규화는 DA-022 의 금액 · 날짜 읽기를 재사용. 모르면 정규화하지 않음.
* MongoDB 와 UNI-INDEX(이 컴퓨터의 파일) 색인에서 된다. UNI-INDEX 일 때 값은 deepagent 가 색인 파일 옆 SQLite 에 둔다. 서버에 둔 UNI-INDEX · 문서중앙화 문서는 제외.
* 기본 꺼짐. 실제 회사 서식으로 정확도를 확인한 뒤 켬.

# 문서

* [spec](<../DA-035-extract-field-filter/spec.md>) - 무엇을 왜 만드는지, 요구사항 · 성공 기준, 지금 상태(머리말)
* [plan](<../DA-035-extract-field-filter/plan.md>) - 결정과 고치는 곳
* [tasks](<../DA-035-extract-field-filter/tasks.md>) - 작업 목록

# 관련 스펙

* [DA-031 서식 문서 항목 추출](<DA-031-form-field-extract.md>) - 저장할 값을 뽑는 곳
* [DA-022 인용 내용 검사](<DA-022-citation-content-check.md>) - 금액 · 날짜 읽기 재사용
* [DA-001 에이전트 CLI와 사내 문서 검색 · 색인](<DA-001-agent-cli-rag.md>) - 색인 · search_docs
* [DA-008 실행 이력(감사 로그) 조회](<DA-008-run-history.md>) - 값 글 저장 기본 끔
* [DA-014 관리자 잠금 정책](<DA-014-policy-lock.md>) - 기능 끄기 잠금
