# Feature Specification: 색인 전 파일 안전 검사 (매크로 · 암호 걸린 파일 · 선택 백신 엔진)

- **Feature ID**: DA-039 · **폴더**: `deepagent/specs/DA-039-index-file-scan/`
- **작성일**: 2026-12-30 · **상태**: 1단계 구현 · 측정 끝(2026-12-30), 기본 꺼짐. 남은 것: 실제 암호 hwp · ClamAV · 윈도우 확인, 매크로 기본값을 보안 담당과 정하기
- **기준 커밋**: deepagent `f40d72e` (2026-12-30 확인)
- **백로그 ID**: DP-034
- **앞 단계**: [DA-001](../DA-001-agent-cli-rag/spec.md)(색인 · 파서) · [DA-004](../DA-004-document-tools/spec.md)(read_document — 파일 바로 읽기) · [DA-024](../DA-024-web-media-search/spec.md)(웹 [색인] 탭) · [DA-032](../DA-032-parse-view-review/spec.md)(parse_issues 장부) · [DA-008](../DA-008-run-history/spec.md)(실행 기록 · 글 내용 저장 기본 끔) · **함께 볼 문서**: [plan.md](plan.md) · [tasks.md](tasks.md)
- **입력(백로그 원문 요약)**: 색인 · 바로 읽기 전에 파일을 로컬 백신 엔진과 매크로 탐지기로 검사해, 걸리면 색인하지 않고 이유를 남긴다. 외부 서비스로 파일을 보내지 않고 오프라인 시그니처로만 돈다.
- **검토 반영(2026-12-30)**: 1단계부터 개발.
  - **1단계는 매크로 탐지 + 암호 걸린 파일 탐지만** 한다. 파이썬 패키지만으로 끝난다(구현은 olefile 만 씀 — oletools 는 GPLv3 인 pcodedmp 가 딸려 와 뺌).
  - **ClamAV 는 설치돼 있을 때만 켜는 선택 엔진**이다. 없으면 그 엔진만 빠지고 나머지 검사는 돈다.
  - **hwp 매크로(스크립트)는 범위 밖**이다. hwp 는 암호 여부만 본다.
  - 확인한 사실: `packages/da_index/da_index/block.py` 의 `Indexer.index` → `_index_files` → `_index_one`(200행 부근)은 파일 지문을 구한 뒤 바로 `parser.parse` 를 부른다. `packages/da_tool_document/da_tool_document/read_block.py` 의 `read_document`(107행) → `_open` 도 권한 확인 뒤 바로 `parser.read_text` 를 부른다. 두 곳 모두 검사 단계가 없다. 맥북 환경에는 ClamAV · oletools 가 설치돼 있지 않다(`.venv` 에 없음, `clamscan` · `clamd` 없음).
  - 걸린 파일 기록은 DA-032 의 `packages/da_app/da_app/parse_issues.py`(`ParseIssueBook`, `[trace].dir/parse_issues.jsonl`)를 다시 쓴다.

> 이 문서의 화면 · 글 예시는 모두 **구현 전에 쓴 예시**이며 실제 결과가 아니다.

## 1. 한눈에 보기

| | 지금 | 적용 후 |
|---|---|---|
| "반입 문서 폴더 색인해줘" (매크로가 든 `견적서.xls` 포함) | 그대로 파싱 · 색인. 매크로가 있는지 아무도 모름 | `견적서.xls` 는 "매크로 발견: 건너뜀". 나머지만 색인. parse_issues 와 [색인] 탭에 이유가 남음 |
| 암호 걸린 `급여.xlsx` | 파서가 읽다 실패하거나 엉뚱한 글이 나옴. 실패 이유가 파서 오류로만 보임 | "암호 걸린 파일: 건너뜀". 파서를 부르지 않음 |
| "견적서.xls 읽어줘" (read_document) | 파일을 바로 파싱해 모델에 줌 | "안전 검사에서 매크로가 발견되어 읽지 않았습니다"를 돌려줌 |
| 백신 | 없음 | 회사 PC 에 ClamAV(clamd)가 있으면 그 엔진도 함께 씀. 없으면 doctor 가 알림 |

## User Scenarios & Testing

### User Story 1 — 색인할 때 매크로 · 암호 파일을 건너뛰고 이유 남기기 (Priority: P1) 🎯 MVP

관리자가 반입 문서 폴더를 색인한다. 매크로가 든 문서와 암호 걸린 문서는 파싱하지 않고 건너뛴다. 무엇을 왜 건너뛰었는지 색인 결과와 parse_issues.jsonl 에 남는다.

