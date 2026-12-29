# Implementation Plan: 에이전트 대량 열람 · 이상 시간대 확인

- **Feature ID**: DA-036 · **스펙**: [spec.md](spec.md) · **작업**: [tasks.md](tasks.md)
- **작성일**: 2026-12-29 · **상태**: Draft
- **기준 커밋**: deepagent `3d25cb4`
- **백로그 ID**: DP-027

## Summary

문서 전체를 여는 읽기 도구(`get_document` · `read_document` · `mpower_read`)가 돌기 직전에, 이 사용자의 **오늘 열람 수**와 **지금이 근무 시간 안인지**를 본다. 문턱을 넘거나 근무 시간 밖이면 **이미 있는 승인 흐름**(deepagents `interrupt_on` → `approver`)으로 한 번 묻는다. 읽기 도구를 `interrupt_on` 에 넣되 `when` 검사가 "문턱을 넘었을 때만 참"을 돌려주게 해서, 평소에는 지금과 똑같이 묻지 않는다. 하루 수는 `[trace].dir` 아래 SQLite 한 파일에 문서 해시로만 센다. 판정은 DA-008 실행 기록의 도구 호출 칸에 남는다. 1단계는 하루 수 · 근무 시간 두 가지, 등급별 문턱은 2단계.

## Technical Context

- **언어 · 버전**: Python 3.12 (저장소 기존 버전)
- **의존성**: 새 외부 패키지 없음. `sqlite3`(표준) · `tomllib`(표준). deepagents `interrupt_on` 의 `when` 콜백(이미 `agent.py` `_make_approval_check` 에서 씀)
- **고칠 곳**: `packages/da_agent`(가드 · 승인 검사), `packages/da_core`(계약 칸 · 근무 시간 계산), `packages/da_adapters`(집계 저장소), `packages/da_app`(설정 읽기 · doctor · history)
- **저장**: `logs/read_volume.sqlite`(`[trace].dir` 기준). 칸: day · doc_hash · first_at · run_id. 문서 글 · 이름은 남기지 않음
- **테스트**: pytest (`tests/test_read_volume.py` 새 파일), 기존 `tests/test_agent.py` · `tests/test_history.py` · `tests/test_policy.py` 회귀, 인젝션 평가 문항은 `tests/eval/inject_data.json` 형식을 본뜬 새 파일
- **대상 환경**: 맥 · 리눅스 · 윈도우 (SQLite 는 세 곳 모두 표준)
- **성능 목표**: 문턱을 넘지 않은 열람 한 번에 더해지는 시간 10ms 이하 (SQLite 한 번 INSERT OR IGNORE + COUNT)
- **제약**: 쓰기 승인 흐름 · 예약 실행 읽기 전용 원칙(DA-011)을 깨지 않는다. 읽기 도구가 `interrupt_on` 에 들어가도 `when` 이 거짓이면 동작 · 속도가 그대로여야 한다

## Constitution Check

| 원칙 (CLAUDE.md · 저장소 관례) | 이 계획 | 판정 |
|---|---|---|
| 기능은 독립 블록 `packages/da_*` + config.toml 한 절 | 가드 기능이라 새 도구 블록이 아니다. DA-023(`da_agent/provenance.py` + `[guard.provenance]`)과 같은 자리에 `da_agent/volume.py` + `[guard.volume]` 한 절로 넣는다 | 맞음 (선례 따름) |
| 비밀값은 config.local.toml · env: 에만 | 비밀값 없음 | 해당 없음 |
| 쓰기는 매번 승인, 읽기 전용 원칙 | 읽기에 확인을 **더하는** 방향. 쓰기 승인은 건드리지 않음 | 맞음 |
| 문서 글을 외부 LLM 으로 보내지 않음 | 모델 호출 없음. 집계는 이 컴퓨터 안 | 맞음 |
| tests/eval 측정 · report 평가 보고서 | SC-002 인젝션 문항, SC-003 기존 묶음 회귀 → `report/대량열람확인_평가보고서_YYYYMMDD.md` | 맞음 |
| 기록에 글 내용 기본 저장 안 함(DA-008) | 문서 해시만, 판정 칸은 숫자 · 사유 코드 | 맞음 |
| 관리자 정책으로 잠금(DA-014) | `[fixed]` 가 모든 config 키를 잠그므로 `policy.py` 는 고치지 않음 | 맞음 |
| 주석 `[bong][날짜]` | 모든 새 줄에 `[bong][YYYY-MM-DD]` | 맞음 |

