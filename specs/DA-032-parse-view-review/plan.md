# Implementation Plan: 파싱 · 청킹 결과 보기 · 검수

- **Feature ID**: DA-032 · **스펙**: [spec.md](spec.md) · **작업**: [tasks.md](tasks.md)
- **작성일**: 2026-12-28 · **상태**: Draft
- **기준 커밋**: deepagent `151db5b` (맥북 로컬)
- **백로그 ID**: DP-028

## Summary

`deepagent parse` 하위 명령(DA-001 T017 이어받음)과 웹 [색인] 탭의 [파싱 보기]를 더한다. 둘 다 이미 있는 `StructDocParser.parse()`(packages/da_adapters/da_adapters/docparse.py) 결과 `ParsedDoc` 를 같은 '보기 모양(ParseView)'으로 바꿔 보여 주기만 한다. 문제 표시는 `JsonlRecorder` 와 같은 방식의 작은 기록기로 `logs/parse_issues.jsonl` 에 덧붙이고, 글 내용은 기본으로 남기지 않는다. 새 도구(에이전트가 부르는 것)는 만들지 않는다 — 사람이 보는 명령 · 화면만이다.

## Technical Context

- **언어 · 판**: Python 3.12(저장소 .venv), 웹은 Starlette(DA-010) + 정적 JS(`web/static/find.js`)
- **의존성**: 새 의존성 없음. 파서는 `struct_docparse_safe`(SafeDocParser) 그대로
- **저장**: 읽기만. 새 파일은 `[trace] dir`(기본 `logs/`) 아래 `parse_issues.jsonl` 하나
- **테스트**: pytest (tests/test_cli.py · tests/test_web_media.py 방식, `tests/fakes.py` 의 FakeParser). 실제 파서 시험은 dylib 가 있을 때만(통합 표지)
- **대상 환경**: 맥(arm64) 먼저, 윈도우는 DA-003 · 윈도우실기확인 보고서 절차로 한 번 확인
- **성능 목표**: 파서 시간 + 출력 1초 이내(SC-004)
- **제약**: 서버(LLM · 임베딩 · DB) 없이 `parse` 동작(SC-002). 문서중앙화(m_) 문서는 1단계 제외

## Constitution Check (CLAUDE.md · 저장소 원칙)

| 원칙 | 이 스펙에서 | 판정 |
|---|---|---|
| 기능은 독립 블록 `packages/da_*` + config 한 절 | 보여 주기 기능이라 새 블록 대신 `packages/da_app` 안의 작은 모듈 2개(`parse_view.py` · `parse_issues.py`) + `[parse_issues]` 한 절. 에이전트 도구가 아니므로 `[tools]` 블록 규칙 대상 아님 | 통과(사유 기록) |
| 비밀값은 config.local.toml · env: 에만 | 비밀값 없음 | 통과 |
| 쓰기는 매번 승인 · 읽기 전용 원칙 | 원본 파일은 읽기만. 쓰는 것은 로그 파일 덧붙이기 하나(사람이 직접 누른 동작) | 통과 |
| 문서 글을 외부 LLM 으로 보내지 않음 | LLM 을 부르지 않음 | 통과 |
| 글 내용 저장 기본 끔(DA-008) | `parse_issues.save_text = false` 기본 | 통과 |
| 읽기 폴더 상한 · 관리자 정책(DA-014) | CLI 는 `[tools.read].read_roots`, 웹은 `[web.search].index_roots`(MediaDesk.allowed_path) 그대로. 정책 잠금 키 목록(policy.py)에 `parse_issues.save_text` 추가 | 통과 |
| tests/eval · report | 회귀 시험 + `report/파싱보기_평가보고서_YYYYMMDD.md` | 통과 |
| 주석 `[bong][날짜]` | 모든 새 코드 · 고친 줄 | 통과 |

## Project Structure