**Why this priority**: 외부에서 들어온 문서가 그대로 색인되면, 매크로 문서가 "검색되는 근거"가 되어 사용자가 원본을 열게 된다. 암호 파일은 파서 오류로만 보여 원인을 모른다. 색인은 문서가 들어오는 첫 관문이라 여기서 막는 것이 가장 값이 크다. 다른 스토리 없이 혼자 가치가 있다.

**Independent Test**: 시험 폴더(깨끗한 txt · docx 3건, 매크로 든 xls 1건, 암호 걸린 xlsx 1건)를 가짜 파서 · 가짜 임베더로 색인한다. 파서가 깨끗한 3건만 불렸는지, 보고에 건너뜀 2건과 이유가 있는지, parse_issues.jsonl 에 2줄이 있는지 본다. 모델 · DB 서버는 쓰지 않는다.

**Acceptance Scenarios**:

1. **Given** `[index.scan] enabled = true`, 폴더에 `견적서.xls`(VBA 매크로 있음)와 깨끗한 문서 4건, **When** `deepagent index ~/반입문서`, **Then** 진행 줄에 `견적서.xls  안전 검사: 매크로 발견 — 건너뜀` 이 보이고, 보고 끝에 `안전 검사로 건너뜀 1건` 이 있으며, 나머지 4건만 색인된다.
2. **Given** 1과 같은 폴더, **When** 색인이 끝남, **Then** `logs/parse_issues.jsonl` 에 `{scope:"file", kind:"macro_found", file_name:"견적서.xls", file_sha256, engine, action:"skipped", source:"index"}` 한 줄이 남고, 매크로 코드 · 문서 글 · 폴더 경로는 남지 않는다.
3. **Given** 암호 걸린 `급여.xlsx`, **When** 색인, **Then** 파서를 부르지 않고 `암호 걸린 파일 — 건너뜀` 으로 남는다(kind `encrypted`).
4. **Given** 예전에 매크로 검사 없이 색인된 `견적서.xls`, **When** 검사를 켜고 다시 색인, **Then** 그 문서의 청크를 색인에서 지우고 문서 줄은 이유와 함께 남긴다(검색에 더 나오지 않음).
5. **Given** `[index.scan] enabled = false`(기본), **When** 색인, **Then** 지금과 똑같이 돈다(검사 · 기록 없음).
6. **Given** 검사기가 파일 하나에서 오류를 내거나 시간 상한을 넘음, **When** 색인, **Then** `on_error = "skip"`(기본)이면 그 파일은 `검사 실패 — 건너뜀` 으로 남고 나머지는 계속한다.

### User Story 2 — 바로 읽기(read_document)도 같은 검사 (Priority: P2)

사용자가 대화에서 "견적서.xls 읽어줘"라고 하면, read_document 가 파일을 파싱하기 전에 같은 검사를 한다. 걸리면 글을 뽑지 않고 모델에 이유를 돌려준다.

**Why this priority**: 색인하지 않은 파일도 바로 읽기로 모델에 들어갈 수 있다. 같은 검사기를 쓰므로 US1 뒤에 작게 붙는다. read_document 를 쓰는 등급 확인 도구(DA-018 `check_grade`)도 같은 `_open` 을 지나 함께 보호된다.

**Independent Test**: 가짜 검사기가 "매크로"를 돌려주게 두고 `ReadToolBlock` 의 read_document 를 부른다. 파서의 `read_text` 가 불리지 않는지, 돌려준 글이 정한 거절 문구인지, parse_issues 에 `source:"read"` 줄이 남는지 본다.

**Acceptance Scenarios**:

1. **Given** 검사 켜짐, **When** 에이전트가 `read_document(path="견적서.xls")`, **Then** 모델에 `오류: 안전 검사에서 매크로가 발견되어 읽지 않았습니다. 내용을 짐작하지 말고 사용자에게 알리세요.` 가 돌아가고 파서는 불리지 않는다.
2. **Given** 같은 파일을 같은 대화에서 다시 읽으려 함, **When** 파일 지문이 같음, **Then** 다시 검사하지 않고 같은 거절을 돌려준다.
3. **Given** `[index.scan] check_read = false`, **When** read_document, **Then** 지금처럼 검사하지 않는다.

### User Story 3 — 화면에서 보고, 백신 엔진을 선택해 켜기 (Priority: P3)

웹 [색인] 탭에서 색인이 끝나면 "안전 검사로 건너뜀" 목록이 보인다. 회사 PC 에 ClamAV(clamd)가 있으면 설정 한 줄로 그 엔진도 함께 쓴다. `deepagent doctor` 가 엔진 상태와 시그니처 날짜를 알린다. `deepagent parse --issues` 에도 파일 단위 기록이 보인다.