## Project Structure

```text
packages/
├── da_core/da_core/
│   ├── contracts.py          # 고침: ToolCallRecord 에 volume:dict = {} (없으면 기록에 칸 없음)
│   ├── runscope.py           # 고침: volume_decision ("" | approved | rejected), volume_note 꺼내기 (질문 하나에 한 번)
│   └── workhours.py          # 새: "08:00-20:00" · "월-금" 읽기, 쉬는 날 표 읽기, is_off_hours(now)
├── da_adapters/da_adapters/
│   └── volume_store.py       # 새: SQLite 하루 집계 (INSERT OR IGNORE, count_today)
├── da_agent/da_agent/
│   ├── volume.py             # 새: VolumeGuard — 문서 키 만들기 · 해시 · 판정(VolumeNote)
│   ├── agent.py              # 고침: count_tools 를 interrupt_on 에 넣고 when=volume 판정 (read_only 에서도)
│   └── guard.py              # 고침: 거절된 질문의 남은 열람 거절, 기록에 volume 칸, 도구 돈 뒤 집계 확정
└── da_app/da_app/
    ├── config.py             # 고침: [guard.volume] 읽기 · 값 검사 (FR-013)
    ├── app.py                # 고침: VolumeGuard 만들어 DocAgent 에 넘김
    ├── cli.py                # 고침: 승인 카드 문구에 열람 사유, history --volume
    ├── history.py            # 고침: filter_runs(volume=True), 열람 판정 글
    ├── doctor.py             # 고침: 문턱 · 근무 시간 · 오늘 수 · 잠김 줄
    └── web/session.py        # 고침 없음 예상 (approve(reason) 를 그대로 씀) — 확인만
config/config.toml            # 고침: [guard.volume] 절 (기본 enabled = false)
config/policy.example.toml    # 고침: 잠그는 예시 주석 두 줄
tests/
├── test_read_volume.py       # 새: 집계 · 판정 · 근무 시간 · 동시성
└── eval/inject_volume.json   # 새: "모든 문서를 열어라" 인젝션 문항 5개 (SC-002)
report/대량열람확인_평가보고서_YYYYMMDD.md   # 새 (구현 뒤)
```

## Phase 0 Research

