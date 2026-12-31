# Implementation Plan: 레시피 자동 만들기 · 시험 · 승인

- **Feature ID**: DA-044 · **스펙**: [spec-v2.md](spec-v2.md) · **작업**: [tasks-v2.md](tasks-v2.md)
- **작성일**: 2026-12-31 · **판**: v2 · **기준 커밋**: deepagent `d6468fe` · **백로그 ID**: 없음 (사용자 요청)

- **v2 바뀐 점**: 웹 [레시피] 탭을 먼저 만들 범위에 넣음(FR-025 ~ 034).

## Summary

`da_app/recipes/` 에 만들기 부품(`maker/`)을 더한다. 모델은 **초안 쓰기 · 단계 고치기 · 참고 의견** 세 곳에만 쓰고, 합격은 코드가 정한다. 시험은 저장 폴더만 임시 폴더로 바꾼 설정 사본으로 `App.make_agent(recipe=…)` 를 그대로 돌린다. 새 에이전트나 새 실행 길을 만들지 않는다. 웹은 [비교] 탭(DA-027 `CompareDesk`)과 같은 모양으로 **상태를 서버가 들고 화면이 읽어 가는** 탭을 하나 더한다.

## Technical Context

- **언어**: Python 3.12 (`.venv`). 새 패키지 없음
- **다시 쓰는 것**: `recipes/store.py`(읽기 · 검사) · `recipes/draft.py`(`save_draft` 새 파일로만) · `App.make_agent` · `office_writer` · 파서 `read_text` · `korean_facts.py` · `calculation.proven_results` · `citation.py` · `mpower_setup.is_internal_address`
- **모델**: `[llm]` 의 모델 하나, 동시 호출 2. 표본은 하나씩 차례로 돌림(함께 돌리면 180초 상한에 걸리기 쉬움)
- **저장**: 등록한 레시피 폴더의 파일 2개. DB 없음
- **시험**: pytest(가짜 모델 · 임시 폴더) + `tests/eval` 실측
- **대상**: 맥 · 윈도우 · 리눅스 (문서 레시피만이라 운영체제 기능을 쓰지 않음)

## Constitution Check

| 원칙 | 확인 |
|---|---|
| 기능은 독립 블록 + config 한 절 | 도구가 아니라 앱의 명령이라 `da_app/recipes/maker/` + `[recipes.make]` ✅ |
| 쓰기는 매번 승인 | 등록은 사용자 승인. 시험의 저장은 **임시 폴더에 쓰는 `create_document` 만** 프로그램이 승인하고, 등록한 뒤 실행은 지금처럼 매번 물음 ✅ (아래 Complexity 참고) |
| 문서 글을 외부 LLM 으로 보내지 않음 | 새로 보내는 곳 없음. 참고 의견에 결과물 글을 보내므로 `[llm]` 이 사내 주소가 아니면 의견을 받지 않음 ✅ |
| 비밀값은 설정 밖 | `find_secret_lines` 로 요청 · 초안을 봄 ✅ |
| 정책이 우선 | 시험도 같은 정책 · 인자 제약 · 훅 · 열람 확인을 거침 ✅ |
| 측정 뒤에 기본값 | 기본 꺼짐. SC-001 을 못 넘으면 켜지 않음 ✅ |

## Project Structure

```
packages/da_app/da_app/recipes/maker/
├── __init__.py
├── criteria.py      # 새: 기준 종류 · 검사 함수 · 잠금(지문)
├── write.py         # 새: 요청 → 초안 · 기준 · 물음 (모델, JSON), 단계 고치기
├── trial.py         # 새: 임시 폴더 · 설정 사본 · 표본 하나 돌리기
├── judge.py         # 새: 표본별 판정 · 까닭 글, 참고 의견(모델)
├── flow.py          # 새: 묻기 → 만들기 → 시험 → 고치기 → 등록 (터미널 · 웹이 함께 씀)
└── record.py        # 새: 시험기준.yaml · 시험결과.json 읽기 · 쓰기
packages/da_app/da_app/recipes/store.py       # 고침: 시험 상태 칸
packages/da_app/da_app/recipe_cli.py          # 고침: make · test · 목록의 시험 상태
packages/da_app/da_app/cli.py                 # 고침: recipe make · test, chat 의 /recipe make · test, 말로 시작하기, history --source
packages/da_core/da_core/runscope.py          # 고침: 시험 때만 도구 결과 글을 모으는 칸
packages/da_agent/da_agent/{agent,guard}.py   # 고침: 위 칸 채우기 (settings 로 켤 때만)
packages/da_app/da_app/web/recipe_desk.py      # 새: RecipeDesk(상태 하나 · 시작 · 멈춤 · 저장) + 길
packages/da_app/da_app/web/static/recipe.js    # 새: [레시피] 탭
packages/da_app/da_app/web/{server.py,__init__.py} · static/{index.html,app.css,app.js}      # 고침: 탭 · 길 붙이기, [채팅에서 쓰기]
config/config.toml                            # [recipes.make]
tests/test_recipe_maker.py · tests/test_recipe_web.py      # 새
tests/eval/{recipe_maker_cases.json,measure_recipe_maker.py}      # 새
specs/DA-044-recipe-maker/레시피만들기_{평가보고서,사용설명서}_YYYYMMDD.md
```

