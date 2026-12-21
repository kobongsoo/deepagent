# Implementation Plan: DA-009 한글(HWPX) 문서로 저장하기

- **Spec**: [spec.md](spec.md) · **작성일**: 2026-12-21 · **상태**: Draft v2 (2026-12-21 확인 질문 답 반영, spec-v2.md 기준)
- **기준 커밋**: deepagent `69cb15f` (맥북 로컬, 처음 작성은 공개판 `9d3c5b3` 기준) · **백로그 ID**: DP-001

## Summary
`da_tool_document` 블록 안에 **`hwpx_file.py`(Markdown → HWPX)** 를 더하고, `CreateToolBlock` 이 `.hwpx` 를 허용 형식으로 받게 한다(1단계). 2단계에서 **양식 템플릿 채우기**(`hwpx_template.py`, `[tools.create].templates`)를 더한다. 저장 규칙 · 승인 · 덮어쓰기 없음은 DA-004 그대로 쓴다. 새 블록은 만들지 않는다.

## Technical Context
- 바꿀 곳: `packages/da_tool_document/da_tool_document/create_block.py`
  - `DEFAULT_EXTENSIONS = [".md", ".txt", ".docx"]` — "만들 수 있는 형식 전부" → `.hwpx` 추가
  - `_prepare(file_name, content)` — `.docx` 면 `markdown_to_docx(text)` 로 bytes 를 만들고 실패하면 승인 전에 오류 → 같은 분기에 `.hwpx`
  - 도구 설명(prompt) "워드 파일은 .docx" → 한글 파일 안내 추가
- 참고 구현: `docx_file.py` — 정규식(HEADING · LIST_ITEM · TABLE_RULE · BOLD · CELL_BORDER)으로 줄 단위 변환. **같은 파서를 공용 함수로 떼어 두 변환이 함께 쓴다**(`md_blocks.py`)
- 저장: `write_file.py` `clean_file_name` · `resolve_output_dir` · `save_new_file`(변경 없음 — 확장자 목록만 받음)
- 의존성: 표준 `zipfile` · `xml`(lxml==6.2.1 이미 고정)로 직접 생성(2026-12-21 확정). `python-hwpx` 는 쓰지 않음 → 새 의존성 없음
- 읽기 확인: `read_block.py` 가 `.hwpx` 를 이미 읽음(파서 `struct_docparse`) → 왕복 시험에 씀
- 시험: `tests/test_document.py` 에 hwpx 시험 추가, 표본은 `tests/samples/hwpx/`

## Constitution Check
| 원칙 | 이 계획 |
|---|---|
| 독립 블록 + config 한 절 | 기존 `da_tool_document` 블록 · 기존 `[tools.create]` 절에 값만 더함(extensions에 `.hwpx`, 2단계 `templates`) ✔ |
| 실제 주소 · 비밀값은 config.local.toml · env: | 해당 없음. 고객 양식 파일 경로는 config.local.toml 에 ✔ |
| 쓰기 동작은 매번 승인 | DA-004 승인 경로 그대로 ✔ |
| 외부 LLM으로 문서 글 전송 금지 | 변환은 로컬 코드만 ✔ |
| tests/eval · report | 변환 시험 + DA-004 만들기 측정에 hwpx 5문항 + 사용설명서 4.12 보강 ✔ |
| `[bong][날짜]` 주석 | ✔ |
| 고정 판(나온 지 2주 넘은 판) | 새 패키지를 쓰면 판 고정, 아니면 의존성 추가 없음 ✔ |

## Project Structure
```
packages/da_tool_document/da_tool_document/
├── create_block.py     # .hwpx 허용 · _prepare 분기 · (2단계) template 인자
├── md_blocks.py        # 새: Markdown 줄 → 블록 목록(제목 · 문단 · 목록 · 표) — docx · hwpx 공용
├── docx_file.py        # md_blocks 를 쓰게 정리 (출력 결과는 바뀌지 않아야 함)
├── hwpx_file.py        # 새: markdown_to_hwpx(text) -> bytes
├── hwpx_base/          # 새: 고정 XML 조각(version.xml · META-INF · header.xml 글자 · 문단 모양)
└── hwpx_template.py    # 2단계: fill_template(path, fields) -> bytes
config/config.toml      # [tools.create] extensions 예시에 .hwpx, (2단계) templates 예시
config/templates/hwpx/README.md   # 2단계: 양식 등록 방법 (양식 파일 자체는 git 에 넣지 않음)
tests/test_document.py  # hwpx 시험
tests/samples/hwpx/     # 시험 Markdown 10종, 기대 XML 조각
report/CLI_사용설명서_*.md
```

