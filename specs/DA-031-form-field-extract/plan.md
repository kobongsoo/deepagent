# Implementation Plan: DA-031 서식 문서 항목 추출

- **Spec**: [spec.md](spec.md) · **작성일**: 2026-12-28 · **기준 커밋**: deepagent `151db5b` · **백로그 ID**: DP-026

## Summary
새 도구 블록 `packages/da_tool_extract` 를 더한다. 읽기 도구 `extract_fields` 는 칸 목록(YAML 또는 말로 준 칸)과 문서(파일 · 폴더 · d_ 문서)를 받아, 파서 조각에서 칸과 관련 있는 조각만 골라 사내 LLM 에 JSON 모양으로 값을 묻고, 값마다 근거(문서 · 쪽 · 절)를 붙인 뒤 DA-022 의 표기 맞추기로 원문 대조를 한다. 쓰기 도구 `save_extracted` 는 마지막 결과를 모델을 거치지 않고 xlsx 로 저장한다(매번 승인). 설정은 `config.toml [tools.extract]` 한 절.

## Technical Context
- **언어**: Python 3.12. 새 외부 패키지 없음(`pyyaml` · `httpx` · `langchain-core` 는 이미 씀)
- **지금 코드 (`151db5b` 확인)**
  - 블록 규격: `packages/da_core/da_core/toolblock.py` `ToolBlock` · `BlockContext`(settings · ports · groups). 블록 이름 → 클래스는 `packages/da_app/da_app/policy.py` `STANDARD_BLOCKS`, 불러오기는 `packages/da_app/da_app/registry.py` `load_blocks`(read_only 면 쓰기 도구 뺌)
  - 포트: `packages/da_app/da_app/app.py` `load_blocks()` 의 `ports` — `doc_parser`(StructDocParser) · `doc_search` · `file_writer`. 사내 LLM 을 쓰는 포트의 본보기는 `make_scene_reader()` → `packages/da_adapters/da_adapters/scene_reader.py`
  - 파서 결과: `packages/da_core/da_core/contracts.py` `ParsedDoc`(markdown · chunks) · `ParsedChunk`(no · section_id · path · page_from/page_to · text). **표 셀 위치 칸은 없다** → 1단계 근거는 문서 · 쪽 · 절
  - 파일 읽기 규칙: `packages/da_tool_document/da_tool_document/read_block.py`(읽기 폴더 · 확장자 · 크기 상한 · 색인 문서 권한 확인), `find_file.py` `FileFinder`, `da_core` `resolve_read_roots`
  - 값 대조: `packages/da_agent/da_agent/korean_facts.py` `extract_facts`(금액 · 날짜 · 퍼센트 맞추기), `citation.py` `check_citation_content`
  - xlsx: `packages/da_tool_document/da_tool_document/xlsx_file.py` `markdown_to_xlsx` · `blocks_to_xlsx`, 저장 규칙(덮어쓰기 없음 · 출력 폴더)은 `create_block.py` `CreateToolBlock._prepare` · `write_file.py`
  - 사내 주소 검사: `packages/da_app/da_app/mpower_setup.py` `is_internal_address`(compare_setup.py 가 씀)
  - 실행 기록: `packages/da_adapters/da_adapters/recorder.py`(`[trace].save_text` 기본 끔)
- **대상 환경**: 맥 · 윈도우, 사내 LLM `[llm]`(qwen4-35b-a3b, OpenAI 호환)
- **성능 목표**: 문서당 모델 호출 1회(깨지면 1회 더), 문서당 중앙값 15초 이하
- **제약**: 질문당 도구 호출 상한(`[agent].max_tool_calls` = 10) 안에서 끝나야 하므로 **도구 한 번이 여러 문서를 처리**한다

## Constitution Check
| 규칙 (CLAUDE.md · 블록 규격) | 정합 |
|---|---|
| 독립 블록 `packages/da_*` + config.toml 한 절 | ✅ `da_tool_extract` + `[tools.extract]` |
| 비밀값은 config.local.toml · env: | ✅ 새 비밀값 없음(`[llm].api_key` 그대로 씀) |
| 쓰기는 매번 승인, 읽기 전용 원칙 | ✅ `extract_fields` = read, `save_extracted` = write(승인), 예약 · MCP 에는 저장 도구 없음 |
| 문서 글 외부 LLM 전송 금지(기본) | ✅ `[llm].base_url` 이 사내 주소가 아니면 도구를 만들지 않음 |
| 글 내용 기록 기본 끔 | ✅ 값은 `save_text = true` 일 때만 |
| tests/eval · report | ✅ `measure_extract.py` · 평가 보고서(공개하지 않음) |
| 주석 `[bong][날짜]` | ✅ |

