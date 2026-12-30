#----------------------------------------------------------------------
# 파일 안전 검사기 (DA-039) — da_core 의 FileScanner 포트 구현
# - 검사는 일꾼 프로세스 하나가 차례로 한다. 시간을 넘기면 끝내고 다음 파일에서 새로 띄운다
# - 같은 내용(파일 지문)은 한 번만 검사한다 (실패한 것은 다시)
#----------------------------------------------------------------------
#--------------------------------------------------------------------------------
# 호출 예시
# scanner = LocalFileScanner(settings=scan_settings(config))
# verdict = await scanner.scan(path='/문서/견적서.xls', content_hash='ab12…')
# print(verdict.result, verdict.reason())                 # blocked 매크로 발견
# scanner.close()
#--------------------------------------------------------------------------------
import asyncio
import hashlib
import json
import os
import subprocess
import sys
import threading
import time
from datetime import datetime

import olefile                                          # pip install olefile

from da_core import ScanVerdict

from .clamav import ClamMissing, clamd_version, parse_version

__all__ = ["LocalFileScanner"]

MAX_CACHED = 5000                                       # 기억할 판정 수
CLAMAV_MISSING = "ClamAV 를 찾지 못해 백신 검사는 하지 않았습니다"


class LocalFileScanner:

    #------------------------------------------------------------------
    # 클래스 초기화 => 일꾼은 처음 검사할 때 띄움
    # -in : settings = {'engines': ['macro', 'encrypted'], 'macro': 'any', 'on_detect': 'skip', 'on_error': 'skip', 'max_file_mb': 50, 'timeout_sec': 20,
    #                   'clamav': {'socket': '', 'required': False, 'max_age_days': 7}}
    #------------------------------------------------------------------
    def __init__(self, settings:dict):
        self.settings = settings
        self.verdicts:dict[str, ScanVerdict] = {}       # 파일 지문 → 판정
        self._worker:subprocess.Popen | None = None
        self._lock = threading.Lock()                   # 일꾼에는 한 번에 하나씩

    # 결과를 바꾸는 값들
    def fingerprint(self)->str:
        text = json.dumps(self.settings, sort_keys=True, default=str) + olefile.__version__
        return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]

    #------------------------------------------------------------------
    # 파일 하나 검사 => 실패해도 예외 대신 판정 (blocked | warned)
    # -in : content_hash = 파일 지문 (부르는 쪽이 이미 구한 것)
    #------------------------------------------------------------------
    async def scan(self, path:str, content_hash:str)->ScanVerdict:
        kept = self.verdicts.get(content_hash)
        if kept is not None:
            return kept
        start_time = time.monotonic()
        answer = await asyncio.to_thread(self._ask, path)
        verdict = self._to_verdict(answer=answer, elapsed_ms=round((time.monotonic() - start_time) * 1000))
        can_keep = answer["result"] != "error" and len(answer["skipped"]) == 0
        if can_keep:
            if len(self.verdicts) >= MAX_CACHED:
                self.verdicts.clear()
            self.verdicts[content_hash] = verdict
        return verdict

    # 일꾼의 답 → 판정 (설정의 on_detect · on_error 를 여기서 반영)
    def _to_verdict(self, answer:dict, elapsed_ms:int)->ScanVerdict:
        result = "clean"
        if answer["result"] == "noted":
            result = "warned"
        elif answer["result"] == "found":
            result = "blocked" if self.settings["on_detect"] == "skip" else "warned"
        elif answer["result"] == "error":
            result = "blocked" if self.settings["on_error"] == "skip" else "warned"
        return ScanVerdict(result=result, kind=answer["kind"], engine=answer["engine"], engine_version=f'olefile {olefile.__version__}' if answer["engine"] != "clamav" else "clamd",
                           codes=answer["codes"], format=answer["format"], elapsed_ms=elapsed_ms)

    #------------------------------------------------------------------
    # 일꾼에게 묻기 (다른 스레드에서) => 시간을 넘기면 일꾼을 끝냄. 끝내면 읽기가 빈 줄로 풀림
    #------------------------------------------------------------------
    def _ask(self, path:str)->dict:
        settings = {"engines": self.settings["engines"], "macro": self.settings["macro"], "max_file_mb": self.settings["max_file_mb"],
                    "timeout_sec": self.settings["timeout_sec"], "socket": self.settings["clamav"]["socket"], "required": self.settings["clamav"]["required"]}
        failed = {"result": "error", "kind": "scan_error", "engine": "", "format": "", "skipped": []}
        with self._lock:
            try:
                if self._worker is None or self._worker.poll() is not None:
                    self._worker = self._start()
                worker = self._worker
            except OSError as e:
                return {**failed, "codes": [type(e).__name__]}
            is_late = threading.Event()

            def stop():
                is_late.set()
                worker.kill()
            timer = threading.Timer(self.settings["timeout_sec"], stop)
            timer.start()
            try:
                worker.stdin.write((json.dumps({"path": os.path.abspath(path), "settings": settings}) + "\n").encode("utf-8"))
                worker.stdin.flush()
                line = worker.stdout.readline()
                answer = json.loads(line) if line else None
            except (OSError, ValueError):
                answer = None
            finally:
                timer.cancel()
            if answer is None:                          # 시간 초과 · 일꾼이 죽음
                self._stop_worker()
                return {**failed, "codes": ["timeout" if is_late.is_set() else "worker_died"]}
            return answer

    # -P = 지금 폴더를 모듈 찾는 곳에 넣지 않음 => 문서 폴더에 놓인 .py 가 불려 오지 않게
    def _start(self)->subprocess.Popen:
        flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
        return subprocess.Popen([sys.executable, "-P", "-m", "da_scan.worker"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, creationflags=flags)

    def _stop_worker(self):
        worker, self._worker = self._worker, None
        if worker is None:
            return
        worker.kill()
        worker.wait()
        worker.stdin.close()
        worker.stdout.close()

    #------------------------------------------------------------------
    # 엔진 상태 (doctor · 색인 시작 전)
    # -out: {'engines': [{'name', 'ok', 'version', 'detail'}], 'notices': 알릴 글들, 'stop': 색인을 시작하면 안 되는 까닭 | ''}
    #------------------------------------------------------------------
    async def describe(self)->dict:
        engines:list = []
        notices:list = []
        stop = ""
        for name in self.settings["engines"]:
            if name != "clamav":
                engines.append({"name": name, "ok": True, "version": f'olefile {olefile.__version__}', "detail": ""})
                continue
            clamav = self.settings["clamav"]
            try:
                version, signed_at = parse_version(await asyncio.to_thread(clamd_version, clamav["socket"]))
                row = {"name": name, "ok": True, "version": version, "detail": f'시그니처 {signed_at:%Y-%m-%d}' if signed_at is not None else "시그니처 날짜 모름"}
                is_old = signed_at is not None and (datetime.now() - signed_at).days > clamav["max_age_days"]
                if is_old:
                    row["ok"] = False
                    row["detail"] += f' — {clamav["max_age_days"]}일보다 오래됨'
                    notices.append(f'ClamAV {row["detail"]}')
            except (ClamMissing, OSError):
                row = {"name": name, "ok": False, "version": "", "detail": "찾지 못함"}
                if clamav["required"]:
                    stop = "ClamAV 를 찾지 못해 색인을 시작하지 않았습니다 ([index.scan.clamav].required)"
                else:
                    notices.append(CLAMAV_MISSING)
            engines.append(row)
        return {"engines": engines, "notices": notices, "stop": stop}

    def close(self):
        with self._lock:
            self._stop_worker()
