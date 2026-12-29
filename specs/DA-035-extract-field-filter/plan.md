# Implementation Plan: 서식 추출 값을 색인 메타데이터로 저장 · 조건으로 찾기

- **Feature ID**: DA-035 · **스펙**: [spec.md](spec.md) · **작업**: [tasks.md](tasks.md)
- **작성일**: 2026-12-29 · **상태**: Draft
- **기준 커밋**: deepagent `3d25cb4`
- **백로그 ID**: DP-031

## Summary

DA-031 의 `da_tool_extract` 블록에 쓰기 도구 `save_fields_to_index`(매번 승인)를 더해, 마지막 추출 표의 "맞음" 값을 정규화해 MongoDB 새 컬렉션 `fields` 에 문서 번호 · 내용 지문과 함께 저장한다. 읽기 도구 `find_by_fields`(같은 블록)는 저장 값을 조건(금액 · 날짜 범위)으로 걸러 문서 목록을 표로 돌려준다. `da_tool_rag` 의 `search_docs` 에는 선택 인자 `filters` 를 더해, 조건에 맞는 문서 번호 안에서만 기존 하이브리드 검색을 한다. 정규화는 DA-022 의 `korean_facts.py` 를 재사용한다. 설정 절 `[tools.extract.index]`, 기본 꺼짐.

## Technical Context

- **언어 · 버전**: Python 3.12 (저장소의 다른 블록과 같음)
- **의존성**: 새 패키지 없음. `motor`/`pymongo`(이미 `mongo_store.py` 가 씀), `langchain-core`(`@tool`)
- **저장소**: MongoDB(`[mongo].uri`, `[store].backend = "mongo"`). 새 컬렉션 `fields` + 색인 `(doc_id)`, `(field, norm_num)`, `(field, norm_from)`, `(field, norm_to)`
- **테스트**: pytest(`pytest.ini`), 가짜 저장소 `tests/fakes.py`, 측정은 `tests/eval` 새 스크립트 + `deepagent eval`(DA-012) 묶음
- **대상 환경**: 맥 · 윈도우 개인 PC, 완전 온프레미스
- **성능 목표**: 조건 찾기 저장 값 1만 건 중앙 0.5초 이하(SC-005)
- **제약**: 쓰기는 매번 승인, 문서 글은 밖으로 보내지 않음, 정규화는 결정적 코드(모델 없음), 기본 꺼짐

## Constitution Check

| 원칙 (CLAUDE.md · 기존 관례) | 이 계획 | 판정 |
|---|---|---|
| 기능은 독립 블록 `packages/da_*` + config 한 절 | 기존 `da_tool_extract` 블록에 도구 2개, `da_tool_rag` 에 인자 1개. 설정은 `[tools.extract.index]` 한 절 | 충족 |
| 쓰기는 매번 승인 · 읽기 전용 원칙 | `save_fields_to_index` 는 `ToolSpec(side_effect="write")` → 기존 `interrupt_on` 승인. `find_by_fields` 는 읽기 | 충족 |
| 비밀값은 config.local.toml · env: | 새 비밀값 없음(Mongo 주소는 기존 `[mongo]`) | 충족 |
| 문서 글을 외부 LLM 으로 보내지 않음(기본) | 정규화 · 찾기 모두 로컬 코드, 모델 호출 없음 | 충족 |
| 권한(acl_groups) | 저장 행에 문서의 `acl_groups` 를 복사, 찾기에서 `groups` 로 거름 + 문서 행 재확인 | 충족 |
| 실행 기록 글 저장 기본 끔(DA-008) | `ToolCallRecord` 에 칸 이름 · 건수만, 값은 `save_text` 일 때만 | 충족 |
| tests/eval 측정 · report 평가 보고서 | `tests/eval/field_filter_eval.py` + `report/추출값조건검색_평가보고서_YYYYMMDD.md` | 충족 |
| 주석 `[bong][날짜]` | 모든 새 · 고친 코드에 | 충족 |
| 관리자 정책(DA-014) | `"tools.extract.index.enabled" = false` 를 `[fixed]` 로 잠글 수 있음(키가 config.toml 에 있으면 자동) | 충족 |

## Project Structure

