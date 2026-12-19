#----------------------------------------------------------------------
# RAG 도구 블록 — search_docs (검색) · get_document (원문 열기)
# - 실제 검색은 DocSearch 포트(da_retrieve)가 하고, 여기서는 모델이 읽을 글로 바꾼다
# - ACL 그룹은 도구 인자에 없다 => 모델이 권한을 고를 수 없게
#----------------------------------------------------------------------
from langchain_core.tools import tool      # pip install langchain-core

from da_core import BlockContext, BlockInfo, Evidence, SearchHit, ToolBlock, ToolSpec, current_scope

__all__ = ["RagToolBlock"]


#----------------------------------------------------------------------
# 검색 결과 하나를 모델이 읽을 글로
# -out: text:str = '[d_…] 출장안내 · 3쪽 · 제2장 > 제7조 (section_id=12)\n본문…'
#----------------------------------------------------------------------
def _format_hit(hit:SearchHit, max_chars:int)->str:
    header = f'[{hit.doc_id}] {hit.title}'
    if hit.page_from is not None:
        header += f' · {hit.page_from}쪽'
    if len(hit.path) > 0:
        header += f' · {" > ".join(hit.path)}'
    if hit.section_id is not None:
        header += f' (section_id={hit.section_id})'

    text = hit.text
    if len(text) > max_chars:
        text = text[:max_chars] + " …(잘림)"
    return f'{header}\n{text}'


class RagToolBlock(ToolBlock):

    def info(self)->BlockInfo:
        return BlockInfo(name="rag", description="사내 문서 검색 · 원문 열기", ports=["doc_search"],
                         tools=[ToolSpec(name="search_docs"), ToolSpec(name="get_document")])

    def prompt_rules(self)->str:
        return ("- 회사 문서 · 규정 · 업무 내용에 관한 질문은 먼저 search_docs 로 찾는다.\n"
                "- 대화 중이라도 새로운 주제를 물으면 반드시 다시 검색한다. 앞의 검색 결과에 없다는 이유로 없다고 답하지 않는다.\n"
                "- 질문에 여러 주제가 있으면 주제마다 따로 검색한다.\n"
                "- 검색 결과가 잘렸거나 앞뒤 내용이 더 필요할 때만 get_document 로 그 절(section_id)을 연다.")

    def build_tools(self, context:BlockContext)->list:
        doc_search = context.ports["doc_search"]
        default_top_k = int(context.settings.get("default_top_k", 5))
        max_top_k = int(context.settings.get("max_top_k", 10))
        max_text_chars = int(context.settings.get("max_text_chars", 1500))
        document_chars = int(context.settings.get("document_chars", 8000))
        groups = list(context.groups)

        # 아래 도구의 docstring 은 모델이 읽는 설명이라, 주석 블록 대신 docstring 으로 쓴다
        @tool
        async def search_docs(query:str, top_k:int=default_top_k)->str:
            """사내 문서에서 질의와 관련된 부분을 검색한다. 결과마다 [doc_id] 출처가 붙는다.

            Args:
                query: 찾을 내용. 핵심 낱말이 들어간 한국어 질의
                top_k: 가져올 결과 수
            """
            if query.strip() == "":
                return "오류: query 가 비어 있습니다."
            limited_top_k = min(max(top_k, 1), max_top_k)           # 1 ~ 상한
            result = await doc_search.search(query=query, top_k=limited_top_k, groups=groups)
            scope = current_scope()
            scope.add_degraded(result.degraded)

            if result.status == "error":
                scope.add_degraded(["문서 검색"])
                return f'오류: 지금은 문서를 검색할 수 없습니다. ({result.error}) 추측해서 답하지 말고 검색할 수 없다고 알리세요.'
            if result.status == "empty_index":
                return "색인된 문서가 하나도 없습니다. 사용자에게 문서나 폴더 경로를 말해 먼저 인덱싱하라고 알리세요."
            if len(result.hits) == 0:
                return "검색 결과가 없습니다."

            # 인용 검사에 쓸 장부에 적고, 글로 바꿈
            blocks:list = []
            for hit in result.hits:
                scope.add_evidence(Evidence(doc_id=hit.doc_id, title=hit.title, section_path=" > ".join(hit.path),
                                            page=hit.page_from))
                blocks.append(_format_hit(hit=hit, max_chars=max_text_chars))
            return "\n\n".join(blocks)

        @tool
        async def get_document(doc_id:str, section_id:int | None=None, page:int | None=None, offset:int=0)->str:
            """문서의 원문을 연다. 긴 문서는 나눠서 준다.

            Args:
                doc_id: search_docs 결과의 [ ] 안 값. 예: d_0123456789abcdef
                section_id: 이 절만 열 때 (검색 결과에 적힌 section_id)
                page: 이 쪽만 열 때 (PDF 만)
                offset: 이어 읽을 시작 위치 (앞 결과가 알려 준 값)
            """
            clean_doc_id = doc_id.strip().strip("[]")               # 모델이 [d_…] 째로 넣는 경우
            if clean_doc_id.startswith("f_"):                       # [bong][2026-12-19] 파일에서 바로 읽은 문서의 번호
                return "오류: f_ 로 시작하는 번호는 파일에서 바로 읽은 문서입니다. read_document 로 여세요."
            document = await doc_search.get_document(doc_id=clean_doc_id, groups=groups, section_id=section_id,
                                                     page=page, offset=offset, max_chars=document_chars)
            if document.state != "ok":
                return f'오류: {document.error}'

            current_scope().add_evidence(Evidence(doc_id=document.doc_id, title=document.title,
                                                  section_path=document.section_path, page=document.page))
            header = f'[{document.doc_id}] {document.title}'
            if document.section_path:
                header += f' · {document.section_path}'
            footer = ""
            if document.next_offset is not None:
                footer = f'\n\n(전체 {document.total_chars}자 중 일부입니다. 이어 읽으려면 offset={document.next_offset})'
            return f'{header}\n{document.text}{footer}'

        return [search_docs, get_document]
