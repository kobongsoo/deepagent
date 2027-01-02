# Implementation Plan: 문서의 [확인 필요]를 눈에 띄게 (DA-046)

| 결정 | 까닭 |
|---|---|
| 무엇을 표시로 볼지는 `da_tool_document/check_marks.py`의 `CHECK_TEXT` 한 곳에서 정함 | 형식마다 규칙이 갈라지지 않게. 화면의 `DOC_CHECK`(doc_preview.js)와 같은지는 시험이 지킴 |
| 문서를 다 만든 뒤 조각을 나눠 모양을 바꿈 | 표지 · 카드 · 표 · 도식이 저마다 글을 넣어도 한 번에 적용됨 |
| 템플릿은 넣는 값에만 적용 | 템플릿에 원래 있던 글은 바꾸지 않음 |
| 한글은 원래 글자 모양을 베껴 색 · 바탕 · 굵게만 바꾼 것을 더함 | 글꼴과 크기를 지킴 |
| 워드는 형광펜(highlight)을 씀 | 사용자가 [형광펜 없음]으로 바로 지울 수 있음 |
| 엑셀은 칸 전체 | 칸 안의 일부만 칠할 수 없음 |
| `hwpx_file.py` · `xlsx_file.py`는 고치지 않고 다 만든 파일에 모양을 더함 | 커넥터가 이 두 파일을 그대로 복사해 씀(`test_connector_copies_are_the_same`). 표시가 없는 문서는 전과 똑같은 파일이 됨 |
| 그림 찾기(finder)를 주지 않은 저장은 색 없음 | 커넥터의 허락 목록이 색 글자 한글 · 색이 든 엑셀을 거절함. 엑셀 저장은 `mpower_save`가 늘 색 없는 길로 보냄 |

고친 파일: `check_marks.py`(새로) · `hwpx_extras.py` · `hwpx_template.py` · `docx_file.py` · `docx_extras.py` · `docx_template.py` · `pptx_file.py` · `pptx_cards.py` · `look_pptx.py` · `office_writer.py`, `da_tool_mpower/save_block.py`, 웹 `doc_preview.js` · `app.css`, 시험 `tests/test_check_marks.py`.
