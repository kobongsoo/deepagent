---
type: Spec
title: "DA-046 문서의 [확인 필요]를 눈에 띄게"
description: 저장한 한글 · 워드 · 파워포인트 · 엑셀 문서와 템플릿, 승인 카드 미리보기에서 [확인 필요]를 굵은 주황 글자 + 노란 바탕으로 보임. 문서중앙화로 보내는 파일은 커넥터가 받는 모양까지만.
resource: ../DA-046-check-highlight/spec.md
sources:
- id: s1
  resource: ../DA-046-check-highlight/spec.md
  title: DA-046-check-highlight spec.md
tags:
- 확인 필요
- 강조
- 형광펜
- 고칠 곳 표시
- 빈 값
- placeholder
- highlight
- check_marks
---

# 언제 읽나

* 저장한 문서의 `[확인 필요]`가 어떻게 칠해지는지 볼 때
* 문서에 색을 넣으면 문서중앙화 커넥터가 거절하는 경우를 볼 때

# 주요 이름

| 이름 | 종류 | 있는 곳 |
|---|---|---|
| `CHECK_TEXT` · `split_checks` | 표시 찾기 규칙 | `da_tool_document/check_marks.py` |
| `HwpxCheckChars` · `mark_docx_runs` · `mark_pptx_runs` | 형식별 모양 바꾸기 | 같은 파일 |
| `DOC_CHECK` | 승인 카드 미리보기의 같은 규칙 | `web/static/doc_preview.js` |

# 핵심 결정

* 대괄호 안에 "확인 필요"가 있을 때만 표시로 본다. `[확인]` 단추는 아니다.
* 글자는 바꾸지 않고 모양만 바꾼다. 글꼴 · 크기는 그 자리의 것을 따른다.
* 커넥터 0.10.0 미만으로 보내는 한글 · 파워포인트와, 문서중앙화로 보내는 모든 엑셀은 굵게만 한다.

# 문서

* [spec](<../DA-046-check-highlight/spec.md>) - 무엇을 왜 만드는지, 요구사항 · 성공 기준
* [plan](<../DA-046-check-highlight/plan.md>) - 결정과 고치는 곳
* [tasks](<../DA-046-check-highlight/tasks.md>) - 작업 목록
* [사용설명서](<../DA-046-check-highlight/확인필요강조_사용설명서_20270101.md>) - 모양과 형식별 차이

# 관련 스펙

* [DA-009 한글 · 엑셀 · 파워포인트 저장](<DA-009-hwpx-create.md>) - 문서를 만드는 변환기
* [DA-010 로컬 웹 채팅 화면](<DA-010-local-web-chat.md>) - 승인 카드 미리보기
* [DA-044 레시피 자동 만들기](<DA-044-recipe-maker.md>) - 템플릿 채우기