```text
deepagent/
├── config/config.toml                         # 고침: [parse_issues] 절 추가 (save_text = false, text_head_chars = 400)
├── packages/
│   ├── da_app/da_app/
│   │   ├── cli.py                             # 고침: parse 하위 명령 · _main 분기 (App 을 만들지 않고 파서만 엶)
│   │   ├── parse_view.py                      # 새: ParsedDoc → ParseView(dict), 사람이 읽는 출력, 표 포함 판정, 지문 비교
│   │   ├── parse_issues.py                    # 새: ParseIssue 기록 · 요약(--issues), 글 내용 끔 기본
│   │   ├── policy.py                          # 고침: 잠글 수 있는 키에 "parse_issues": ["save_text"]
│   │   └── web/
│   │       ├── desk.py                        # 고침: MediaDesk.parse_view(doc_id) · mark_parse_issue(...)
│   │       ├── media_routes.py                # 고침: GET /api/index/parse?doc_id= · POST /api/index/parse/issue
│   │       └── static/find.js                 # 고침: [색인] 탭 문서 줄에 [파싱 보기] · 청크 목록 · [문제 있음]
│   └── da_adapters/da_adapters/docparse.py    # 고치지 않음 (parse · fingerprint · version 그대로 씀)
├── tests/
│   ├── test_parse_view.py                     # 새: 보기 모양 · 출력 · 표 판정 · 오류 종료 코드 (FakeParser)
│   ├── test_parse_issues.py                   # 새: 기록 칸 · 글 없음(SC-003) · 요약
│   ├── test_web_media.py                      # 고침: /api/index/parse 거절 · 허용 경우 추가
│   └── test_parse_real.py                     # 새(통합): 실제 파서로 Indexer 청크와 일치(SC-001), dylib 없으면 건너뜀
├── report/파싱보기_평가보고서_YYYYMMDD.md       # 새
└── specs/DA-032-parse-view-review/            # 이 스펙
```

## Phase 0 Research

| 결정 | 근거 | 버린 대안 |
|---|---|---|
| `parse` 는 `App` 을 만들지 않고 `StructDocParser` 만 연다 | App 은 임베딩 · DB · LLM 연결을 준비함(app.py). `history` · `sessions` 처럼 가벼운 분기(cli.py `_main`)가 이미 있음. SC-002 | App.parser 재사용 — 서버가 꺼지면 실패 |
| 청크 옵션은 `config["parser"]["chunk"]` 그대로 | 색인과 같은 설정이어야 SC-001(일치)이 성립. app.py 139행과 같은 생성 방식 | 명령 인자로 청킹 옵션 바꾸기 — 2단계(`--tokens` 등 실험용) |
| 표 포함 여부는 Markdown 표 줄로 판정 | ParsedChunk 에 표 칸이 없음(da_core/contracts.py). `[parser.chunk] table_whole` 로 표가 한 청크에 들어감 | 파서에 표 플래그 추가 — 파서 프로젝트 작업, 이 스펙 밖 |
| 웹 파싱 보기는 원본 다시 읽기 | 색인 저장소(UNI · Mongo)마다 청크 꺼내는 API 가 다름. 다시 읽기는 두 저장소 공통 | 저장된 청크 보이기 — 2단계(NEEDS CLARIFICATION) |
| 색인 당시와 비교는 '색인 방법 지문'으로 | Indexer 는 `_index_hash`(파서 지문 + 임베딩 모델 + 차원 + 그룹)를 문서에 저장(da_index/block.py 265행). 같은 식으로 지금 값을 계산해 견줌 | 파서 지문만 따로 저장 — 기존 색인 형식 변경이라 하지 않음 |
| 문제 기록은 파일 지문(sha256) + 청크 번호 | 파일 이름 · 경로는 민감한 정보일 수 있음. 파일 이름은 NFC 이름만, 경로는 남기지 않음 | 경로 저장 — 재현에는 편하나 정보 노출 |
| 실행 기록에는 'parse_view' 이름 · 청크 수만 | DA-008 기본 원칙 | 글 저장 — save_text 켰을 때만 |

## Phase 1 Design

### data-model

```text
ParseView = {
  "title": "규정집", "format": "hwp", "parser_version": "0.7.0 blocks=11 …",
  "chunk_fingerprint": "a1b2…(16)", "index_hash_now": "…", "index_hash_then": "…" | null, "same_as_index": true | false | null,
  "warnings": ["OCR 부분 10/37쪽 (상한)"],
  "chunks": [ {"no": 3, "path": ["제5장 휴가", "제32조 (연차)"], "page_from": null, "page_to": null, "tokens": 212, "has_table": true, "text": "…"} ]
}
ParseIssue(JSONL 한 줄) = {
  "ts": "2026-12-28T10:00:00+09:00", "file_sha256": "…", "file_name": "규정집.hwp", "format": "hwp",
  "parser_version": "…", "chunk_fingerprint": "…", "chunk_no": 3, "kind": "table_broken", "source": "cli" | "web",
  "note_len": 12,                       # 메모 글자 수만
  "text_head": "…", "note": "…"         # save_text = true 일 때만
}
kind ∈ {table_broken, text_missing, order_wrong, bad_split, wrong_heading, garbled, other}
```

