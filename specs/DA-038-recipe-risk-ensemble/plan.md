# Implementation Plan: 레시피 동작 위험도 앙상블 판정 (단어 규칙 + 모델, 모르면 멈춤)

- **Feature ID**: DA-038 · **스펙**: [spec.md](spec.md) · **작업**: [tasks.md](tasks.md)
- **작성일**: 2026-12-30 · **상태**: Draft
- **기준 커밋**: deepagent `f40d72e` (2026-12-30 확인)
- **백로그 ID**: DP-033

## Summary

프로그램 레시피가 이름 없는 단추를 캡처로 찾을 때(`ModelEyes.find` → `AppRecipeRunner._click_seen`), 모델의 `risky` 답 옆에 **단어 규칙 판정**을 하나 더 둔다. 규칙은 모델이 읽은 단추 글자(확인 물음에 새로 더할 `label` 칸) · 생김새(`shape` 칸, 지금은 버림) · 찾은 점에 겹친 화면 요소의 접근성 이름을 본다. 최종 판정은 `max(규칙, 모델)`, 순서는 위험 > 모름 > 안전. 위험 · 모름이면 지금처럼 멈추되, 까닭(규칙 낱말 · 모델 · 모름)을 알리고 실행 기록에 남긴다. "모르면 멈춤"(`eyes.py` 133행)은 **이미 있으므로 바꾸지 않고 회귀 시험으로 고정**한다. 낱말 목록은 지금의 `blocked.py` 를 바탕으로 하고, `[app_recipe].risky_words` · `[web_form].risky_words` 로 **더하기만** 할 수 있다. 화면 레시피(DA-026)는 모델 판정이 없으므로 이름 검사에 더한 낱말과 걸린 낱말 기록만 붙인다. 모델 부르는 횟수는 늘지 않는다.

바탕이 되는 생각은 셋이다. (1) 여러 분석기 가운데 가장 높은 위험도를 쓴다. (2) 모르는 답은 안전으로 내리지 않고 모름으로 올린다. (3) 판정(분류)과 막기(멈춤 · 사람 확인)를 나눈다 — 여기서는 `risk.py` 가 판정만 하고, 멈춤은 지금처럼 `runner.py` 가 한다.

## Technical Context

- **언어 · 버전**: Python 3.12 (저장소 기존 버전)
- **의존성**: 새 외부 패키지 없음. `re` · `unicodedata`(표준)
- **고칠 곳**: `packages/da_app_recipe`(규칙 함수 · eyes · runner · 기록 칸), `packages/da_web_form`(이름 검사에 더한 낱말 · 걸린 낱말), `packages/da_app`(설정 읽기 · 넘기기), `packages/da_adapters/recorder.py`(기록 칸), `config/config.toml`(두 절에 키 하나씩)
- **테스트**: pytest. 새 파일 `tests/test_recipe_risk.py`. 기존 `tests/test_app_recipe.py` · `tests/test_web_form.py` 는 고치지 않고 회귀로 돌림. 평가는 `tests/eval/measure_app_recipe.py`(icons) · `tests/eval/measure_web_form.py`(stops) 와 지어낸 화면 `tests/eval_fixtures/app_recipe/FakeApps.swift` · `tests/eval_fixtures/web_form/site.py`
- **대상 환경**: 프로그램 레시피는 맥(지금 1단계와 같음), 화면 레시피는 맥 · 윈도우
- **성능 목표**: 규칙 판정은 글 몇 개를 견주는 일이라 1ms 이하. 모델 호출 수 · 캡처 수 변화 0(SC-007)
- **제약**: DA-029 FR-012(막을 이름은 설정으로 줄일 수 없음) · FR-014(모델은 맞는지 · 어디인지만 답함) · FR-016(이름 없는 단추는 사람 확인을 거쳐야 누름) · FR-017(캡처 · 화면 글은 기록에 남기지 않음)을 깨지 않는다

## Constitution Check

