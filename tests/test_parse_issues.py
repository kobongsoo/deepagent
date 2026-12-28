#----------------------------------------------------------------------
# 파싱 '문제 있음' 기록 시험 (DA-032) — 기록 칸 · 글을 남기지 않는지 · 모아 보기
#----------------------------------------------------------------------
import json
import stat

import pytest

from da_app.parse_issues import ISSUE_KINDS, ParseIssueBook, chunk_hash, summarize
from da_app.parse_view import make_view
from da_core import ConfigError, ParsedChunk, ParsedDoc
from fakes import IS_WINDOWS
from test_parse_view import run                                                 # noqa: F401 (pytest 가 씀)

SECRET = "비밀스러운 계약 금액은 삼천만원이다 "


def make_book(folder, **settings):
    return ParseIssueBook({"trace": {"dir": str(folder / "logs")}, "parse_issues": settings})


def make_secret_view(count=30):
    chunks = [ParsedChunk(no=number, section_id=number, text=f'{SECRET * 20}{number}') for number in range(count)]
    return make_view(parsed=ParsedDoc(title="계약", format="hwp", chunks=chunks), parser_version="9.9.9", chunk_fingerprint="abc")


# 기본 설정으로 30건 => 글도 메모도 한 글자도 남지 않음 (SC-003)
def test_no_text_by_default(tmp_path):
    book = make_book(tmp_path)
    view = make_secret_view()
    kinds = list(ISSUE_KINDS)
    for number in range(30):
        book.add(view=view, file_name="/고객/홍길동/계약.hwp", file_sha256="f" * 64, chunk_no=number, kind=kinds[number % len(kinds)], source="web", note="칸이 합쳐짐")
    with open(book.path, encoding="utf-8") as f:
        text = f.read()
    rows = [json.loads(line) for line in text.splitlines()]
    assert len(rows) == 30 and not any(word in text for word in ["비밀", "삼천만원", "합쳐짐", "홍길동", "고객"])
    assert set(rows[0]) == {"ts", "file_sha256", "file_name", "format", "parser_version", "chunk_fingerprint", "chunk_no", "chunk_hash", "kind", "source", "note_len"}
    assert rows[0]["file_name"] == "계약.hwp" and rows[0]["note_len"] == 6
    if not IS_WINDOWS:
        import os
        assert stat.S_IMODE(os.stat(book.path).st_mode) == 0o600


def test_save_text_keeps_head_and_note(tmp_path):
    row = make_book(tmp_path, save_text=True, text_head_chars=10).add(make_secret_view(), "계약.hwp", "f", 3, "other", "cli", "메모")
    assert row["text_head"] == SECRET[:10] and row["note"] == "메모"


def test_wrong_values(tmp_path):
    book = make_book(tmp_path)
    for chunk_no, kind, note in [(99, "other", ""), (-1, "other", ""), (0, "엉뚱", ""), (0, "other", "가" * 1001)]:
        with pytest.raises(ValueError):
            book.add(make_secret_view(), "계약.hwp", "f", chunk_no, kind, "cli", note)
    assert book.read() == ([], 0)
    for bad in [{"save_text": "예"}, {"text_head_chars": -1}, {"text_head_chars": True}]:
        with pytest.raises(ConfigError):
            make_book(tmp_path, **bad)


def test_summary_joins_same_issue(tmp_path):
    book = make_book(tmp_path)
    for chunk_no, kind in [(3, "table_broken"), (3, "table_broken"), (3, "other"), (1, "table_broken")]:
        book.add(make_secret_view(), "계약.hwp", "f1", chunk_no, kind, "cli")
    book.add(make_secret_view(), "다른.hwp", "f2", 0, "garbled", "cli")
    with open(book.path, "a", encoding="utf-8") as f:
        f.write('깨진 줄\n{"kind": "other"}\n')
    rows, broken = book.read()
    groups = summarize(rows)
    assert (len(rows), broken) == (5, 2)
    assert [(group["file_name"], group["kinds"]) for group in groups] == [("계약.hwp", {"table_broken": 2, "other": 1}), ("다른.hwp", {"garbled": 1})]
    assert [issue["chunk_no"] for issue in groups[0]["issues"]] == [1, 3, 3]


#----------------------------------------------------------------------
# 명령으로 적고 모아 보기 (US3)
#----------------------------------------------------------------------
def test_mark_and_list(run):                                                    # noqa: F811
    assert run("--issues")[1] == "표시한 문제가 없습니다\n"
    code, out, _ = run("여비.md", "--issue", "1", "--kind", "table_broken", "--note", "칸 합침")
    assert code == 0 and "청크 1 · 표 깨짐" in out and "남기지 않음" in out
    run("여비.md", "--issue", "0", "--kind", "other")
    [row, _] = ParseIssueBook({"trace": {"dir": str(run.logs)}}).read()[0]
    assert (row["chunk_no"], row["note_len"], row["source"], row["chunk_hash"]) == (1, 4, "cli", chunk_hash("| 서울 | 9만원 |"))
    assert run("여비.md", "--issue", "9", "--kind", "other")[0] == 1 and run("여비.md", "--issue", "1", "--kind", "엉뚱")[0] == 1

    # 파서가 그대로면 다시 읽지 않음
    code, out, _ = run("--issues")
    assert code == 0 and "파일 1개 · 문제 2건" in out and out.count("같은 파서") == 2
    # 파서 판이 바뀌면 같은 파일을 다시 읽어, 글이 달라진 청크만 '달라짐'
    parse = run.parser.parse

    async def fixed_parse(path):
        parsed = await parse(path)
        parsed.chunks[1].text = "| 지역 | 금액 |\n| 서울 | 9만원 |"
        return parsed
    run.parser.options, run.parser.parse = "v2", fixed_parse
    states = {issue["chunk_no"]: issue["state"] for issue in json.loads(run("--issues", "--json")[1])[0]["issues"]}
    assert states == {0: "same", 1: "changed"}
    # 이름이 같아도 내용이 다르면 그 파일이 아님
    (run.folder / "여비.md").write_text("바뀐 글", encoding="utf-8")
    assert run("--issues")[1].count("찾지 못해") == 2


def test_policy_locks_save_text(run, monkeypatch, tmp_path):                     # noqa: F811
    import da_app.config as config_module
    policy_path = tmp_path / "policy.toml"
    policy_path.write_text('version = 1\n[fixed]\n"parse_issues.save_text" = false\n', encoding="utf-8")
    monkeypatch.setattr(config_module, "default_policy_path", lambda: str(policy_path))
    run.local.write_text(run.local.read_text(encoding="utf-8") + "[parse_issues]\nsave_text = true\n", encoding="utf-8")
    run("여비.md", "--issue", "1", "--kind", "other", "--note", "비밀 메모")
    assert "비밀" not in (run.logs / "parse_issues.jsonl").read_text(encoding="utf-8")
