#----------------------------------------------------------------------
# 화면 출력 준비 — 윈도우에서 출력을 파일 · 다른 프로그램으로 넘길 때 죽지 않게
# - 한글 윈도우는 넘겨진 출력을 cp949 로 쓰는데, '—' 같은 글자가 없어 UnicodeEncodeError 로 끝났다 (2026-12-23 실기에서 찾음)
# - 글자표(인코딩)는 그대로 둔다 => 바꾸면 PowerShell · 메모장에서 한글이 깨진다. 없는 글자만 바꿔 적는다
#
# 호출 예시
# prepare_output(argv=sys.argv[1:])
#----------------------------------------------------------------------
import codecs
import contextlib
import os
import sys
import traceback
from datetime import datetime

__all__ = ["prepare_output", "run_with_log", "replace_unknown", "escape_unknown"]

LOOKS_LIKE = {"—": "-", "–": "-", "•": "·", "\u00a0": " "}        # 비슷한 글자가 있으면 그것으로


# 사람이 볼 글 : 없는 글자를 비슷한 글자나 '?' 로
def replace_unknown(error:UnicodeError)->tuple[str, int]:
    if not isinstance(error, UnicodeEncodeError):
        raise error
    text = ""
    for character in error.object[error.start:error.end]:
        text += LOOKS_LIKE.get(character, "?")
    return text, error.end


# --json : 없는 글자를 JSON 의 \uXXXX 로 => 읽는 쪽에서 원래 글자로 돌아옴
def escape_unknown(error:UnicodeError)->tuple[str, int]:
    if not isinstance(error, UnicodeEncodeError):
        raise error
    text = ""
    for character in error.object[error.start:error.end]:
        raw = character.encode("utf-16-be", "surrogatepass")       # 이모지는 두 칸(\ud83d\ude00)으로 적는 것이 JSON 규칙
        for index in range(0, len(raw), 2):
            text += f'\\u{raw[index]:02x}{raw[index + 1]:02x}'
    return text, error.end


#----------------------------------------------------------------------
# 표준 출력 · 오류 출력에 적용 => UTF-8 이면 아무것도 하지 않음 (맥 · 리눅스 · 윈도우 콘솔 창)
# -in : argv = ['ask', '질문', '--json']
#----------------------------------------------------------------------
def prepare_output(argv:list[str], streams:list | None=None):
    codecs.register_error("deepagent_replace", replace_unknown)
    codecs.register_error("deepagent_escape", escape_unknown)
    if streams is None:
        streams = [sys.stdout, sys.stderr]
    for index, stream in enumerate(streams):
        encoding = str(getattr(stream, "encoding", "") or "").lower().replace("-", "")
        can_change = hasattr(stream, "reconfigure")                 # 시험이 바꿔 끼운 출력에는 없을 수 있음
        if encoding.startswith("utf") or encoding == "" or not can_change:
            continue
        is_json_output = index == 0 and "--json" in argv
        stream.reconfigure(errors="deepagent_escape" if is_json_output else "deepagent_replace")


#----------------------------------------------------------------------
# 화면이 없는 실행(윈도우 예약)의 글을 기록 파일에 덧붙임 => 예상 못 한 오류도 이유를 남긴다
# -in : path = 'C:\\…\\logs\\schedule-sch_01.log', run = 종료 코드를 돌려주는 함수
# -out: code:int
#----------------------------------------------------------------------
def run_with_log(path:str, run)->int:
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "a", encoding="utf-8", buffering=1) as log_file:           # buffering=1 : 한 줄마다 바로 씀
        with contextlib.redirect_stdout(log_file), contextlib.redirect_stderr(log_file):
            print(f'--- {datetime.now():%Y-%m-%d %H:%M:%S} 시작')
            try:
                code = run()
            except Exception:
                traceback.print_exc()
                code = 1
            print(f'--- {datetime.now():%Y-%m-%d %H:%M:%S} 끝 (코드 {code})')
    return code
