#----------------------------------------------------------------------
# 문서중앙화 도구 블록 — mpower_list · mpower_search · mpower_read (모두 읽기)
# - 연결은 사용자가 /connect mpower 로 한다. 도구에는 서버 주소 · 아이디 · 비밀번호 인자가 없다
#----------------------------------------------------------------------
from langchain_core.tools import tool      # pip install langchain-core

from da_core import BlockContext, BlockInfo, MpowerReader, ToolBlock, ToolSpec

__all__ = ["MpowerToolBlock"]


class MpowerToolBlock(ToolBlock):

    def info(self)->BlockInfo:
        return BlockInfo(name="mpower", description="문서중앙화 둘러보기 · 찾기 · 읽기", ports=["mpower"],
                         tools=[ToolSpec(name="mpower_list", for_subagents=False),
                                ToolSpec(name="mpower_search", for_subagents=False),
                                ToolSpec(name="mpower_read", for_subagents=False)])

    # [bong][2026-12-29] 여는 문서를 가리키는 글 (DA-036)
    def document_key(self, tool_name:str, args:dict)->str:
        # 파일 번호는 커넥터가 (폴더, 파일) 로 만든 값이라 같은 파일이면 늘 같음
        return str(args.get("file") or "").strip().strip("[]") if tool_name == "mpower_read" else ""

    def prompt_rules(self)->str:
        # 비워 둠 => 시스템 프롬프트에 한 줄만 더해도 다른 질문에서 도구를 덜 부르는 일이 있었다 (DA-004 측정)
        return ""

    def build_tools(self, context:BlockContext)->list:
        browser:MpowerReader = context.ports["mpower"]      # [bong][2026-12-19] 늘 커넥터 프로그램에 시킴 (DA-007)

        # docstring 은 모델이 읽는 설명
        # [bong][2026-12-20] 사용자가 제품 이름 "엠파워"로 불러도 고르게 이름을 함께 적음 (없으면 search_docs 로 가는 질문이 있었음)
        @tool
        async def mpower_list(folder:str="", offset:int=0)->str:
            """사용자가 문서중앙화(엠파워) · 내 문서함 · 프로젝트의 폴더를 보여 달라고 할 때만, 그 폴더 안의 폴더와 파일을 본다.

            Args:
                folder: 폴더 경로(예: '내 폴더', '프로젝트/신제품 기획')나 목록에 나온 '#3' 번호. 비우면 맨 위
                offset: 이어 볼 시작 위치 (앞 결과가 알려 준 값)
            """
            return await browser.list_folder(folder=folder, offset=offset)

        @tool
        async def mpower_search(query:str, folder:str="", in_content:bool=False)->str:
            """사용자가 문서중앙화(엠파워) · 내 문서함 · 프로젝트에서 찾으라고 할 때만, 그 안의 파일을 이름으로 찾는다. 그런 말이 없는 질문은 search_docs 로 찾는다.
            문서중앙화는 보기만 할 수 있다. 옮기기 · 고치기 · 지우기 · 공유는 할 수 없다고 바로 답한다.

            Args:
                query: 찾을 낱말 (예: '원가'). 본문에서 찾을 때는 묻는 내용 (예: '포장비 비중')
                folder: 찾을 폴더 경로나 '#3' 번호. 비우면 내 폴더와 모든 프로젝트
                in_content: 사용자가 본문에서 찾으라고 했거나 문서에 적힌 내용을 물었으면 true. 파일 이름으로만 찾을 때는 false
            """
            return await browser.search(query=query, folder=folder, in_content=in_content)

        @tool
        async def mpower_read(file:str, offset:int=0)->str:
            """문서중앙화(엠파워)의 파일 하나를 읽는다. mpower_list 나 mpower_search 결과에 나온 번호가 있어야 한다.

            Args:
                file: 결과에 나온 파일 번호 (예: 'm_5b20c9e1f7a34d06')
                offset: 이어 읽을 시작 위치 (앞 결과가 알려 준 값)
            """
            return await browser.read(file=file, offset=offset)

        return [mpower_list, mpower_search, mpower_read]
