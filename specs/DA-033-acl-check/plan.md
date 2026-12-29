# Implementation Plan: 권한 진단 명령 (acl check)

- **Feature ID**: DA-033 · **스펙**: [spec.md](spec.md) · **작업**: [tasks.md](tasks.md)
- **작성일**: 2026-12-29 · **상태**: Draft
- **기준 커밋**: deepagent `3d25cb4`
- **백로그 ID**: DP-030

## Summary

`deepagent acl check <ID>...` 하위 명령을 더한다. 로컬 색인(`App.store`)과 문서중앙화 색인(`App.mpower_store`)에서 문서를 찾고, 로컬 문서는 그룹 겹침 규칙으로, 문서중앙화 문서는 이미 있는 `MpowerReader.index_check`(커넥터 `/index/check`)로 지금 판정을 받아 시각 · 지연과 함께 보인다. 결과는 `JsonlRecorder` 에 `kind="acl_check"` 한 줄로 남긴다. fail-closed 동작과 그 계약 시험은 이미 있으므로 손대지 않고, 진단 명령이 그 동작을 **말로 드러내기만** 한다.

## Technical Context

- **언어 · 버전**: Python 3.12 (저장소 기존 환경)
- **의존성**: 새 패키지 없음. `argparse`(cli), `time.monotonic`, 기존 `da_adapters.mpower_link` · `da_app.mpower_reader` · `da_adapters.recorder`
- **저장소**: 로컬 색인 `App.store`(MongoDB 또는 `[store].backend = "uni"`), 문서중앙화 색인 `App.mpower_store`(`[mpower].index_db`, 사용자별 DB, DA-006)
- **테스트**: pytest. 가짜 커넥터 `tests/fake_connector.py` + 계약 JSON `tests/contract/index_check.json` · `index_failed.json` · `index_wrong_shape.json` · `index_denied.json` 재사용. 가짜 저장소 `tests/fakes.py`
- **대상 환경**: 맥 · 윈도우 · 리눅스 CLI (서버 없이 도는 명령은 아님: 문서 DB 와 커넥터가 필요)
- **성능 목표**: 문서중앙화 문서 하나 = 관리서버 지연 + 0.5초 이내 (SC-003)
- **제약**: 커넥터는 고치지 않음. 거부 이유는 받을 수 없음. 읽기만.

## Constitution Check

| 원칙 (CLAUDE.md · 기존 스펙) | 이 계획 | 판정 |
|---|---|---|
| 기능은 독립 블록 `packages/da_*` + config 한 절 | 도구(모델이 부르는 것)가 아니라 운영 명령이라 블록이 아니라 `da_app` 에 둔다. `parse`(DA-032) · `history`(DA-008) 와 같은 자리. 설정은 새 절 `[acl_check]` 하나 | 통과(예외 사유 Complexity Tracking) |
| 비밀값은 config.local.toml · env: 만 | 새 비밀값 없음. 커넥터 토큰은 기존 `ConnectorHome` 이 다룸 | 통과 |
| 쓰기는 매번 승인, 읽기 전용 원칙 | 색인 · 권한을 바꾸지 않음. 승인 화면도 열지 않음(FR-009) | 통과 |
| 문서 글을 외부 LLM 으로 보내지 않음 | 모델을 부르지 않음 | 통과 |
| 못 읽게 된 파일의 존재를 알리지 않음 (DA-006 FR-007) | 거부 · 확인 못 함이면 이름 · 경로를 내지 않음(FR-006) | 통과 |
| 기록에 글 내용을 남기지 않음 (DA-008 `[trace].save_text`) | ID · 판정 · 지연만 | 통과 |
| tests/eval · report | pytest 시험 + `report/권한진단_평가보고서_<날짜>.md` | 통과 |
| 주석 `[bong][날짜]` | 새 코드 모두 `[bong][2026-12-29] DA-033` | 통과 |
| 관리자 정책(DA-014) | `mpower` 블록이 막혔으면 문서중앙화 판정 안 함. `acl_check.enabled` 를 정책 `[fixed]` 로 잠글 수 있음 | 통과 |

## Project Structure

```text
deepagent/
├── config/config.toml                         # 고침: [acl_check] 절 추가 (enabled · max_ids · slow_sec)
├── packages/da_app/da_app/
│   ├── acl_check.py                           # 새 파일: ID 해석 · 판정 · 화면 글 · JSON
│   └── cli.py                                 # 고침: "acl" → "check" 하위 명령, 실행 분기
├── packages/da_adapters/da_adapters/
│   └── recorder.py                            # 고침: JsonlRecorder.write_acl_check() 추가
├── tests/
│   ├── test_acl_check.py                      # 새 파일: 판정 · 이름 감춤 · 종료 코드 · 호출 수
│   └── contract/                              # 재사용만 (새 계약 JSON 없음)
└── report/권한진단_평가보고서_<날짜>.md       # 새 파일: SC 측정 결과
```

