#----------------------------------------------------------------------
# deepagent memory show · edit · rm · path (DA-016) — 파일만 본다 (서버 · DB 에 붙지 않음)
#----------------------------------------------------------------------
import os
import shlex
import shutil
import subprocess
import sys

from .memory_file import create_template, load_memory, memory_path, memory_settings, tighten_memory

__all__ = ["run_memory"]


#----------------------------------------------------------------------
# [bong][2026-12-23] 윈도우의 EDITOR 를 프로그램과 옵션으로 나누기 (전에는 통째로 써서 'code --wait' 가 안 됐음)
# -in : editor = 'C:\\Program Files\\편집기.exe' | '"C:\\Program Files\\편집기.exe" -n' | 'code --wait'
# -out: ['C:\\Program Files\\편집기.exe', '-n'] (프로그램은 찾은 전체 경로로 — code 는 실제로 code.cmd)
#----------------------------------------------------------------------
def split_windows_command(editor:str)->list[str]:
    if os.path.isfile(editor):                          # 따옴표 없이 적은, 빈칸이 든 경로
        return [editor]
    parts:list = []
    for part in shlex.split(editor, posix=False):       # posix=False : 역슬래시를 지우지 않는 대신 따옴표가 남음
        parts.append(part.strip('"'))
    if len(parts) == 0:
        return [editor]
    program = shutil.which(parts[0]) or parts[0]
    return [program] + parts[1:]


#----------------------------------------------------------------------
# 편집기 명령 고르기
# -out: (command:list, waits:bool = 편집기를 닫을 때까지 기다리는지)
#----------------------------------------------------------------------
def _editor_command()->tuple[list[str], bool]:
    editor = os.environ.get("EDITOR", "").strip()
    if editor != "":
        if os.name == "nt":
            return split_windows_command(editor), True
        return shlex.split(editor), True
    if sys.platform == "darwin":
        return ["open", "-t"], False                    # 텍스트 편집기를 열고 바로 돌아옴
    if os.name == "nt":
        return ["notepad"], True
    return ["nano"], True


#----------------------------------------------------------------------
# -in : args.action = 'show' | 'edit' | 'rm' | 'path', read_yes = y/n 묻는 함수
# -out: 종료 코드 (0 정상 · 1 못 함)
#----------------------------------------------------------------------
def run_memory(config:dict, args, read_yes)->int:
    path = memory_path(config)
    if args.action == "path":
        print(path)
        return 0
    if args.action == "edit":
        return _edit(config=config, path=path)
    if args.action == "rm":
        return _remove(path=path, read_yes=read_yes)
    return _show(config=config, path=path)


# 지금 모델에 들어가는 글 그대로 보이기 (빠진 줄은 번호만)
def _show(config:dict, path:str)->int:
    if not os.path.lexists(path):
        print("아직 적어 둔 지침이 없습니다 — deepagent memory edit")
        return 0
    memory = load_memory(config)
    print(path)
    if not memory_settings(config)["enabled"]:
        print("꺼져 있어 읽지 않습니다 ([memory].enabled = false)")
        return 0
    for notice in memory.notices:
        print(f'주의: {notice}')
    if memory.text == "":
        print("적용되는 지침이 없습니다 — deepagent memory edit 로 적어 주세요")
        return 0
    print(f'── 적용되는 지침 ({len(memory.text):,}자) ──')
    print(memory.text)
    return 0


def _edit(config:dict, path:str)->int:
    try:
        create_template(path)
        tighten_memory(path)
    except OSError as e:
        print(f'[error]지침 파일을 만들지 못했습니다: {e}', file=sys.stderr)
        return 1
    command, waits = _editor_command()
    program = shutil.which(command[0])
    if program is None:
        print(f'[error]편집기를 찾지 못했습니다: {command[0]} — 이 파일을 직접 고쳐 주세요: {path}', file=sys.stderr)
        return 1
    code = subprocess.run([program] + command[1:] + [path]).returncode
    if code != 0:
        print(f'[error]편집기가 오류로 끝났습니다 (코드 {code}): {path}', file=sys.stderr)
        return 1
    if not waits:
        print(f'편집기로 열었습니다: {path}\n저장하면 다음 질문부터 적용됩니다. 확인: deepagent memory show')
        return 0
    tighten_memory(path)                                # 편집기가 파일을 새로 만들었을 수 있음
    return _show(config=config, path=path)


def _remove(path:str, read_yes)->int:
    if not os.path.lexists(path):
        print("지울 지침이 없습니다")
        return 0
    if not read_yes(f'지침 파일을 지울까요? 되돌릴 수 없습니다: {path} [y/N] '):
        print("그대로 두었습니다")
        return 0
    try:
        os.remove(path)
    except OSError as e:
        print(f'[error]지우지 못했습니다: {e}', file=sys.stderr)
        return 1
    print("지웠습니다")
    return 0
