# Implementation Plan: 근거 책갈피 (복구할 수 있는 맥락 줄이기)

- **Feature ID**: DA-041 · **스펙**: [spec.md](spec.md) · **작업**: [tasks.md](tasks.md)
- **작성일**: 2026-12-31 · **판**: v2 · **기준 커밋**: deepagent `3445315` · **백로그 ID**: DP-035
- **v2 바뀐 점**: 적용 범위 `scope`(all · recipe_long)와 '긴 조사' 판정(`long_chars` · researcher 호출) 추가, 실측 뒤 기본값 결정 규칙 확정(FR-010~012). 스펙: [spec-v2.md](spec-v2.md) · 작업: [tasks-v2.md](tasks-v2.md)

## Summary

`make_middleware` 가 돌려주는 `[guard, summarizer]` 사이에 `BookmarkMiddleware` 를 끼운다. 모델 호출 직전에 오래된 큰 읽기 도구 결과(ToolMessage)를 책갈피 줄로 바꾸고 원문은 실행 단위 메모리 보관소(`BookmarkStore`)에 둔다. 같은 보관소를 읽는 `load_evidence` 읽기 도구를 실행마다 만들어 주 에이전트와 researcher 에 준다. 인용 검사는 보관소의 원문도 근거로 본다. 설정은 `config.toml [agent.bookmark]` 한 절, 기본 꺼짐.

## Technical Context

- **언어 · 런타임**: Python 3.12, deepagents · langchain `AgentMiddleware`(이미 `SummarizationMiddleware` 를 씀)
- **바꾸는 곳**: `packages/da_agent/da_agent/agent.py`(미들웨어 조립 · 도구 목록 · 지시문 한 줄), `citation.py`(대조 근거에 보관 원문 포함), `packages/da_adapters/da_adapters/recorder.py`(통계 칸)
- **새 파일**: `packages/da_agent/da_agent/bookmark.py`
- **새 의존성**: 없음
- **보관소**: 실행 객체 안의 dict(디스크 · `StateBackend` 파일 시스템 · 세션 DB 에 쓰지 않음)
- **테스트**: pytest 단위 시험(가짜 메시지 목록) + `tests/eval` 긴 조사 측정(로컬 LLM)
- **성능 목표**: 미들웨어 처리 1ms 이하/호출(글자 수 비교와 dict 넣기만), 긴 조사에서 입력 토큰 감소
- **제약**: 기본 꺼짐. 꺼 두면 동작이 바이트 단위로 같아야 함(SC-005).

## Constitution Check

| 원칙 | 이 설계 |
|---|---|
| 독립 블록 + config.toml 한 절 | 에이전트 실행 단계 기능이라 `volume.py` · `hooks.py` 처럼 `da_agent` 안에 둔다. 설정은 `[agent.bookmark]` 한 절 ✅ (블록으로 빼면 실행 단위 보관소를 공유할 길이 없음 — Complexity Tracking) |
| 비밀값 | 없음 ✅ |
| 쓰기 승인 · 읽기 전용 | `load_evidence` 는 `side_effect="read"`, 이 실행의 메모리만 읽음 ✅ |
| 문서 글 외부 LLM 전송 금지 | 바뀌는 것 없음(같은 사내 모델) ✅ |
| 실행 기록에 글 미저장(DA-008) | 통계 숫자만 기록 ✅ |
| tests/eval · report | US3 실측 보고서 `specs/DA-041-evidence-bookmark/근거책갈피_평가보고서_YYYYMMDD.md` ✅ |
| 주석 `[bong][날짜]` | `[bong][2026-12-31] DA-041` ✅ |

## Project Structure

```
packages/da_agent/da_agent/
├── bookmark.py      # 새로: BookmarkStore, BookmarkMiddleware(before_model), make_load_evidence_tool(store), bookmark_line()
├── agent.py         # 고침: make_middleware → [guard, bookmark, summarizer] (켜졌을 때만), 도구 목록에 load_evidence,
│                    #       researcher subagent_tools 에도 추가, BOOKMARK_RULE 지시문 한 줄
├── citation.py      # 고침: 근거 글 모으는 곳에 store.originals() 포함
└── evidence_mark.py # 그대로 씀: neutralize() 로 책갈피 줄 이스케이프
packages/da_core/da_core/contracts.py      # 고침: AgentResult.bookmark = {"folded": n, "folded_chars": n, "loads": n} (없으면 칸 없음)
packages/da_adapters/da_adapters/recorder.py  # 고침: bookmark 칸 기록
config/config.toml                           # [agent.bookmark] enabled=false · scope="all" · long_chars=12000 · evict_chars=2000 · keep_recent=4 · tools=["search_docs","get_document","read_document","mpower_read","mpower_search"]
tests/
├── test_bookmark.py                         # 새로: 접기 · 되찾기 · 꺼짐 동일 · 레시피 · 이스케이프
tests/eval/
├── measure_long_research.py                 # 새로: 긴 조사 문항(문항당 문서 5건 이상) 측정, DA-040 calls 포함
└── long_research.json                       # 새로: 지어낸 계약서 · 규정 문서와 문항 20개
```

## Phase 0: Research

