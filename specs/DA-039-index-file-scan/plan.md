# Implementation Plan: 색인 전 파일 안전 검사 (매크로 · 암호 걸린 파일 · 선택 백신 엔진)

- **Feature ID**: DA-039 · **스펙**: [spec.md](spec.md) · **작업**: [tasks.md](tasks.md)
- **작성일**: 2026-12-30 · **상태**: Draft
- **기준 커밋**: deepagent `f40d72e` (2026-12-30 확인)
- **백로그 ID**: DP-034

## Summary

파서를 부르기 직전에 **파일 안전 검사기**(새 포트 `FileScanner`)를 한 번 부른다. 부르는 곳은 두 곳이다. ① `da_index/block.py` `Indexer._index_one` 에서 파일 지문을 구한 바로 뒤, ② `da_tool_document/read_block.py` `ReadToolBlock._open` 에서 권한 확인 뒤 · `_load_text` 앞. 검사기 구현은 새 블록 `packages/da_scan` 에 둔다. 1단계 엔진은 **매크로**(olefile · oletools)와 **암호**(olefile · msoffcrypto-tool · zipfile)이고, **ClamAV** 는 clamd 로컬 소켓이 있을 때만 쓰는 선택 엔진이다. 검사는 따로 띄운 일꾼 프로세스에서 돌려 시간 상한을 지킨다. 걸린 파일은 건너뛰고, 이유는 DA-032 의 `ParseIssueBook` 에 파일 단위 한 줄로 남긴다(앱 층의 감싸개가 적음). 색인 보고(`IndexReport`)에 건너뛴 목록을 더해 CLI · 대화 도구 · 웹 [색인] 탭이 함께 보인다. 기본은 꺼짐.

## Technical Context

- **언어 · 버전**: Python 3.12 (저장소 기존 버전)
- **새 의존성(계획만, 지금 설치하지 않음)**: `oletools`(BSD-2-Clause, olevba · mraptor), 이것이 끌어오는 `olefile`(BSD-2-Clause) · `msoffcrypto-tool`(MIT) · `pcodedmp` 등. 판은 requirements.txt 규칙("나온 지 2주 넘은 판만")으로 고정한다. ClamAV 는 파이썬 패키지 없이 표준 `socket` 으로 clamd 의 `INSTREAM` · `VERSION` 명령만 쓴다(pyclamd 같은 패키지를 더하지 않음)
- **고칠 곳**: `packages/da_core`(포트 · 계약), `packages/da_index`(색인 앞 검사), `packages/da_tool_document`(read_document 앞 검사), `packages/da_tool_index`(보고 글), `packages/da_adapters`(UNI-INDEX 색인 앞 검사), `packages/da_app`(설정 · 감싸개 · doctor · parse --issues · 웹 [색인] 탭)
- **새 블록**: `packages/da_scan` (검사 엔진 · 일꾼 프로세스). da_index · da_tool_document 는 이 블록을 import 하지 않고 `da_core` 포트만 안다
- **저장**: 새 저장소 없음. 기록은 `[trace].dir/parse_issues.jsonl`(DA-032 파일)에 덧붙임
- **테스트**: pytest. 새 파일 `tests/test_index_scan.py`(가짜 검사기 · 판정 · 색인 · 읽기 · 기록), `tests/test_scan_engines.py`(실제 엔진, 패키지가 없으면 skip), 표본 `tests/samples/scan/`, 측정 `tests/eval/measure_index_scan.py`. 기존 `tests/test_index_retrieve.py` · `tests/test_document.py` · `tests/test_parse_issues.py` · `tests/test_web.py` 는 고치지 않고 회귀로만 돌림
- **대상 환경**: 맥 · 리눅스 · 윈도우. clamd 는 맥 · 리눅스는 유닉스 소켓, 윈도우는 `127.0.0.1:3310`
- **성능 목표**: 깨끗한 OOXML(zip 안에 vbaProject.bin · 매크로 시트 없음)은 zip 목록만 보고 끝냄(빠른 길). 파일당 더해지는 시간은 SC-004 로 재서 보고서에 적음(근거 없는 목표 수치를 미리 두지 않음)
- **제약**: 원본 파일을 고치거나 옮기지 않는다. 파일 내용을 이 컴퓨터 밖으로 보내지 않는다. 검사를 끄면 지금 코드 길과 똑같아야 한다

