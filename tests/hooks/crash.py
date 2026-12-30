# 시험용 훅 (DA-037) — 종료 코드 1
import json, sys
print(json.dumps({"decision": "allow"}))
sys.exit(1)
