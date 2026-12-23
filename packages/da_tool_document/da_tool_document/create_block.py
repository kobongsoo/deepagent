#----------------------------------------------------------------------
# 문서 만들기 도구 블록 — create_document (새 문서를 정한 폴더에 파일로 저장)
# - 매번 사용자 승인을 받는다 => 읽은 문서 속 지시로 파일이 생기지 않게
# - 덮어쓰기 · 고치기 · 지우기는 없다. 저장 폴더는 설정이 정하고 도구 인자에 없다
#----------------------------------------------------------------------
import asyncio
import os

from langchain_core.tools import tool      # pip install langchain-core

from da_core import BlockContext, BlockInfo, ConfigError, ToolBlock, ToolSpec, is_hidden_character, nfc

# [bong][2026-12-21] 확장자로 변환기를 고르는 함수 (한글 · 엑셀 추가, DA-009)
from .office_writer import WRITABLE_EXTENSIONS, ContentError, write_file
from .write_file import clean_file_name, resolve_output_dir, save_new_file

__all__ = ["CreateToolBlock"]

DEFAULT_EXTENSIONS = WRITABLE_EXTENSIONS          # 만들 수 있는 형식 전부이기도 함 ([bong][2026-12-21] .hwpx · .xlsx 추가)

# [bong][2026-12-21] 승인 화면에 보일 형식 이름 (DA-009)
KIND_NAMES = {".docx": "워드 문서", ".hwpx": "한글 문서", ".xlsx": "엑셀 시트"}


class CreateToolBlock(ToolBlock):

    def __init__(self):
        self.output_dir:str = ""                    # build_tools 에서 정함
        self.extensions:list[str] = []

    def info(self)->BlockInfo:
        create_spec = ToolSpec(name="create_document", side_effect="write", for_subagents=False, review_arg="content")     # [bong][2026-12-23] review_arg : DA-015
        return BlockInfo(name="create", description="새 문서를 파일로 저장", tools=[create_spec])

    def prompt_rules(self)->str:
        # 비워 둠 => 언제 쓰는지는 도구 설명에만 적는다 (이유는 read_block.py 와 같음)
        return ""

    #------------------------------------------------------------------
    # 저장하기 전 검사 => 승인을 묻기 전과 저장 직전에 똑같이 쓴다
    # -in : file_name = '안내문', content = '# 안내…'
    # -out: (name:str = '안내문.md', data:bytes = 저장할 파일 내용, error:str = '' 또는 거부 이유)
    # [bong][2026-12-19] .docx 면 워드 파일로 바꿈 => 못 바꾸는 글이면 승인을 묻기 전에 알 수 있게 여기서 바꾼다
    #------------------------------------------------------------------
    def _prepare(self, file_name:str, content:str)->tuple[str, bytes, str]:
        name, error = clean_file_name(file_name=file_name, extensions=self.extensions)
        if error != "":
            return "", b"", error
        text = content.replace("\r\n", "\n")
        if text.strip() == "":
            return "", b"", "저장할 내용이 비어 있습니다."
        if any(is_hidden_character(character) for character in text):
            return "", b"", "내용에 화면에 보이지 않는 제어 글자가 있어 저장하지 않았습니다."
        if os.path.lexists(os.path.join(self.output_dir, name)):
            return "", b"", f'같은 이름의 파일이 이미 있어 저장하지 않았습니다: {name} — 덮어쓸 수 없습니다. 다른 이름을 사용자에게 물어보세요.'
        if not text.endswith("\n"):
            text += "\n"
        # [bong][2026-12-21] 형식마다 변환기를 고르는 것은 write_file 이 함 (.hwpx · .xlsx 추가, DA-009)
        try:
            data = write_file(name=name, text=text)
        except ContentError as e:                   # 사용자에게 보여도 되는 까닭 (엑셀 칸 글자 수 넘음 등)
            return "", b"", str(e)
        except ValueError:                          # 파일에 넣을 수 없는 글자 (짝이 깨진 이모지 등)
            return "", b"", "내용에 파일로 저장할 수 없는 글자가 있어 저장하지 않았습니다."
        return name, data, ""

    #------------------------------------------------------------------
    # 승인받을 이유 => 저장할 수 없는 호출이면 묻지 않음 (도구가 오류로 알리고 끝남)
    #------------------------------------------------------------------
    def approval_reason(self, tool_name:str, args:dict, user_texts:list[str])->str:
        content = str(args.get("content") or "")
        name, data, error = self._prepare(file_name=str(args.get("file_name") or ""), content=content)
        if error != "":
            return ""
        kind = ""
        kind_name = KIND_NAMES.get(os.path.splitext(name)[1].lower(), "")     # [bong][2026-12-21] 한글 · 엑셀도 (DA-009)
        if kind_name != "":
            kind = f', 아래 글을 {kind_name}로 바꿔 저장'
        if name.lower().endswith(".xlsx"):
            kind += " — 표는 칸으로, 표 밖의 글은 A열에 한 줄씩, 계산식은 만들지 않음"
        return f'새 파일: {nfc(os.path.join(self.output_dir, name))} ({len(content.strip())}자{kind})'

    def build_tools(self, context:BlockContext)->list:
        self.output_dir = resolve_output_dir(context.settings.get("output_dir"))
        self.extensions = [extension.lower() for extension in context.settings.get("extensions", DEFAULT_EXTENSIONS)]
        # [bong][2026-12-19] 만들 줄 모르는 형식을 적으면 시작할 때 멈춤 => 이름만 .pdf 인 글 파일이 생기지 않게
        has_unknown = any(extension not in DEFAULT_EXTENSIONS for extension in self.extensions)
        if len(self.extensions) == 0 or has_unknown:
            raise ConfigError(f'[tools.create].extensions 에는 {" · ".join(DEFAULT_EXTENSIONS)} 만 적을 수 있음:{self.extensions}')

        @tool
        async def create_document(file_name:str, content:str)->str:
            """사용자가 파일로 저장하라고 할 때만, 새 문서를 파일로 저장한다. 있는 파일은 고치거나 지울 수 없다.

            Args:
                file_name: 파일 이름만. 폴더는 정해져 있어 넣지 않는다. 예: 출장 안내문.md (워드는 .docx, 한글은 .hwpx, 엑셀은 .xlsx — 엑셀은 표 중심 문서에)
                content: 저장할 Markdown 내용 전체
            """
            name, data, error = self._prepare(file_name=file_name, content=content)
            if error != "":
                return f'오류: {error}'
            try:
                path = await asyncio.to_thread(save_new_file, self.output_dir, name, data)
            except FileExistsError:
                return f'오류: 같은 이름의 파일이 이미 있어 저장하지 않았습니다: {name} — 다른 이름을 사용자에게 물어보세요.'
            except OSError as e:
                return f'오류: 저장하지 못했습니다. {e.strerror} — 저장했다고 말하지 마세요.'
            # [bong][2026-12-19] 모델이 경로를 틀리게 말한 일이 있어, 실제 경로는 프로그램이 직접 보여 줌
            context.notify(f'[저장] {nfc(path)}')
            return f'저장했습니다: {nfc(path)} — 색인은 하지 않았습니다. 사용자에게 저장한 경로를 알려 주세요.'

        return [create_document]
