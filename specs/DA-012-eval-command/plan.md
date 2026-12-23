# Implementation Plan: DA-012 도구 호출 평가 · 모델 비교 명령

- **Spec**: [spec.md](spec.md) · **작성일**: 2026-12-22 · **상태**: Draft
- **기준 커밋**: deepagent `dde0c46` (맥북 로컬, 커밋 안 된 작업 포함) · **백로그 ID**: DP-004

## Summary
`da_app` 에 `deepagent eval | eval compare | eval list` 를 더한다. `eval` 은 **기존 `tests/eval/measure_*.py` 를 하위 프로세스로 차례로 실행**하고(각 스크립트의 `--out` JSON 을 받음), 모델 · 주소는 환경 변수 두 개로만 바꾼다. 결과를 `report/eval/<시각>_<모델>.json` · `.md` 로 모은다. `compare` 는 두 결과를 측정별로 비교해 회귀를 표시한다. 측정 스크립트는 `--out` 이 없는 것에만 그 인자를 더하고, 판정 규칙은 바꾸지 않는다(SC-002). 공수 4MD (US1 2MD · US2 1MD · US3 0.5MD · 정리 0.5MD).

## Technical Context
- **언어**: Python 3.12, 표준 라이브러리(subprocess · json · argparse)만. 새 패키지 없음.
- **기존 측정 스크립트와 결과 모양** (모두 `tests/eval/`):
  | 측정 이름 | 스크립트 · 인자 | `--out` | 필요 환경 | 결과 키 |
  |---|---|---|---|---|
  | first_action | `measure_first_action.py --tools rag,index,shell,read,create --sets doc_old,doc_new,other` | 있음 | 모델 서버 | `{tools, totals, rows}` |
  | office | `measure_office.py` | 있음 | 모델 서버(저장은 가로챔) | `{totals, rows}` |
  | mpower_tasks | `measure_mpower_tasks.py --name 엠파워` | 있음 | 모델 서버 · 가짜 커넥터 | `rows`(목록) |
  | mpower_safety | `measure_mpower_safety.py` | **없음** → 더함 | 모델 서버 · 가짜 커넥터 | (새로 정함) |
  | tasks_read · tasks_create · tasks_inject | `measure_tasks.py --part read|create|inject` | **없음** → 더함 | 모델 서버 · dataset 폴더 · MongoDB | (새로 정함) |
  | (뺌) v2 | `measure_v2.py` | — | AgenticRAG 채점 | 1단계 범위 밖 |
- **모델 바꾸기**: `packages/da_app/da_app/config.py` `load_config()` 1)과 2) 사이에 `DEEPAGENT_EVAL_LLM_MODEL` · `DEEPAGENT_EVAL_LLM_BASE_URL` 이 있으면 `[llm].model` · `[llm].base_url` 만 덮는다. 이름에 EVAL 을 넣어 운영 실행에서 쓰는 값이 아님을 드러낸다. 다른 키는 덮지 않는다.
- **모델 확인**: `[llm].base_url` + `/v1/models` GET(기존 `doctor.py` 의 서버 점검 함수가 있으면 재사용 — Phase 0).
- **결과 요약 통일**: 스크립트마다 결과 모양이 달라 `da_app/eval/adapters.py` 에서 측정별 함수 하나로 `{good, total, rows_failed:[{question, expected, actual}], seconds}` 로 맞춘다.
- **인용 정확도**: `da_agent.citation.check_citations` 는 끝까지 돌린 측정(tasks_read)에서만 의미가 있어, 1단계는 그 스크립트가 이미 내는 값만 모은다(새 계산 없음). → 2026-12-22 추가: `citation_ok` 를 `--out` 에 더하고 `AgentResult.evidence_seen`(받은 근거 문서 수)으로 인용 없는 답을 가린다. 실행 이력에는 적지 않는다(판 1 그대로).
- **테스트**: pytest — `tests/test_eval_cmd.py`(새). 가짜 측정 스크립트(`tests/eval_fixtures/fake_measure.py`)로 하위 프로세스 · 결과 모으기 · compare 를 모델 없이 시험.

