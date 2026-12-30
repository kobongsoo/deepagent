# 시험용 훅 (DA-037) — 아주 긴 출력
import json, sys
sys.stdout.write("a" * 200000 + "\n" + json.dumps({"decision": "allow"}))
