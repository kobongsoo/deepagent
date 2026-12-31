#----------------------------------------------------------------------
# 레시피를 표본 하나로 돌려 보기 (DA-044)
# - 실제 실행과 같은 길(App.make_agent(recipe=…))을 쓰고, 저장 폴더만 임시 폴더로 바꾼 설정 사본을 준다
# - 저장 승인은 그 폴더에 쓰는 create_document 에만 프로그램이 대신한다. 다른 쓰기는 모두 거절
#
# 호출 예시
# folder = new_trial_folder(config)                       # 'logs/recipe-test/20261231-151002-a1b2'
# run = await run_sample(config=config, recipe=recipe, sample=Sample(text='부산 지사 점검'), folder=f'{folder}/1-1', notify=print)
#----------------------------------------------------------------------
import datetime
import os
import re
import secrets
import shutil
import time
from typing import Callable

from da_core import PortError, canonical_path

from ..store import Recipe, recipe_question
from .criteria import OutputFile, Sample, TrialRun

__all__ = ["new_trial_folder", "remove_old_folders", "run_sample", "trial_config"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
SAVE_TOOL = "create_document"
TRIAL_ROOT = "recipe-test"                    # [trace].dir 아래의 폴더 이름
FOLDER_NAME = re.compile(r"\d{8}-\d{6}-[0-9a-f]{8}")                 # 이 기능이 만든 폴더의 이름 => 지울 때 이 모양만
TEXT_EXTENSIONS = [".md", ".txt"]
READ_TIMEOUT_SEC = 60


# 시험 폴더들이 모이는 곳
def _trial_root(config:dict)->str:
    return os.path.join(canonical_path(config.get("trace", {}).get("dir", "logs")), TRIAL_ROOT)


#----------------------------------------------------------------------
# 이번 만들기의 임시 폴더 만들기 => 문서 글이 남으므로 이 컴퓨터의 나만 볼 수 있게
# -out: folder:str
#----------------------------------------------------------------------
def new_trial_folder(config:dict)->str:
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    folder = os.path.join(_trial_root(config), f'{stamp}-{secrets.token_hex(4)}')
    os.makedirs(os.path.dirname(folder), mode=0o700, exist_ok=True)
    os.mkdir(folder, mode=0o700)
    return folder


#----------------------------------------------------------------------
# 오래된 시험 폴더 지우기 => 이 기능이 만든 이름의 진짜 폴더만 (링크는 건드리지 않음)
# -out: count:int = 지운 수
#----------------------------------------------------------------------
def remove_old_folders(config:dict, keep_days:int)->int:
    root = _trial_root(config)
    if not os.path.isdir(root) or os.path.islink(root):
        return 0
    oldest = time.time() - keep_days * 24 * 3600
    count:int = 0
    for entry in os.scandir(root):
        is_ours = FOLDER_NAME.fullmatch(entry.name) is not None and entry.is_dir(follow_symlinks=False)
        if is_ours and entry.stat(follow_symlinks=False).st_mtime < oldest:
            shutil.rmtree(entry.path, ignore_errors=True)
            count += 1
    return count


# 저장 폴더만 바꾼 설정 사본 (원래 설정은 그대로)
def trial_config(config:dict, folder:str)->dict:
    tools = config["tools"]
    if "create" not in tools:
        return config
    return {**config, "tools": {**tools, "create": {**tools["create"], "output_dir": folder}}}


#----------------------------------------------------------------------
# 시험 중의 승인 => 도구 이름과 저장 폴더가 둘 다 맞을 때만 허락
# -in : config = trial_config 의 결과, folder = 임시 폴더
#----------------------------------------------------------------------
def make_approver(config:dict, folder:str)->Callable:
    def approve(name:str, args:dict, reason:str)->bool:
        output_dir = config["tools"].get("create", {}).get("output_dir", "")
        is_trial_folder = canonical_path(output_dir) == canonical_path(folder)
        return name == SAVE_TOOL and is_trial_folder
    return approve


# 만든 파일의 글 다시 읽기 (못 읽으면 error 에 까닭)
async def _read_output(app, path:str)->OutputFile:
    file = OutputFile(name=os.path.basename(path), path=path)
    try:
        if os.path.splitext(path)[1].lower() in TEXT_EXTENSIONS:
            with open(path, encoding="utf-8") as f:
                file.text = f.read()
        else:
            parsed = await app.parser.read_text(path, timeout_sec=READ_TIMEOUT_SEC, max_ocr_pages=0)
            file.text = parsed.text
    except PortError as e:
        file.error = e.message
    except (OSError, UnicodeDecodeError) as e:
        file.error = type(e).__name__
    return file


#----------------------------------------------------------------------
# 표본 하나 돌리기
# -in : folder = 이 표본만의 폴더 (없으면 만듦) => 앞 표본의 파일과 이름이 겹치지 않게
# -option : model_slots = 함께 쓸 모델 자리 (웹), use_memory = 사용자 지침을 읽을지 (실제 실행과 같게 True)
# -option : make_app = App 을 만드는 함수 (시험용)
# -out: TrialRun (오류여도 예외 대신 status 로)
#----------------------------------------------------------------------
async def run_sample(config:dict, recipe:Recipe, sample:Sample, folder:str, notify:Callable[[str], None], model_slots=None,
                     use_memory:bool=True, make_app:Callable | None=None)->TrialRun:
    assert folder, f'folder is empty'
    if make_app is None:
        from ...app import App                          # 불러오는 데 시간이 걸리고, app 이 이 폴더를 불러 서로 물리지 않게
        make_app = App

    # 1) 임시 폴더와 설정 사본
    os.makedirs(folder, mode=0o700, exist_ok=True)
    folder = os.path.realpath(folder)
    own_config = trial_config(config=config, folder=folder)
    started = datetime.date.today()
    app = make_app(config=own_config, notify=notify)
    try:
        # 2) 실제와 같은 길로 실행
        agent = app.make_agent(approver=make_approver(config=own_config, folder=folder), recipe=recipe, use_memory=use_memory,
                               model_slots=model_slots, collect_tool_texts=True)
        result = await agent.ask(question=recipe_question(recipe=recipe, extra=sample.text), topic=sample.text)

        # 3) 생긴 파일 읽기
        files:list = []
        for name in sorted(os.listdir(folder)):
            path = os.path.join(folder, name)
            if os.path.isfile(path) and not os.path.islink(path):
                files.append(await _read_output(app=app, path=path))
    finally:
        await app.aclose()

    days = {started, datetime.date.today()}             # 자정을 넘겨 돌았으면 두 날 모두
    return TrialRun(sample=sample, status=result.status, error=result.error or "", is_connection_error=result.is_connection_error,
                    answer=result.answer, files=files, tool_calls=result.tool_calls, source_texts=result.tool_texts,
                    evidence_seen=result.evidence_seen, citation_ok=result.citation_ok, degraded=result.degraded,
                    today=" ".join(f'{day.year}년 {day.month}월 {day.day}일' for day in sorted(days)),
                    elapsed_sec=result.elapsed_sec, folder=folder, result=result)
