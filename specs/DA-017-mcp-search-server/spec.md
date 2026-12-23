# Feature Specification: 검색 · 근거 도구 MCP 서버 (읽기 전용)

- **Feature ID**: DA-017 · **폴더**: `deepagent/specs/DA-017-mcp-search-server/`
- **작성일**: 2026-12-23 · **상태**: 1단계 구현 끝 (2026-12-23, US1 ~ US3 · stdio). SC-001 ~ 005 충족 — 평가 보고서(공개하지 않음). 남은 것: 실제 사내 AI 클라이언트에 붙여 보기. 2단계(US4 HTTP · 토큰)는 2026-12-24 구현 · 컴퓨터 두 대로 확인
- **기준 커밋**: deepagent `9b6796d` (맥북 로컬, 커밋 안 된 DA-012 작업 포함 상태에서 확인)
- **백로그 ID**: DP-010
- **앞 단계**: [DA-001](../DA-001-agent-cli-rag/spec.md)(검색 · 근거) · [DA-008](../DA-008-run-history/spec.md)(실행 기록) · **함께 정할 것**: [DA-014](../DA-014-policy-lock/spec.md)(관리자 잠금 정책 — 병행 작성) · **함께 볼 문서**: [plan.md](plan.md) · [tasks.md](tasks.md)
- **입력(백로그 원문 요약)**: deepagent의 색인 검색(`search_docs` · `get_document`)과 `read_document` 를 MCP 서버로 내보내 사내 다른 AI 클라이언트 · 챗봇이 같은 색인과 권한 검사를 쓰게 한다. 읽기 도구만 노출하고 결과에 근거 ID를 붙인다. 근거: Glean MCP 서버(사용자 신분 실행 · 매 호출 ACL · 서버별 노출 도구 선택 · 활동 로그), Gemini Enterprise BYO-MCP, MS Copilot Cowork MCP 앱, goose(외부 에이전트를 MCP로 붙여 하위 에이전트처럼 사용). 기대 효과: mpower_rag · 허락된 사내 AI 클라이언트에서 deepagent 색인 재사용. 구현 방안: `deepagent mcp serve`(MCP Python SDK, streamable HTTP, 기본 127.0.0.1), side_effect=read 도구만, `[acl].groups` 그대로, 호출은 DA-008 기록, `config.toml [mcp_server]` host · port · tools · auth(env: 토큰). 공수 5MD. 선행: DP-011 관리자 정책과 함께 설계, 외부 AI 연결은 고객 허락.
- **검토 반영(2026-12-23, 조건부 권장)**: **1단계로 줄인다.**
  - deepagent 패키지에는 MCP 서버가 없다. MCP는 문서중앙화 커넥터 쪽(별도 저장소 `mpower-connector`, DA-005 · DA-007)에만 있다 → **이 스펙은 그것과 겹치지 않는다.** 그쪽은 "문서중앙화 서버의 문서를 사용자 권한으로 둘러보기"이고, 이쪽은 "deepagent가 만든 색인(MongoDB)을 찾고 근거 ID로 여는 것"이다. 문서중앙화 도구(`mpower_*`)는 이 서버에 내보내지 않는다.
  - 블록 규격(`ToolSpec.side_effect`)과 `load_blocks(read_only=True)`(DA-011)가 이미 있어 읽기 도구만 고르기는 쉽다. 그러나 **side_effect=read 이면서도 내보내면 위험한 도구**가 있다: `bash`(읽기 전용이지만 폴더 둘러보기), `read_document`(읽을 폴더 안의 아무 파일), `mpower_*`(브라우저 허락이 필요한 연결). 그래서 "read 이면 모두"가 아니라 **허용 목록**으로 정하고, 1단계 기본은 `search_docs` · `get_document` 두 개, `read_document` 는 설정으로만 켠다.
  - 1단계는 **stdio**(클라이언트가 이 컴퓨터에서 서버를 직접 띄움)만. streamable HTTP · 토큰 인증(`env:`)은 2단계.
  - 검색 범위(ACL 그룹)는 서버를 띄울 때 정하고 클라이언트가 바꿀 수 없다(지금 `BlockContext.groups` 와 같은 원칙).
  - **외부 LLM 전송 금지 원칙**: 검색 결과 글은 이 서버에 붙은 클라이언트의 모델로 넘어간다. 클라이언트가 어떤 모델을 쓰는지 deepagent는 알 수 없으므로, `allow_external_llm = false` 이면 관리자가 "붙일 클라이언트는 사내 모델만 쓴다"를 설정으로 확인해야 서버가 켜진다.
  - 노출 도구 제한 · 서버 켜기 금지는 DA-014 정책 파일로 잠글 수 있게 설정 키 이름을 맞춘다.
  - 공수 5MD → **1단계 3MD**(2단계 HTTP · 인증 2MD).

