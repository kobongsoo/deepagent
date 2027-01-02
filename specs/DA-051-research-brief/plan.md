# Implementation Plan: 예약 조사 보고 (DA-051)

- **스펙**: [spec.md](spec.md) · **작성일**: 2027-01-02 · **기준 커밋**: deepagent `d5bdd2f` · **백로그 ID**: 없음

## Summary

레시피에 새 종류 `research` 를 더한다. 이 레시피는 에이전트가 도구를 골라 쓰는 것이 아니라 정해진 순서로 돈다. 새 패키지 `da_research` 가 주제마다 검색 · 읽기 · 고르기 · 요약을 하고, `.html` 과 음성은 지금 있는 기능을 쓴다. 저장은 등록 때 받은 허락 안에서 앱이 한다.

```
launchd 06:00 → deepagent schedule run sch_03 --scheduled
   허락과 레시피 지문이 같은지 ─ 다르면 멈추고 알림
   → 주제마다 찾기(웹 검색 · 꼭 볼 사이트) → 겹친 글 · 본 글 빼기
   → AI 활용 금지 글은 제목만 쪽으로 가르기
   → 모델: 번호로 고르기 → 모델: 글마다 요약 → 숫자 검사
   → .html 저장 → 음성 대본 → 음성 저장 → 알림
```

`.html` 을 먼저 저장한다. 음성에서 멈춰도 보고서는 남는다.

## Technical Context

| 항목 | 값 |
|---|---|
| 언어 | Python 3.12 |
| 새로 까는 것 | 없음. 목록 읽기는 표준 라이브러리 XML 에 크기 상한 · DTD 거절을 더함 |
| 다시 쓰는 것 | `web/fetch_url.py`(사내 주소 거절) · `da_tool_document/html_file.py` · `da_tool_audio/speaker.py` · `schedule/` · `recipes/` |
| 모델 | `[llm]`, 생각 끔 |
| 저장 | `~/.deepagent/research.sqlite` (보고한 글), 결과는 `~/deepagent/예약결과/<레시피>/` |
| 시험 | pytest 와 가짜 사이트. 실제 사이트는 `tests/eval/measure_research.py` |

## Constitution Check

| 원칙 | 지킴 |
|---|---|
| 블록은 독립된 패키지와 설정 한 절 | `da_research` · `[research]` |
| 쓰기는 매번 승인 | **조금 다르다.** 매번이 아니라 등록할 때 한 번 승인한다. DA-011 이 이미 결과 `.md` 를 같은 방식으로 저장한다. 폴더 · 형식 · 지문을 묶고, 모델에는 저장 도구를 주지 않는다 |
| 회사 글을 밖으로 보내지 않음 | 이 길에는 사내 문서를 읽는 코드를 잇지 않는다. 밖으로 나가는 것은 허락한 찾는 말과 글 주소뿐 |
| 꺼져 있으면 그대로 | `[research].enabled = false`, 시험으로 확인 |

## Project Structure

```
packages/da_research/da_research/      # 새 패키지
  types.py      # Found(찾은 글) · Source 약속
  fetch.py      # 공개 글 읽기 (범위 · 간격 · 크기 · 사내 주소 거절)
  page.py       # 웹 글에서 본문 뽑기
  permit.py     # AI 활용 금지 · 자동 접속 막음 표시 보기
  feeds.py      # RSS · Atom 읽기
  sources.py    # arxiv · hf_papers · hn · feed
  websearch.py  # 검색 서비스: brave | searxng
  site.py       # 사이트 이름 · 주소 → 새 글 목록 찾기
  seen.py       # 보고한 글
  pick.py       # 모델로 고르기 (번호만)
  digest.py     # 요약 · 숫자 검사 · 음성 대본
  report.py     # 보고서 글 → html_file
packages/da_core/da_core/safe_url.py    # fetch_url.py 의 주소 검사를 옮겨 둘이 함께 씀
packages/da_app/da_app/
  research_run.py            # 처음부터 저장까지의 차례
  recipes/store.py           # kind: research 읽기
  schedule/store.py          # consent(허락) · late_until 칸
  schedule/runner.py         # research 면 research_run 으로
  schedule_cli.py            # 등록 카드 글
  web/schedule.py · static/schedule.js   # 말로 예약 · 확인 카드 · 목록
  web/practice.py            # 가짜 검색 · 시계 (연습 폴더에서만, DA-050 과 함께 씀)
레시피/조사보고/SKILL.md          # 말로 만든 것은 예약에 주제가 적힘
레시피/기술논문보고/SKILL.md      # 주제가 미리 적힌 본보기
scripts/web_practice.py           # 지어낸 기사 · 가짜 검색 더하기
config/config.toml            # [research]
tests/test_research_*.py · tests/fake_sites.py · tests/eval/measure_research.py
```