**Why this priority**: 화면 표시와 ClamAV 는 있으면 좋지만, 1단계의 핵심 방어(매크로 · 암호)는 US1 · US2 로 끝난다. ClamAV 는 설치 · 시그니처 갱신이 회사마다 달라(에어갭) 선택으로 둔다.

**Independent Test**: 시험용 웹 서버(test_web.py 방식, 가짜 저장소)로 색인 작업을 돌려 `/api/index/job` 보고에 `blocked` 목록이 있는지 본다. ClamAV 는 clamd 가 있는 PC 에서만 EICAR 시험 글로 확인하고, 없으면 그 시험은 건너뛴다.

**Acceptance Scenarios**:

1. **Given** 웹 [색인] 탭에서 `반입문서` 색인이 끝남, **When** 결과를 봄, **Then** `새로 4 · 바뀜 0 · 그대로 0 · 실패 0 · 안전 검사로 건너뜀 1` 과 그 아래 `견적서.xls — 매크로 발견` 이 보인다.
2. **Given** 화면에서 올린 파일이 매크로 문서, **When** 올리기 색인, **Then** 보관한 파일을 지우고 "안전 검사: 매크로 발견으로 색인하지 않았습니다"를 보인다.
3. **Given** `engines = ["macro", "encrypted", "clamav"]`, clamd 가 로컬 소켓에 있음, **When** EICAR 시험 파일을 색인, **Then** `kind:"malware"`, `engine:"clamav"`, 시그니처 이름이 남고 건너뛴다.
4. **Given** clamav 를 적었지만 clamd 가 없음, `[index.scan.clamav] required = false`, **When** 색인, **Then** 매크로 · 암호 검사는 그대로 돌고, 보고 · doctor 에 "ClamAV 를 찾지 못해 백신 검사는 하지 않았습니다"가 보인다. `required = true` 면 색인을 시작하지 않는다.
5. **Given** `deepagent doctor`, **When** 실행, **Then** `파일 안전 검사  켜짐 · 매크로 · 암호 · ClamAV 1.x (시그니처 2026-12-28)` 처럼 보인다. 시그니처가 `max_age_days` 보다 오래되면 경고한다.

### Edge Cases

- **매크로가 있지만 해롭지 않은 문서(사내 서식)**: 기본 `macro = "any"` 는 매크로가 있기만 해도 건너뛴다. `"suspicious"` 로 바꾸면 자동 실행 + 파일 쓰기 · 실행 같은 의심 동작이 있을 때만 건너뛴다. [NEEDS CLARIFICATION: 처음 쓰는 곳 기본값을 '매크로가 있으면 모두 건너뜀'으로 할지, '의심 매크로만 건너뜀'으로 할지 — 회사 보안 담당과 정해야 함. 1단계는 "any" 로 가정]
- **확장자가 거짓인 파일**: `.docx` 로 이름을 바꾼 `.docm`(안에 vbaProject.bin). 확장자가 아니라 내용으로 본다.
- **지원 확장자**: 지금 `[index].extensions` · `[tools.read].extensions` 에 `.xlsm` · `.docm` · `.pptm` 은 없다. 매크로는 지금 목록 안의 옛 형식(`.doc` · `.xls` · `.ppt`)과 이름만 바꾼 파일에 들어 있을 수 있다. 회사가 매크로 형식을 목록에 더해도 같은 검사를 거친다.
- **PDF 암호**: 열람 암호 없이 인쇄 · 복사만 막은 PDF(빈 사용자 암호)가 공문에 흔하다. 1단계는 PDF 의 암호 표시를 **경고로만** 남기고 건너뛰지 않는다(파서가 읽지 못하면 지금처럼 실패로 남음).
- **hwp · hwpx**: 암호 걸림은 본다. 매크로(스크립트)는 보지 않는다(범위 밖). 이 사실은 doctor 와 이 스펙에 적어 둔다.
- **아주 큰 파일 · 깨진 파일**: 검사 상한(`max_file_mb`, 기본 `[tools.read].max_file_mb` 와 같은 50)을 넘거나 구조를 읽지 못하면 `on_error` 를 따른다(기본 건너뜀).
- **검사와 파싱 사이에 파일이 바뀜**: 검사 때의 파일 지문과 파싱 뒤 지문이 다르면 그 파일은 이번에 색인하지 않는다(read_document 는 이미 같은 검사를 함).
- **검사기가 멈춤**: 검사는 따로 띄운 일꾼 프로세스에서 돈다. 시간 상한(`timeout_sec`)을 넘으면 일꾼을 끝내고 `on_error` 를 따른다.
- **UNI-INDEX 저장소([store].backend = "uni")**: 색인은 라이브러리가 폴더를 스스로 훑는다. 1단계는 파이썬에서 먼저 파일 목록을 받아 검사하고, 걸린 파일이 있으면 깨끗한 파일만 하나씩 넘긴다(그때 `--prune` 은 이번에만 하지 않고 알림). [NEEDS CLARIFICATION: UNI-INDEX 라이브러리 index 호출에 '뺄 파일 목록' 인자를 더할 수 있는지 — 되면 하나씩 넘기는 우회를 없앰]
- **문서중앙화 색인(MpowerIndexer) · mpower_read · `deepagent parse` · 웹 파싱 보기**: 1단계 범위 밖. 같은 검사기 포트를 쓰면 되므로 2단계에서 붙인다.
- **기록 파일을 지움**: parse_issues.jsonl 을 지워도 색인 동작은 같다. 화면 목록만 비게 된다.

