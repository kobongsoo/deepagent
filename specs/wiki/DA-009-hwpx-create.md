---
type: Spec
title: "DA-009 한글(HWPX) · 엑셀(XLSX) · 파워포인트(PPTX) 문서로 저장하기"
description: 초안을 한글(.hwpx) · 엑셀(.xlsx)로 바꿔 내 PC(create_document)와 문서중앙화 내 폴더(mpower_save)에 저장. 파워포인트(.pptx)도 두 곳에, 웹 문서(.html)는 내 PC에만. 없는 형식(json · xml 등)은 알리고 .md 로. 워드 · 한글 · 파워포인트에는(문서중앙화는 커넥터 0.10.0부터) 차트 · 도식(절차도 · 조직도) · 그림을 넣고, 회사 파워포인트 양식의 디자인으로 만듦. 기본 디자인(아이콘 · 카드 · 숫자 타일)은 양식이 있어도 그 색과 자리에 맞춰 씀. 등록한 한글 양식의 칸 채우기(내 PC), 나중에 양식에 맞춘 초안으로 확장.
resource: ../DA-009-hwpx-create/spec-v3.md
sources:
- id: s1
  resource: ../DA-009-hwpx-create/spec-v3.md
  title: DA-009-hwpx-create spec-v3.md
- id: s2
  resource: ../DA-009-hwpx-create/spec-v4.md
  title: DA-009-hwpx-create spec-v4.md
- id: s3
  resource: ../DA-009-hwpx-create/spec-v5.md
  title: DA-009-hwpx-create spec-v5.md
- id: s4
  resource: ../DA-009-hwpx-create/spec-v6.md
  title: DA-009-hwpx-create spec-v6.md
- id: s5
  resource: ../DA-009-hwpx-create/spec-v7.md
  title: DA-009-hwpx-create spec-v7.md
- id: s6
  resource: ../DA-009-hwpx-create/spec-v8.md
  title: DA-009-hwpx-create spec-v8.md
- id: s7
  resource: ../DA-009-hwpx-create/spec-v9.md
  title: DA-009-hwpx-create spec-v9.md
- id: s8
  resource: ../DA-009-hwpx-create/spec-v10.md
  title: DA-009-hwpx-create spec-v10.md
- id: s9
  resource: ../DA-009-hwpx-create/spec-v11.md
  title: DA-009-hwpx-create spec-v11.md
- id: s10
  resource: ../DA-009-hwpx-create/spec-v12.md
  title: DA-009-hwpx-create spec-v12.md
tags:
- 한글
- 한글 파일
- hwpx
- 엑셀
- xlsx
- 스프레드시트
- 파워포인트
- pptx
- html
- 웹 문서
- 저장 형식
- 발표자료
- 슬라이드
- 차트
- 도식
- 절차도
- 조직도
- 그림
- 디자인
- 공문
- 양식
- 템플릿
- template
- create_document
- mpower_save
- 문서중앙화 저장
- OWPML
- SpreadsheetML
---

# 언제 읽나

* "한글 파일로 만들어줘", "엑셀로 정리해줘", "파워포인트로 만들어줘"의 동작을 볼 때
* 엠파워(문서중앙화) 내 폴더에 hwpx · xlsx 로 저장하는 길을 볼 때
* Markdown 초안이 한글 · 엑셀 서식으로 바뀌는 규칙(엑셀 숫자 판단 · 수식 금지)을 볼 때
* 공문 양식 칸 채우기, 나중의 "양식에 맞춘 초안" 확장 방향을 볼 때

# 주요 이름