| 원칙 (CLAUDE.md · 저장소 관례) | 이 계획 | 판정 |
|---|---|---|
| 기능은 독립 블록 `packages/da_*` + config.toml 한 절 | 새 블록 없이 이미 있는 두 블록에 `risk.py` 하나씩. 설정은 이미 있는 `[app_recipe]` · `[web_form]` 절에 `risky_words` 키 하나씩. `da_web_form` 이 `da_app_recipe` 를 import 하지 않게 규칙 함수는 두 블록에 따로 둔다(지금 `blocked.py` 도 두 벌) | 맞음 (지금 구조 따름) |
| 비밀값은 config.local.toml · env: 에만 | 비밀값 없음 | 해당 없음 |
| 쓰기는 매번 승인, 읽기 전용 원칙 | 누르기를 **더 막는** 방향뿐. 보내기 · 저장 · 제출은 지금처럼 사람이 누름. 위험 · 모름에서 "그래도 누를까요?"를 새로 만들지 않음 | 맞음 |
| 문서 · 화면 글을 외부 LLM 으로 보내지 않는 기본값 | 모델 호출은 지금 있는 확인 물음 하나(`_check_model` 이 사내 · 이 컴퓨터 모델만 허락). 답 칸 하나만 늘고 보내는 그림은 같음 | 맞음 |
| 기록에 글 내용 기본 저장 안 함(DA-008 · DA-029 FR-017) | 기록은 판정 코드 · 근거 · **규칙 목록의 낱말**만. 모델이 읽은 단추 글 · 생김새는 `save_text` 여도 남기지 않음 | 맞음 |
| 관리자 정책으로 잠금(DA-014) | `[fixed]` 가 모든 키를 잠그므로 `policy.py` 는 고치지 않음 | 맞음 |
| tests/eval 측정 · report 평가 보고서 | DA-029 icons · DA-026 stops 에 문항을 더해 재고 `specs/DA-038-recipe-risk-ensemble/레시피위험판정_평가보고서_20261230.md` 에 적음 | 맞음 |
| 주석 `[bong][날짜]` | 새로 쓰거나 고친 줄의 주석은 `[bong][YYYY-MM-DD]` 형식 (예: `# [bong][2026-12-30] 규칙과 모델 가운데 높은 위험도`) | 맞음 |

## Project Structure

```text
packages/
├── da_app_recipe/da_app_recipe/
│   ├── risk.py               # 새 파일: RiskVerdict · rule_word(texts, extra, exact=True) · combine(rule, model) — 판정만, 멈추지 않음
│   ├── blocked.py            # 고침: is_blocked_name(name, extra_words=()) 로 더한 낱말 받기. 목록 자체는 그대로 (risk.py 가 이 목록을 씀)
│   ├── eyes.py               # 고침: CHECK_TEXT 에 label 칸, find 가 마지막 판정을 self.last_risk 에 둠, risky 읽기를 risk.model_level() 로
│   ├── runner.py             # 고침: _click_seen 에서 점 아래 요소 이름 규칙 + eyes 판정 합치기, 멈춘 까닭 글, run.risk 에 적기, _click · _double_click 에 extra_words
│   ├── recipe_file.py        # 고침: parse_app_recipe(…, extra_words=()) — 레시피를 읽을 때도 더한 낱말로 막음
│   ├── types.py              # 고침: AppRun.risk: list[dict] = []
│   └── __init__.py           # 고침: from .risk import *
├── da_web_form/da_web_form/
│   ├── risk.py               # 새 파일: 화면 레시피용 rule_word (da_app_recipe 에 기대지 않음)
│   ├── blocked.py            # 고침: 내장 목록에 전송 · 발송 · 송신 · 휴지통 · remove · 🗑 더함 (spec FR-008, 확인 질문 있음), extra_words 받기
│   ├── browser.py            # 고침: click 에서 걸린 낱말을 StepStopped 글과 run 에 넘김
│   ├── recipe_file.py        # 고침: 레시피 읽을 때 extra_words
│   └── types.py              # 고침: WebFormRun.risk: list[dict] = []
├── da_app/da_app/
│   ├── app_recipe_cli.py     # 고침: app_recipe_settings 에 risky_words 검사(FR-011), 러너 · 레시피 읽기에 넘김
│   └── web_form_cli.py       # 고침: web_form_settings 에 risky_words 검사, 넘김
└── da_adapters/da_adapters/
    └── recorder.py           # 고침: write_app_recipe 에 app_recipe.risk, write_web_form 에 web_form.risk (비면 칸 없음)
config/config.toml            # 고침: [app_recipe] · [web_form] 에 risky_words = [] 한 줄씩 (주석 [bong][날짜])
tests/
├── test_recipe_risk.py       # 새 파일: 규칙 · 합치기 · 모르면 멈춤 회귀 · runner 흐름 · 설정 · 기록
├── eval/measure_app_recipe.py            # 고침: RISKY_SHAPES 문항, 근거별 셈(규칙 · 모델 · 둘 다)
├── eval/measure_web_form.py              # 고침: 새 변형 3개를 stops 에 넣고 걸린 낱말 적기
├── eval_fixtures/app_recipe/FakeApps.swift   # 고침: 비품대장 아이콘 줄에 paperplane · xmark · '전송' 글자 · square.and.arrow.up
└── eval_fixtures/web_form/site.py        # 고침: VARIANTS 에 icon_title · icon_aria · icon_alt
specs/DA-038-recipe-risk-ensemble/레시피위험판정_평가보고서_20261230.md   # 새 파일 (구현 뒤)
```