```text
deepagent/
├── config/config.toml                                   # [tools.extract.index] 절 추가 (enabled = false …)
├── packages/
│   ├── da_core/da_core/
│   │   ├── contracts.py                                 # FieldRecord · FieldFilter · FieldMatch 모델 추가
│   │   └── ports.py                                     # FieldIndex 포트(save · find · names · remove) 추가,
│   │                                                    #   DocStore.vector_search/text_search 에 included 인자(선택)
│   ├── da_adapters/da_adapters/
│   │   ├── mongo_store.py                               # fields 컬렉션 · 색인 · save_fields/find_fields/field_names/remove_fields,
│   │   │                                                #   remove_document 에서 fields 도 지움, _search 에 included 필터
│   │   └── uni_store.py                                 # 정한 문서 안에서만 찾기(doc_ids), 문서를 지울 때 저장 값도 지움
│   │   └── field_store.py                               # 새 파일: UNI-INDEX 일 때 값을 두는 SQLite 파일
│   ├── da_tool_extract/da_tool_extract/
│   │   ├── block.py                                     # save_fields_to_index(쓰기) · find_by_fields(읽기) 도구, ToolSpec
│   │   ├── normalize.py                                 # 새 파일: 금액 · 날짜 · 기간 정규화 (korean_facts 재사용)
│   │   └── filters.py                                   # 새 파일: 조건 인자 읽기 · 검사 · 결과 표
│   ├── da_tool_rag/da_tool_rag/block.py                 # search_docs(filters="") 선택 인자 → 문서 번호로 좁힘
│   ├── da_retrieve/da_retrieve/block.py                 # Retriever.search/hybrid_search 에 included 전달
│   ├── da_index/da_index/block.py                       # 고치지 않음 (문서 삭제 · prune 은 mongo_store.remove_document 가 fields 도 지움)
│   └── da_app/da_app/app.py                             # 포트 연결(field_index), backend 확인
├── tests/
│   ├── fakes.py                                         # 가짜 FieldIndex
│   ├── test_extract_normalize.py                        # 새 파일
│   ├── test_extract_index_tool.py                       # 새 파일 (저장 · 승인 · 찾기 · 권한 · 낡음)
│   ├── test_rag_filters.py                              # 새 파일 (search_docs filters)
│   └── eval/field_filter_eval.py                        # 새 파일 (SC-001 · 002 · 005)
└── report/추출값조건검색_평가보고서_YYYYMMDD.md          # 측정 뒤
```

## Phase 0 Research

| 결정 | 근거 | 버린 대안 |
|---|---|---|
| 저장은 `documents` 행이 아닌 별도 `fields` 컬렉션 | `MongoStore.replace_document()` 가 다시 색인할 때 `documents` 행을 통째로 바꿈 → 행에 넣으면 값이 사라짐. 별도 컬렉션 + 내용 지문(`content_hash`, `da_index/block.py` 가 이미 저장)으로 낡음을 판정 | 청크 행에 넣기(문서 단위 조건에 안 맞고 중복) |
| 정규화는 `da_agent/korean_facts.py` 의 `extract_facts` 재사용 | DA-022 에서 한글 숫자 · 억/만 · 점 날짜를 이미 다룸 → 같은 규칙으로 화면 대조와 저장 값이 어긋나지 않음 | 새 정규식(규칙이 둘로 갈림) |
| 1단계 조건은 숫자 · 날짜 범위만 | 글자 조건은 표기 흔들림(홍길동 · 홍 길동 · 홍길동 과장)으로 정확도를 보장 못 함 | 글자 일치 · 유사도(2단계) |
| 조건만 있는 질문은 새 읽기 도구 `find_by_fields` | `search_docs` 는 top_k 조각을 주므로 "빠짐없는 목록"에 맞지 않음 | `search_docs` 하나로 모두(빠뜨림) |
| 조건 + 내용은 `search_docs(filters=…)` → `included` 문서 번호 | Mongo `$vectorSearch` filter · `$search` 에 `doc_id $in` 을 더하면 기존 RRF · 리랭커를 그대로 씀 | 검색 뒤 거르기(top_k 가 모자람) |
| UNI-INDEX 색인이면 값은 deepagent 의 SQLite 파일, 본문은 라이브러리의 `doc_ids` (2026-12-29 바꿈) | 라이브러리는 색인 · 검색 부품이고 0.6.0 에 `doc_ids` 가 있음. 똑같은 글을 하나만 남기므로 문서 30건까지는 문서마다 따로 찾아 합침 | 라이브러리에 값 저장 → 저장소 네 가지 · 설치본 셋을 고쳐야 함 |
| "맞음" 값만 저장 | DA-031 둘째 묶음 "맞음"인데 틀림 4.9% — "확인 필요"까지 넣으면 더 나빠짐 | 모두 저장 후 표시 |

