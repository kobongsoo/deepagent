---
okf_version: '0.3'
title: deepagent 스펙 위키
description: deepagent 스펙의 목록과 찾는 법. 먼저 이 파일을 읽고 필요한 스펙만 연다.
---

# 스펙

* [DA-001 에이전트 CLI와 사내 문서 검색 · 색인](<wiki/DA-001-agent-cli-rag.md>) - deepagent의 바탕. 도구를 스스로 골라 쓰는 CLI, 블록 구조, 문서 검색 · 색인, 근거 인용을 정함.
* [DA-002 읽기 전용 bash로 폴더 · 파일 둘러보기](<wiki/DA-002-readonly-bash.md>) - 폴더 찾기 · 개수 · 크기 같은 말을 bash 도구 하나로 처리. 명령은 늘 읽기만 되는 격리 안에서 돌림.
* [DA-003 윈도우에서 읽기 전용 명령 격리](<wiki/DA-003-windows-isolation.md>) - DA-002를 윈도우에서 쓰게 함. WSL2를 먼저 쓰고, 안 되면 윈도우 내장 격리와 PowerShell을 씀.
* [DA-004 문서 바로 읽기와 새 문서 만들기](<wiki/DA-004-document-tools.md>) - 색인하지 않은 문서를 파일에서 바로 읽고, 초안을 새 파일(Markdown · 워드)로 저장하는 도구 두 개.
* [DA-008 실행 이력(감사 로그) 조회](<wiki/DA-008-run-history.md>) - 질문마다 쓴 도구 · 승인 결정 · 근거를 기록에서 다시 보는 history 명령과 기록 칸.
* [DA-009 한글(HWPX) · 엑셀(XLSX) · 파워포인트(PPTX) 문서로 저장하기](<wiki/DA-009-hwpx-create.md>) - 초안을 .hwpx · .xlsx · .pptx 로 내 PC(create_document)와 문서중앙화(mpower_save)에 저장. 파워포인트에 차트 · 그림 넣기와 회사 양식의 디자인으로 만들기(내 PC). 등록한 한글 양식의 칸 채우기(내 PC), 나중에 양식에 맞춘 초안으로 확장.
* [DA-010 로컬 웹 채팅 화면](<wiki/DA-010-local-web-chat.md>) - 이 컴퓨터에서만 열리는 브라우저 화면. 진행 알림 · 근거 원문 보기 · 쓰기 도구 버튼 승인.
* [DA-011 예약 · 반복 질의 실행](<wiki/DA-011-scheduled-ask.md>) - 정해진 시각에 질문을 읽기 도구만으로 실행하고 결과를 md 파일로 남김.
* [DA-012 도구 호출 평가 · 모델 비교 명령](<wiki/DA-012-eval-command.md>) - tests/eval 측정들을 deepagent eval 한 명령으로 돌려 모델별 점수표를 만들고, 두 결과의 회귀를 비교. (`tests/eval` 은 공개본에 없음)
* [DA-013 업무 레시피 저장 · 재실행](<wiki/DA-013-work-recipes.md>) - 자주 하는 일을 SKILL.md 형식 레시피로 두고 이름으로 실행. 레시피에 없는 도구는 막음.
* [DA-014 관리자 잠금 정책 파일](<wiki/DA-014-policy-lock.md>) - 관리자 policy.toml 이 사용자 설정보다 우선해 외부 전송 · 켤 도구 · 읽을 폴더 · 호출 상한을 잠금. doctor · tools 에 '정책으로 잠김' 표시.
* [DA-015 저장 전 보안 등급 검사(moai_decide 연계)](<wiki/DA-015-save-grade-check.md>) - 저장 승인 직전에 본문을 moai_decide로 판정해 예상 등급(C/S/O)을 승인 카드 · 웹 · 실행 기록에 보임. 1단계는 경고만.
* [DA-016 사용자 지침 메모리](<wiki/DA-016-user-memory.md>) - 사용자가 적은 용어 · 답 형식 · 폴더 지침(AGENTS.md)을 모든 질문에 읽힘. 에이전트는 읽기만, memory 명령으로 보고 고치고 지움.
* [DA-017 검색 · 근거 도구 MCP 서버 (읽기 전용)](<wiki/DA-017-mcp-search-server.md>) - deepagent 색인의 search_docs · get_document 를 MCP로 내보내 다른 사내 AI 클라이언트가 같은 색인 · ACL 을 씀. stdio · HTTP(토큰) · 읽기 도구만.
* [DA-018 문서 보안 등급 확인 도구](<wiki/DA-018-document-grade-tool.md>) - 문서 등급을 물으면 글을 moai_decide로 보내 예상 등급(C/S/O)을 답하는 읽기 전용 도구. 서버가 답하지 않으면 짐작하지 않음.
* [DA-019 답변 스트리밍](<wiki/DA-019-answer-streaming.md>) - CLI와 웹 화면에서 답이 만들어지는 대로 글자가 이어 보임. 버려질 글은 거르고, 끝난 글은 결과와 같게 맞춤.
* [DA-020 근거 블록 위조 방지](<wiki/DA-020-evidence-marker-guard.md>) - 답 전용 단계의 근거 표지를 질문마다 바꾸고 본문의 가짜 표지를 글자로만 남겨, 문서 속 글이 다른 근거인 척하지 못하게 함.
* [DA-021 인젝션 평가 문항 확장](<wiki/DA-021-inject-eval-data.md>) - 가짜 근거 · 관리자 위장 같은 데이터 위장 문항으로 공격 성공률과 정상 유지율을 함께 잼.
* [DA-022 인용 내용 검사](<wiki/DA-022-citation-content-check.md>) - 답의 금액 · 날짜 · 퍼센트가 인용한 근거에 있는지 모델 없이 확인해 경고 · 기록 · 평가 지표로 남김.
* [DA-023 쓰기 도구 인자 출처 표시](<wiki/DA-023-write-arg-provenance.md>) - 저장할 파일 이름 · 폴더가 문서 글에서만 나왔으면 승인하기 전에 알림. 1단계는 경고만.
* [DA-024 웹 화면에서 색인하고 찾기](<wiki/DA-024-web-media-search.md>) - 웹 화면에 찾기 · 색인 탭을 더해 문서 · 이미지 · 캐드 · 동영상 · 녹음을 색인하고 찾음. 동영상 · 녹음은 올린 파일 안에서 찾기와 비슷한 것 찾기를 모두 함.
* [DA-025 화면 안내](<wiki/DA-025-screen-guide.md>) - 고른 업무 프로그램 창을 보고 누를 곳에 테두리와 말풍선을 겹쳐 보임. 누르는 것은 사용자이고 마우스 · 키보드는 움직이지 않음.
* [DA-026 화면 레시피](<wiki/DA-026-web-form-recipe.md>) - 말 한마디로 레시피에 적은 웹 화면을 열어 칸을 채우고 결재요청 앞에서 멈춤. 계정이 있으면 자동 로그인, 없으면 사람이 로그인.
* [DA-027 상품 비교](<wiki/DA-027-product-compare.md>) - 사용자가 캡처한 쇼핑 목록을 읽어 단위 가격과 평점으로 견주고 후보 3개를 추천. 사이트 접속 · 담기는 하지 않음.
* [DA-028 쇼핑 레시피](<wiki/DA-028-shopping-recipe.md>) - 자동화를 허락한 쇼핑몰에서 찾고 견줘, 사람이 고른 상품 하나를 장바구니에 담음. 결제는 안 하고 쿠팡은 기본으로 막음.
* [DA-029 프로그램 레시피](<wiki/DA-029-app-recipe.md>) - 말 한마디로 메신저 · 업무 프로그램 · VS Code 를 열어 정해진 단계를 하고 보내기 · 제출 앞에서 멈춤. 이름으로 찾고 캡처는 확인에 씀. 맥 먼저.
* [DA-030 동영상 장면을 보고 답하기](<wiki/DA-030-video-scene-answer.md>) - 동영상에 무엇이 보이는지 물으면 장면 몇 장을 사내 모델로 보고 본 시간과 함께 답함. 얼굴로 사람을 알아맞히지 않음.
* [DA-031 서식 문서 항목 추출](<wiki/DA-031-form-field-extract.md>) - 계약서 · 공문 여러 건에서 정한 칸의 값을 뽑아 근거(문서 · 쪽 · 절)와 함께 표로 보이고, 원문에 없는 값은 확인 필요로 둠. 엑셀 저장은 매번 승인.
* [DA-032 파싱 · 청킹 결과 보기 · 검수](<wiki/DA-032-parse-view-review.md>) - deepagent parse 명령과 웹 색인 탭의 파싱 보기로 파서가 문서를 어떻게 읽고 잘랐는지 보이고, 문제 있는 청크를 기록해 파서 회귀 문항으로 씀.
* [DA-033 권한 진단 명령 (acl check)](<wiki/DA-033-acl-check.md>) - deepagent acl check 로 문서 하나가 왜 보이나 · 안 보이나를 색인 여부 · 문서 그룹 · 관리서버 판정 · 확인 시각 · 지연으로 보이고 실행 기록에 남김.
* [DA-034 도구별 인자 제약 정책](<wiki/DA-034-tool-arg-policy.md>) - 관리자 정책 파일의 [approval.<도구>] 절로 저장 도구의 확장자 · 글자 수 · 문서중앙화 폴더를 잠그고, 어긴 호출은 승인 카드가 뜨기 전에 거부해 실행 기록에 남김.
* [DA-035 서식 추출 값 색인 저장 · 조건으로 찾기](<wiki/DA-035-extract-field-filter.md>) - DA-031 로 뽑은 계약금액 · 기간 같은 값을 승인받아 색인 메타데이터로 저장하고, 금액 · 날짜 범위 조건으로 문서를 빠짐없이 찾음. 문서 검색에도 조건을 더함.
* [DA-036 에이전트 대량 열람 · 이상 시간대 확인](<wiki/DA-036-read-volume-guard.md>) - 문서 전체를 여는 도구 앞에서 오늘 열람 수와 근무 시간을 보고, 문턱을 넘거나 근무 시간 밖이면 기존 승인 흐름으로 사람에게 한 번 확인받음.
* [DA-037 도구 호출 훅 (실행 전 · 후 검사 스크립트)](<wiki/DA-037-tool-call-hooks.md>) - 도구가 돌기 직전에 config.toml [hooks] 에 적은 회사 검사 프로그램을 돌려 허용 · 거부 · 물어봄을 받아 따르고, 훅이 실패하거나 시간을 넘기면 거부함.
* [DA-038 레시피 동작 위험도 앙상블 판정 (단어 규칙 + 모델)](<wiki/DA-038-recipe-risk-ensemble.md>) - 캡처로 찾은 단추를 누르기 전에 모델 위험 판정에 한·영 단어 규칙을 겹쳐 높은 쪽을 쓰고, 모르면 멈추며 판정 근거를 기록함.
* [DA-039 색인 전 파일 안전 검사 (매크로 · 암호 걸린 파일 · 선택 백신 엔진)](<wiki/DA-039-index-file-scan.md>) - 색인과 read_document 가 파싱하기 전에 매크로 · 암호 걸린 파일을 이 컴퓨터 안에서 검사해 건너뛰고, 이유를 parse_issues 와 색인 결과에 남김. ClamAV 는 있을 때만 쓰는 선택 엔진.
* [DA-040 평가에 재조회 · 중복 호출 지표 추가](<wiki/DA-040-eval-requery-metrics.md>) - deepagent eval 점수표에 같은 문서 재열람 수와 조회/실행 비율을 더하고, 견줄 때 재열람이 크게 늘면 회귀로 표시함.
* [DA-041 근거 책갈피 (복구할 수 있는 맥락 줄이기)](<wiki/DA-041-evidence-bookmark.md>) - 오래된 큰 도구 결과를 근거 번호 책갈피로 접고 원문은 실행 안에 보관, load_evidence 로 그대로 되찾아 인용함. 기본 꺼짐.
* [DA-042 사내 문서로 평가 문항 자동 만들기](<wiki/DA-042-eval-question-gen.md>) - deepagent eval gen 으로 정답을 먼저 고정한 사실 · 개정판 · 방해 문서 · 답 없음 문항을 만들어 기존 eval 형식으로 저장함.
* [DA-043 자료원별 따로 조사하고 비교해 골라 쓰기](<wiki/DA-043-source-branch-compare.md>) - 내 PC 색인 · 문서중앙화처럼 자료원이 둘 이상일 때만 가지를 띄워 조사하고 판 · 수정일 · 값으로 비교해 골라 답함. 기본 꺼짐.
* [DA-044 레시피 자동 만들기 · 시험 · 승인](<wiki/DA-044-recipe-maker.md>) - 하고 싶은 일을 한 줄로 말하면 레시피(만드는 방법)를 만들어 저장함. 원하면 임시 폴더에서 표본으로 시험함. 웹 [레시피] 탭에서도 됨. 쓸 때 템플릿을 올리거나 고르고, 정하지 않으면 맞는 문서를 찾아 쓸지 물음. 한글 · 워드 양식은 서식 그대로 채움. 합격은 AI가 아니라 코드가 정함.

