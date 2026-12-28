---
type: Spec
title: "DA-032 파싱 · 청킹 결과 보기 · 검수"
description: deepagent parse 명령과 웹 색인 탭의 파싱 보기로 파서가 문서를 어떻게 읽고 잘랐는지 보이고, 문제 있는 청크를 기록해 파서 회귀 문항으로 씀.
resource: ../DA-032-parse-view-review/spec.md
sources:
- id: s1
  resource: ../DA-032-parse-view-review/spec.md
  title: DA-032-parse-view-review spec.md
tags:
- 파싱 결과 보기
- 청크 보기
- 청킹 확인
- 파서 문제
- 표 깨짐
- hwp 파싱
- 문제 있음 표시
- parse 명령
- parse_issues
- chunk preview
- parser review
---

# 언제 읽나

* 답이 틀린 이유가 파싱인지 검색인지 가를 때
* `deepagent parse` 명령의 출력 · 종료 코드를 볼 때
* 웹 [색인] 탭에서 문서의 청크를 보이는 방식을 볼 때
* 파서 문제 기록(parse_issues.jsonl)에 무엇을 남기고 무엇을 남기지 않는지 볼 때

# 핵심 결정

* DA-001 의 `parse` 명령(T017)을 이 스펙이 이어받는다.
* `parse` 는 서버 없이 파서만 연다. 청킹 설정은 색인과 같은 [parser.chunk] 를 쓴다.
* 웹 파싱 보기는 원본 파일을 다시 읽고, 색인 당시와 설정이 다르면 알린다.
* 문제 기록은 파일 지문 · 청크 번호 · 문제 종류만 남기고, 글은 기본으로 남기지 않는다.
* 표 칸 위치 · OCR 신뢰도는 파서가 주지 않아 보이지 않는다.

# 문서

* [spec](<../DA-032-parse-view-review/spec.md>) - 무엇을 왜 만드는지, 요구사항 · 성공 기준, 지금 상태(머리말)
* [plan](<../DA-032-parse-view-review/plan.md>) - 결정과 고치는 곳
* [tasks](<../DA-032-parse-view-review/tasks.md>) - 작업 목록

# 관련 스펙

* [DA-001 에이전트 CLI와 사내 문서 검색 · 색인](<DA-001-agent-cli-rag.md>) - 파서 · 청킹 · CLI 의 바탕, US4
* [DA-024 웹 화면에서 색인하고 찾기](<DA-024-web-media-search.md>) - [색인] 탭
* [DA-008 실행 이력(감사 로그) 조회](<DA-008-run-history.md>) - 글 내용 저장 기본 끔
