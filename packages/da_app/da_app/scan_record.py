#----------------------------------------------------------------------
# 안전 검사 결과를 파싱 문제 장부에 적기 (DA-039) — 검사기를 감싸 색인 · 바로 읽기 · 웹이 같은 기록을 남긴다
# - 파일 이름 · 지문 · 종류 · 근거 코드만. 폴더 경로 · 문서 글 · 매크로 코드는 남기지 않는다
#----------------------------------------------------------------------
#--------------------------------------------------------------------------------
# 호출 예시
# scanner = RecordingScanner(scanner=LocalFileScanner(settings), book=ParseIssueBook(config), source='index', notify=print)
# verdict = await scanner.scan(path='/문서/견적서.xls', content_hash='ab12…')
#--------------------------------------------------------------------------------
import os

from da_core import ScanVerdict

__all__ = ["RecordingScanner"]


class RecordingScanner:

    # -in : source = 'index' | 'read' | 'web'
    def __init__(self, scanner, book, source:str, notify):
        self.scanner = scanner
        self.book = book
        self.source = source
        self.notify = notify
        self._written:set = set()                       # 이번 실행에서 이미 적은 것 => 이어 읽기마다 같은 줄이 쌓이지 않게

    def fingerprint(self)->str:
        return self.scanner.fingerprint()

    async def describe(self)->dict:
        return await self.scanner.describe()

    async def scan(self, path:str, content_hash:str)->ScanVerdict:
        verdict = await self.scanner.scan(path=path, content_hash=content_hash)
        key = (content_hash, os.path.basename(path), verdict.kind, verdict.result)
        if verdict.result == "clean" or key in self._written:
            return verdict
        try:
            self.book.add_file_issue(file_name=path, file_sha256=content_hash, verdict=verdict, source=self.source)
            self._written.add(key)
        except OSError as e:                            # 기록을 못 해도 막는 일은 그대로
            self.notify(f'[주의] 안전 검사 기록을 남기지 못함: {e.strerror}')
        return verdict
