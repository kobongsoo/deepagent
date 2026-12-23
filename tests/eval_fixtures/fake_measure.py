#----------------------------------------------------------------------
# 가짜 측정 스크립트 — 모델 없이 평가 묶음을 시험하려고 (DA-012)
# - --mode ok | fail | skip | broken | hang, --wrong = 앞에서부터 틀리게 할 문항 수
#----------------------------------------------------------------------
import argparse
import json
import os
import sys
import time

parser = argparse.ArgumentParser()
parser.add_argument("--out", required=True)
parser.add_argument("--mode", default="ok")
parser.add_argument("--wrong", type=int, default=0)
args = parser.parse_args()

# 환경변수로 받은 모델 · 주소를 답에 적음 => 하위 프로세스에 제대로 갔는지 시험이 봄
seen = f'{os.environ.get("DEEPAGENT_EVAL_LLM_MODEL", "-")} {os.environ.get("DEEPAGENT_EVAL_LLM_BASE_URL", "-")}'
if os.environ.get("DEEPAGENT_EVAL_MEMORY"):               # [bong][2026-12-23] 지침 파일 (DA-016)
    seen += f' 지침:{os.environ["DEEPAGENT_EVAL_MEMORY"]} '
print("측정 시작", flush=True)
if args.mode == "fail":
    print("서버가 끊김")
    sys.exit(1)
if args.mode == "skip":
    print("문서 폴더가 없음")
    sys.exit(3)
if args.mode == "hang":
    time.sleep(60)
rows:list = []
for number in range(10):
    rows.append({"question": f'질문{number}', "ok": number >= args.wrong, "expected": "search_docs",
                 "tools": [] if number == 9 else ["search_docs"], "seconds": 1.0, "answer": seen + "가" * 500})
with open(args.out, "w", encoding="utf-8") as f:
    f.write("{" if args.mode == "broken" else json.dumps({"rows": rows}, ensure_ascii=False))
