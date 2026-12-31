---
type: Spec
title: "DA-009 한글(HWPX) · 엑셀(XLSX) · 파워포인트(PPTX) 문서로 저장하기"
description: 초안을 한글(.hwpx) · 엑셀(.xlsx)로 바꿔 내 PC(create_document)와 문서중앙화 내 폴더(mpower_save)에 저장. 파워포인트(.pptx)도 두 곳에(문서중앙화는 커넥터 0.9.0부터, 차트는 되고 그림 · 회사 양식은 안 됨). 내 PC 파워포인트에는 차트 · 그림을 넣고, 회사 파워포인트 양식의 디자인으로 만듦. 등록한 한글 양식의 칸 채우기(내 PC), 나중에 양식에 맞춘 초안으로 확장.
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
tags:
- 한글
- 한글 파일
- hwpx
- 엑셀
- xlsx
- 스프레드시트
- 파워포인트
- pptx
- 발표자료
- 슬라이드
- 차트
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
| `find_extras` · `PictureFinder` · `TURN_PICTURES` | 차트 · 그림 찾기 | `pptx_extras.py` (같은 폴더) |
| `open_design` · `DesignWriter` | 파워포인트 양식 읽기 · 디자인으로 쓰기 | `pptx_design.py` (같은 폴더) |
| `make_zip` · `ContentError` | zip · XML 공용 도우미 | `office_parts.py` (같은 폴더) |
| `file_writer` | mpower_save 가 쓰는 포트 | `packages/da_tool_mpower/da_tool_mpower/save_block.py` |
| `HwpxTemplate` | 양식 칸 찾기 · 채우기 | `packages/da_tool_document/da_tool_document/hwpx_template.py` |
| `TemplateStore` | 등록한 양식 목록, 모델이 쓴 글을 칸으로 나누기 | `template_store.py` (같은 폴더) |
| `[tools.create].extensions` · `templates` · `picture_dirs` · `pptx_design` | 설정 | `config/config.toml` |

# 핵심 결정

* 새 블록 없이 create_document · mpower_save 에 형식을 더한다. 승인 · 새 파일만 · 덮어쓰기 없음 규칙은 그대로다.
* 워드 · 한글 · 엑셀 · 파워포인트 변환이 같은 Markdown 파서를 써서 승인 화면의 글과 파일이 맞게 한다. 엑셀은 표 밖의 글도 A열에 넣는다.
* 양식은 `{{칸}}` 자리만 바꾸고 칸 밖 XML 은 그대로 둔다. 자리만 채운 말('미지정')은 저장 전에 돌려보낸다. 이름 · 요일 지어냄은 승인 화면에서 사람이 본다.
* 엑셀에 수식을 만들지 않는다. `=` 로 시작하는 칸은 글자다.
* 한글 · 엑셀 변환기는 표준 라이브러리만 쓰고 커넥터에 복사한다(DA-007). 엠파워 쪽 검사 · 확인 화면은 커넥터 MC-008.
* pptx 는 `python-pptx` 로 만들고 내 PC와 문서중앙화(커넥터 0.9.0부터)에 저장한다. 제목 하나가 슬라이드 한 장이고, 넘치면 다음 장으로 이어 글이 빠지지 않게 한다. 문서중앙화에는 차트까지 저장되고, 그림 · 회사 양식이 든 파일은 커넥터가 거절한다(MC-009).
* 차트 숫자는 승인 화면의 표에서만 온다. 그림은 붙인 것과 설정한 폴더에서만 찾고, 새로 그리지 않는다.
* 파워포인트 양식은 장을 복사해 견본 글만 바꾼다. 쓸 장은 규칙으로 고르고 화면에서 확인한다.
* 나중에 내 PC · 문서중앙화의 문서 양식에 맞춰 초안을 쓰는 기능으로 넓힌다(spec-v3 9장). 저장 길은 bytes 만 받게 둔다.

# 문서

* [spec-v5](<../DA-009-hwpx-create/spec-v5.md>) - 최신판: 차트 · 그림 · 파워포인트 양식 (더한 것만 적음)
* [spec-v4](<../DA-009-hwpx-create/spec-v4.md>) - 파워포인트 저장
* [spec-v3](<../DA-009-hwpx-create/spec-v3.md>) - 한글 · 엑셀: 무엇을 왜 만드는지, 요구사항 · 성공 기준, 확장 방향
* [plan-v3](<../DA-009-hwpx-create/plan-v3.md>) - 구조와 설계, 엑셀 배치 규칙
* [tasks-v3](<../DA-009-hwpx-create/tasks-v3.md>) - 작업 목록
* [spec](<../DA-009-hwpx-create/spec.md>) · [spec-v2](<../DA-009-hwpx-create/spec-v2.md>) - 앞 판 (한글 · 내 PC만)

# 관련 스펙

* [DA-004 문서 바로 읽기와 새 문서 만들기](<DA-004-document-tools.md>) - create_document 의 저장 규칙
* DA-005 문서중앙화(MPower v10) 커넥터(공개하지 않음) - mpower_save 가 쓰는 커넥터
* 커넥터 저장소 MC-008 - 커넥터가 hwpx · xlsx 를 받아 검사 · 확인 화면 · 올리기
