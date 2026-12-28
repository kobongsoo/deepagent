# Feature Specification: 파싱 · 청킹 결과 보기 · 검수

- **Feature ID**: DA-032 · **폴더**: `deepagent/specs/DA-032-parse-view-review/`
- **작성일**: 2026-12-28 · **상태**: 구현 · 측정 끝 (2026-12-28, 윈도우 확인 남음. 평가 보고서(공개하지 않음))
- **기준 커밋**: deepagent `151db5b` (맥북 로컬, 2026-12-28 확인)
- **백로그 ID**: DP-028
- **앞 단계**: [DA-001](../DA-001-agent-cli-rag/spec.md)(US4 · T017 `parse` 명령 — 이 스펙이 이어받음) · [DA-024](../DA-024-web-media-search/spec.md)(웹 [색인] 탭) · [DA-008](../DA-008-run-history/spec.md)(실행 기록 · 글 내용 저장 기본 끔) · **함께 볼 문서**: [plan.md](plan.md) · [tasks.md](tasks.md)
- **입력(백로그 원문 요약)**: DA-001 US4(T017 `parse` 명령)가 아직 미완이다. 문서 하나의 파싱 결과(쪽 · 표 · OCR 글)와 청크 경계 · 머리글을 CLI와 웹 색인 탭에서 보여 주고, 사용자가 '문제 있음'으로 표시하면 `logs/parse_issues.jsonl` 에 남겨 struct_docparse 회귀 시험 문항으로 쓴다.
- **검토 반영(2026-12-28)**: 작은 스펙으로 개발.
  - 새 큰 기능이 아니라 **DA-001 T017 을 이 스펙에서 끝내고**, DA-024 [색인] 탭에 '파싱 보기'를 붙이는 작은 스펙으로 한다. DA-001 의 파일은 고치지 않고, DA-001 T017 은 이 스펙의 US1 로 갈음한다고 여기에 적는다.
  - 문제 표시는 `logs/parse_issues.jsonl`. 글 내용 저장은 기본 끔(DA-008 `[trace] save_text` 와 같은 원칙).
  - 확인한 사실: `packages/da_app/da_app/cli.py` 에 `parse` 하위 명령이 없다. 파서 어댑터 `packages/da_adapters/da_adapters/docparse.py` 의 `StructDocParser.parse()` 는 이미 `ParsedDoc`(markdown · chunks · warnings)를 돌려주고, `ParsedChunk` 에는 순번 · 절 경로 · 쪽(PDF만) · 토큰 수 · 글이 있다. 표 칸 위치 · OCR 신뢰도 값은 없다.

> 이 문서의 화면 예시는 모두 **구현 전에 쓴 예시**이며 실제 결과가 아니다.

## 1. 한눈에 보기

| | 지금 | 적용 후 |
|---|---|---|
| "이 hwp 규정집 표 내용이 답에 안 나와" | 파싱이 문제인지 검색이 문제인지 알 수 없음. 개발자가 파이썬으로 파서를 직접 불러 봐야 함 | `deepagent parse 규정집.hwp` → 쪽 · 표 · 청크 경계 · 머리 줄이 터미널에 보임 |
| 웹 [색인] 탭 | 색인 진행 · 문서 목록 · 청크 수 · 경고만 | 문서마다 [파싱 보기] → 청크 목록 · 경고 · 표가 들어간 청크 표시, [문제 있음] 버튼 |
| 파서 문제 보고 | 말로 전달, 재현 파일 · 위치 없음 | 문서 지문 · 청크 번호 · 문제 종류가 `logs/parse_issues.jsonl` 에 남아 파서 회귀 시험 문항이 됨 |

## User Scenarios & Testing

### User Story 1 — CLI 로 파싱 결과 보기 (Priority: P1) 🎯 MVP

