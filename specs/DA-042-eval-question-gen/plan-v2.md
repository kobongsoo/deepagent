# Implementation Plan: 사내 문서로 평가 문항 자동 만들기

- **Feature ID**: DA-042 · **스펙**: [spec.md](spec.md) · **작업**: [tasks.md](tasks.md)
- **작성일**: 2026-12-31 · **판**: v2 · **기준 커밋**: deepagent `3445315` · **백로그 ID**: DP-037
- **v2 바뀐 점**: PoC 세트를 따로 정한 보관 폴더에 고객별로 보관(keep_dir · keep.json · --keep · --list-kept, FR-010~012). 스펙: [spec-v2.md](spec-v2.md) · 작업: [tasks-v2.md](tasks-v2.md)

## Summary

`deepagent eval` 에 `gen` action 을 더한다. 생성기는 `packages/da_app/da_app/eval/gen/` 에 두고, ① 문서 읽기(기존 파서) → ② 사실 뽑기(사내 모델, JSON) → ③ 정답 원문 대조(한국어 정규화, 결정적) → ④ 개정 · 방해 문서 만들기(docx, python-docx) → ⑤ 정답 불변 재검사 → ⑥ 답 없음 문항 → ⑦ 측정 형식으로 저장 순서로 돈다. 모델은 ②와 ④의 문장 만들기에만 쓰고, 정답을 정하는 판단은 프로그램이 한다.

## Technical Context

- **언어**: Python 3.12
- **의존성**: 기존 파서(`packages/da_index` · `struct_docparse`), python-docx 1.2.0(.venv 에 있음), 생성 모델 `make_chat_model`(`packages/da_agent/da_agent/agent.py`)
- **재사용**: 금액 · 날짜 정규화(`packages/da_agent/da_agent/korean_facts.py` · `citation.py`), 칸 추출(DA-031 `packages/da_tool_extract`), 측정 실행(`packages/da_app/da_app/eval/runner.py` · `suites.py`)
- **출력**: `<out>/questions.jsonl`, `<out>/docs/원본|생성/`, `<out>/report.md`, `<out>/measure.toml`(측정 정의)
- **테스트**: pytest(가짜 LLM 서버 `tests/` 관례) + 실측(로컬 모델)
- **성능 목표**: 문서 10건 · 30문항 15분 이내
- **제약**: 원본 읽기만. 사내 모델만. 생성 문서는 색인 대상 밖.

## Constitution Check

| 원칙 | 이 설계 |
|---|---|
| 독립 블록 + config 한 절 | 평가 기능이라 `da_app/eval/gen/` 하위 모듈, 설정은 `[eval.gen]` 한 절 ✅ |
| 비밀값 | 없음(모델 키는 기존 `[llm]` · env:) ✅ |
| 쓰기 승인 · 읽기 전용 | 에이전트 도구가 아니라 사람이 직접 부르는 명령. 출력 폴더에만 쓰고, 출력 폴더가 입력 · 색인 폴더면 거부 ✅ |
| 문서 글 외부 LLM 금지 | `[llm] base_url` 이 사내 주소(사설 대역 · localhost · `[eval.gen] allowed_hosts`)가 아니면 시작 거부 ✅ |
| tests/eval · report | 지어낸 문서 세트로 SC-001~006 실측 → `specs/DA-042-eval-question-gen/평가문항생성_평가보고서_YYYYMMDD.md` ✅ |
| 주석 `[bong][날짜]` | `[bong][2026-12-31] DA-042` ✅ |

## Project Structure

```
packages/da_app/da_app/
├── cli.py                     # 고침: eval action 에 "gen", --docs · --n · --out · --unanswerable · --revisions · --distractors · --seed · --format
├── eval_cli.py                # 고침: action == "gen" → eval.gen.run_gen()
└── eval/gen/
    ├── __init__.py
    ├── facts.py               # 새로: 문서 → 문단 목록 → 사실 후보(JSON 스키마) → 원문 대조
    ├── questions.py           # 새로: 사실 → 질문 · 정답 · accept 목록, 중복 제거, 개인정보 거름
    ├── variants.py            # 새로: 개정판 · 방해 문서 docx 만들기 (python-docx)
    ├── verify.py              # 새로: 정답 하나로 정해지는지 · 답 없음 확인 (결정적)
    ├── store.py               # 새로: questions.jsonl · measure.toml · report.md 쓰기
    ├── keep.py                # 새로(v2): 보관 폴더 확인(저장소 밖) · 세트 복사 · keep.json · 목록 · 기한 지남 표시
    └── run.py                 # 새로: run_gen(config, args) — 사내 주소 확인 · 출력 폴더 확인 · 순서 실행
tests/eval/
├── measure_generated.py       # 새로: questions.jsonl 을 읽어 묻고 정답 · 인용 대조 (common 어댑터 형식, DA-040 calls 포함)
└── gen_samples/               # 새로: 지어낸 docx · txt 10건 (make_gen_samples.py 로 만듦)
    └── make_gen_samples.py
tests/
└── test_eval_gen.py           # 새로: 원문 대조 · 개정/방해 불변 · 답 없음 · seed 재현 · 외부 주소 거부
config/config.toml             # [eval.gen] unanswerable=0.2 · revision_ratio=0.2 · distractor_ratio=0.2 · max_retry=3 · allowed_hosts=[] · keep_dir="~/deepagent/평가세트" · keep_days=365
```