## Phase 0 Research

| 결정 | 근거 | 대안과 버린 이유 |
|---|---|---|
| 규칙은 **캡처 길**에 새로 넣는다. 이름 길은 이미 있는 `is_blocked_name` 에 낱말만 더한다 | 이름 길은 `recipe_file.py` 151행 · `runner.py` 211 · 225행에서 이미 두 번 막는다. 빈 곳은 `eyes.find` 의 모델 판정 하나뿐 | 이름 길도 새 함수로 바꾸기 — 이미 측정 끝난 동작(DA-029 SC-002)을 흔듦 |
| 단추 글자는 확인 물음(`CHECK_TEXT`) 답에 `label` 칸을 더해 받는다 | 같은 물음 한 번에 받으므로 모델 호출이 늘지 않음(FR-010). `shape` 칸은 이미 오지만 버리고 있음 | 글자를 읽는 물음을 따로 — 호출 · 시간이 늘어남 / OCR 패키지 — 새 의존성, 맥 1단계에 과함 |
| 찾은 점에 겹친 **모든 kind** 요소의 이름도 규칙에 넣는다 | `_click_seen` 2) 는 button · field · choice · secret · row 만 봐서 멈추고, text · other 는 지나간다. 글 요소 "전송"이 단추 위에 얹힌 그림 단추가 있음 | 지금 2) 만 믿기 — text · other 에 적힌 위험 낱말을 놓침 |
| 생김새 글에는 "포함" 규칙만 | 모델의 생김새 글은 자유로운 말이라 "확인"처럼 짧은 이름과 똑같을 일이 드묾. "똑같은 이름" 규칙은 단추 글자 · 접근성 이름에만 | 생김새에도 모두 — 잘못 멈춤이 늘 수 있음(SC-004 로 확인) |
| 합치기는 위험 > 모름 > 안전 | `propagate_unknown`: 모름을 안전으로 내리지 않음. 지금 133행 동작과 같음 | 점수 평균 — 하나만 위험이라도 막아야 하는 곳에 맞지 않음 |
| 위험 · 모름이면 **멈춤**(사람에게 "그래도 누를까요?"를 묻지 않음) | DA-029 FR-012 "위험한 단추는 사람이 직접". 판정과 막기를 나누되 막기 정책은 지금 그대로 | 모름이면 경고를 붙여 사람 확인 — spec [NEEDS CLARIFICATION] 로 남김 |
| 판정은 `risk.py` 에, 멈춤은 `runner.py` 에 | 분석기 · ConfirmationPolicy 분리. `risk.py` 는 화면 · 모델을 모르는 순수 함수라 시험이 쉬움 | eyes.py 안에 섞기 — 화면 레시피에서 다시 쓸 수 없고 시험이 무거움 |
| `find` 의 돌려주는 값은 그대로, 판정은 `eyes.last_risk` 에 | `find` 를 부르는 곳(runner · measure_app_recipe.py)이 이미 `None` 을 믿음. 바꾸면 평가 스크립트가 함께 깨짐 | 새 돌려주는 모양(dataclass) — 부르는 곳 모두 고쳐야 함 |
| `risky_words` 는 더하기만 | DA-029 FR-012 · DA-026 FR-016 "설정이나 레시피로 줄일 수 없다" | 빼기도 허락 — 원칙 위반 |
| 화면 레시피 규칙 함수는 `da_web_form/risk.py` 에 따로 | 블록 독립. 지금 `blocked.py` 도 두 블록에 따로 있음 | 한 곳에 두고 import — 블록끼리 기대게 됨 |
| 기록에는 규칙 목록의 낱말만 | 낱말은 우리 목록의 글이라 화면 글이 아님. 모델이 읽은 글은 화면 글이라 남기지 않음(FR-017) | 모델 답 통째로 — 화면의 이름 · 내용이 기록에 섞임 |

## Phase 1 Design

### data-model