설치 · 지원 담당자가 `deepagent parse 파일` 로 파서가 문서를 어떻게 읽고 어떻게 잘랐는지 색인 전에 확인한다. (DA-001 US4 · T017 을 이어받음)

**Why this priority**: 답이 틀린 원인을 파싱 · 검색으로 가르는 첫 도구다. 색인 · 서버 없이 파서만으로 돌아 현장에서 바로 쓸 수 있다.

**Independent Test**: tests/samples 의 hwp · pdf · docx 로 `parse` 를 돌려 Markdown · JSON 출력과 종료 코드만 본다(임베딩 · DB · LLM 서버 없이).

**Acceptance Scenarios**:
1. **Given** `규정집.hwp` 가 있고, **When** `deepagent parse 규정집.hwp` 하면, **Then** 문서 형식 · 청크 수 · 경고 요약 뒤에 청크마다 `── 청크 3 · 제5장 휴가 > 제32조 (연차) · 212토큰 ──` 머리와 글이 나온다.
2. **Given** 같은 파일, **When** `--json` 을 붙이면, **Then** `{title, format, parser_version, chunk_fingerprint, warnings, chunks:[{no, path, page_from, page_to, tokens, has_table, text}]}` 이 stdout 에 나온다.
3. **Given** 같은 파일, **When** `--markdown` 을 붙이면, **Then** 청크로 자르기 전 문서 전체 Markdown 이 나온다.
4. **Given** 지원하지 않는 파일(`.exe`)이거나 파서가 실패하면, **When** `parse` 하면, **Then** 파서 오류 코드와 이유를 stderr 에 알리고 0이 아닌 종료 코드로 끝난다(DA-001 US4 시나리오 2).

---

### User Story 2 — 웹 [색인] 탭에서 '파싱 보기' (Priority: P2)

웹 화면 사용자가 [색인] 탭의 문서 줄에서 [파싱 보기]를 눌러 같은 결과를 화면에서 본다.

**Why this priority**: 터미널을 쓰지 않는 사용자와 현장 시연에 필요하다. US1 의 결과 모양을 그대로 쓰므로 US1 뒤에 한다.

**Independent Test**: 시험용 웹 서버(test_web_media.py 방식, 가짜 파서)로 `/api/index/parse` 를 불러 청크 목록이 오는지, 허락 폴더 밖 · 볼 수 없는 문서는 거절되는지 본다.

**Acceptance Scenarios**:
1. **Given** 색인된 `규정집.hwp`(내 보기 범위 안), **When** [파싱 보기]를 누르면, **Then** 청크 번호 · 절 경로 · 토큰 수 · 표 포함 여부 목록과 파서 경고가 보이고, 청크를 누르면 글이 펼쳐진다.
2. **Given** 파일이 원래 위치에서 사라졌으면, **When** [파싱 보기]를 누르면, **Then** "원본 파일이 없어 다시 읽을 수 없습니다"를 보이고 아무것도 짐작하지 않는다.
3. **Given** 문서중앙화(m_) 문서 또는 내 보기 범위 밖 문서, **When** 요청하면, **Then** 1단계에서는 거절하고 이유를 알린다.

---

### User Story 3 — '문제 있음' 표시와 파서 회귀 문항 (Priority: P3)

사용자가 이상한 청크에 [문제 있음]을 눌러 문제 종류를 고르면 기록이 남고, 개발자는 그 기록으로 파서 회귀 시험 목록을 만든다.

**Why this priority**: 현장의 hwp 표 깨짐을 파서 개선으로 잇는 고리다. 보기(US1 · US2)가 먼저 있어야 의미가 있다.

**Independent Test**: CLI `parse 파일 --issue 3 --kind table_broken` 또는 웹 버튼으로 기록을 남기고, `logs/parse_issues.jsonl` 한 줄의 칸과 글 내용이 없음을 확인한다.

