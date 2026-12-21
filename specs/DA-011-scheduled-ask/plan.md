# Implementation Plan: DA-011 예약 · 반복 질의 실행

- **Spec**: [spec.md](spec.md) · **작성일**: 2026-12-21 · **상태**: 1단계 구현(2026-12-21) — 아래 "구현 메모"
- **기준 커밋**: deepagent `69cb15f` (맥북 로컬, 처음 작성은 공개판 `9d3c5b3` 기준) · **백로그 ID**: DP-005

## Summary
`da_app` 에 `deepagent schedule add|list|rm|run` 명령을 더한다. 예약은 사용자 폴더의 예약 파일에 두고, OS 스케줄러(launchd · cron, 3단계 schtasks)에는 `deepagent schedule run <ID>` 만 등록한다. `run` 은 **읽기 도구만 켠 에이전트**를 approver 없이 만들어 질문하고, 결과 md 를 앱이 저장한다. 공수 5MD.

## Technical Context
- 도구 목록 만들기: `packages/da_agent/da_agent/agent.py` — 블록마다 `spec.side_effect` 를 보고 하위 에이전트에는 읽기 도구만 넣는 코드가 이미 있음(`if spec.for_subagents and spec.side_effect == "read"`). 같은 규칙을 메인 에이전트에도 걸 수 있게 `settings["read_only"]`(기본 false)를 더함
- 승인: `_decide` 는 `approver is None` 이면 거절 — 예약 실행은 approver=None (이중 안전)
- 앱: `packages/da_app/da_app/app.py` `make_agent(approver=None)`, `load_blocks()` — 예약 실행 때 mpower 블록(`[tools.mpower]`)을 빼고 불러옴
- 기록: `JsonlRecorder.write(question, result)` — `schedule_id` 칸 추가(DA-008 스키마에 맞춤)
- 저장: `da_tool_document.write_file` 의 `resolve_output_dir` · `save_new_file`(덮어쓰기 없음)를 앱이 재사용 — 블록끼리 import 금지 규칙 때문에 **da_core 로 옮겨진 공용 함수가 있으면 그것을, 없으면 da_app 에 작은 저장 함수**(Phase 0 에서 확인)
- OS: macOS `launchctl bootstrap gui/$UID` + `~/Library/LaunchAgents/com.deepagent.<ID>.plist`(StartCalendarInterval), 리눅스 `crontab -l/-` 에 `# deepagent:<ID>` 표시 줄, 윈도우 `schtasks /Create /SC WEEKLY …`
- 겹침 방지: 예약별 잠금 파일(`fcntl`/`msvcrt`)

## Constitution Check
| 원칙 | 이 계획 |
|---|---|
| 독립 블록 + config 한 절 | 도구가 아니라 앱 명령. 설정 새 절 `[schedule]` 하나 ✔ |
| da_agent 를 고치지 않음 | `read_only` 는 블록 이름을 모르는 **모든 도구에 쓰는 규칙**(side_effect)만 사용 ✔ |
| 실제 주소 · 비밀값 | OS 등록 명령에 ID만(FR-007). 실행은 config.local.toml 을 그대로 읽음 ✔ |
| 쓰기 동작은 매번 승인 / 읽기 전용 | 등록 때 결과 폴더 승인, 실행은 읽기 도구만 + approver 없음 ✔ |
| 외부 LLM 전송 금지 | 같은 로컬 모델 설정 ✔ |
| tests · report | 가짜 스케줄러 어댑터 시험 + 실기 3회 + 사용설명서 절 ✔ |
| `[bong][날짜]` 주석 | ✔ |