## Requirements

### Functional Requirements

- **FR-001**: 시스템은 `[index.scan] enabled = true` 일 때 색인 대상 파일마다 파싱 전에 안전 검사를 해야 한다. 꺼져 있으면 지금과 같은 동작 · 속도를 유지해야 한다.
- **FR-002**: 시스템은 파일 안의 Office 매크로(VBA, Excel 4.0 매크로 시트)를 확장자가 아닌 파일 내용으로 찾아야 한다. 대상은 옛 Office(doc · xls · ppt)와 OOXML(docx · xlsx · pptx 및 매크로 형식)이다.
- **FR-003**: 시스템은 `macro = "any"`(기본)면 매크로가 있으면 걸림으로, `"suspicious"` 면 자동 실행과 의심 동작이 함께 있을 때만 걸림으로 판정해야 한다.
- **FR-004**: 시스템은 암호 걸린 OOXML(암호화 컨테이너), 암호 걸린 옛 Office 문서, 암호 걸린 hwp(5.0) · hwpx, 항목이 암호화된 zip 기반 문서를 찾아 걸림으로 판정해야 한다. PDF 의 암호 표시는 경고로만 남겨야 한다.
- **FR-005**: 시스템은 걸린 파일을 `on_detect = "skip"`(기본)이면 파싱 · 색인하지 않고, `"warn"` 이면 색인하되 기록만 남겨야 한다.
- **FR-006**: 시스템은 검사 오류 · 시간 초과 · 크기 초과를 `on_error = "skip"`(기본)이면 걸림과 같이 건너뛰고, `"allow"` 면 검사 없이 이어 가야 한다. 어느 쪽이든 기록에 남겨야 한다.
- **FR-007**: 시스템은 예전에 색인된 문서가 이번 검사에서 걸리면(skip) 그 문서의 청크를 색인에서 지우고, 문서 줄에 이유를 남겨야 한다.
- **FR-008**: 시스템은 걸린 파일마다 `[trace].dir/parse_issues.jsonl` 에 파일 단위 한 줄(파일 지문 · 파일 이름 · 형식 · 종류 · 엔진 · 엔진 판 · 처리 · 출처 · 시각)을 남겨야 한다. 문서 글 · 매크로 코드 · 폴더 경로는 남기지 않아야 한다.
- **FR-009**: 시스템은 색인 보고(CLI `index` · 대화 도구 `index_documents` · 웹 작업 보고)에 안전 검사로 건너뛴 수와 파일별 이유를 보여야 한다.
- **FR-010**: 시스템은 `check_read = true`(기본, enabled 일 때)면 read_document 가 글을 뽑기 전에 같은 검사를 하고, 걸리면 정한 거절 문구를 모델에 돌려줘야 한다. 같은 파일 지문은 다시 검사하지 않아야 한다.
- **FR-011**: 시스템은 ClamAV 를 선택 엔진으로 쓸 수 있어야 한다. 연결은 이 컴퓨터의 clamd(유닉스 소켓 또는 127.0.0.1 · ::1 포트)만 허용하고, 다른 주소는 설정 오류로 시작하지 않아야 한다.
- **FR-012**: 시스템은 ClamAV 를 적었는데 찾지 못하면 `required = false` 면 그 엔진만 빼고 알리고, `required = true` 면 색인을 시작하지 않아야 한다.
- **FR-013**: 시스템은 검사 중 어떤 파일 내용도 이 컴퓨터 밖으로 보내지 않아야 한다(외부 검사 서비스 · 시그니처 자동 내려받기 없음).
- **FR-014**: 시스템은 웹 [색인] 탭의 작업 결과와 화면에서 올린 파일 색인에 안전 검사 결과를 보여야 한다.
- **FR-015**: 시스템은 `deepagent doctor` 에 검사 켜짐 · 쓰는 엔진 · 엔진 판 · ClamAV 시그니처 날짜 · hwp 매크로 미지원을 보여야 한다. `deepagent parse --issues` 는 파일 단위 기록을 "파일 전체"로 보여야 한다.
- **FR-016**: 시스템은 `[index.scan]` 값이 틀리면(모르는 엔진 · 모르는 on_detect 값 · 외부 clamd 주소) 시작하지 않고 어느 키가 틀렸는지 알려야 한다. 모든 키는 관리자 정책 `[fixed]`(DA-014)로 잠글 수 있어야 한다.

