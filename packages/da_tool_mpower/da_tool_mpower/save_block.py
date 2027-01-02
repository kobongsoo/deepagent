#----------------------------------------------------------------------
# 문서중앙화 저장 도구 블록 — mpower_save (내 폴더에 새 문서 저장, 커넥터의 MC-001)
# - 기본은 꺼짐. 설정 [tools].enabled 에 "mpower_save" 를 더해야 생긴다
# - 허락은 커넥터의 브라우저 확인 화면에서 파일마다 받는다 => 여기서(터미널) 또 묻지 않는다
# - 덮어쓰기 · 고치기 · 지우기는 없다. 폴더 · 이름 · 내용 검사는 커넥터가 한다
#----------------------------------------------------------------------
import os
import re

from langchain_core.tools import tool      # pip install langchain-core

from da_core import BlockContext, BlockInfo, MpowerSaver, ToolBlock, ToolSpec

__all__ = ["MpowerSaveBlock"]

# 답에 붙는 근거 번호 ' [m_605694cf13de6bd5]' => 저장한 문서를 받는 사람에게는 뜻이 없어 뺀다
SOURCE_NUMBER = re.compile(r"[ \t]*\[m_[0-9a-f]{16}\]")


class MpowerSaveBlock(ToolBlock):

    def info(self)->BlockInfo:
        # outside_time_budget : 사용자가 내용을 읽고 정하는 시간은 질문의 시간 상한에 넣지 않음
        save_spec = ToolSpec(name="mpower_save", side_effect="external", for_subagents=False, outside_time_budget=True,
                             review_arg="content",          # [bong][2026-12-23] DA-015
                             guarded_args=["file_name", "folder"])      # [bong][2026-12-25] DA-023
        return BlockInfo(name="mpower_save", description="문서중앙화의 내 폴더에 새 문서 저장", ports=["mpower_saver", "file_writer"],
                         optional_ports=["rich_file_writer"],       # [bong][2027-01-01] DA-009 US17
                         tools=[save_spec])

    def prompt_rules(self)->str:
        return ""                                           # 비워 둠 (이유는 block.py 와 같음)

    # 터미널에서는 묻지 않음 => 커넥터가 확인 화면에서 올릴 글을 모두 보여 주고 묻는다. 거기서 누르지 않으면 올라가지 않는다
    def approval_reason(self, tool_name:str, args:dict, user_texts:list[str])->str:
        return ""

    def build_tools(self, context:BlockContext)->list:
        saver:MpowerSaver = context.ports["mpower_saver"]
        # [bong][2026-12-31] .pptx 도 저장 (DA-009 T028) => 커넥터 0.9.0 부터 받음. 낮은 판이면 커넥터가 까닭을 알리고 거절 (MC-009)
        # [bong][2026-12-21] 워드만 만들던 포트를 형식마다 고르는 포트로 바꿈 (.hwpx · .xlsx 추가, DA-009)
        write_file = context.ports["file_writer"]           # (이름, Markdown 글) → 파일 내용 (da_app 이 이어 줌)

        # [bong][2027-01-01] 차트 · 그림 · 도식까지 넣는 변환 (DA-009 US17) => 커넥터가 0.10.0 이상일 때만 씀. 포트가 없으면 예전 변환
        write_rich_file = context.ports.get("rich_file_writer")
        takes_pictures = getattr(saver, "takes_pictures", None)

        # docstring 은 모델이 읽는 설명
        @tool
        async def mpower_save(file_name:str, content:str, folder:str="내 폴더")->str:
            """사용자가 문서중앙화(엠파워)의 내문서 · 내 폴더에 저장하라고 할 때만, 그곳에 새 문서를 저장한다.

            Args:
                file_name: 파일 이름만. 예: 출장비 정리.docx (.docx · .hwpx · .xlsx · .pptx · .md · .txt — 한글은 .hwpx, 엑셀은 .xlsx, 파워포인트는 .pptx — '# 제목' 한 번 뒤 '## ' 마다 슬라이드 한 장)
                content: Markdown 내용 전체. 워드 · 한글 · 파워포인트에서 쓸 수 있는 것: 숫자 표 바로 윗줄에 '[차트: 막대] 제목' 을 쓰면 차트가 된다(막대 · 가로막대 · 선 · 원, 확인된 숫자만). '[도식: 흐름] 제목' 바로 아래에 단계를 번호 목록으로 쓰면 화살표로 이은 상자가 된다. 사용자가 붙이거나 방금 만든 그림은 한 줄에 '![설명](파일이름)' 으로 넣는다
                folder: 내 폴더나 그 아래. 예: '내 폴더/보고서'
            """
            name = file_name.strip()
            if os.path.splitext(name)[1] == "":
                name += ".docx"
            if name.lower().endswith(".html"):              # [bong][2027-01-02] 내 PC에는 저장하지만 커넥터가 받지 않는 형식 (DA-009 US19)
                return "오류: 문서중앙화에는 .html 을 저장할 수 없습니다. 저장하지 않았습니다. — 저장했다고 말하지 마세요."
            text = content.replace("\r\n", "\n")
            text = SOURCE_NUMBER.sub("", text).strip() + "\n"
            try:
                # [bong][2027-01-01] 엑셀에는 차트 · 그림이 없고 커넥터가 색이 든 엑셀을 거절하므로 늘 예전 변환으로 (DA-046)
                is_excel = name.lower().endswith(".xlsx")
                is_rich = not is_excel and write_rich_file is not None and takes_pictures is not None and await takes_pictures()
                data = write_rich_file(name, text) if is_rich else write_file(name, text)
            except ValueError as e:                         # 파일에 넣을 수 없는 글자 (제어 글자 · 짝이 깨진 이모지)
                # [bong][2026-12-21] 사용자에게 보여도 되는 까닭(만들 수 없는 형식 · 엑셀 칸 글자 수)이 있으면 그 글을 알림
                user_message = getattr(e, "user_message", "")
                if user_message != "":
                    return f'오류: {user_message} 저장하지 않았습니다. — 저장했다고 말하지 마세요.'
                return "오류: 내용에 파일로 저장할 수 없는 글자가 있어 저장하지 않았습니다."
            return await saver.save_new(folder=folder, name=name, data=data)

        return [mpower_save]
