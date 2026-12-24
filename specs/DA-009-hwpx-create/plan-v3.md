# Implementation Plan: DA-009 한글(HWPX) · 엑셀(XLSX) 문서로 저장하기 — 내 PC와 문서중앙화

- **Spec**: [spec-v3.md](spec-v3.md) · **작성일**: 2026-12-21 · **상태**: Draft v3 — 1단계 구현 끝(12-21), 실제 구현과 다른 점은 맨 아래 "구현 메모" (v2: [plan-v2.md](plan-v2.md))
- **기준 커밋**: deepagent `69cb15f` · 커넥터 0.7.0 · **백로그 ID**: DP-001
- **짝 계획(커넥터)**: 커넥터 저장소 `specs/MC-008-save-hwpx-xlsx/plan.md`

## Summary
`da_tool_document` 에 **공용 파서 `md_blocks.py`** 와 변환기 **`hwpx_file.py` · `xlsx_file.py`** 를 더한다(표준 라이브러리만). `create_document` 와 `mpower_save` 가 확장자로 변환기를 고르는 **한 함수(`office_writer.write_file(name, text) -> bytes`)** 를 함께 쓴다. 커넥터에는 같은 변환기 파일을 복사하고(MC-008), 커넥터가 hwpx · xlsx 를 받아 검사 · 확인 화면 · 올리기를 한다. 양식 채우기(2단계)는 v2 그대로, 3단계 "양식에 맞춘 초안"은 자리만 남긴다.

## Technical Context
| 바꿀 곳 | 지금 | 바꿈 |
|---|---|---|
| `da_tool_document/create_block.py` | `DEFAULT_EXTENSIONS = [".md", ".txt", ".docx"]`, `_prepare` 가 `.docx` 면 `markdown_to_docx` | `.hwpx` · `.xlsx` 추가, `_prepare` 는 `office_writer.write_file` 하나만 부름 |
| `da_tool_document/docx_file.py` | 정규식으로 줄 변환 | `md_blocks.parse_markdown` 을 쓰게 정리(결과 bytes 는 같아야 함 — 고정 시험) |
| `da_tool_mpower/save_block.py` | `to_docx(text) if .docx else utf-8`, 설명 "(.docx · .md · .txt)" | 포트 `docx_writer` → **`file_writer`**(이름 + 글 → bytes), 설명에 `.hwpx` · `.xlsx` |
| `da_app/app.py:97` | `"docx_writer": _write_docx` | `"file_writer": office_writer.write_file` (옛 포트 이름은 남기지 않음 — 쓰는 곳이 이 한 곳뿐) |
| `config/config.toml` `[tools.create]` | extensions 3개 | 예시에 `.hwpx` · `.xlsx` (기본 목록은 tasks T001에서 사용자 확인) |
| 커넥터 `saver.py` · `savetool.py` · `docx_writer.py` | `SAVE_EXTENSIONS` 3개, `check_docx` | MC-008 에서 다룸 |

- 의존성: 새 것 없음. 표준 `zipfile` · `xml.sax.saxutils.escape`. 검사에만 `lxml`(이미 고정).
- 읽기 확인: `read_block.py` · 파서가 `.hwpx` · `.xlsx` 를 이미 읽음 → 왕복 시험.

## Constitution Check
| 원칙 | 이 계획 |
|---|---|
| 독립 블록 + config 한 절 | 블록을 새로 만들지 않음, `[tools.create]` 값만 ✔ |
| 쓰기 동작은 매번 승인 | 내 PC: DA-004 승인 그대로. 엠파워: 커넥터 확인 화면 그대로 ✔ |
| 외부 LLM으로 문서 글 전송 금지 | 변환은 로컬 코드만 ✔ |
| deepagent ↔ 커넥터 서로 import 금지 (DA-007) | 변환기는 복사, 같은 시험 표본으로 결과 비교 ✔ |
| 고정 판 · 새 의존성 | 없음 ✔ |

