#----------------------------------------------------------------------
# 색인할 폴더를 운영체제의 '폴더 선택 창'으로 고르기 (DA-024 FR-023)
# - 화면(브라우저)은 경로를 보내지 못한다. 이 컴퓨터 앞의 사람이 창에서 고른 폴더만 돌아온다
# - 맥 = osascript, 윈도우 = PowerShell, 리눅스 = zenity(있을 때만). 새로 설치할 것 없음
# - 고른 폴더는 기록 폴더의 picked_folders.json 에 적어 두어 다시 켜도 남는다
#----------------------------------------------------------------------

#--------------------------------------------------------------------------------
# 호출 예시
# path = await pick_folder()                    # '/Users/me/자료' | '' (취소)
# book = PickedFolders(path='logs/picked_folders.json')
# book.add('/Users/me/자료')
#--------------------------------------------------------------------------------
import asyncio
import json
import os
import shutil
import sys

from da_core import canonical_path, is_network_path

__all__ = ["PickError", "PickedFolders", "is_too_wide", "pick_folder"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
PICK_TIMEOUT_SEC = 300                          # 창을 열어 두고 고르지 않으면 닫음
TITLE = "deepagent 로 색인할 폴더를 고르세요"
MAX_FOLDERS = 50                                # 적어 둘 폴더 수의 상한

MAC_SCRIPT = f'''tell current application to activate
try
  return POSIX path of (choose folder with prompt "{TITLE}")
on error number -128
  return ""
end try'''

# 결과를 UTF-8 로 내보냄 => 한글 경로가 깨지지 않게. TopMost 창을 주인으로 두어 브라우저 뒤에 숨지 않게 함
WINDOWS_SCRIPT = f'''[Console]::OutputEncoding = [Text.Encoding]::UTF8
Add-Type -AssemblyName System.Windows.Forms
$owner = New-Object System.Windows.Forms.Form -Property @{{TopMost = $true}}
$dialog = New-Object System.Windows.Forms.FolderBrowserDialog
$dialog.Description = "{TITLE}"
if ($dialog.ShowDialog($owner) -eq "OK") {{ [Console]::Write($dialog.SelectedPath) }}'''


# 창을 띄우지 못한 까닭 (화면에 그대로 보임)
class PickError(Exception):
    pass


# 이 컴퓨터에서 쓸 명령 -out: ['/usr/bin/osascript', …] ([] = 창을 띄울 방법이 없음)
def _command()->list[str]:
    if sys.platform == "darwin":
        return ["/usr/bin/osascript", "-e", MAC_SCRIPT]
    if sys.platform == "win32":
        return ["powershell.exe", "-NoProfile", "-STA", "-Command", WINDOWS_SCRIPT]
    zenity = shutil.which("zenity")
    return [] if zenity is None else [zenity, "--file-selection", "--directory", f'--title={TITLE}']


#----------------------------------------------------------------------
# 폴더 선택 창을 띄우고 기다림
# -out: path:str = 고른 폴더 ('' = 취소했거나 시간이 지남). 창을 띄우지 못하면 PickError
#----------------------------------------------------------------------
async def pick_folder()->str:
    command = _command()
    if len(command) == 0:
        raise PickError("이 컴퓨터에서는 폴더 선택 창을 띄울 수 없습니다. 설정 [web.search].index_roots 에 폴더를 적어 주세요")
    try:
        process = await asyncio.create_subprocess_exec(*command, stdin=asyncio.subprocess.DEVNULL,
                                                       stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
    except OSError as e:
        raise PickError(f'폴더 선택 창을 띄우지 못했습니다: {e.strerror}') from e
    try:
        output, _ = await asyncio.wait_for(process.communicate(), timeout=PICK_TIMEOUT_SEC)
    except TimeoutError:
        return ""
    finally:                                    # 시간이 지났거나 서버를 끄는 중이면 창도 닫음
        if process.returncode is None:
            process.kill()
            await process.wait()
    is_zenity_cancel = sys.platform not in ["darwin", "win32"] and process.returncode == 1
    if process.returncode != 0 and not is_zenity_cancel:
        raise PickError("폴더 선택 창을 띄우지 못했습니다. 이 컴퓨터의 화면에 로그인한 상태에서 실행했는지 봐 주세요")
    return output.decode("utf-8", errors="replace").strip("\r\n")


#----------------------------------------------------------------------
# 통째로 고르기에는 너무 넓은 곳인지 => 디스크 맨 위, 사용자 폴더 전체는 받지 않음 (모르는 새 다 색인되지 않게)
# -in : path = canonical_path 결과
#----------------------------------------------------------------------
def is_too_wide(path:str)->bool:
    parent = os.path.dirname(path)
    is_top = parent == path                                                     # '/' · 'C:\\'
    is_mount = os.path.ismount(path) or path.casefold() in ["/volumes", "/users", "/home", "/system", "/library", "/private"]
    home = canonical_path(os.path.expanduser("~"))
    is_above_home = home == path or home.startswith(path.rstrip(os.sep) + os.sep)
    return is_top or is_mount or is_above_home


class PickedFolders:

    # -in : path = 적어 둘 파일
    def __init__(self, path:str):
        self.path = path
        self.folders:list[str] = self._read()

    # 손으로 고쳤거나 깨진 파일이면 쓸 수 있는 줄만 (다시 켤 때 바로가기로 바뀐 곳은 진짜 경로가 달라져 빠짐)
    def _read(self)->list[str]:
        try:
            with open(self.path, encoding="utf-8") as file:
                saved = json.load(file)
        except (OSError, ValueError):
            return []
        folders:list = []
        for folder in saved if isinstance(saved, list) else []:
            is_usable = isinstance(folder, str) and os.path.isabs(folder) and not is_network_path(folder)
            if is_usable and canonical_path(folder) == folder and not is_too_wide(folder):
                folders.append(folder)
        return folders[:MAX_FOLDERS]

    def add(self, folder:str):
        if folder not in self.folders:
            self._write(self.folders + [folder])

    def remove(self, folder:str):
        self._write([one for one in self.folders if one != folder])

    # 본인만 읽는 파일로, 다 쓴 뒤 바꿔 끼움
    def _write(self, folders:list[str]):
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        temp_path = self.path + ".tmp"
        with open(os.open(temp_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as file:
            json.dump(folders, file, ensure_ascii=False, indent=1)
        os.replace(temp_path, self.path)
        self.folders = folders