고치지 않는 곳: `da_retrieve/mpower_search.py`, `da_adapters/mpower_link.py`, `tests/test_mpower_link.py`, `tests/contract/*.json`, 커넥터.

## Phase 0 Research

| 결정 | 근거 | 대안 · 버린 이유 |
|---|---|---|
| 관리서버 판정은 기존 `MpowerReader.index_check` 를 그대로 씀 | 검색 · 열기가 쓰는 것과 같은 길이어야 "진단 = 실제 동작" 이 됨 | 커넥터에 진단 전용 API 추가 → 커넥터 저장소 작업, 실제 동작과 어긋날 위험 |
| 판정 값은 allowed · denied · unknown 셋 | `/index/check` 가 이유 없이 허용 목록만 줌(`tests/contract/index_check.json`) | 이유 표시 → 커넥터 변경 필요(NEEDS CLARIFICATION) |
| 거부 · 확인 못 함이면 이름 · 경로 감춤 | DA-006 FR-007, `App.mpower_index_status` 도 같은 규칙(실패 파일 중 지금 읽을 수 있는 것만 이름 표시) | 운영 담당에게는 보이기 → 진단이 존재 확인 수단이 됨 |
| 로컬 판정은 `da_retrieve` 규칙과 같은 함수로 | 두 군데 규칙이 갈라지면 진단이 거짓이 됨. `da_retrieve/block.py` 352행 `is_forbidden`(그룹이 비면 막지 않음. 하지만 검색 · 열기는 288행 규칙이라 아무에게도 안 보임 — T003 에서 확인, 진단은 288행 규칙을 씀) | 진단에 따로 규칙 작성 → 갈라질 위험. 288행 `has_permission` 과 352행 규칙이 다른지 T003 에서 확인 |
| 파일 ID → `m_` 문서 찾기는 `mpower_store.list_documents()` 의 `file_id` 칸 | 이미 `mpower_index_status` 가 같은 칸을 씀 | DB 질의 추가 → 저장소 두 종류(uni · mongo) 모두 고쳐야 함 |
| 기록은 runs JSONL 의 `kind="acl_check"` | `write_guide` · `write_compare` 처럼 실행 아닌 일도 runs 에 남기는 관례 | `mpower-used-*.jsonl` → 열람 기록과 섞임 |
| 종료 코드 0 · 1 · 2 | `cli.py` 의 `EXIT_OK` · `EXIT_ERROR` · `EXIT_CONNECTION` 재사용 | 거부를 종료 코드로 → 거부는 정상 결과라 0 |

## Phase 1 Design

### data-model

```python
# packages/da_app/da_app/acl_check.py  [bong][2026-12-29] DA-033
@dataclass
class AclCheckRow:
    id: str                                   # 넣은 ID 그대로
    kind: Literal["local", "mpower", "none"]
    status: str = ""                          # 색인 상태 (indexed · failed · "")
    chunks: int = 0
    title: str = ""                           # 허용일 때만 채움 (FR-006)
    groups: list[str] = field(default_factory=list)       # 로컬: 문서 그룹
    view_groups: list[str] = field(default_factory=list)  # 로컬: 보기 범위
    verdict: Literal["allowed", "denied", "unknown", "not_indexed"] = "not_indexed"
    error_code: str = ""                      # unknown 일 때 MpowerError.code (network · denied · not_approved · failed …)
    checked_at: str = ""                      # ISO, 초까지
    latency_sec: float | None = None          # 관리서버에 물은 시간 (로컬은 None)
```

### CLI 계약

```text
deepagent acl check <ID> [<ID> ...] [--groups 인사,all] [--json] [--config …]
```

화면 글(한 줄 + 설명 줄):

```text
[F2026…] 문서중앙화 색인 · 청크 14 · 관리서버 판정: 허용 · 확인 12:03:11 · 0.90초 · 「2027 예산안.hwp」
[F2026…] 문서중앙화 색인 · 관리서버 판정: 거부 (이유는 관리서버가 알려 주지 않음) · 확인 12:03:11 · 0.88초
[F2027…] 문서중앙화 색인 · 관리서버 판정: 확인 못 함 (network) — 검색 · 열기에서는 이 문서를 0건으로 다룹니다
[d_70f5…] 로컬 색인 · 문서 그룹 인사 · 보기 범위 all · 판정: 안 보임 (겹치는 그룹 없음)
```