### CLI 계약

```text
deepagent parse <파일> [--json | --markdown] [--limit N] [--config …]
deepagent parse <파일> --issue <청크번호> --kind <종류> [--note "메모"]
deepagent parse --issues [--json]
종료 코드: 0 성공 · 1 파서 실패(파일 형식 · 파싱 오류) · 2 설정 · 파서 DLL 문제 · 3 허락 폴더 밖
```

사람이 읽는 출력(예시, 구현 전):

```text
규정집.hwp · hwp · 청크 41개 · 경고 1 (파서 0.7.0, 청킹 지문 a1b2c3d4)
  ! 표 2개를 글로 바꿈
── 청크 3 · 제5장 휴가 > 제32조 (연차) · 212토큰 · 표 ──
[규정집 > 제5장 휴가 > 제32조 (연차)]
| 근속 | 연차 |
…
```

### 웹 계약 (media_routes.py, 기존 `guarded` 감싸기 그대로)

- `GET /api/index/parse?doc_id=d_…&offset=0&limit=50` → `ParseView`(chunks 는 잘라서) 또는 `{error}` (403 허락 밖 · 404 없음 · 409 색인 중 · 502 파서 실패)
- `POST /api/index/parse/issue` `{doc_id, chunk_no, kind, note?}` → `{ok:true}`
- 볼 수 있는 범위 · 허락 폴더 검사는 `MediaDesk.visible_document` · `allowed_path` 재사용. 업로드 보관 파일(`uploads.is_kept`)은 허용, 지워진 업로드 · m_ 문서는 거절(FR-006)

### quickstart (검증 절차)

1. `deepagent parse tests/samples/<생성한 hwpx> --json | jq '.chunks | length'` → 0보다 큼
2. LLM · 임베딩 주소를 틀리게 한 config 로 같은 명령 → 종료 코드 0 (SC-002)
3. `deepagent parse 없는파일.exe; echo $?` → 1 과 이유
4. `deepagent parse 규정집.hwp --issue 3 --kind table_broken --note "칸 합침"` → `logs/parse_issues.jsonl` 마지막 줄에 `note_len: 5`, 글 칸 없음
5. `deepagent web` → [색인] 탭 → 문서 줄 [파싱 보기] → 청크 목록 → [문제 있음]
6. `deepagent parse --issues` → 파일 · 종류별 건수

## Complexity Tracking

| 지점 | 왜 필요한가 | 더 단순한 방법을 안 쓴 이유 |
|---|---|---|
| 새 블록이 아니라 da_app 안 모듈 | 에이전트 도구가 아니고 CLI · 웹 화면 기능이라 `[tools]` 블록 등록 대상이 아님 | 블록으로 만들면 에이전트에 노출될 위험만 늘어남 |
| 색인 방법 지문 재계산 | 색인과 지금 결과가 다를 때 오해 방지(FR-010) | 생략하면 "보기는 맞는데 검색은 틀림"의 원인을 놓침 |

## 위험과 대책

| 위험 | 대책 |
|---|---|
| 큰 문서에서 웹 응답이 무거움 | offset · limit(기본 50), 청크 글은 펼칠 때 따로 받지 않고 잘라서 보냄 |
| 다시 읽기가 색인과 다른 결과(설정 변경) | 지문 비교 표시(FR-010) |
| 문제 기록에 문서 글이 남음 | 기본 save_text = false, 관리자 정책으로 잠금 가능, SC-003 시험 |
| 파서 시간 상한 · 행 걸림 | SafeDocParser 의 시간 상한 그대로, 웹은 색인 작업 중이면 409 |
| 허락 폴더 밖 파일을 parse 로 읽음 | read_roots 검사(FR-004), 밖이면 있는지도 알리지 않음 |
| DA-001 과 이중 관리 | DA-001 파일은 고치지 않고, 이 스펙 머리말에 "T017 을 이어받음"을 적음. 구현 후 DA-001 상태 갱신은 사용자 판단 |
