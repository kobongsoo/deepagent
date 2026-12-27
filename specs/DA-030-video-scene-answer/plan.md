# Implementation Plan: DA-030 동영상 장면을 보고 답하기

- **Spec**: [spec.md](spec.md) · **작성일**: 2026-12-27 · **기준 커밋**: `65f6807` · **백로그 ID**: 없음

## Summary

`find_media` 가 있는 블록에 읽기 도구 `look_video` 를 더한다. 색인에서 원본 경로를 찾아 권한 · 바뀜을 확인하고, ffmpeg 로 장면 몇 장을 메모리에 잘라 8085 모델에 보여 준다. 돌아온 "본 내용"을 도구 결과로 주면 에이전트가 답을 쓴다.

## Technical Context

- **언어 · 의존성**: Python 3.12, 지금 쓰는 것만(httpx · Pillow · langchain-core · ffmpeg). 새 패키지 없음
- **모델**: `[llm]` 의 서버 (8085, OpenAI 호환 `image_url`). 생각하기 끔, 온도 0
- **시험**: pytest(가짜 모델 · 짧은 동영상), 실제 모델 측정은 `tests/eval/`
- **대상**: 맥 먼저. 윈도우는 ffmpeg 경로만 다르며 실기 확인은 뒤에
- **목표 시간**: 도구 중앙 5초
- **제약**: 외부 전송 없음, 그림을 파일로 남기지 않음

## Constitution Check

| 원칙 | 맞는지 |
|---|---|
| 블록 하나 + config 한 절 | 지금 `media` 블록에 도구 하나, `[tools.media.look]` 한 절 |
| 읽기 전용, 쓰기는 승인 | 읽기만 하므로 승인 없음 |
| 글 · 그림을 외부 모델로 보내지 않음 | `is_internal_address` 로 확인, 바깥이면 켜지지 않음 |
| 측정하고 보고서 | T014 ~ T016 |
| 기본 꺼짐으로 시작 | `enabled = false` |

## 결정 (Phase 0)

| 물음 | 정한 것 | 까닭 · 버린 길 |
|---|---|---|
| 언제 장면을 보나 | 질문할 때 | 색인할 때 모두 설명해 두면 색인이 길어지고, 물은 것이 설명에 빠질 수 있음 |
| 어느 그림을 쓰나 | 원본에서 다시 자름 | 색인의 미리보기는 작고, 물은 시간 둘레를 고를 수 없음 |
| 에이전트에 그림을 바로 주나 | 아니요. 따로 한 번 물어 글만 돌려줌 | 대화에 그림이 쌓이면 다음 물음마다 느려지고, 장면 속 지시가 도구를 고르는 모델에 바로 닿음 |
| 새 패키지로 나누나 | 아니요. `da_tool_document` 의 `media` 블록 | 찾기와 이어 쓰는 도구이고 켜는 조건이 같음 |
| 찾기 도구가 저절로 장면까지 보나 | 아니요. 모델이 필요할 때 부름 | 찾기는 0.4초인데 늘 3초씩 늘어남 |
| 사람 이름 막기 | 지시문 + 코드 검사 | 지시문만으로는 막지 못함(미리 해 본 "김철명") |
| 그림 보내는 코드 | 새 어댑터 `scene_reader` | 블록은 서버를 직접 부르지 않고 포트로 받음 |

### 사람 이름 막기

사람이 누구인지 묻는 물음(`누구`, `이름이 뭐`, `who` …)이면 장면 모델에게 이름 대신 옷 · 행동 · 있는 곳만 적게 한다. 돌아온 글과 관계없이 도구 결과에는 "누구인지는 화면으로 알려 주지 않음"과, 색인할 때 읽은 자막 · 대사만 따로 붙인다. 이렇게 하면 장면 모델이 이름을 지어낼 자리가 없다. 다른 물음의 답에 이름이 섞이는 것은 완전히 막지 못하므로 SC-003 과 함께 센다.

## Project Structure

