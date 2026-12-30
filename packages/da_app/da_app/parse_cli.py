#----------------------------------------------------------------------
# deepagent parse (DA-032, DA-001 의 T017) — 파서가 문서를 어떻게 읽고 잘랐는지 보기 · 문제 표시 · 표시한 것 모아 보기
# - 파서만 연다. 모델 · 임베딩 · DB 서버가 꺼져 있어도 된다
# - 읽을 수 있는 곳은 파일 읽기 도구와 같다 ([tools.read].read_roots, 관리자 정책으로 줄인 것까지)
# - 종료 코드 : 0 정상 · 1 파일을 읽지 못함 · 2 설정 · 파서 라이브러리 문제 · 3 읽어도 되는 폴더 밖
#----------------------------------------------------------------------

#--------------------------------------------------------------------------------
# 호출 예시
# deepagent parse 규정집.hwp --limit 5
# deepagent parse 규정집.hwp --issue 3 --kind table_broken --note "칸 합침"
# deepagent parse --issues
#--------------------------------------------------------------------------------
import asyncio
import json
import os
import sys
import time
from uuid import uuid4

from da_core import (AgentResult, PortError, ToolCallRecord, canonical_path, find_existing_path, is_network_path, is_same_or_under, nfc,
                     resolve_read_roots)
from da_tool_document import FileFinder
from da_tool_document.read_block import file_hash

from .parse_issues import ISSUE_KINDS, SCAN_KINDS, ParseIssueBook, chunk_hash, summarize
from .parse_view import cut_view, format_view, make_doc_parser, make_view
from .policy import locked_mark

__all__ = ["run_parse"]

#----------------------------------------------------------------------
# 전역 변수들 선언
#----------------------------------------------------------------------
EXIT_OK = 0
EXIT_ERROR = 1
EXIT_SETTING = 2
EXIT_OUTSIDE = 3
SOURCE = "parse"                        # 실행 기록의 출처 이름
# 기록한 청크가 지금은 어떤지 → 보일 글
KIND_NAMES = {**ISSUE_KINDS, **SCAN_KINDS}      # [bong][2026-12-30] DA-039
STATE_TEXTS = {"same_parser": "그때와 같은 파서 · 설정", "changed": "청크 글이 달라짐 — 고쳐졌을 수 있으니 확인하세요", "same": "파서 · 설정은 바뀌었지만 청크 글은 그대로",
               "missing": "같은 파일을 찾지 못해 확인 안 함", "failed": "지금 파서로 읽지 못함"}


# 읽지 않는 까닭 (code = 종료 코드)
class ParseRefused(Exception):
    def __init__(self, message:str, code:int):
        super().__init__(message)
        self.code = code


#----------------------------------------------------------------------
# 말한 파일 → 읽어도 되는 실제 경로
# => 지금 폴더에서 먼저 찾고, 이름만 적었는데 없으면 읽기 폴더에서 같은 이름을 찾는다
# => 폴더 밖이면 있는지 없는지도 알리지 않는다
#----------------------------------------------------------------------
def locate_file(config:dict, text:str)->str:
    read_roots, _ = resolve_read_roots(config["tools"].get("read", {}).get("read_roots"), section="tools.read")
    outside = ParseRefused("읽어도 되는 폴더가 아닙니다. 설정 [tools.read].read_roots 에 적은 폴더 안만 됩니다"
                           + locked_mark(config, "tools.read.read_roots"), code=EXIT_OUTSIDE)

    # 1) 이름만 적은 경우 => 지금 폴더에 없으면 읽기 폴더에서 찾기
    has_folder = "/" in text or os.sep in text
    if not has_folder and find_existing_path(text) is None:
        finder = FileFinder(read_roots=read_roots, extensions=config["index"]["extensions"], max_file_mb=float("inf"))
        located = finder.locate(text)
        if len(located.candidates) > 0:
            raise ParseRefused("같은 이름의 파일이 여러 개입니다. 경로로 적어 주세요\n  " + "\n  ".join(located.candidates), code=EXIT_ERROR)
        if located.path == "":
            raise ParseRefused(f'파일이 없습니다: {nfc(text)}', code=EXIT_ERROR)
        return located.path

    # 2) 경로 => 풀어 낸 실제 경로가 읽기 폴더 안인지
    absolute = os.path.join(os.getcwd(), os.path.expanduser(text))
    if is_network_path(absolute):                           # 네트워크 주소는 열어 보기 전에 글자로 확인 (로그인 정보가 나갈 수 있음)
        written = nfc(os.path.normpath(absolute)).casefold()
        if not any(is_same_or_under(path=written, parent=nfc(os.path.normpath(root)).casefold()) for root in read_roots):
            raise outside
    found = find_existing_path(text)
    real_path = os.path.realpath(found if found is not None else absolute)
    if not any(is_same_or_under(path=canonical_path(real_path), parent=canonical_path(root)) for root in read_roots):
        raise outside
    if found is None:
        raise ParseRefused(f'파일이 없습니다: {nfc(text)}', code=EXIT_ERROR)
    if not os.path.isfile(real_path):
        raise ParseRefused("파일 하나만 볼 수 있습니다 (폴더는 안 됨)", code=EXIT_ERROR)
    return real_path