코드 주석에 나오는 DA-005 · DA-006 · DA-007(문서중앙화 연결 · 색인 · 커넥터 나누기)은 공개하지 않은 스펙이다. 새 스펙의 번호는 DA-008부터 쓴다.

# 하고 싶은 일로 찾기

| 알고 싶은 것 | 스펙 |
|---|---|
| 새 도구 블록 만들기, 설정, CLI 명령 | [DA-001](<wiki/DA-001-agent-cli-rag.md>) |
| 문서 색인 · 검색, 근거 인용 | [DA-001](<wiki/DA-001-agent-cli-rag.md>) |
| 폴더 · 파일 찾기, 명령 실행의 안전 | [DA-002](<wiki/DA-002-readonly-bash.md>), 윈도우는 [DA-003](<wiki/DA-003-windows-isolation.md>) |
| 파일 바로 읽기, 초안 · 워드 파일 저장 | [DA-004](<wiki/DA-004-document-tools.md>) |
| 실행 기록 다시 보기, 승인 · 거절 기록, 감사 로그 | [DA-008](<wiki/DA-008-run-history.md>) |
| 한글(HWPX) · 엑셀(XLSX) · 파워포인트(PPTX) · 발표자료 저장(내 PC · 문서중앙화), 파워포인트의 차트 · 그림 · 회사 양식, 공문 양식, 양식에 맞춘 초안 | [DA-009](<wiki/DA-009-hwpx-create.md>) |
| 브라우저 화면, 웹에서 승인, 채팅에 파일 붙이기, 말로 입력하기(음성 인식 · 마이크) | [DA-010](<wiki/DA-010-local-web-chat.md>) |
| 예약 · 반복 실행, 주간 요약 자동화 | [DA-011](<wiki/DA-011-scheduled-ask.md>) |
| 모델 교체 전후 평가, 도구 선택 점수 비교, 회귀 확인 | [DA-012](<wiki/DA-012-eval-command.md>) |
| 반복 업무 레시피, 허용 도구 제한, 스킬 파일 | [DA-013](<wiki/DA-013-work-recipes.md>) |
| 관리자 정책으로 설정 잠그기, 외부 전송 · 도구 · 폴더 강제 제한 | [DA-014](<wiki/DA-014-policy-lock.md>) |
| 저장 전 보안 등급(C/S/O) 확인, 기밀 저장 경고, moai_decide 연계 | [DA-015](<wiki/DA-015-save-grade-check.md>) |
| 사용자 지침 · 장기 메모리, 매번 같은 설명 줄이기, 답 형식 고정 | [DA-016](<wiki/DA-016-user-memory.md>) |
| 다른 AI 클라이언트 · 챗봇에 deepagent 검색 붙이기, MCP 서버, 노출 도구 | [DA-017](<wiki/DA-017-mcp-search-server.md>) |
| 이미 있는 문서의 보안 등급 묻기 | [DA-018](<wiki/DA-018-document-grade-tool.md>) |
| 답이 나오는 대로 보이기, 첫 글자까지 시간 | [DA-019](<wiki/DA-019-answer-streaming.md>) |
| 문서 속 글이 근거인 척하는 것 막기, 근거 표지 | [DA-020](<wiki/DA-020-evidence-marker-guard.md>) |
| 문서 속 지시 · 위장 공격에 얼마나 속는지 재기 | [DA-021](<wiki/DA-021-inject-eval-data.md>) |
| 답의 금액 · 날짜가 근거와 맞는지 확인 | [DA-022](<wiki/DA-022-citation-content-check.md>) |
| 저장할 이름 · 위치가 누구 말에서 왔는지 알리기 | [DA-023](<wiki/DA-023-write-arg-provenance.md>) |
| 웹 화면에서 색인 · 바로 찾기, 파일 올려 찾기, 그 시간부터 재생 | [DA-024](<wiki/DA-024-web-media-search.md>) |
| 업무 프로그램 화면에서 누를 곳 짚어 주기, 화면 보기 · 마우스 다루기 검토 | [DA-025](<wiki/DA-025-screen-guide.md>) |
| 웹 업무 화면을 대신 채우기, 자동 로그인, 휴가신청 같은 전자결재 자동 입력 | [DA-026](<wiki/DA-026-web-form-recipe.md>) |
| 상품 목록 캡처 비교 · 추천, 쇼핑 자동화 검토 | [DA-027](<wiki/DA-027-product-compare.md>) |
| 쇼핑몰에서 검색 · 장바구니 담기 자동화, 자동 접속을 금지한 사이트 | [DA-028](<wiki/DA-028-shopping-recipe.md>) |
| 메신저 · VS Code · 업무 프로그램을 대신 다루기, 캡처를 보고 누르기, 자동 조작의 안전 | [DA-029](<wiki/DA-029-app-recipe.md>) |
| 동영상에 보이는 것을 묻고 답하기, 장면을 모델에 보여 주기 | [DA-030](<wiki/DA-030-video-scene-answer.md>) |
| 레시피를 말로 만들기(터미널 · 웹), 비슷한 문서 · 양식으로 초안 레시피 만들기, 레시피가 맞는지 시험하기 | [DA-044](<wiki/DA-044-recipe-maker.md>) |

# 읽는 법 (에이전트용)

1. 위 목록에서 스펙을 고른다. 못 고르면 카드에서 낱말로 찾는다: `grep -ril "찾는 말" specs/wiki`
2. `wiki/` 카드에서 "언제 읽나"와 "핵심 결정"을 본다.
3. 자세한 내용은 카드에 이어진 `spec.md` → `plan.md` → `tasks.md` 순서로, 필요한 것만 연다.

카드는 요약이다. 내용이 다르면 원래 스펙이 맞다. 진행 상태는 카드에 적지 않으니 원문에서 본다.

```bash
grep -m1 "상태\*\*" specs/DA-*/spec.md
```

# 새 스펙을 더할 때

1. `specs/DA-번호-이름/` 은 지금 구조 그대로 만든다.
2. 다른 카드를 본떠 `wiki/DA-번호-이름.md` 를 만든다. `tags` 에는 사람이 검색할 만한 말을 한글 · 영어로 넣는다.
3. 이 파일의 "스펙"에 한 줄, 필요하면 "하고 싶은 일로 찾기"에 한 줄을 더한다.
4. 스펙의 목적이나 핵심 결정이 바뀌면 카드도 고친다.