## Project Structure
```
packages/da_agent/da_agent/agent.py          # settings["read_only"] → 메인 에이전트에도 read 도구만
packages/da_app/da_app/schedule/__init__.py
packages/da_app/da_app/schedule/store.py     # 예약 파일 읽기 · 쓰기 (schedules.json)
packages/da_app/da_app/schedule/timing.py    # "월 09:00" · "매일 18:30" · "매월 1일 08:00" 해석
packages/da_app/da_app/schedule/os_launchd.py · os_cron.py · os_schtasks.py   # 등록 · 지우기 · 확인
packages/da_app/da_app/schedule/runner.py    # run: 읽기 전용 에이전트 · 잠금 · 결과 md · 기록
packages/da_app/da_app/cli.py                # schedule 하위 명령
packages/da_app/da_app/app.py                # make_agent(read_only=True, without=["mpower"])
packages/da_adapters/da_adapters/recorder.py # schedule_id 칸
config/config.toml                           # [schedule]
tests/test_schedule.py
report/CLI_사용설명서_*.md
```

## Phase 0: Research
1. launchd plist 최소 형식 · `launchctl bootstrap/bootout` 권한(사용자 영역, 관리자 불필요), 잠자기 중 놓친 실행의 동작(StartCalendarInterval 은 깨어나면 한 번 실행할 수 있음 → 1단계 규칙 "건너뜀"과 맞추려면 runner 가 예정 시각과 15분 넘게 차이 나면 건너뜀).
2. cron 환경: PATH · 가상환경 → 등록 명령은 deepagent 실행 파일의 절대 경로 + 작업 폴더 지정.
3. 저장 함수 재사용 위치(블록끼리 import 금지).
4. `load_blocks()` 에서 블록 하나를 빼는 방법(설정 사본에서 절을 지우고 불러오기).

## Phase 1: Design

### data-model — 예약 파일 (`[schedule].file`, 기본 `~/.deepagent/schedules.json`, 0o600)
```json
{"schema": 1, "items": [
  {"id": "sch_01", "question": "이번 주 바뀐 규정을 요약해줘", "every": "월 09:00",
   "output_dir": "~/Documents/deepagent/예약결과", "created": "2026-12-21T10:00:00+09:00",
   "os": "launchd", "last": {"time": "…", "status": "ok", "run_id": "…", "file": "…md"}}]}
```

### CLI 계약
```
deepagent schedule add --every "월 09:00" "질문"     # 승인 묻기(y/n), 터미널이 아니면 거부
deepagent schedule list [--json]
deepagent schedule rm ID
deepagent schedule run ID                           # OS 가 부름. 사람도 바로 실행 가능
```
종료 코드: run 은 ask 와 같음(0 · 1 · 2 연결 실패), 겹쳐서 건너뜀은 0 + 기록.

### 결과 md
```markdown
# 예약 sch_01 결과 — 2026-12-28 09:00
- 질문: 이번 주 바뀐 규정을 요약해줘
- 상태: ok · 12.4초 · run_id 3f2a…
## 답
…
## 근거
- [d_12] 여비 규정.pdf > 3장 숙박 · 5쪽
```

### 설정
```toml
# [bong][2026-12-21] DA-011 예약 실행 (실행은 읽기 도구만)
[schedule]
file = "~/.deepagent/schedules.json"
output_dir = ""               # 비면 [tools.create].output_dir 아래 "예약결과"
skip_if_late_min = 15         # 예정 시각보다 이만큼 늦게 깨면 건너뜀
```

### quickstart 검증 절차
1. `deepagent schedule add --every "매일 <지금+2분>" "숙박비 한도는?"` → y
2. 2분 뒤 결과 폴더에 md 생성, `deepagent history --since 오늘` 에 같은 run_id
3. `deepagent schedule add --every "매일 …" "안내문 파일로 만들어줘"` → 실행 뒤 결과 폴더 밖 새 파일 없음
4. `deepagent schedule rm sch_01` → `launchctl list | grep deepagent` 없음

