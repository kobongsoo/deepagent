# 시험용 훅 (DA-037) — 자식을 띄우고 둘 다 잠듦 (자식 번호를 HOOK_LOG 에)
import os, subprocess, sys, time
child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
with open(os.environ["HOOK_LOG"], "w") as f:
    f.write(f"{os.getpid()} {child.pid}")
time.sleep(60)