## Constitution Check

| 원칙 (CLAUDE.md · 저장소 관례) | 이 계획 | 판정 |
|---|---|---|
| 기능은 독립 블록 `packages/da_*` + config.toml 한 절 | 새 블록 `packages/da_scan` + `[index.scan]` 한 절(하위 `[index.scan.clamav]`). 색인 · 읽기 블록은 `da_core` 포트(`FileScanner`)만 알고, 앱이 포트를 꽂는다(`grade_checker` 포트와 같은 방식) | 맞음 |
| 비밀값은 config.local.toml · env: 에만 | 비밀값 없음. clamd 소켓 경로는 비밀이 아님 | 해당 없음 |
| 쓰기는 매번 승인, 읽기 전용 원칙 | 원본 파일을 읽기만 한다. 고치기 · 격리 이동 없음. 색인에서 걸린 문서 청크를 지우는 것은 색인 저장소 안의 일이며 지금 `--prune` 과 같은 성격 | 맞음 |
| 문서 글을 외부로 보내지 않는 기본값 | 검사는 완전 로컬. ClamAV 는 127.0.0.1 · ::1 · 유닉스 소켓만 허용(설정 검사로 강제, FR-011). 시그니처 내려받기를 하지 않음 | 맞음 |
| 기록에 글 내용 기본 저장 안 함(DA-008 · DA-032) | 파일 단위 줄에는 지문 · 이름 · 종류 · 엔진 · 근거 코드만. 매크로 코드 · 문서 글 · 경로 없음 | 맞음 |
| 관리자 정책으로 잠금(DA-014) | `[fixed]` 가 모든 config 키를 잠그므로 `policy.py` 는 고치지 않음. 정책 예시만 더함 | 맞음 |
| tests/eval 측정 · report 평가 보고서 | SC-001~006 측정 → `specs/DA-039-index-file-scan/색인안전검사_평가보고서_20261230.md` | 맞음 |
| 주석 `[bong][날짜]` | 모든 새 줄 · 고친 줄에 `[bong][YYYY-MM-DD]`, 이 스펙 번호(DA-039) 함께 | 맞음 |

## Project Structure