## Phase 0 Research

### 결정 1 — 에이전트가 아니라 정해진 순서

| 방법 | 좋은 점 | 걸리는 점 | 판단 |
|---|---|---|---|
| **프로그램이 순서를 정하고 모델은 고르기 · 요약만** | 매일 같은 모양. 웹 글 속 지시가 도구로 이어질 길이 없음. 시험하기 쉬움 | 글을 따라가며 깊이 파지는 못함 | **씀** |
| 에이전트에 `web_search` · `web_read` · 저장 도구를 줌 | 자유롭다 | 사람이 없는 시간에 아무 곳이나 열고 저장함 | 안 씀 |

채팅에서 쓰는 웹 검색 도구는 이 스펙에 없다. 대화에는 회사 글이 섞여 있어 검색어로 새어 나갈 수 있으므로 따로 검토한다.

### 결정 2 — 주제로 검색이 기본, 공개 목록은 그 옆에

사이트를 못 박지 않는다. 일반 주제는 검색 서비스가 찾은 글을 읽는다. 아래는 검색 서비스 없이도 되는 곳으로, 논문 · 기술 주제이거나 사용자가 꼭 볼 사이트로 더했을 때 쓴다.

| 곳 | 받는 법 | 지킬 점 |
|---|---|---|
| arXiv 새 논문 | `rss.arxiv.org/rss/cs.AI` 같은 분야 목록 | 토 · 일요일 없음. [3초에 한 번, 연결 하나](https://info.arxiv.org/help/api/tou.html) |
| arXiv 검색 | `export.arxiv.org/api/query` | 위와 같음. 3초 간격을 지켜도 거절될 때가 있다는 글이 있어 한 번만 다시 하고 넘어감 |
| Hugging Face 오늘의 논문 | `huggingface.co/api/daily_papers` | 이용 조건을 T001 에서 확인 |
| 블로그 · 소식 | 사이트가 내놓은 RSS | 목록에 든 글만. 본문이 필요하면 `robots.txt` 를 봄 |
| Hacker News 검색 | `hn.algolia.com/api` | 글의 링크만 얻음 |

### 결정 3 — 검색 서비스는 갈아 끼우게, 첫 판은 Brave 를 권함

| 후보 | 좋은 점 | 걸리는 점 |
|---|---|---|
| SearXNG 를 직접 띄움 | 사용료 없음 | 서버를 하나 더 돌봐야 함. 뒤의 검색 사이트가 막을 수 있음. 라이선스 확인 필요 |
| 네이버 검색 | 한국 글이 많음 | 검색 결과를 AI 에 넣는 것을 약관이 금지한다고 보도됨. **제외** |
| DuckDuckGo 를 읽는 꾸러미(`ddgs`) | 가입 · 열쇠 없음. OpenJarvis · OpenUltron 이 마지막 수단으로 씀 | 공식으로 열린 길이 아니라 화면을 긁는다. 막힐 수 있고 이용 조건이 불분명. **기본으로 쓰지 않음** |
| You.com · Tavily | OpenJarvis 가 먼저 쓰는 곳. You.com 은 열쇠 없는 주소도 있음 | 가격 · 이용 조건 · 한국 글을 얼마나 찾는지 모름. T001 에서 함께 견줌 |
| Brave 검색 | 직접 만든 검색 목록. 바로 쓸 수 있음. **권함** | 카드 등록. 소개 글들은 1,000번에 5달러, 다달이 5달러어치 무료라고 함. 공식 가격은 확인하지 않음 |

주제 3개 · 주제마다 2번이면 한 달 180번쯤이라 비용은 작다. 한국 뉴스 · 스포츠를 얼마나 잘 찾는지와 결과를 AI 에 넣어도 되는 조건인지는 T001 에서 확인하고 정한다. 열쇠는 DA-050 의 비밀 보관함에 둔다.

### 결정 3-1 — 읽어도 되는 글인지 프로그램이 본다

1. `robots.txt` 가 우리 프로그램이나 모두를 막으면 읽지 않는다.
2. 새 글 목록이나 본문의 저작권 글에 "AI … 활용 금지" 같은 말이 있으면 제목 · 링크만 싣는다. 고르기에도 모델을 쓰지 않고, 찾는 말이 든 새 글을 시각 순으로 몇 개 싣는다.
3. 이름난 AI 로봇을 막은 사이트는 사용자가 이용 조건을 확인했다고 고르기 전까지 2번과 같이 다룬다.
4. 우리 프로그램의 이름을 숨기지 않는다.

표시를 모두 알아낼 수는 없다. 고객에게 줄 때는 관리자가 사이트 목록을 정하는 ③을 권한다.

### 결정 3-2 — 한 곳만 보도 · 이어진 소식은 프로그램이 먼저 가린다

OpenJarvis 의 뉴스 보고는 두 가지를 모두 모델에 문구로 시킨다. 여기서는 이렇게 나눈다.

- **한 곳만 보도**: `seen.py` 가 같은 사건으로 묶은 글의 사이트 이름 수를 센다. 통신사 글을 그대로 옮긴 곳은 한 곳으로 친다(본문 앞부분이 거의 같음).
- **이어진 소식**: 제목의 이름 · 숫자 낱말이 겹치는 지난 글 3개까지를 프로그램이 추리고, 모델에는 "같은 일의 뒷소식인가"만 예 · 아니요로 묻는다. 지난 글의 제목 · 날짜는 프로그램이 넣는다. 주제의 말과 한 자리 숫자는 겹친 것으로 세지 않는다(연습 화면에서 "시범 경기"를 "시즌 일정"에 이은 일이 있어 더함).

### 결정 3-2a — 누른 것은 따로 묻고 프로그램이 뺀다

고르는 물음에 누른 제목을 함께 적으면 모델이 따르지 않았다(관심 없음 0/10). 그래서 `pick.py` 의 `pick_by_taste` 가 "누른 글과 같은 종류인 번호"만 따로 묻고, 빼기 · 앞으로 올리기는 프로그램이 한다(15/20). 누른 것이 없으면 묻는 글이 전과 똑같다.

- 단추는 잠근 틀(iframe) 밖의 목록에 둔다. 결과에는 글의 제목 · 주소 · 사이트만 적고 본문과 요약은 적지 않는다.
- 화면이 보낸 주소는 믿지 않는다. 그 결과에 적어 둔 것이 아니면 404.
- 누른 것과 뺀 사이트는 허락 지문에 넣지 않는다. 둘 다 접속 범위를 넓히지 못한다.

### 결정 3-3 — 주소 검사는 지금 것을 쓴다

두 저장소의 주소 검사(`security/ssrf.py`, `connectors/news_rss.py`)와 견주었다. 숫자로 위장한 주소(`127.1`, `0x7f000001`), IPv6 에 숨긴 사내 주소, 이름을 두 번 물을 때 바뀌는 주소를 지금의 `fetch_url.py` 도 막는다. 코드는 가져오지 않고 그 사례들을 T005 시험에 넣는다.

### 결정 4 — 허락은 지문으로 묶는다

등록 때 `레시피 지문 + 주제와 범위 + 폴더 + 형식` 을 예약에 적는다. 실행 때 다시 만들어 다르면 멈춘다. DA-011 은 레시피가 바뀌어도 돌리고 결과에 적기만 했지만, 이번에는 밖으로 접속하고 파일을 만들므로 더 엄하게 한다.

### 결정 5 — 늦은 실행

지금은 15분 넘게 늦으면 건너뛴다. 아침 보고는 8시에 받아도 쓸모가 있으므로 예약마다 `late_until`("12:00")을 둔다. 같은 날 두 번 돌지 않게 마지막으로 끝난 날짜를 본다.

맥은 잠에서 깨면 놓친 실행을 부른다. cron 은 부르지 않고, 윈도우 작업은 우리가 `StartWhenAvailable=false` 로 등록하므로 부르지 않는다(T004, 2027-01-02, 문서와 등록 코드로 확인. 실기로는 안 해 봄). 그래서 챙김 살피기(`care tick --scheduled`)가 놓친 보고를 대신 부른다. 챙김이 꺼져 있으면 cron 과 윈도우에서는 그날 보고가 없다.

## Phase 1 Design

### 레시피

```markdown
---
name: 조사보고
description: 말한 주제를 인터넷에서 찾아 한국어 보고서와 음성으로 저장
examples: 아침마다 뉴스 보고해줘, 매일 프로야구 소식 정리해줘, 매일 논문 찾아서 보고해줘
kind: research
pick: 3
outputs: html, audio
audio-minutes: 3
---
새로 일어난 일과 숫자가 있는 글을 먼저 본다. 광고 · 낚시 제목은 뺀다.
```

주제는 레시피가 아니라 예약에 적는다. 그래서 레시피 하나로 스포츠도 경제도 된다. 늘 같은 주제를 쓰는 사람은 레시피에 `topics` 를 적어 둘 수 있다. 본문은 고르는 기준으로만 쓴다. `research` 에 `allowed-tools` 가 있으면 거절한다.

두 번째 본보기는 주제를 적어 둔 것이다.

```markdown
---
name: 기술논문보고
description: AI 에이전트 논문과 기술 글을 찾아 한국어 보고서와 음성으로 저장
examples: 에이전트 논문 보고해줘, 매일 기술 소식 정리해줘
kind: research
topics:
  - {name: 논문, keywords: [AI agent, agent memory], range: sites, sites: ["arxiv:cs.AI", "hf_papers"], pick: 5}
  - {name: 기술 글, keywords: [AI agent], range: web, pick: 3}
outputs: html, audio
audio-minutes: 3
---
사내 업무용 에이전트를 만드는 개발자에게 쓸모 있는 것을 고른다.
새 방법과 재어 본 결과가 있는 글을 먼저 본다.
```

지금의 레시피 읽기 코드는 `allowed-tools` 가 없으면 거절하므로 `kind: research` 일 때만 다르게 읽는다. 실제 파일은 그 코드와 함께 만든다. 먼저 두면 레시피 목록에 오류로 뜬다.

### 웹 약속

| 주소 | 하는 일 |
|---|---|
| `GET /api/schedules` | 모든 예약과 지난 결과 |
| `POST /api/schedules/draft` | 말이나 칸 → 확인 카드. 아직 등록 안 됨 |
| `POST /api/schedules/{draft}/accept` | 허락. 보인 카드의 지문이 같아야 함 |
| `POST /api/schedules/{id}/run · stop` | 지금 해 보기 · 멈춤 |
| `PUT · DELETE /api/schedules/{id}` | 켜고 끄기 · 지우기. 내용 고치기는 draft 로 다시 |
| `POST /api/schedules/check-site` | 새 글 목록 · 이용 표시 보기 |
| `GET /api/schedules/{id}/results/{n}` | 보고서 · 음성. 장부에 적힌 파일만 |

보고서는 지금의 저장 문서 미리보기(`doc_preview.js`), 음성은 `audio.js` 를 쓴다. `.html` 은 스크립트가 못 도는 틀 안에 보인다. 만들기는 별도 프로그램으로 돌려 웹을 막지 않고, 예약 시각과 겹치면 지금의 잠금으로 하나만 돈다.

### 웹에서 시험하는 환경

`scripts/web_practice.py` 에 지어낸 기사 30개(프로야구 · 경제 · 사회 · 논문, 같은 사건 3묶음, AI 활용 금지 2, 시키는 글 2)와 이 컴퓨터 안의 가짜 검색을 더한다. 가짜 검색은 이 컴퓨터 주소라 평소의 사내 주소 거절에 걸린다. 연습 폴더에서만 그 주소 하나를 허락하고, 나머지 거절은 그대로 둔다.

### 예약 칸 (더함)

```json
{"topics": [{"name": "프로야구", "keywords": ["프로야구 경기 결과"], "range": "web", "sites": [], "pick": 3},
            {"name": "경제", "keywords": ["한국 경제"], "range": "web+sites", "sites": ["https://www.mk.co.kr/"], "pick": 3}],
 "consent": {"sha": "…", "outputs": ["html","audio"], "time": "…"}, "late_until": "12:00"}
```

칸이 없는 옛 예약은 지금처럼 돈다.

### 설정

```toml
[research]
enabled = false
file = "~/.deepagent/research.sqlite"
output_dir = ""              # 비면 [schedule].output_dir
timeout_sec = 900
max_items = 400              # 한 번에 볼 글
seen_days = 90
search = ""                  # '' | 'brave' | 'searxng'. 비면 일반 주제는 안 됨
allowed_ranges = ["web", "web+sites", "sites"]   # 관리자가 ["sites"] 로 묶을 수 있음
sites = []                   # 관리자가 정한 사이트. 비면 사용자가 고름
search_url = ""
monthly_searches = 300
```

### 보고서 모양

`오늘의 요점 3줄 → 주제마다 고른 글 → 제목만 싣는 글 → 본 곳 · 못 본 곳`. `.html` 과 같은 이름의 음성을 나란히 두고, 보고서 맨 위에서 바로 들을 수 있게 상대 경로로 잇는다.

### 확인하는 차례 (quickstart)

1. `[research].enabled = true`
2. `deepagent schedule add --recipe 조사보고 --every "매일 06:00" "프로야구 소식과 경제 뉴스"` → 확인 글을 읽고 허락
3. `deepagent schedule run sch_01` → 바로 한 번 돌려 `.html` 과 음성을 연다
4. 예약의 찾는 말을 바꾸고 다시 돌려, 멈추고 다시 묻는지 본다

## 위험과 대책

| 위험 | 대책 |
|---|---|
| 요약이 틀림 | 원문 링크, 숫자 검사, "AI 요약" 표시. 사람이 20개 견줌 |
| 웹 글 속 지시 | 모델에 도구 없음, 번호만 받기, 링크 · 제목은 프로그램이 넣음 |
| 사이트 모양이 바뀜 | 사이트마다 따로 실패. 3일 이어 실패하면 카드로 알림 |
| 사이트 이용 조건 | 결정 3-1. 요약과 링크만 담고 본문을 옮기지 않음 |
| 웹 전체 검색이라 이상한 글이 섞임 | 같은 사건을 다룬 곳이 여럿인 글을 먼저, 출처 이름을 늘 보임, 사용자가 [이 사이트 빼기] |
| 음성이 큰 메모리를 씀 | 지금 있는 차례 잡기(`da_core/heavy_job.py`)와 남은 메모리 검사를 그대로 |
| 맥 백그라운드에서 폴더를 못 씀 | 문서 · 데스크탑 · 다운로드 폴더는 등록 때 거절(지금 규칙 그대로) |

## Complexity Tracking

| 더한 것 | 까닭 |
|---|---|
| 승인 한 번으로 매일 저장 | 사람이 없는 시각의 일이다. 폴더 · 형식 · 지문으로 범위를 좁힘 |
| 레시피 종류 하나 더 | 도구를 고르는 레시피와 실행 길이 다름 |
