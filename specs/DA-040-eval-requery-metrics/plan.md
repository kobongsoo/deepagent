# Implementation Plan: 평가에 재조회 · 중복 호출 지표 추가

- **Feature ID**: DA-040 · **스펙**: [spec.md](spec.md) · **작업**: [tasks.md](tasks.md)
- **작성일**: 2026-12-31 · **기준 커밋**: deepagent `3445315` · **백로그 ID**: DP-036

## Summary

측정 스크립트가 문항마다 "어떤 도구로 어떤 문서를 열었는지"를 결과 JSON 에 짧게 남기고(`calls`), 평가 어댑터가 이것으로 재열람 수와 조회/실행 비율을 계산해 요약 · 점수표 · 견주기에 칸을 더한다. 에이전트 실행 경로는 건드리지 않는다. 검색어 유사도 재검색(US3)은 save_text 실행에서만 2단계로 더한다.

## Technical Context

- **언어**: Python 3.12 (저장소 `.venv`)
- **바꾸는 곳**: `packages/da_app/da_app/eval/`(adapters · store · compare), `tests/eval/` 측정 스크립트, `config/config.toml [eval]`
- **새 의존성**: 없음(US3 의 임베딩은 이미 쓰는 사내 임베딩 서버 · `da_adapters` 의 임베딩 클라이언트를 다시 씀)
- **입력 데이터**: `AgentResult.tool_calls`(`ToolCallRecord`: name · agent · args · ok · result_count · approval) — `packages/da_core/da_core/contracts.py` 353행
- **도구 종류 판정**: `ToolSpec.side_effect`(read · write · external) — `contracts.py` 328행. 측정 스크립트가 블록 레지스트리에서 이름 → side_effect 표를 만든다.
- **테스트**: `tests/` 단위 시험(pytest) + `tests/eval` 실측(로컬 LLM 서버)
- **성능 목표**: 결과 JSON 만 읽어 계산, 측정마다 1초 이하
- **제약**: 실행 기록(runs JSONL)의 기본 저장 내용 · `[trace] save_text = false` 원칙을 바꾸지 않는다. 결과 JSON 에도 검색어 · 경로 원문을 기본으로 남기지 않는다.

## Constitution Check

| 원칙 (CLAUDE.md · 저장소 관례) | 이 설계 |
|---|---|
| 기능은 독립 블록 `packages/da_*` + config.toml 한 절 | 평가 기능이라 기존 `da_app/eval` 안에 둔다. 설정은 기존 `[eval]` 절에 키 2개 추가(새 절 없음) ✅ |
| 비밀값은 config.local.toml · env: | 비밀값 없음 ✅ |
| 쓰기는 매번 승인 · 읽기 전용 원칙 | 평가 결과 파일만 씀(기존과 같음). 에이전트 도구 동작 변화 없음 ✅ |
| 문서 글을 외부 LLM 으로 보내지 않음 | 모델 호출 없음. US3 임베딩도 사내 서버만 ✅ |
| tests/eval 측정 · report 평가 보고서 | SC-003 실측을 `report/` 아래 평가 보고서로 남김 ✅ |
| 주석 `[bong][날짜]` | 모든 추가 코드에 `[bong][2026-12-31] DA-040` ✅ |
| 진행 상태는 spec 머리말 · tasks 에만 | 카드에 상태 없음 ✅ |

## Project Structure

```
packages/da_app/da_app/eval/
├── calls.py            # 새로: tool_calls → calls 줄 만들기, 재열람 · 조회/실행 세기 (순수 함수)
├── adapters.py         # 고침: _common 이 item["calls"] 를 row 로 옮김, summarize 에 "requery" 칸
├── store.py            # 고침: requery_text() — '재열람 2.3(최대 5) · 조회:실행 8:2'
└── compare.py          # 고침: _is_requery_regress, rows[].requery_regress, failed 에 포함
tests/eval/
├── eval_calls.py       # 새로: 측정 스크립트가 함께 쓰는 call_rows(result, side_effects, save_text)
├── measure_tasks.py    # 고침: 결과 줄에 "calls" 추가 (201 · 219행 부근)
├── measure_mpower_tasks.py  # 고침: 같음
└── (common 어댑터를 쓰는 다른 measure_*.py — T012 에서 목록 확정)
tests/
└── test_eval_requery.py     # 새로: calls · summarize · compare 단위 시험
config/config.toml           # [eval] regress_requery = 0.5 · requery_similarity = 0.9 (US3)
report/
└── 재조회지표_평가보고서_YYYYMMDD.md   # SC-003 실측
```

## Phase 0: Research

