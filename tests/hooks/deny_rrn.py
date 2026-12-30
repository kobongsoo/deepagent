# 시험용 훅 (DA-037) — 주민번호 모양이 있으면 거부
import json, re, sys
data = json.loads(sys.stdin.read())
found = re.search(r"\d{6}-\d{7}", json.dumps(data["args"]))
print(json.dumps({"decision": "deny", "reason": "주민번호 포함"} if found else {"decision": "allow"}))