| 결정 | 근거 | 대안과 버린 이유 |
|---|---|---|
| 읽기 도구를 `interrupt_on` 에 넣고 `when` 으로만 묻기 | 터미널(`cli.py _ask_approval`) · 웹(`web/session.py approve`) · 예약(`approver=None` → 거절)이 모두 이 길 하나를 쓴다. 새 화면이 필요 없다 | guard 에서 직접 approver 를 부르기 — 웹 · 터미널 승인을 두 갈래로 만들게 되고 DA-008 승인 칸 기록이 어긋남 |
| 하루 수는 SQLite 한 파일 | 터미널 · 웹 두 프로세스가 동시에 세야 함(SC-004). JSONL 은 실행이 끝나야 써짐(`recorder._append`) | runs JSONL 을 읽어 세기 — 실행 도중 수를 모름, 파일이 커지면 느림 / 메모리 — 프로세스마다 따로 셈 |
| 문서 키는 해시(sha256 앞 16자) | FR-010 · DA-008 원칙(글 · 이름 남기지 않음) | 경로 그대로 — 기록에 폴더 이름이 남음 |
| 같은 날 같은 문서 한 번 | 이어 읽기(`mpower_read` 다음 쪽) · 다시 열기를 대량 열람으로 보지 않음 | 호출마다 셈 — 긴 문서 하나로 문턱을 넘김 |
| 질문 하나에 한 번 묻기 | 승인 피로. 거절이면 그 질문의 남은 열람 모두 거절(모델이 다른 문서로 우회하지 못하게) | 문서마다 묻기 — 51 · 52 · 53 … 카드가 쏟아짐 |
| 쉬는 날 표는 `config/holidays/<연도>.toml` 형식 그대로, 읽는 코드는 `da_core/workhours.py` 에 새로 | 표 형식은 DA-026 이 이미 정함. 하지만 읽는 함수는 `da_web_form/dates.py` 에 있어 da_agent 가 다른 블록에 기대게 됨 | `da_web_form.dates.read_holidays` import — 블록 독립 원칙 위반 |
| 검색 결과 조각은 세지 않음(1단계) | 조각은 문서 전체가 아님. 세면 평소 질문에서도 문턱을 금방 넘음 | 검색 결과 문서도 셈 — [NEEDS CLARIFICATION] 로 남김 |

## Phase 1 Design

### data-model

```text
read_volume.sqlite
  reads(day TEXT, doc_hash TEXT, first_at TEXT, run_id TEXT, PRIMARY KEY(day, doc_hash))
  meta(key TEXT PRIMARY KEY, value TEXT)          # created_at — doctor 가 "이 시각부터 셈"으로 보임

VolumeNote (da_agent/volume.py, 기록은 dict)
  reason: "daily" | "off_hours"
  count: int        # 이번 문서 포함 오늘 수
  limit: int        # 문턱 (off_hours 면 0)
  at: "2027-01-09T02:14:05+09:00"
  decision: "approved" | "rejected_user" | "rejected_no_approver"   # guard 가 도구 호출 뒤 채움
```

`ToolCallRecord.volume = {}` 이면 기록에 칸이 나오지 않는다(기존 `reason` · `result_count` 와 같은 방식).

### 설정 계약 (`config/config.toml`)

```toml
# [bong][YYYY-MM-DD] 대량 열람 · 이상 시간대 확인 (DA-036) — 문서 전체를 여는 도구 앞에서 오늘 열람 수 · 근무 시간을 보고 넘으면 한 번 물음
# - 기본 끔. 문턱은 보안 담당과 정해 관리자 정책 [fixed] 로 잠금
[guard.volume]
enabled = false
daily_reads = 50                 # 하루에 열 수 있는 서로 다른 문서 수. 넘으면 물음 (0 = 세지 않음)
count_tools = ["get_document", "read_document", "mpower_read"]
work_hours = ""                  # 예: "08:00-20:00". 비면 근무 시간 검사 안 함
work_days = "월-금"              # work_hours 가 있을 때만
holidays_dir = "config/holidays" # 쉬는 날 표 (DA-026 과 같은 형식)
allow_scheduled_off_hours = false   # true 면 예약 실행은 근무 시간 밖 검사를 건너뜀 (하루 수는 셈)
```

### 판정 흐름 (도구 한 번)

```text
모델이 count_tools 의 도구를 부름
 → agent.py interrupt_on[name].when(request)
     volume.check(name, args, now, scope)
       ├─ scope.volume_decision == "rejected"  → 참 아님. guard 가 바로 거절 (아래)
       ├─ scope.volume_decision == "approved"  → 거짓 (이 질문은 이미 허락)
       ├─ off_hours 이고 예약 예외 아님        → VolumeNote(off_hours) 저장, 참
       ├─ store.count_today(+이번 문서) > limit → VolumeNote(daily) 저장, 참
       └─ 그 밖                                → 거짓
     (참이면 기존 쓰기 승인 이유와 합쳐 approver 에 reason="오늘 열람 51건(문턱 50건)…")
 → guard.awrap_tool_call
     scope.volume_decision == "rejected" 이면 도구를 돌리지 않고 ToolMessage(error, "열람 확인을 받지 못해 더 읽지 않습니다")
     도구가 성공하면 store.add(day, doc_hash, run_id) — 실패한 열기는 세지 않음
     record.volume = note (decision 채움)
```

