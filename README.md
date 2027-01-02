# deepagent

사내 문서를 색인하고 근거를 들어 답하는 도구 호출 에이전트 CLI. [`deepagents`](https://github.com/langchain-ai/deepagents) 위에 기능을 블록(패키지)으로 얹는다.

```bash
.venv/bin/deepagent chat
```

## 할 수 있는 일

- 문서 색인 · 검색: 답마다 근거 문서 번호를 붙인다
- 폴더 · 파일 둘러보기: 읽기만 되는 격리 안에서 명령을 돌린다 (맥 · 리눅스 · 윈도우)
- 문서 바로 읽기, 새 문서(Markdown · 워드 · 한글 · 엑셀 · 파워포인트) 저장: 저장 전에 내용을 보여 주고 허락을 받는다
- 파워포인트에 차트 · 그림을 넣고, 가진 `.pptx` 양식의 디자인으로 만든다 (설명서 4.12)
- 웹 입력창의 [+] 로 파일을 붙이면 그 내용과 색인된 문서를 함께 보고 답한다 ([설명서](specs/DA-010-local-web-chat/파일첨부_사용설명서_20261231.md))
- 웹 입력창의 마이크로 말해서 적는다. 소리는 이 컴퓨터나 사내의 받아쓰기 서버로만 보낸다 (기본 켜짐, [설명서](specs/DA-010-local-web-chat/음성입력_사용설명서_20270101.md))
- 웹 화면에서 근거 번호를 누르면 그 답이 본 조각이 열리고, 저장할 글은 승인하기 전에 문서 모양으로 보인다. 저장한 문서는 답 아래의 [열기] · [미리보기]로 본다 (설명서 4.17)
- 웹 화면의 답 아래에 첫 글자까지의 시간(TTFS) · 초당 토큰 수(TPS) · 생성 모델 이름을 보인다 (설명서 4.17)
- 업무 레시피: 자주 하는 일을 쓸 도구와 단계로 적어 두고 이름으로 돌린다
- 레시피 만들기: 하고 싶은 일을 한 줄로 말하면 만드는 방법을 써서 저장한다. 원하면 임시 폴더에서 시험한다. 한글 · 워드 양식은 서식 그대로 채운다 (기본 꺼짐, [설명서](specs/DA-044-recipe-maker/레시피만들기_사용설명서_20261231.md))
- 사용자 지침(용어 · 답 형식), 답변 스트리밍(터미널 · 웹 화면)
- 웹 화면에서 바로 찾기 · 색인: 문서 · 이미지 · 도면 · 3D · 동영상 · 녹음을 글이나 파일로 찾고 그 시간부터 재생한다 (기본 꺼짐, 설명서 4.26)
- 검색 도구를 다른 AI 클라이언트에 MCP로 내주기 (기본 꺼짐)
- 문서의 예상 보안 등급 확인 (기본 꺼짐, 따로 띄우는 등급 서버가 있어야 한다)
- 화면 레시피: 말 한마디로 웹 양식을 채우거나, 자동화를 허락한 쇼핑몰에서 찾고 견줘 장바구니에 담는다. 결재요청 · 결제는 사람이 한다 (기본 꺼짐, [양식](specs/DA-026-web-form-recipe/화면레시피_사용설명서_20261225.md) · [쇼핑](specs/DA-028-shopping-recipe/쇼핑레시피_사용설명서_20261225.md))
- 상품 비교: 쇼핑 목록 캡처를 웹 화면에 붙여 넣으면 단위 가격과 평점으로 후보 3개를 추천한다 (기본 꺼짐, [설명서](specs/DA-027-product-compare/상품비교_사용설명서_20261225.md))
- 프로그램 레시피: 말 한마디로 메신저 · 업무 프로그램 · VS Code 를 열어 정해진 일을 한다. 보내기 · 제출은 사람이 한다 (맥, 기본 꺼짐, [설명서](specs/DA-029-app-recipe/프로그램레시피_사용설명서_20261225.md))
- 서식 항목 추출: 계약서 · 청구서 여러 건에서 정한 칸의 값을 뽑아 근거와 함께 표로 보이고, 허락하면 엑셀로 저장한다 (기본 꺼짐, [설명서](specs/DA-031-form-field-extract/서식항목추출_사용설명서_20261228.md))
- 파싱 보기: `deepagent parse 파일` 이나 웹 화면의 색인 탭에서 문서를 어떻게 읽고 잘랐는지 본다 (설명서 4.32)
- 추출 값 조건 찾기: 뽑은 금액 · 기간을 허락받아 저장해 두고 "1억 이상이고 2027년에 끝나는 계약"처럼 찾는다 (기본 꺼짐, [설명서](specs/DA-035-extract-field-filter/추출값조건검색_사용설명서_20261229.md))
- 권한 진단: `deepagent acl check 문서번호` 로 문서가 왜 보이고 안 보이는지 본다 ([설명서](specs/DA-033-acl-check/권한진단_사용설명서_20261229.md))
- 저장 도구 제약: 관리자 정책으로 저장 폴더 · 확장자 · 글자 수를 제한한다 ([설명서](specs/DA-034-tool-arg-policy/도구인자정책_사용설명서_20261229.md))
- 대량 열람 확인: 하루에 읽은 문서가 문턱을 넘거나 근무 시간 밖이면 사람에게 확인한다 (기본 꺼짐, [설명서](specs/DA-036-read-volume-guard/대량열람확인_사용설명서_20261229.md))
- 도구 호출 훅: 저장 같은 도구가 돌기 직전에 회사의 검사 프로그램으로 허용 · 거부 · 물어봄을 정한다 (기본 꺼짐, [설명서](specs/DA-037-tool-call-hooks/도구호출훅_사용설명서_20261230.md))
- 색인 전 파일 검사: 매크로가 들었거나 암호가 걸린 파일을 색인 · 읽기 전에 건너뛴다 (기본 꺼짐, [설명서](specs/DA-039-index-file-scan/색인안전검사_사용설명서_20261230.md))
- 메일 알림: Gmail 이나 회사 메일 서버(IMAP)를 몇 분마다 읽기만 해서 답할 메일을 먼저 알린다. 메일 글은 이 컴퓨터나 사내의 모델로만 보낸다 (기본 켜짐, [설명서](specs/DA-050-mail-watch/메일알림_사용설명서_20270102.md))
- 예약 조사 보고: 정한 시각에 고른 주제를 인터넷에서 찾아 요약한 보고서와 음성을 만든다 (기본 켜짐, [설명서](specs/DA-051-research-brief/조사보고_사용설명서_20270102.md))
- 하던 일 챙기기: 저장하지 않은 초안, 되풀이하는 일, 말로 부탁한 미리 알림을 챙겨 준다 (기본 켜짐, [설명서](specs/DA-052-work-history-nudge/하던일챙기기_사용설명서_20270102.md))
- 문서 전체 훑기: "○○ 폴더에서 지체상금이 있는 계약서 모두 찾아줘"라고 하면 낱말이 든 문서를 먼저 보이고, 고르면 나머지도 끝까지 읽어 근거 문장과 함께 표로 보인다 (기본 켜짐, [설명서](specs/DA-053-folder-read-through/문서전체훑기_사용설명서_20270102.md))

## 준비할 것

이 저장소만으로는 실행되지 않는다. 아래가 따로 필요하다.

| 필요한 것 | 설정 |
|---|---|
| Python 3.12 | |
| 도구 호출이 되는 OpenAI 호환 생성 모델 서버 | `[llm]` |
| 임베딩 서버 (`bge-m3-ko`, 1024차원) · 리랭커 서버 (`bge-reranker-v2-m3-ko`) | `[embed]` · `[rerank]` |
| 검색 인덱스가 되는 MongoDB (Atlas Local) | `[mongo]` |
| (고르기) [UNI-INDEX](https://github.com/kobongsoo/uni-index) 0.6.0 이상: MongoDB 대신 쓰는 색인. 웹 화면의 찾기 · 색인과 이미지 · 도면 · 3D · 동영상 · 녹음에 필요 | `[store]` |
| 문서 파서 [Struct-DocParse-OCR-rust](https://github.com/kobongsoo/Struct-DocParse-OCR-rust) 0.7.0 이상: 라이브러리 파일과 `bindings/python` 의 파이썬 패키지 | `[parser].lib_path` |
| 임베딩 모델의 `tokenizer.json` | `[parser.chunk].tokenizer` |

파서 저장소는 이 폴더 **옆에** 둔다(`requirements.txt` 가 `../Struct-DocParse-OCR-rust/bindings/python` 을 찾는다). 이 파이썬 패키지(`struct-docparse`)가 파서의 공개 저장소에 아직 없으면 설치가 되지 않는다.

## 설치

```bash
uv venv --python 3.12 .venv
```
```bash
uv pip install --python .venv/bin/python -r requirements.txt
```

`config/config.toml` 의 주소 · 모델 이름 · 폴더는 **예시**다. 내 컴퓨터의 값은 `config/config.local.toml` 을 만들어 같은 모양으로 적는다. 이 파일은 git에 올라가지 않는다.

```toml
[llm]
base_url = "http://127.0.0.1:8085/v1"
model = "모델 이름"

[embed]
url = "http://임베딩서버:18002/v1/embeddings"

[rerank]
url = "http://리랭커서버:18003/v1/rerank"

[tools.shell]
read_roots = ["~/Documents/문서"]

[tools.read]
read_roots = ["~/Documents/문서"]
```

점검:

```bash
.venv/bin/deepagent doctor
```

## 더 보기

- 사용법: [report/CLI_사용설명서_20261219.md](report/CLI_사용설명서_20261219.md)
- 스펙 목록과 찾는 법: [specs/index.md](specs/index.md)
- 설정: [config/config.toml](config/config.toml)

문서중앙화(MPower) 연결은 기본으로 꺼져 있다. 따로 설치하는 커넥터가 있어야 하며, 그 프로그램과 관련 스펙은 이 저장소에 없다. 측정 자료와 평가 보고서도 들어 있지 않다.

## 시험

```bash
.venv/bin/python -m pytest
```

모델 서버와 MongoDB가 있으면 `-m server` 로 서버 시험도 돌린다.