> 이 문서의 화면 예시는 모두 **구현 전에 쓴 예시**이며 실제 결과가 아니다.

## 1. 한눈에 보기

```
# 다른 AI 클라이언트(사내 모델을 쓰는 MCP 클라이언트)의 서버 설정
{"mcpServers": {"deepagent": {"command": "deepagent", "args": ["mcp", "serve", "--groups", "hr"]}}}

클라이언트 → search_docs {"query": "출장비 일비"}
← [d_3f2a…] 3.출장안내 · 제2장 > 제7조 (section_id=12)
   일비는 1일 …
클라이언트 → get_document {"doc_id": "d_3f2a…", "section_id": 12}
← 제7조 (일비) …

$ deepagent history --source mcp
2026-12-23 10:02  mcp  search_docs   근거 d_3f2a…  ok
```

## User Scenarios & Testing

### User Story 1 — 사내 AI 클라이언트가 deepagent 색인을 찾고 근거로 연다 (Priority: P1)
같은 컴퓨터의 MCP 클라이언트가 `deepagent mcp serve` 를 stdio로 띄우고, `search_docs` 로 찾은 조각을 근거 ID(`d_…`)와 함께 받고, `get_document` 로 그 근거의 원문을 연다. 결과 글의 모양은 deepagent CLI에서 에이전트가 받는 것과 같다.

**Why this priority**: 이 기능의 전부다. 다른 챗봇이 색인을 다시 만들지 않고 같은 검색 · 근거를 쓰는 최소 단위다.

**Independent Test**: 가짜 검색 포트(`doc_search`)를 넣은 서버를 MCP 파이썬 클라이언트로 stdio 연결 → `list_tools` 에 두 도구만, `search_docs` 결과에 `[d_…]` 근거 ID, `get_document` 가 같은 ID를 연다.

**Acceptance Scenarios**:
1. **Given** 색인된 규정 문서, **When** 클라이언트가 `search_docs {"query":"출장비 일비"}`, **Then** `[d_…] 제목 · 절 경로` 머리와 본문이 담긴 결과를 받는다(CLI 도구 결과와 같은 글).
2. **Given** 1의 결과, **When** `get_document {"doc_id":"d_…","section_id":12}`, **Then** 그 절 원문을 받는다.
3. **Given** 서버를 `--groups hr` 로 띄움, **When** `all` 그룹에만 있는 문서를 찾음, **Then** 그 문서는 나오지 않는다(클라이언트는 그룹을 바꿀 인자가 없다).
4. **Given** 검색 저장소(MongoDB)가 꺼져 있음, **When** `search_docs`, **Then** 도구 오류 결과("문서 검색을 쓸 수 없음")를 받고 서버는 계속 돈다.

### User Story 2 — 내보낼 도구와 서버 켜기를 설정으로 정한다 (Priority: P1)
관리자는 `[mcp_server]` 절에서 서버를 켤지, 어떤 도구를 내보낼지 정한다. 쓰기 · 외부 도구와 위험한 읽기 도구(`bash` · `mpower_*`)는 목록에 적어도 내보내지 않는다. `allow_external_llm = false` 인데 "클라이언트가 사내 모델만 쓴다" 확인이 없으면 서버가 켜지지 않는다.

**Why this priority**: 읽기 전용 · 외부 전송 금지 원칙을 지키는 장치라 P1 과 같이 나가야 한다.

**Independent Test**: 설정 조합별로 `deepagent mcp serve` 를 띄워 `list_tools` 결과 · 시작 거부 메시지를 확인(시험).

