# Implementation Plan: DA-047 음성 파일로 회의록 · 보고서 만들기

- **Spec**: [spec.md](spec.md) · **Tasks**: [tasks.md](tasks.md) · **작성일**: 2027-01-01 · **기준 커밋**: `9d5c2b3` · **백로그 ID**: 없음

## Summary

녹음을 붙이면 **받아쓴 글 → (길면) 구간별 메모 → 지금의 `문서초안작성` 레시피** 순서로 흐른다. 새 레시피도, 모델이 부르는 새 도구도 만들지 않는다. 메모는 질문을 모델에 넘기기 전에 프로그램이 만든다.

```
[+] 회의.m4a ─ 자르기(28초) ─ 받아쓰기 ─ 받아쓴 글(시각) ─┬─ 8,000자 안 ─────────┬─ 레시피 ─ 승인 ─ 저장
                                          └ 보고 고치기    └─ 넘으면 구간별 메모 ─┘
```

## Technical Context

- **언어**: Python 3.12, 화면은 순수 JS(빌드 없음)
- **새 의존성**: 없음. 자르기는 `../UNI-INDEX/worker/uni_av_worker.py`(ffmpeg 필요), 받아쓰기는 `../UNI-INDEX/server/stt_server.py`(Whisper large-v3-turbo, 8092), 메모는 지금 쓰는 생성 모델(8085)
- **저장**: 없음. 글과 메모는 메모리에만, 녹음은 임시 폴더에 두었다가 지움
- **시험**: pytest. 받아쓰기 서버와 모델은 가짜로. 측정은 `tests/eval/`
- **성능 목표**: SC-003
- **제약**: 받아쓰기 서버는 한 번에 하나씩 처리한다(말로 입력하기와 함께 씀). 질문 하나의 시간 상한은 180초, 답 하나는 2,000토큰

## Constitution Check

| 원칙 | 지키는 방법 |
|---|---|
| 기능은 독립 블록 + 설정 한 절 | 새 패키지 `packages/da_recording`, `[web.recording]` |
| 비밀값은 로컬 설정에만 | 비밀값 없음 |
| 쓰기는 승인 | 저장은 지금의 `create_document` 승인 그대로. 이 기능이 새로 쓰는 파일은 없음 |
| 글을 밖으로 보내지 않음 | 받아쓰기 주소를 `is_internal_address` 로 검사. 관리자 정책(DA-014)의 주소 고정 대상에 더함 |
| 기본 꺼짐, 측정 뒤 결정 | `enabled = false` |
| 측정하고 보고서를 남김 | T022 · T023. 보고서는 이 폴더에 |

## Project Structure

```
packages/da_recording/                      (새로)
  pyproject.toml
  da_recording/__init__.py
  da_recording/transcript.py     받아쓴 글 (줄 · 시각 · 글로 내보내기 · 녹취록 알아보기). 고치기 · 모두 바꾸기는 P2
  da_recording/hearing.py        소리 크기 재기 · 지어낸 글 거르기 (web/voice.py 에서 옮겨 함께 씀)
  da_recording/listener.py       자르기 프로그램 띄우기 → 조각마다 받아쓰기 → 지우기
  da_recording/notes.py          구간 나누기 → 메모 뽑기 → 모으기 · 줄이기
  da_recording/spoken.py         "이월 십이일" → 2월 12일, "사천이백만 원" → 4,200만 원 (받아쓴 글에 바로 적용. T009 에서 모델이 틀려 P1 로 당김)
  da_recording/check.py          (P2) 저장할 글의 날짜 · 금액 · 담당을 들은 말과 견주기
packages/da_adapters/da_adapters/note_reader.py   (새로) 구간 하나를 모델에 물어 메모 줄로
packages/da_agent/da_agent/attachment.py    Attachment 에 recording · notes · missed 더하기, 녹음일 때의 안내 글(P2)
packages/da_agent/da_agent/agent.py         notes 가 있으면 글 대신 메모를 넘기고, 빠진 시간대를 답에 붙임
packages/da_agent/da_agent/cited_pieces.py  조각에 시각을 함께 보임 (FR-034)
packages/da_app/da_app/recording_setup.py   (새로) [web.recording] 읽기 · 검사, 질문 앞에서 메모가 필요한지 정하기
packages/da_app/da_app/web/recordings.py    (새로) /api/recordings 길
packages/da_app/da_app/web/attachments.py   녹음의 번호표를 문서와 같은 자리에 둠
packages/da_app/da_app/web/session.py       질문을 보내기 전에 메모 만들기, 승인 카드에 견준 결과
packages/da_app/da_app/web/static/recording.js   (새로) 진행 · 받아쓴 글 보기 · 재생 · 고치기
packages/da_app/da_app/web/static/{attach.js,index.html,app.css}
packages/da_app/da_app/{cli.py,doctor.py,config.py}
config/config.toml                          [web.recording]
레시피/문서초안작성/SKILL.md                 고치지 않음
tests/test_recording.py · tests/test_recording_notes.py   (새로)
tests/eval/measure_recording.py · tests/eval/meeting_cases.json   (새로)
```

