# Feature Specification: 한글(HWPX) 문서로 저장하기

- **Feature ID**: DA-009 · **폴더**: `deepagent/specs/DA-009-hwpx-create/`
- **작성일**: 2026-12-21 · **상태**: Draft v2 (2026-12-21 확인 질문에 추천안대로 답함 — v1: [spec.md](spec.md))
- **기준 커밋**: deepagent `69cb15f` (맥북 로컬, 2026-12-21 확인. 처음 작성은 GitHub 공개판 `9d3c5b3` 기준이며 인용한 코드 위치는 같음)
- **백로그 ID**: DP-001
- **앞 단계**: [DA-004](../DA-004-document-tools/spec.md) (create_document) · **함께 볼 문서**: [plan.md](plan.md) · [tasks.md](tasks.md)
- **입력(백로그 원문 요약)**: create_document가 md · txt · docx 외에 HWPX(한글 개방형 형식)로 저장하게 한다. 공문 · 보고서 양식 템플릿을 골라 본문을 채우는 방식으로 공공 · 국방 고객의 기본 산출물 형식을 맞춘다. 근거: 네이버웍스 AI의 HWPX 공문서 자동 작성(2026-07 보도). 기대 효과: 공공 · 국방 납품 문서 형식 직접 지원, 경쟁 제안서 비교표 공백 해소. 선행: 공문 양식 템플릿 확보, 한글 뷰어로 열림 확인.
- **검토 반영(2026-12-21)**: 조건부 권장, 8MD. **두 단계로 나눈다.**
  - `create_block.py` 의 `CreateToolBlock` 은 `DEFAULT_EXTENSIONS`(.md · .txt · .docx) 밖의 확장자를 `ConfigError` 로 막는다. 워드는 `docx_file.markdown_to_docx` 가 Markdown을 바꾼다 → 같은 자리에 **`markdown_to_hwpx`** 를 더하는 것이 1단계(본문만 든 기본 HWPX, 약 4MD).
  - 읽기는 이미 된다(`read_block.py` DEFAULT_EXTENSIONS에 .hwpx).
  - 공문 양식(기관명 · 수신 · 제목 · 붙임 · 발신명의 칸)을 채우는 2단계는 **양식 템플릿을 확보한 뒤**(약 4MD).
  - 조건: 생성한 파일이 한글(한컴오피스)과 한컴 뷰어에서 열리는지 실기 확인, 쓰는 라이브러리 · 바탕 파일의 라이선스 확인.

> 이 문서의 화면 예시는 모두 **구현 전에 쓴 예시**이며 실제 결과가 아니다.

## 1. 한눈에 보기

| 지금 | 1단계 적용 후 | 2단계 적용 후 |
|---|---|---|
| "출장 결과 보고서를 한글 파일로 만들어줘" → 워드로 저장 → 사용자가 한글에 다시 붙여 넣음 | `create_document(file_name="출장 결과 보고.hwpx")` → 승인 → 한글에서 바로 열리는 파일(제목 · 문단 · 목록 · 표 · 굵게) | `create_document(file_name="…hwpx", template="공문")` → 수신 · 제목 · 본문 · 붙임 칸이 양식대로 채워진 파일 |

## User Scenarios & Testing