```text
packages/
├── da_core/da_core/
│   ├── ports.py              # 고침: FileScanner 프로토콜 (scan(path, content_hash) → ScanVerdict, describe() → 엔진 상태)
│   └── contracts.py          # 고침: ScanVerdict 모델, IndexReport.blocked:list[ScanBlocked] = [] (비면 보고에 안 나옴)
├── da_scan/                  # 새 블록
│   ├── pyproject.toml        # 새: dependencies = ["da_core", "oletools"] (olefile · msoffcrypto-tool 은 oletools 가 끌어옴)
│   └── da_scan/
│       ├── __init__.py       # 새
│       ├── sniff.py          # 새: 내용으로 형식 가리기 (OLE · zip · PDF · 그 밖). 확장자를 믿지 않음
│       ├── macro.py          # 새: 매크로 — OLE/zip 의 VBA 저장소 · 매크로 시트 있는지(any), olevba+mraptor 의심 판정(suspicious)
│       ├── encrypted.py      # 새: 암호 — OOXML 암호 컨테이너 · 옛 Office · hwp FileHeader · hwpx manifest · zip 항목 플래그 · PDF /Encrypt(경고)
│       ├── clamav.py         # 새: clamd 로컬 소켓 — PING · VERSION · INSTREAM, 로컬 주소만
│       ├── worker.py         # 새: 일꾼 프로세스 (파일 하나 검사 → 판정 dict). 시간 상한을 넘으면 부모가 끝냄
│       └── scanner.py        # 새: LocalFileScanner (엔진 차례 · 빠른 길 · 지문별 짧은 캐시 · 일꾼 관리), NoFileScanner (꺼짐)
├── da_index/da_index/
│   └── block.py              # 고침: Indexer(scanner=None). _index_one 에서 지문 뒤 검사 → 걸리면 기존 문서 청크 지움 + _mark_failed(이유) + report.blocked
├── da_tool_document/da_tool_document/
│   └── read_block.py         # 고침: info().ports 에 "file_scanner"(없어도 됨), _open 에서 권한 확인 뒤 검사 → 걸리면 거절 문구
├── da_tool_index/da_tool_index/
│   └── block.py              # 고침: format_report 에 "안전 검사로 건너뜀 N건" · 파일별 이유 (CLI index 도 이 함수를 씀)
├── da_adapters/da_adapters/
│   └── uni_store.py          # 고침: UniIndexer.index 와 웹이 함께 쓸 scan_then_index() — scan 목록 검사 → 걸린 것이 있으면 깨끗한 파일만 하나씩
└── da_app/da_app/
    ├── config.py             # 고침: scan_settings(config) — [index.scan] 읽기 · 값 검사 (FR-016, clamd 주소 로컬만)
    ├── scan_record.py        # 새: RecordingScanner — 포트를 감싸 걸린 판정을 ParseIssueBook 에 파일 단위로 적음 (source 칸)
    ├── parse_issues.py       # 고침: SCAN_KINDS 표(청크 문제 표 ISSUE_KINDS 와 따로), add_file_issue(), 읽기 검사에 scope 허용
    ├── parse_cli.py          # 고침: --issues 에서 scope="file" 줄은 "파일 전체"로, 다시 파싱 비교(_check_again)에서 뺌
    ├── app.py                # 고침: 검사기 만들기(꺼지면 NoFileScanner) → Indexer · ports["file_scanner"] · MediaDesk 에 넘김
    ├── doctor.py             # 고침: "파일 안전 검사" 줄 (엔진 · 판 · ClamAV 시그니처 날짜 · hwp 매크로 미지원)
    └── web/
        ├── desk.py           # 고침: _run_job 이 scan_then_index 를 씀, 보고에 blocked, 올린 파일이 걸리면 보관 파일 지움
        └── static/find.js    # 고침: 작업 결과에 "안전 검사로 건너뜀" 줄과 파일별 이유
config/config.toml            # 고침: [index.scan] · [index.scan.clamav] 절 (기본 enabled = false)
config/policy.example.toml    # 고침: 잠그는 예시 주석 두 줄
requirements.txt              # 고침: oletools 고정 판 한 줄, -e packages/da_scan
tests/
├── test_index_scan.py        # 새: 가짜 검사기로 색인 · 읽기 · 기록 · 보고 · 설정 검사
├── test_scan_engines.py      # 새: 실제 엔진 (oletools 없으면 skip, clamd 없으면 그 시험만 skip)
├── scan_samples.py           # 새: 표본 만들기 · 위치 (parse_samples.py 처럼). 암호 OOXML 은 시험 때 만들고, 매크로 · hwp 암호 표본은 파일로 둠
├── samples/scan/             # 새: 손으로 만든 표본 (해롭지 않은 MsgBox 매크로 · 암호 hwp)
└── eval/measure_index_scan.py   # 새: SC-001~006 측정
specs/DA-039-index-file-scan/색인안전검사_평가보고서_20261230.md   # 새
```

## Phase 0 Research

### 끼울 자리