## Phase 0: Research — 정한 것과 까닭

| 정한 것 | 까닭 | 버린 길 |
|---|---|---|
| 레시피를 새로 만들지 않음 | 짧은 녹취록에서 이미 12/12. 둘로 나누면 디자인 · 템플릿 고침을 두 번 해야 함 | `회의록만들기` 레시피 |
| 녹음 규칙은 첨부 안내 글에 넣음 | 레시피 글이 상한(4,000자)에 거의 찼고, 녹음이 없을 때 글이 바뀌면 지금 결과가 흔들림 | SKILL.md 에 줄 더하기 |
| 메모는 질문 전에 프로그램이 만듦 | 모델이 도구로 부르게 하면 안 부르거나 일부만 읽음. 시간 상한 180초와도 부딪힘 | `read_recording` 도구 |
| 메모가 있어도 원래 글은 그대로 둠 | 근거 번호를 눌렀을 때 들은 말을 보이고, 값을 견주는 데 씀 | 메모만 남기기 |
| 한 번에 읽는 글 상한(8,000자)은 올리지 않음 | 한 시간이면 2만 자가 넘어 몇 배로 올려야 하고, 앞뒤만 보고 가운데를 흘릴 수 있음. 실제로 비교는 안 했으므로 T009 에서 한 번 재 봄 | 상한만 올리기 |
| UNI-INDEX 의 자르기 프로그램을 그대로 부름 | 조용한 곳에서 28초씩 자르는 방법이 이미 시험됨. 길게 보내면 문장을 건너뛰는 일이 있었음 | 새로 만들기 |
| 재생은 브라우저의 원래 파일로 | 서버에 녹음을 남기지 않아도 됨 | 서버에 보관하고 재생 표 쓰기(DA-024) |
| 누가 말했는지 나누지 않음 | 모델을 하나 더 들이고 라이선스를 살펴야 함. 이것 없이도 결정 · 할 일은 뽑힘 | 화자 분리 |

**미리 확인할 것 (T003)**: 사람 목소리 회의에서 받아쓰기가 쓸 만한지. 지난 측정은 모두 기계 목소리였다. 이름과 숫자를 절반 넘게 틀리면 US3 을 P1 로 올린다.

## Phase 1: Design

### 설정

```toml
# 음성 파일로 문서 만들기 (DA-047) — 켜기 전에 받아쓰기 서버를 띄움 (말로 입력하기와 같은 서버)
[web.recording]
enabled = false
worker_python = "../UNI-INDEX/.venv_worker/bin/python"   # 자르는 프로그램을 돌릴 파이썬 (deepagent 에는 numpy 가 없음)
worker = "../UNI-INDEX/worker/uni_av_worker.py"
ffmpeg = ""                    # '/opt/homebrew/bin/ffmpeg'
url = "http://127.0.0.1:8092/v1/audio/transcriptions"    # 이 컴퓨터나 사내 주소만
model = "whisper-large-v3-turbo"
language = "ko"                # 비우면 조각마다 알아냄
max_min = 180                  # 이보다 길면 받지 않음 (5 ~ 300)
max_mb = 500
piece_timeout_sec = 120        # 28초 조각 하나를 기다리는 시간
notes_timeout_sec = 1200       # 끝까지 읽는 시간 상한. [agent].time_budget_sec 에는 넣지 않음
part_chars = 6000              # 한 번에 읽는 글자 수 (1000 ~ 8000)
```

