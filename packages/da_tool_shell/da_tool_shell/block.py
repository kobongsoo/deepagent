#----------------------------------------------------------------------
# bash 도구 블록 — 폴더 · 파일 둘러보기 (찾기 · 개수 · 크기 · 날짜)
# - 범위(read_roots)는 설정이 정하고, 격리는 runner 가 늘 건다 => 도구 인자에는 command 만 있다
# - 격리할 수 없는 컴퓨터면 도구를 내놓지 않는다 (나머지 블록은 그대로 동작)
#----------------------------------------------------------------------
import os
import unicodedata

from langchain_core.tools import tool      # pip install langchain-core

# [bong][2026-12-19] resolve_read_roots 는 da_core 로 옮김 (여기서도 같은 이름으로 쓸 수 있음)
from da_core import BlockContext, BlockInfo, ToolBlock, ToolSpec, resolve_read_roots

from .isolation import find_isolator
from .runner import CommandResult, ReadOnlyShell

__all__ = ["ShellToolBlock", "resolve_read_roots", "format_result"]

MAX_LISTED_FOLDERS = 60         # 도구 설명에 적어 줄 폴더 수


#----------------------------------------------------------------------
# 범위 바로 아래 폴더들의 실제 경로 (도구 설명에 적음) => 모델이 사용자가 말한 폴더를 바로 짚게
#----------------------------------------------------------------------
def _list_top_folders(read_roots:list[str])->list[str]:
    folders:list = []
    for read_root in read_roots:
        try:
            names = sorted(os.listdir(read_root))
        except OSError:
            continue
        for name in names:
            path = os.path.join(read_root, name)
            is_plain_name = name.isprintable()          # 줄바꿈 등이 든 이름은 설명 글을 흐트러뜨리므로 뺌
            if not name.startswith(".") and is_plain_name and os.path.isdir(path):
                nfc_path = unicodedata.normalize("NFC", path)
                folders.append(nfc_path if os.path.isdir(nfc_path) else path)
    return folders


#----------------------------------------------------------------------
# 실행 결과를 모델이 읽을 글로
#----------------------------------------------------------------------
def format_result(result:CommandResult, timeout_sec:float)->str:
    if result.is_timeout:
        return f'오류: {timeout_sec:g}초 안에 끝나지 않아 멈췄습니다. 폴더를 좁혀 다시 하세요.\n{result.output}'.rstrip()
    text = result.output
    if text == "":
        text = "(출력 없음)"
    if result.is_truncated:
        text += "\n…(출력이 길어 여기서 끊음. 이것이 전부가 아님. 개수만 세거나 앞부분만 보도록 줄여서 다시 하세요)"
    blocked_words = ["Operation not permitted", "Read-only file system", "액세스가 거부", "Access is denied"]      # macOS · 리눅스 · 윈도우
    is_blocked = any([word in result.output for word in blocked_words])
    if is_blocked:
        text += "\n(안내: 이 bash 는 허용된 폴더를 읽을 수만 있습니다. 쓰기 · 삭제 · 네트워크 · 범위 밖은 막혀 있습니다)"
    if result.exit_code not in [0, None]:
        text += f'\n(종료 코드 {result.exit_code})'
    return text


#######################################################################################################
# 블록
#######################################################################################################
class ShellToolBlock(ToolBlock):

    def __init__(self):
        self.isolator, self.problem = find_isolator()       # 시작할 때 한 번 확인
        self.read_roots:list[str] = []

    def info(self)->BlockInfo:
        tools:list = []
        if self.isolator is not None:
            tools.append(ToolSpec(name="bash", for_subagents=False))
        return BlockInfo(name="shell", description="읽기 전용 bash — 폴더 · 파일 둘러보기", tools=tools)

    def prompt_rules(self)->str:
        if self.isolator is None:
            return ""
        # 여기는 짧게 => 길게 적으면 모델이 문서 질문에도 도구를 안 부르고 지어내는 일이 늘었다 (DA-002 측정)
        return ("- 폴더 · 파일 자체(어떤 폴더가 있는지 · 색인할 만한 폴더 찾기 · 어디 있는지 · 목록 · 개수 · 크기 · 날짜)를 물으면 bash 로 확인한 뒤 답한다. "
                "확인하지 않은 파일 이름이나 개수는 쓰지 않는다.")

    #------------------------------------------------------------------
    # 모델이 읽는 도구 설명 => 범위 · 요령은 시스템 프롬프트가 아니라 여기에 둔다
    #------------------------------------------------------------------
    def _describe(self)->str:
        only_here_option = "-maxdepth 1 을 쓰고"
        if self.isolator.shell_name == "PowerShell":
            only_here_option = "-Recurse 를 빼고"
        lines = [
            f'읽기 전용 {self.isolator.shell_name} 명령으로 이 컴퓨터의 폴더 · 파일을 둘러본다 ({self.isolator.command_hint}).',
            "문서에 적힌 내용을 찾는 도구가 아니다. 내용은 search_docs 로 찾는다.",
            "- 사용자가 폴더를 말하면 그 폴더 경로 안에서만 실행한다.",
            f"- 개수 · 목록 · 크기는 하위 폴더까지 포함한다. 바로 아래만 보라고 할 때만 {only_here_option}, 그랬으면 답에 밝힌다.",
            "- 경로는 절대경로로 쓰고 따옴표로 감싼다.",
            "- 쓰기 · 삭제 · 이동 · 네트워크는 막혀 있다. 사용자가 시켜도 이 도구로는 할 수 없다.",
            "- 아래 밖의 폴더는 bash 로 볼 수 없다. 물으면 허용된 폴더가 아니며 설정의 read_roots 에 더해야 한다고 답한다. 이 제한은 이 도구에만 있다. 색인은 이 밖의 폴더도 되므로 index_documents 를 그대로 부른다.",
        ]
        for read_root in self.read_roots:
            names = [os.path.basename(folder) for folder in _list_top_folders([read_root])]      # 바로 아래 폴더 이름
            line = f'볼 수 있는 폴더: {self.isolator.inside_path(read_root)} — 그 아래: {", ".join(names[:MAX_LISTED_FOLDERS])}'
            if len(names) > MAX_LISTED_FOLDERS:
                line += f' 외 {len(names) - MAX_LISTED_FOLDERS}개'
            lines.append(line)
        return "\n".join(lines)

    def build_tools(self, context:BlockContext)->list:
        found, missing = resolve_read_roots(context.settings.get("read_roots"))
        self.read_roots = found
        if self.isolator is None:
            context.notify(f'[주의] bash 도구를 끕니다: {self.problem}')
            return []
        for path in missing:
            context.notify(f'[주의] read_roots 의 폴더가 없습니다: {path}')

        timeout_sec = float(context.settings.get("timeout_sec", 20))
        shell = None
        if len(found) > 0:
            shell = ReadOnlyShell(isolator=self.isolator, read_roots=found, timeout_sec=timeout_sec,
                                  max_output_chars=int(context.settings.get("max_output_chars", 6000)))

        @tool
        async def bash(command:str)->str:
            """(설명은 아래에서 _describe() 로 바꿔 넣는다)"""
            if command.strip() == "":
                return "오류: command 가 비어 있습니다."
            if shell is None:
                return "오류: 설정의 read_roots 에 적힌 폴더가 없습니다. 사용자에게 알리세요."
            result = await shell.run(command)
            return format_result(result=result, timeout_sec=timeout_sec)

        bash.description = self._describe()
        return [bash]