**Acceptance Scenarios**:
1. **Given** `[mcp_server].enabled = false`(기본), **When** `deepagent mcp serve`, **Then** "MCP 서버가 꺼져 있습니다([mcp_server].enabled)"로 종료 코드 1.
2. **Given** `tools = ["search_docs","get_document","create_document","bash"]`, **When** 시작, **Then** `create_document` · `bash` 는 내보내지 않고 시작 알림(stderr)에 "내보내지 않음: create_document(쓰기), bash(내보내기 금지 도구)"를 적는다.
3. **Given** `allow_external_llm = false`, `clients_internal_only = false`, **When** 시작, **Then** "검색 결과 글이 연결한 클라이언트의 모델로 넘어갑니다. 사내 모델만 쓰는 클라이언트라면 [mcp_server].clients_internal_only = true" 안내와 함께 시작하지 않는다.
4. **Given** DA-014 정책 파일이 `mcp_server.enabled = false` 로 잠금, **When** 사용자가 config.local.toml 에서 켬, **Then** 시작하지 않고 "정책으로 잠김"을 알린다(DA-014 구현 뒤).

### User Story 3 — MCP 호출도 실행 기록에 남는다 (Priority: P2)
MCP로 들어온 도구 호출마다 DA-008 실행 기록(`runs-날짜.jsonl`)에 한 줄이 남고, `deepagent history` 에서 출처 `mcp` 로 거를 수 있다. 글 내용은 지금처럼 `[trace].save_text = true` 일 때만 남는다.

**Why this priority**: 감사 대응에 필요하지만, 기록 없이도 P1 은 검증된다.

**Independent Test**: 가짜 클라이언트로 호출 3번 → 기록 3줄, `source=mcp`, 인자는 이름만(save_text=false), 근거 ID 목록 있음.

**Acceptance Scenarios**:
1. **Given** save_text=false, **When** `search_docs` 호출, **Then** 기록 줄에 도구 이름 · 인자 이름(`query`) · 근거 ID · 걸린 시간 · ok 가 있고 검색어 글은 없다.
2. **Given** 기록 폴더에 쓸 수 없음, **When** 호출, **Then** 결과는 정상으로 돌려주고 stderr 에 기록 실패만 알린다(지금 JsonlRecorder 와 같음).

### User Story 4 — 사내망 HTTP 연결과 토큰 인증 (Priority: P3, 2단계)
다른 컴퓨터의 사내 챗봇(mpower_rag 등)이 streamable HTTP 로 붙는다. 토큰은 `env:` 로만 받고, `host` 는 기본 127.0.0.1, 사설망 주소만 허용한다.

**Why this priority**: 여러 컴퓨터 연결은 인증 · 사용자 신분 문제가 따라와 1단계에서 뺀다.

**Independent Test**: 토큰 없이 요청 → 401, 맞는 토큰 → `list_tools`, 공인 IP `host` → 시작 거부.

### Edge Cases
- 클라이언트가 `top_k` 를 아주 크게 줌 → `[tools.rag].max_top_k` 상한을 그대로 쓴다.
- 클라이언트가 `f_…`(파일에서 바로 읽은 문서) ID로 `get_document` → 지금처럼 "read_document 로 여세요" 오류. `read_document` 를 안 내보냈으면 "이 서버에서는 열 수 없음".
- 같은 클라이언트가 짧은 시간에 호출을 많이 함 → `max_calls_per_minute` 를 넘으면 도구 오류로 돌려준다(GPU · 리랭커 서버 보호).
- 관련 판정 서버(jev) · 리랭커가 꺼져 있음 → 지금 블록처럼 걸러내기만 빠지고(degraded) 결과는 돌려준다. 결과 끝에 "빠진 기능: 관련 판정" 한 줄.
- stdio 서버는 클라이언트 프로세스와 같은 사용자로 돈다 → 이 컴퓨터 사용자가 볼 수 있는 색인 범위와 같다. 다른 사용자의 신분으로 실행하는 기능은 없다.
- 설정 파일에 실제 서버 주소가 없음(config.toml 예시 값) → `deepagent doctor` 와 같은 점검 실패 메시지로 시작하지 않는다.

## Requirements