### 웹 길

| 길 | 하는 일 |
|---|---|
| `POST /api/recordings` | 파일을 받고 바로 `{"key": "t_…", "state": "waiting"}`. 받아쓰기는 뒤에서 |
| `GET /api/recordings/{key}` | `{"state": "waiting · listening · ready · failed", "done_sec", "total_sec", "chars", "warnings", "reason"}`. 화면이 1초마다 물음 |
| `GET /api/recordings/{key}/text` | `{"rows": [{"start_ms", "text", "is_unsure"}]}` |
| `PUT /api/recordings/{key}/text` | `{"rows": [{"index", "text"}]}` 또는 `{"replace": {"from", "to"}}` → 바뀐 줄 수. 메모는 버림 |
| `DELETE /api/attachments/{key}` | 지금 길 그대로. 받아쓰는 중이면 멈추고 지움 |

`ready` 가 된 번호표는 문서와 똑같이 `attachments` 로 보낸다. `listening` 인 것을 보내면 409 로 거절한다.

### 메모 만들기 (`notes.py`)

1. 줄을 자르지 않고 6,000자씩 나눈다. 앞 구간의 마지막 3줄을 겹쳐 준다(말이 걸쳐 있을 때).
2. 구간마다 모델을 한 번 부른다. 생각은 끄고, 한 줄에 JSON 하나씩 받는다(끝이 잘려도 앞줄은 살림). 시각은 모델에 묻지 않고 들은 말이 있는 줄에서 찾는다.
   `{"kind": "decision", "text": "백업 장비 교체", "who": "", "due": "", "quote": "교체를 하기로 했고"}`
3. 코드가 거른다: `quote` 가 그 구간에 없으면 버림, 갈래가 정한 다섯이 아니면 버림, 겹친 부분의 같은 줄은 하나로.
4. 형식이 틀리거나 서버가 답하지 않으면 한 번 더 부른다. 또 실패하면 그 시간대를 `missed` 에 적고 다음으로 간다. 절반 넘게 실패하면 문서를 만들지 않고 알린다.
5. 갈래마다 모아 시각 차례로 적는다. 8,000자를 넘으면 논의를 뒤에서부터가 아니라 **구간마다 고르게** 줄인다. 결정 · 할 일 · 숫자만으로 넘으면 상한을 12,000자까지 늘리고, 그래도 넘으면 나눠 만들라고 알린다.
   - 긴 녹음이 여럿이면 모두 합쳐 8,000자를 구간 수대로 나눈다(하나에 적어도 2,000자). 진행도 하나로 이어 센다(3 / 11).
   - 메모로 문서를 쓸 때는 한 번에 쓰는 상한을 2,000토큰에서 6,000토큰으로, 시간 상한을 180초에서 360초로 늘린다. 실제 2시간 32분 회의의 회의록이 2,000토큰에서 끊겨 저장되지 않았다. 근거 번호도 문장마다가 아니라 소제목마다 한 번만 붙인다.
6. 나중에 뒤집힌 결정은 둘 다 남기고 시각을 적는다. "뒤에 말한 것이 앞의 것을 바꾼다"는 안내를 함께 준다.

### 녹음일 때의 안내 글 (첨부 메시지에 붙음)

- 회의 녹음을 받아쓴 글(또는 그 메모)이다. 녹음에 없는 내용은 채우지 않는다. 이 규칙이 레시피의 다른 말보다 먼저다.
- 하지 않기로 한 일은 하지 않기로 했다고 적는다.
- 담당과 기한을 말하지 않았으면 `[확인 필요]`. 누가 한 말인지는 적지 않는다.
- 회의 날짜: (찾았으면 그 날짜, 아니면 "모름")

