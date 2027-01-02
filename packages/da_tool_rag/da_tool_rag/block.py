#----------------------------------------------------------------------
# RAG 도구 블록 — search_docs (검색) · get_document (원문 열기)
# - 실제 검색은 DocSearch 포트(da_retrieve)가 하고, 여기서는 모델이 읽을 글로 바꾼다
# - ACL 그룹은 도구 인자에 없다 => 모델이 권한을 고를 수 없게
#----------------------------------------------------------------------
import asyncio

from langchain_core.tools import tool      # pip install langchain-core

from da_core import BlockContext, BlockInfo, Evidence, PortError, SearchHit, ToolBlock, ToolSpec, current_scope, time_range

from .narrow import cut_by_rerank, keep_by_relevance, merge_by_turn      # [bong][2026-12-21] 검색 결과 줄이기 (DA-001 T020c)

__all__ = ["RagToolBlock"]

QUESTION_MAX_CHARS = 500        # [bong][2026-12-22] 질문 그대로 검색할 때 글 길이 상한 (긴 글을 붙여 넣은 질문)
CHARS_PER_TOKEN = 4             # 넓힌 근거의 글자 상한 = 토큰 상한 × 이 값 (토큰 상한이 먼저 걸리고, 이것은 안전망)


#----------------------------------------------------------------------
# [bong][2026-12-22] 이번 검색에서 함께 찾을 '사용자 질문 그대로' 글 (DA-001 T020d)
# => 질문 하나에서 첫 검색 때만 준다
# => 앞 대화의 질문은 붙이지 않는다. 이어 묻는 질문("그 임기는?")은 모델이 지은 검색어가 맡고,
#    붙이면 정답 인용문 포함이 0.949 → 0.932 로 줄었다. 대화 중 주제가 바뀔 때 앞 주제가 섞이지도 않는다
# -in : scope = 이 질문의 장부, query = 모델이 지은 검색어
# -out: question_query:str = '' 이면 함께 찾지 않음
#----------------------------------------------------------------------
def _take_question_query(scope, query:str)->str:
    if scope.question.strip() == "" or scope.question_searched:
        return ""
    scope.question_searched = True          # 검색을 기다리기 전에 적음 => 도구가 동시에 여럿 불려도 한 번만
    question_query = scope.question.strip()[:QUESTION_MAX_CHARS]
    if question_query == query.strip():
        return ""
    return question_query


#----------------------------------------------------------------------
# 검색 결과 하나를 모델이 읽을 글로
# -out: text:str = '[d_…] 출장안내 · 3쪽 · 제2장 > 제7조 (section_id=12)\n본문…'
#----------------------------------------------------------------------
def _format_hit(hit:SearchHit, max_chars:int)->str:
    header = f'[{hit.doc_id}] {hit.title}'
    if hit.page_from is not None:
        header += f' · {hit.page_from}쪽'
    if hit.start_ms is not None:            # [bong][2026-12-24] 음성 · 동영상 (UI-001 3단계)
        header += f' · {time_range(hit.start_ms, hit.end_ms)}'
    if len(hit.path) > 0:
        header += f' · {" > ".join(hit.path)}'
    if hit.section_id is not None:
        header += f' (section_id={hit.section_id})'

    text = hit.text
    if len(text) > max_chars:
        text = text[:max_chars] + " …(잘림)"
    return f'{header}\n{text}'


#----------------------------------------------------------------------
# [bong][2026-12-29] 조각 앞에 그 문서의 저장된 값을 적음 (DA-035) => 조항 글만 보면 2027년에 끝나는 계약인지 알 수 없어서
# -in : values = {'d_…': '계약기간: 2026. 1. 1. ~ 2027. 6. 30.'}
#----------------------------------------------------------------------
def _with_filter_values(hits:list[SearchHit], values:dict[str, str])->list[SearchHit]:
    noted:list = []
    for hit in hits:
        value = values.get(hit.doc_id, "")
        mark = f'(이 문서에 저장된 값 — {value})\n'
        if value == "" or hit.text.startswith(mark):
            noted.append(hit)
        else:
            noted.append(hit.model_copy(update={"text": mark + hit.text}))
    return noted