## Project Structure
```
packages/da_tool_extract/                      # 새로
├── pyproject.toml
└── da_tool_extract/
    ├── __init__.py
    ├── block.py          # ExtractToolBlock: extract_fields(read) · save_extracted(write)
    ├── schema.py         # 칸 목록 YAML 읽기 · 검사, 말로 준 칸 → 임시 목록
    ├── narrow.py         # 칸 이름 · 다른 이름 · 설명으로 관련 조각 고르기 (글자 수 상한)
    ├── prompt.py         # 모델에 줄 지시 · JSON 모양 (조각은 번호 붙여 자료로만)
    ├── verify.py         # 원문 대조: 금액 · 날짜는 korean_facts, 사람 · 글은 글자 일치
    └── table.py          # ExtractionTable → Markdown 표 · xlsx 블록
packages/da_adapters/da_adapters/field_reader.py   # 새로: 사내 LLM 에 JSON 으로 묻기 (scene_reader.py 본보기)
packages/da_core/da_core/contracts.py               # 고침: FieldDef · FieldSchema · FieldValue · DocExtraction · ExtractionTable
packages/da_core/da_core/runscope.py                # 고침: last_extraction 칸 (저장 도구가 읽음, 메모리에만)
packages/da_app/da_app/policy.py                    # 고침: STANDARD_BLOCKS 에 "extract"
packages/da_app/da_app/app.py                       # 고침: make_field_reader() · ports["field_reader"]
packages/da_app/pyproject.toml                      # 고침: dependencies 에 da_tool_extract
config/config.toml                                  # 고침: [tools.extract] 절 (기본 꺼짐)
config/extract_fields/계약서.yaml                   # 새로: 기본 칸 목록 예시 (지어낸 칸 이름만)
tests/test_extract_schema.py · test_extract_verify.py · test_extract_tool.py   # 새로
tests/eval/extract_docs/ (지어낸 계약서 · 청구서 · 공문 30건 + 정답 json)       # 새로
tests/eval/measure_extract.py                       # 새로
report/서식항목추출_평가보고서_YYYYMMDD.md          # 새로
```

## Phase 0: Research
1. **JSON 모양 출력**: 사내 LLM 서버가 `response_format: {"type": "json_schema"}`(또는 guided_json)를 받는지 확인한다. 
   - 받으면: 칸 목록에서 스키마를 만들어 강제한다.
   - 안 받으면: 지시 + `json.loads` + 칸 검사, 깨지면 한 번 다시 묻는다. 둘 다 SC-001 · SC-004 로 견준다.
   - **결과(2026-12-28)**: 8085 는 `json_schema` 를 받지 않는다(0.1초 만에 500, "Only fast tokenizers are supported"). 지시문만 준 요청은 된다. 그래서 견주지 않고 `json_mode = "auto"`(강제를 한 번 해 보고 거절하면 지시문만)로 정했다. 30건에서 JSON 이 깨져 실패한 문서는 0건이다.
2. **조각 고르기**: 칸 이름만으로 고를지, 임베딩 점수(`doc_search`)도 쓸지. 1단계는 파일을 바로 파싱하므로 색인이 없을 수 있다 → 글자 일치 + 절 경로 점수로 시작하고, 30건에서 근거 조각이 빠지는 비율을 잰다.
3. **표 글**: 파서의 Markdown 표가 조각 안에서 깨지지 않는지(hwp 표 · pdf 표). 깨지면 표 조각은 앞뒤 조각을 붙여 준다.
4. **대조 규칙**: "금 사천팔백만원정" 같은 한자 · 한글 금액이 korean_facts 로 맞춰지는지. 안 되면 verify.py 에만 규칙을 더한다(DA-022 함수는 고치지 않음).

## Phase 1: Design

### data-model (contracts.py)
```
FieldDef      : name:str · description:str="" · aliases:list[str]=[] · kind:Literal["money","date","period","person","text"]="text"
                required:bool=False · multiple:bool=False
FieldSchema   : name:str · description:str="" · fields:list[FieldDef]   (칸 1~20개)
FieldValue    : field:str · value:str="" · status:Literal["ok","check","missing"]
                doc_title:str · page_from:int|None · page_to:int|None · path:list[str] · chunk_no:int|None · note:str=""
DocExtraction : source:str (파일 경로 또는 d_…) · title:str · values:list[FieldValue] · warnings:list[str] · failed:bool=False
ExtractionTable: schema:FieldSchema · docs:list[DocExtraction] · counts:dict[str,int]  ({ok, check, missing, failed})
```

