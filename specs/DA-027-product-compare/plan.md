# Implementation Plan: DA-027 상품 비교

- **Spec**: [spec.md](spec.md) · **Tasks**: [tasks.md](tasks.md) · **작성일**: 2026-12-25 · **기준 커밋**: `0c82eb6` · **백로그 ID**: 없음

## Summary
새 패키지 `da_compare`가 "그림 검사 → 모델이 옮겨 적기 → 값 확인 → 순위 계산"을 한다. **모델은 읽기만 하고, 용량 · 단위 가격 · 순위는 프로그램이 계산한다.** 웹 화면에 [비교] 탭을 더한다. 에이전트 · 검색 코드는 고치지 않는다.

## Technical Context
- **언어**: Python 3.12, 맥과 윈도우 11
- **모델**: 지금 쓰는 `[llm]` (그림은 `image_url`에 base64, 생각 끔, temperature 0). 새 모델 없음
- **새 라이브러리**: 없음. `pillow==13.0.0` · `httpx`는 이미 씀
- **저장**: 없음. 메모리에만 둔다
- **시험**: 가짜 모델로 단위 시험, 지어낸 화면으로 실측
- **목표 시간**: 상품 20개 한 장에 중앙값 25초 (시험 삼아 한 번 잰 값은 21.5초)

## Constitution Check

| 원칙 | 맞는지 |
|---|---|
| 블록으로 나누고 `config.toml` 한 절로 더함 | `packages/da_compare` + `[compare]`. `da_core`만 부름 (`tests/test_imports.py`) |
| 읽기만, 쓰기는 승인 | 쓰는 일이 없음. 파일도 만들지 않음 |
| 글을 외부 모델로 보내지 않음 | 있는 `is_internal_address`로 `[llm].base_url`을 확인하고, 외부면 시작하지 않음 |
| 관리자 정책 | `[fixed]`에 `compare.enabled` |
| 측정과 보고서 | `tests/eval/measure_compare.py`, `report`에 평가 보고서 |

## Phase 0 Research — 결정

| 물음 | 정한 것 | 까닭 · 버린 방법 |
|---|---|---|
| 상품을 어떻게 얻나 | 사용자가 넣은 캡처 | 자동 접속은 약관 문제(spec 머리말). DA-025의 창 보기를 쓰면 편하지만 윈도우에서만 됨 |
| 그림과 글 가운데 무엇이 기본인가 | **그림** | 시험에서 글은 별 그림 평점 3/12, 광고 34/44. 시험 화면의 글에는 `★★★★★`가 점수와 상관없이 늘 다섯 개라 모두 5점으로 읽은 것으로 보임 |
| 추천을 모델에 시킬까 | **아니다.** 옮겨 적기만 | 같은 표에서 늘 같은 답이 나와야 하고 까닭을 숫자로 댈 수 있어야 함. 상품 이름 속 지시에 속지 않음 |
| 종합 점수 | 가격 순위 + 평점 순위 (같으면 단위 가격이 싼 것) | 가격과 평점은 크기가 달라 그대로 더하면 한쪽이 이김. 순위는 값 하나가 튀어도 흔들리지 않고 설명하기 쉬움 |
| 리뷰가 적은 평점 | `(평점 × 리뷰 수 + 목록 평균 × 50) ÷ (리뷰 수 + 50)` | 시험 목록에서 리뷰 17개 4.5점이 4.19점으로 내려감. 50은 처음 값이며 측정 때 다시 봄 |
| 용량 | 이름에서 정규식으로 | 모델의 계산은 믿지 않음. 못 뽑으면 "용량을 모름" |
| 가격이 틀린 것 알아채기 | 화면의 단위 가격과 견줌 + 할인 전 가격 + 목록에서 튀는 값 | 두 번 읽혀 견주기는 시간이 두 배. 0단계에서 이 셋으로 틀린 가격이 남으면 **후보 3개만** 잘라 다시 읽히는 것을 견줌 |
| 긴 캡처 | **자르지 않음** (0단계에서 정함) | 상품 36개, 높이 9,100점까지 그대로 읽어 가격 108/108. 자르면 30% 느리고 겹친 상품이 1 ~ 2개 남음. 키우기도 이름이 나아지지 않아 안 함 |
| 답 모양 | 한 줄에 모든 칸을 `칸=값`으로, 없으면 `-` (0단계의 full) | 있는 칸만 적게 하면 평점을 빠뜨림. JSON은 정확하지만 14개에 33초. 모델이 구분 글자를 쉼표로 적기도 해 **칸 이름이 나오는 자리로 나눔** |
| 여러 장의 겹친 상품 | 가격 · 리뷰 수가 같고 이름이 거의 같으면 하나로 | 이름은 글자가 자주 틀려 똑같은지로 견주면 안 됨 |
| 그림 받는 길 | `/api/compare/images`에 그림 하나씩, 메모리로 | 웹 서버의 본문 상한은 64KB라 그대로는 못 받음. 있는 `uploads.py`는 디스크에 쓰므로(FR-003) 쓰지 않음 |
| 에이전트 도구로 할까 | **아니다.** 따로 된 탭과 명령 | 도구가 늘면 도구 선택이 나빠진 적이 있음(DA-002). 그림과 상품 이름이 대화 기록에 들어가지 않음 |

