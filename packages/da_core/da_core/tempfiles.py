#----------------------------------------------------------------------
# 문서중앙화 파일을 잠시 두는 임시 폴더 — 쓰고 나면 바로 지운다
# - 색인(da_index)이 쓴다. 커넥터 프로그램은 자기 것을 따로 가지고 앞글자도 다르다 (DA-007)
#----------------------------------------------------------------------
import contextlib
import os
import shutil
import sys
import tempfile
import time

__all__ = ["private_temp_folder", "safe_file_name", "sweep_old_folders"]

TEMP_PREFIX = "deepagent_mpower_"


#----------------------------------------------------------------------
# 본인만 볼 수 있는 임시 폴더 (0700) => 성공 · 실패 · 중단 모두 끝나면 지워진다
# 사용 : with private_temp_folder() as folder:
#----------------------------------------------------------------------
@contextlib.contextmanager                              # with 문으로 쓰게 해 주는 장식
def private_temp_folder():
    folder = tempfile.mkdtemp(prefix=f'{TEMP_PREFIX}{os.getpid()}_')
    try:
        yield folder
    finally:
        shutil.rmtree(folder, ignore_errors=True)


#----------------------------------------------------------------------
# 서버의 파일 이름 → 임시 폴더 안의 안전한 이름 (폴더를 벗어나는 글자를 바꿈)
# -in : name = '../원가:분석.PDF'  → -out: '_원가_분석.pdf'
#----------------------------------------------------------------------
def safe_file_name(name:str)->str:
    stem, extension = os.path.splitext(name)
    safe_stem = ""
    for character in stem:
        safe_stem += "_" if character in '/\\:*?"<>|\x00' else character
    # 파일 이름은 255바이트까지 => 한글 한 글자가 3바이트(자모 분리면 더 김)라 60자에서 자름
    return f'{safe_stem[:60].strip(". ") or "문서"}{extension.lower()}'


# 이 프로그램이 살아 있는지 (윈도우의 os.kill 은 신호 0 도 실제로 보내므로 쓰지 않는다)
def _is_running(process_id:int)->bool:
    if sys.platform == "win32":
        return True
    try:
        os.kill(process_id, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


#----------------------------------------------------------------------
# 지난번에 강제로 꺼져 남은 임시 폴더 지우기
#----------------------------------------------------------------------
def sweep_old_folders():
    temp_root = tempfile.gettempdir()
    for name in os.listdir(temp_root):
        if not name.startswith(TEMP_PREFIX):
            continue
        path = os.path.join(temp_root, name)
        process_text = name[len(TEMP_PREFIX):].split("_")[0]        # 'deepagent_mpower_1234_ab12' → '1234'
        with contextlib.suppress(OSError):
            is_old = time.time() - os.path.getmtime(path) > 86400   # 하루가 넘은 것
            is_dead = process_text.isdigit() and not _is_running(int(process_text))
            if is_old or is_dead:
                shutil.rmtree(path, ignore_errors=True)