## Phase 0: Research

| 결정 | 근거 | 버린 대안 |
|---|---|---|
| 정답은 원문에서 뽑은 값으로 먼저 고정, 문서는 그 뒤 만듦 | WinSyn 의 "정답 먼저" — 생성 문서가 정답을 흔들지 않게 검사 가능 | 모델이 문서를 읽고 질문 · 답을 함께 만들기 — 정답이 원문과 어긋나도 못 거름 |
| 원문 대조 · 불변 검사는 프로그램(정규화 문자열 대조) | DA-022 와 같은 결정적 검사라 흔들리지 않음 | LLM 채점(VERIFIED/AMBIGUOUS) — WinSyn 저자도 같은 모델 채점을 한계로 인정 |
| 개정판 = 원본 복사 후 값 · 시행일 · 판 표기만 바꿈 | 다른 문장은 그대로라 "최신본 판단" 만 시험 | 모델이 개정판 전문 새로 쓰기 — 다른 사실까지 바뀜 |
| 방해 문서 = 짧은 새 문서(검토 메모 · 초안) | 확정이 아닌 다른 값으로 헷갈림만 더함 | 원본 속에 방해 문장 끼우기 — 원본 정답 위치가 바뀜 |
| 사실 뽑기는 DA-031 `extract_fields` 재사용 여부를 T002 에서 정함 | 칸 스키마 · 근거 위치가 이미 있음 | 처음부터 새로 |
| 생성 문서 형식 docx(1단계) | python-docx 이미 설치, 측정 파서가 읽음 | hwpx — DA-009 템플릿 조건이 있어 2단계 |

## Phase 1: Design

### questions.jsonl 한 줄

```json
{"id": "q007", "kind": "revision", "question": "용역 계약의 현재 계약금액은 얼마인가?",
 "answer": "110,000,000원", "accept": ["110,000,000원", "1억 1천만 원", "110000000"],
 "evidence": [{"doc": "생성/계약서_개정2.docx", "loc": "p12"}],
 "based_on": "q003", "note": "개정판(2026-06-01 시행)이 원본(2026-01-01)보다 늦음"}
```

### 측정 정의 measure.toml (eval 이 읽음)

```toml
name = "gen_고객A"
script = "measure_generated.py"
args = ["--set", "<out>"]
adapter = "common"
counts_citation = true
```

### keep.json (v2)

```json
{"customer": "고객A", "consent_date": "2027-01-05", "owner": "담당자 이름", "keep_until": "2028-01-05",
 "set": "2027-01-06-s7", "docs_fingerprint": "sha256:…", "questions": 30, "model": "…", "made_at": "…"}
```

### 명령 계약

```
deepagent eval gen --docs <폴더> --n 30 --out <폴더> [--unanswerable 0.2] [--revisions 6] [--distractors 6] [--seed 7] [--format docx]
                   [--keep --customer <코드> --consent <YYYY-MM-DD> [--owner <이름>]]     # v2: 보관
deepagent eval gen --list-kept                                                           # v2: 보관 세트 목록 · 기한 지남
종료 코드: 0 = 다 만듦, 1 = 일부만(모자란 수 출력), 2 = 시작 거부(외부 모델 · 출력 폴더 문제 · 문서 없음)
```

### quickstart

```bash
.venv/bin/python tests/eval/gen_samples/make_gen_samples.py          # 지어낸 문서 10건
deepagent eval gen --docs tests/eval/gen_samples/docs --n 30 --out /tmp/gen_a --seed 7
cat /tmp/gen_a/report.md
# config.local.toml : [eval.suites] gen_a = ["/tmp/gen_a/measure.toml"]
deepagent eval --suite gen_a
```

## Complexity Tracking

| 늘어나는 것 | 왜 | 단순한 안을 버린 까닭 |
|---|---|---|
| 생성기 모듈 6개 | 뽑기 · 만들기 · 검사를 나눠야 결정적 검사를 따로 시험 가능 | 한 파일 — 검사 로직만 시험하기 어려움 |
| 새 측정 스크립트 | 생성 세트는 문항 · 문서 폴더가 바깥에 있음 | 기존 measure_tasks — 문항이 코드 안에 고정 |

## 위험과 대책

| 위험 | 대책 |
|---|---|
| 로컬 모델의 사실 뽑기 품질이 낮음 | 원문 대조로 거르고 버린 수를 보고. SC-001 미달이면 DA-031 칸 스키마로 좁힘 |
| 개정판이 실제 문서 서식을 망가뜨림 | python-docx 로 run 단위 값만 바꾸고 서식 유지, 표 안 값도 처리. 못 바꾸면 그 문항 버림 |
| 고객 문서가 저장소에 섞임 | 출력 · 보관 폴더가 저장소 안이면 거부(v2: keep_dir 은 저장소 밖만), SC-007 로 확인 |
| 보관 세트가 기한 없이 쌓임 | keep.json 기한 · `--list-kept` 의 기한 지남 표시, 지우기는 사람이 |
| 정답 표기 흔들림(만 원 · 원) | accept 목록을 정규화 규칙으로 자동 생성 |