### 값 견주기 (`check.py`)

- 저장할 글의 "결정", "할 일"이 든 항목과 표에서 날짜 · 금액 · 건수를 찾는다.
- `spoken.py` 로 들은 말을 숫자로 바꾼 것 가운데 같은 값이 있는지 본다. `da_tool_extract/normalize.py` 의 날짜 · 금액 읽기 규칙을 본뜨되, 묶음끼리 서로 부르지 않게 따로 둔다.
- 없으면 그 값을 `[확인 필요]` 로 바꾸고 승인 카드에 `들은 말과 달라 바꿈: 1월 12일` 이라고 적는다.
- "이월"은 2월과 "넘김" 두 가지 뜻이 있다. 바로 뒤에 날짜가 오면 2월로 본다.
- 값이 녹음 어딘가에 있기만 하면 통과하므로 **다른 일의 날짜를 잘못 붙인 것은 못 잡는다.** SC-002 로 따로 센다.

### 확인 절차 (quickstart)

1. 받아쓰기 서버를 켜고 `[web.recording].enabled = true`, `deepagent doctor` 에서 "녹음 붙이기"가 정상인지 본다.
2. 웹 화면에서 2분짜리 녹음을 붙이고 "이 녹음으로 회의록 만들어줘".
3. 48분 녹취록을 `.txt` 로 붙여 같은 부탁. 진행 줄에 구간 수가 보이고 핵심 항목 12개가 담기는지 본다.

### 조용하다가 말이 시작되는 조각

28초 조각의 앞부분이 조용하면 받아쓰기 모델이 지어낸 인사말로 답하고, 그 조각이 통째로 버려진다. 실제 녹음에서 진짜 말 13초가 이렇게 빠졌다.
말소리 크기가 있는데 글이 없으면 조각을 반으로 나눠 한 번만 다시 듣는다(`listener.py`).

### 글로 된 녹취록

클로바노트처럼 `참석자 1 00:01` 이 줄마다 따로 있는 것과 `13:31:40 --> 13:31:42` 꼴의 자막도 알아본다. 그 밖에 `.txt` 녹취록은 줄 앞에 `[03:10]` · `03:10` 같은 시각이 다섯 줄 이상 있으면 녹음으로 본다. 그 밖의 글 파일은 US5 전까지 지금처럼 다룬다.

## Complexity Tracking

| 더한 것 | 왜 필요한가 | 더 간단한 길을 버린 까닭 |
|---|---|---|
| 새 패키지 `da_recording` | 받아쓰기 · 메모 · 견주기가 웹과 떨어져 시험되어야 함 | `web/` 에 모두 넣으면 나중에 명령줄 · 예약 실행에서 쓸 수 없음 |
| 뒤에서 도는 받아쓰기와 진행 묻기 | 한 시간 녹음은 몇 분 걸림. 지금 첨부처럼 한 번의 요청으로 기다리면 끊기기 쉬움 | 요청 하나로 기다리기 |

## 위험과 대책

| 위험 | 대책 |
|---|---|
| 사람 목소리에서 받아쓰기가 많이 틀림 | T003 에서 먼저 봄. US3(듣고 고치기) |
| 메모를 뽑을 때 결정을 빠뜨림 | 구간을 겹치고, SC-001 을 구간 크기 3,000 · 6,000자로 견줌(T009) |
| 모델 · 받아쓰기 · 그림이 함께 메모리를 씀 | 받아쓰기가 끝난 뒤에 메모를 만듦. 그림은 DA-045 가 메모리를 먼저 봄 |
| 지어낸 글("시청해 주셔서 감사합니다") | `web/voice.py` 의 거르기 규칙을 `da_recording` 으로 옮겨 함께 씀 |
| 녹음 파일이 남음 | 끝 · 실패 · 멈춤 · 서버 종료마다 지우고, 켤 때 하루 지난 것을 치움. SC-005 로 확인 |
| `문서초안작성` 을 고치는 다른 작업과 부딪힘 | SKILL.md 를 고치지 않음. 첨부 안내 글만 고침 |