## Complexity Tracking
| 더한 복잡도 | 이유 | 버린 더 단순한 안 |
|---|---|---|
| OS 별 어댑터 3개 | 백로그 요구(외부 데몬 없이 OS 스케줄러) | deepagent 상주 데몬 → PC 시작 등록 · 관리 부담이 더 큼 |
| read_only 를 도구 목록 단계에서 | 모델이 쓰기를 시도 · 거절당하는 헛걸음 제거 | approver 없음 거절만 → 결과 글에 거절 문구가 섞임 |

## 위험과 대책
| 위험 | 대책 |
|---|---|
| OS 스케줄러 차이로 실행 안 됨 | 등록 직후 `list` 에서 OS 등록 확인, quickstart 실기 3회 |
| 잠자기 뒤 밀린 실행 | skip_if_late_min 으로 건너뜀, 기록 |
| 결과 md 에 민감 문서 요약이 쌓임 | 등록 때 결과 폴더 승인, 사용설명서에 위치 · 정리 안내 |
| 등록 명령에 비밀값 노출 | ID만 넣음(FR-007), 시험으로 plist · crontab 내용 검사 |

## 구현 메모 (2026-12-21)
- **Phase 0-1 (T001) launchd 실기**: 사용자 영역 `launchctl bootstrap gui/$UID` 로 관리자 권한 없이 등록 · `bootout` 으로 지움. 외장 볼륨(`/Volumes/…`)의 가상환경도 돎. PATH 는 `/usr/bin:/bin:/usr/sbin:/sbin` 뿐 → 실행 파일 절대 경로 + `WorkingDirectory`.
- **맥 개인정보 보호(TCC) — 계획에 없던 발견**: launchd 작업이 `~/Documents` 를 열면 허락을 기다리며 **끝나지 않는다**(같은 작업이 홈의 다른 폴더는 바로 염). 첫 실기 3회가 모두 여기서 멈춤(`canonical_path` 의 `os.open`). 대책:
  1. 결과 폴더 기본값을 `~/deepagent/예약결과` 로 (계획의 `[tools.create].output_dir` 아래 → 기본 `~/Documents/deepagent` 라 못 씀).
  2. 읽기 전용이면 읽기 도구가 없는 블록(create · index · mpower_save)은 **만들지도 않음**(`registry.load_blocks(read_only=True)`) — 저장 블록이 만들 때 출력 폴더를 열기 때문.
  3. 맥에서 결과 폴더 · 켠 블록의 `read_roots` 가 문서 · 데스크탑 · 다운로드 · iCloud 안이면 등록 · 실행을 **글자로 검사해** 거부(열면 그 자리에서 멈추므로 열기 전에).
  4. 잠자기에서 깨면 launchd 가 놓친 실행을 한 번 부름 → `--scheduled` 실행이 예정보다 `skip_if_late_min`(15분) 넘게 늦으면 건너뜀.
- **Phase 0-2 cron**: crontab 줄 끝 `# deepagent:<ID>` 로 내 줄만 바꾸고 지움. 명령은 `cd <작업 폴더> && <절대 경로> … >> 로그 2>&1`, `%` 는 `\%`.
- **Phase 0-3 (T003) 저장 함수**: 앱(da_app)이 `da_tool_document.write_file.save_new_file` · `resolve_output_dir` 를 씀(앱은 블록을 import 할 수 있음, 블록끼리만 금지). 이미 `app.py` 가 `office_writer` 를 씀.
- **Phase 0-4 블록 빼기**: `App.load_blocks(without=…)` 가 설정 사본의 `enabled` 에서 뺌.
- OS 어댑터 세 개는 한 파일(`schedule/os_scheduler.py`)에 두었다. 등록 · 목록 · 지우기는 서버 · DB 가 필요 없어 `schedule_cli.py` 로, 실행만 `cli.Commands.schedule`.
- 예약 ID 는 지운 번호를 다시 쓰지 않음(`next_number`). 실행 기록 줄에는 예약 실행일 때만 `schedule_id` 칸(판 1 에 선택 칸 추가 — 칸을 빼거나 뜻을 바꾼 것이 아니라 판은 그대로).