## Phase 1 Design

### data-model (`fields` 컬렉션 한 행)

```json
{"_id": "d_3fa…:계약서:계약금액:0", "doc_id": "d_3fa…", "content_hash": "sha256…", "schema": "계약서",
 "field": "계약금액", "kind": "money", "value": "1억 2천만원", "norm_num": 120000000,
 "norm_from": null, "norm_to": null, "chunk_no": 4, "page_from": 2, "page_to": 2,
 "path": ["제2장 대금", "제3조 (계약금액)"], "acl_groups": ["all"], "saved_at": "2026-12-29T10:12:00+09:00"}
```

기간(`period`)은 `norm_from` · `norm_to`, 날짜(`date`)는 `norm_from = norm_to`. 정규화 못하면 `norm_*` 가 null.

### 도구 계약

- `save_fields_to_index()` — 인자 없음(마지막 표를 그대로, 모델이 값을 못 바꾸게). 승인 카드 글: `색인에 저장: 문서 5건 · 9칸 (바꿈 2칸) · 저장 안 함: 확인 필요 1 · 색인 안 됨 0`. 결과: `저장했습니다: 문서 5건 · 9칸`.
- `find_by_fields(filters:str, limit:int=50)` — `filters` 예: `계약금액 >= 100000000; 계약기간.끝 between 2027-01-01 2027-12-31`. 결과: 프로그램이 만든 표(문서 · 칸 값 · 근거) + `뺀 것: 낡음 2 · 정규화 못함 1`. 없는 칸이면 `오류: 저장된 칸: 용역대금, 계약기간`.
- `search_docs(query, top_k, filters:str="")` — `filters` 가 있으면 먼저 `find_fields` 로 문서 번호를 얻고, 0건이면 검색하지 않고 알림.

### 설정 (`config/config.toml`)

```toml
[tools.extract.index]      # [bong][2026-12-29] 뽑은 값을 색인에 저장 · 조건으로 찾기 (DA-035). [tools.extract] 가 켜져 있을 때만
enabled = false            # 실제 회사 서식으로 정확도를 확인한 뒤 켬
max_matches = 200          # find_by_fields 한 번에 보일 문서 상한
```

### quickstart (검증 절차)

1. `config.local.toml` 에 `[tools] enabled` 에 extract 추가, `[tools.extract.index] enabled = true`.
2. `deepagent index tests/eval_fixtures/contracts30` (지어낸 계약서).
3. `deepagent chat` → "계약서 폴더에서 계약금액, 계약기간 뽑아줘" → 표 확인 → "색인에 저장해" → 승인.
4. "계약금액 1억 이상이고 2027년에 끝나는 계약서 찾아줘" → 7건 확인.
5. 문서 하나를 고쳐 다시 색인 → 같은 질문 → "낡은 1건 뺐습니다" 확인.
6. `deepagent history` 로 승인 · 건수 기록, 값 글이 없는지 확인.

## Complexity Tracking

| 늘어나는 것 | 왜 필요한가 | 더 단순한 대안을 버린 이유 |
|---|---|---|
| 새 컬렉션 · 포트 | 다시 색인해도 값이 남고, 낡음을 판정해야 함 | documents 행에 넣으면 다시 색인할 때 사라짐 |
| 새 읽기 도구 하나 | 조건만 있는 질문은 빠짐없는 목록이 필요 | search_docs 의 top_k 로는 빠뜨림 |

## 위험과 대책

| 위험 | 대책 |
|---|---|
| 틀린 추출 값이 색인에 들어가 조건 검색이 틀림 | "맞음"만 저장 · 매번 승인 · 근거 위치 함께 표시 · 기본 꺼짐 · 실제 서식 확인 조건 |
| 정규화 오류(억/만 단위, 연도 없는 날짜) | 모르면 정규화하지 않음, 정규화 시험 60문항(SC-004) |
| 권한 누출 | 찾을 때 지금 문서 행의 acl_groups 로 판정 (저장 행의 것은 참고), 권한 시험(SC-003) |
| 문서가 바뀌었는데 옛 값으로 찾음 | content_hash 비교로 낡은 값 제외 · 알림 |
| 모델이 조건을 지어냄 | 칸 이름 · 연산 검사, 실패 시 저장된 칸 목록 반환 |
| UNI-INDEX 색인을 서버에 둔 사용자 | 값은 이 컴퓨터에만 있어 어긋나므로 켜지 않고 doctor 에 까닭 표시 |
