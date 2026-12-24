# Implementation Plan: DA-024 웹 화면에서 색인하고 찾기

- **Spec**: [spec.md](spec.md) · **Tasks**: [tasks.md](tasks.md) · **작성일**: 2026-12-24

## Summary
UNI-INDEX에 두 가지를 더한다: 정한 문서 안에서만 찾기(`doc_ids`), 동영상 · 녹음 파일로 비슷한 것 찾기. deepagent는 웹 서버에 찾기 · 색인 · 올리기 · 재생 길을 더하고, 화면에 [찾기] · [색인] 탭을 만든다. 채팅의 길과 코드는 그대로 둔다.

## 결정

| 물음 | 정한 것 | 까닭 |
|---|---|---|
| `doc_ids` 거르기를 어디서 | 저장소 안에서 (찾은 뒤 버리지 않음) | 뒤에서 버리면 `top_k`를 못 채움 |
| MongoDB 검색 색인에 `doc_id`가 없음 | 열 때 없으면 색인 정의를 고치고 준비될 때까지 기다림 | 문서를 다시 색인하지 않아도 됨. 문서를 정했을 때는 근사가 아닌 정확한 검색을 씀 |
| 한 동영상에서 장면 여러 개 | `media_per_doc` 인자 (기본 1 = 지금과 같음) | 지금은 문서마다 가장 비슷한 그림 하나만 줌 |
| 비슷한 동영상의 순위 | 장면마다 이웃을 찾아 문서별로 모음. 셈법은 시험 자료로 고르고 새 자료로 판정 | 한 장만 보면 까만 화면 · 제목 화면에 끌려감 |
| 비슷한 녹음 | 받아쓴 글 조각을 글 벡터로 견주고 같은 방법으로 모음 | 새 모델이 필요 없음 |
| 자기 자신 빼기 | 내용 지문이 같은 문서를 뺌 | 이름 · 자리가 달라도 걸러짐 |
| 올린 파일의 이름 | 디스크에는 내용 지문, 제목은 색인할 때 따로 넘김 (`title`) | 사용자가 준 이름이 경로에 들어가지 않고, 같은 파일을 두 번 풀지 않음 |
| 올린 파일은 어느 색인에 | 같은 색인 | "색인한 전체"로 바꿔 바로 찾을 수 있음. **채팅에서도 근거로 쓰인다** (화면에 알림) |
| 진행 상황 | 작업 하나의 상태를 화면이 1초마다 물음 | 채팅의 이벤트 길을 건드리지 않고, 새로고침해도 이어 보임 |
| 재생 | 파일 하나용 표(기한 있음) + Starlette `FileResponse` (Range 지원) | `<video>`는 토큰 머리를 붙일 수 없음 |
| 주소로 받기 | 표준 라이브러리로 직접 접속 | 검사한 IP로 그대로 접속하려면 접속을 우리가 해야 함. 새 라이브러리도 필요 없음 |
| 사내 IP | `url_private_nets`에 적은 대역만 허락 | 허락한 이름이 엉뚱한 사내 주소를 가리켜도 막음 |

## 고치는 곳
```
UNI-INDEX/rust/src/
├── store/mod.rs · sqlite.rs · server.rs · mongo.rs · qdrant.rs · local.rs   # 고침: 문서 번호 거르기, 문서마다 여러 장면
├── search.rs          # 고침: doc_ids · media_per_doc, 동영상 · 녹음 질문
├── similar.rs         # 새로: 여러 자리가 맞는 정도를 매겨 모으기
└── indexer.rs         # 고침: 하는 일(받아쓰기 · 장면 · 벡터) 알리기, title
deepagent/packages/da_app/da_app/
├── web/media_settings.py   # 새로: [web.search] 읽기 · 검사
├── web/desk.py             # 새로: 찾기 · 미리보기 · 서버 상태 · 색인 작업 하나 (진행 · 멈춤 · 결과)
├── web/uploads.py          # 새로: 올린 파일 두기 · 지우기, 재생 표
├── web/fetch_url.py        # 새로: 주소로 받기
├── web/media_routes.py     # 새로: 위의 것을 HTTP 길로
├── web/server.py · cli.py  # 고침: 길 붙이기
└── web/static/find.js · index.html · app.css
packages/da_adapters/da_adapters/uni_store.py    # 고침: 새 인자
config/config.toml                               # [web.search]
```

## HTTP 길 (모두 토큰 필요, 재생만 표)
| 길 | 하는 일 |
|---|---|
| `GET /api/search/status` | 켜짐 여부 · 쓸 수 있는 종류 · 서버 상태 · 폴더 |
| `POST /api/search` | 글로 찾기 (`doc_id`를 주면 그 문서 안에서만) |
| `POST /api/search/file` | 올린 파일로 비슷한 것 찾기 (질문으로만 쓴 파일은 끝나면 지움) |
| `GET /api/search/preview/{media_id}` | 미리보기 그림 |
| `GET /api/index/documents` · `POST /api/index/remove` | 목록 · 빼기 |
| `POST /api/index/start` · `POST /api/index/stop` · `GET /api/index/job` | 색인 · 멈춤 · 진행 |
| `POST /api/uploads` · `POST /api/uploads/url` · `POST /api/uploads/remove` | 올리기 · 주소로 받기 · 지우기 |
| `POST /api/play` → `GET /play/{표}` | 재생 표 만들기 → 그 파일 |

## Constitution Check
- 기본은 꺼짐. `[store].backend = "uni"`가 아니면 두 탭은 안내만 보인다.
- 색인 · 빼기는 사용자가 누른 것이며, 100개가 넘으면 한 번 확인한다. 원본 파일은 지우지 않는다. 지우는 것은 올린 파일뿐이다.
- 권한은 저장소와 `get_document`에서 확인한다. 화면이 보낸 groups는 받지 않는다.

## 위험
- **MongoDB 검색 색인을 고치는 동안** 옛 정의로 찾을 수 있다. 준비를 기다린 뒤 연다.
- **8091 · 8092 서버가 꺼져 있으면** 매체 색인이 멈춘다. 화면에 무엇이 꺼졌는지 보인다.
- **셈법을 시험 자료에 맞춤**: 고칠 때 쓴 자료와 판정할 자료를 나눈다.
- **MongoDB 시험**은 따로 띄운 컨테이너에서만 한다. 쓰고 있는 `agentic-mongo`에는 돌리지 않는다.