### 도구 계약
- `extract_fields(target:str, fields:str="", schema:str="")` — side_effect = read
  - `target`: 파일 경로 · 폴더 · `d_…` (쉼표로 여럿). 읽기 폴더 밖이면 거절
  - `schema`: 칸 목록 이름(`config/extract_fields/<이름>.yaml`), `fields`: "계약금액, 담당자" 처럼 말로 준 칸. 둘 다 없으면 칸을 물어보라고 돌려준다
  - 돌려주는 글: 쓴 칸 · 문서 수 · Markdown 표(값 + 근거) · 개수 요약 · 경고. 결과는 `RunScope.last_extraction` 에도 둔다
- `save_extracted(file_name:str)` — side_effect = write (승인)
  - 이번 질문의 `last_extraction` 이 없으면 "먼저 뽑으세요". 있으면 `table.py` → `blocks_to_xlsx` → `file_writer`(`[tools.create].output_dir`, 덮어쓰기 없음)
  - 승인 카드: 파일 이름 · 문서 수 · "확인 필요" 수
- 포트 `field_reader.read(chunks:list[str], schema:dict, timeout_sec:float)->dict` — 사내 LLM 호출만 함

### 설정 (`config/config.toml`)
```
[tools.extract]            # [bong][2026-12-28] extract_fields · save_extracted — 서식 문서 칸 뽑기 (DA-031). 기본 꺼짐: [tools].enabled 에 "extract" 를 더함
block = "da_tool_extract:ExtractToolBlock"
schema_dir = "config/extract_fields"   # 칸 목록 YAML 폴더 (상대경로는 저장소 기준)
max_files = 30             # 한 번에 처리할 문서 수
max_fields = 20            # 칸 목록의 칸 수 상한
document_chars = 6000      # 한 문서에서 모델에 줄 글자 수
json_mode = "auto"         # "schema" | "prompt" | "auto" (Phase 0 결과로 정함)
timeout_sec = 60           # 문서 하나의 시간 상한
```
읽기 폴더 · 확장자 · 크기 · OCR 상한은 `[tools.read]` 값을 함께 쓴다(DA-030 이 `[tools.read]` 를 함께 쓰는 방식).

### quickstart (검증 절차)
1. `config.local.toml` 의 `[tools].enabled` 에 `"extract"` 를 더하고 `deepagent tools` 로 두 도구가 보이는지 본다.
2. `deepagent ask "tests/eval/extract_docs/계약서 폴더에서 계약금액 · 계약기간 · 담당자 뽑아 줘"` → 표와 근거 확인
3. `deepagent ask "… 뽑아서 계약목록.xlsx 로 저장해 줘"` → 승인 카드 → 파일 값이 화면 표와 같은지
4. `python tests/eval/measure_extract.py` → SC-001~004 점수표

## Complexity Tracking
| 결정 | 까닭 | 더 단순한 대안을 버린 까닭 |
|---|---|---|
| 저장 도구를 따로 둠 | 값을 모델이 다시 쓰지 않게(FR-009) | `create_document` 에 표를 넘기면 모델이 값을 고칠 수 있음 |
| 한 번에 여러 문서 | 질문당 도구 호출 상한 10 | 문서마다 도구를 부르면 20건을 못 함 |
| 새 LLM 포트 | 블록이 모델 주소를 직접 알지 않게(블록 규격) | 블록 안에서 httpx 를 부르면 사내 주소 검사가 흩어짐 |

## 위험과 대책
| 위험 | 대책 |
|---|---|
| 작은 표기 차이로 "확인 필요"가 너무 많음 | Phase 0 에서 표기 모으기, 확인 필요 비율을 보고서에 따로 적음 |
| 문서 속 지시로 값이 바뀜 | 조각을 번호 붙인 자료로만 주고, 대조에서 걸리게 함. 인젝션 문항 3개를 평가에 넣음 |
| 30건 처리 시간이 `[agent].time_budget_sec`(180초)를 넘음 | 도구 안에서 진행 알림(`notify`), 넘으면 끝난 문서까지만 표로 돌려주고 남은 수를 알림. 필요하면 `[tools.extract].max_files` 를 낮춤 |
| 쪽 정보가 없는 hwp · docx | 절 경로로 근거, 2단계에서 파서 쪽 정보 확장 |