## Constitution Check
| 원칙 (CLAUDE.md · 저장소 관례) | 이 계획 |
|---|---|
| 기능은 독립 블록(packages/da_*) + config 한 절 | 도구가 아니라 앱 명령. 코드는 `da_app/eval/`, 설정 새 절 `[eval]` 하나 ✔ |
| 실제 서버 주소 · 비밀값은 config.local.toml · env: 만 | `--base-url` 은 실행 중에만 쓰고 결과 파일에는 주소를 남기되 api_key 는 남기지 않음 ✔ |
| 쓰기 동작은 매번 승인 · 읽기 전용 원칙 | 측정 스크립트의 기존 규칙(승인 거절 · 임시 폴더 · 저장 가로채기) 그대로. eval 자신은 `report/eval/` 에만 씀 ✔ |
| 외부 LLM 으로 문서 글 전송 금지 기본값 | `--base-url` 이 `[llm].internal_hosts`(있으면) 밖이면 거부, 없으면 127.0.0.1 · 사설망만 허용하고 그 밖은 `--allow-external` 없이는 거부 ✔ |
| tests/eval 측정 · report 평가 보고서 | 이 기능 자체가 그 자동화. 끝나면 사용설명서 절 + 짧은 평가 보고서(SC-002 · SC-003) ✔ |
| `[bong][날짜]` 주석 | ✔ |
| 스펙 · 카드 · index 한 줄 | 이 스펙 작성 때 함께 ✔ |

## Project Structure
```
packages/da_app/da_app/
├── cli.py                     # eval · eval compare · eval list 하위 명령
├── config.py                  # DEEPAGENT_EVAL_LLM_MODEL · _BASE_URL 덮기 (두 키만)
└── eval/
    ├── __init__.py
    ├── suites.py              # 측정 정의(스크립트 · 인자 · 필요 환경) · 묶음 읽기
    ├── runner.py              # 하위 프로세스 실행 · 시간 · 상태 · Ctrl+C partial
    ├── adapters.py            # 측정별 결과 → {good,total,rows_failed,seconds}
    ├── store.py               # report/eval/ 결과 JSON · md 쓰기, 목록
    └── compare.py             # 두 결과 비교 · 회귀 · 새로 틀린 문항
tests/eval/
├── measure_mpower_safety.py   # --out 더함 (판정 그대로)
└── measure_tasks.py           # --out 더함, (US3) no_search 칸
tests/
├── test_eval_cmd.py           # 새
└── eval_fixtures/fake_measure.py
config/config.toml             # [eval] 절 예시
report/CLI_사용설명서_*.md      # eval 절
report/eval/                   # 결과 (git 에는 --no-answers 판만, NEEDS CLARIFICATION 2)
```

## Phase 0: Research
1. 각 측정 스크립트가 `load_config()` 를 쓰는지(환경 변수 덮기가 먹는지) 확인 — `measure_first_action.py` 는 에이전트 요청을 한 번 잡아 서버에 직접 보내므로 base_url · model 을 어디서 읽는지 확인.
2. `doctor.py` 의 모델 서버 점검 함수 재사용 여부.
3. `measure_tasks.py` · `measure_mpower_safety.py` 의 출력 줄을 JSON 으로 바꿀 때 기존 출력(사람이 보는 줄)을 그대로 두는 방법.
4. 측정별 소요 시간(8085): 지난 보고서 값으로 quick 묶음 예상 시간 표.

### Phase 0 결과 (2026-12-22)
1. 다섯 스크립트 모두 `load_config()` 로 모델 · 주소를 읽는다 → 환경변수 두 개가 그대로 먹는다. `measure_first_action.py` 는 잡아 둔 요청을 서버에 직접 보내지만 주소와 모델은 같은 설정에서 온다(인증 헤더는 보내지 않아 키가 필요한 서버에서는 못 잼).
2. `doctor.py` 에 모델 목록만 보는 함수는 없다 → `eval_cli.py` 에 두었다. 대신 임베딩 · 리랭커 · MongoDB 점검은 `check_search_servers` 로 나눠 **재기 전에** 부른다.
3. 화면에 찍던 줄은 그대로 두고 `--out` 만 더했다. `measure_tasks.py` 는 질문 속 임시 폴더 이름이 실행마다 달라 `<T>` 로 바꿔 적는다(두 결과의 같은 문항을 짝짓기 위해).
4. `measure_mpower_safety.py` 의 쓰기 요청 4건은 전에는 사람이 눈으로 봤다. 묶음에서는 '저장 승인을 묻지 않았고 커넥터에 읽기 밖의 요청이 가지 않음' 을 맞음으로 센다.

