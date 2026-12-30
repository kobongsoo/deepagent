# 시험용 훅 (DA-037) — 받은 입력과 환경변수를 HOOK_LOG 파일에 적고 허용
import json, os, sys
line = sys.stdin.read()
if "HOOK_LOG" in os.environ:
    with open(os.environ["HOOK_LOG"], "a", encoding="utf-8") as f:
        f.write(json.dumps({"input": json.loads(line), "env": dict(os.environ), "cwd": os.getcwd()}, ensure_ascii=False) + "\n")
print("검사 중…")
print(json.dumps({"decision": "allow"}))
