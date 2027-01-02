#----------------------------------------------------------------------
# 근거 번호를 눌렀을 때 보일 값 (DA-010 US3 · FR-006)
# - d_ (색인한 문서) : 제목 · 절 · 쪽 + 원문 조각 => 문서 검색 포트(get_document)로 읽음, 권한 확인도 거기서
# - f_ (파일에서 바로 읽은 문서) : 제목 · 경로만 (1단계, 파일을 다시 열지 않음)
# - m_ (문서중앙화) : 제목 · 위치만 => 권한을 다시 확인하지 않고 글을 보여 주지 않음
#----------------------------------------------------------------------

#--------------------------------------------------------------------------------
# 호출 예시
# read_evidence = make_evidence_reader(doc_search=app.retriever, groups=['all'])
# shown = await read_evidence({'doc_id': 'd_…', 'title': '출장비 지급 기준', 'section_path': '3. 숙박비', 'page': None})
# => {'kind': 'd', 'title': …, 'section_path': …, 'page': None, 'text': '…', 'note': ''}
#--------------------------------------------------------------------------------
from typing import Awaitable, Callable

__all__ = ["make_evidence_reader", "section_snippet"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
SNIPPET_CHARS = 1500                # 원문 조각 길이
WHOLE_DOC_CHARS = 400_000           # 절을 찾으려고 읽는 문서 글 상한
LEAD_CHARS = 100                    # 찾은 절 제목 앞에 남길 글자 수 (앞 맥락)


#----------------------------------------------------------------------
# 근거 보기 함수 만들기
# -in : doc_search = 문서 검색 포트 (Retriever), groups = 보기 범위 (['인사팀', 'all'])
# -out: read_evidence = 근거 값(dict) → 화면에 보일 값(dict) 을 돌려주는 코루틴 함수
#----------------------------------------------------------------------
def make_evidence_reader(doc_search, groups:list[str])->Callable[[dict], Awaitable[dict]]:

    async def read_evidence(evidence:dict)->dict:
        doc_id = str(evidence.get("doc_id", ""))
        shown = {"doc_id": doc_id, "kind": doc_id[:1], "title": evidence.get("title", ""),
                 "section_path": evidence.get("section_path", ""), "page": evidence.get("page"), "text": "", "note": ""}
        #-------------------------------------------------------------------
        if doc_id.startswith("m_"):                     # 문서중앙화 => 글은 보여 주지 않음
            shown["note"] = "문서중앙화 문서는 권한을 다시 확인하지 않고 원문을 보여 주지 않습니다. 문서중앙화에서 열어 보세요."
            return shown
        #-------------------------------------------------------------------
        if doc_id.startswith("f_"):                     # 파일에서 바로 읽음 => 경로만 (section_path 에 들어 있음)
            shown["note"] = "파일에서 바로 읽은 문서입니다. 원문은 그 파일을 열어 보세요."
            pieces = evidence.get("pieces", [])          # [bong][2027-01-02] 훑기가 찾은 문장의 앞뒤 글 (DA-053 FR-008) => 이 대화에서 이미 읽은 글
            if len(pieces) > 0:
                shown["pieces"] = [{"section_path": piece["section_path"], "page": piece["page"], "text": piece["text"]} for piece in pieces]
            return shown
        #-------------------------------------------------------------------
        if not doc_id.startswith("d_") or doc_search is None:
            shown["note"] = "원문을 보여 줄 수 없는 근거입니다."
            return shown
        #-------------------------------------------------------------------
        # 색인한 문서 => PDF 쪽이 있으면 그 쪽, 아니면 문서 전체에서 절 제목을 찾아 그 근처
        page = evidence.get("page")
        if page is not None:
            document = await doc_search.get_document(doc_id=doc_id, groups=groups, page=page, max_chars=SNIPPET_CHARS)
        else:
            document = await doc_search.get_document(doc_id=doc_id, groups=groups, max_chars=WHOLE_DOC_CHARS)
        if document.state != "ok":
            shown["note"] = f'원문을 열 수 없습니다: {document.error}'
            return shown
        pieces = evidence.get("pieces", [])             # [bong][2027-01-01] 답이 본 조각 => 위에서 볼 수 있는 문서인지 확인한 뒤에만 (FR-024)
        if len(pieces) > 0:
            shown["pieces"] = [{"section_path": piece["section_path"], "page": piece["page"], "text": piece["text"]} for piece in pieces]
            shown["text"] = "\n\n".join(piece["text"] for piece in pieces)
            shown["section_path"], shown["page"] = "", None                # 조각마다 따로 보임
        elif page is not None:
            shown["text"] = document.text
        else:
            shown["text"] = section_snippet(text=document.text, section_path=shown["section_path"])
        # [bong][2026-12-27] 동영상에서 모델이 본 장면의 시간들 (DA-030 FR-015) => 볼 수 있는 문서인 것을 확인한 뒤에만
        looked_ms = evidence.get("looked_ms", [])
        if len(looked_ms) > 0:
            shown["looked_ms"] = looked_ms
            shown["section_path"] = ""                  # 같은 시간들이 단추로 보이므로 글로는 적지 않음
        # [bong][2026-12-29] 동영상에서 찾은 시간 => 화면이 그 장면을 보임. 찾은 시간이 없으면 모델이 본 첫 장면 (DA-024 FR-027)
        found_ms = evidence.get("found_ms")
        if found_ms is None and len(looked_ms) > 0:
            found_ms = looked_ms[0]
        if found_ms is not None:
            shown["found_ms"] = found_ms
        return shown

    return read_evidence


#----------------------------------------------------------------------
# 문서 글에서 절 근처만 잘라 내기
# -in : text = 문서 전체 글, section_path = '6. 여비 > 6.1 숙박비' (마지막 이름을 찾음)
# -out: snippet:str = 그 절 제목 조금 앞부터 SNIPPET_CHARS 자 (못 찾으면 문서 앞부분)
#----------------------------------------------------------------------
def section_snippet(text:str, section_path:str)->str:
    names = [name.strip() for name in section_path.split(">") if name.strip()]    # 절 이름들 (위 → 아래)
    start = 0
    for name in reversed(names):                        # 가장 아래 절부터 찾아봄
        position = text.find(name)
        if position >= 0:
            start = max(position - LEAD_CHARS, 0)
            break
    snippet = text[start:start + SNIPPET_CHARS]
    if start > 0:
        snippet = "…" + snippet
    if start + SNIPPET_CHARS < len(text):
        snippet = snippet + "…"
    return snippet