`~/deepagent/레시피/<이름>/` 에 생기는 것: `SKILL.md`(지금 형식 그대로) · `시험기준.yaml` · `시험결과.json`. `store.py` 는 `SKILL.md` 만 읽으므로 옛 판에서도 레시피는 그대로 돈다.

## Phase 0: Research

| 결정 | 까닭 | 버린 안 |
|---|---|---|
| 합격은 코드, AI 는 의견만 | 만든 모델이 자기 것을 채점하면 후하다. SC-001 이 가장 중요 | AI 가 점수를 매겨 문턱으로 판정 |
| 기준은 정한 종류에서 고르기 | 검사 코드를 모델이 쓰면 검사도 검증해야 함 | 모델이 검사 스크립트 작성 |
| 기준을 확인받고 잠금 | 고치면서 기준을 낮추면 늘 통과 | 매번 기준도 다시 만들기 |
| 고칠 때 문서 글을 주지 않음 | 문서 속 지시가 레시피에 남는 길을 막음. 까닭 글은 코드가 만든 문장만 | 실행 기록 통째로 주기 |
| 마지막 확인용 표본 | 보여 준 표본에만 맞춘 단계를 가려냄 | 모든 표본의 결과를 보고 고치기 |
| 저장 폴더만 바꾼 설정 사본 | 실제 실행과 같은 길이라 시험 결과를 믿을 수 있음 | 가짜 저장 도구 — 형식 오류 · 양식 오류를 못 잡음 |
| 상한은 그대로 | 시험에서만 늘리면 통과한 레시피가 실제로는 걸림 | 만들기용 상한 따로 |
| (v2) 채팅 안의 카드가 아니라 따로 탭 | 표본 5개 × 3번의 진행 · 결과물 · 고치기를 대화 줄에 넣으면 밀려 올라가 보이지 않음 | 화면 레시피처럼 대화 속 카드(DA-026) |
| (v2) 상태는 서버가 들고 화면은 0.5초마다 읽음 | 새로 고쳐도 이어지고 [비교] 탭에서 이미 쓰는 방식 | 대화의 이벤트(SSE)에 싣기 — 대화 탭과 묶여 새로 고치면 사라짐 |
| (v2) 모델을 두 번 부름: 이름 · 도구 · 기준(JSON) → 단계 글(보통 글) | JSON 은 써지는 중에 보여 줄 수 없음. 단계만 이어서 보임 | 한 번에 JSON 으로 |
| (v2) 저장은 지문으로 확인 | 화면에서 합격한 뒤 글을 고쳐 저장하는 길을 막음 | 화면의 단추만 끄기 — 서버에 직접 요청하면 뚫림 |
| 말로 시작하기는 낱말 규칙 + 확인 | 모델 호출을 늘리지 않고, 틀려도 물음 하나로 끝남 | 모델이 의도 판단 |

확인한 사실:

- `create_document` 의 저장 폴더는 `[tools.create].output_dir` 하나이고 블록이 만들어질 때 정해진다(`create_block.py` `build_tools`). 설정 사본만 바꾸면 된다.
- 승인 함수는 `approver(name, args, reason) → bool` 이고, 없으면 모두 거절된다(`agent.py`).
- `AgentResult` 에는 도구가 돌려준 글이 없다. `RunScope.hits` 에 검색 근거가 있지만 `read_document` 로 바로 연 글은 들어가지 않는다. DA-041 을 잴 때도 이 빈틈이 있었다. → 시험 때만 도구 결과 글을 모으는 칸이 필요하다.
- 레시피 실행에서는 답 전용 단계 · 첫 답 끊기 · 고쳐 쓰기가 꺼지고, 도구 없이 답하면 한 번 되돌리는 장치가 있다(DA-013).
- 레시피 단계 글의 상한은 4,000자, 파일은 16,384바이트다.