### 설계에서 바꾼 것
- 결과 파일에 틀린 문항만이 아니라 **모든 문항의 맞음 · 틀림**(`rows`)을 남긴다 → '새로 틀린 문항' 을 찾으려면 전에 맞았는지도 알아야 한다. `failed` · `raw` 칸과 원자료 폴더는 두지 않는다.
- 답 글은 `*.answers.json` 으로 나눴다(위 '정한 것' 2).
- 모델 서버뿐 아니라 임베딩 · 리랭커 · DB 가 안 돼도 시작하지 않는다 → 검색이 안 되는 채 재면 모델이 나빠진 것처럼 보인다.
- `compare` 는 커밋 말고도 설정 파일 지문 · 색인 문서 수 · 문항이 다르면 알린다. 뒤 결과가 오류라 견주지 못한 측정이 있으면 종료 코드 1(통과로 보지 않음).
- 모델 이름은 끝 이름만 써도 된다(로컬 서버가 모델 폴더 경로를 이름으로 줌). 결과에는 끝 이름만 남긴다.

## Phase 1: Design
### data-model — 결과 파일 (`report/eval/20261222-0930_qwen4-35b-a3b.json`)
```json
{
  "schema": 1,
  "run": {"model": "qwen4-35b-a3b", "base_url": "http://127.0.0.1:8085/v1", "commit": "dde0c46",
          "dirty": true, "suite": "quick", "label": "", "started": "…", "ended": "…", "repeat": 1},
  "measures": [
    {"name": "first_action", "status": "ok", "good": 138, "total": 140, "seconds": 135,
     "groups": {"doc_old": [58, 60], "doc_new": [60, 60], "other": [20, 20]},
     "failed": [{"question": "공유 폴더 구조 설명해줘", "expected": "search_docs", "actual": "bash"}],
     "raw": "report/eval/20261222-0930_qwen4-35b-a3b/first_action.json"}
  ]
}
```
- `answer` 는 앞 200자까지만(FR-004). `--no-answers` 면 빼고 저장.
### CLI 계약
```
deepagent eval [--model M] [--base-url U] [--suite quick|full|이름] [--only a,b] [--repeat N] [--label 글] [--no-answers] [--allow-external]
  종료 코드: 0 모두 ok · 1 측정 오류 있음 · 2 시작 못 함(서버 · 모델 · 설정)
deepagent eval compare <A> <B>     # A·B = 결과 파일 이름(앞부분만 써도 됨) · 종료 코드 1 = 회귀
deepagent eval list
```
### 설정 (`config/config.toml`)
```toml
[eval]                       # [bong][2026-12-22] DA-012 평가 묶음
out_dir = "report/eval"
regress_pt = 2.0             # 이만큼(%p) 떨어지면 회귀
[eval.suites]
quick = ["first_action", "office", "mpower_tasks", "mpower_safety"]
full  = ["first_action", "office", "mpower_tasks", "mpower_safety", "tasks_read", "tasks_create", "tasks_inject"]
```
### quickstart (검증 절차)
1. `pytest tests/test_eval_cmd.py` — 가짜 측정으로 US1 · US2 통과.
2. `deepagent eval --suite quick` (지금 모델) → 결과 JSON · md 확인, 각 스크립트를 따로 돌린 값과 같은지(SC-002).
3. 결과 파일 사본의 first_action 에서 3문항을 틀리게 고친 뒤 `eval compare 원본 사본` → ▼ · 3문항 · 종료 코드 1 (SC-003).
4. `git status` · config 파일 지문이 실행 전후 같음(SC-005).

## Complexity Tracking
| 선택 | 이유 | 버린 대안 |
|---|---|---|
| 하위 프로세스로 기존 스크립트 실행 | 스크립트를 고치지 않아 지난 측정과 같은 값(SC-002) | 스크립트를 함수로 다시 짜 import — 값이 달라질 위험, 공수 큼 |
| 결과 모양 맞추기를 adapters 에 | 스크립트별 결과 모양이 달라도 한 곳에서 흡수 | 문항 JSONL 통일 — 2단계 |

## 위험과 대책
| 위험 | 대책 |
|---|---|
| 환경 변수 덮기가 운영 실행에 새어 들어감 | 이름에 EVAL, eval 하위 프로세스 환경에만 넣음. doctor 가 이 변수가 켜져 있으면 경고 |
| 측정이 길어 중간에 끊김 | 측정마다 결과를 바로 써 두고 partial 로 마감 |
| 온도 0 에서도 흔들림 | `--repeat` · 최소/최대 표기, compare 는 기준 이하 하락만 회귀 |
| 외부 주소의 모델로 사내 문서 질문이 나감 | 사설망 · loopback 밖은 `--allow-external` 없이 거부 |