`--json`:

```json
{"checked_at": "2026-12-29T12:03:11+09:00", "rows": [{"id": "F2026…", "kind": "mpower", "verdict": "denied", "latency_sec": 0.88, "chunks": 0, "title": ""}]}
```

종료 코드: 0 모두 확인됨 · 1 ID 모양 오류 · 설정 오류 · 2 하나라도 unknown(연결 · 서버 문제).

### 설정 (config/config.toml 새 절)

```toml
[acl_check]                # [bong][2026-12-29] deepagent acl check — 문서 하나가 왜 보이나 · 안 보이나 (DA-033)
enabled = true             # false 면 명령을 거부 (관리자 정책 [fixed] 로 잠글 수 있음)
max_ids = 50               # 한 번에 받을 ID 수 (관리서버에는 한 번에 물음)
slow_sec = 2.0             # 관리서버 지연이 이보다 길면 '[느림]' 표시
```

### 기록 줄 (runs-YYYYMMDD.jsonl)

```json
{"time": "…", "run_id": "…", "kind": "acl_check", "ids": ["F2026…"], "rows": [{"id": "F2026…", "kind": "mpower", "verdict": "denied", "error_code": "", "latency_sec": 0.88}], "policy_sha": "…"}
```

### 흐름

1. `cli.py` → `args.command == "acl"` 분기. App 을 만들되 에이전트 · 모델은 만들지 않는다(모델 서버가 꺼져 있어도 동작).
2. ID 분류: `d_` → 로컬, `m_` → 문서중앙화 색인 문서, 그 밖 → 문서중앙화 파일 ID 로 보고 `file_id` 칸으로 찾기.
3. 로컬: `App.store.list_documents()` 에서 찾아 `acl_groups` 와 `view_groups(config["acl"]["groups"])` 로 판정.
4. 문서중앙화: 연결 · 색인 허락이 없으면(`link.can_index()` 거짓) unknown(not_approved). 있으면 `App._open_my_index()` 후 찾은 `(folder_key, file_id)` 를 모아 `index_check` 한 번. `time.monotonic` 으로 지연. `MpowerError` 는 unknown + code.
5. 허용 행만 title 을 채움. 화면 · JSON 출력. `JsonlRecorder.write_acl_check()`.

### quickstart (검증 절차)

1. `pytest tests/test_acl_check.py -q` — 5가지 경우 · 이름 감춤 · 호출 수 통과.
2. 로컬: `deepagent index ./문서/예시.hwpx --groups 인사` → `deepagent acl check d_…` (안 보임) → `deepagent acl check d_… --groups 인사` (보임).
3. 사내: 커넥터 실행 후 `/mpower index "폴더"` → `deepagent acl check <파일ID>` → 관리서버에서 그 폴더 권한을 빼고 다시 실행 → 거부, 이름 없음 확인.
4. `deepagent history` 에 acl_check 줄이 보이는지.

## Complexity Tracking

| 원칙에서 벗어난 점 | 왜 필요한가 | 더 단순한 대안을 버린 이유 |
|---|---|---|
| 독립 블록(`da_*`)이 아니라 `da_app` 안 모듈 | 모델이 부르는 도구가 아니고 운영 명령이다. 같은 성격의 `parse` · `history` 도 `da_app` 에 있다 | 새 블록 → 도구 목록 · 정책 · 레시피에 섞여 모델이 부를 수 있게 될 위험 |

## 위험과 대책

| 위험 | 대책 |
|---|---|
| 진단이 "이 ID 의 문서가 있나" 를 캐는 데 쓰임 | 거부 · 확인 못 함이면 이름 · 경로 감춤, 실행 기록에 누가 무엇을 물었는지 남김, 정책으로 끌 수 있음 |
| 로컬 판정 규칙이 검색과 갈라짐 | 판정 함수를 `da_retrieve` 에서 가져다 씀(또는 같은 시험 표로 두 곳을 함께 시험) |
| 거부 이유를 기대하는 사용자 | 화면에 "이유는 관리서버가 알려 주지 않음" 을 명시, 커넥터 확장은 NEEDS CLARIFICATION 으로 따로 |
| 커넥터 미실행 시 명령이 오래 멈춤 | 기존 `find_url` · `health` 의 3초 시간 상한 그대로, 연결 안 되면 바로 unknown |
| 윈도우 경로 · 시간대 표시 | 시각은 `astimezone()` ISO, 윈도우 확인은 Polish 단계 |
