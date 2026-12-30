---
type: Spec
title: "DA-039 색인 전 파일 안전 검사 (매크로 · 암호 걸린 파일 · 선택 백신 엔진)"
description: 색인과 read_document 가 파일을 파싱하기 전에 매크로 · 암호 걸린 파일을 이 컴퓨터 안에서 검사해 건너뛰고, 이유를 parse_issues 와 색인 결과에 남김. ClamAV 는 있을 때만 쓰는 선택 엔진.
resource: ../DA-039-index-file-scan/spec.md
sources:
- id: s1
  resource: ../DA-039-index-file-scan/spec.md
  title: DA-039-index-file-scan spec.md
tags:
- 파일 안전 검사
- 색인 전 검사
- 매크로 탐지
- 매크로 문서
- 암호 걸린 파일
- 암호 문서
- 악성코드 검사
- 백신
- 반입 문서
- 건너뜀
- index.scan
- olefile
- oletools
- ClamAV
- clamd
- macro detection
- encrypted file
- malware scan
- file scan
---

# 언제 읽나

* 색인 · 바로 읽기 전에 파일을 검사하는 곳과 순서를 볼 때
* 매크로 · 암호 걸린 파일이 왜 색인되지 않았는지 알아볼 때
* `[index.scan]` 설정(on_detect · on_error · macro · check_read)의 뜻을 볼 때
* ClamAV(clamd)를 함께 쓰는 방법과 로컬만 허용하는 까닭을 볼 때
* parse_issues.jsonl 의 파일 단위 줄(scope=file)을 볼 때

# 핵심 결정

* 검사는 파싱 직전 두 곳: 색인 `Indexer._index_one`(파일 지문 뒤, 안 바뀜 판단 앞)과 `ReadToolBlock._open`(권한 확인 뒤).
* 검사기는 `da_core` 포트 `FileScanner`, 구현은 새 블록 `da_scan`. 꺼지면 검사기를 꽂지 않는다.
* 매크로는 olefile(BSD)로 직접 읽는다. oletools 는 GPLv3 인 pcodedmp 가 딸려 와 쓰지 않는다.
* 1단계 엔진은 매크로(Office VBA · 매크로 시트)와 암호(OOXML · 옛 Office · hwp · hwpx). PDF 암호는 경고만.
* ClamAV 는 선택. 이 컴퓨터의 clamd 소켓만 허용하고 시그니처는 내려받지 않는다.
* 기본은 꺼짐. 켜면 걸린 파일은 건너뛰고(skip), 검사 실패도 건너뛴다(fail-closed).
* 걸린 파일 기록은 DA-032 parse_issues.jsonl 에 파일 단위로. 매크로 코드 · 문서 글 · 경로는 남기지 않는다.
* check_grade 와 서식 추출도 읽기 전에 같은 검사를 거친다.
* hwp 매크로, 문서중앙화 색인 · mpower_read · parse 명령은 범위 밖(2단계).

# 문서

* [spec](<../DA-039-index-file-scan/spec.md>) - 무엇을 왜 만드는지, 요구사항 · 성공 기준, 지금 상태(머리말)
* [plan](<../DA-039-index-file-scan/plan.md>) - 결정과 고치는 곳, 형식별 검사 방법
* [tasks](<../DA-039-index-file-scan/tasks.md>) - 작업 목록

# 관련 스펙

* [DA-001 에이전트 CLI와 사내 문서 검색 · 색인](<DA-001-agent-cli-rag.md>) - 색인 · 파서의 바탕
* [DA-004 문서 바로 읽기와 새 문서 만들기](<DA-004-document-tools.md>) - read_document(파일 바로 읽기)
* [DA-032 파싱 · 청킹 결과 보기 · 검수](<DA-032-parse-view-review.md>) - parse_issues 장부를 다시 씀
* [DA-024 웹 화면에서 색인하고 찾기](<DA-024-web-media-search.md>) - [색인] 탭 결과 표시
* [DA-014 관리자 잠금 정책 파일](<DA-014-policy-lock.md>) - `[index.scan]` 잠그기