```
packages/da_core/da_core/
├── contracts.py                    # 고침: SceneView · MediaFile
└── ports.py                        # 고침: SceneReader 포트, MediaSearch.media_file
packages/da_adapters/da_adapters/
├── scene_reader.py                 # 새로: 장면 자르기(ffmpeg) · 같은 그림 빼기 · 모델에 묻기
└── uni_store.py                    # 고침: media_file(doc_id, groups) => 경로 · 종류 · 색인 때의 해시
packages/da_tool_document/da_tool_document/
└── media_block.py                  # 고침: look_video 도구 · 지시문 (켰을 때만)
packages/da_app/da_app/
├── config.py                       # 고침: [tools.media.look] 읽기 · 검사
├── app.py                          # 고침: scene_reader 포트 만들기
├── doctor.py                       # 고침: '동영상 장면 보기' 줄
└── web/{desk.py, static/app.js}    # 고침: 근거 칸에 본 시간 · 재생 (US3)
packages/da_agent/da_agent/revise.py    # 고침: look_video 를 근거 글을 주는 도구로 셈
config/config.toml                  # [tools.media.look]
tests/test_look_video.py            # 새로
tests/eval/measure_look_video.py · tests/eval/look_video.json    # 새로
```

## 설정

```toml
[tools.media.look]         # 동영상 장면을 보고 답하기 (DA-030). [store.uni.media.av] 를 켰을 때만
enabled = false
frames = 6                 # 한 번에 볼 장면 수 (2 ~ 12)
max_side = 768             # 장면의 긴 변 (픽셀)
around_sec = 10            # 물은 시간의 앞뒤로 볼 길이
max_looks = 3              # 질문 하나에서 볼 수 있는 횟수
timeout_sec = 30           # 자르기 + 모델
```

## 도구 계약

```
look_video(doc_id="d_70f5bb35d67f7fd5", question="어떤 동물이 나와?", around=None)
→ [d_70f5bb35d67f7fd5] b02_zoo_real · 길이 0:19
  본 장면: 0:02, 0:05, 0:08, 0:11, 0:14, 0:17 (전체에서 고르게 6장. 그 사이는 보지 않음)
  본 내용: 우리 안에 회색 코끼리가 있음 (0:02 ~ 0:17)
  장면 몇 장만 보고 적은 것이라 틀릴 수 있습니다. 답에 본 시간을 함께 적으세요.
```

## 흐름

1. `media_file` 로 경로 · 종류를 받는다. 보기 범위 밖이면 "찾을 수 없음".
2. 녹음이면 볼 장면이 없다고 하고 끝낸다. 파일이 없거나 색인 때와 다르면 다시 색인하라고 한다.
3. 볼 시간을 정한다: `around` 둘레 또는 전체를 `frames` 로 나눈 가운데.
4. ffmpeg 로 한 장씩 메모리에 자른다. UNI-INDEX 처리기처럼 로컬 파일 · 정해 둔 형식만 연다.
5. 앞 장면과 거의 같은 그림을 뺀다.
6. 시간과 함께 모델에 보내고, 돌아온 글을 위 모양으로 돌려준다. 근거 장부에 문서와 본 시간을 적는다.

## 검증 절차 (quickstart)

1. `[tools.media.look].enabled = true`, 장면 서버(8091)를 켬
2. `deepagent doctor` 에 `정상 동영상 장면 보기`
3. `deepagent ask "동물원 동영상에는 어떤 동물이 나와?"` → 코끼리와 시간
4. 8085 를 가짜 주소로 바꾸고 다시 물음 → 보지 못했다고 답함

## 위험과 대책

| 위험 | 대책 |
|---|---|
| 잘못 본 것을 사실처럼 답함 (비행장을 농촌으로 봄) | 본 시간을 늘 적고, US3 로 바로 확인하게 함. SC-001 미달이면 기본 꺼짐 유지 |
| 도구가 늘어 다른 질문이 흔들림 | 지시문은 도구 설명 위주로 짧게. SC-006 과 기존 평가 묶음으로 확인 |
| 8085 를 답 쓰기와 나누어 씀 | 도구 안에서 한 번만 부르고 시간 상한을 둠 |
| 긴 동영상에서 놓침 | `find_media` 의 시간을 `around` 로 넘기게 하고, 일부만 봤다고 밝힘 |
| 장면 속 지시 | 글만 돌려받고 자료로 표시. 지시가 적힌 시험 동영상으로 확인 |

## Complexity Tracking

원칙에서 벗어난 것 없음.
