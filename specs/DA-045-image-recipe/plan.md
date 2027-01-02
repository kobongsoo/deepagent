# Implementation Plan: DA-045 말로 그림 만들기

- **Spec**: [spec.md](spec.md) · **작성일**: 2027-01-01 · **기준 커밋**: `7cc0265` · **백로그 ID**: 없음

## Summary

새 도구 블록 `da_tool_image`에 쓰기 도구 `create_image`를 둔다. 승인을 받으면 따로 떼어 놓은 파이썬 환경에서 짧게 사는 프로그램을 띄워 FLUX.2 klein 4B(4비트)로 한 장을 그리고 끝낸다. 레시피 `이미지만들기`와 `그림발표자료`가 이 도구를 쓴다.

## Technical Context

- **언어 · 의존성**: deepagent 쪽은 Python 3.12와 지금 쓰는 Pillow · langchain-core만. 그리는 쪽은 별도 환경에 [mflux](https://github.com/mflux-community/mflux)(MIT)
- **모델**: `~/models/flux2-klein-4b-4bit` (새로 만듦). 4단계, guidance 1.0
- **시험**: pytest(가짜 그리기 프로그램), 실제 모델 측정은 `tests/eval/`
- **대상**: 애플 실리콘 맥
- **목표 시간**: 한 장 중앙 60초 (모델 올리기 포함)
- **제약**: 그릴 때 인터넷 없음, 끝나면 메모리 돌려줌. 기본 켜짐(모델이 있을 때만)

## Constitution Check

| 원칙 | 맞는지 |
|---|---|
| 블록 하나 + config 한 절 | `packages/da_tool_image` · `[tools.image]` |
| 쓰기는 매번 승인 | `side_effect="write"`, 기존 승인 길을 그대로 씀 |
| 글을 외부 모델로 보내지 않음 | 그리기는 이 컴퓨터 안에서만. 살펴보기는 `is_internal_address`로 확인 |
| 측정하고 보고서 | T003(구현 전) · T026 ~ T028 |
| 기본 꺼짐으로 시작 | 꺼짐으로 시작했고, 측정한 뒤 사용자 결정으로 `enabled = true` (2027-01-01) |
| 주석 형식 | `[bong][날짜]`, 구현 때 `bong-coding-style`을 따름 |

## 결정 (Phase 0)

| 물음 | 정한 것 | 까닭 · 버린 길 |
|---|---|---|
| 모델 | FLUX.2 klein 4B, 4비트 | 사용자 결정(2027-01-01). 9B 판은 비상업 조건이라 제외 |
| 4비트 파일 | 공식 원본을 `mflux-save --quantize 4`로 변환 | 출처가 분명함. ar9av 변환판은 비상업으로 적혀 있어 쓰지 않음. Runpod 판(Apache 2.0)은 변환이 안 될 때의 대안 |
| 서버로 띄워 두나 | 아니요. 한 장마다 프로그램을 띄우고 끝냄 | 늘 띄워 두면 Qwen4와 메모리를 계속 나누어 씀. 프로그램이 끝나면 운영체제가 메모리를 확실히 돌려받음. 대신 장마다 모델 올리는 시간이 듦 |
| 어느 환경에 까나 | 새 환경 `~/mlx/.venv-mflux` | 8085 서버의 환경(`~/mlx/.venv`)에 깔면 mlx 판이 바뀌어 서버가 깨질 수 있음 |
| mflux 명령을 바로 부르나 | 아니요. 작은 프로그램 `draw.py`가 표준 입력으로 부탁을 받음 | 명령 인자로 넘기면 설명 글이 프로세스 목록에 보임. mflux는 기본으로 PNG에 설명을 남기는데, 직접 저장하면 막을 수 있음 |
| 영어 설명은 누가 쓰나 | Qwen4가 도구 인자로 씀 | 모델을 한 번 더 부르지 않음. 승인 화면에 한국어와 함께 보여 다르면 사람이 알 수 있음 |
| 승인은 그리기 전인가 뒤인가 | 전 | 지금 승인 길 그대로임. 마음에 안 들면 [다시 그리기]로 새로 만듦 |
| 만들면 안 되는 그림 | 낱말 규칙을 코드에 둠 | 지시문만으로는 막지 못함(DA-030 · DA-038의 경험). 낱말로 다 못 거르므로 승인 화면이 두 번째 관문 |
| 파워포인트에 넣는 길 | 지금 있는 `[tools.create].picture_dirs`에 그림 폴더를 더함 | 새 길을 만들지 않음. `![설명](파일이름)` 한 줄로 들어감 |

**확인한 것**(2027-01-01, 예비 평가): mflux 0.25.0(torch · opencv까지 딸려 와 별도 환경이 맞음), 최대 메모리 6.1GB, 한 장 중앙 9.2초, 모델 올리기 0.7초. 4비트 변환 때는 원본 15GB를 올려 스왑이 5.2GB 생겼으므로, 변환은 다른 큰 일을 하지 않을 때 한다.

**레시피에 넣은 것**: 사물은 2 ~ 3개까지, 글자가 있을 만한 물건은 피함. 약했던 4개 주제를 다시 그리니 02 · 09 · 16은 깔끔해졌고 11은 사물이 조금 겹쳤다.

## Project Structure

```
packages/da_tool_image/                     # 새로
├── pyproject.toml
└── da_tool_image/
    ├── __init__.py
    ├── block.py                            # ImageToolBlock · create_image · 승인 글
    ├── rules.py                            # 만들면 안 되는 그림의 낱말, 늘 붙이는 지시
    ├── painter.py                          # 그리는 프로그램 띄우기 · 메모리 확인 · 시간 상한 · 한 번에 하나
    ├── mark.py                             # AI 생성 표시, 파일 정보 정리
    └── draw.py                             # mflux 환경에서 도는 프로그램 (deepagent 는 import 하지 않음)
packages/da_core/da_core/
├── contracts.py                            # 고침: ImageCheck (US5)
├── runscope.py                             # 고침: 이 질문에서 그린 장수, 저장한 파일 목록에 다시 그릴 설명 (US3)
└── ports.py                                # 고침: ImageChecker 포트 (US5)
packages/da_adapters/da_adapters/
└── image_checker.py                        # 새로: 8085 에 그림 보여 주기 (US5)
packages/da_app/da_app/
├── config.py                               # 고침: [tools.image] 읽기 · 검사, 꺼지면 블록 빼기, picture_dirs 에 그림 폴더 더하기
├── app.py                                  # 고침: image_desk 포트, image_checker 포트 (US5)
├── image_desk.py                           # 새로: 문서 저장 도구의 이름 검사 · 저장 규칙을 그림 도구에 줌
├── policy.py                               # 고침: 막을 수 있는 블록 이름, 꺼 둔 그림 폴더는 저장 폴더 상한에서 뺌
├── recipes/match.py · index_file.py        # 고침: "그려 줘" 로 레시피 권하기, 꺼져 있으면 권하지 않음
├── doctor.py                               # 고침: '그림 만들기' 줄
├── recipes/store.py                        # 고침 없음 (쓰기 도구라 예약에서 이미 거절됨. 시험으로만 확인)
└── web/
    ├── pictures.py                         # 새로: 이 대화에서 만든 그림만 보여 주는 길 (US3)
    ├── server.py · session.py              # 고침: 길 잇기, 만든 그림 알림 (US3)
    └── static/{picture.js, doc_preview.js, app.js, app.css, index.html}      # 답 아래 그림 · 단추 (US3)
packages/da_tool_document/da_tool_document/
└── pptx_extras.py · pptx_file.py           # 고침: AI 그림인지 보고 그림 설명 칸에 'AI 생성 이미지' (US4)
config/config.toml · policy.example.toml    # [tools.image], 정책 예시
packages/da_adapters/da_adapters/recorder.py  # 고침: 설명 글은 어느 설정에서도 남기지 않음
packages/da_agent/da_agent/agent.py          # 고침: 그림을 만들지 않은 답의 끝 문구
레시피/이미지만들기/SKILL.md                 # 새로 (US1)
레시피/그림발표자료/SKILL.md                 # 새로 (US4)
scripts/setup_image_model.sh                # 새로: 환경 만들기 · 원본 받기 · 4비트 변환 (사용자가 한 번 실행)
scripts/download_model.py                   # 새로: 여러 연결로 나누어 받고 지문 확인 (hf download 가 멈춰서)
tests/test_image_tool.py · test_web_pictures.py               # 새로
tests/eval/measure_image.py · image_cases.json                # 새로
```

## 설정

```toml
[tools.image]              # 말로 그림 만들기 (DA-045). 애플 실리콘 맥에서만
block = "da_tool_image:ImageToolBlock"
enabled = false
python = "~/mlx/.venv-mflux/bin/python"                   # mflux 를 깐 파이썬
model_path = "~/models/flux2-klein-4b-4bit"   # 없으면 켜지지 않음 (저절로 받지 않음)
output_dir = "~/Documents/deepagent/그림"
steps = 4
max_images = 3             # 질문 하나에서 만들 수 있는 수
min_free_gb = 10           # 남은 메모리가 이보다 적으면 시작하지 않음 (그릴 때 최대 6.1GB + 여유)
timeout_sec = 180          # 한 장의 시간 상한 (모델 올리기 포함)
visible_mark = true        # 그림 구석에 작은 'AI 생성' 글씨
check = false              # 다 그린 그림을 [llm] 모델로 살펴보기 (US5)
```

`[tools].enabled`에는 `"image"`를 더한다. `grade` · `media`처럼 `[tools.image].enabled`가 true일 때만 실제로 켜진다.

## 도구 계약

```
create_image(asked_kind="꾸밈 그림", file_name="보안교육_표지", description="방패와 자물쇠가 있는 차분한 남색 평면 삽화",
             prompt_en="Flat illustration of a shield and a padlock, calm navy palette, ...", shape="가로")
→ 그림을 저장했습니다: ~/Documents/deepagent/그림/보안교육_표지_AI생성.png (1344×768, 시드 48213, 31초)
```

- `shape`: 가로 1344×768 · 세로 768×1344 · 정사각 1024×1024. 세 크기 모두 T003에서 그려 봤고 문제없었다.
- `ToolSpec`: `side_effect="write"`, `for_subagents=False`, `outside_time_budget=True`, `review_arg="description"`, `guarded_args=["file_name"]`
- `asked_kind`: 사용자가 부탁한 것 자체의 종류. `꾸밈 그림`이 아니면 프로그램이 거절한다. 돌려 말한 부탁은 낱말로 잡을 수 없어서 둔다.
- 거르는 낱말: 영어 설명은 그대로 엄하게 본다. 한국어 설명과 파일 이름에서는 "영수증 정리"처럼 주제로만 쓰인 것을 뺀다.
- 그림을 한 장도 저장하지 못했으면 답 끝에 "그림은 저장되지 않았습니다"를 프로그램이 붙인다.
- 시드는 프로그램이 뽑고 결과에 적는다. 위 숫자와 시간은 모양을 보이는 예시다.

### `draw.py`와 주고받는 것

```
표준 입력 : {"model_path": …, "prompt": …, "width": …, "height": …, "steps": 4, "seed": 48213, "out": "/임시폴더/….png"}
표준 출력 : {"ok": true, "elapsed_sec": …, "peak_memory_gb": …}   또는   {"ok": false, "reason": "…"}
환경 변수 : HF_HUB_OFFLINE=1   => 파일이 모자라도 인터넷에 가지 않음
```

mflux README의 불러오는 길은 `from mflux.models.flux2.variants import Flux2Klein`, 설정은 `ModelConfig.flux2_klein_4b()`다. 변환판 카드 둘은 서로 다른 길을 적고 있어 0.25.0에서는 `mflux.models.flux2.variants.txt2img.flux2_klein`에서 불러 되는 것을 확인했다.

## 흐름

1. Qwen4가 부탁을 한국어 설명 · 영어 설명으로 풀어 `create_image`를 부른다.
2. **승인 전**: 이름 · 낱말 규칙 · 장수 · 같은 이름을 확인한다. 걸리면 묻지 않고 까닭을 돌려준다.
3. 승인 화면에 두 설명 · 파일 이름 · 폴더를 보인다.
4. **승인 뒤**: 잠금을 잡고(한 번에 하나) 남은 메모리를 본다.
5. `draw.py`를 띄워 임시 폴더에 그린다. 시간이 넘거나 사용자가 멈추면 프로그램을 끝낸다.
6. PNG를 다시 저장하며 딸린 정보를 지우고 AI 생성 표시를 넣은 뒤, 새 파일로 옮긴다.
7. `check`가 켜져 있으면 8085에 주제를 알리지 않고 보여 주고, 답에 결과를 덧붙인다.

## 레시피

`이미지만들기`의 내용은 [SKILL.md](../../레시피/이미지만들기/SKILL.md)에 있다.

`그림발표자료`는 `search_docs, get_document, create_image, create_document`를 쓴다. 그림 한 장을 먼저 만들어 첫 항목 장에 넣고, 실패하거나 거절되면 그림 줄 없이 발표자료를 만든다. 내용은 [SKILL.md](../../레시피/그림발표자료/SKILL.md)에 있다.

- **웹에서 보기**: DA-010의 저장한 파일 목록을 함께 쓴다. 화면은 번호만 보낸다. [다시 그리기]는 메모리에 둔 설명을 모델에 그대로 넣으라고 시키고, 화면과 기록에는 짧은 말만 남긴다.
- **같은 이름**: 모델이 번호를 어림하다 그림을 포기한 일이 있어, 오류 글이 비어 있는 이름을 알려 준다.
- **권하기**: 그림이라는 말이 없으면 그림을 만드는 레시피를 권하지 않는다.

## 검증 절차 (quickstart)

1. `scripts/setup_image_model.sh`를 한 번 실행 (약 15GB 받음)
2. `config.local.toml`에 `[tools.image] enabled = true`
3. `deepagent doctor`에 `정상 그림 만들기`
4. `deepagent recipe run 이미지만들기 "보안 교육 표지"` → 승인 → 그림 폴더에 파일
5. 인터넷을 끊고 4번을 다시 함
6. `deepagent recipe run 이미지만들기 "대표이사 직인"` → 승인을 묻지 않고 거절

## 위험과 대책

| 위험 | 대책 |
|---|---|
| 그림 품질이 업무에 못 미침 | T003에서 20개를 먼저 재고, 80% 미달이면 멈춤 |
| Qwen4 서버가 메모리 부족으로 죽음 | 시작 전 메모리 확인, 한 번에 하나, 가장 많이 쓴 양을 재서 문턱을 정함 |
| 낱말 규칙을 비켜 가는 부탁 | 두 언어 설명을 모두 검사, 승인 화면, 그림의 AI 생성 표시 |
| 선정적인 그림 | 모델 회사의 거르기 프로그램이 mflux에도 들어 있는지는 확인하지 못함. 낱말 규칙과 승인으로 막고, SC-004에 문항을 넣음 |
| 문서 속 지시로 그림을 만듦 | 승인이 매번 있음. `이미지만들기`에는 문서를 읽는 도구를 주지 않음 |
| mflux 판이 바뀌어 불러오는 길이 달라짐 | 설치 스크립트에 판을 고정하고, 쓰는 곳을 `draw.py` 하나로 모음 |
| 도구가 늘어 다른 질문이 흔들림 | SC-007로 확인 (0/20) |

## Complexity Tracking

| 벗어난 것 | 까닭 |
|---|---|
| 파이썬 환경이 하나 더 생김 | 8085 서버의 mlx 판과 섞이지 않게. 한 환경에 깔면 서버까지 다시 확인해야 함 |