**Acceptance Scenarios**:
1. **Given** 청크 3의 표가 깨져 보이면, **When** [문제 있음] → '표 깨짐'을 고르면, **Then** `{ts, file_sha256, file_name, format, parser_version, chunk_fingerprint, chunk_no, kind:"table_broken", note_len}` 한 줄이 남고 청크 글은 남지 않는다.
2. **Given** `[parse_issues] save_text = true` 로 켰으면, **When** 표시하면, **Then** 청크 글 앞 400자와 사용자가 적은 메모가 함께 남는다.
3. **Given** 기록이 쌓였으면, **When** `deepagent parse --issues` 하면, **Then** 파일별 · 문제 종류별 건수와, 파서 판이 바뀐 뒤 같은 파일을 다시 읽어 청크 지문이 달라졌는지(고쳐졌을 수 있음)를 보인다.

### Edge Cases

- 아주 큰 문서(청크 수백 개): CLI 는 그대로 다 내보내되 `--limit N` 으로 줄임. 웹은 처음 50개만 보이고 [더 보기].
- 파서 시간 상한 초과 · 파서 DLL 없음 · 판이 낮음: `PortError('parser', …)` 그대로 이유를 알림(doctor 안내 포함).
- 스캔 PDF(OCR): 경고 `OCR 부분 10/37쪽 (상한)` 을 그대로 보임. OCR 신뢰도 값은 파서가 주지 않으므로 보이지 않음.
- 쪽 번호: `page_from/to` 는 PDF 만 있음. 없는 형식은 "쪽 정보 없음"으로 표시하고 지어내지 않음.
- 맥의 NFD 파일 이름: 제목 · 기록의 파일 이름은 NFC 로(docparse.py 와 같은 규칙).
- 색인할 때와 지금의 청킹 설정이 다르면: 다시 읽은 결과가 색인과 다를 수 있음을 지문 비교로 알림("색인 당시와 파서 설정이 다릅니다").
- 같은 청크에 문제 표시를 여러 번: 기록은 모두 남기되 `--issues` 요약은 (파일 지문, 청크 번호, 종류)로 합침.

## Requirements

### Functional Requirements

- **FR-001**: 시스템은 `deepagent parse <파일>` 명령으로 설정 `[parser]` · `[parser.chunk]` 와 같은 파서 · 청킹 옵션으로 파일 하나를 읽어 청크 목록을 사람이 읽는 형식으로 보여야 한다. 색인 · DB · 임베딩 · LLM 서버를 쓰지 않아야 한다.
- **FR-002**: `--json` 은 청크마다 순번 · 절 경로 · 쪽 · 토큰 수 · 표 포함 여부 · 글을, 문서마다 형식 · 파서 판 · 청킹 지문 · 경고를 담은 JSON 을 stdout 에 내야 한다. `--markdown` 은 청크 전 문서 Markdown 을 내야 한다.
- **FR-003**: 파서 오류는 오류 코드와 이유를 stderr 에 알리고 0이 아닌 종료 코드로 끝나야 한다(DA-001 종료 코드 규칙).
- **FR-004**: `parse` 가 읽을 수 있는 파일은 `[tools.read]` 의 읽기 폴더 상한(관리자 정책 DA-014 포함) 안이어야 한다. 밖이면 거절해야 한다.
- **FR-005**: 웹 [색인] 탭은 내 보기 범위(설정의 groups) 안 문서에 [파싱 보기]를 제공하고, 원본 파일을 다시 읽어 FR-002 와 같은 모양으로 보여야 한다. 경로는 `[web.search].index_roots` 안이어야 한다.
- **FR-006**: 1단계에서 문서중앙화(m_) 문서와 화면에서 올렸다가 지운 파일은 파싱 보기를 거절하고 이유를 알려야 한다.
- **FR-007**: 사용자는 청크 하나에 문제 종류(표 깨짐 · 글 빠짐 · 순서 뒤바뀜 · 잘못 자름 · 머리 줄 틀림 · 글자 깨짐 · 기타)를 골라 표시할 수 있어야 한다(웹 버튼, CLI `--issue N --kind 종류`).
- **FR-008**: 문제 표시는 `[trace] dir` 아래 `parse_issues.jsonl` 에 한 줄씩 덧붙여야 하며, 기본값은 글 내용(청크 글 · 메모)을 남기지 않아야 한다. `[parse_issues] save_text = true` 일 때만 청크 글 앞부분과 메모를 남긴다.
- **FR-009**: `deepagent parse --issues` 는 기록을 파일별 · 종류별로 모아 보이고, 지금 파서로 다시 읽어 청크 지문이 바뀌었는지 표시해야 한다(파일이 있을 때만).
- **FR-010**: 다시 읽은 결과의 청킹 지문(`StructDocParser.fingerprint()`)이 색인 당시와 다르면 화면과 CLI 에 알려야 한다.
- **FR-011**: 파싱 보기와 문제 표시는 실행 기록(runs JSONL, DA-008)에 도구 이름 · 결과 수만 남기고 글은 남기지 않아야 한다.