| 결정 | 근거 | 대안과 버린 이유 |
|---|---|---|
| 색인은 `_index_one` 안, 파일 지문(`_file_hash`)을 구한 바로 뒤 · "바뀌지 않아 건너뜀" 판단 **앞** | 검사를 나중에 켜도 이미 색인된 매크로 문서를 잡아야 한다(US1 시나리오 4). 지문 뒤라 같은 지문 캐시를 쓸 수 있다 | 판단 뒤에 두기 — 안 바뀐 문서는 영영 검사되지 않음 / `index_hash` 에 검사기 지문을 넣기 — 켜는 순간 모든 문서를 다시 임베딩(너무 비쌈) |
| 읽기는 `ReadToolBlock._open` 의 권한 확인 뒤 · `_load_text` 앞 | 볼 수 없는 문서에는 검사 결과조차 알리지 않음(권한 먼저). `check_grade`(DA-018)도 `_open` 을 물려받아 함께 보호됨 | `read_document` 함수 안 — 등급 확인 도구가 빠짐 |
| 검사기는 `da_core` 포트 + 새 블록 `da_scan`, 앱이 꽂음 | 블록 독립 원칙. `grade_checker` · `UnavailableGradeChecker` 와 같은 모양(꺼지면 `NoFileScanner`) | da_index 가 da_scan 을 바로 import — 블록끼리 기대게 됨 |
| 기록은 앱 층 `RecordingScanner` 가 `ParseIssueBook` 에 적음 | `ParseIssueBook` 은 `da_app` 안에 있어 da_index · da_tool_document 가 import 할 수 없다. 감싸개 하나로 색인 · 읽기 · 웹이 같은 기록을 남김 | 각 블록이 따로 적기 — 블록이 da_app 에 기댐 |
| 파일 단위 줄은 `ISSUE_KINDS` 와 다른 표 `SCAN_KINDS` | `ISSUE_KINDS` 는 웹 [파싱 보기]의 청크 문제 고르기 목록으로 그대로 화면에 나간다(`view.issue_kinds`). 섞으면 청크에 "매크로 발견"을 고를 수 있게 됨 | `ISSUE_KINDS` 에 더하기 — 화면 목록이 오염됨 |
| UNI-INDEX 는 `scan` 목록을 먼저 검사, 걸린 것이 있을 때만 깨끗한 파일을 하나씩 `index` | 라이브러리가 폴더를 스스로 훑고 파싱한다(`uni_store.py` `UniIndexer.index` → `store.call("index")`, 웹 `desk._run_job` 도 같은 호출). 걸린 것이 없으면 지금과 같은 한 번 호출 | 라이브러리에 뺄 목록 인자 — 다른 저장소라 이번에 못 고침([NEEDS CLARIFICATION]) |

### 엔진 · 형식 (1단계에 무엇을 넣나)

| 형식 · 검사 | 1단계 | 방법과 근거 |
|---|---|---|
| 옛 Office(doc · xls · ppt) 매크로 | 넣음 | OLE 파일 안에 VBA 저장소(`Macros/VBA` · `_VBA_PROJECT_CUR` · `VBA`)가 있는지 olefile 로 봄. 지금 지원 확장자 목록에 든 형식이라 실제 위험이 가장 큼 |
| OOXML(docx · xlsx · pptx · 매크로 형식) 매크로 | 넣음 | zip 목록에 `vbaProject.bin` · `xl/macrosheets/` 가 있는지. 없으면 바로 깨끗(빠른 길). 이름만 바꾼 `.docm` 도 잡힘 |
| Excel 4.0 매크로 시트(xls) | 넣음 | olevba 의 XLM 탐지. 오래됐지만 지금도 쓰이는 공격 경로 |
| 의심 판정(`macro = "suspicious"`) | 넣음(선택) | olevba 로 매크로 글을 뽑고 mraptor 규칙(자동 실행 + 쓰기 · 실행)으로 판정. 뽑은 글은 메모리에서만 쓰고 버림 |
| OOXML 암호 | 넣음 | 암호 걸린 OOXML 은 zip 이 아니라 OLE 이고 `EncryptionInfo` · `EncryptedPackage` 흐름을 가짐(MS-OFFCRYPTO). olefile 로 바로 봄 |
| 옛 Office 암호(RC4 · XOR) | 넣음 | msoffcrypto-tool `OfficeFile(...).is_encrypted()`. 형식마다 표시 위치가 달라 직접 구현하지 않음 |
| hwp 5.0 암호 | 넣음 | OLE 의 `FileHeader` 흐름 속성 비트(암호 설정 여부)를 봄. 한글 문서 형식 공개 문서에 정의됨. 매크로(스크립트)는 범위 밖 |
| hwpx 암호 | 넣음 | zip 안 `META-INF/manifest.xml` 에 암호 정보가 있는지 |
| zip 항목 암호 플래그 | 넣음 | OOXML · hwpx 는 zip 이라 표준 `zipfile` 의 항목 암호 비트로 함께 봄. `.zip` 자체는 색인 대상이 아님 |
| PDF 암호 | 경고만 | 파일 끝 트레일러의 `/Encrypt` 를 봄. 빈 사용자 암호(인쇄 · 복사만 막음)인 공문이 흔해 막으면 오탐이 많음. 열람 암호인지 가리려면 복호 라이브러리(pypdf 등)가 필요해 2단계 |
| ClamAV | 선택 | clamd `INSTREAM`(파일 bytes 를 로컬 소켓으로). `clamscan` 을 파일마다 띄우면 시그니처를 매번 읽어 느림. clamd 의 `StreamMaxLength`(기본 25MB) 보다 큰 파일은 `on_error` |
| hwp 매크로 · 악성 PDF 자바스크립트 · 내장 OLE 개체 | 범위 밖 | 검토 반영. 2단계 후보로 적음 |