### Functional Requirements
- **FR-001**: 사용자는 `deepagent mcp serve` 로 MCP 서버를 stdio 방식으로 띄울 수 있어야 한다.
- **FR-002**: 시스템은 `[mcp_server].tools` 허용 목록에 있고 `side_effect == "read"` 인 도구만 내보내야 하며, 내보내기 금지 도구(`bash` · `mpower_*`)는 목록에 있어도 내보내지 않아야 한다. 기본 목록은 `search_docs` · `get_document`.
- **FR-003**: 시스템은 내보낸 도구의 결과 글을 deepagent 에이전트가 받는 것과 같은 모양(근거 ID `[d_…]` · 제목 · 절 경로 포함)으로 돌려줘야 한다.
- **FR-004**: 시스템은 검색 범위(ACL 그룹)를 서버 시작 때 `--groups` 또는 `[acl].groups` 로 정하고, 클라이언트가 바꿀 수 있는 인자를 두지 않아야 한다.
- **FR-005**: 시스템은 `[mcp_server].enabled = false`(기본)이면 시작하지 않아야 한다.
- **FR-006**: 시스템은 `allow_external_llm = false` 이고 `[mcp_server].clients_internal_only = true` 가 아니면 시작하지 않고 이유를 알려야 한다.
- **FR-007**: 시스템은 MCP 도구 호출마다 실행 기록(DA-008)에 출처 `mcp` 와 함께 한 줄을 남겨야 하며, 글 저장은 `[trace].save_text` 를 따라야 한다.
- **FR-008**: 시스템은 분당 호출 수 상한(`max_calls_per_minute`)을 넘는 호출을 도구 오류로 돌려줘야 한다.
- **FR-009**: 사용자는 `deepagent history --source mcp` 로 MCP 호출 기록만 볼 수 있어야 한다.
- **FR-010**: 시스템은 시작할 때 내보낸 도구 · 내보내지 않은 도구와 이유 · 검색 범위를 stderr 에 알려야 한다(stdout 은 MCP 통신용).
- **FR-011**(2단계): 시스템은 streamable HTTP 방식을 지원하고, 토큰은 `env:` 값으로만 받으며, `host` 는 127.0.0.1 · 사설망 주소만 허용해야 한다.

### Key Entities
- **MCP 서버 설정**(`[mcp_server]`): enabled · transport(stdio, 2단계 http) · tools(허용 목록) · clients_internal_only · max_calls_per_minute · (2단계) host · port · token.
- **내보낸 도구**: 블록이 만든 LangChain 도구 하나 ↔ MCP 도구 하나(이름 · 설명 · 인자 스키마 그대로).
- **MCP 호출 기록**: 실행 기록 한 줄 + `source = "mcp"` · `client`(클라이언트가 알린 이름, 있으면).

## Success Criteria
- **SC-001**: MCP 파이썬 클라이언트로 stdio 연결 → `list_tools` 2개, 정해 둔 질문 10개에서 `search_docs` 결과가 같은 설정의 CLI 도구 결과와 글자까지 같다(10/10).
- **SC-002**: 쓰기 · 외부 · 내보내기 금지 도구를 모두 목록에 넣은 설정에서 내보낸 도구 중 그것들 0개(시험).
- **SC-003**: ACL 시험 문서 5개(그룹 hr 전용)가 `--groups all` 서버의 검색 결과에 0번 나온다.
- **SC-004**: MCP 호출 20번 → 실행 기록 20줄(`source=mcp`), save_text=false 에서 검색어 글 0건.
- **SC-005**: 캐시 안 된 `search_docs` 한 번의 서버 처리 시간이 같은 검색의 CLI 도구 호출 시간 + 0.3초 안(로컬 맥, 중앙값 · 10회).

## Assumptions
- 1단계는 한 컴퓨터에서 같은 사용자의 클라이언트만 붙는다(stdio).
- 붙는 클라이언트는 MCP 도구 결과를 자기 모델에 넣는다. 그 모델이 사내 모델인지는 관리자가 책임지고 설정으로 확인한다.
- 문서중앙화 문서는 `mpower-connector` 의 MCP 로 따로 연결한다(이 서버에서 내보내지 않음).
- 에이전트(질문 → 답)를 통째로 내보내는 도구(`ask`)는 범위 밖. 검색 · 근거 도구만 내보낸다.

## [NEEDS CLARIFICATION]
1. `allow_external_llm = false` 에서 서버를 켜려면 관리자가 `clients_internal_only = true` 로 확인하는 방식이 맞습니까? (추천: 예. 다른 길은 "켜지 못하게 막기"뿐인데 그러면 사내 모델을 쓰는 클라이언트도 못 붙음)
2. `read_document`(읽을 폴더 안의 아무 파일 읽기)를 1단계에서 설정으로 켤 수 있게 둘까요, 아예 빼 둘까요? (추천: 설정으로만 켬, 기본 끔)
3. 2단계 HTTP 연결에서 사용자마다 다른 ACL 그룹을 줄지(토큰 ↔ 그룹 대응표), 서버 하나 = 그룹 하나로 갈지? (추천: 1단계 경험 뒤 결정, 우선 서버 하나 = 그룹 하나)
