---
type: Spec
title: "DA-031 서식 문서 항목 추출"
description: 계약서 · 공문 · 청구서 여러 건에서 정한 칸의 값을 뽑아 근거(문서 · 쪽 · 절)와 함께 표로 보이고, 원문에 없는 값은 확인 필요로 두는 도구 extract_fields · save_extracted.
resource: ../DA-031-form-field-extract/spec.md
sources:
- id: s1
  resource: ../DA-031-form-field-extract/spec.md
  title: DA-031-form-field-extract spec.md
tags:
- 항목 추출
- 칸 뽑기
- 서식 문서
- 계약서 금액 기간 담당자
- 여러 문서 표로 모으기
- 엑셀로 정리
- 확인 필요
- extract_fields
- save_extracted
- field extraction
- key-value extraction
- form understanding
---

# 언제 읽나

* 여러 문서에서 같은 항목(금액 · 기간 · 담당자)을 모아 표로 만드는 기능을 볼 때
* 칸 목록(YAML)을 만들거나 레시피에서 쓰려 할 때
* 뽑은 값의 근거 · 원문 대조 규칙을 볼 때

# 핵심 결정

* 칸 목록은 YAML 파일이나 사용자 말로 받는다. 도구 한 번이 여러 문서를 처리한다(질문당 도구 호출 상한 때문).
* 문서마다 칸과 관련 있는 조각만 사내 모델에 주고, 값마다 준 조각의 번호를 받는다. 준 조각에 없는 번호의 값은 버린다.
* 근거는 문서 · 쪽 · 절까지다. 표 칸(행 · 열) 위치는 파서를 넓힌 뒤에 한다.
* 뽑은 값은 모델 없이 원문과 대조한다(금액 · 날짜는 DA-022 표기 맞추기). 없으면 "확인 필요", 못 찾으면 "찾지 못함"이고 지어내지 않는다.
* 뽑기는 읽기 도구, 엑셀 저장은 따로 둔 쓰기 도구라 매번 승인한다. 저장할 값은 모델을 다시 거치지 않는다.
* 문서 글은 이 컴퓨터 · 사내 모델로만 보낸다. 기본은 꺼짐이다.

# 문서

* [spec](<../DA-031-form-field-extract/spec.md>) - 무엇을 왜 만드는지, 요구사항 · 성공 기준, 지금 상태(머리말)
* [plan](<../DA-031-form-field-extract/plan.md>) - 결정과 고치는 곳
* [tasks](<../DA-031-form-field-extract/tasks.md>) - 작업 목록

# 관련 스펙

* [DA-022 인용 내용 검사](<DA-022-citation-content-check.md>) - 금액 · 날짜 표기 맞추기와 원문 대조
* [DA-009 한글(HWPX) · 엑셀(XLSX) 문서로 저장하기](<DA-009-hwpx-create.md>) - xlsx 저장과 승인
* [DA-004 문서 바로 읽기와 새 문서 만들기](<DA-004-document-tools.md>) - 읽기 폴더 · 파일 읽기 규칙
* [DA-020 근거 블록 위조 방지](<DA-020-evidence-marker-guard.md>) - 문서 속 지시를 자료로만 다루기