### 실행 방식

| 결정 | 근거 | 대안과 버린 이유 |
|---|---|---|
| 일꾼 프로세스 하나를 띄워 두고 파일마다 일을 줌, 시간 상한을 넘으면 끝내고 새로 띄움 | 파이썬 스레드는 끊을 수 없다. 해로운 파일이 파서 라이브러리를 멈추게 해도 본 프로세스는 산다 | `asyncio.to_thread` — 시간 상한을 못 지킴 / 파일마다 새 프로세스 — 파일 수백 개에서 느림 |
| 같은 파일 지문 + 같은 검사기 지문은 프로세스 안에서 한 번만 | read_document 이어 읽기(offset) · 같은 대화 재요청 | 디스크 캐시 — 1단계에 저장소를 늘리지 않음(Complexity) |
| 걸린 기존 문서는 `store.remove_document` 뒤 `_mark_failed(이유)` | `mongo_store.mark_failed` 는 `$set` 만 해 청크가 남는다. 먼저 지워야 검색에 안 나옴 | `_mark_failed` 만 — 예전 청크가 계속 검색됨 |

## Phase 1 Design

### data-model

```text
ScanVerdict (da_core/contracts.py)
  result: "clean" | "blocked" | "warned" | "error"
  kind:   "" | "macro_found" | "encrypted" | "malware" | "pdf_encrypted" | "scan_error"
  engine: "macro" | "encrypted" | "clamav"     # 판정을 낸 엔진
  engine_version: "oletools 0.60.x" | "ClamAV 1.x/27xxx"
  codes:  ["vba_storage"] | ["xlm_sheet"] | ["autoexec", "write"] | ["ooxml_encrypted"] | ["Eicar-Test-Signature"]
  elapsed_ms: int
  # 문서 글 · 매크로 코드 · 경로 칸 없음

ScanBlocked (IndexReport.blocked 의 한 줄)
  path: str        # 보고에만 (화면 · CLI 표시용). parse_issues 에는 넣지 않음
  kind: str
  reason: str      # "매크로 발견" · "암호 걸린 파일" · "백신: Eicar-Test-Signature" · "검사 실패: 시간 상한 20초"

parse_issues.jsonl 파일 단위 줄 (DA-032 줄과 같은 파일)
  {ts, scope:"file", file_sha256, file_name, format, kind, engine, engine_version, codes,
   action:"skipped"|"warned", source:"index"|"read"|"web", chunk_no:0, chunk_fingerprint:"", parser_version:""}
  # chunk_no · chunk_fingerprint 는 ParseIssueBook.read 의 필수 칸 검사를 지나려고 빈 값으로 둠
```

### 포트 계약 (`da_core/ports.py`)

```python
class FileScanner(Protocol):
    # 결과를 바꾸는 값들(엔진 판 · 시그니처 판 · 설정) => 캐시 열쇠
    def fingerprint(self)->str: ...
    # 파일 하나 검사. 실패해도 예외 대신 result="error" 판정을 돌려줌
    async def scan(self, path:str, content_hash:str)->ScanVerdict: ...
    # doctor 와 색인 시작 전 확인용 {'enabled', 'engines': [{'name', 'ok', 'version', 'detail'}]}
    async def describe(self)->dict: ...
```

판정 → 처리(블록 쪽, 설정은 검사기가 이미 반영해 `result` 로 줌):
`clean` → 그대로 · `warned` → 그대로 하고 진행 줄에 경고 · `blocked` → 건너뜀 · `error` → `on_error="skip"` 이면 검사기가 `blocked`(kind `scan_error`)로 바꿔 줌, `"allow"` 면 `warned`.

