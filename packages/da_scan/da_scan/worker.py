#----------------------------------------------------------------------
# 검사 일꾼 (DA-039) — 따로 띄운 프로세스에서 파일을 하나씩 검사한다
# - 해로운 파일이 검사 코드를 멈추게 해도 본 프로그램은 살아 있고, 시간을 넘기면 부모가 이 프로세스를 끝낸다
# - 실행 : python -P -m da_scan.worker  (표준 입력으로 한 줄에 하나씩 {"path", "settings"}, 표준 출력으로 판정 한 줄)
#----------------------------------------------------------------------
import json
import os
import sys

from .clamav import ClamMissing, ask_clamd
from .encrypted import find_encryption
from .macro import find_macro
from .sniff import sniff

__all__ = ["check_file"]


#----------------------------------------------------------------------
# 파일 하나 검사 => 매크로 · 암호 → 백신 차례. 걸리면 바로 끝
# -in : settings = {'engines', 'macro', 'max_file_mb', 'timeout_sec', 'socket', 'required'}
# -out: {'result': 'clean' | 'found' | 'noted' | 'error', 'kind', 'engine', 'codes', 'format', 'skipped': 못 쓴 엔진들}
#----------------------------------------------------------------------
def check_file(path:str, settings:dict)->dict:
    form = sniff(path)
    answer:dict = {"result": "clean", "kind": "", "engine": "", "codes": [], "format": form, "skipped": []}
    is_too_big = os.path.getsize(path) > settings["max_file_mb"] * 1024 * 1024
    has_structure = form in ["ole", "zip"]              # 글 · 그림 · 동영상은 매크로를 담지 않고, PDF 는 암호 표시를 알리기만 함 => 커도 됨
    if is_too_big and (has_structure or "clamav" in settings["engines"]):
        return {**answer, "result": "error", "kind": "scan_error", "engine": settings["engines"][0], "codes": ["too_big"]}

    for engine in ["encrypted", "macro", "clamav"]:     # 암호 걸린 파일은 매크로를 볼 수 없으므로 암호부터
        if engine not in settings["engines"]:
            continue
        try:
            if engine == "encrypted":
                codes, is_pdf = find_encryption(path=path, form=form)
                kind = "pdf_encrypted" if is_pdf else "encrypted"
            elif engine == "macro":
                codes = find_macro(path=path, form=form, only_suspicious=settings["macro"] == "suspicious")
                kind = "macro_found"
            else:
                name = ask_clamd(place=settings["socket"], path=path, timeout_sec=settings["timeout_sec"])
                codes = [name] if name != "" else []
                kind = "malware"
        except ClamMissing:
            if settings["required"]:
                return {**answer, "result": "error", "kind": "scan_error", "engine": engine, "codes": ["clamd_missing"]}
            answer["skipped"].append(engine)
            continue
        except Exception as e:                          # 깨진 파일 => 어떤 오류든 '검사 실패' (오류 글에는 파일 속 글이 섞일 수 있어 이름만)
            return {**answer, "result": "error", "kind": "scan_error", "engine": engine, "codes": [type(e).__name__]}
        if len(codes) > 0 and kind == "pdf_encrypted":
            answer.update({"result": "noted", "kind": kind, "engine": engine, "codes": codes})       # PDF 암호는 알리기만 => 나머지 검사는 계속
        elif len(codes) > 0:
            return {**answer, "result": "found", "kind": kind, "engine": engine, "codes": codes}
    return answer


def main():
    answers = os.fdopen(os.dup(sys.stdout.fileno()), "w", encoding="utf-8")
    sys.stdout = sys.stderr                             # 라이브러리가 화면에 쓴 글이 답에 섞이지 않게
    requests = os.fdopen(sys.stdin.fileno(), "r", encoding="utf-8")
    for line in requests:
        request = json.loads(line)
        try:
            answer = check_file(path=request["path"], settings=request["settings"])
        except OSError as e:
            answer = {"result": "error", "kind": "scan_error", "engine": "", "codes": [type(e).__name__], "format": "", "skipped": []}
        answers.write(json.dumps(answer) + "\n")
        answers.flush()


if __name__ == "__main__":
    main()