#----------------------------------------------------------------------
# 명령 실행
# -in : args = path · json · markdown · limit · issue · kind · note · issues, recorder = JsonlRecorder
# -out: 종료 코드
#----------------------------------------------------------------------
def run_parse(config:dict, args, recorder)->int:
    # 1) 인자끼리 맞는지
    error = _argument_error(args)
    if error != "":
        print(f'[error]{error}', file=sys.stderr)
        return EXIT_SETTING
    book = ParseIssueBook(config)
    if args.issues:
        return _show_issues(config=config, book=book, as_json=args.json)

    # 2) 읽을 파일 · 파서
    start_time = time.monotonic()
    parser = make_doc_parser(config)
    try:
        path = locate_file(config=config, text=args.path)
        try:
            parser_version = parser.version()               # 여기서 라이브러리를 엶 => 라이브러리 문제와 문서 문제를 나눔
        except PortError as e:
            raise ParseRefused(f'파서를 쓸 수 없습니다: {e.message}\ndeepagent doctor 로 확인해 주세요', code=EXIT_SETTING) from e
        try:
            parsed = asyncio.run(parser.parse(path))
        except PortError as e:
            raise ParseRefused(f'문서를 읽지 못했습니다: {e.message}', code=EXIT_ERROR) from e
        view = make_view(parsed=parsed, parser_version=parser_version, chunk_fingerprint=parser.fingerprint())

        # 3) 문제 표시 또는 보기
        if args.issue is not None:
            _mark_issue(book=book, view=view, path=path, args=args)
        else:
            _print_view(view=view, markdown=parsed.markdown, path=path, args=args)
    except ParseRefused as e:
        print(f'[error]{e}', file=sys.stderr)
        _record(recorder=recorder, args=args, count=0, ok=False, start_time=start_time)
        return e.code
    finally:
        parser.close()
    _record(recorder=recorder, args=args, count=view["chunk_count"], ok=True, start_time=start_time)
    return EXIT_OK


# 함께 쓸 수 없는 인자 -out: 까닭 ('' = 괜찮음)
def _argument_error(args)->str:
    if args.issues:
        if args.path != "" or args.issue is not None or args.markdown:
            return "--issues 는 혼자 씁니다 (파일 없이)"
        return ""
    if args.path == "":
        return "볼 파일을 적어 주세요 (표시한 문제를 모아 보려면 --issues)"
    if args.json and args.markdown:
        return "--json 과 --markdown 은 하나만 쓸 수 있습니다"
    if args.limit < 0:
        return "--limit 은 0 이상이어야 합니다"
    if args.issue is None and (args.kind != "" or args.note != ""):
        return "--kind · --note 는 --issue 청크번호와 함께 씁니다"
    if args.issue is not None and args.kind == "":
        return f'--kind 로 문제 종류를 적어 주세요: {_kinds_text()}'
    return ""


def _kinds_text()->str:
    return " · ".join(f'{kind}({name})' for kind, name in ISSUE_KINDS.items())


def _print_view(view:dict, markdown:str, path:str, args):
    shown = cut_view(view=view, offset=0, limit=args.limit)
    if args.markdown:
        print(markdown)
    elif args.json:
        print(json.dumps(shown, ensure_ascii=False, indent=2))
    else:
        print("\n".join(format_view(view=shown, file_name=nfc(os.path.basename(path)))))


def _mark_issue(book:ParseIssueBook, view:dict, path:str, args):
    try:
        row = book.add(view=view, file_name=path, file_sha256=file_hash(path), chunk_no=args.issue, kind=args.kind, source="cli", note=args.note)
    except ValueError as e:
        raise ParseRefused(str(e), code=EXIT_ERROR) from e
    except OSError as e:
        raise ParseRefused(f'기록하지 못했습니다: {e.strerror}', code=EXIT_ERROR) from e
    if args.json:
        print(json.dumps(row, ensure_ascii=False))
        return
    saved_text = "청크 글 앞부분과 메모도 남김" if book.save_text else "문서 글과 메모는 남기지 않음"
    print(f'문제를 적었습니다: {row["file_name"]} · 청크 {row["chunk_no"]} · {ISSUE_KINDS[row["kind"]]} ({saved_text})\n{book.path}')