### 설정 계약 (`config/config.toml`)

```toml
# [bong][YYYY-MM-DD] 색인 · 바로 읽기 전 파일 안전 검사 (DA-039) — 매크로 · 암호 걸린 파일은 파싱하지 않고 건너뜀
# - 검사는 이 컴퓨터 안에서만 한다. 파일을 밖으로 보내지 않음. 걸린 파일은 [trace].dir 의 parse_issues.jsonl 에 남음
# - 켜기 전에 oletools 를 설치하고 deepagent doctor 로 확인
[index.scan]
enabled = false
engines = ["macro", "encrypted"]   # "clamav" 를 더하면 아래 clamd 에도 물음
macro = "any"                  # "any" = 매크로가 있으면 걸림, "suspicious" = 자동 실행 + 의심 동작일 때만
on_detect = "skip"             # "skip" = 색인 · 읽기 안 함, "warn" = 하되 기록만 (도입 초기 시험용)
on_error = "skip"              # 검사 실패 · 시간 초과 · 크기 초과 : "skip" = 건너뜀, "allow" = 검사 없이 진행
check_read = true              # read_document(바로 읽기)도 검사
max_file_mb = 50               # 이보다 큰 파일은 검사하지 못함 => on_error
timeout_sec = 20               # 파일 하나 검사 시간 상한

[index.scan.clamav]            # engines 에 "clamav" 가 있을 때만
socket = ""                    # 맥 · 리눅스 "/opt/homebrew/var/run/clamav/clamd.sock" 같은 유닉스 소켓, 윈도우 "127.0.0.1:3310". 이 컴퓨터 주소만
required = false               # true 면 clamd 를 못 찾을 때 색인을 시작하지 않음
max_age_days = 7               # 시그니처가 이보다 오래되면 doctor 가 경고 (갱신은 회사 관리자가 freshclam 오프라인 미러로)
```

### 흐름 (색인 파일 하나)

```text
_index_files → _index_one(file_path)
  content_hash = _file_hash(file_path)
  verdict = await scanner.scan(file_path, content_hash)          # 꺼져 있으면 NoFileScanner → clean
  blocked 이면
     예전 문서가 있으면 store.remove_document(doc_id)
     _mark_failed(file_path, reason="안전 검사: 매크로 발견")      # 문서 줄에 이유 (mongo)
     report.blocked.append(ScanBlocked(...))
     return "안전 검사: 매크로 발견 — 건너뜀", None              # 진행 줄
  (RecordingScanner 가 scan 안에서 parse_issues 에 이미 적음)
  그 밖 → 지금 코드 그대로 (안 바뀐 문서 건너뜀 → 파싱 → 임베딩 → 저장)
          파싱 뒤 지문이 검사 때와 다르면 PortError("parser", "검사 뒤 파일이 바뀜") → 지금의 실패 처리
```

### 흐름 (read_document)

```text
_open → 파일 정하기 → content_hash → 권한 확인(check_file)
      → [새] check_read 이고 verdict.result == "blocked" → "오류: 안전 검사에서 {이유}가 발견되어 읽지 않았습니다. 내용을 짐작하지 말고 사용자에게 알리세요."
      → 이어 읽기 확인 → _load_text (지금 그대로)
```

### CLI · 화면 계약

- 진행 줄: `3/5  견적서.xls  안전 검사: 매크로 발견 — 건너뜀 · 0.1초`
- `format_report` 끝: `안전 검사로 건너뜀 1건` · `건너뜀: /…/반입문서/견적서.xls — 매크로 발견`
- `deepagent parse --issues`: `견적서.xls  파일 전체 · 매크로 발견 · 2026-12-30 · index`
- `deepagent doctor`: `파일 안전 검사  켜짐 · 매크로(oletools 0.60.x) · 암호 · ClamAV 없음(선택) · hwp 매크로는 보지 않음`
- 웹 작업 보고(`/api/index/job` 의 `report`): `blocked: [{path, kind, reason}]` 을 더함. find.js 는 `안전 검사로 건너뜀 N` 과 파일별 줄(`find-note bad`)을 보임. 올린 파일은 `path` 대신 파일 이름만