### Key Entities

- **검사 판정(ScanVerdict)**: 결과(`clean` | `blocked` | `warned` | `error`), 종류(`macro_found` | `encrypted` | `malware` | `pdf_encrypted` | `scan_error`), 엔진 이름 · 판, 짧은 근거 코드(예: 매크로 시트 있음, 자동 실행 + 쓰기, 시그니처 이름), 걸린 시간. 문서 글은 없다.
- **파일 단위 이슈(ParseIssue, scope=file)**: DA-032 의 기록 줄에 `scope:"file"` · `engine` · `action` 을 더한 것. `chunk_no` 는 0.
- **검사 설정([index.scan])**: `enabled`, `engines`, `macro`, `on_detect`, `on_error`, `check_read`, `max_file_mb`, `timeout_sec`, `[index.scan.clamav]` socket · required · max_age_days.

## Success Criteria

- **SC-001**: 시험 표본(매크로 든 doc · xls · ppt · docm · xlsm 및 이름만 바꾼 docx, 각 1건 이상)을 모두 걸림으로 판정하고 파서가 한 번도 불리지 않는다(표본 전부 맞음).
- **SC-002**: 암호 표본(OOXML 암호 · 옛 Office 암호 · hwp 암호 · hwpx 암호, 각 1건 이상)을 모두 걸림으로 판정한다. PDF 암호 표본은 경고로만 남는다.
- **SC-003**: 깨끗한 문서 묶음(`tests/samples` 와 저장소 `문서/` 폴더의 지원 형식 전부)에서 잘못 걸린 파일이 0건이다.
- **SC-004**: 검사를 켰을 때 색인 시간 증가를 같은 폴더에서 잰다. 파일 하나당 더해지는 시간 중앙값을 평가 보고서에 적고, 50MB 이하 파일은 `timeout_sec` 안에 끝난다(시험 조건: 맥북 로컬, ClamAV 없음).
- **SC-005**: 검사 중 네트워크 연결 시도가 0건이다(소켓을 막은 시험에서 검사가 그대로 끝남. clamd 로컬 소켓만 예외).
- **SC-006**: parse_issues.jsonl 의 검사 기록 30줄을 만들었을 때 문서 글 · 매크로 코드 · 폴더 경로 글이 한 글자도 없다(포함 검사 0건).
- **SC-007**: 검사를 끈 기본 설정에서 기존 색인 · 읽기 시험(`tests/test_index_retrieve.py` · `tests/test_document.py`)이 모두 그대로 통과한다.

## Assumptions

- 1단계 검사 엔진은 파이썬 패키지(oletools 와 그 의존 패키지 olefile · msoffcrypto-tool)다. 설치는 구현 때 저장소 규칙(나온 지 2주 넘은 판 고정)으로 한다. 이 스펙을 쓰는 지금은 설치하지 않았다.
- 기본값은 `enabled = false` 다. 패키지를 설치하고 doctor 로 확인한 뒤 켠다.
- ClamAV 설치 · 시그니처 갱신(freshclam 오프라인 미러 또는 파일 반입)은 회사 PC 관리자가 한다. deepagent 는 clamd 에 묻기만 하고 시그니처를 내려받지 않는다. [NEEDS CLARIFICATION: 처음 쓰는 곳의 PC · 서버에 ClamAV 를 둘 수 있는지, 에어갭이면 시그니처를 어떤 주기 · 방법으로 반입하는지 — 정해야 `required` 기본값과 `max_age_days` 를 정할 수 있음]
- 걸린 파일을 고치거나 격리 폴더로 옮기지 않는다. 원본 파일은 건드리지 않는다(읽기 전용 원칙).
- 1단계는 이 컴퓨터 사용자 하나 기준이다(지금 deepagent 구조).