### Key Entities

- **ParseView**: 파일 하나를 다시 읽은 결과 — title, format, parser_version, chunk_fingerprint, indexed_fingerprint(있으면), warnings[], chunks[ChunkView].
- **ChunkView**: no, path[], page_from, page_to, tokens, has_table, text.
- **ParseIssue**: ts, file_sha256, file_name, format, parser_version, chunk_fingerprint, chunk_no, kind, source(cli|web), note_len, (save_text 일 때) text_head, note.

## Success Criteria

- **SC-001**: tests/samples 의 hwp · hwpx · pdf · docx 각 1건 이상에서 `parse --json` 의 청크 수 · 순번 · 글이 색인 경로(Indexer)가 만든 청크와 같다(같은 설정, 100% 일치).
- **SC-002**: 서버 없이 `parse` 가 돌아간다: LLM · 임베딩 · DB 주소를 끊은 상태에서 종료 코드 0.
- **SC-003**: 문제 표시 기록 30건을 만들었을 때 기본 설정에서 청크 글 · 메모가 한 글자도 남지 않는다(글 포함 검사 0건).
- **SC-004**: 웹 [파싱 보기] 는 청크 200개 이하 문서에서 누른 뒤 첫 목록까지 파서 시간 + 1초 안.
- **SC-005**: 허락 폴더 밖 경로 · 보기 범위 밖 문서 · m_ 문서 요청 10건이 모두 거절된다(있는지 여부도 알리지 않음).

## Assumptions

- 파서 판은 struct_docparse 0.7.0 이상이고, `ParsedChunk` 칸은 지금 그대로다. 표 포함 여부(has_table)는 청크 글의 Markdown 표 줄(`|…|`)로 판단한다(파서가 표 플래그를 주지 않음).
- 표 칸(행 · 열) 위치와 OCR 신뢰도는 이 스펙 범위가 아니다(파서 확장 필요, DP-026 2단계와 함께 검토).
- 색인 당시 청킹 지문은 색인 저장소의 문서 줄에서 읽을 수 있다. 못 읽으면 FR-010 비교는 생략하고 "비교할 수 없음"으로 표시한다.
- 파싱 보기는 원본 파일을 다시 읽는다. 저장된 청크를 DB 에서 꺼내 보이는 방식은 2단계로 둔다.

- [NEEDS CLARIFICATION: 웹 [파싱 보기]를 색인 저장소에 저장된 청크(지금 검색이 실제로 쓰는 것)로 보일지, 원본을 다시 읽은 결과로 보일지 — 이 스펙은 '다시 읽기'로 가정함]
- [NEEDS CLARIFICATION: parse_issues.jsonl 을 현장에서 개발팀으로 보낼 때 파일 원본(재현용)도 함께 받을 수 있는지 — 받을 수 없으면 회귀 문항은 지문만으로 관리]