| 이름 | 종류 | 있는 곳 |
|---|---|---|
| `parse_markdown` | docx · hwpx · xlsx · pptx 공용 파서 | `packages/da_tool_document/da_tool_document/md_blocks.py` |
| `write_file` | 확장자로 변환기 고르기 | `packages/da_tool_document/da_tool_document/office_writer.py` |
| `markdown_to_hwpx` · `markdown_to_xlsx` | 변환 함수 | `hwpx_file.py` · `xlsx_file.py` (같은 폴더) |
| `markdown_to_pptx` | 슬라이드로 나누기 · 넘치면 이어 가기 | `pptx_file.py` (같은 폴더) |
| `markdown_to_html` | 웹 문서(.html) | `html_file.py` (같은 폴더) |
| `replace_extension` · `missing_extension` · `format_notice` | 없는 형식 바꾸기 · 빠진 확장자 · 알림 글 | `write_file.py` (같은 폴더) |
| `find_extras` · `PictureFinder` · `TURN_PICTURES` | 차트 · 그림 찾기 | `pptx_extras.py` (같은 폴더) |
| `find_diagrams` · `document_grid` | 도식 줄 읽기 · 워드와 한글의 칸 배치 | `diagram.py` (같은 폴더) |
| `rich_to_docx` · `rich_to_hwpx` · `draw_diagram` | 차트 · 도식 · 그림 넣기 | `docx_extras.py` · `hwpx_extras.py` · `pptx_diagram.py` (같은 폴더) |
| `DeckWriter` · `plan_cards` · `pick_icon` | 파워포인트 기본 디자인 · 카드와 절차도 · 아이콘 | `pptx_deck.py` · `pptx_cards.py` · `pptx_icons.py` (같은 폴더) |
| `open_design` · `DesignWriter` | 파워포인트 양식 읽기 · 디자인으로 쓰기 | `pptx_design.py` (같은 폴더) |
| `find_picture_place` | 표지에서 그림 놓을 빈 자리 찾기 | `pptx_cover.py` (같은 폴더) |
| `wordy_sections` · `reshape_sections` · `find_trend` | 문단 찾기 · 카드로 나누기 · 글 속 숫자로 차트 | `pptx_prose.py` (같은 폴더) |
| `make_palette` · `fix_miscopied` | 양식에서 색 뽑기 · 붙인 파일과 견주어 글자 고치기 | `pptx_palette.py` · `source_check.py` (같은 폴더) |
| `make_zip` · `ContentError` | zip · XML 공용 도우미 | `office_parts.py` (같은 폴더) |
| `file_writer` · `rich_file_writer` | mpower_save 가 쓰는 포트 (단순한 파일 · 차트와 그림까지) | `packages/da_tool_mpower/da_tool_mpower/save_block.py` |
| `HwpxTemplate` | 양식 칸 찾기 · 채우기 | `packages/da_tool_document/da_tool_document/hwpx_template.py` |
| `TemplateStore` | 등록한 양식 목록, 모델이 쓴 글을 칸으로 나누기 | `template_store.py` (같은 폴더) |
| `[tools.create].extensions` · `templates` · `picture_dirs` · `pptx_design` | 설정 | `config/config.toml` |

# 핵심 결정

* 새 블록 없이 create_document · mpower_save 에 형식을 더한다. 승인 · 새 파일만 · 덮어쓰기 없음 규칙은 그대로다.
* 워드 · 한글 · 엑셀 · 파워포인트 변환이 같은 Markdown 파서를 써서 승인 화면의 글과 파일이 맞게 한다. 엑셀은 표 밖의 글도 A열에 넣는다.
* 양식은 `{{칸}}` 자리만 바꾸고 칸 밖 XML 은 그대로 둔다. 자리만 채운 말('미지정')은 저장 전에 돌려보낸다. 이름 · 요일 지어냄은 승인 화면에서 사람이 본다.
* 없는 형식은 거절하지 않고, 승인 전에 알린 뒤 .md 로 저장한다. 모델이 확장자를 빼면 질문에서 형식을 읽는다.
* 웹 문서는 파일 하나로 끝나고 스크립트 · 바깥 주소가 없다.
* 엑셀에 수식을 만들지 않는다. `=` 로 시작하는 칸은 글자다.
* 한글 · 엑셀 변환기는 표준 라이브러리만 쓰고 커넥터에 복사한다(DA-007). 엠파워 쪽 검사 · 확인 화면은 커넥터 MC-008.
* pptx 는 `python-pptx` 로 만들고 내 PC와 문서중앙화(커넥터 0.9.0부터)에 저장한다. 제목 하나가 슬라이드 한 장이고, 넘치면 다음 장으로 이어 글이 빠지지 않게 한다. 문서중앙화에도 커넥터 0.10.0부터 내 PC와 같은 파일(그림 · 도식 · 회사 양식까지)을 보낸다(MC-010).
* 차트 숫자는 승인 화면의 표에서만 온다. 그림은 붙인 것과 설정한 폴더에서만 찾는다. 새로 그리는 것은 create_image(DA-045)가 하고, `문서초안작성` 레시피가 필요할 때 부른다.
* 차트와 도식은 그림 파일이 아니라 고칠 수 있는 차트 · 표 · 도형으로 넣는다. 한글은 차트 아래에 숫자 표를 함께 둔다.
* 커넥터가 0.10.0보다 낮거나 판을 알 수 없으면 문서중앙화에는 예전의 단순한 모양으로 보낸다. 저장 전 확인 방식은 커넥터에서만 고른다.
* 문단으로 적은 발표자료는 한 번 돌려보내고, 그래도 남으면 프로그램이 카드로 나눈다. 글에 묻힌 숫자는 단위가 같을 때만 차트로 그린다.
* 프로그램이 더하는 내용은 차트 표로 계산한 값(합계 · 평균 · 최고 · 증감 · 배수 · 연평균 성장)과 표지의 작성일뿐이고 승인 화면에 알린다.
* 상자 설명이 모두 [확인 필요] 인 도식은 돌려보낸다.
* 파워포인트 양식은 장을 복사해 견본 글만 바꾼다. 쓸 장은 규칙으로 고르고 화면에서 확인한다. 안쪽은 기본 디자인으로 그리고, 색은 테마가 아니라 눈에 보이는 색에서 뽑는다.
* 발표자료에는 표지(큰 제목 · 만든 그림)와 '감사합니다' 장이 늘 있다. 표지에 빈 자리가 없는 양식이면 그림은 첫 본문 장에 놓는다. 글이 빠뜨린 그림은 프로그램이 넣고 승인 화면에 알린다.
* `cover-picture: true` 레시피는 파워포인트에 표지 그림이 없으면 저장을 미루고 그림부터 만든다. 쓴 문서는 다시 쓰지 않는다. "그림은 넣지 마" 면 하지 않는다.
* `needs-source: true` 레시피는 쓸 자료(맞는 문서 · 붙인 파일 · 적어 준 내용)가 없으면 승인을 묻기 전에 멈추고 알린다. 그림도 만들지 않는다.
* 레시피가 저장하는 글은 영어 낱말이 섞이면 돌려보내고, 붙인 파일의 표와 견주어 잘못 옮긴 글자를 고친다.
* 나중에 내 PC · 문서중앙화의 문서 양식에 맞춰 초안을 쓰는 기능으로 넓힌다(spec-v3 9장). 저장 길은 bytes 만 받게 둔다.

