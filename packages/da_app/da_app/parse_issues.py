#----------------------------------------------------------------------
# 파싱 '문제 있음' 기록 (DA-032) — [trace].dir/parse_issues.jsonl 에 하나를 한 줄로
# - 파서를 고칠 때 다시 볼 문항 목록이 된다. 어느 파일(지문)의 몇 번 청크가 무엇이 이상한지만 적는다
# - 문서 글과 메모는 [parse_issues].save_text = true 일 때만 남긴다. 파일 경로는 어느 때도 남기지 않는다
#----------------------------------------------------------------------

#--------------------------------------------------------------------------------
# 호출 예시
# book = ParseIssueBook(config)
# book.add(view=view, file_name='규정집.hwp', file_sha256='…', chunk_no=3, kind='table_broken', source='cli', note='칸 합침')
# rows, broken = book.read()
# groups = summarize(rows)       # (파일, 청크, 종류)가 같은 것은 하나로
#--------------------------------------------------------------------------------
import hashlib
import json
import os
from datetime import datetime

from da_core import ConfigError, nfc

__all__ = ["ISSUE_KINDS", "SCAN_KINDS", "ParseIssueBook", "chunk_hash", "summarize"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
ISSUE_FILE_NAME = "parse_issues.jsonl"
MAX_NOTE_CHARS = 1000
# 종류 → 화면에 보일 이름 (웹 화면도 서버가 준 이 표를 씀)
ISSUE_KINDS = {"table_broken": "표 깨짐", "text_missing": "글 빠짐", "order_wrong": "순서 뒤바뀜", "bad_split": "잘못 자름",
               "wrong_heading": "머리 줄 틀림", "garbled": "글자 깨짐", "other": "기타"}

# [bong][2026-12-30] 파일 안전 검사가 적는 종류 (DA-039) => 사람이 청크에 고르는 위 표와 섞지 않음
SCAN_KINDS = {"macro_found": "매크로 발견", "encrypted": "암호 걸린 파일", "malware": "백신에 걸림", "pdf_encrypted": "PDF 암호 표시", "scan_error": "검사 실패"}


# 청크 글의 지문 => 파서를 고친 뒤 그 청크가 달라졌는지 보는 데 씀 (글은 되살릴 수 없음)
def chunk_hash(text:str)->str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


class ParseIssueBook:

    #------------------------------------------------------------------
    # 클래스 초기화
    # -in : config = 설정 ([trace].dir · [parse_issues] 를 씀)
    #------------------------------------------------------------------
    def __init__(self, config:dict):
        settings = config.get("parse_issues", {})
        self.save_text = settings.get("save_text", False)
        self.text_head_chars = settings.get("text_head_chars", 400)
        if not isinstance(self.save_text, bool):
            raise ConfigError("[parse_issues].save_text 는 true · false 여야 함")
        is_number = isinstance(self.text_head_chars, int) and not isinstance(self.text_head_chars, bool)
        if not is_number or self.text_head_chars < 0:
            raise ConfigError("[parse_issues].text_head_chars 는 0 이상의 정수여야 함")
        self.path = os.path.join(config.get("trace", {}).get("dir", "logs"), ISSUE_FILE_NAME)

    #------------------------------------------------------------------
    # 문제 하나 적기
    # -in : view = make_view 결과 (자르지 않은 것), chunk_no = 3, kind = 'table_broken', source = 'cli' | 'web'
    # -out: 적은 줄 (청크 번호 · 종류가 틀리면 ValueError, 파일에 못 쓰면 OSError)
    #------------------------------------------------------------------
    def add(self, view:dict, file_name:str, file_sha256:str, chunk_no:int, kind:str, source:str, note:str="")->dict:
        # 1) 값 확인
        if kind not in ISSUE_KINDS:
            raise ValueError(f'문제 종류는 {" · ".join(ISSUE_KINDS)} 가운데 하나여야 합니다')
        if len(note) > MAX_NOTE_CHARS:
            raise ValueError(f'메모는 {MAX_NOTE_CHARS}자까지입니다')
        chunk = None
        for one_chunk in view["chunks"]:
            if one_chunk["no"] == chunk_no:
                chunk = one_chunk
        if chunk is None:
            raise ValueError(f'청크 {chunk_no}번이 없습니다 (청크 {view["chunk_count"]}개)')

        # 2) 한 줄 만들기 => 글과 메모는 켰을 때만
        row = {"ts": datetime.now().astimezone().isoformat(timespec="seconds"), "file_sha256": file_sha256,
               "file_name": nfc(os.path.basename(file_name)), "format": view["format"], "parser_version": view["parser_version"],
               "chunk_fingerprint": view["chunk_fingerprint"], "chunk_no": chunk_no, "chunk_hash": chunk_hash(chunk["text"]),
               "kind": kind, "source": source, "note_len": len(note)}
        if self.save_text:
            row["text_head"] = chunk["text"][:self.text_head_chars]
            row["note"] = note

        # 3) 덧붙이기
        self._append(row)
        return row

    #------------------------------------------------------------------
    # [bong][2026-12-30] 파일 전체에 대한 줄 (안전 검사, DA-039) => 폴더 경로는 남기지 않음
    # -in : verdict = ScanVerdict, source = 'index' | 'read' | 'web'
    #------------------------------------------------------------------
    def add_file_issue(self, file_name:str, file_sha256:str, verdict, source:str)->dict:
        action = "skipped" if verdict.result == "blocked" else "warned"
        row = {"ts": datetime.now().astimezone().isoformat(timespec="seconds"), "scope": "file", "file_sha256": file_sha256,
               "file_name": nfc(os.path.basename(file_name)), "format": verdict.format, "kind": verdict.kind, "engine": verdict.engine,
               "engine_version": verdict.engine_version, "codes": verdict.codes, "action": action, "source": source, "chunk_no": 0, "chunk_fingerprint": ""}
        self._append(row)
        return row

    # 한 줄 덧붙이기 => 나만 읽을 수 있게 만든다
    def _append(self, row:dict):
        os.makedirs(os.path.dirname(os.path.abspath(self.path)), exist_ok=True)
        descriptor = os.open(self.path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        with os.fdopen(descriptor, "a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")

    # 적은 것 모두 읽기 -out: (줄들, 읽지 못한 줄 수)
    def read(self)->tuple[list[dict], int]:
        rows:list = []
        broken = 0
        if not os.path.isfile(self.path):
            return rows, broken
        with open(self.path, encoding="utf-8") as f:
            for line in f:
                try:
                    row = json.loads(line)
                    is_good = isinstance(row, dict) and all(name in row for name in ["file_sha256", "file_name", "chunk_no", "kind", "chunk_fingerprint"])
                except ValueError:
                    is_good = False
                if is_good:
                    rows.append(row)
                else:
                    broken += 1
        return rows, broken


#----------------------------------------------------------------------
# 모아 보기 => 파일마다. 같은 청크에 같은 종류를 여러 번 적은 것은 하나로 (마지막 것)
# -in : rows = ParseIssueBook.read 결과
# -out: [{'file_name', 'file_sha256', 'kinds': {'table_broken': 2}, 'issues': [줄들, 청크 번호순]}]
#----------------------------------------------------------------------
def summarize(rows:list[dict])->list[dict]:
    issues_by_file:dict = {}
    for row in rows:
        issues = issues_by_file.setdefault(row["file_sha256"], {})
        issues[(row["chunk_no"], row["kind"])] = row
    groups:list = []
    for file_sha256, issues in issues_by_file.items():
        file_rows = [issues[key] for key in sorted(issues)]
        kinds:dict = {}
        for row in file_rows:
            kinds[row["kind"]] = kinds.get(row["kind"], 0) + 1
        groups.append({"file_name": file_rows[-1]["file_name"], "file_sha256": file_sha256, "kinds": kinds, "issues": file_rows})
    return groups