| 결정 | 근거 | 버린 대안 |
|---|---|---|
| 요약 앞단 미들웨어(before_model)로 메시지를 바꿈 | 요약 미들웨어가 같은 자리에서 동작 중. 상태의 메시지는 그대로 두고 모델에 보내는 목록만 바꾸면 세션 저장과 충돌 없음 | 도구 결과 자체를 처음부터 짧게(잘라내기) — 원문이 사라짐 |
| 보관 키 = 근거 번호(d_/f_/m_) | 인용 검사 · 근거 표지가 이미 이 번호 체계를 씀(논문은 새 ID를 만들어야 했음) | 새 bookmark ID — 인용 번호와 두 겹이 됨 |
| 보관소는 실행 단위 메모리 | 원문을 디스크에 남기지 않는 DA-008 원칙 | runs 폴더 파일 — 문서 글이 디스크에 남음 |
| 큰 결과만, 최근 N개 제외 | 논문의 0단계(모델 호출 없는 포인터화) 그대로, 최근 결과는 모델이 바로 봐야 함 | 모든 결과 접기 — 재조회 폭증 위험(2608.16370) |
| 하위 에이전트 가지 접기는 2단계 | deepagents task 결과 형식 확인 필요 | 1단계에 포함 |
| `scope = recipe_long` 은 실행 중 판정(누적 도구 결과 글자 수 · researcher 호출) | 질문을 보기 전에는 길어질지 모름. 미들웨어는 매 모델 호출 전에 돌므로 조건이 맞는 순간부터 접으면 됨 | 질문 글로 미리 분류 — 모델 호출이 더 듦 |
| 기본값은 실측 규칙으로 결정 | 사용자 확정: 정확도 · 시간 모두 좋아지면 전체, 정확도만 좋아지면 레시피 · 긴 조사만 | 일괄 켬 · 일괄 끔 |

## Phase 1: Design

### 책갈피 줄 형식

```
[근거 d_17 보관됨 — 3,812자 · 다시 보려면 load_evidence("d_17")]
[근거 d_3 · d_7 보관됨 — 6,120자 · 다시 보려면 load_evidence("d_3") 또는 load_evidence("d_7")]
[도구 결과 t_4 보관됨 — bash · 2,950자 · 다시 보려면 load_evidence("t_4")]
```

### 도구 계약

- `load_evidence(id: str) -> str` — side_effect `read`, for_subagents `True`
  - 있으면: 보관 원문(근거 표지 포함, 여러 번호가 든 결과면 그 번호의 조각)
  - 없으면: `"이 실행에 보관된 근거가 아닙니다: <id>. 필요하면 다시 검색하세요."`
- 지시문 한 줄(BOOKMARK_RULE): "'[근거 … 보관됨]' 줄의 내용이 필요하면 다시 검색하지 말고 load_evidence 로 원문을 보라. 인용은 원래 번호로 한다."

### data-model

```python
class BookmarkStore:
    items: dict[str, Bookmark]      # id → 원문
    folded: int; folded_chars: int; loads: int
    def put(self, ids:list[str], tool:str, text:str) -> str   # 책갈피 줄 반환
    def get(self, id:str) -> str | None
    def originals(self) -> dict[str, str]                       # 인용 검사용
```

### 적용 범위 판정 (BookmarkMiddleware.before_model)

```python
def is_active(settings, state, recipe) -> bool:
    if settings["scope"] == "all":
        return True
    # recipe_long
    if recipe is not None:
        return True
    tool_chars = sum(len(m.content) for m in state["messages"] if m.type == "tool")
    used_researcher = any(m.type == "tool" and m.name == "task" for m in state["messages"])
    return tool_chars > settings["long_chars"] or used_researcher
```

### 기본값 결정 규칙 (US3 보고서)

| 켬 vs 끔 (긴 조사 묶음) | 결정 |
|---|---|
| 정확도 좋아짐 · 시간 같거나 짧음 | `enabled = true · scope = "all"` |
| 정확도 좋아짐 · 시간 김(+1초 초과) | `enabled = true · scope = "recipe_long"` |
| 정확도 그대로 · 나빠짐 | `enabled = false` |

### quickstart

```bash
.venv/bin/python -m pytest tests/test_bookmark.py -q
# config.local.toml : [agent.bookmark] enabled = true
deepagent ask "작년 용역 계약 5건 금액 비교해줘" --json | jq '.bookmark, .citation_content'
.venv/bin/python tests/eval/measure_long_research.py --out /tmp/a.json          # 끔/켬 두 번
deepagent eval compare <끔> <켬>                                               # DA-040 재열람 칸
```

## Complexity Tracking

| 늘어나는 것 | 왜 | 단순한 안을 버린 까닭 |
|---|---|---|
| `da_agent` 안 새 모듈(블록 아님) | 미들웨어와 도구가 같은 실행 보관소를 나눠야 함 | 블록(ToolBlock)은 실행마다 새로 만들어지지 않아 보관소를 공유 못 함 |
| 새 측정 하나 | 기존 묶음은 문항이 짧아 요약까지 가지 않음 | 기존 묶음만으로는 효과가 0 으로 보임 |

## 위험과 대책

| 위험 | 대책 |
|---|---|
| 로컬 모델이 load_evidence 를 안 부르고 추측 | 지시문 규칙 + 답 전용 단계(rag_answer)는 보관 원문을 근거로 모으게 함. 측정에서 '접힌 근거 인용 · 미복구' 수를 따로 셈 |
| 호출 상한(max_tool_calls 10)에 load_evidence 가 걸림 | load_evidence 는 상한 계산에서 0.5회로 셀지 US3 실측 뒤 결정(1단계는 1회로 셈) |
| 꺼 둬도 동작이 바뀜 | 꺼지면 미들웨어 · 도구를 아예 넣지 않음 + SC-005 회귀 시험 |
| 근거 표지 위조(책갈피 줄 흉내) | 책갈피 줄은 프로그램이 만들고, 도구 결과 속 비슷한 글은 `neutralize` 로 이스케이프 |