class RagToolBlock(ToolBlock):

    uses_filters = False            # [bong][2026-12-29] search_docs 에 조건 인자를 줄지 (DA-035)

    # [bong][2026-12-29] 저장한 값의 조건으로 좁혀 찾기 (DA-035) => 켤 수 있는지는 조립기가 정해 줌
    def configure(self, settings:dict):
        self.uses_filters = settings.get("field_filters", False) is True

    def info(self)->BlockInfo:
        ports = ["doc_search"] + (["field_finder"] if self.uses_filters else [])
        return BlockInfo(name="rag", description="사내 문서 검색 · 원문 열기", ports=ports,
                         tools=[ToolSpec(name="search_docs"), ToolSpec(name="get_document")])

    # [bong][2026-12-29] 여는 문서를 가리키는 글 (DA-036)
    def document_key(self, tool_name:str, args:dict)->str:
        doc_id = str(args.get("doc_id") or "").strip().strip("[]")
        is_opened = tool_name == "get_document" and doc_id != "" and not doc_id.startswith("f_")      # f_ 는 이 도구가 열지 않음
        return doc_id if is_opened else ""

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
        # [bong][2026-12-21] 검색 결과 줄이기 (DA-001 T020c, 둘 다 기본 끔)
        keep_ratio = float(context.settings.get("keep_ratio", 0.0))                  # 리랭커 1위 점수 × 이 값 미만은 뺌
        keep_min = int(context.settings.get("keep_min", 2))                          # 리랭커 문턱에서 늘 남길 앞 순위 수
        use_relevance = bool(context.settings.get("relevance_filter", False))        # 관련 판정으로 거를지
        relevance_threshold = float(context.settings.get("relevance_threshold", 0.2))   # 이 확률 미만은 뺌
        relevance_min = int(context.settings.get("relevance_min_keep", 1))           # 판정에서 늘 남길 앞 순위 수

        # [bong][2026-12-22] 근거 채우기 (DA-001 T020d, 코드 기본값은 모두 끔)
        question_search = bool(context.settings.get("question_search", False))       # 첫 검색 때 사용자 질문 그대로도 찾을지
        expand_max_tokens = int(context.settings.get("expand_max_tokens", 0))        # 근거 하나를 같은 절로 넓힐 상한 (0=끔)
        expand_total_tokens = int(context.settings.get("expand_total_tokens", 3000))    # 검색 한 번의 근거 합 상한

        # 리랭커 점수 문턱 => 리랭커가 안 됐으면 점수가 순위 합이라 쓰지 않음
        def cut(result)->list:
            if "rerank" in result.degraded:
                return result.hits
            return cut_by_rerank(hits=result.hits, keep_ratio=keep_ratio, min_keep=keep_min)

        # [bong][2026-12-22] 답 전용 단계에서 쓸 것 (DA-001 T020h, answer_hits)
        self.doc_search = doc_search
        self.groups = groups
        self.default_top_k = default_top_k
        self.cut = cut
        self.answer_question_search = bool(context.settings.get("answer_question_search", False))
        self.answer_expand_tokens = int(context.settings.get("answer_expand_max_tokens", 0))
        self.expand_total_tokens = expand_total_tokens

        # [bong][2026-12-29] 검색 한 번 (조건 인자가 있는 도구 · 없는 도구가 함께 씀, DA-035)
        async def run_search(query:str, top_k:int, filters:str="")->str:
            if query.strip() == "":
                return "오류: query 가 비어 있습니다."
            limited_top_k = min(max(top_k, 1), max_top_k)           # 1 ~ 상한
            scope = current_scope()
            #==============================================================
            # [bong][2026-12-29] 조건이 있으면 맞는 문서를 먼저 정하고 그 안에서만 찾음 (DA-035)
            #==============================================================
            narrow:dict = {}
            filter_note:str = ""
            if filters.strip() != "":
                found = await self._filter_docs(filters=filters, scope=scope)
                if isinstance(found, str):                          # 조건이 틀렸거나 맞는 문서가 없음 => 넓혀 찾지 않음
                    return found
                narrow, filter_note = {"included": found[0]}, found[1]
                limited_top_k = max(limited_top_k, min(len(found[0]), max_top_k))      # 맞는 문서가 7건인데 5개만 가져오면 조항 있는 문서를 놓침 (12-29 측정)
            else:
                scope.has_open_search = True
            # [bong][2026-12-22] 첫 검색이면 사용자 질문 그대로도 함께 찾음 (DA-001 T020d)
            question_query:str = ""
            if question_search:
                question_query = _take_question_query(scope=scope, query=query)
            searches = [doc_search.search(query=query, top_k=limited_top_k, groups=groups, **narrow)]
            if question_query:
                searches.append(doc_search.search(query=question_query, top_k=limited_top_k, groups=groups, **narrow))
            results = await asyncio.gather(*searches)
            result = results[0]
            for one_result in results:
                scope.add_degraded(one_result.degraded)

            if result.status == "error":
                scope.add_degraded(["문서 검색"])
                return f'오류: 지금은 문서를 검색할 수 없습니다. ({result.error}) 추측해서 답하지 말고 검색할 수 없다고 알리세요.'
            if result.status == "empty_index":
                return "색인된 문서가 하나도 없습니다. 사용자에게 문서나 폴더 경로를 말해 먼저 인덱싱하라고 알리세요."

            # [bong][2026-12-21] 질문과 먼 조각 빼기 (DA-001 T020c)
            # [bong][2026-12-22] 질문 그대로 찾은 것도 따로 줄인 뒤 합침 (그 검색만 실패하면 hits 가 비어 있어 그대로 지나감)
            # [bong][2026-12-29] 조건으로 좁힌 검색은 문턱으로 줄이지 않음 => 맞는 문서가 점수 때문에 빠지면 안 됨 (DA-035)
            shorten = (lambda found: found.hits) if narrow else cut
            hits = shorten(result)
            if len(results) > 1:
                hits = merge_by_turn(first=hits, second=shorten(results[1]))
            if len(hits) == 0:
                return "검색 결과가 없습니다." + filter_note
            if use_relevance:
                probs = await doc_search.judge_relevance(query=query, hits=hits)
                if probs is None:
                    scope.add_degraded(["관련 판정"])                  # 판정 서버가 안 되면 거르지 않고 그대로
                else:
                    hits = keep_by_relevance(hits=hits, probs=probs, threshold=relevance_threshold,
                                             min_keep=relevance_min)
            if len(hits) == 0:
                return "검색 결과 중 질문과 관련된 내용이 없습니다."

            if narrow:                      # [bong][2026-12-29] DA-035
                hits = _with_filter_values(hits=hits, values=scope.filter_values)
            scope.add_hits(hits)            # [bong][2026-12-22] 답 전용 단계의 근거 (DA-001 T020h, 넓히기 전 조각)

            # [bong][2026-12-22] 같은 절로 넓히기 (DA-001 T020d)
            max_chars = max_text_chars
            if expand_max_tokens > 0:
                expanded = await doc_search.expand_sections(hits=hits, max_tokens=expand_max_tokens,
                                                            total_max_tokens=expand_total_tokens)
                if expanded is None:
                    scope.add_degraded(["절 넓히기"])                  # 저장소가 안 되면 찾은 조각 그대로
                else:
                    hits = expanded
                    max_chars = max(max_text_chars, expand_max_tokens * CHARS_PER_TOKEN)

            # 인용 검사에 쓸 장부에 적고, 글로 바꿈
            blocks:list = []
            for hit in hits:
                scope.add_evidence(Evidence(doc_id=hit.doc_id, title=hit.title, section_path=" > ".join(hit.path),
                                            page=hit.page_from))
                blocks.append(_format_hit(hit=hit, max_chars=max_chars))
            return "\n\n".join(blocks) + filter_note

        # 아래 도구의 docstring 은 모델이 읽는 설명이라, 주석 블록 대신 docstring 으로 쓴다
        @tool
        async def search_docs(query:str, top_k:int=default_top_k)->str:
            """사내 문서에서 질의와 관련된 부분을 검색한다. 결과마다 [doc_id] 출처가 붙는다.

            Args:
                query: 찾을 내용. 핵심 낱말이 들어간 한국어 질의
                top_k: 가져올 결과 수
            """
            return await run_search(query=query, top_k=top_k)

        if self.uses_filters:               # [bong][2026-12-29] 조건 인자가 있는 도구로 바꿈 (DA-035)
            self.field_finder = context.ports["field_finder"]

            @tool("search_docs")
            async def search_filtered(query:str, top_k:int=default_top_k, filters:str="")->str:
                """사내 문서에서 질의와 관련된 부분을 검색한다. 결과마다 [doc_id] 출처가 붙는다.

                Args:
                    query: 찾을 내용. 핵심 낱말이 들어간 한국어 질의
                    top_k: 가져올 결과 수
                    filters: 색인에 저장된 금액 · 날짜 · 기간 조건에 맞는 문서 안에서만 찾을 때. 사용자가 그런 조건을 말했을 때만, 말한 쪽만 쓰고, 아니면 비운다. 숫자 · 해는 말한 그대로 적는다: 이전 · 까지 · 이하는 <=, 전 · 미만은 <, 이후 · 이상은 >=, 넘는 것은 > ("2023년 이전" 은 <= 2023, "2027년 6월 말까지" 는 <= 2027-06). 예: 계약금액 >= 100000000; 계약기간.끝 between 2027 2027
                """
                return await run_search(query=query, top_k=top_k, filters=filters)
            search_docs = search_filtered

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
                return "오류: f_ 로 시작하는 번호는 파일에서 바로 읽은 문서입니다. 번호 말고 문서 이름을 read_document 에 넣어 여세요."      # [bong][2027-01-02] 번호를 그대로 넣어 못 여는 일이 있었음
            document = await doc_search.get_document(doc_id=clean_doc_id, groups=groups, section_id=section_id,
                                                     page=page, offset=offset, max_chars=document_chars)
            if document.state != "ok":
                return f'오류: {document.error}'

            current_scope().add_evidence(Evidence(doc_id=document.doc_id, title=document.title,
                                                  section_path=document.section_path, page=document.page))
            # [bong][2026-12-22] 연 원문도 답 전용 단계의 근거 (T020h). 조각 번호 자리에는 연 위치를 적음
            place = f'{document.doc_id}@{section_id}:{page}:{offset}'
            current_scope().add_hits([SearchHit(chunk_id=place, doc_id=document.doc_id, title=document.title,
                                                text=document.text)])
            header = f'[{document.doc_id}] {document.title}'
            if document.section_path:
                header += f' · {document.section_path}'
            footer = ""
            if document.next_offset is not None:
                footer = f'\n\n(전체 {document.total_chars}자 중 일부입니다. 이어 읽으려면 offset={document.next_offset})'
            return f'{header}\n{document.text}{footer}'

        return [search_docs, get_document]

    #------------------------------------------------------------------
    # [bong][2026-12-29] 조건에 맞는 문서 정하기 (DA-035)
    # -in : filters = '계약기간.끝 between 2027-01-01 2027-12-31'
    # -out: (doc_ids, 결과 끝에 붙일 알림) | str = 모델에 그대로 돌려줄 글 (조건이 틀림 · 맞는 문서 없음)
    #------------------------------------------------------------------
    async def _filter_docs(self, filters:str, scope)->tuple[list[str], str] | str:
        try:
            result = await self.field_finder.find(filters=filters, groups=self.groups)
        except PortError as e:
            scope.add_degraded(["저장된 값 찾기"])
            return f'오류: 저장된 값을 찾을 수 없습니다 ({e.message}). 추측해서 답하지 말고 찾을 수 없다고 알리세요.'
        if result.error != "":
            return f'오류: {result.error}'
        # 1) 답 전용 단계도 같은 문서들만 보게 적음
        doc_ids = [match.doc_id for match in result.matches]
        scope.filtered_doc_ids = sorted(set(scope.filtered_doc_ids or []) | set(doc_ids))
        for match in result.matches:
            texts = [f'{record.field}: {record.value}' for record in match.values]
            scope.filter_values[match.doc_id] = " · ".join(texts)
        # 2) 빼고 알릴 것
        left_out:list = []
        if len(result.stale_titles) > 0:
            left_out.append(f'저장한 뒤 바뀐 문서 {len(result.stale_titles)}건')
        if len(result.unknown_titles) > 0:
            left_out.append(f'조건에 맞는지 모르는 문서 {len(result.unknown_titles)}건')
        left_out_text = f' {" · ".join(left_out)}은 뺐습니다.' if len(left_out) > 0 else ""
        if len(doc_ids) == 0:
            return f'조건에 맞는 문서가 없습니다.{left_out_text} 조건을 빼고 다시 찾지 말고, 없다고 답하세요.'
        return doc_ids, f'\n\n(조건에 맞는 문서 {len(doc_ids)}건 안에서만 찾았습니다.{left_out_text})'

    #------------------------------------------------------------------
    # [bong][2026-12-22] 답 전용 단계에 넘길 근거 (DA-001 T020h)
    # => 에이전트가 보는 도구 결과는 그대로 두고, 답을 쓸 때만 근거를 채운다 (T020d 는 도구 결과를 늘려 새 글 저장이 줄었음)
    # => 도구가 찾은 조각이 없으면(먼저 검색, T020i) 질문으로 찾는다
    # -in : scope = 이 질문의 장부, query = 사용자 질문 (이어 묻는 말이면 앞 질문까지)
    # -out: hits:list[SearchHit] (찾은 것이 없으면 [])
    #------------------------------------------------------------------
    async def answer_hits(self, scope, query:str)->list | None:
        # 1) 질문 그대로도 찾아 번갈아 합침
        hits = list(scope.hits)
        # [bong][2026-12-29] 조건을 붙인 검색만 했으면 그 문서들 안에서만 (DA-035 FR-010)
        narrow:dict = {}
        if scope.filtered_doc_ids is not None and not scope.has_open_search:
            narrow = {"included": scope.filtered_doc_ids}
        if narrow.get("included") == []:        # 맞는 문서가 없었음 => 넓혀 찾지 않음
            return hits
        if self.answer_question_search or len(hits) == 0:
            result = await self.doc_search.search(query=query[:QUESTION_MAX_CHARS], top_k=self.default_top_k,
                                                  groups=self.groups, **narrow)
            scope.add_degraded(result.degraded)
            found = result.hits if narrow else self.cut(result)
            if narrow:
                found = _with_filter_values(hits=found, values=scope.filter_values)
            hits = merge_by_turn(first=hits, second=found)
        # 2) 같은 절로 넓힘 (안 되면 찾은 조각 그대로)
        if self.answer_expand_tokens > 0 and len(hits) > 0:
            expanded = await self.doc_search.expand_sections(hits=hits, max_tokens=self.answer_expand_tokens,
                                                             total_max_tokens=self.expand_total_tokens)
            if expanded is None:
                scope.add_degraded(["절 넓히기"])
            else:
                hits = expanded
        # 3) 새로 들어온 문서도 인용할 수 있게 장부에 적음
        for hit in hits:
            scope.add_evidence(Evidence(doc_id=hit.doc_id, title=hit.title, section_path=" > ".join(hit.path),
                                        page=hit.page_from))
        return hits