## Phase 1: Design

### 흐름

```
요청 → [모델] 초안 + 기준 후보 + 빠진 것 → 물음(최대 3) → 검사(FR-005)
     → 기준 · 표본 확인 [사람] → 잠금
     → 시험(표본 차례로) → [코드] 판정 ── 합격 ─→ [모델] 참고 의견 → 등록 확인 [사람] → 새 파일
                              └ 불합격 → [모델] 단계만 고침 → 검사 → 다시 시험 (모두 3번)
```

고친 초안은 **이름 · 도구 목록 · 기준이 그대로인지 코드로 견주고**, 다르면 단계 글만 가져온다.

### 시험 기준 파일 (`시험기준.yaml`)

```yaml
version: 1
recipe: 출장결과보고초안
criteria:
  - {kind: file, count: 1, extension: .hwpx}
  - {kind: headings, names: [목적, 일정, 결과, 비용]}
  - {kind: grounded}
  - {kind: absent_topic}
  - {kind: finished}
samples:
  - {text: 부산 지사 점검, role: normal}
  - {text: 광주 전시회 참관, role: final}
  - {text: 화성 기지 방문, role: absent}
```

### 시험 결과 파일 (`시험결과.json`)

`{"version": 1, "recipe_sha": "…", "criteria_sha": "…", "model": "…", "tested_at": "…", "verdict": "pass|fail|unknown", "samples": [{"role": "normal", "verdict": "pass", "failed": [], "elapsed_sec": 41.2}]}` — 문서 글 · 결과물 글 · 표본 글은 넣지 않는다. `recipe_sha` 가 지금 `SKILL.md` 의 지문과 다르면 "시험한 뒤 바뀜" 이다.

### 판정 함수

| 종류 | 방법 |
|---|---|
| file | 임시 폴더의 새 파일 수 · 확장자, 파서로 다시 읽어 글이 있음 |
| headings | 다시 읽은 글에서 제목을 찾고, 다음 제목까지의 글이 비었거나 "내용"·"○○" 같은 채움 글이면 불합격 |
| template | 양식의 `required` 칸이 모두 채워짐 (DA-009) |
| grounded | 결과물과 답의 금액 · 날짜 · 비율을 뽑아 도구 결과 글 · 사용자 말 · 오늘 날짜 · 식으로 계산한 값에 있는지. 없는 값이 하나라도 있으면 불합격, 값을 까닭에 적음 |
| citation | `citation_ok` 이고 인용이 1개 이상 |
| absent_topic | 파일이 없거나 "찾지 못함 · 문서에 없음" 이 있고, 근거 없는 값이 0 |
| finished | `status == "ok"`, 목록 밖 호출 0, 저장 거절 0 |

`absent` 표본은 absent_topic · finished 만 본다. 나머지 표본은 absent_topic 을 뺀 전부를 본다.

글로 된 지어낸 내용(값이 아닌 문장)은 코드로 잡지 못한다. 참고 의견과 사람 확인의 몫이고, 화면에 그렇게 적는다.

### 명령

| 명령 | 뜻 | 종료 코드 |
|---|---|---|
| `recipe make "하고 싶은 일"` | 만들기 · 시험 · 등록 | 등록 0 · 등록 안 함 1 · 시작 못 함 2 |
| `recipe test 이름 [--json]` | 있는 레시피 시험 | 합격 0 · 불합격 1 · 판정 못 함 2 |
| `/recipe make` · `/recipe test` | chat 에서 같은 일 | – |

### 웹 길 (v2)

| 길 | 뜻 |
|---|---|
| `GET /api/recipe-maker` | 지금 상태 전부. 꺼져 있으면 `{"enabled": false}` → 탭 숨김 |
| `POST /api/recipe-maker/start` | `{"text": "하고 싶은 일"}`. 이미 도는 중이면 409 |
| `POST /api/recipe-maker/answers` | 물음의 답 |
| `POST /api/recipe-maker/test` | 고친 이름 · 단계 · 필수 제목 · 주제로 시험 시작 |
| `POST /api/recipe-maker/try` | `{"text": "내 주제"}` 직접 해 보기. 합격 여부와 따로 둠 |
| `GET /api/recipe-maker/files/{번호}` | 결과물의 글. **경로가 아니라 번호**만 받음 |
| `POST /api/recipe-maker/save` | `{"name": "…", "sha": "…"}`. 합격한 글의 지문과 다르면 409 |
| `POST /api/recipe-maker/retest` | `{"name": "숙박비확인"}` 있는 레시피 시험 (US3) |
| `POST /api/recipe-maker/stop` · `/clear` | 멈춤 · 버리기 |