### quickstart (손으로 확인)

1. (구현 뒤) `uv pip install --python .venv/bin/python -r requirements.txt` 로 oletools · da_scan 을 설치한다.
2. `config.local.toml` 에 `[index.scan] enabled = true`.
3. `deepagent doctor` 에 "파일 안전 검사 켜짐 · 매크로 · 암호"가 보이는지 본다.
4. `tests/samples/scan/` 을 임시 폴더로 복사해 `deepagent index <폴더>` — 매크로 · 암호 표본이 "건너뜀"으로 나오고 깨끗한 파일만 색인되는지 본다.
5. `deepagent parse --issues` 에 파일 단위 줄이 보이는지, `logs/parse_issues.jsonl` 에 경로 · 글이 없는지 본다.
6. `deepagent ask "견적서.xls 읽어줘"` — 읽지 않았다는 답이 나오는지 본다.
7. (clamd 가 있는 PC 만) `engines` 에 `"clamav"` 를 더하고 EICAR 시험 파일로 4를 되풀이한다.

## Complexity Tracking

| 늘어나는 것 | 왜 필요한가 | 더 단순한 대안을 버린 이유 |
|---|---|---|
| 새 블록 `da_scan` 과 새 포트 | 블록 독립. 색인 · 읽기 · 웹 세 곳이 같은 검사기를 씀 | 각 블록에 검사 코드 복사 — 판정이 갈림 |
| 일꾼 프로세스 | 시간 상한 · 해로운 파일로부터 본 프로세스 보호 | 스레드 — 끊을 수 없음 |
| UNI-INDEX 의 "하나씩 넘기기" 우회 | 라이브러리가 폴더를 직접 훑음 | 라이브러리 고치기 — 다른 저장소. 뺄 목록 인자가 생기면 이 우회를 지움 |
| parse_issues.jsonl 에 다른 모양의 줄(scope=file) | 검수 장부를 하나로(DA-032 재사용) | 새 기록 파일 — 장부가 둘로 갈림 |

## 위험과 대책

| 위험 | 대책 |
|---|---|
| oletools 가 끌어오는 패키지의 사용권(예: pcodedmp 등)이 배포 조건에 맞는지 확인 전 | 설치 전에 의존 패키지 사용권을 표로 확인해 평가 보고서에 적는다. 맞지 않으면 `macro = "any"` 는 olefile(BSD) · zipfile 만으로 돌고(저장소 있음만 봄), `"suspicious"` 만 oletools 가 필요하도록 나눈다 |
| 사내 서식 매크로 문서가 모두 걸려 색인이 비어 보임 | 진행 줄 · 보고 · 화면에 이유를 분명히. 도입 초기에는 `on_detect = "warn"` 으로 몇 건인지 먼저 본다. 기본값은 [NEEDS CLARIFICATION] |
| PDF 암호를 막지 않아 생기는 빈틈 | 경고로 남기고, 파서가 못 읽으면 지금처럼 실패. 2단계에서 열람 암호만 가려 막기 |
| 검사로 색인이 느려짐 | OOXML 빠른 길, 지문 캐시, 일꾼 재사용. SC-004 로 재서 보고 |
| clamd 가 원격 주소로 설정됨(파일이 밖으로 나감) | 설정 검사에서 유닉스 소켓 · 127.0.0.1 · ::1 이 아니면 ConfigError (FR-011) |
| ClamAV 시그니처가 오래됨(에어갭) | doctor 경고(`max_age_days`). 갱신 방법은 보안 담당과 정함([NEEDS CLARIFICATION]) |
| 검사기 자체가 해로운 파일에 약함(파싱 라이브러리 취약점) | 일꾼 프로세스에서만 돌리고, 판정 dict 만 받는다. 검사 결과를 믿지 못하면 `on_error = "skip"` |
| UNI-INDEX 에서 걸린 파일이 있으면 `--prune` 이 이번에 빠짐 | 보고에 "안전 검사로 건너뛴 파일이 있어 사라진 문서 지우기는 이번에 하지 않았습니다"를 보임 |
