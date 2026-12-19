#----------------------------------------------------------------------
# 실행 기록 — logs/runs-YYYYMMDD.jsonl 에 실행 하나를 한 줄로
# - 기본은 질문 · 답 · 도구 인자를 남기지 않는다 ([trace].save_text = true 일 때만)
#----------------------------------------------------------------------
import json
import os
import sys
from datetime import datetime

from da_core import AgentResult

__all__ = ["JsonlRecorder", "MpowerUseLog"]


class JsonlRecorder:

    # -in : folder = '/…/logs', save_text = 글도 남길지
    def __init__(self, folder:str, save_text:bool=False):
        self.folder = folder
        self.save_text = save_text

    #------------------------------------------------------------------
    # 실행 하나 적기 (기록 실패가 답을 막지 않게 오류는 알리기만 함)
    # -in : question = 질문, result = AgentResult
    #------------------------------------------------------------------
    def write(self, question:str, result:AgentResult):
        now = datetime.now().astimezone()
        row = result.model_dump()
        row["time"] = now.isoformat(timespec="seconds")
        row["question_chars"] = len(question)
        row["answer_chars"] = len(result.answer)
        if self.save_text:
            row["question"] = question
        else:
            del row["answer"]
            for tool_call in row["tool_calls"]:
                tool_call["args"] = sorted(tool_call["args"])       # 값은 빼고 인자 이름만
        try:
            os.makedirs(self.folder, exist_ok=True)
            file_path = os.path.join(self.folder, f'runs-{now:%Y%m%d}.jsonl')
            with open(file_path, "a", encoding="utf-8") as f:
                f.write(json.dumps(row, ensure_ascii=False) + "\n")
        except OSError as e:
            print(f'[error]JsonlRecorder.write=>{e}', file=sys.stderr)


#######################################################################################################
# [bong][2026-12-19] 문서중앙화 색인에서 어느 파일의 글을 썼는지 (DA-006 FR-017)
# - 검색해 읽은 것은 관리서버의 열람 기록에 남지 않으므로 이 컴퓨터에 대신 남긴다
# - 문서 글은 적지 않는다. 찾은 낱말은 [trace].save_text = true 일 때만 적는다
# - run_id 로 실행 기록(runs-….jsonl)의 질문과 이어진다
#######################################################################################################
class MpowerUseLog:

    # -in : folder = '/…/logs', save_text = 찾은 낱말도 남길지
    def __init__(self, folder:str, save_text:bool=False):
        self.folder = folder
        self.save_text = save_text

    #------------------------------------------------------------------
    # 한 줄 적기 => 적지 못하면 OSError 를 그대로 올린다 (기록 없이 글을 쓰지 않게)
    # -in : run_id = 질문 번호, action = '찾기' | '읽기', files = [{'doc_id', 'name', 'folder'}]
    #------------------------------------------------------------------
    def write(self, run_id:str, action:str, files:list[dict], query:str=""):
        now = datetime.now().astimezone()
        row = {"time": now.isoformat(timespec="seconds"), "run_id": run_id, "action": action, "files": files}
        if self.save_text and query != "":
            row["query"] = query
        os.makedirs(self.folder, exist_ok=True)
        file_path = os.path.join(self.folder, f'mpower-used-{now:%Y%m}.jsonl')
        descriptor = os.open(file_path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)      # 본인만 읽게
        with os.fdopen(descriptor, "a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
