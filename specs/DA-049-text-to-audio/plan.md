# Implementation Plan: 글을 음성 파일로 만들기 (DA-049)

- **스펙**: [spec.md](spec.md) · **작성일**: 2027-01-02 · **기준 커밋**: deepagent `7da051d` · **백로그 ID**: 없음

## Summary

도구 블록 `da_tool_audio` 를 더한다. 글을 읽는 말로 바꾸고(프로그램) → 승인 → 문단마다 소리를 만들고(Qwen3-TTS, 별도 프로그램) → 이어 붙여 `.m4a` 로 저장한다. 레시피 `음성만들기` 는 이 도구를 쓰는 방법만 적는다. 짜임은 그림 도구(DA-045)를 따른다.

```
"이 보고서를 음성으로"      자료 번호 f_… ─ 프로그램이 글 전체를 읽음 ─┐
"3분으로 요약해서"          대본 ─ Qwen4 가 씀 ───────────────────────┤
                                                                      ▼
   읽을 글 다듬기(표 · 번호 · 기호) → 숫자를 읽는 말로 → 등급 검사 → 승인
      → 문단마다 소리 만들기 → 이어 붙이기 → _AI음성.m4a 저장
```

## Technical Context

| 항목 | 값 |
|---|---|
| 언어 | Python 3.12 (deepagent), 소리 만들기는 `~/mlx/.venv` 의 mlx-audio 0.6.7 |
| 모델 | `mlx-community/Qwen3-TTS-12Hz-1.7B-CustomVoice-bf16`, 24kHz. 이미 받아 둠 |
| 새로 까는 것 | 없음. 소리 파일 바꾸기는 DA-047 이 쓰는 ffmpeg |
| 시험 | pytest, 소리는 가짜 프로그램으로. 실제 모델은 `tests/eval/measure_audio.py` |
| 대상 | 애플 실리콘 맥 |
| 잰 속도 | 소리 길이의 약 0.4배. 1,006자 = 소리 2분 45초 = 62초 (8085 모델이 쉬는 동안) |
| 메모리 | 문단으로 나누면 최대 10.7GB |

## Constitution Check

| 원칙 | 지킴 |
|---|---|
| 블록은 독립된 패키지와 설정 한 절 | `da_tool_audio` · `[tools.audio]` |
| 쓰기는 매번 승인 | 그렇게 함. 공개 등급 자동 승인(`auto_approve`)에는 넣지 않음 |
| 회사 글을 밖으로 보내지 않음 | 이 컴퓨터 안에서만. `HF_HUB_OFFLINE=1` |
| AgenticRAG 코드를 가져오지 않음 | 가져오지 않음 |
| 지시문 · 도구 목록은 껐을 때 그대로 | FR-017, 시험으로 확인 |

## Phase 0 Research

### 결정 1 — 음성 모델은 Qwen3-TTS 1.7B CustomVoice