## Project Structure
```
packages/da_compare/                        # 새로
├── pyproject.toml
└── da_compare/
    ├── types.py          # Product · Filter · CompareResult · CompareError
    ├── images.py         # 그림 검사
    ├── reader.py         # 모델에 옮겨 적게 하기 · 답 모양 검사 · 한 번 더 묻기
    ├── amount.py         # 이름에서 용량 · 묶음 뽑기, 단위 가격
    ├── checks.py         # 확인 필요 가리기 · 겹친 상품 합치기
    ├── rank.py           # 평점 당겨 셈하기 · 순위 · 후보 3개 · 까닭
    └── filters.py        # 2단계: 말을 조건으로 (모델), 조건 걸기 (프로그램)
packages/da_app/da_app/
├── compare_setup.py      # 새로: [compare] 읽기 · 검사, 사내 주소 확인, 이력 남기기
├── compare_cli.py        # 새로(3단계): deepagent compare
├── cli.py · config.py · doctor.py · history.py     # 고침
└── web/
    ├── compare.py        # 새로: 그림 받기 · 시작 · 진행 · 고치기 · 지우기
    ├── server.py         # 고침: 길 더하기 (토큰 · Host 검사는 있는 것 그대로)
    └── static/           # index.html · app.css 고침, compare.js 새로
config/config.toml · config/policy.example.toml · requirements.txt     # 고침
tests/test_compare.py · tests/test_compare_web.py                     # 새로
tests/eval/measure_compare.py · tests/eval_fixtures/compare/          # 새로: 지어낸 화면과 정답
```

## Phase 1 Design

### 흐름
```
캡처 붙여 넣기 → 검사 → [모델] 옮겨 적기 (한 장씩)
  → 겹친 것 합치기 → 용량 · 단위 가격 → 확인 필요 가리기 → 순위 · 후보 3개
                         ↑ 고치기 · 빼기 · 조건은 여기부터 다시 (모델 없음)
```

### 모델의 답
```
name=거창 꿀사과 가정용 10kg | price=12310 | list=13990 | unit=123 | ship=- | rate=4.0 | n=248 | ad=N | cut=N
```
묻는 글은 `tests/eval/measure_compare.py`의 `RULES`와 `SHAPES["full"]`을 옮겨 쓴다.
`cut`은 화면 끝에서 잘린 상품이다. 상품마다 나오는 대로 화면에 줄을 더해, 기다리는 동안 진행이 보이게 한다.

### 웹 길 (모두 있는 토큰 · Host 검사를 거침)

| 길 | 하는 일 |
|---|---|
| `POST /api/compare/images` | 그림 한 장을 메모리에 받음 → 번호. 10MB에서 끊음 |
| `POST /api/compare/start` · `/stop` | 읽기 시작 · 멈춤 |
| `GET /api/compare` | 진행 · 표 · 후보 |
| `POST /api/compare/edit` | 값 고치기 · 빼기 · 조건 → 다시 계산 |
| `POST /api/compare/clear` | 그림과 표 지우기 |

상품 이름은 화면에 글자로만 넣는다(HTML로 풀지 않음).

### 확인하는 차례 (quickstart)
1. `config.local.toml`에 `[compare] enabled = true`, `deepagent doctor`로 모델이 그림을 받는지 확인
2. `deepagent web` → [비교] → `tests/eval_fixtures/compare/`의 그림을 붙여 넣기 → 후보 3개 확인
3. 가격 하나를 고쳐 순위가 바뀌는지 확인
4. 화면을 끈 뒤 `~/.deepagent`와 로그에 상품 이름이 없는지 확인

## Complexity Tracking
어긋난 원칙 없음.

## 위험과 대책

| 위험 | 대책 |
|---|---|
| 실제 화면은 지어낸 것보다 복잡해 가격을 틀림 | 확인 필요 표시, 고치기, SC-010에서 사용자가 실제 캡처로 확인 |
| 쿠폰가 · 회원가를 파는 가격으로 읽음 | 지시문에 구분을 적고, 시험 화면에 섞어 잼 |
| 단위 가격이 안 적힌 화면에서는 틀린 가격을 알아채기 어려움 | 튀는 값 검사, 후보에 캡처의 몇 번째인지 보임, 필요하면 후보만 다시 읽기 |
| 모델 서버를 채팅과 함께 써서 늦어짐 | 비교는 한 번에 하나만, [멈춤]이 바로 들음 |
| 사용자가 추천을 품질 보증으로 받아들임 | 까닭을 숫자로만 적고 안내 문구를 늘 보임 |