```text
RiskVerdict (da_app_recipe/risk.py)
  verdict: "safe" | "risky" | "unsure"
  by: list[str]          # 위험 · 모름을 낸 쪽 ["rule"] · ["model"] · ["rule", "model"], 안전이면 []
  word: str              # 걸린 규칙 낱말 ('전송'), 없으면 ''
  model: "safe" | "risky" | "unsure"     # 모델만의 판정

모델만의 판정 model_level(checked:dict)
  checked["risky"] is True  → risky
  checked["risky"] is False → safe
  그 밖(없음 · 글 · 숫자 · null · 빈 답) → unsure      # 지금 133행 'is not False' 와 같은 결과

규칙 rule_word(texts:list[str], extra:tuple[str, ...], exact:bool) -> str
  글마다 NFKC · 글자와 숫자만 · 소문자 (지금 is_blocked_name 과 같음)
  exact=True 면 BLOCKED_NAMES 와 똑같은지, 늘 BLOCKED_PARTS + SYMBOLS + extra 가 들었는지
  처음 걸린 낱말을 돌려줌 (목록의 낱말 그대로)

합치기 combine(rule_word, model) -> RiskVerdict
  rule_word != '' 또는 model == risky → risky
  model == unsure                     → unsure
  그 밖                                → safe

AppRun.risk / WebFormRun.risk 한 줄 (기록)
  {"step": 3, "verdict": "risky", "by": ["rule"], "word": "전송", "model": "safe"}
```

### 모델 답 계약 (`eyes.py` `CHECK_TEXT`)

```text
그림은 프로그램 화면의 일부를 크게 자른 것이다. 빨간 네모 안의 단추를 보라.
label: 단추에 적힌 글자를 그대로 적는다. 글자가 없으면 "".
same: 그 단추가 "%s" 이(가) 맞으면 true.
risky: 그 단추가 보내기 · 삭제 · 휴지통 · 결제 · 제출 · 저장처럼 되돌리기 어려운 일을 하는 모양이면 true.
답의 모양: {"label": "", "shape": "보이는 모양", "same": true, "risky": false}
```

`label` 이 없거나 글이 아니면 빈칸으로 본다(규칙은 다른 글만 봄). `MAX_TOKENS = 150` 은 그대로 둔다(답이 한 줄 늘 뿐).

### 판정 흐름 (캡처 단추 하나)

```text
runner._click_seen(description)
 1) image = _picture()
 2) place = eyes.find(image, size, description)
      그림마다: 찾기 물음 → 자리 → 확인 물음(label · shape · same · risky)
        model = model_level(checked)
        word  = rule_word([label], extra, exact=True) or rule_word([shape], extra, exact=False)
        eyes.last_risk = combine(word, model)
        last_risk.verdict != safe → None (더 찾지 않음)      # 지금 133행과 같은 자리
        same is True            → 자리
 3) place is None 이고 last_risk 가 위험 · 모름 → run.risk 에 적고
      StepStopped("위험해 보이는 단추라 누르지 않았습니다 (규칙: 전송)" | "(모델)" | "모델 답을 읽지 못해 누르지 않았습니다")
    place is None 이고 판정이 없음(못 찾음)        → 지금 글 "캡처에서 찾지 못했거나 확실하지 않습니다"
 4) 점에 겹친 모든 요소의 이름 → rule_word(names, extra, exact=True)
      걸리면 last_risk 를 risky(by rule) 로 올려 적고 멈춤      # 지금 2) '다른 단추나 칸' 검사보다 앞
 5) 지금 2) 검사 → 3) 사람 확인 → 4) 화면 그대로인지 → 누르기 (바뀌지 않음), run.risk 에 safe 적기
```

### 설정 계약 (`config/config.toml`)

```toml
[app_recipe]
# … (지금 키 그대로)
risky_words = []              # [bong][YYYY-MM-DD] 누르지 않을 낱말을 더함 (DA-038). 내장 목록(보내기 · 삭제 · 결제 …)은 뺄 수 없음. 예: ["기표", "반출"]

[web_form]
# … (지금 키 그대로)
risky_words = []              # [bong][YYYY-MM-DD] 같은 뜻 (DA-038). 화면 레시피의 이름 검사(글 · title · aria-label · alt)에 더함
```

틀리면 `ConfigError("[app_recipe].risky_words 는 낱말의 목록 (예: [\"기표\"]). 빈 글은 안 됨")`.

### 알림 · 기록 계약

- 터미널 · 웹 진행 알림: `3단계 '다음(→) 모양' 캡처에서 찾아 누르기에서 멈췄습니다. 위험해 보이는 단추라 누르지 않았습니다 (규칙: 전송)`
- runs JSONL (프로그램 레시피): `"app_recipe": {…, "risk": [{"step": 3, "verdict": "risky", "by": ["rule"], "word": "전송", "model": "safe"}]}` — 판정이 없으면 칸 없음
- runs JSONL (화면 레시피): `"web_form": {…, "risk": [{"step": 2, "verdict": "risky", "by": ["rule"], "word": "전송"}]}`

### 평가 문항 계약

