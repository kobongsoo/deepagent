# Feature Specification: 웹 문서(HTML)로 저장하고, 없는 형식은 알리고 .md 로 (DA-009 12판)

- **Feature ID**: DA-009 · **작성일**: 2027-01-02 · **판**: v12 · **상태**: 구현 · 확인 끝(2027-01-02). 남은 것: 윈도우에서 열어 보기
- **기준 커밋**: deepagent `0f82714` 에 커밋 전 변경을 더한 것 · **백로그 ID**: 없음 (사용자 요청)
- **바탕**: [spec-v11.md](spec-v11.md). 이 판에는 더한 것만 적는다.
- **입력(사용자 요청)**: "html 저장을 지원하고, json · xml 처럼 지원하지 않는 형식이면 '저장형식을 지원하지 않아서 .md로 저장합니다.' 라고 알리고 .md 로 저장해 달라"

## 1. 사용자 이야기

### US19 — 부탁한 형식으로, 안 되면 알리고 저장 (P1)

까닭: 없는 형식을 부탁하면 도구가 거절만 해서, 저장된 파일 없이 글로 답하고 끝났다.

1. **Given** 녹음이나 문서, **When** ".html 문서로 만들어줘", **Then** 브라우저로 바로 열리는 파일 하나가 저장된다.
2. **Given** "json 파일로 저장해줘", **When** 저장을 물을 때, **Then** 웹은 팝업으로, 터미널은 승인 글 첫 줄로 `저장형식(.json)을 지원하지 않아서 .md로 저장합니다.` 를 보이고, 승인하면 `.md` 로 저장한다. 거절하면 저장하지 않는다.
3. **Given** 모델이 확장자를 빼고 저장하려 한다, **When** 질문에 ".html" 이 있다, **Then** 한 번 돌려보내 확장자를 붙이게 한다.

## 2. 요구사항

- **FR-075**: 저장 형식은 `.md` · `.txt` · `.docx` · `.hwpx` · `.xlsx` · `.pptx` · `.html` 이다. `.html` 은 내 PC에만 저장한다(문서중앙화 커넥터는 받지 않음).
- **FR-076**: `.html` 은 파일 하나로 끝난다. 모양 · 그림 · 차트 · 도식을 안에 담고, 스크립트와 바깥 주소는 넣지 않는다. 문서 속 태그는 글자로만 보인다.
- **FR-077**: 없는 형식은 `.md` 로 바꾸고 저장 전에 알린다. 파일 이름의 확장자가 옛 형식이면 만들 수 있는 쪽으로 바꾼다(`.hwp` → `.hwpx`, `.doc` → `.docx`, `.xls` · `.csv` → `.xlsx`, `.ppt` → `.pptx`, `.htm` → `.html`). 양식을 쓸 때와 설정에서 `.md` 를 뺀 때는 예전처럼 거절한다.
- **FR-078**: 모델이 확장자를 빼면 질문에서 형식을 읽는다. 만들 수 있는 형식이면 한 번 돌려보내고, 없는 형식이면 알림을 띄운다. "a.json 을 읽고 저장해줘" 처럼 저장할 형식이 아닌 말은 세지 않는다.

관리자의 형식 제한(DA-034)은 바꾸기 전의 형식으로 판정한다.

## 3. 결과 (2027-01-02)

실제 모델(qwen4 35B-A3B 25% 판)에 한 번씩 부탁했다.

| 부탁 | 결과 |
|---|---|
| json · xml · pdf · yaml 로 저장 | 4번 모두 알림이 뜨고 `.md` 저장 (yaml 은 처음에 앞 시험과 파일 이름이 같아 저장되지 않아 다시 함) |
| html · docx 로 저장 | 부탁한 형식으로 저장 |
| 12분 34초 녹음을 붙이고 ".html 문서로 만들어줘" | `.html` 저장, 21초 |

처음에는 모델이 `json` 과 `.html` 부탁에 확장자를 빼고 불러 알림 없이 `.md` 가 되었다. FR-078 은 그래서 더했다.

![형식 알림](images/저장형식_사용설명서_20270102/01_형식알림팝업.jpg)

## 4. 고친 곳

| 파일 | 하는 일 |
|---|---|
| `packages/da_tool_document/da_tool_document/html_file.py` (새) | Markdown → HTML |
| `write_file.py` (같은 폴더) | `replace_extension` · `missing_extension` · `format_notice` |
| `create_block.py` (같은 폴더) | 승인 글 · 저장 결과 글에 알림 |
| `packages/da_core/da_core/runscope.py` · `packages/da_app/da_app/web/session.py` · `static/app.js` | 팝업 |
| `packages/da_tool_mpower/da_tool_mpower/save_block.py` | 문서중앙화의 `.html` 거절 |

시험: `tests/test_html_file.py` · `tests/test_document.py`
