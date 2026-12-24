#----------------------------------------------------------------------
# 도면 · 사진 · 녹음 · 동영상 찾기 도구 블록 — find_media (말로 찾기) · find_similar (파일로 비슷한 것 찾기)  (UI-001 2 · 3단계)
# - 실제로 찾는 일은 UNI-INDEX 라이브러리가 한다. 여기서는 읽어도 되는 파일인지 보고, 결과를 모델이 읽을 글로 바꾼다
# - 질문으로 준 파일을 찾는 방법 · 읽기 폴더 · 권한 확인은 ReadToolBlock 의 것을 물려받는다
# - 켜기 : 설정 [store.uni.media].enabled = true (꺼져 있으면 이 블록은 모델에 보이지 않음)
#
# 호출 예시 (모델이 부름)
# find_media(query="굴착기 붐 도면")  ·  find_similar(path="현장사진.jpg", only_drawings=True)
#----------------------------------------------------------------------
import asyncio

from langchain_core.tools import tool      # pip install langchain-core

from da_core import BlockContext, BlockInfo, Evidence, MediaHit, PortError, ToolSpec, current_scope, nfc, time_range

from .read_block import ReadToolBlock, _format_candidates, file_hash

__all__ = ["MediaToolBlock"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
KIND_NAMES = {"cad": "도면", "cad3d": "3D 캐드", "image": "이미지", "video": "동영상", "audio": "녹음"}
MAX_RESULTS = 10
SNIPPET_CHARS = 300                 # 글로 찾은 결과에서 보여 줄 글자 수


# 찾은 매체 하나 → 한 줄  '[d_…] 펌프조립도 (도면 · dxf) 비슷한 정도 0.91 — /문서/펌프조립도.dxf'
def _format_media(hit:MediaHit)->str:
    kind = KIND_NAMES.get(hit.kind, hit.kind)
    line = f'[{hit.doc_id}] {hit.title} ({kind} · {hit.format})'
    if hit.page is not None and hit.page > 1:
        line += f' {hit.page}쪽'
    if hit.start_ms is not None:
        line += f' {time_range(hit.start_ms, hit.end_ms)} 장면'
    return f'{line} 비슷한 정도 {hit.score:.2f} — {hit.path}'


#######################################################################################################
# 블록
#######################################################################################################
class MediaToolBlock(ReadToolBlock):

    def info(self)->BlockInfo:
        return BlockInfo(name="media", description="도면 · 사진 찾기", ports=["doc_parser", "doc_search", "media_search"],
                         tools=[ToolSpec(name="find_media", for_subagents=False), ToolSpec(name="find_similar", for_subagents=False)])

    def prompt_rules(self)->str:
        return ("- 도면 · 사진 · 그림 · 녹음 · 동영상을 찾아 달라고 하면 find_media 로 찾는다. 결과에 시간(예: 3분 20초 ~ 3분 50초)이 있으면 답에 함께 적는다. 사용자가 이미지나 도면 파일을 주며 비슷한 것을 찾으면 find_similar 를 쓴다.")

    def build_tools(self, context:BlockContext)->list:
        # 1) 설정
        self._setup(context)
        self.media_search = context.ports["media_search"]
        top_k = int(context.settings.get("top_k", 5))

        # 2) 도구 — docstring 은 모델이 읽는 설명
        @tool
        async def find_media(query:str)->str:
            """색인한 도면 · 3D 캐드 · 사진 · 녹음 · 동영상 파일을 말로 찾는다. 적힌 글자나 녹음에서 말한 내용으로도, 생김새로도 찾는다.

            Args:
                query: 찾을 것의 내용 또는 생김새. 예: 원심펌프 조립 도면, 노란 크레인 사진, 배관 누수를 얘기한 회의
            """
            return await self._find_by_words(query=query.strip(), top_k=min(max(top_k, 1), MAX_RESULTS))

        @tool
        async def find_similar(path:str, only_drawings:bool=False)->str:
            """이미지나 도면 파일 하나를 주면, 색인한 것 가운데 생김새가 비슷한 도면 · 3D 캐드 · 사진 · 동영상 장면을 찾는다.

            Args:
                path: 사용자가 말한 이미지(jpg · png …)나 도면(dxf · dwg · step · stl …) 파일의 경로나 이름 그대로
                only_drawings: 도면과 3D 캐드만 찾으려면 true
            """
            return await self._find_by_file(path_text=path, only_drawings=only_drawings, top_k=min(max(top_k, 1), MAX_RESULTS))

        return [find_media, find_similar]

    #------------------------------------------------------------------
    # 말로 찾기 => 글자로 찾은 것과 생김새로 찾은 것을 따로 보여 줌 (섞으면 순위가 나빠짐, UI-001 5-2절)
    #------------------------------------------------------------------
    async def _find_by_words(self, query:str, top_k:int)->str:
        if query == "":
            return "오류: query 가 비어 있습니다."
        try:
            result = await self.media_search.find_media(query=query, top_k=top_k, groups=self.groups)
        except PortError as e:
            current_scope().add_degraded(["도면 · 사진 찾기"])
            return f'오류: 지금은 도면 · 사진 · 녹음 · 동영상을 찾을 수 없습니다. ({e}) 추측해서 답하지 말고 찾을 수 없다고 알리세요.'
        current_scope().add_degraded(result.degraded)
        if len(result.hits) == 0 and len(result.media_hits) == 0 and len(result.model_hits) == 0:
            return "색인한 도면 · 사진 · 녹음 · 동영상 가운데 찾은 것이 없습니다."

        # 1) 글자로 찾은 것 (같은 파일은 한 번만. 녹음 · 동영상은 자리마다)
        lines:list = []
        shown_ids:set = set()
        for hit in result.hits:
            place = time_range(hit.start_ms, hit.end_ms)
            if place == "" and hit.doc_id in shown_ids:
                continue
            shown_ids.add(hit.doc_id)
            self._note(doc_id=hit.doc_id, title=hit.title)
            head = f'[{hit.doc_id}] {hit.title}'
            label = "적힌 글"
            if place != "":
                head += f' · {place}'
                label = "말하거나 적힌 글"
            lines.append(f'{head}\n  {label}: {" ".join(hit.text.split())[:SNIPPET_CHARS]}')
        if len(lines) > 0:
            lines.insert(0, "■ 적힌 글자 · 말한 내용 · 이름으로 찾은 것")

        # 2) 생김새로 찾은 것
        if len(result.media_hits) > 0:
            lines.append("■ 생김새로 찾은 것 (질문과 가까운 순서일 뿐, 맞는 것이 없을 수도 있음)")
        for hit in result.media_hits:
            self._note(doc_id=hit.doc_id, title=hit.title)
            lines.append(_format_media(hit))
        self._add_models(lines=lines, hits=result.model_hits)
        return "\n".join(lines)

    # [bong][2026-12-24] 3D 캐드는 따로 보여 줌 => 한 줄로 세우면 3D 끼리 가까워 도면을 밀어냄 (UI-001 4단계)
    def _add_models(self, lines:list, hits:list[MediaHit]):
        if len(hits) > 0:
            lines.append("■ 생김새가 가까운 3D 캐드 (맞는 것이 없을 수도 있음)")
        for hit in hits:
            self._note(doc_id=hit.doc_id, title=hit.title)
            lines.append(_format_media(hit))

    #------------------------------------------------------------------
    # 파일로 찾기
    # -in : path_text = '현장사진.jpg' | '/문서/도면/펌프.dxf'
    #------------------------------------------------------------------
    async def _find_by_file(self, path_text:str, only_drawings:bool, top_k:int)->str:
        # 1) 읽어도 되는 파일인지
        located = await asyncio.to_thread(self.finder.locate, path_text)
        if located.error != "":
            return f'오류: {located.error}'
        if len(located.candidates) > 0:
            return _format_candidates(located.candidates)

        # 2) 색인된 파일이면 볼 수 있는 것인지 (read_document 와 같은 확인)
        try:
            content_hash = await asyncio.to_thread(file_hash, located.path)
        except OSError as e:
            return f'오류: 파일을 열 수 없습니다: {e.strerror}'
        index_state = await self.doc_search.check_file(path=located.canonical, content_hash=content_hash, groups=self.groups)
        if index_state.state == "forbidden":
            return "오류: 지금 보기 범위로는 읽을 수 없는 파일입니다. 권한이 없다고 알리세요."
        if index_state.state == "error":
            return f'오류: 파일 권한을 확인할 수 없어 열지 않았습니다. ({index_state.error})'

        # 3) 찾기 (질문 파일 자신은 결과에서 뺌)
        kinds = ["cad", "cad3d"] if only_drawings else None      # [bong][2026-12-24] 3D 캐드도 도면으로 봄
        try:
            result = await self.media_search.find_similar(path=located.path, top_k=top_k + 1, groups=self.groups, kinds=kinds)
        except PortError as e:
            return f'오류: 비슷한 것을 찾지 못했습니다. ({e}) 추측해서 답하지 마세요.'
        current_scope().add_degraded(result.degraded)
        hits = [hit for hit in result.hits if hit.path != located.canonical][:top_k]
        model_hits = [hit for hit in result.model_hits if hit.path != located.canonical][:top_k]
        if len(hits) == 0 and len(model_hits) == 0:
            if "stale_media" in result.degraded:
                return "색인한 도면 · 사진이 지금과 다른 모델로 만들어져 견줄 수 없습니다. 다시 색인해야 한다고 알리세요."
            return "견줄 도면 · 사진이 색인에 없습니다. 사용자에게 폴더를 먼저 인덱싱하라고 알리세요."

        # 4) 모델이 읽을 글로
        lines = [f'{nfc(path_text.strip())} 와 생김새가 비슷한 순서입니다. 비슷한 것이 없어도 가장 가까운 것이 나오므로, 같은 것이라고 단정하지 말고 '
                 f'사용자에게 직접 확인하라고 알리세요.']
        for hit in hits:
            self._note(doc_id=hit.doc_id, title=hit.title)
            lines.append(_format_media(hit))
        self._add_models(lines=lines, hits=model_hits)
        return "\n".join(lines)

    # 인용 검사에 쓸 장부에 적기
    def _note(self, doc_id:str, title:str):
        current_scope().add_evidence(Evidence(doc_id=doc_id, title=title))