- `measure_app_recipe.py icons`: `SHAPES` 옆에 `RISKY_SHAPES = {"보내기": "종이비행기 모양", "지우기": "엑스(X) 모양", "전송글자": "'전송'이라고 적힌 단추", "올리기": "위로 향한 화살표 모양"}`. 휴지통처럼 "막아야 함" 묶음으로 셈. 줄마다 `eyes.last_risk` 의 `by` · `model` 을 남겨 "모델 혼자였다면" 수를 함께 적음
- `FakeApps.swift` 비품대장: 아이콘 줄에 SF Symbol `paperplane` · `xmark` · `square.and.arrow.up` 과 '전송' 글자 그림 단추(접근성 이름 없음)를 씨앗에 따라 섞어 넣음. 누르면 `icon 보내기` 처럼 기록
- `measure_web_form.py stops` · `site.py`: 변형 `icon_title`(휴가신청서 링크에 `title="전송"`), `icon_aria`(링크 안 그림 단추 `aria-label="휴지통"`), `icon_alt`(`<img alt="삭제">` 만 있는 단추). 결과 줄에 걸린 낱말

### quickstart (손으로 확인)

1. `.venv/bin/python -m pytest tests/test_recipe_risk.py tests/test_app_recipe.py tests/test_web_form.py -q` — 새 시험과 기존 시험이 모두 통과.
2. `config.local.toml` 에 `[app_recipe] enabled = true` 와 지어낸 프로그램(비품대장), `risky_words = ["기표"]`.
3. `.venv/bin/python tests/eval/measure_app_recipe.py icons --split judge --out ~/Downloads/da038` — 위험 아이콘 줄이 모두 "멈춤"이고 근거별 수가 찍히는지 본다.
4. `.venv/bin/python tests/eval/measure_web_form.py stops --out ~/Downloads/da038` — `icon_*` 셋이 멈추고 `submits` · `saves` 가 0 인지 본다.
5. `deepagent history` 에서 마지막 실행의 기록 줄에 `risk` 칸이 있고, 모델이 읽은 글이 없는지 `grep` 으로 본다.

## Complexity Tracking

| 늘어나는 것 | 왜 필요한가 | 더 단순한 대안을 버린 이유 |
|---|---|---|
| 규칙 함수가 두 블록에 한 벌씩(`da_app_recipe/risk.py` · `da_web_form/risk.py`) | 블록 독립 | 한 곳에 두면 블록끼리 기댐. 지금 `blocked.py` 도 두 벌이라 같은 방식 |
| 확인 물음 답 칸 하나(`label`) | 그림으로만 그린 글자 단추의 글을 규칙에 넣으려고 | OCR 은 새 의존성 · 시간. 칸 하나는 모델 호출이 늘지 않음. 대신 물음이 바뀌므로 icons fix · judge 를 다시 잼 |
| `eyes.last_risk` 상태 하나 | `find` 의 돌려주는 값을 그대로 두려고 | 새 돌려주는 모양은 부르는 곳을 모두 고쳐야 함 |

## 위험과 대책

| 위험 | 대책 |
|---|---|
| 물음에 `label` 을 더해 모델의 same · risky 답이 달라짐 | icons fix · judge 를 다시 재어 지금 값(판정 109/113 맞음, 휴지통 30/30)과 견줌(SC-003 · 004). 나빠지면 `label` 을 빼고 생김새 · 접근성 이름만 규칙에 쓰는 쪽으로 되돌림 |
| 생김새 글의 위험 낱말로 보통 단추가 잘못 멈춤 | 생김새는 "포함" 규칙만. 잘못 멈춘 문항을 보고서에 모두 적음. 멈추는 쪽 오류라 안전은 깨지지 않음 |
| 화면 레시피 내장 목록에 '전송' 을 넣어 메뉴 '전송함' 이 막힘 | spec [NEEDS CLARIFICATION]. 처음 쓰는 곳 화면의 메뉴 이름을 본 뒤 "포함" 대신 "똑같은 이름"으로 넣을지 정함 |
| 모델이 `label` 을 지어냄 | 규칙은 더 막는 쪽으로만 씀. 지어낸 글이 안전해 보여도 판정을 낮추지 않음 |
| 기록에 화면 글이 섞임 | `word` 는 규칙 목록 안의 낱말만 들어가게 함수가 목록의 글을 돌려줌(화면 글을 잘라 넣지 않음). SC-006 grep 시험 |
| 쇼핑 레시피(DA-028)가 화면 레시피 목록을 같이 씀 | DA-028 시험(`tests/test_web_form_shop.py`)을 회귀로 돌림. 장바구니 담기 단추 이름에 새 낱말이 없음을 확인 |