| 결정 | 근거 | 버린 대안 |
|---|---|---|
| 계산은 평가 결과 JSON 에서 한다 | 측정 스크립트가 이미 `AgentResult` 를 손에 쥐고 있고(`measure_tasks.py` 201행), 어댑터 · 견주기에 칸을 더하는 길이 이미 있다(인용 · 내용 · 안전) | runs JSONL 에서 읽기 — save_text=false 면 args 가 없고(recorder 는 인자 이름만), 평가 실행과 짝짓기가 번거로움 |
| 재열람 키 = (도구 종류, 문서 ID, 위치) | 이어 읽기(offset 다름)는 정상 동작이라 빼야 함 | 문서 ID 만 — 긴 문서 이어 읽기를 헛수고로 잘못 셈 |
| 경로는 지문(sha256 앞 12자)만 | DA-008 원칙(경로 · 글 기본 비저장) | 경로 원문 |
| 조회/실행 = side_effect | 블록이 이미 선언한 값이라 새 표가 필요 없음 | 도구 이름 목록 하드코딩 |
| 회귀 = 문항당 평균 증가 ≥ 0.5 | 문항 수가 다른 결과와도 견줄 수 있음 | 총합 비교 |

## Phase 1: Design

### data-model — 결과 JSON 문항 줄에 더하는 칸

```json
{"question": "...", "ok": true, "tools": ["search_docs", "get_document", "get_document"],
 "calls": [
   {"name": "search_docs", "agent": "main", "ok": true, "approval": "none", "kind": "read", "doc_key": ""},
   {"name": "get_document", "agent": "main", "ok": true, "approval": "none", "kind": "read", "doc_key": "get_document:d_17"},
   {"name": "get_document", "agent": "researcher", "ok": true, "approval": "none", "kind": "read", "doc_key": "get_document:d_17"}
 ]}
```

- `doc_key` 만들기: `get_document` → `doc_id`(+`section_id`), `read_document` → `path` 지문 + `offset`, `mpower_read` → `file` + `offset`, 그 밖 → "".
- save_text 일 때만 `query`(검색 도구의 `query` 인자) 칸을 더한다(US3).

### 측정 요약 칸 (adapters.summarize)

```json
"requery": {"items": 20, "reopen_total": 46, "reopen_mean": 2.3, "reopen_max": 5, "reopen_items": 12,
            "lookups": 160, "actions": 40, "blocked": 2, "subagent_calls": 31}
```

### 계약

- `calls.call_rows(tool_calls:list[ToolCallRecord], side_effects:dict[str,str], save_text:bool) -> list[dict]`
- `calls.count_requery(calls:list[dict]) -> dict` — 문항 하나
- `calls.summarize_requery(rows:list[dict]) -> dict | None` — calls 칸이 하나도 없으면 None
- `compare._is_requery_regress(before:dict, after:dict, regress_requery:float) -> bool`
- 점수표 칸 글: `store.requery_text(requery:dict|None) -> str` → `'2.3(최대 5) · 8:2'` · `'—'`

### quickstart (검증 절차)

```bash
.venv/bin/python -m pytest tests/test_eval_requery.py -q          # 단위 시험 (모델 서버 없이)
deepagent eval --suite quick                                      # 기준 실행 A
# config.local.toml 에 [agent] summarize_at_tokens = 4000
deepagent eval --suite quick                                      # 실행 B
deepagent eval compare <A> <B>                                    # 재열람 칸 · ▼ 확인
```

## Complexity Tracking

| 늘어나는 것 | 왜 필요한가 | 더 단순한 안을 버린 까닭 |
|---|---|---|
| 측정 스크립트마다 `calls` 쓰기 | 결과 JSON 에 호출 정보가 이름뿐이라 | 공통 함수 `tests/eval/eval_calls.py` 하나로 묶어 스크립트마다 한 줄만 고침 |

## 위험과 대책

| 위험 | 대책 |
|---|---|
| 온도 0 이어도 재열람이 실행마다 흔들려 거짓 ▼ | SC-002 로 같은 설정 두 번 실행해 흔들림 폭을 재고 문턱을 정함. ▼ 는 '확인해 볼 곳'(기존 문구와 같음) |
| 결과 JSON 이 커짐 | 문항당 호출은 상한 10~12회라 줄 수가 작음 |
| 도구 이름이 바뀌어 doc_key 규칙이 빗나감 | doc_key 규칙을 `calls.py` 한 곳 표로 두고 단위 시험에 도구 이름 목록 대조를 넣음 |
| 하위 에이전트 호출이 결과에 빠짐 | `ToolCallRecord.agent` 로 이미 구분돼 있음 — 시험에 researcher 줄 포함 |