## Phase 0: Research
1. **HWPX 최소 구성**: `mimetype`(첫 항목, 압축 안 함, `application/hwp+zip`) · `version.xml` · `META-INF/container.xml` · `META-INF/manifest.xml` · `Contents/content.hpf` · `Contents/header.xml`(글꼴 · 글자 모양 · 문단 모양 · 스타일) · `Contents/section0.xml`(본문) · `settings.xml`. 한글에서 만든 빈 문서를 풀어 꼭 필요한 항목을 확인한다(KS X 6101 OWPML).
2. **바탕 방식(확정: 직접 생성)**: 한글에서 만든 빈 HWPX는 저장소에 넣지 않고 비교 기준으로만 쓴다. 같은 본문을 직접 생성본 · 빈 파일 기반본으로 만들어 한글 · 한컴 뷰어 열림과 XML 차이를 비교하고, 직접 생성본에 빠진 필수 요소를 채운다.
3. **python-hwpx**: 쓰지 않기로 확정(2026-12-21). 참고 자료로만 볼 수 있음.
4. **스타일 대응표**: `#`~`###` → 한글 기본 스타일 "개요 1~3" 또는 글자 크기 · 굵기 직접 지정, 목록 → 문단 번호/글머리표, 표 → `hp:tbl`.
5. **열림 확인 환경**: 맥 한글 · 윈도우 한글 · 한컴 뷰어 중 고객 환경 확인.

## Phase 1: Design

### data-model
```python
# md_blocks.py
Block = Heading(level, text) | Paragraph(runs) | ListItem(level, ordered, runs) | Table(rows: list[list[runs]])
runs = [(text, is_bold)]
```
- `markdown_to_docx` · `markdown_to_hwpx` 둘 다 `parse_markdown(text) -> list[Block]` 를 씀.

### 도구 계약 (변경 부분)
```
create_document(file_name: str, content: str, template: str = "")   # template 은 2단계
- file_name: "출장 결과 보고.hwpx" (확장자로 형식 결정, 빼면 extensions 첫 값)
- template: 2단계. "공문" 등 [tools.create].templates 이름. 쓰면 content 는 칸 값 JSON
```

### 설정 (config.toml 예시)
```toml
[tools.create]
extensions = [".md", ".txt", ".docx", ".hwpx"]
# [bong][2026-12-21] DA-009 2단계 — 양식 파일 경로는 config.local.toml 에
# templates = { 공문 = { file = "config/templates/hwpx/공문.hwpx", fields = ["수신", "제목", "본문", "붙임"], required = ["제목", "본문"] } }
```

### 2단계 칸 표시 방식
- 첫 양식은 행정 표준 공문 서식, 둘째는 사내 보고서 양식(2026-12-21 확정). 양식 파일 안에 칸 자리를 `{{제목}}` 같은 글로 넣어 두고, section XML 의 글(run)을 찾아 바꾼다. 한 칸 표시가 여러 run 으로 쪼개진 경우를 합쳐 찾는다.

### quickstart 검증 절차
1. config.local.toml 의 `[tools.create].extensions` 에 `.hwpx`
2. `deepagent ask "다음 주 팀 회의 안건을 한글 파일로 만들어줘. 표로 담당자도"` → 승인 `y`
3. `~/Documents/deepagent/…hwpx` 를 한글에서 열어 제목 · 목록 · 표 확인
4. `deepagent ask "방금 만든 회의 안건.hwpx 읽어줘"` → 같은 내용

## Complexity Tracking
| 더한 복잡도 | 이유 | 버린 더 단순한 안 |
|---|---|---|
| Markdown 파서를 공용으로 떼어 냄 | docx · hwpx 두 변환이 같은 규칙이어야 승인 화면과 파일이 맞음 | 복사해 두 벌 → 규칙이 어긋남 |
| 2단계 칸 표시를 run 합치기로 찾음 | 한글은 글을 여러 run으로 쪼개 저장 | 문자열 치환 → 칸을 못 찾음 |

## 위험과 대책
| 위험 | 대책 |
|---|---|
| 생성 파일이 한글에서 안 열림 · 깨져 보임 | Phase 0 비교 실험, 시험 10종 사람 확인(SC-001), 열림 실패 시 바탕 파일 방식으로 |
| docx 변환 결과가 리팩터링으로 바뀜 | md_blocks 로 옮기기 전 docx 결과를 고정 시험으로 저장, 옮긴 뒤 같아야 함 |
| 한컴 바탕 파일 배포 허용 불명 | 직접 생성으로 확정 — 바탕 파일을 배포하지 않음 |
| 고객 양식 파일이 저장소에 섞임 | 양식은 git 제외 폴더 · config.local.toml 경로로만 |