# 문서

* [spec-v12](<../DA-009-hwpx-create/spec-v12.md>) - 최신판: 웹 문서 저장, 없는 형식 알림 (더한 것만 적음)
* [저장 형식 사용설명서](<../DA-009-hwpx-create/저장형식_사용설명서_20270102.md>)
* [spec-v11](<../DA-009-hwpx-create/spec-v11.md>) - 파워포인트 보고서를 문단 대신 차트 · 카드로, 표지 작성일 (더한 것만 적음)
* [spec-v10](<../DA-009-hwpx-create/spec-v10.md>) - 문서중앙화에도 차트 · 도식 · 그림 · 회사 양식 (더한 것만 적음)
* [spec-v9](<../DA-009-hwpx-create/spec-v9.md>) - 템플릿 발표자료의 표지 그림 · 끝 장, 저장 실패 알림 (더한 것만 적음)
* [spec-v8](<../DA-009-hwpx-create/spec-v8.md>) - 회사 템플릿 위의 새 디자인, 저장 전 글 바로잡기 (더한 것만 적음)
* [spec-v7](<../DA-009-hwpx-create/spec-v7.md>) - 파워포인트 기본 디자인, 말하지 않아도 알아서 넣기 (더한 것만 적음)
* [spec-v6](<../DA-009-hwpx-create/spec-v6.md>) - 워드 · 한글의 차트 · 그림, 도식, 초안에 그림 그려 넣기 (더한 것만 적음)
* [spec-v5](<../DA-009-hwpx-create/spec-v5.md>) - 차트 · 그림 · 파워포인트 양식 (더한 것만 적음)
* [spec-v4](<../DA-009-hwpx-create/spec-v4.md>) - 파워포인트 저장
* [spec-v3](<../DA-009-hwpx-create/spec-v3.md>) - 한글 · 엑셀: 무엇을 왜 만드는지, 요구사항 · 성공 기준, 확장 방향
* [plan-v3](<../DA-009-hwpx-create/plan-v3.md>) - 구조와 설계, 엑셀 배치 규칙
* [tasks-v3](<../DA-009-hwpx-create/tasks-v3.md>) - 작업 목록
* [spec](<../DA-009-hwpx-create/spec.md>) · [spec-v2](<../DA-009-hwpx-create/spec-v2.md>) - 앞 판 (한글 · 내 PC만)

# 관련 스펙

* [DA-004 문서 바로 읽기와 새 문서 만들기](<DA-004-document-tools.md>) - create_document 의 저장 규칙
* DA-005 문서중앙화(MPower v10) 커넥터(공개하지 않음) - mpower_save 가 쓰는 커넥터
* 커넥터 저장소 MC-008 - 커넥터가 hwpx · xlsx 를 받아 검사 · 확인 화면 · 올리기