| 후보 | 라이선스 | 좋은 점 | 걸리는 점 | 판단 |
|---|---|---|---|---|
| [Qwen3-TTS 1.7B](https://huggingface.co/Qwen/Qwen3-TTS-12Hz-1.7B-CustomVoice) | Apache 2.0. 모델 카드와 [저장소](https://github.com/QwenLM/Qwen3-TTS)에 군사 등 용도 제한 글이 없음 | 이미 있고 써 봄. 한국어가 모국어인 목소리(sohee)가 있음 | 메모리 10.7GB, 맥 전용 판. 학습 데이터는 모델 카드에 안 적힘 | **씀** |
| [Supertonic 3](https://huggingface.co/Supertone/supertonic-3) | OpenRAIL-M | 작고 CPU 로 돎, 한국어 됨 | 사법 · 법집행 쪽 사용 제한과 "기계가 만든 것"이라고 밝힐 의무를 사용자에게 물려줘야 함. [저장소](https://github.com/supertone-inc/supertonic)가 2026-09-09 에 닫혀 지원이 끝남 | 안 씀 |
| 맥 기본 음성(`say`) | 맥 사용 약관. 업무 · 배포에 써도 되는지 확인하지 않음 | 빠르고 숫자도 대체로 잘 읽음 | 사용자가 기계적이라고 함. 맥에만 있음 | 안 씀 (스펙 요약 음성에는 지금처럼) |

**2027-01-02 확인 (T002)**: 모델 카드 · 저장소 · 논문(arXiv 2601.15621)에 Apache 2.0 말고 따로 둔 사용 제한은 찾지 못했다. 학습 데이터는 10개 언어 음성 500만 시간 이상이라고만 적혀 있고, 어디서 모았는지 · 동의를 받았는지는 없다. sohee 와 aiden 이 실제 사람의 목소리인지도 적혀 있지 않다. 고객 납품 전에 사용자가 결정해야 한다.

직접 소리를 내 본 것은 Qwen3-TTS 와 맥 기본 음성뿐이다. MeloTTS · Chatterbox 는 한 번 찾아봤으나 자료가 나오지 않아 견주지 못했다.

공공 · 국방 납품 원칙(군사 금지 조항 · LAION 학습 모델 배제)에 걸리는 글은 찾지 못했다. 회사 이용 정책이 따로 있는지는 T002 에서 한 번 더 본다. DA-045 에서는 라이선스만 보고 이용 정책을 놓쳤다.

### 결정 2 — 숫자는 프로그램이 읽는 말로 바꾼다

숫자를 그대로 넣으면 두 목소리 모두 8문장 중 3개를 틀렸고, 바꿔 넣으면 sohee 는 8개 모두 맞았다. Qwen4 에 바꾸게 하면 12개 중 4개가 틀렸다. DA-047 에서 반대 방향(읽은 수 → 숫자)도 모델이 틀려 프로그램(`spoken.py`)으로 옮겼다.

| 적힌 것 | 읽는 말 | 규칙 |
|---|---|---|
| `42,000,000원` · `3억 2,000만 원` | 사천이백만 원 · 삼억 이천만 원 | 한자어 수 |
| `2027-01-15(금)` · `1/15` | 이천이십칠년 일월 십오일 금요일 | `6월` 유월, `10월` 시월 |
| `14:30~16:00` | 오후 두 시 삼십 분부터 네 시까지 | 시는 고유어, 분은 한자어 |
| `48켤레` · `27건` · `3명` | 마흔여덟 켤레 · 스물일곱 건 · 세 명 | 100 미만이고 고유어로 세는 단위일 때만 |
| `215개` | 이백십오 개 | 100 이상은 한자어 |
| `02-345-6789` | 공이, 삼사오, 육칠팔구 | 한 자씩, 사이를 쉼 |
| `12.5%` · `1.8배` | 십이 점 오 퍼센트 · 일 점 팔 배 | |
| `제12조 ①` | 제십이조 첫째 | |
| `API` · `CPU` | 에이피아이 · 씨피유 | 대문자만인 약어는 글자대로. 그 밖의 영어는 그대로 둠 |

헷갈리는 것(`3-2`, `1/2`)은 날짜 · 범위 · 분수 가운데 확실할 때만 바꾸고, 아니면 한 자씩 읽는다. 승인 화면에 바뀐 글이 보이므로 사람이 잡을 수 있다.

### 결정 3 — 문단마다 나눠 만든다

시간은 같고 메모리가 줄며(18.8 → 10.7GB), 진행을 보일 수 있고, 살펴보기(US3)에서 틀린 문단만 다시 만들 수 있다. 300자가 넘는 문단은 문장 끝에서 나눈다. 문단 사이에는 0.5초를 비운다.

### 결정 4 — 서버가 아니라 그때만 띄우는 프로그램

음성은 가끔 만든다. 서버로 두면 10GB 를 늘 쥐고 있다. 모델 올리기는 3 ~ 10초라 그때마다 올려도 된다. RPA 프로젝트의 음성 서버(8086)는 그대로 두고 쓰지 않는다.

### 결정 5 — 긴 글은 번호로 넘긴다

모델이 글 전체를 도구 인자로 옮겨 적으면 중간에 끊기거나 바뀐다(DA-047 에서 2,000토큰에 끊김). 그대로 읽을 때는 자료 번호만 받고 프로그램이 글을 가져온다. 모델이 쓰는 것은 요약 대본뿐이다.

### 결정 6 — 살펴보기는 받아쓰기로 (US3)

DA-047 의 받아쓰기(`da_recording.Listener`)로 되받아 적고, 대본과 받아쓴 글을 모두 `write_numbers` 로 숫자로 바꿔 견준다. 받아쓰기도 틀리므로("위원회" → "의원회") 글자가 조금 다른 것은 넘기고, 숫자가 다르거나 문장이 통째로 없을 때만 다시 만든다.

## Phase 1 Design

### 도구

```
create_audio(file_name, script="", source="", voice="", speed="")
  script : 읽을 대본 (요약일 때). source 와 함께 쓰지 않음
  source : 그대로 읽을 자료 번호 'f_…' | 'd_…'
  voice  : 여자 | 남자 (US4)      speed : 느리게 | 보통 | 빠르게 (US4)
```

- `side_effect="write"`, `outside_time_budget=True`, `for_subagents=False`, `guarded_args=["file_name"]`
- 등급 검사는 인자 하나(`review_arg`)의 글을 본다. 자료 번호일 때는 인자에 글이 없으므로, 승인 전에 프로그램이 가져온 글을 넘기는 길을 `DocAgent._review_args` 에 더한다.

### 설정

```toml
[tools.audio]
block = "da_tool_audio:AudioToolBlock"
enabled = false
python = "~/mlx/.venv/bin/python"       # mlx-audio 를 깐 파이썬
model_path = ""                          # 음성 모델 폴더
ffmpeg = ""                              # 비우면 [web.recording].ffmpeg
output_dir = "~/Documents/deepagent/음성"
voice_female = "sohee"
voice_male = "aiden"
max_chars = 12000                        # 약 32분. 이보다 길면 만들지 않음
min_free_gb = 14                         # 만들 때 최대 12.1GB (측정)
timeout_sec = 1500
spoken_notice = false                    # 맨 앞에서 "AI 음성입니다" 라고 말함
readings = ""                            # 읽는 법 파일 (US5)
check = false                            # 되받아 적어 살펴보기 (US3)
```

### 고치는 곳

```
packages/da_tool_audio/                  새 패키지
  da_tool_audio/block.py                 도구 · 승인 글
  da_tool_audio/reading.py               숫자 · 기호 → 읽는 말
  da_tool_audio/script.py                표 · 번호 · 링크 빼기, 문단 나누기, 길이 어림
  da_tool_audio/speaker.py               별도 프로그램 띄우기 · 차례 · 메모리 (painter.py 를 본뜸)
  da_tool_audio/speak.py                 ~/mlx/.venv 에서 도는 프로그램 (문단 → wav)
  da_tool_audio/join.py                  이어 붙이기 · m4a · 표시
  da_tool_audio/check.py                 되받아 적어 견주기 (US3)
packages/da_app/da_app/audio_desk.py     이름 검사 · 저장 · 자료 번호로 글 가져오기
packages/da_app/da_app/{app,config,doctor}.py
packages/da_core/da_core/heavy_job.py    차례 잡기 · 남은 메모리 · 프로그램 띄우기 (그림과 함께 씀)
packages/da_core/da_core/toolblock.py    승인을 묻기 전에 자료를 미리 가져오는 자리 (prepare_call)
packages/da_agent/da_agent/{agent,guard,attachment}.py    등급 볼 글 · 미리 가져오기 · 붙인 파일의 글 전체
packages/da_app/da_app/recipes/{match,store,index_file}.py    말로 부르기 · 꺼진 까닭
packages/da_app/da_app/web/server.py     소리를 들을 수 있게 하는 화면 보안 규칙 (media-src blob:)
packages/da_app/da_app/web/audios.py · static/audio.js    답 아래 재생 (US4)
레시피/음성만들기/SKILL.md
config/config.toml · requirements.txt
tests/test_audio_reading.py · test_audio_tool.py · test_web_audio.py
tests/eval/audio_cases.json · measure_audio.py
```

차례 잡기와 남은 메모리 보기는 `painter.py` 와 같은 일이다. 두 번 쓰지 않게 `da_core` 로 옮겨 함께 쓰고, 그림과 음성이 **같은 잠금**을 쓰게 한다.

### 레시피 `음성만들기` (뼈대)

1. 붙인 파일이나 말한 문서를 찾는다. 자료가 없으면 만들지 않고 알린다.
2. "그대로 · 전부 · 읽어줘"이거나 요약이라는 말이 없으면 `source` 에 번호를 넣는다.
3. "요약 · 간추려 · 몇 분"이면 대본을 쓴다. 1분에 340자쯤으로 쓰고, 부탁한 길이를 `length_sec` 에 넣으면 프로그램이 재서 다르면 돌려보낸다. 짧은 존댓말 문장, 표 · 괄호 · 번호 없이, 자료에 있는 내용만.
4. 저장한 곳과 AI 음성이라는 것을 답한다.

### 확인 순서 (quickstart)

1. `[tools.audio]` 를 켜고 `deepagent doctor` 에서 `음성 만들기: 정상` 을 본다.
2. 웹에서 지어낸 보고서를 붙이고 "이 보고서를 음성으로 만들어줘" → 승인 → 폴더의 파일을 듣는다.
3. "3분으로 요약해서 음성으로" → 길이를 본다.
4. 만드는 중에 [멈춤] → 남은 파일과 프로그램이 없는지 본다.

## 위험과 대책

| 위험 | 대책 |
|---|---|
| 같은 글도 만들 때마다 다르게 읽음 | 문단마다 다시 만들기(US3). 그 전에는 답에 "들어 보고 쓰세요"를 적음 |
| 숫자 규칙에 없는 꼴 | 승인 화면에 바뀐 글을 보임, 남은 숫자는 한 자씩 |
| 8085 모델과 함께 돌아 메모리가 모자람 | 시작 전 확인, 그림과 같은 잠금 |
| 긴 글을 만드는 동안 답이 느림 | 진행 줄에 문단 수와 남은 시간. 재서 알림 |
| 진짜 사람 목소리로 오해 | 이름 · 파일 정보 표시, 목소리 본뜨기 없음 |
| 요약 대본에 없는 내용이 들어감 | 승인 화면에서 대본 전체를 봄, SC-005 로 잼 |

## Complexity Tracking

새 패키지 하나와 별도 프로그램 하나가 는다. mlx-audio 를 deepagent 환경에 넣으면 패키지가 부딪힐 수 있어 나눈다(DA-045 와 같은 까닭).