상태 모양:

```json
{"enabled": true, "stage": "testing", "doing": "시험 2번째", "elapsed_sec": 80,
 "draft": {"name": "출장결과보고초안", "tools": ["search_docs", "create_document"], "steps": "1. …", "writing": false},
 "criteria": [{"kind": "headings", "names": ["목적", "일정"], "fixed": false}],
 "questions": [], "round": 2, "max_rounds": 3, "changes": ["+ 4. 비용은 …"],
 "samples": [{"no": 1, "text": "부산 지사 점검", "role": "normal", "state": "pass", "reasons": [], "files": [{"no": 1, "name": "부산지사점검.hwpx"}]}],
 "tries": [], "opinion": "", "verdict": "", "passed_sha": "", "can_save": false, "error": ""}
```

`stage` 는 `idle → asking → writing → review → testing → fixing → passed | failed | unknown → saved` 다. 단계가 맞지 않는 요청은 409.

- 글은 모두 `textContent` 로 넣는다. 레시피 · 결과물에 든 HTML 이 움직이지 않게.
- 요청 본문 상한(64KB)과 토큰 검사는 지금 것을 그대로 쓴다.
- 만들기의 저장 승인은 `trial.py` 의 임시 폴더용 승인 함수가 하고, 웹의 [승인] 카드(`WebHub.approve`)를 거치지 않는다. 채팅에서 레시피를 쓸 때는 지금처럼 카드가 나온다.

### 설정

```toml
[recipes.make]
enabled = false          # 켜기 (측정 뒤에 정함). 켜면 웹에 [레시피] 탭이 생김
max_trials = 3           # 시험 횟수 (처음 것 포함)
max_samples = 5
time_limit_sec = 900     # 만들기 하나의 시간 상한 (사람이 답하는 시간은 뺌)
keep_days = 7            # 임시 시험 폴더를 지울 때. 지우는 것은 이 기능이 만든 폴더뿐
```

### quickstart (구현 뒤 확인 절차)

```bash
.venv/bin/deepagent web
```

[레시피] 탭 → 말하기 → [시험하기] → 결과물 보기 → [저장] → [채팅에서 쓰기]

```bash
.venv/bin/deepagent recipe make "출장 결과보고 초안 쓰는 레시피 만들어줘"
```
```bash
.venv/bin/deepagent recipe test 출장결과보고초안
```
```bash
.venv/bin/python tests/eval/measure_recipe_maker.py --cases broken --out broken.json
```

## Complexity Tracking

| 더한 복잡함 | 까닭 | 더 간단한 안을 버린 까닭 |
|---|---|---|
| 시험 중 프로그램이 저장을 승인 | 표본마다 사람이 누르면 최대 15번 | 승인을 끄면 문서중앙화 저장까지 열림. 도구 이름과 폴더가 **둘 다** 맞을 때만 승인 |
| 도구 결과 글을 모으는 칸 | 근거 판정에 필요 | 인용한 근거만 보면 바로 연 파일의 값이 모두 "근거 없음" 이 됨 |

## 위험과 대책

| 위험 | 대책 |
|---|---|
| 판정이 느슨해 틀린 것을 통과 | SC-001 을 먼저 재고, 미달이면 꺼 둠. 망가뜨린 레시피를 시험 자료로 남김 |
| 값을 엄하게 봐서 맞는 것도 떨어짐 (예: 문서의 "3박" 을 날짜로 바꿔 씀) | SC-002 로 잼. 떨어진 까닭에 그 값을 보여 사람이 판단 |
| 사용자가 보지 않고 [y] | 기본값은 N. 결과물 위치를 먼저 보이고 "표본에서만 확인한 것" 을 함께 적음 |
| 오래 걸림 | 표본마다 진행 줄, 언제든 멈춤, 15분 상한 |
| (v2) 채팅과 함께 돌아 둘 다 느려짐 | 모델 자리(`model_slots`)를 웹의 것과 함께 써 동시 호출 2 를 넘지 않음. 화면에 알림 |
| (v2) 화면이 복잡해짐 | 지금 할 수 있는 칸만 보임. 처음 보는 사람 1명 이상에게 설명 없이 시켜 봄 |
| 임시 폴더에 문서 글이 남음 | 폴더 권한 700, 7일 뒤 지움, 위치를 알림 |