# 실행 기록에는 이름과 청크 수만 (파일 이름은 [trace].save_text 일 때만 남음)
def _record(recorder, args, count:int, ok:bool, start_time:float):
    elapsed_sec = round(time.monotonic() - start_time, 2)
    name = "parse_view" if args.issue is None else "parse_issue"
    call = ToolCallRecord(name=name, args={"path": args.path}, ok=ok, elapsed_sec=elapsed_sec, result_count=count)
    result = AgentResult(run_id=uuid4().hex[:12], status="ok" if ok else "error", tool_calls=[call], elapsed_sec=elapsed_sec)
    recorder.write(question="", result=result, source=SOURCE)


#######################################################################################################
# 표시한 문제 모아 보기 (--issues)
#######################################################################################################
def _show_issues(config:dict, book:ParseIssueBook, as_json:bool)->int:
    rows, broken = book.read()
    if broken > 0:
        print(f'[주의] 읽지 못한 줄 {broken}개', file=sys.stderr)
    groups = summarize(rows)
    if len(groups) > 0:
        _check_again(config=config, groups=groups)
    if as_json:
        print(json.dumps(groups, ensure_ascii=False, indent=2))
        return EXIT_OK
    if len(groups) == 0:
        print("표시한 문제가 없습니다")
        return EXIT_OK

    print(f'파일 {len(groups)}개 · 문제 {sum(len(group["issues"]) for group in groups)}건')
    for group in groups:
        counts = ", ".join(f'{KIND_NAMES.get(kind, kind)} {count}' for kind, count in group["kinds"].items())
        print(f'\n{group["file_name"]} ({group["file_sha256"][:12]}) · {counts}')
        for issue in group["issues"]:
            if issue.get("scope") == "file":            # [bong][2026-12-30] 안전 검사 (DA-039)
                action = "건너뜀" if issue.get("action") == "skipped" else "주의만"
                print(f'  파일 전체 · {SCAN_KINDS.get(issue["kind"], issue["kind"])} · {issue.get("ts", "")[:10]} · {issue.get("source", "")} · {action}')
                continue
            print(f'  청크 {issue["chunk_no"]} · {ISSUE_KINDS.get(issue["kind"], issue["kind"])} · {issue.get("ts", "")[:10]} · {STATE_TEXTS[issue["state"]]}')
    return EXIT_OK


#----------------------------------------------------------------------
# 기록한 뒤 파서 · 설정이 바뀌었으면 같은 파일을 다시 읽어 그 청크가 달라졌는지 봄 => issue['state'] 에 적음
# => 경로를 남기지 않으므로 읽기 폴더에서 이름으로 찾고, 파일 지문까지 같은 것만 다시 읽는다
#----------------------------------------------------------------------
def _check_again(config:dict, groups:list[dict]):
    parser = make_doc_parser(config)
    try:
        now = parser.fingerprint()
        for group in groups:
            changed_issues:list = []
            for issue in group["issues"]:
                issue["state"] = "same_parser"
                if issue.get("scope") == "file":        # [bong][2026-12-30] 안전 검사에 걸린 파일은 다시 열어 보지 않음 (DA-039)
                    continue
                if issue["chunk_fingerprint"] != now:
                    changed_issues.append(issue)
            if len(changed_issues) == 0:
                continue
            state, chunk_hashes = _parse_same_file(config=config, parser=parser, group=group)
            for issue in changed_issues:
                issue["state"] = state
                if state == "read":                         # 번호가 밀려도 같은 글의 청크가 남아 있으면 '그대로'
                    issue["state"] = "same" if issue.get("chunk_hash") in chunk_hashes else "changed"
    finally:
        parser.close()


# -out: ('read', 청크 지문들) | ('missing', 빈 것) | ('failed', 빈 것)
def _parse_same_file(config:dict, parser, group:dict)->tuple[str, set]:
    read_roots, _ = resolve_read_roots(config["tools"].get("read", {}).get("read_roots"), section="tools.read")
    finder = FileFinder(read_roots=read_roots, extensions=config["index"]["extensions"], max_file_mb=float("inf"))
    located = finder.locate(group["file_name"])
    for path in [located.path] + located.candidates:
        try:
            is_same_file = path != "" and file_hash(path) == group["file_sha256"]
        except OSError:
            is_same_file = False
        if not is_same_file:
            continue
        try:
            parsed = asyncio.run(parser.parse(path))
        except PortError:
            return "failed", set()
        return "read", {chunk_hash(chunk.text) for chunk in parsed.chunks}
    return "missing", set()