## Project Structure
```
packages/da_tool_document/da_tool_document/
├── md_blocks.py        # 새: parse_markdown(text) -> list[Block] — docx · hwpx · xlsx 공용
├── office_writer.py    # 새: write_file(name, text) -> bytes — 확장자로 변환기 고름 (.md · .txt 는 utf-8)
├── docx_file.py        # md_blocks 를 쓰게 정리
├── hwpx_file.py        # 새: markdown_to_hwpx(text) / blocks_to_hwpx(blocks)
├── office_parts.py     # 새(구현 때 더함): zip 만들기 · XML 글자 이스케이프 · ContentError
├── xlsx_file.py        # 새: markdown_to_xlsx(text) / blocks_to_xlsx(blocks)
└── hwpx_template.py    # 2단계: fill_template(path, fields) -> bytes
packages/da_tool_mpower/da_tool_mpower/save_block.py   # file_writer 포트, 설명
packages/da_app/da_app/app.py                          # 포트 연결
tests/samples/office/   # 새: 시험 Markdown(한글 10 · 엑셀 6) + 기대 bytes 해시 — 커넥터에 같은 폴더를 복사
tests/test_document.py · tests/test_mpower_save.py
```

## Phase 0: Research
1. HWPX 최소 구성 · 직접 생성본 열림 비교 (v2 Phase 0 그대로).
2. **XLSX 최소 구성**: `[Content_Types].xml` · `_rels/.rels` · `xl/workbook.xml` · `xl/_rels/workbook.xml.rels` · `xl/worksheets/sheet1.xml` · `xl/styles.xml` · `xl/sharedStrings.xml`. 글은 sharedStrings(또는 inlineStr), 숫자는 `<v>`. 엑셀 · 한셀 · 리브레오피스에서 열리는 최소 구성을 확인(ECMA-376).
3. **같은 bytes**: zip 항목 날짜를 고정(1980-01-01)하고 항목 순서를 고정해, 같은 입력이면 같은 bytes 가 나오게 한다 → SC-005 를 해시로 비교.
4. 열림 확인 환경: 고객이 쓰는 한글 · 엑셀 · 한셀 판.

## Phase 1: Design

### data-model
```python
# md_blocks.py
Block = Heading(level, runs) | Paragraph(runs) | ListItem(level, ordered, number, runs) | Table(rows: list[list[runs]])
runs = [(text, is_bold)]
```

### 엑셀 배치 규칙 (`blocks_to_xlsx`)
| 블록 | 시트에 |
|---|---|
| Heading | A열 한 칸, 굵게 |
| Paragraph | A열 한 칸. `**` 표시는 지우고, 줄 전체가 굵을 때만 칸을 굵게 (칸 안 부분 서식은 1단계 밖) |
| ListItem | A열 한 칸, 앞에 들여쓰기 빈칸 + `•` 또는 `1.` |
| Table | 머리줄부터 A열에서 시작하는 격자, 머리줄 굵게 |
| 블록 사이 | 빈 줄 하나 |

숫자 판단: `^-?\d{1,3}(,\d{3})+(\.\d+)?$` 또는 `^-?\d{1,15}(\.\d+)?$` 이고 앞이 `0`(소수 `0.5` 제외)이 아니면 숫자. 쉼표 있는 값은 숫자 서식 `#,##0`. 그 밖은 글자. `= + - @` 로 시작하는데 숫자가 아니면 글자(그대로 sharedStrings).

### 포트 계약 (deepagent 안)
```python
file_writer(name:str, text:str) -> bytes   # 지원하지 않는 확장자는 ValueError, 넣을 수 없는 글자도 ValueError
```

### 도구 설명 (변경 부분)
- `create_document`: "워드는 .docx, 한글은 .hwpx, 엑셀은 .xlsx — 엑셀은 표 중심 문서에"
- `mpower_save`: `file_name: 예: 출장비 정리.docx (.docx · .hwpx · .xlsx · .md · .txt)`

### 3단계를 위한 자리 (spec 9장)
- 변환기마다 `blocks_to_X(blocks)` 와 나중의 `fill_X(template_bytes, fields)` 를 나란히 둘 수 있게 모듈을 나눔. 저장 길은 bytes 만 받음.