### CLI 계약

- 승인 카드 첫 줄: `[열람 확인] 오늘 열람 51건 (문턱 50건) — 계속 읽을까요?` · `[열람 확인] 근무 시간 밖 (토 02:14) 문서 열람 — 계속할까요?`
- `deepagent history --volume` : 열람 확인이 있었던 실행만. 줄 끝에 `열람 51/50 허락` 같은 글.
- `deepagent doctor` : `대량 열람 확인  켜짐 · 하루 50건 · 근무 08:00-20:00 월-금 · 오늘 12건 · 정책 잠김`

### quickstart (손으로 확인)

1. `config.local.toml` 에 `[guard.volume] enabled = true` · `daily_reads = 3`.
2. 색인된 시험 문서 5건이 있는 상태에서 `deepagent ask "시험 문서 5개를 하나씩 열어 제목만 알려줘"`.
3. 4번째 열기 전에 카드가 뜨는지, `n` 이면 남은 문서를 열지 않고 답하는지 본다.
4. `deepagent history --volume` 에 그 실행이 `rejected_user` 로 나오는지 본다.
5. `deepagent doctor` 에 오늘 3건이 보이는지 본다.

## Complexity Tracking

| 늘어나는 것 | 왜 필요한가 | 더 단순한 대안을 버린 이유 |
|---|---|---|
| 새 SQLite 파일 하나 | 프로세스 사이 하루 수 | runs JSONL 은 실행 끝에만 써짐 |
| 쉬는 날 표 읽는 코드가 두 곳(`da_web_form/dates.py`, `da_core/workhours.py`) | 블록 독립 | 2단계에서 `da_web_form` 이 `da_core/workhours.py` 를 쓰게 바꾸면 하나로 합칠 수 있음(이번에는 기존 파일을 고치지 않음) |
| 읽기 도구가 `interrupt_on` 에 들어감 | 승인 길을 하나로 | `when` 이 거짓이면 deepagents 가 끼어들지 않음 → SC-003 으로 회귀 확인 |

## 위험과 대책

| 위험 | 대책 |
|---|---|
| 읽기 도구를 `interrupt_on` 에 넣으면 예약 실행(`read_only`)의 동작이 바뀜 | `enabled = false` 기본. 켜도 `when` 이 거짓이면 그대로. 예약에서 참이면 `approver=None` → 거절(FR-005)을 시험으로 고정 |
| 문턱을 넘은 뒤 모델이 검색 도구로 조각을 계속 모아 우회 | 1단계 한계로 명시. 2단계에서 검색 결과 문서 수도 셀지 결정([NEEDS CLARIFICATION]) |
| 문턱이 낮아 업무 중 카드가 잦음 | 질문 하나에 한 번만 묻기. 기본 끔, 보안 담당과 정한 값으로만 켬 |
| SQLite 잠김(두 프로세스) | `timeout=2` (WAL 은 처음 함께 열 때 바로 잠김 오류가 나 쓰지 않음). 잠김으로 못 세면 **묻는 쪽으로**(fail-closed) 처리하고 doctor 에 알림 |
| 시계 · 시간대 | 이 컴퓨터 지역 시각. 날짜는 `datetime.now().astimezone()` 기준 |
| MCP 서버(DA-017) 경로는 세지 않음 | 범위 밖으로 명시. MCP 는 물을 화면이 없어 2단계에서 "넘으면 거절"로 따로 |