### User Story 1 — 초안을 HWPX로 저장 (Priority: P1)
사용자가 "한글 파일로" 또는 이름에 `.hwpx` 를 붙여 요청하면, 에이전트가 Markdown 초안을 써서 `create_document` 를 부르고, 사용자가 승인하면 지정 폴더에 `.hwpx` 새 파일이 생긴다. 제목(#) · 문단 · 목록 · 표 · 굵게가 한글 서식으로 바뀐다.

**Why this priority**: 공공 · 국방 고객의 기본 형식이고, 워드 저장과 같은 길(승인 · 덮어쓰기 없음)을 그대로 써서 위험이 작다.

**Independent Test**: 시험 Markdown 10종(제목 단계 · 중첩 목록 · 표 · 한자 · 특수문자 포함)을 HWPX로 만들어 ① zip 구조 · XML 검사 통과 ② 다시 `read_document` 로 읽은 글이 원문과 같은 줄 순서 ③ 한글에서 열림(사람 확인).

**Acceptance Scenarios**:
1. **Given** `[tools.create].extensions` 에 `.hwpx` 포함, **When** "회의록 한글 파일로 만들어줘", **Then** 승인 화면에 파일 이름과 글이 보이고, 승인하면 `~/Documents/deepagent/회의록.hwpx` 가 생긴다.
2. **Given** 같은 이름 파일이 이미 있음, **When** 저장, **Then** 덮어쓰지 않고 `회의록 (2).hwpx` 처럼 새 이름(DA-004 규칙 그대로).
3. **Given** 바꿀 수 없는 글(제어 문자), **When** 저장 요청, **Then** 승인을 묻기 전에 오류로 알린다(DA-004 `_prepare` 규칙).
4. **Given** 설정에 `.hwpx` 가 없음, **When** `.hwpx` 로 요청, **Then** 지금처럼 허용된 형식만 안내한다.

### User Story 2 — 양식 템플릿 채우기 (Priority: P2)
관리자가 `config/templates/hwpx/공문.hwpx` 같은 양식 파일과 칸 정의를 두면, 에이전트가 `template` 인자로 양식을 골라 칸(수신 · 제목 · 본문 · 붙임 · 시행일 등)을 채운다. 양식의 머리말 · 꼬리말 · 표 테두리 · 글꼴은 바꾸지 않는다.

**Why this priority**: 실제 납품 산출물 형식이지만, 고객 양식 파일이 있어야 시작할 수 있다.

**Independent Test**: 양식 2종(공문 · 보고서)에 칸 값을 넣어 만든 파일이 양식 원본과 칸 밖 XML이 같음(diff), 한글에서 열림.

**Acceptance Scenarios**:
1. **Given** 템플릿 `공문`, **When** "인사팀에 교육 일정 공문 써줘", **Then** 수신 = "인사팀", 제목 · 본문이 칸에 들어가고 발신명의는 양식 값 그대로.
2. **Given** 필수 칸(제목)이 빈 값, **When** 저장 요청, **Then** 승인 전에 "제목 칸이 비어 있음" 오류.
3. **Given** 없는 템플릿 이름, **When** 요청, **Then** 쓸 수 있는 템플릿 목록을 알려 준다.

### User Story 3 — 템플릿 목록 보기 (Priority: P3)
`deepagent tools` 에 create_document 가 쓸 수 있는 템플릿 이름과 칸 목록이 보인다.

**Why this priority**: 운영 편의. P2가 있어야 의미가 있다.

**Independent Test**: 템플릿 2개 등록 → `deepagent tools` 출력에 둘 다 칸과 함께 보임.

### Edge Cases
- 글이 `[llm].max_tokens`(2000)에 걸려 끊긴 호출은 실행하지 않는다(DA-004 guard 규칙 그대로).
- 표 칸 수가 줄마다 다름 → 가장 긴 줄에 맞춰 빈 칸을 채운다(워드 변환과 같은 규칙).
- 아주 긴 문서 · 이미지 · 각주는 1단계 범위 밖(글자로 둠).
- 한글 글꼴이 없는 PC → 한글이 대체 글꼴로 보여 준다(파일에는 글꼴 이름만).
- 양식 파일이 깨졌거나 칸 표시가 없음 → 서버 시작(블록 준비) 때 그 템플릿만 끄고 `doctor` 에 알림.

## Requirements

### Functional Requirements
- **FR-001**: 시스템은 `[tools.create].extensions` 에 `.hwpx` 가 있을 때 Markdown 글을 HWPX 파일로 저장할 수 있어야 한다.
- **FR-002**: HWPX 변환은 제목 · 문단 · 목록(3단계까지) · 표 · 굵게를 한글 서식으로 바꾸고, 그 밖의 표시는 글자 그대로 둬야 한다(사용자가 승인 화면에서 본 글이 사라지지 않게).
- **FR-003**: 변환은 승인을 묻기 전에 해서, 실패하면 승인 없이 알려야 한다.
- **FR-004**: 저장은 DA-004 규칙(지정 폴더 · 새 파일만 · 덮어쓰기 없음 · 매번 승인 · 자동 색인 없음)을 따라야 한다.
- **FR-005**: 만든 파일은 한글과 한컴 뷰어에서 열려야 하며, 다시 `read_document` 로 읽을 수 있어야 한다.
- **FR-006**: (US2) 관리자는 양식 파일과 칸 정의를 설정으로 등록할 수 있어야 하고, 시스템은 칸 밖의 양식 내용을 바꾸지 않아야 한다.
- **FR-007**: (US2) 필수 칸이 비었거나 템플릿이 없으면 승인 전에 오류를 알려야 한다.
- **FR-008**: 변환 · 저장 중에 외부 서버로 글을 보내지 않아야 한다(로컬 변환만).

### Key Entities
- **HWPX 파일**: OWPML XML(본문 section · 머리 header · 목록 manifest)을 담은 zip.
- **양식 템플릿**: 이름 · 원본 HWPX 파일 · 칸 목록(칸 ID · 이름 · 필수 여부 · 최대 길이).

## Success Criteria
- **SC-001**: 시험 Markdown 10종 모두 한글(Windows · macOS 중 고객 쓰는 판)에서 오류 없이 열린다.
- **SC-002**: 같은 10종을 `read_document` 로 다시 읽었을 때 줄 순서 · 글자가 원문과 일치(서식 기호 제외) 95% 이상.
- **SC-003**: 변환 시간 문서당 1초 미만(본문 2000토큰 이내).
- **SC-004**: (US2) 양식 2종에서 칸 밖 XML이 원본과 100% 같다.
- **SC-005**: DA-004 만들기 측정 10문항에 hwpx 요청 5문항을 더했을 때 형식 선택 정확도 90% 이상.

## Assumptions
- 대상은 HWPX(.hwpx)만. 예전 바이너리 HWP(.hwp) 쓰기는 하지 않는다.
- 첫 양식은 행정 표준 공문 서식을 사람이 한글에서 HWPX로 저장한 파일, 두 번째는 사내 보고서 양식. 고객 양식은 받으면 더한다.
- 문서 길이는 지금처럼 `[llm].max_tokens` 안.

## Clarifications (2026-12-21 확정)

- 1단계 바탕은 **XML을 처음부터 생성**한다(라이선스 문제 없음). 한글에서 만든 빈 HWPX는 저장소에 넣지 않고, 열림 비교 실험(plan Phase 0-2)의 기준으로만 쓴다. python-hwpx 는 쓰지 않는다. (질문 1, 추천안)
- 2단계 첫 양식은 **행정 표준 공문 서식**(공개 서식을 사람이 한글에서 HWPX로 저장)으로 한다. 고객 양식은 받으면 두 번째로 더한다. (질문 2 — 추천안이 없어 공개되어 바로 구할 수 있는 서식으로 정함)

남은 [NEEDS CLARIFICATION]: 없음