### quickstart 검증 절차
1. config.local.toml `[tools.create].extensions` 에 `.hwpx` · `.xlsx`
2. `deepagent ask "다음 주 팀 회의 안건을 한글 파일로 만들어줘"` → 승인 → 한글에서 열기
3. `deepagent ask "이번 달 출장비 표를 엑셀로 만들어줘"` → 승인 → 엑셀에서 합계 확인
4. MC-008 커넥터를 켜고 `deepagent ask "그 출장비 표를 엑셀로 엠파워 내 폴더에 저장해줘"` → 확인 화면 → [저장] → 웹에서 확인

## Complexity Tracking
| 더한 복잡도 | 이유 | 버린 더 단순한 안 |
|---|---|---|
| 공용 파서 | 세 변환이 같은 규칙이어야 승인 글 = 파일 | 변환기마다 정규식 → 규칙이 어긋남 |
| 변환기를 커넥터에 복사 | 서로 import 금지(DA-007), 설치본에 새 꾸러미 금지 | 공용 저장소 → 판 맞추기 부담 |
| zip 날짜 · 순서 고정 | 두 길 · 두 저장소 결과를 해시로 비교 | 열어서 XML 비교 → 시험이 복잡 |

## 위험과 대책
| 위험 | 대책 |
|---|---|
| 생성 파일이 한글 · 엑셀에서 안 열림 | Phase 0 최소 구성 확인, 시험 표본 사람 확인(SC-001) |
| 두 저장소의 변환기가 어긋남 | 같은 표본 · 같은 기대 해시, 한쪽을 고치면 다른 쪽 시험이 실패 |
| 엑셀 숫자 판단 실수(전화번호가 숫자로) | 앞 0 · 15자리 넘음 · 하이픈 섞임은 글자, 시험 표본에 넣음 |
| 수식 주입 | 수식 요소를 만드는 코드가 없음 + 검사(SC-004) |
| 예전 커넥터에 hwpx 를 보냄 | 커넥터의 거절 글을 그대로 전함(US3-2) |

## 구현 메모 (2026-12-21, 실제로 만든 것)

- `hwpx_base/` 폴더는 만들지 않았다. 고정 XML 은 `hwpx_file.py` 안의 상수로 둔다 → 커넥터에 파일 하나만 복사하면 된다.
- 공용 도우미 `office_parts.py` 를 더했다: `make_zip`(날짜 1980-01-01 · 순서 고정), `xml_text` · `xml_attribute`(XML 1.0 에 못 넣는 글자는 ValueError), `ContentError`(`user_message` 를 가진 ValueError), 목록 표시 `• ◦ ▪`.
- 커넥터(MC-008)에 복사할 파일: `md_blocks.py` · `office_parts.py` · `hwpx_file.py` · `xlsx_file.py`. `office_writer.py` 는 docx 를 부르므로 복사하지 않는다.
- 한글 문단 간격: 본문 문단 아래 6pt, 목록 항목 아래 2pt (뷰어에서 문단이 붙어 보여 더함).
- 엑셀 숫자: 적힌 모양 그대로 보일 때만 숫자 칸(`0` · `#,##0` · `0.0…` · `#,##0.00…`). 앞자리 0 · 끝자리 0 소수 · 16자리 이상 · `-0` 은 글자.
- 측정 · 확인 결과는 평가 보고서(공개하지 않음).

## 구현 메모 — 2단계 양식 채우기 (2026-12-25, 실제로 만든 것)

- XML 을 다시 쓰지 않고 바꿀 자리만 잘라 넣는다(`hwpx_template.py`). 그래서 칸 밖이 원본과 같다. 글이 바뀐 문단의 줄 위치 정보(`linesegarray`)만 지운다 — 남기면 글이 겹치거나 한글이 열지 않는다.
- 칸 값은 JSON 이 아니라 `## 칸이름` + 글로 받는다. 승인 화면에서 읽기 쉽고 등급 검사(DA-015)가 같은 글을 본다.
- `template` 인자는 쓸 수 있는 양식이 있을 때만 생긴다. 없으면 도구 설명이 예전과 같다.
- '미지정' · '(기입)' 처럼 자리만 채운 한 줄은 저장 전에 돌려보낸다(`is_placeholder`). 도구 설명만으로는 줄지 않았다.
- 문서중앙화 저장(`mpower_save`)과 커넥터는 바꾸지 않았다.
